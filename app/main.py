import asyncio
import base64
import dataclasses
import hashlib
import hmac
import logging
import secrets
import time
from contextlib import asynccontextmanager
from datetime import date

from fastapi import BackgroundTasks, FastAPI, Header, Query, Request, Response
from fastapi.responses import PlainTextResponse

from app import pages
from app.services import agent, auth, delivery, importer, jobs, reminders, saving
from app.integrations import alerts, drive
from app import database as db
from app.channels import Chat, Incoming, email, telegram, whatsapp
from app.core.config import missing_settings, settings
from app.core.logging import configure_logging, event
from app.core.security_headers import SecureFastAPI

configure_logging(settings.log_level, alerts.AdminAlertHandler())
log = logging.getLogger(__name__)

RATE_LIMIT = 30  # messages per minute
JOB_RECOVERY_INTERVAL = 60.0

WELCOME = ("Hi! I'm DocVault. I save your documents to your own Google Drive and find them for you later. "
           "I keep each doc's name, summary and text so I can search it; the files stay in your Drive. "
           "Connect here: {link}")
CONNECTED = "Connected! Forward me any document to save it, or ask me for one you've saved."
UNSUPPORTED = "I can save documents and photos. Send it as a file or a photo, or ask me for a document."
REMINDERS_OFF = "Okay, no more reminders. Send /reminders on to turn them back on."
REMINDERS_ON = "Reminders are on: I'll message you 30, 7 and 1 days before a document expires or a bill is due."
DELETE_ASK = ("This deletes everything DocVault stored about you (names, summaries, search index, bundles, "
              "reminders) and disconnects your Google Drive. Your files stay in your Drive. "
              "To go ahead, send /deleteaccount confirm")
UNLINKED_LIMIT = 5  # replies per minute to a chat that hasn't connected yet

CHATS: dict[str, type] = {"telegram": telegram.TelegramChat, "whatsapp": whatsapp.WhatsAppChat}


def chat_for(channel: str, external_id: str) -> Chat:
    return CHATS[channel](external_id)


async def _rate_limited(key: str, limit: int = RATE_LIMIT) -> bool:
    """Shared by all app instances: fixed one-minute windows in Postgres."""
    hits = await db.pool().fetchval(
        "insert into rate_limits(key, window_start, hits) values($1, now(), 1) "
        "on conflict(key) do update set "
        "window_start = case when rate_limits.window_start <= now() - interval '1 minute' "
        "then now() else rate_limits.window_start end, "
        "hits = case when rate_limits.window_start <= now() - interval '1 minute' "
        "then 1 else rate_limits.hits + 1 end "
        "returning hits", key)
    return hits > limit


async def handle(msg: Incoming, chat: Chat) -> None:
    started = time.monotonic()
    try:
        await _handle(msg, chat)
    finally:
        event(log, logging.INFO, "chat_message_handled", channel=msg.channel,
              outcome="file" if msg.file_ref else "text",
              duration_ms=round((time.monotonic() - started) * 1000, 2))


async def _handle(msg: Incoming, chat: Chat) -> None:
    try:
        if msg.text and (m := auth.LINK_RE.match(msg.text.strip())):
            user_id = await auth.redeem_link_code(m.group(1))
            if user_id is None:
                link = await auth.create_link(msg.channel, msg.external_id)
                await chat.send_text(f"That code expired or was already used. Connect here: {link}")
                return
            await auth.link_identity(msg.channel, msg.external_id, user_id)
            await chat.send_text(CONNECTED)
            return
        user_id = await auth.user_for_identity(msg.channel, msg.external_id)
        if user_id is None:
            if await _rate_limited(f"chat:{msg.channel}:{msg.external_id}", UNLINKED_LIMIT):
                event(log, logging.WARNING, "chat_rate_limited", channel=msg.channel)
                return  # don't answer spam from strangers
            welcome = WELCOME.format(link=await auth.create_link(msg.channel, msg.external_id))
            await chat.send_text(welcome + (" Then send your document again." if msg.file_ref else ""))
            return
        if await _rate_limited(f"user:{user_id}"):
            event(log, logging.WARNING, "chat_rate_limited", channel=msg.channel)
            await chat.send_text("Slow down a little, try again in a minute.")
            return
        if msg.file_ref or (msg.text or "").strip().startswith("/"):
            pending_reply = await delivery.reply(user_id, msg.channel, msg.external_id, msg.text or "")
            if pending_reply:
                await chat.send_text(pending_reply)
                return
        if msg.file_ref:
            if (msg.file_size or 0) > saving.MAX_FILE_BYTES:
                await chat.send_text(saving.TOO_BIG)
                return
            await chat.send_text("Got it, saving…")
            await saving.save_incoming_file(user_id, msg, chat)
            return
        text = (msg.text or "").strip()
        if not text:
            await chat.send_text(UNSUPPORTED)
            return
        if text == "/connect":
            link = await auth.create_link(msg.channel, msg.external_id)
            await chat.send_text(f"Connect or reconnect Google Drive here: {link}")
            return
        if text in ("/reminders off", "/reminders on"):
            on = text.endswith("on")
            await db.pool().execute("update users set reminders_enabled=$2 where id=$1", user_id, on)
            await chat.send_text(REMINDERS_ON if on else REMINDERS_OFF)
            return
        if text == "/import":
            if not (settings.google_api_key and settings.google_app_id):
                await chat.send_text("Importing from Drive isn't set up on this server yet.")
                return
            link = await auth.create_link(msg.channel, msg.external_id, purpose="import")
            await chat.send_text(f"Pick files already in your Google Drive to add to DocVault: {link}")
            return
        if text in ("/email", "/email new"):
            if not settings.postmark_inbound_address:
                await chat.send_text("Email forwarding isn't set up on this server yet.")
                return
            addr = email.address(await auth.email_code(user_id, rotate=text.endswith("new")))
            await chat.send_text(f"Forward documents to {addr} and I'll save the attachments. "
                                 "Anyone with this address can add files to your vault; send /email new for a new one.")
            return
        if text == "/deleteaccount":
            await chat.send_text(DELETE_ASK)
            return
        if text == "/deleteaccount confirm":
            await auth.delete_account(user_id)
            await chat.send_text("Done. Your DocVault account is deleted; your files are still in your Drive.")
            return
        await chat.send_text(await agent.run_agent(
            user_id, text, chat, channel=msg.channel, external_id=msg.external_id))
    except drive.DriveAuthError:
        event(log, logging.WARNING, "drive_reconnect_required", channel=msg.channel)
        link = await auth.create_link(msg.channel, msg.external_id)
        await chat.send_text(f"Your Drive got disconnected, reconnect here: {link}")
    except Exception:
        event(log, logging.ERROR, "chat_processing_failed", channel=msg.channel, exc_info=True)
        await chat.send_text("Something went wrong on my side, please try again in a bit.")


async def _first_time(msg: Incoming) -> bool:
    """Channels retry webhooks; only the first delivery of an update gets processed."""
    return await db.pool().fetchval(
        "insert into processed_updates(channel, update_id) values($1,$2) on conflict do nothing returning true",
        msg.channel, msg.update_id) is not None


async def _start_job(background: BackgroundTasks, kind: str, payload: dict, user_id: int | None = None) -> None:
    job_id = await jobs.enqueue(kind, payload, user_id)
    background.add_task(jobs.run, job_id, kind, payload, _run_job)


async def _run_job(kind: str, payload: dict) -> None:
    if kind == "chat":
        msg = Incoming(**payload)
        await handle(msg, chat_for(msg.channel, msg.external_id))
    elif kind == "email":
        await handle_email(payload["user_id"], payload["email"])
    elif kind == "import":
        await importer.import_files(payload["user_id"], payload["ids"],
                                    chat_for(payload["channel"], payload["external_id"]))


async def _dispatch(msg: Incoming | None, background: BackgroundTasks) -> None:
    if msg:
        if await _first_time(msg):
            event(log, logging.INFO, "chat_update_received", channel=msg.channel)
            await _start_job(background, "chat", dataclasses.asdict(msg))
        else:
            event(log, logging.DEBUG, "duplicate_update_ignored", channel=msg.channel)


async def _recover_jobs_forever() -> None:
    while True:
        try:
            await jobs.recover(_run_job)
        except Exception:
            event(log, logging.ERROR, "job_recovery_failed", exc_info=True)
        await asyncio.sleep(JOB_RECOVERY_INTERVAL)


@asynccontextmanager
async def lifespan(app: FastAPI):
    missing = missing_settings(settings)
    for name in missing:
        # the setting's name is safe to log; its value never is
        event(log, logging.CRITICAL if name == "database_url" else logging.WARNING, "setting_missing", reason=name)
    if "database_url" in missing:
        raise RuntimeError("DATABASE_URL is not set; see the Configuration section of README.md")
    try:
        await db.init_pool(settings.database_url)
    except Exception:
        event(log, logging.CRITICAL, "database_startup_failed", exc_info=True)
        raise
    recovery = asyncio.create_task(_recover_jobs_forever())
    event(log, logging.INFO, "application_started")
    try:
        yield
    finally:
        recovery.cancel()
        await db.pool().close()
        event(log, logging.INFO, "application_stopped")


app = SecureFastAPI(lifespan=lifespan)
app.include_router(auth.router)
app.include_router(pages.router)


@app.get("/healthz")
async def healthz():
    return {"ok": True}


@app.post("/webhooks/telegram")
async def telegram_webhook(request: Request, background: BackgroundTasks,
                           x_telegram_bot_api_secret_token: str | None = Header(None)):
    secret = settings.telegram_webhook_secret
    if not secret or not secrets.compare_digest(x_telegram_bot_api_secret_token or "", secret):
        event(log, logging.WARNING, "webhook_auth_rejected", channel="telegram")
        return Response(status_code=403)
    await _dispatch(telegram.parse(await request.json()), background)
    return {"ok": True}


@app.get("/webhooks/whatsapp")
async def whatsapp_verify(mode: str = Query("", alias="hub.mode"), token: str = Query("", alias="hub.verify_token"),
                          challenge: str = Query("", alias="hub.challenge")):
    expected = settings.whatsapp_verify_token
    if mode == "subscribe" and expected and secrets.compare_digest(token, expected):
        return PlainTextResponse(challenge)
    event(log, logging.WARNING, "webhook_auth_rejected", channel="whatsapp")
    return Response(status_code=403)


@app.post("/webhooks/whatsapp")
async def whatsapp_webhook(request: Request, background: BackgroundTasks,
                           x_hub_signature_256: str | None = Header(None)):
    body = await request.body()
    secret = settings.whatsapp_app_secret
    expected = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    if not secret or not secrets.compare_digest(x_hub_signature_256 or "", expected):
        event(log, logging.WARNING, "webhook_auth_rejected", channel="whatsapp")
        return Response(status_code=403)
    for msg in whatsapp.parse(await request.json()):
        await _dispatch(msg, background)
    return {"ok": True}


@app.post("/cron/daily")
async def cron_daily(x_cron_secret: str | None = Header(None)):
    """Call once a day from any scheduler (Render cron job, GitHub Actions, cron-job.org)."""
    if not settings.cron_secret or not secrets.compare_digest(x_cron_secret or "", settings.cron_secret):
        return Response(status_code=403)
    sent = await reminders.run(date.today(), chat_for)
    await auth.cleanup()
    return {"reminders_sent": sent}


def _basic_auth_ok(header: str | None) -> bool:
    secret = settings.postmark_webhook_secret
    if not secret or not header or not header.startswith("Basic "):
        return False
    try:
        password = base64.b64decode(header[6:]).decode().partition(":")[2]
    except ValueError:
        return False
    return secrets.compare_digest(password, secret)


async def handle_email(user_id: int, payload: dict) -> None:
    ident = await auth.latest_identity(user_id)
    if not ident:
        return
    reply_to = chat_for(*ident)
    try:
        files = email.attachments(payload)
        if not files:
            await reply_to.send_text(f"Got your email \"{payload.get('Subject', '')}\" but it had no attachments to save.")
            return
        chat = email.EmailChat(reply_to, [data for _, _, data in files])
        for i, (name, mime, data) in enumerate(files):
            msg = Incoming(*ident, f"{payload.get('MessageID')}:{i}", file_ref=str(i), file_name=name, mime=mime,
                           file_size=len(data), caption=payload.get("Subject"))
            if len(data) > saving.MAX_FILE_BYTES:
                await reply_to.send_text(f"{name}: {saving.TOO_BIG}")
                continue
            await saving.save_incoming_file(user_id, msg, chat)
    except Exception:
        event(log, logging.ERROR, "inbound_email_processing_failed", channel="email", exc_info=True)
        await reply_to.send_text("Something went wrong saving your email's attachments, please try again.")


@app.post("/webhooks/email")
async def email_webhook(request: Request, background: BackgroundTasks, authorization: str | None = Header(None)):
    """Postmark inbound webhook. Set its URL as https://postmark:<POSTMARK_WEBHOOK_SECRET>@<host>/webhooks/email"""
    if not _basic_auth_ok(authorization):
        event(log, logging.WARNING, "webhook_auth_rejected", channel="email")
        return Response(status_code=403)
    payload = await request.json()
    user_id = await db.pool().fetchval(
        "select id from users where email_code=$1", (payload.get("MailboxHash") or "").lower())
    if user_id is not None and await _first_time(Incoming("email", "", str(payload.get("MessageID")))):
        # keep only what handle_email needs; the job row is deleted once it's processed
        kept = {k: payload.get(k) for k in ("MessageID", "Subject", "Attachments")}
        await _start_job(background, "email", {"user_id": user_id, "email": kept}, user_id)
    return {"ok": True}


MAX_IMPORT = 50


@app.post("/import/done")
async def import_done(request: Request, background: BackgroundTasks):
    body = await request.json()
    ids = body.get("ids")
    if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids) or not 0 < len(ids) <= MAX_IMPORT:
        return Response(status_code=400)
    user_id = await auth.redeem_link_code(str(body.get("code", "")), purpose="import")
    ident = user_id and await auth.latest_identity(user_id)
    if not ident:
        return Response(status_code=400)
    channel, external_id = ident
    await _start_job(background, "import",
                     {"user_id": user_id, "ids": ids, "channel": channel, "external_id": external_id}, user_id)
    return {"ok": True}
