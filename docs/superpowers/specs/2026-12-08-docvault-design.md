# DocVault: design

Date: 2026-12-08 · Status: draft, awaiting approval

## Intent

People receive important documents in chat (bills, tickets, certificates, IDs) and lose track of them. Finding one later means scrolling through chats and folders. DocVault is a chat bot: you forward a doc to it once, it files the doc in **your own Google Drive**, and later you type "electricity bill" and get the file back in seconds.

The product is retrieval. Storage is only the means to it.

## Goals (v1)

- Forward or upload a doc → it is saved to the user's Drive under a clear name, and the bot confirms.
- Ask in plain words → the bot sends the right file back, usually in under 5 seconds.
- Follow-ups work: "both of them", "no, the older one", "rename it", "delete that".
- One account works from several chat apps: a doc saved via Telegram can be fetched via WhatsApp.
- Channels: **Telegram first** (build and test), **WhatsApp second** (public launch). The user base mostly receives docs on WhatsApp.

## Non-goals (v1)

- Finding docs already in the user's Drive that weren't sent through the bot. Later this comes through Google's file picker, or through full Drive access after Google's security audit.
- Answering questions about a doc's contents ("what's the due date?"). The bot fetches files only.
- Cloud providers other than Google Drive. Keep storage code in one module so OneDrive or Dropbox can be added later.
- Discord, Slack, a web dashboard, shared or family vaults.

## Anti-goals (failure even if it "works")

- The bot says "Saved" but the file isn't in Drive. **Confirm only after the Drive upload succeeds.**
- A doc gets sent to the wrong person. Every query is scoped to the user linked to the chat identity that sent the message.
- Replies feel slow (about 10 seconds or more for a fetch).

## Constraints

- Python, FastAPI, Neon Postgres.
- Google Drive scope `drive.file` only (plus `openid email`). This needs no restricted-scope security audit, and the app can see only files it created.
- Telegram bots can download files up to 20 MB. WhatsApp Cloud API needs Meta business verification, so apply now; it takes 1–2 weeks.
- LLM: the NVIDIA API catalog is free but documented as a trial for evaluation and prototyping, with rate limits around 40 requests/min. **Use it for development; choose a paid endpoint before public launch** (see Open decisions).

## Approaches considered

1. **Search pipeline, no agent.** One LLM call turns the message into search terms, then Postgres search, then send. Fastest and cheapest, but it can't handle follow-ups, multiple docs or corrections.
2. **Tool-using agent in the FastAPI app.** ← **Chosen.** The LLM gets a small set of tools and decides what to call. It handles follow-ups, and replies take about 2–5 seconds.
3. **Anthropic Managed Agents.** Rejected: a hosted container per session adds latency and runtime cost to short chat turns, and the tools need per-user Drive tokens that live in our backend anyway.

## Design

### Components

One FastAPI service plus Neon. No queue and no separate worker in v1.

| Route | Purpose |
|---|---|
| `POST /webhooks/telegram` | Telegram updates. Verify the `X-Telegram-Bot-Api-Secret-Token` header. |
| `POST /webhooks/whatsapp` (+ `GET` verify) | Phase 2. Verify `X-Hub-Signature-256`. |
| `GET /auth/google/start?t=<link_token>` | Starts Google OAuth for a chat identity. |
| `GET /auth/google/callback` | Finishes OAuth, links the identity, and tells the user in chat "Connected". |

Each channel is one small adapter with four functions: parse incoming → `{channel, external_id, text | file}`, download file, send text, send file. Everything after parsing is shared.

### Onboarding and linking

1. An unknown chat identity messages the bot. The bot creates a one-time `link_token` (random, expires in 15 minutes, tied to `channel + external_id`) and replies with the sign-in link.
2. The user signs in with Google and grants `drive.file`. The callback refuses if the Drive box was left unticked. It finds or creates the user by Google `sub` and stores the **encrypted** refresh token. **It does not link the chat that asked for the link**, because a sign-in link can be forwarded to someone else (phishing: the attacker's chat would get the victim's documents). Instead the page shows a one-time code (15 minutes, single use) and a "Finish in Telegram/WhatsApp" deep link (`t.me/<bot>?start=link_<code>`, `wa.me/<number>?text=link_<code>`). Whichever chat sends the code gets linked, and the bot replies "Connected!". *(Changed after code review, 2026-12-08.)*
3. Linking a second chat app uses the same flow. Signing in with the same Google account is what joins the two identities.
4. Create a `DocVault` folder in the user's Drive on first upload and store its ID.

### Saving a doc

1. The webhook receives a file. Reply "Got it, saving…" right away, return 200, and continue in a FastAPI `BackgroundTasks` task.
   *(ponytail: a task in flight is lost if the process restarts; move to a real queue once that actually costs users docs.)*
   *(2026-12-11: work is now stored in a Postgres `jobs` table before it runs and retried after a restart.)*
2. Download from the channel. Compute sha256. If the user already has that hash, reply "Already saved as <name>" and stop.
3. Extract:
   - PDF with a text layer → extract text with `pypdf`.
   - Scanned PDF (no text) → render the first 3 pages to images (`pypdfium2`) → vision model.
   - Image (jpg/png/webp) → vision model.
   - Any other type → save it, and index by filename and caption only.
4. One LLM call with the text or images returns JSON: `title`, `doc_type` (bill, id, ticket, certificate, receipt, contract, medical, other), `doc_date`, `issuer`, `summary` (one or two lines), `keywords`. Validate it; on failure fall back to the original filename.
5. Upload to Drive as `YYYY-MM <Title> - <Issuer>.<ext>`. **Only after Drive returns a file ID**, insert the `documents` row and reply "Saved: <title>".
6. Any failure → tell the user plainly ("Couldn't save that, please try again"). Never fail silently.
7. If Google rejects the refresh token (revoked or expired) → send a fresh sign-in link: "Your Drive got disconnected, reconnect here".

Builder's calls (minor): Telegram photos arrive compressed, so take the largest size; documents arrive as-is. A caption sent with the file is passed to extraction as a hint. Albums and multiple files are processed one by one, each with its own confirmation.

### Fetching (the agent)

On every text message from a linked user:

- Context: system prompt, the last 10 chat turns for that user (from `chat_messages`), the new message.
- Tools (all scoped server-side to the current `user_id`; the model never supplies a user ID):
  - `search_docs(query, doc_type?, date_from?, date_to?)` → up to 5 `{doc_id, title, doc_type, doc_date, issuer, summary}`
  - `send_doc(doc_id)` → downloads from Drive and sends through the channel the user is chatting on
  - `list_recent(limit=5)`
  - `rename_doc(doc_id, new_title)` → renames in Drive and the DB
  - `delete_doc(doc_id)` → moves the file to Drive trash and deletes the row. Calling it only arms a pending delete; code (not the model) replies "Delete <title>? (yes/no)" and a yes in the next message performs it.
- Behaviour: one clear match → send it. Several → a numbered list. None → say so and suggest `list_recent`.
- Loop cap: 5 tool rounds per message, then reply with what it has.
- The agent loop is hand-written (about 30 lines) on the OpenAI-compatible Python SDK. `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL` and `LLM_VISION_MODEL` come from env, so switching provider is a config change.

### Search

- `documents.search_tsv`: a generated `tsvector` over title (weight A), issuer and keywords (B), summary (C) and content text (D). GIN index.
- Query with `websearch_to_tsquery`, plus `pg_trgm` similarity on the title for typos. Rank by `ts_rank` with a small recency boost. Apply filters on `doc_type` and `doc_date`.
- No embeddings in v1: the agent can retry with synonyms ("rent agreement" → "lease"). *(ponytail: add pgvector if real queries miss in ways synonym retries don't fix.)*

### Data model (Neon)

```
users(id, google_sub UNIQUE, email, drive_refresh_token_enc, drive_folder_id, created_at)
chat_identities(channel, external_id, user_id → users, created_at, PRIMARY KEY(channel, external_id))
link_tokens(token PK, channel, external_id, expires_at, used_at)
documents(id, user_id → users, drive_file_id, title, mime, size, sha256, doc_type, doc_date, issuer,
          summary, keywords, content_text, source_channel, created_at, search_tsv GENERATED,
          UNIQUE(user_id, sha256))
chat_messages(id, user_id → users, role, content JSONB, created_at)
processed_updates(channel, update_id, PRIMARY KEY(channel, update_id))   -- webhook dedupe
```

### Security and privacy

- Refresh tokens are encrypted with Fernet (key in env). Secrets live only in env.
- Verify webhooks on every request. Ignore duplicate update IDs, since Telegram and WhatsApp retry.
- Doc text is untrusted input. The agent sees only `summary` and metadata, never full `content_text`, and its tools can touch only that user's docs. A malicious doc can at worst affect its own owner's vault.
- Per-user limit of roughly 30 messages a minute, so one user can't use up the LLM quota.
- What we store: metadata, summary and extracted text, for search. File bytes are never kept after upload. Tell users this in the sign-in reply.
- "/deleteaccount" removes all of the user's rows and revokes the Google token. Their Drive files remain theirs.

### WhatsApp (phase 2)

Uses the Cloud API: a webhook, media download through the Graph API (two calls: get URL, then download), and the send-document endpoint. Replies always go out within 24 hours of the user's own message, so no message templates are needed. Only the adapter is new; everything else is shared.

## Success criteria

- Fetch reply in under 5 s (p50) and under 10 s (p95).
- The right doc is in the bot's first reply for at least 8 of 10 real queries from test users.
- No doc confirmed as saved is ever missing from Drive.

## Open decisions

- **Production LLM** (before public launch): NVIDIA's paid or partner endpoints, Claude (for example Haiku 5.5 for extraction and Opus 5.5 for the agent), or another provider. Whichever it is, it needs a vision model and reliable tool calling. Because of the env-based config, this is a config change unless the chosen provider isn't OpenAI-compatible.

## Left to the builder

Hosting (any container host near the Neon region), Drive client library (`google-api-python-client` or `httpx`), Telegram library or raw Bot API, migration tool, exact prompts, and which NVIDIA catalog models to use (must support tool calling; the vision model must accept images).

## v1.1 additions (2026-12-08)

Built after v1, at the user's request. Two of these were v1 non-goals: answering from a doc's contents, and importing existing Drive files.

- **Review follow-ups.** One folder even for albums; unsupported media explained; docs removed in Drive are dropped from the vault; "Yes!" confirms; unconnected chats capped at 5 replies a minute; `/connect`; daily cleanup of stale rows.
- **ID masking.** Aadhaar, PAN, Indian passport and 16-digit card numbers are masked to the last 4 digits in everything stored (text, title, summary, keywords, caption). The model still sees the original.
- **Production.** Numbered SQL migrations under an advisory lock; Neon `-pooler` URLs disable asyncpg's statement cache; ERROR logs go to `ADMIN_TELEGRAM_CHAT_ID` (throttled, bot token redacted); Dockerfile.
- **Reminders.** `expires_on` is extracted (expiry or due date). `/cron/daily` reminds 30/7/1 days before, at most once per threshold, through the user's most recently used chat. WhatsApp outside 24h needs an approved template (`WHATSAPP_REMINDER_TEMPLATE`); without one it falls back to another chat or retries the next day. `/reminders on|off`.
- **Questions about a doc.** A `read_doc` tool gives the model up to 8,000 chars of the (masked) text. Any doc it read is attached to the answer, in code. The prompt treats the text as data; the damage injected text can do is limited to the owner's own vault, and deletes still need a code-checked "yes".
- **Email in.** Postmark inbound. Per-user address `<inbox>+<code>@…` (rotate with `/email new`), basic-auth webhook, deduped on MessageID, inline images and signatures skipped, at most 10 attachments, confirmations sent to the user's latest chat.
- **Drive import.** `/import` sends a link that re-runs Google sign-in (online access) and refuses a Google account other than the vault owner's. It then shows the Google Picker with an import-only code (separate `purpose`; it can't link a chat). Picked files are indexed in place: no upload. Google-native files, trashed files, files over 20 MB and duplicates are skipped.
- **Bundles.** `save_bundle` (case-insensitive name, replaced on save; other users' doc IDs ignored), `send_bundle`, `list_bundles`. Deleting a doc removes it from its bundles.

## Launch readiness (2026-12-11)

- **Durable jobs.** Chat updates, inbound emails and Drive imports are inserted into `jobs` (leased for 10 minutes, renewed every minute while running) before running and deleted when done. A loop in the app retries expired leases every minute, up to 3 attempts. Delivery is at-least-once: a retried message may get a late or repeated reply. Handler exceptions are not retried, because handlers already tell the user.
- **Shared rate limit.** The 30-per-minute user limit and 5-per-minute unlinked-chat limit use fixed one-minute windows in Postgres, so they hold across instances.
- **Public pages.** `/`, `/privacy` and `/terms` (needed for Google brand verification). The privacy page lists only the providers that are configured and names the LLM host.
- **Packaging.** GitHub Actions CI, and the image trusts forwarded headers only from `FORWARDED_ALLOW_IPS`.
- **Measuring success.** Every handled message logs `chat_message_handled` with `duration_ms`; `scripts/check_success.py` reports p50/p95 reply time from logs and first-result search accuracy from labelled queries.

## Filing, sharing and tools (2026-12-11)

Built on 2026-12-11 and written down here afterwards.

- **Folders.** After extraction, a second LLM call picks a folder under `DocVault/` (at most four levels; a folder the user names in the caption wins; existing folders preferred). Paths are validated, and a path containing an ID number is refused. **If no folder can be chosen, the file is saved in the `DocVault` root** and the reply says how to move it ("move <title> to Taxes/2026"). A save is never held back over a folder name; that would break "forward it once". `move_doc` moves a document later.
- **Sending to other people.** `prepare_delivery` drafts an email (Postmark, attachments up to 7 MiB in total) or a Drive share (reader or commenter, one recipient). Code shows the exact draft; only a "yes" in the same chat within 15 minutes sends it. Before sending, each document is checked again to make sure it hasn't changed. This is the one path where a document leaves its owner, so the model can only draft; it can't send. This protects against the anti-goal of a doc reaching the wrong person.
- **Pending confirmations live in Postgres** (`delivery_drafts`, `pending_deletes`), so a "yes" works whichever app instance receives it.
- **Tools.** The agent's tools are declared once as an in-process MCP server (`app/services/mcp_tools.py`), which gives JSON schemas the model's arguments are validated against. It costs about 5 ms per message.
- **Models (NVIDIA, as of 2026-12-11).** `LLM_MODEL=nvidia/nemotron-3.5-lightning-30b-a3b` (tool call in about 1 s). `LLM_VISION_MODEL=nvidia/nemotron-3.5-super-vl-120b-a12b`. `LLM_EXTRA_BODY={"chat_template_kwargs": {"enable_thinking": false}}` turns off thinking, which otherwise adds about 8 s to every call. `llama-3.3-70b` has been retired (HTTP 410).

## Web pages (2026-12-11)

One white, minimal layout (`app/pages.py`: `layout`, `card_page`, `problem`) for the home, privacy and terms pages, the sign-in finish page, the import page and every error page. It uses the Outfit font, one orange accent (#ff5a1f) and soft grey cards, and is responsive from 320 px phones up. The home page has a hero with a phone showing a real DocVault chat, five "I want to:" steps (tabs built from HTML radio inputs, no JavaScript), "Your Drive. Your files." and three cards. The finish page leads with one "Finish in Telegram" button; the one-time code sits behind "Button not working?" with a copy button. Fonts load from Google Fonts, and the privacy page says so.
