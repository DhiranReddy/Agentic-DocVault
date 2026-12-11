# DocVault

A chat bot that saves the documents you forward it into **your own Google Drive**, and sends them back when you ask in plain words ("electricity bill", "my passport").

## Project structure

```text
app/
  main.py                 FastAPI app, webhooks, and chat orchestration
  pages.py                Public home, privacy policy, and terms pages
  core/                   Runtime configuration and shared application settings
  database/               PostgreSQL pool and ordered SQL migrations
  services/               Authentication, document, extraction, jobs, and chat use cases
  integrations/           Google Drive, LLM, email, and alert provider clients
  channels/               Telegram, WhatsApp, and inbound-email adapters
tests/                    Automated tests and test helpers
scripts/                  Operational checks (search accuracy, reply time)
docs/                     Design specifications and project notes
.github/workflows/ci.yml  Tests against Postgres and a Docker build on every push
```

The repository is backend-only. End users don't install anything: they message the bot in Telegram or
WhatsApp. The server also serves a small public home page (`/`), privacy policy (`/privacy`) and terms
(`/terms`), which Google requires before the sign-in screen can be published.

- Telegram works now. WhatsApp is phase 2.
- Python + FastAPI + Neon Postgres. The AI model can be any OpenAI-compatible endpoint (NVIDIA's free API during development).
- Chat tools are discovered and invoked over a private in-process MCP session using the
  official SDK's `MCPServer` (formerly FastMCP). Each conversation binds its own trusted
  user and chat context; no public MCP endpoint is exposed. Tool schemas are validated
  before calls, but the model's choice of tool is not guaranteed to be semantically correct.
  Sharing and email still require explicit approval in the originating chat.
- Design: [docs/superpowers/specs/2026-12-08-docvault-design.md](docs/superpowers/specs/2026-12-08-docvault-design.md)

## 1. Environment variables

Copy `.env.example` to `.env` and fill it in. `.env` is git-ignored, so never commit it.

| Variable | Where it comes from |
|---|---|
| `DATABASE_URL` | Neon dashboard → Connection string, e.g. `postgresql://user:pass@ep-xxx.neon.tech/docvault?sslmode=require` |
| `LOG_LEVEL` | Optional: `DEBUG`, `INFO` (default), `WARNING`, `ERROR`, or `CRITICAL` |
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
| `WHATSAPP_REMINDER_TEMPLATE` | Optional. Name of a Meta-approved template with one body variable, e.g. "Reminder from DocVault: {{1}}". Without it, WhatsApp-only users get reminders only within 24 hours of their last message |
| `CRON_SECRET` | Any random string. Your scheduler sends it to `/cron/daily` (see Deploy) |
| `ADMIN_TELEGRAM_CHAT_ID` | Optional. Your own Telegram chat ID; server errors get sent there (at most one a minute). Find it by messaging [@userinfobot](https://t.me/userinfobot) |
| `GOOGLE_API_KEY`, `GOOGLE_APP_ID` | For `/import` (step 2) |
| `POSTMARK_INBOUND_ADDRESS`, `POSTMARK_WEBHOOK_SECRET` | For forwarding docs by email (see Email) |
| `POSTMARK_SERVER_TOKEN`, `POSTMARK_FROM_EMAIL` | Optional; enables outbound document email from chat |
| `OPERATOR_NAME` | Who runs the service (person or company), shown on the privacy and terms pages |
| `CONTACT_EMAIL` | Support address shown on the public pages; Google's consent screen asks for one too |
| `FORWARDED_ALLOW_IPS` | Docker only. Proxy addresses whose `X-Forwarded-*` headers are trusted (default `127.0.0.1`); see Deploy |

## 2. Google Cloud setup (one time)

1. [console.cloud.google.com](https://console.cloud.google.com) → create a project.
2. APIs & Services → Library → enable **Google Drive API**.
3. OAuth consent screen → External → add scopes `openid`, `email`, `.../auth/drive.file`. While it's in **Testing**, add your own Google account (and your testers') as test users.
4. Credentials → Create OAuth client ID → **Web application** → Authorized redirect URI: `$PUBLIC_BASE_URL/auth/google/callback`.
5. Copy the client ID and secret into `.env`.

For `/import` (picking files already in Drive):

6. APIs & Services → Library → enable **Google Picker API**.
7. Credentials → Create credentials → **API key**. Restrict it to *HTTP referrers* `$PUBLIC_BASE_URL/*` and to the Google Picker API. That's `GOOGLE_API_KEY`.
8. `GOOGLE_APP_ID` is the **project number** (Cloud console home page → Project info).

`drive.file` means the app can only see files it created itself, plus the ones you pick in `/import`. Because of that, Google doesn't require a security audit before you publish.

## 3. Run locally

```bash
uv sync
set -a; source .env; set +a
uv run uvicorn app.main:app --reload --port 8000
```

Create the Postgres database yourself (for example `createdb docvault`) and point `DATABASE_URL` at it.
Every time the server starts, it applies any migrations in `app/database/migrations/` that haven't run on
that database yet, in order, so tables are created and upgraded automatically.
Alternatively, `pip install -r requirements.txt` installs the pinned direct runtime and test
dependencies. After dependency changes, run `uv lock --upgrade` and update the direct pins in
`requirements.txt` to match `uv.lock`.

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
4. The AI chooses a folder under `DocVault` using the document, your instructions, and existing indexed folders.
   The bot tells you the saved location. If it cannot choose, it asks you for a folder before saving.
5. Ask "electricity bill" and the file comes back. Try "rename it to Power Bill", then "delete it" → "yes".
6. `/deleteaccount` removes everything DocVault stored. Your Drive files stay.

## 5. Commands

| Send | What happens |
|---|---|
| any document or photo | AI chooses a Drive folder, saves the file, and indexes it |
| "electricity bill", "my passport and PAN" | the bot finds and sends them |
| "what's my car insurance policy number?" | answered from the document's text, with the document attached |
| "save my passport, photo and bank statement as Visa" / "send my Visa bundle" | bundles |
| "save it in Taxes/2026" in the file caption | asks the AI to use that Drive folder |
| "move my passport to Identity/2026" | moves it and updates the location index |
| "share my passport with friend@example.com" | previews a Drive sharing request; grants access only after approval |
| "email my passport and resume to friend@example.com" | previews a message and attachments; sends only after approval |
| `/import` | pick files already in your Google Drive (Google asks you to sign in again) |
| `/email`, `/email new` | your personal forwarding address (or a new one) |
| `/reminders off`, `/reminders on` | expiry and due-date reminders, 30, 7 and 1 days before |
| `/connect` | a fresh link to (re)connect Google Drive |
| `/deleteaccount` | removes everything DocVault stored; your Drive files stay |

To show these in Telegram's menu, register them with BotFather (`/setcommands`).

Government ID and card numbers (Aadhaar, PAN, passport, 16-digit cards) are masked to their last 4 digits before anything is stored. The AI model reads the full document, but only the masked copy goes in the database.

## 6. Deploy

The `Dockerfile` works on Render, Fly and Railway. They all set `$PORT`.

The app adds security headers to HTTP responses, including HSTS for HTTPS requests.
The Docker image trusts `X-Forwarded-*` headers only from `FORWARDED_ALLOW_IPS` (default
`127.0.0.1`). Behind a platform proxy, set it to the proxy's addresses, or to `*` only when that proxy
overwrites these headers and is the sole way to reach the container (true on Render, Fly and Railway).
Otherwise the app sees `http` instead of `https` and skips HSTS.
**Upgrading an existing deploy:** add `FORWARDED_ALLOW_IPS=*`, which the image used to hard-code.
The Content Security Policy limits framing, base URLs, and plugins
but does not restrict scripts, so Google Picker and the API documentation continue to
work; it is not a full script-level XSS defense.

Logs are JSON lines on stdout, starting with `level` and a UTC `timestamp`. HTTP requests
receive an `X-Request-ID` used to correlate background work. Logs omit request bodies,
query strings, document contents, filenames, recipients, and exception messages; stack
frames contain function names and line numbers only. Third-party log messages are replaced
with a generic event to avoid leaking provider data. Uvicorn access logging is disabled
in the Docker command in favor of these request logs. Configure log retention in your
hosting platform. Optional admin Telegram alerts use the same sanitized format.

Incoming messages, forwarded emails and Drive imports are stored as jobs in Postgres before they run,
and deleted when they finish. If the server restarts mid-job, the job is retried about 10 minutes
later (up to 3 attempts), so a retried message can occasionally get a late or repeated reply.
The per-user rate limit (30 messages a minute) is also kept in Postgres, so it holds across instances.

1. Create a web service from this repo with the Dockerfile, and add every variable from `.env`.
2. Set `PUBLIC_BASE_URL` to the service URL. Update the Google redirect URI and the API-key referrer, then run the `setWebhook` command again.
3. Call the daily job once a day. On Render, add a Cron Job (`0 3 * * *`); anywhere else, use GitHub Actions or cron-job.org:
   ```bash
   curl -X POST "$PUBLIC_BASE_URL/cron/daily" -H "X-Cron-Secret: $CRON_SECRET"
   ```
   It sends reminders and clears out expired sign-in links.
4. Before real users, switch `LLM_*` to a paid endpoint. NVIDIA's free catalog is for evaluation only. Any OpenAI-compatible provider works; only the env vars change. Pick one whose terms say API data isn't used for training, since the privacy page promises that.

**Database changes:** add a new file `app/database/migrations/NNN_description.sql`. It runs once, in order, at startup. Never edit a file that has already run.

## Launch checklist

To open the bot to the public:

1. **Domain.** Point a domain you own at the service and set `PUBLIC_BASE_URL` to it. Set `OPERATOR_NAME`
   and `CONTACT_EMAIL`, then check `/`, `/privacy` and `/terms`, and have someone qualified review the
   privacy and terms text for your situation.
2. **Google.** While the OAuth consent screen is in *Testing*, only listed test users (up to 100) can sign
   in and their Drive access expires after 7 days. On the consent screen, add the home page, privacy
   policy and terms URLs, the logo, and the domain (verified in Search Console), then **Publish app** and
   submit for brand verification. `drive.file` doesn't need a security assessment.
3. **Telegram.** In BotFather, set the description, about text, profile photo and commands (`/setcommands`).
   Share `https://t.me/<bot username>` or the button on your home page.
4. **WhatsApp.** Complete Meta business verification, add a production number with an approved display
   name, use a permanent System User token, and get the reminder template approved. The home page shows
   a WhatsApp button once `WHATSAPP_TOKEN` and `WHATSAPP_DISPLAY_NUMBER` are set.
5. **Email (optional).** Request Postmark account approval to send to any address.
6. **Operations.** Monitor `/healthz` for uptime, keep Neon backups (point-in-time restore), and set log retention.
7. **Check the success criteria** with real test users, using `scripts/check_success.py`:
   - `search cases.json`: does the right document rank first for at least 80% of real queries?
   - `latency logs.jsonl`: are text replies under 5 s (p50) and 10 s (p95)? Export the app logs first.

   The script's docstring shows the `cases.json` format.

## Email

Uses [Postmark](https://postmarkapp.com) inbound, which is free for low volume and needs no domain of your own.

1. Postmark → Servers → your server → Inbound. Copy the inbound address (`abc123@inbound.postmarkapp.com`) into `POSTMARK_INBOUND_ADDRESS`.
2. Set the inbound webhook URL to `https://postmark:$POSTMARK_WEBHOOK_SECRET@<your host>/webhooks/email`.
3. In the chat, send `/email` to get your personal address (`abc123+<code>@inbound.postmarkapp.com`). Forward bills there and the attachments are saved; inline logos are skipped.

For outbound email, set `POSTMARK_SERVER_TOKEN` to the server API token and `POSTMARK_FROM_EMAIL` to a verified sender. Then ask the bot, for example: `email my passport to friend@example.com`.

The bot previews the recipient, message, and up to 10 selected documents in the originating
Telegram or WhatsApp chat. Email previews include the subject; Drive previews show the access
level. Reply **yes** to approve exactly that draft or **no** to cancel. To change it, cancel
and make a new request. Drafts expire after 15 minutes. Email attachments are limited to
7 MiB total. Drive sharing sends a separate Google notification for each document. If a
delivery cannot be confirmed, check with the recipient or Drive before trying again.

The AI drafts the message and selects documents based on the chat request; no external delivery
happens before approval. Folder selection also uses an AI model: it receives the masked document
description and text excerpt, recent user chat messages, and the user's existing indexed folder
names. It can reuse a folder or suggest a new one inside `DocVault`; the `drive.file` scope does
not expose arbitrary Drive folders. If selection fails for a chat upload, reply with only a folder
path, `.` for the root, or `/cancel` within 15 minutes. No file is uploaded until then. For an
email attachment whose folder cannot be chosen, send the file in chat to select a folder.

## WhatsApp (phase 2)

Once Meta approves your business verification: Meta app → WhatsApp → Configuration → Webhook URL `$PUBLIC_BASE_URL/webhooks/whatsapp`, verify token = `WHATSAPP_VERIFY_TOKEN`, subscribe to `messages`. A user who signs in with the same Google account on Telegram and WhatsApp sees the same documents in both.

## Tests

Tests need a local Postgres database named `docvault_test` (`createdb docvault_test`), or set `TEST_DATABASE_URL`.

```bash
uv run pytest
```

GitHub Actions runs the same tests against Postgres, and builds the Docker image, on every push and pull request.
