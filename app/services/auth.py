import base64
import json
import logging
import re
import secrets
from urllib.parse import urlencode

import httpx
from cryptography.fernet import Fernet
from fastapi import APIRouter
from fastapi.responses import HTMLResponse, RedirectResponse

from app import pages
from app.core.config import settings
from app.core.logging import event
from app.database import pool

log = logging.getLogger(__name__)
router = APIRouter()

SCOPES = "openid email https://www.googleapis.com/auth/drive.file"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"

DRIVE_SCOPE = "https://www.googleapis.com/auth/drive.file"

# "/start link_<code>" arrives from a Telegram deep link; plain "link_<code>" from WhatsApp or typed by hand
LINK_RE = re.compile(r"^(?:/start\s+)?link_([A-Za-z0-9_-]{8,64})$")


def _fernet() -> Fernet:
    return Fernet(settings.fernet_key.encode())


def encrypt(s: str) -> str:
    return _fernet().encrypt(s.encode()).decode()


def decrypt(s: str) -> str:
    return _fernet().decrypt(s.encode()).decode()


def _redirect_uri() -> str:
    return f"{settings.public_base_url}/auth/google/callback"


async def create_link(channel: str, external_id: str, purpose: str = "link") -> str:
    # reuse a fresh unused link so repeated messages don't pile up tokens
    token = await pool().fetchval(
        "select token from link_tokens where channel=$1 and external_id=$2 and purpose=$3 and used_at is null "
        "and expires_at > now() + interval '5 minutes' order by expires_at desc limit 1", channel, external_id, purpose)
    if not token:
        token = secrets.token_urlsafe(24)
        await pool().execute(
            "insert into link_tokens(token, channel, external_id, expires_at, purpose) "
            "values($1,$2,$3, now() + interval '15 minutes', $4)", token, channel, external_id, purpose)
    return f"{settings.public_base_url}/auth/google/start?t={token}"


async def cleanup() -> None:
    await pool().execute("delete from link_tokens where expires_at < now() - interval '1 day'")
    await pool().execute("delete from link_codes where expires_at < now() - interval '1 day'")
    await pool().execute("delete from processed_updates where seen_at < now() - interval '7 days'")
    await pool().execute("delete from delivery_drafts where expires_at <= now()")
    await pool().execute("delete from pending_deletes where expires_at <= now()")
    await pool().execute("delete from rate_limits where window_start < now() - interval '1 hour'")


async def consume_link_token(token: str) -> tuple[str, str, str] | None:
    """Returns (channel, external_id, purpose)."""
    r = await pool().fetchrow(
        "update link_tokens set used_at = now() where token=$1 and used_at is null and expires_at > now() "
        "returning channel, external_id, purpose", token)
    return (r["channel"], r["external_id"], r["purpose"]) if r else None


async def create_link_code(user_id: int, purpose: str = "link") -> str:
    code = secrets.token_urlsafe(12)
    await pool().execute(
        "insert into link_codes(code, user_id, expires_at, purpose) values($1,$2, now() + interval '15 minutes', $3)",
        code, user_id, purpose)
    return code


async def redeem_link_code(code: str, purpose: str = "link") -> int | None:
    return await pool().fetchval(
        "update link_codes set used_at = now() where code=$1 and purpose=$2 and used_at is null "
        "and expires_at > now() returning user_id", code, purpose)


async def link_identity(channel: str, external_id: str, user_id: int) -> None:
    await pool().execute(
        """insert into chat_identities(channel, external_id, user_id) values($1,$2,$3)
           on conflict (channel, external_id) do update set user_id = excluded.user_id""",
        channel, external_id, user_id)


def deep_link(channel: str, code: str) -> str:
    if channel == "whatsapp":
        return f"https://wa.me/{settings.whatsapp_display_number}?text=link_{code}"
    return f"https://t.me/{settings.telegram_bot_username}?start=link_{code}"


async def user_for_identity(channel: str, external_id: str) -> int | None:
    """Also records the chat as active now (reminders go to the chat used most recently)."""
    return await pool().fetchval(
        "update chat_identities set last_seen_at = now() where channel=$1 and external_id=$2 returning user_id",
        channel, external_id)


async def latest_identity(user_id: int) -> tuple[str, str] | None:
    r = await pool().fetchrow("select channel, external_id from chat_identities where user_id=$1 "
                              "order by last_seen_at desc limit 1", user_id)
    return (r["channel"], r["external_id"]) if r else None


async def email_code(user_id: int, rotate: bool = False) -> str:
    code = None if rotate else await pool().fetchval("select email_code from users where id=$1", user_id)
    if not code:
        code = secrets.token_hex(8)  # hex: some mail servers lowercase addresses
        await pool().execute("update users set email_code=$2 where id=$1", user_id, code)
    return code


async def delete_account(user_id: int) -> None:
    enc = await pool().fetchval("select drive_refresh_token_enc from users where id=$1", user_id)
    if enc:
        try:
            async with httpx.AsyncClient(timeout=10) as c:
                await c.post(REVOKE_URL, data={"token": decrypt(enc)})
        except Exception:
            event(log, logging.WARNING, "google_token_revoke_failed", exc_info=True)
    await pool().execute("delete from users where id=$1", user_id)


def _jwt_payload(token: str) -> dict:
    # id_token comes straight from Google's token endpoint over TLS, so no signature check
    part = token.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))


@router.get("/auth/google/start")
async def google_start(t: str):
    purpose = await pool().fetchval(
        "select purpose from link_tokens where token=$1 and used_at is null and expires_at > now()", t)
    if not purpose:
        return _expired()
    importing = purpose == "import"  # only needs a short-lived token for the picker, not a new refresh token
    q = urlencode({
        "client_id": settings.google_client_id,
        "redirect_uri": _redirect_uri(),
        "response_type": "code",
        "scope": SCOPES,
        "access_type": "online" if importing else "offline",
        "prompt": "select_account" if importing else "consent",
        "state": t,
    })
    return RedirectResponse(f"https://accounts.google.com/o/oauth2/v2/auth?{q}", status_code=307)


async def _exchange_code(code: str) -> dict | None:
    async with httpx.AsyncClient(timeout=15) as c:
        r = await c.post(TOKEN_URL, data={
            "code": code,
            "client_id": settings.google_client_id,
            "client_secret": settings.google_client_secret,
            "redirect_uri": _redirect_uri(),
            "grant_type": "authorization_code",
        })
    if r.status_code != 200:
        event(log, logging.WARNING, "google_token_exchange_failed", status_code=r.status_code)
        return None
    return r.json()


def _expired() -> HTMLResponse:
    return pages.problem("This link has timed out.", "Sign-in links last 15 minutes to keep your Drive safe. "
                         "Send /connect to the bot for a new one.", label="Link expired")


def _finish_page(channel: str, code: str) -> HTMLResponse:
    app_name = "WhatsApp" if channel == "whatsapp" else "Telegram"
    where = f"@{settings.telegram_bot_username}" if channel == "telegram" else "the DocVault WhatsApp number"
    body = f"""<div class="ok">Google Drive connected</div>
<p style="margin-top:14px">Now open {app_name}, so DocVault knows which chat is yours.</p>
<a class="btn primary block" href="{deep_link(channel, code)}">Finish in {app_name}</a>
<details class="help"><summary>Button not working?</summary>
<p>Send this message to {pages.escape(where)} yourself:</p>
<div class="code"><span>link_{code}</span><button type="button" data-code="link_{code}"
 onclick="navigator.clipboard.writeText(this.dataset.code).then(()=>this.textContent='Copied')">Copy</button></div></details>
<p class="fine">This code works once and expires in 15 minutes. Never send it to anyone else: whoever sends it gets your documents.</p>"""
    return pages.card_page("DocVault: almost done", "Almost done", "One last tap.", body)


@router.get("/auth/google/callback")
async def google_callback(state: str, code: str | None = None, error: str | None = None):
    ident = await consume_link_token(state)
    if not ident:
        return _expired()
    if error or not code:
        return pages.problem("Sign-in was cancelled.", "Nothing was changed. Send /connect to the bot to try again.")
    tok = await _exchange_code(code)
    if tok is None:
        return pages.problem("Google sign-in didn't work.", "Send /connect to the bot to try again.")
    if DRIVE_SCOPE not in tok.get("scope", "").split():
        return pages.problem("DocVault needs Google Drive.", "DocVault saves your documents in your own Google Drive. "
                             "Send /connect to the bot for a new link, and tick the Google Drive box this time.",
                             label="Drive access missing")
    claims = _jwt_payload(tok["id_token"])
    channel, external_id, purpose = ident
    event(log, logging.INFO, "google_sign_in_completed", channel=channel)
    if purpose == "import":
        return await _import_page(channel, external_id, claims["sub"], tok["access_token"])
    refresh = tok.get("refresh_token")
    user_id = await pool().fetchval(
        """insert into users(google_sub, email, drive_refresh_token_enc) values($1,$2,$3)
           on conflict (google_sub) do update set email = excluded.email,
             drive_refresh_token_enc = coalesce(excluded.drive_refresh_token_enc, users.drive_refresh_token_enc)
           returning id""",
        claims["sub"], claims.get("email"), encrypt(refresh) if refresh else None)
    # Don't link the chat that asked for the sign-in link: a link can be forwarded to someone else
    # (phishing). Link whichever chat sends back the one-time code shown only to the person who signed in.
    return _finish_page(channel, await create_link_code(user_id))


async def _import_page(channel: str, external_id: str, google_sub: str, access_token: str) -> HTMLResponse:
    user_id = await pool().fetchval(
        "select u.id from users u join chat_identities c on c.user_id = u.id "
        "where c.channel=$1 and c.external_id=$2 and u.google_sub=$3", channel, external_id, google_sub)
    if user_id is None:  # signed in with a different Google account than the vault's (or a leaked link)
        return pages.problem("That's a different Google account.",
                             "Please sign in with the Google account that's connected to DocVault. "
                             "Send /import to the bot to try again.", label="Wrong account", status_code=403)
    code = await create_link_code(user_id, purpose="import")
    return pages.card_page("DocVault: import", "Import", "Add files from your Drive", f"""<p id="status">Opening the Google file picker…</p>
<script>
const CODE = "{code}";
function picked(data) {{
  if (data.action === google.picker.Action.CANCEL) {{ status("Cancelled. Send /import to the bot to try again."); return; }}
  if (data.action !== google.picker.Action.PICKED) return;
  const ids = data.docs.map(d => d.id);
  fetch("/import/done", {{method: "POST", headers: {{"Content-Type": "application/json"}},
                          body: JSON.stringify({{code: CODE, ids}})}})
    .then(r => status(r.ok ? `Importing ${{ids.length}} file(s). I'll message you in the chat when it's done.`
                            : "This page expired. Send /import to the bot for a new link."))
    .catch(() => status("Couldn't reach DocVault. Check your connection, then send /import to the bot to try again."));
}}
function status(t) {{ document.getElementById("status").textContent = t; }}
function start() {{
  gapi.load("picker", () => new google.picker.PickerBuilder()
    .addView(new google.picker.DocsView().setIncludeFolders(false).setSelectFolderEnabled(false))
    .enableFeature(google.picker.Feature.MULTISELECT_ENABLED)
    .setOAuthToken("{access_token}").setDeveloperKey("{settings.google_api_key}").setAppId("{settings.google_app_id}")
    .setCallback(picked).build().setVisible(true));
}}
</script><script src="https://apis.google.com/js/api.js" onload="start()"></script>""")
