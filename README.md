# Telegram AI Bot (Template)

Python Telegram bot connected to OpenAI (and optionally ElevenLabs for voice).

## 1) Create a Telegram bot and get the token

1. Open Telegram and search for `@BotFather`.
2. Run `/newbot`.
3. Choose your bot name and username.
4. BotFather will give you the **token**. Save it for `TELEGRAM_BOT_TOKEN`.

## 2) Message your bot first on Telegram

1. Open your bot (by username) and press **Start** or send any message.
2. This is important to initialize your chat with the bot.
3. Then you can run `/whoami` to get your `user_id` and set it in `ALLOWED_USER_ID`.

## 3) Get your OpenAI API key

1. Go to https://platform.openai.com/
2. Create an API key.
3. Save it for `OPENAI_API_KEY`.

## 4) Configure environment variables

1. Copy `.env.example` to `.env.txt`.
2. Fill in all placeholders.

Required variables:
- `TELEGRAM_BOT_TOKEN`
- `OPENAI_API_KEY`
- `BOT_PERSONALITY_PROMPT`
- `BOT_VOICE_PROMPT`
- `BOT_APPEARANCE_PROMPT`

Optional:
- `ELEVENLABS_API_KEY`
- `ELEVENLABS_VOICE_ID`
- `GEPPY_CANON_URL`

## 5) Install and run

```bash
pip install -r requirements.txt
python main.py
```

## 6) Useful bot commands

- `/start`
- `/reset`
- `/whoami`
- `/voice_status`
- `/voice_on`
- `/voice_off`
- `/voice`
- `/audio`
- `/selfie`

---

Made with care. If this helps you, you can support here:
https://ko-fi.com/lauygeppielilazul
