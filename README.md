<h1 align="center">📁 DocVault</h1>

<p align="center">
  <b>A chat bot that files the documents you forward it in your own Google Drive, and sends them back when you ask in plain words ("electricity bill", "my passport").</b>
</p>

<p align="center">
  <a href="#local-setup"><b>Run it locally</b></a> ·
  <a href="#usage">Usage</a> ·
  <a href="#architecture">Architecture</a> ·
  <a href="#deployment">Deployment</a> ·
  <a href="#security-and-privacy">Security and privacy</a>
</p>

<p align="center">
  <a href="https://github.com/DhiranReddy/Agentic-DocVault/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/DhiranReddy/Agentic-DocVault/actions/workflows/ci.yml/badge.svg"></a>
  <img alt="Python" src="https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white">
  <img alt="FastAPI" src="https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white">
  <img alt="PostgreSQL" src="https://img.shields.io/badge/PostgreSQL-4169E1?logo=postgresql&logoColor=white">
  <img alt="Telegram" src="https://img.shields.io/badge/Telegram-bot-26A5E4?logo=telegram&logoColor=white">
  <img alt="Google Drive" src="https://img.shields.io/badge/Google_Drive-API-4285F4?logo=googledrive&logoColor=white">
  <img alt="Tests" src="https://img.shields.io/badge/tests-177-0a5c36">
</p>

<p align="center">
  <img src="docs/media/website.gif" width="900" alt="The DocVault website">
  <br><sub>The DocVault website, running locally.</sub>
</p>

---

## What DocVault is

Nobody installs anything. People message the bot on Telegram, connect their Google Drive once, and from then on every document they forward is named, filed in a folder in **their own Drive** and indexed for search. Asking for it later, in plain words, brings the file back.

> Designed and built by **Dhiran Reddy**, with contributions from **ReddyUgesh-Fullstack**.

## Product tour

<img src="docs/media/how-it-works.gif" width="900" alt="The website's how-it-works section: save, find, ask, share and reminders">

The website walks through what the bot does: save a document, find it later, ask what it says, share it safely, and get reminders before something expires or falls due. These are the site's illustrations of each feature, not recordings of real chats.

---

## Overview

End users don't install anything. They message the bot on Telegram or WhatsApp, connect their Google Drive
once, and then:

- **Save:** forward any document or photo. The AI names it, picks a folder under `DocVault/` in their Drive,
  uploads it, and indexes it for search.
- **Find:** ask in plain words, and the bot sends the file back. It handles follow-ups ("the older one",
  "both of them").
- **Ask:** "what's my car insurance policy number?" is answered from the document, with the file attached.
- **Organise:** rename, move, delete (with confirmation), and save named bundles ("my Visa documents").
- **Share:** share in Drive or email documents, but only after the user approves the exact draft in chat.
- **Remember:** get reminders 30, 7 and 1 days before a document expires or a bill is due.
- **Import:** pick files already in Drive, or forward documents by email.

Telegram is live. WhatsApp is phase 2 and needs Meta business verification.

## Architecture

```text
 Telegram / WhatsApp / Postmark email
                 │  webhooks (verified: secret header, HMAC signature or basic auth)
                 ▼
 ┌───────────────────────────── FastAPI app ─────────────────────────────┐
 │  dedupe update → store job in Postgres → run in background            │
 │                                                                       │
 │  chat handler ──► save pipeline: extract text / vision → AI metadata  │
 │       │                           → AI folder choice → Drive upload   │
 │       └────────► agent: LLM + tools over a private in-process MCP     │
 │                  session (search, send, read, rename, move, delete,   │
 │                  bundles, share/email drafts that need approval)      │
 └───────┬───────────────────────┬──────────────────────┬────────────────┘
         ▼                       ▼                      ▼
   PostgreSQL              Google Drive API      OpenAI-compatible LLM
   (index, jobs,           (the user's files,    (text + vision models)
    rate limits)            drive.file scope)
```

- **Stack:** Python 3.13, FastAPI, asyncpg and PostgreSQL (Neon works well), httpx, and the OpenAI SDK
  against any compatible endpoint.
- **Search:** Postgres full-text search plus trigram similarity for typos. There are no embeddings.
- **Agent tools:** discovered and called over a private, in-process MCP session (the official SDK's
  `MCPServer`).
  - Each conversation is bound to its own trusted user and chat, and no public MCP endpoint is exposed.
  - Tool arguments are checked against their schemas, but the model can still pick the wrong tool.
- **Durable jobs:** incoming messages, emails and imports are stored in Postgres before they run, so a
  restart doesn't lose them (see [Operations](#operations)).
- **Storage:** file bytes are never kept. They go straight to the user's Drive.

## Project structure

```text
app/
  main.py                 FastAPI app, webhooks, and chat orchestration
  pages.py                Public home, privacy policy, and terms pages
  core/                   Settings, structured logging, security headers
  database/               PostgreSQL pool and ordered SQL migrations
  services/               Auth, documents, extraction, filing, agent, jobs, reminders
  integrations/           Google Drive, LLM, email, and admin-alert clients
  channels/               Telegram, WhatsApp, and inbound-email adapters
config/                   Local secrets file, config.yaml (git-ignored)
scripts/                  Operational checks (search accuracy, reply time)
tests/                    Automated tests and test helpers
docs/                     Design specification and implementation plan
.github/workflows/ci.yml  Tests against Postgres and a Docker build on every push
Dockerfile                Production image
```

## Prerequisites

| Requirement | Notes |
|---|---|
| Python 3.13 and [uv](https://docs.astral.sh/uv/) | `pip install -r requirements.txt` also works |
| PostgreSQL 14+ | Local or hosted, e.g. [Neon](https://neon.tech). The `pg_trgm` extension must be available |
| A Telegram bot | [@BotFather](https://t.me/BotFather) → `/newbot` |
| A Google Cloud project | OAuth client and Drive API; see [Google Cloud setup](#3-google-cloud-setup) |
| An OpenAI-compatible LLM | It needs one model that supports tool calling and one that accepts images |
| A public HTTPS URL | Telegram only calls HTTPS webhooks. Locally, use `cloudflared` or `ngrok` |

## Local setup

### 1. Install

```bash
git clone https://github.com/DhiranReddy/Agentic-DocVault.git
cd Agentic-DocVault
uv sync
```

### 2. Create the database

Create the database yourself. The app never creates databases, only tables.

```bash
createdb docvault
psql -d docvault -c "create extension if not exists pg_trgm"   # only if the app's DB user can't create extensions
```

Migrations run automatically each time the server starts (see [Database migrations](#database-migrations)).

### 3. Google Cloud setup

1. In [console.cloud.google.com](https://console.cloud.google.com), create a project.
2. Go to **APIs & Services → Library** and enable the **Google Drive API**.
3. Set up the **OAuth consent screen**: choose **External** and add the scopes `openid`, `email` and
   `.../auth/drive.file`. While it's in **Testing**, add yourself and your testers as test users.
4. Go to **Credentials → Create OAuth client ID → Web application** and set the authorized redirect URI to
   `$PUBLIC_BASE_URL/auth/google/callback`.
5. Put the client ID in `.env` (`GOOGLE_CLIENT_ID`) and the client secret in `config/config.yaml`.

To support `/import` (picking files already in Drive):

6. Enable the **Google Picker API**.
7. Go to **Credentials → Create credentials → API key**. Restrict it to *HTTP referrers*
   `$PUBLIC_BASE_URL/*` and to the Google Picker API. This is `google.api_key`.
8. `GOOGLE_APP_ID` is the **project number**, shown under Project info on the console home page.

`drive.file` lets the app see only the files it created plus the ones the user picks in `/import`. Because of
that, Google doesn't require a security assessment.

### 4. Configure

```bash
cp .env.example .env    # non-secret settings
```

Create `config/config.yaml` for the secrets, using the template in [Configuration](#configuration), and fill
in both files. Only the database URL is needed for the server to start.

### 5. Run

```bash
uv run uvicorn app.main:app --reload --port 8000
```

In another terminal, expose the server over HTTPS:

```bash
cloudflared tunnel --url http://localhost:8000     # or: ngrok http 8000
```

Set `PUBLIC_BASE_URL` in `.env` to the printed URL, add the same URL to the Google redirect URI, and restart
the server. Then register the Telegram webhook, substituting your bot token and webhook secret:

```bash
curl "https://api.telegram.org/bot$TELEGRAM_BOT_TOKEN/setWebhook" \
  --form-string "url=$PUBLIC_BASE_URL/webhooks/telegram" \
  --form-string "secret_token=$TELEGRAM_WEBHOOK_SECRET"
```

Check that `http://localhost:8000/healthz` returns `{"ok": true}`.

### 6. Try it

1. Message your bot. It replies with a **Connect** link. Sign in with Google and leave the Google Drive box ticked.
2. The page says "Almost done". Tap **Finish in Telegram**, which sends a one-time code from your own chat,
   and the bot says "Connected!". This stops someone who is forwarded your sign-in link from getting your
   documents.
3. Forward a PDF bill and a phone photo of a document. The bot tells you where each one was saved.
4. Ask "electricity bill" and the file comes back. Try "rename it to Power Bill", then "delete it" and reply "yes".
5. `/deleteaccount`, then `/deleteaccount confirm`, removes everything DocVault stored. Your Drive files stay.

## Configuration

Settings come from four places. If a value is set in more than one, the first one here wins:

| Priority | Source | Used for |
|---|---|---|
| 1 | Environment variables | Production and Docker; can set **any** setting, including secrets |
| 2 | `.env` in the folder the server starts in | Local development (copy [`.env.example`](.env.example)) |
| 3 | `config/config.yaml` | Secrets only |
| 4 | Defaults in [`app/core/config.py`](app/core/config.py) | Everything that isn't a secret |

- **Git and Docker:** `config/config.yaml` and `.env` are git-ignored and never copied into the Docker image.
- **Unset values:** a blank value counts as not set, and so does a value wrapped in `"<...>"`, which is a
  placeholder. Replace the whole value, brackets included.
- **YAML mistakes:** a misspelled section or key, or a non-secret setting in the YAML, stops the server at
  startup with an error naming it.
- **Other file locations:** `CONFIG_FILE` and `ENV_FILE` point at a different secrets file or `.env`. Setting
  either to an empty string turns that file off.

At startup the server logs a `setting_missing` event for each required setting that is empty. The event
names the setting, never its value. Only a missing database URL stops the server. Anything else is a
warning, and the features that need it won't work until it's set.

### Secrets: `config/config.yaml`

```yaml
database:
  url: "postgresql://user:password@localhost:5432/docvault"   # DATABASE_URL (required)

security:
  fernet_key: ""        # FERNET_KEY (required): encrypts Drive tokens; generate once, never change
  cron_secret: ""       # CRON_SECRET (required): sent as X-Cron-Secret to POST /cron/daily

telegram:
  bot_token: ""         # TELEGRAM_BOT_TOKEN (required): from @BotFather
  webhook_secret: ""    # TELEGRAM_WEBHOOK_SECRET (required): letters, digits, _ and - only

google:
  client_secret: ""     # GOOGLE_CLIENT_SECRET (required)
  api_key: ""           # GOOGLE_API_KEY: for /import, restricted to the Picker API and $PUBLIC_BASE_URL/*

llm:
  api_key: ""           # LLM_API_KEY (required)

whatsapp:               # optional
  token: ""             # WHATSAPP_TOKEN: permanent System User token
  app_secret: ""        # WHATSAPP_APP_SECRET: Meta app → Settings → Basic
  verify_token: ""      # WHATSAPP_VERIFY_TOKEN: random string, also entered in Meta

postmark:               # optional
  webhook_secret: ""    # POSTMARK_WEBHOOK_SECRET: URL-safe random string
  server_token: ""      # POSTMARK_SERVER_TOKEN: enables outbound email
```

Generate the random values once:

```bash
# FERNET_KEY: never change it after users connect, or they must all reconnect Google Drive
uv run python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
# CRON_SECRET, TELEGRAM_WEBHOOK_SECRET, WHATSAPP_VERIFY_TOKEN, POSTMARK_WEBHOOK_SECRET
uv run python -c "import secrets; print(secrets.token_urlsafe(32))"
```

### Settings: environment variables or `.env`

| Variable | Default | Description |
|---|---|---|
| `LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR` or `CRITICAL` |
| `PUBLIC_BASE_URL` | — | **Required.** Public https URL of the server, no trailing slash |
| `TELEGRAM_BOT_USERNAME` | — | **Required.** Bot username without the `@` |
| `GOOGLE_CLIENT_ID` | — | **Required.** Google Cloud OAuth client ID |
| `LLM_BASE_URL` | `https://integrate.api.nvidia.com/v1` | Any OpenAI-compatible endpoint |
| `LLM_MODEL` | — | **Required.** A model that supports tool calling |
| `LLM_VISION_MODEL` | — | **Required.** A model that accepts images (photos and scanned PDFs) |
| `LLM_EXTRA_BODY` | — | Optional JSON added to every LLM request. For NVIDIA Nemotron models use `{"chat_template_kwargs": {"enable_thinking": false}}`: without it they "think" for about 8 s before each answer |
| `OPERATOR_NAME` | — | Person or company shown on `/privacy` and `/terms` |
| `CONTACT_EMAIL` | — | Support address shown on the public pages |
| `ADMIN_TELEGRAM_CHAT_ID` | — | Your Telegram chat ID; server errors are sent there (at most one a minute). Ask [@userinfobot](https://t.me/userinfobot) |
| `GOOGLE_APP_ID` | — | For `/import`: the Cloud project **number** |
| `WHATSAPP_PHONE_NUMBER_ID` | — | For WhatsApp: Meta app → WhatsApp → API Setup |
| `WHATSAPP_DISPLAY_NUMBER` | — | For WhatsApp: digits with country code, e.g. `919876543210` |
| `WHATSAPP_REMINDER_TEMPLATE` | — | Optional approved template with one body variable. Without it, WhatsApp-only users get reminders only within 24 hours of their last message |
| `POSTMARK_INBOUND_ADDRESS` | — | For email in: `abc123@inbound.postmarkapp.com` |
| `POSTMARK_FROM_EMAIL` | — | For email out: a verified sender |
| `FORWARDED_ALLOW_IPS` | `127.0.0.1` | Docker only, read by Uvicorn: proxies whose `X-Forwarded-*` headers are trusted. See [Reverse proxy](#reverse-proxy) |

## Usage

### Chat commands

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
| `/deleteaccount` | asks to confirm, then `/deleteaccount confirm` removes everything DocVault stored; your Drive files stay |

To show these in Telegram's menu, register them with BotFather (`/setcommands`).

### Filing

The AI picks a folder inside `DocVault` from:

- the masked document description and a text excerpt;
- the user's recent chat messages;
- the names of the user's existing indexed folders.

It can reuse a folder or suggest a new one. If it can't choose for a chat upload, the bot asks. Reply with a
folder path, `.` for the root, or `/cancel` within 15 minutes; nothing is uploaded until then. If no folder
can be chosen for an emailed attachment, send the file in chat instead.

### Sharing and email approval

The bot shows a preview in the same Telegram or WhatsApp chat before anything is sent:

- **What it shows:** the recipient, the message, and up to 10 selected documents. Email previews include
  the subject; Drive sharing previews show the access level.
- **Approving:** reply **yes** to approve exactly that draft, or **no** to cancel. To change it, cancel and
  make a new request. Drafts expire after 15 minutes.
- **Limits:** email attachments are limited to 7 MiB in total. Drive sharing sends a separate Google
  notification for each document.
- **Unconfirmed deliveries:** if a delivery can't be confirmed, check with the recipient or in Drive before
  trying again.

### Email (Postmark)

Inbound email uses [Postmark](https://postmarkapp.com). It's free at low volume and doesn't need your own domain.

1. In Postmark, go to **Servers → your server → Inbound** and copy the inbound address into
   `POSTMARK_INBOUND_ADDRESS`.
2. Set the inbound webhook URL to `https://postmark:<postmark.webhook_secret>@<your host>/webhooks/email`.
3. In the chat, `/email` gives each user a personal address (`abc123+<code>@inbound.postmarkapp.com`).
   Attachments emailed there are saved; inline logos are skipped.

For outbound email, set `postmark.server_token` and `POSTMARK_FROM_EMAIL` (a verified sender). Users can then
ask, for example, "email my passport to friend@example.com".

### WhatsApp (phase 2)

Once Meta approves your business verification:

1. In your Meta app, go to **WhatsApp → Configuration**.
2. Set the webhook URL to `$PUBLIC_BASE_URL/webhooks/whatsapp` and the verify token to
   `whatsapp.verify_token`.
3. Subscribe to `messages`.

Someone who signs in with the same Google account on Telegram and WhatsApp sees the same documents in both.

## Testing

The tests need a Postgres database named `docvault_test`. Create it yourself, or point `TEST_DATABASE_URL` at
another one.

```bash
createdb docvault_test
uv run pytest
```

The tests ignore your `.env` and `config/config.yaml`. GitHub Actions runs the same suite against a throwaway
Postgres, and builds the Docker image, on every push and pull request.

## Deployment

The `Dockerfile` builds a production image that runs on any container host, such as Fly, Railway, Render or
Cloud Run. The host provides `$PORT`.

1. **Database.** Create the production database (and `pg_trgm`, if the app user can't create extensions).
2. **Configuration.** Provide every secret and setting from [Configuration](#configuration), either as
   environment variables in the host's secret store, or by mounting the secrets file at
   `/app/config/config.yaml`. The image contains neither `.env` nor `config/config.yaml`.
3. **Proxy headers.** Set `FORWARDED_ALLOW_IPS`; see [Reverse proxy](#reverse-proxy).
4. **Deploy and check.** Open `/healthz`, `/`, `/privacy` and `/terms`. The first start runs all migrations.
5. **External services.** Point everything at the new URL:
   - the Google OAuth redirect URI (`$PUBLIC_BASE_URL/auth/google/callback`);
   - the Picker API key's allowed address (`$PUBLIC_BASE_URL/*`);
   - the Telegram webhook (run `setWebhook` again);
   - the Postmark inbound webhook and the Meta webhook, if you use them.
6. **Daily job.** Schedule this once a day, for example at 03:00, with cron, GitHub Actions or cron-job.org.
   It sends reminders and clears out expired sign-in links, drafts and rate-limit rows.

   ```bash
   curl -X POST "$PUBLIC_BASE_URL/cron/daily" -H "X-Cron-Secret: $CRON_SECRET"
   ```

7. **LLM.** Before real users arrive, switch to a paid endpoint, since NVIDIA's free catalog is for evaluation
   only. Any OpenAI-compatible provider works, and only the settings change. Choose one whose terms say API
   data isn't used for training, because the privacy page promises that.

### Reverse proxy

The app adds security headers to every response, including HSTS on HTTPS requests. Uvicorn trusts
`X-Forwarded-*` headers only from the addresses in `FORWARDED_ALLOW_IPS` (default `127.0.0.1`).

- **When to use `*`:** set it to `*` only when the platform proxy overwrites these headers and is the only
  way to reach the container. That's true on Fly, Railway and Render. Otherwise, list the proxy's addresses.
- **If it's wrong:** the app sees `http` instead of `https` and leaves out HSTS.
- **Upgrading an existing deploy:** add `FORWARDED_ALLOW_IPS=*`, which the image used to hard-code.

The Content Security Policy limits framing, base URLs and plugins, but not scripts, so that Google Picker
keeps working. It is not a full defence against cross-site scripting.

## Operations

### Health and monitoring

- **Uptime:** `GET /healthz` returns `{"ok": true}`. Point your uptime monitor at it.
- **Error alerts:** set `ADMIN_TELEGRAM_CHAT_ID` to receive server errors in Telegram, at most one a minute.

### Logging

Logs are JSON lines on stdout. They are built to keep user data out:

- **Fields:** every line starts with `level` and a UTC `timestamp`.
- **Tracing:** each HTTP request gets an `X-Request-ID`, which also tags the background work it starts.
- **Left out:** request bodies, query strings, document contents, file names, recipients and exception
  messages. Stack traces contain only function names and line numbers.
- **Third-party messages:** these are replaced with a generic event so provider data doesn't leak.
- **Access logs:** Uvicorn's are turned off in favour of these request logs.

Set the log retention period on your hosting platform.

### Background jobs and rate limits

- **Jobs:** chat messages, inbound emails and Drive imports are stored as jobs in Postgres before they run.
  - A running job renews its claim every minute, and the row is deleted when the job finishes.
  - If the server dies mid-job, the job is retried about 10 minutes later, up to 3 attempts. A retried
    message can occasionally get a late or repeated reply.
- **Rate limits:** each connected user can send 30 messages a minute. A chat that hasn't connected gets at
  most 5 replies a minute. Both limits are kept in Postgres, so they hold across several instances.

### Database migrations

- **When they run:** every time the server starts, it applies any SQL files in `app/database/migrations/`
  that haven't run on that database yet. They run in order, once each, under an advisory lock, so several
  instances can start at the same time safely.
- **Changing the schema:** add a new file named `NNN_description.sql`. Never edit a file that has already run.

### Backups

Turn on point-in-time restore (Neon) or regular `pg_dump` backups. Documents themselves live in users' Drives.

### Measuring success

`scripts/check_success.py` checks the targets from the design spec:

```bash
uv run python scripts/check_success.py search cases.json    # right document first for ≥ 80% of real queries
uv run python scripts/check_success.py latency logs.jsonl   # text replies p50 < 5 s, p95 < 10 s
```

The script's docstring shows the `cases.json` format. The latency check reads the exported app logs.

## Security and privacy

- **Webhooks:** each request is verified with a secret header (Telegram), an HMAC signature (WhatsApp) or
  basic auth (Postmark). Duplicate deliveries are ignored.
- **Linking:** a chat is linked only when it sends the one-time code itself, so a forwarded sign-in link
  can't hand over someone's vault.
- **Isolation:** every query and tool call is scoped server-side to the user linked to that chat. The model
  never supplies a user ID.
- **Tokens:** Google refresh tokens are encrypted with `FERNET_KEY`. Secrets live only in
  `config/config.yaml` or environment variables.
- **Masking:** Aadhaar, PAN, Indian passport and 16-digit card numbers are masked to their last 4 digits
  before anything is stored. The AI model reads the original document, but only the masked copy is saved.
- **Approval:** nothing is shared or emailed until the user approves the exact draft in the same chat.
- **Deletion:** `/deleteaccount` deletes everything DocVault stored and revokes its Google access. The user's
  Drive files are not touched.
- **Public pages:** `/privacy` and `/terms` describe the stored data and the providers involved, and list only
  the ones you've configured.

## Launch checklist

1. **Domain:** point a domain you own at the service and set `PUBLIC_BASE_URL` to it.
2. **Public pages:** set `OPERATOR_NAME` and `CONTACT_EMAIL`. Have someone qualified review `/privacy` and
   `/terms` for your situation.
3. **Google:**
   - While the consent screen is in *Testing*, at most 100 listed test users can sign in, and their Drive
     access expires after 7 days.
   - Add the home page, privacy and terms URLs, a logo, and the domain (verified in Search Console).
   - Then **Publish app** and submit it for brand verification. `drive.file` doesn't need a security
     assessment.
4. **Telegram:** set the description, about text, profile photo and commands in BotFather. Share
   `https://t.me/<bot username>` or the button on your home page.
5. **WhatsApp:**
   - Complete Meta business verification.
   - Use a production number with an approved display name, and a permanent System User token.
   - Get the reminder template approved.
   - The home page shows a WhatsApp button once `whatsapp.token` and `WHATSAPP_DISPLAY_NUMBER` are set.
6. **Email:** if you use outbound email, ask Postmark to approve your account for sending to any address.
7. **Operations:** set up uptime monitoring, backups, log retention and the daily job.
8. **Quality:** run `scripts/check_success.py` with real queries and logs from your test users.

## Troubleshooting

| Symptom | Likely cause and fix |
|---|---|
| Startup logs `setting_missing` with `reason` naming a setting | That setting is empty. A `"<...>"` placeholder in `config/config.yaml` counts as empty: remove the angle brackets and put in the real value. A missing `database_url` stops the server |
| Startup logs `database_startup_failed` with `InvalidPasswordError` | Wrong user or password in `database.url`, or the URL is empty, so the server tried `localhost` with your login name |
| Server stops at startup with `unknown section` or `unknown key` | A typo, or a non-secret setting, in `config/config.yaml`. See [Configuration](#configuration) |
| `permission denied to create extension "pg_trgm"` | Run `create extension pg_trgm` once as a database superuser, then restart |
| Telegram messages get no reply | Re-run `setWebhook` with the current `PUBLIC_BASE_URL`. A `403` in the logs means `TELEGRAM_WEBHOOK_SECRET` doesn't match the webhook |
| Google shows `redirect_uri_mismatch` | Add `$PUBLIC_BASE_URL/auth/google/callback` to the OAuth client exactly, with no trailing slash |
| Users are asked to reconnect after a week | The consent screen is still in Testing. Publish it (see the [Launch checklist](#launch-checklist)) |
| Every user must reconnect after a deploy | `FERNET_KEY` changed. Restore the original key |
| No `Strict-Transport-Security` header in production | `FORWARDED_ALLOW_IPS` doesn't include your proxy (see [Reverse proxy](#reverse-proxy)) |
| `/import` or `/email` says "isn't set up on this server" | Set `GOOGLE_APP_ID` and `google.api_key`, or `POSTMARK_INBOUND_ADDRESS` |

## Further reading

- [Design specification](docs/superpowers/specs/2026-12-08-docvault-design.md): goals, data model and decisions
- [Implementation plan](docs/superpowers/plans/2026-12-08-docvault.md)
