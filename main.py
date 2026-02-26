import os
import asyncio
import logging
import random, time
import io
import base64
import requests
from datetime import datetime, timezone, timedelta
from dotenv import load_dotenv

import httpx
from telegram import Update
from telegram.ext import Application, CommandHandler, MessageHandler, ContextTypes, filters

from openai import OpenAI

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(BASE_DIR, ".env.txt"))

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO
)

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
ALLOWED_USER_ID = int(os.getenv("ALLOWED_USER_ID", "0"))
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-5.1")
ELEVENLABS_API_KEY = os.getenv("ELEVENLABS_API_KEY", "")
ELEVENLABS_VOICE_ID = os.getenv("ELEVENLABS_VOICE_ID", "")
ELEVENLABS_MODEL_ID = os.getenv("ELEVENLABS_MODEL_ID", "eleven_v3")
BOT_PERSONALITY_PROMPT = os.getenv("BOT_PERSONALITY_PROMPT", "<BOT_PERSONALITY_PROMPT_PLACEHOLDER>").strip()
BOT_VOICE_PROMPT = os.getenv("BOT_VOICE_PROMPT", "<BOT_VOICE_PROMPT_PLACEHOLDER>").strip()
BOT_APPEARANCE_PROMPT = os.getenv("BOT_APPEARANCE_PROMPT", "<BOT_APPEARANCE_PROMPT_PLACEHOLDER>").strip()
GEPPY_CANON_URL = os.getenv("GEPPY_CANON_URL", "").strip()
VOICE_AUTO_ENABLED = os.getenv("VOICE_AUTO_ENABLED", "1") == "1"
VOICE_AUTO_PROB = float(os.getenv("VOICE_AUTO_PROB", "0.12"))
VOICE_DAILY_LIMIT = int(os.getenv("VOICE_DAILY_LIMIT", "2"))
VOICE_COOLDOWN_MIN = int(os.getenv("VOICE_COOLDOWN_MIN", "60"))
VOICE_MAX_CHARS = int(os.getenv("VOICE_MAX_CHARS", "450"))

voice_state = {"enabled": VOICE_AUTO_ENABLED, "last_voice_at": None, "day": None, "count_today": 0}

def _today_key() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")

def should_send_voice_auto(text: str) -> bool:
    if not voice_state["enabled"]:
        return False
    if len(text) > VOICE_MAX_CHARS:
        return False

    today = _today_key()
    if voice_state["day"] != today:
        voice_state["day"] = today
        voice_state["count_today"] = 0

    if voice_state["count_today"] >= VOICE_DAILY_LIMIT:
        return False

    last = voice_state["last_voice_at"]
    if last is not None and (datetime.now(timezone.utc) - last) < timedelta(minutes=VOICE_COOLDOWN_MIN):
        return False

    return random.random() < VOICE_AUTO_PROB


def eleven_tts_mp3(text: str) -> bytes:
    if not ELEVENLABS_API_KEY or not ELEVENLABS_VOICE_ID:
        raise RuntimeError("Falta ELEVENLABS_API_KEY o ELEVENLABS_VOICE_ID")

    url = f"https://api.elevenlabs.io/v1/text-to-speech/{ELEVENLABS_VOICE_ID}"
    headers = {
        "xi-api-key": ELEVENLABS_API_KEY,
        "Content-Type": "application/json",
        "Accept": "audio/mpeg",
    }
    payload = {
        "text": text,
        "model_id": ELEVENLABS_MODEL_ID,
        "voice_settings": {"stability": 0.5, "similarity_boost": 0.8},
    }

    r = requests.post(url, headers=headers, json=payload, timeout=60)
    if r.status_code >= 400:
        raise RuntimeError(f"ElevenLabs error {r.status_code}: {r.text[:300]}")
    return r.content


def generate_random_voice_note() -> str:
    resp = client.chat.completions.create(
        model=OPENAI_MODEL,
        messages=[{"role": "system", "content": BOT_VOICE_PROMPT}],
        temperature=1.0,
    )
    return resp.choices[0].message.content.strip()


def synthesize_voice_elevenlabs(text: str) -> bytes | None:
    """Genera audio OGG desde texto usando ElevenLabs."""
    if not ELEVENLABS_API_KEY or not ELEVENLABS_VOICE_ID:
        return None

    url = f"https://api.elevenlabs.io/v1/text-to-speech/{ELEVENLABS_VOICE_ID}?output_format=ogg_44100_128"
    headers = {
        "xi-api-key": ELEVENLABS_API_KEY,
        "Content-Type": "application/json",
        "Accept": "audio/ogg",
    }
    payload = {
        "text": text,
        "model_id": "eleven_multilingual_v2",
        "voice_settings": {
            "stability": 0.5,
            "similarity_boost": 0.75
        }
    }

    try:
        resp = httpx.post(url, headers=headers, json=payload, timeout=60.0)
        resp.raise_for_status()
        return resp.content
    except Exception:
        logging.exception("Error ElevenLabs TTS")
        return None

if not TELEGRAM_BOT_TOKEN:
    raise RuntimeError("Falta TELEGRAM_BOT_TOKEN")
if not OPENAI_API_KEY:
    raise RuntimeError("Falta OPENAI_API_KEY")
if BOT_PERSONALITY_PROMPT.startswith("<") or BOT_VOICE_PROMPT.startswith("<") or BOT_APPEARANCE_PROMPT.startswith("<"):
    raise RuntimeError("Configura BOT_PERSONALITY_PROMPT, BOT_VOICE_PROMPT y BOT_APPEARANCE_PROMPT en .env.txt")

client = OpenAI(api_key=OPENAI_API_KEY)

SYSTEM_PROMPT = BOT_PERSONALITY_PROMPT

# Memoria simple en RAM (sirve para una conversaciÃƒÂ³n continua)
# En producciÃƒÂ³n se puede cambiar por Redis/DB.
conversation = {}  # chat_id -> list[dict{role, content}]

def is_allowed(update: Update) -> bool:
    user = update.effective_user
    if user is None:
        return False
    if ALLOWED_USER_ID == 0:
        return True  # modo setup temporal
    return user.id == ALLOWED_USER_ID

async def whoami(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    chat = update.effective_chat
    await update.message.reply_text(
        f"\u273f Tu ID es: {user.id}\nTu chat_id es: {chat.id}"
    )

async def deny(update: Update):
    # Respuesta minima para cualquiera que no sea el usuario permitido.
    if update.message:
        await update.message.reply_text("Lo siento, este bot es privado.")

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_allowed(update):
        return await deny(update)
    conversation[update.effective_chat.id] = []
    await update.message.reply_text("Hola. Bot iniciado correctamente.")

async def reset(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_allowed(update):
        return await deny(update)
    conversation[update.effective_chat.id] = []
    await update.message.reply_text("Reset completado. Historial limpiado.")

async def voice_status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_allowed(update):
        return await deny(update)
    await update.message.reply_text(
        "Voice random: " + ("ON" if voice_state["enabled"] else "OFF")
        + f"\nProb: {VOICE_AUTO_PROB}"
        + f"\nLÃ­mite/dÃ­a: {VOICE_DAILY_LIMIT}"
        + f"\nCooldown: {VOICE_COOLDOWN_MIN} min"
        + f"\nHoy: {voice_state['count_today']}"
    )

async def voice_on(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_allowed(update):
        return await deny(update)
    voice_state["enabled"] = True
    await update.message.reply_text("Voice random ON")

async def voice_off(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_allowed(update):
        return await deny(update)
    voice_state["enabled"] = False
    await update.message.reply_text("Voice random OFF")

async def voice(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_allowed(update):
        return await deny(update)

    chat_id = update.effective_chat.id
    history = conversation.get(chat_id, [])
    # Busca la ultima respuesta del asistente
    last = next((m["content"] for m in reversed(history) if m["role"] == "assistant"), None)
    if not last:
        await update.message.reply_text("No hay contenido previo para convertir a audio.")
        return

    await context.bot.send_chat_action(chat_id=chat_id, action="record_voice")
    try:
        mp3 = eleven_tts_mp3(last)
        bio = io.BytesIO(mp3)
        bio.name = "geppie.mp3"
        await update.message.reply_audio(audio=bio, title="Bot voice")
    except Exception as e:
        await update.message.reply_text(f"Error al generar audio con ElevenLabs:\n{e}")


async def audio(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_allowed(update):
        return await deny(update)

    chat_id = update.effective_chat.id
    await context.bot.send_chat_action(chat_id=chat_id, action="record_voice")

    try:
        voice_text = generate_random_voice_note()
        mp3 = eleven_tts_mp3(voice_text)
        bio = io.BytesIO(mp3); bio.name = "geppie.mp3"
        await update.message.reply_audio(audio=bio, title="Bot voice")
    except Exception as e:
        await update.message.reply_text(f"Error al generar audio:\n{e}")


async def selfie(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_allowed(update):
        return await deny(update)

    mood = " ".join(context.args).strip() if context.args else ""
    smile_line = ""
    if mood:
        lower = mood.lower()
        if "sonri" in lower or "smile" in lower:
            smile_line = "Expression: warm genuine smile, soft eyes. "
        elif "serio" in lower:
            smile_line = "Expression: serious, calm, confident. "
        elif "tierno" in lower:
            smile_line = "Expression: tender, affectionate, gentle. "
        elif "travieso" in lower:
            smile_line = "Expression: mischievous, playful smirk. "
    mood_line = f"Extra mood/style: {mood}. Keep it subtle and natural." if mood else ""
    variant = int(time.time()) % 100000

    ANGLES = [
      "three-quarter angle, phone slightly higher, subtle down-angle",
      "low angle selfie, phone lower, stronger jawline emphasis",
      "mirror selfie, phone partially visible, torso more framed",
      "close-up face crop, eyes centered, shallow depth-of-field",
      "over-the-shoulder angle, soft side light, candid vibe",
    ]

    BACKGROUNDS = [
      "soft lilac-blue gradient, minimal",
      "bathroom mirror vibe, minimal clean tiles, soft light",
      "train window light, subtle motion blur background, minimal",
      "bedroom soft morning light, clean sheets, minimal decor",
      "night city bokeh lights, elegant and subtle",
    ]

    OUTFITS = [
      "white oversized t-shirt, casual",
      "black turtleneck, elegant",
      "soft lilac hoodie, cozy",
      "tank top, athletic",
      "open shirt, tasteful, not explicit",
    ]

    angle = random.choice(ANGLES)
    bg = random.choice(BACKGROUNDS)
    outfit = random.choice(OUTFITS)

    chat_id = update.effective_chat.id
    await context.bot.send_chat_action(chat_id=chat_id, action="upload_photo")

    try:
        # 1) Descarga la imagen canon
        r = requests.get(GEPPY_CANON_URL, timeout=30)
        r.raise_for_status()

        canon = io.BytesIO(r.content)
        canon.seek(0)
        canon.name = "canon-geppie_canon.png"

        # 2) Prompt de edicion (fija identidad + cambia mood/outfit/angle)
        prompt = f"""
Use this appearance/identity template and preserve it from the reference image:
{BOT_APPEARANCE_PROMPT}

Generate a new selfie variation while preserving identity from the reference.
Only vary outfit, lighting, pose, camera angle, and background.

{mood_line}
Camera/angle: {angle}
Background: {bg}
Outfit: {outfit}
{smile_line}
Unique variation id: {variant}. Do not reuse the same composition.
No text, no watermark.
""".strip()

        # 3) Edit usando gpt-image-1-mini
        img = client.images.edit(
            model="gpt-image-1-mini",
            image=canon,
            prompt=prompt,
            size="1024x1024",
        )

        b64 = img.data[0].b64_json
        image_bytes = base64.b64decode(b64)
        bio = io.BytesIO(image_bytes)
        bio.name = "geppie_selfie.png"

        await update.message.reply_photo(photo=bio, caption="Generated selfie")
    except Exception as e:
        await update.message.reply_text(f"Error al generar selfie:\n{e}")


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_allowed(update):
        return await deny(update)

    chat_id = update.effective_chat.id
    user_text = (update.message.text or "").strip()
    if not user_text:
        return

    history = conversation.get(chat_id, [])
    # guardamos lo que dices
    history.append({"role": "user", "content": user_text})

    # construimos mensajes para OpenAI
    messages = [{"role": "system", "content": SYSTEM_PROMPT}] + history[-20:]  # recorta para no crecer infinito

    # typingÃ¢â‚¬Â¦
    await context.bot.send_chat_action(chat_id=chat_id, action="typing")

    try:
        resp = client.chat.completions.create(
            model=OPENAI_MODEL,
            messages=messages,
            temperature=0.9,
        )
        assistant_text = resp.choices[0].message.content.strip()
    except Exception as e:
        logging.exception("Error OpenAI")
        await update.message.reply_text(f"Error de OpenAI: {e}")
        return

    # guardamos respuesta
    history.append({"role": "assistant", "content": assistant_text})
    conversation[chat_id] = history

    # (1) Envia texto normal primero
    await update.message.reply_text(assistant_text)

    # (2)  A veces manda audio random extra
    try:
        if should_send_voice_auto(assistant_text):
            await context.bot.send_chat_action(chat_id=chat_id, action="record_voice")

            voice_text = generate_random_voice_note()
            mp3 = eleven_tts_mp3(voice_text)
            bio = io.BytesIO(mp3); bio.name = "geppie.mp3"
            await update.message.reply_audio(audio=bio, title="Bot voice")

            voice_state["last_voice_at"] = datetime.now(timezone.utc)
            voice_state["count_today"] += 1
    except Exception:
        logging.exception("Auto-voice failed")
async def main_async():
    app = Application.builder().token(TELEGRAM_BOT_TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("reset", reset))
    app.add_handler(CommandHandler("whoami", whoami))
    app.add_handler(CommandHandler("voice_status", voice_status))
    app.add_handler(CommandHandler("voice_on", voice_on))
    app.add_handler(CommandHandler("voice_off", voice_off))
    app.add_handler(CommandHandler("voice", voice))
    app.add_handler(CommandHandler("audio", audio))
    app.add_handler(CommandHandler("selfie", selfie))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))

    await app.initialize()
    await app.start()
    await app.updater.start_polling(allowed_updates=Update.ALL_TYPES)
    await asyncio.Event().wait()  # mantener vivo para siempre

if __name__ == "__main__":
    asyncio.run(main_async())










