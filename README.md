# DocVault

A chat bot that saves the documents you forward it into **your own Google Drive**, and sends them back when you ask in plain words ("electricity bill", "my passport").

- Telegram works now. WhatsApp is phase 2.
- Python + FastAPI + Neon Postgres. The AI model can be any OpenAI-compatible endpoint (NVIDIA's free API during development).
- Design: [docs/superpowers/specs/2026-12-08-docvault-design.md](docs/superpowers/specs/2026-12-08-docvault-design.md)

## 1. Environment variables

Copy `.env.example` to `.env` and fill it in. `.env` is git-ignored, so never commit it.

| Variable | Where it comes from |
|---|---|
| `DATABASE_URL` | Neon dashboard → Connection string, e.g. `postgresql://user:pass@ep-xxx.neon.tech/docvault?sslmode=require` |
| `TELEGRAM_BOT_TOKEN` | Telegram → [@BotFather](https://t.me/BotFather) → `/newbot` |
| `TELEGRAM_BOT_USERNAME` | Your bot's username without the @, e.g. `DocVaultBot` (from BotFather) |
| `TELEGRAM_WEBHOOK_SECRET` | Any random string you make up: `python3 -c "import secrets; print(secrets.token_urlsafe(32))"` |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | Google Cloud OAuth client, see step 2 |
| `PUBLIC_BASE_URL` | The public https URL of this server, no trailing slash, e.g. `https://abc.trycloudflare.com` |
| `FERNET_KEY` | Encrypts users' Drive tokens. Generate once and **never change it**, or every user has to reconnect: `uv run python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` |
| `LLM_BASE_URL` | NVIDIA: `https://integrate.api.nvidia.com/v1` |
| `LLM_API_KEY` | [build.nvidia.com](https://build.nvidia.com) → Get API key |
| `LLM_MODEL` | A catalog model that supports **tool calling** (the fetch agent) |
| `LLM_VISION_MODEL` | A catalog model that accepts **images** (reads photos and scanned PDFs) |
| `WHATSAPP_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_APP_SECRET` | Phase 2: Meta developer app → WhatsApp → API Setup (a permanent token comes from a System User) |
| `WHATSAPP_VERIFY_TOKEN` | Phase 2: any random string, entered again in Meta's webhook settings |
| `WHATSAPP_DISPLAY_NUMBER` | Phase 2: the bot's WhatsApp number, digits only with country code, e.g. `919876543210` |

## 2. Google Cloud setup (one time)

1. [console.cloud.google.com](https://console.cloud.google.com) → create a project.
2. APIs & Services → Library → enable **Google Drive API**.
3. OAuth consent screen → External → add scopes `openid`, `email`, `.../auth/drive.file`. While it's in **Testing**, add your own Google account (and your testers') as test users.
4. Credentials → Create OAuth client ID → **Web application** → Authorized redirect URI: `$PUBLIC_BASE_URL/auth/google/callback`.
5. Copy the client ID and secret into `.env`.

`drive.file` means the app can only see files it created itself. Because of that, Google doesn't require a security audit before you publish.

## 3. Run locally

```bash
uv sync
set -a; source .env; set +a
uv run uvicorn app.main:app --reload --port 8000
```

The database tables are created automatically on startup.

Telegram needs a public https URL. In another terminal:

```bash
cloudflared tunnel --url http://localhost:8000     # or: ngrok http 8000
```

Put the printed URL in `PUBLIC_BASE_URL` (and in the Google redirect URI), restart the server, then register the webhook:

```bash
curl "https://api.telegram.org/bot$TELEGRAM_BOT_TOKEN/setWebhook" \
  --form-string "url=$PUBLIC_BASE_URL/webhooks/telegram" \
  --form-string "secret_token=$TELEGRAM_WEBHOOK_SECRET"
```

## 4. Try it

1. Message your bot. It replies with a "Connect here" link. Sign in with Google and leave the Google Drive box ticked.
2. The page says "Almost done". Tap **Finish in Telegram**, which sends a one-time code from your own chat, and the bot says "Connected!". (This step stops someone from forwarding you their sign-in link and getting your documents.)
3. Forward it a PDF bill and a phone photo of a document.
4. Check Google Drive: a `DocVault` folder should hold both, named like `2026-12 Electricity Bill - TSSPDCL.pdf`.
5. Ask "electricity bill" and the file comes back. Try "rename it to Power Bill", then "delete it" → "yes".
6. `/deleteaccount` removes everything DocVault stored. Your Drive files stay.

## WhatsApp (phase 2)

Once Meta approves your business verification: Meta app → WhatsApp → Configuration → Webhook URL `$PUBLIC_BASE_URL/webhooks/whatsapp`, verify token = `WHATSAPP_VERIFY_TOKEN`, subscribe to `messages`. A user who signs in with the same Google account on Telegram and WhatsApp sees the same documents in both.

## Tests

Tests need a local Postgres database named `docvault_test` (`createdb docvault_test`), or set `TEST_DATABASE_URL`.

```bash
uv run pytest
```
