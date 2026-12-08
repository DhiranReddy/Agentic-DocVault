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

from app.config import settings
from app.db import pool

log = logging.getLogger(__name__)
router = APIRouter()

SCOPES = "openid email https://www.googleapis.com/auth/drive.file"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
EXPIRED_PAGE = "This link expired. Send /connect to the bot for a new one."
DRIVE_SCOPE = "https://www.googleapis.com/auth/drive.file"
NO_DRIVE_PAGE = ("DocVault needs access to Google Drive to save your documents. "
                 "Please send /connect to the bot for a new link, and tick the Google Drive box this time.")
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


async def create_link(channel: str, external_id: str) -> str:
    # reuse a fresh unused link so repeated messages don't pile up tokens
    token = await pool().fetchval(
        "select token from link_tokens where channel=$1 and external_id=$2 and used_at is null "
        "and expires_at > now() + interval '5 minutes' order by expires_at desc limit 1", channel, external_id)
    if not token:
        token = secrets.token_urlsafe(24)
        await pool().execute(
            "insert into link_tokens(token, channel, external_id, expires_at) "
            "values($1,$2,$3, now() + interval '15 minutes')", token, channel, external_id)
    return f"{settings.public_base_url}/auth/google/start?t={token}"


async def cleanup() -> None:
    await pool().execute("delete from link_tokens where expires_at < now() - interval '1 day'")
    await pool().execute("delete from link_codes where expires_at < now() - interval '1 day'")
    await pool().execute("delete from processed_updates where seen_at < now() - interval '7 days'")


async def consume_link_token(token: str) -> tuple[str, str] | None:
    r = await pool().fetchrow(
        "update link_tokens set used_at = now() where token=$1 and used_at is null and expires_at > now() "
        "returning channel, external_id", token)
    return (r["channel"], r["external_id"]) if r else None


async def create_link_code(user_id: int) -> str:
    code = secrets.token_urlsafe(12)
    await pool().execute(
        "insert into link_codes(code, user_id, expires_at) values($1,$2, now() + interval '15 minutes')", code, user_id)
    return code


async def redeem_link_code(code: str) -> int | None:
    return await pool().fetchval(
        "update link_codes set used_at = now() where code=$1 and used_at is null and expires_at > now() "
        "returning user_id", code)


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


async def delete_account(user_id: int) -> None:
    enc = await pool().fetchval("select drive_refresh_token_enc from users where id=$1", user_id)
    if enc:
        try:
            async with httpx.AsyncClient(timeout=10) as c:
                await c.post(REVOKE_URL, data={"token": decrypt(enc)})
        except Exception:
            log.warning("google token revoke failed for user %s", user_id, exc_info=True)
    await pool().execute("delete from users where id=$1", user_id)


def _jwt_payload(token: str) -> dict:
    # id_token comes straight from Google's token endpoint over TLS, so no signature check
    part = token.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))


@router.get("/auth/google/start")
async def google_start(t: str):
    if not await pool().fetchval(
            "select 1 from link_tokens where token=$1 and used_at is null and expires_at > now()", t):
        return HTMLResponse(EXPIRED_PAGE, status_code=400)
    q = urlencode({
        "client_id": settings.google_client_id,
        "redirect_uri": _redirect_uri(),
        "response_type": "code",
        "scope": SCOPES,
        "access_type": "offline",
        "prompt": "consent",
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
        log.warning("google token exchange failed: %s", r.text)
        return None
    return r.json()


def _finish_page(channel: str, code: str) -> str:
    app_name = "WhatsApp" if channel == "whatsapp" else "Telegram"
    link = deep_link(channel, code)
    return f"""<!doctype html><meta name="viewport" content="width=device-width, initial-scale=1">
<title>DocVault</title><body style="font-family:system-ui;max-width:28rem;margin:3rem auto;padding:0 1rem">
<h2>Almost done</h2>
<p>Tap the button to finish in your own {app_name} chat with DocVault.</p>
<p><a href="{link}" style="display:inline-block;padding:.8rem 1.2rem;background:#2563eb;color:#fff;border-radius:.5rem;text-decoration:none">Finish in {app_name}</a></p>
<p>If the button doesn't work, send this message to the DocVault bot yourself:<br><code>link_{code}</code></p>
<p><b>Never send this code to anyone else.</b> Whoever sends it gets access to your documents. It expires in 15 minutes.</p>
</body>"""


@router.get("/auth/google/callback")
async def google_callback(state: str, code: str | None = None, error: str | None = None):
    ident = await consume_link_token(state)
    if not ident:
        return HTMLResponse(EXPIRED_PAGE, status_code=400)
    if error or not code:
        return HTMLResponse("Sign-in was cancelled. Send /connect to the bot to try again.", status_code=400)
    tok = await _exchange_code(code)
    if tok is None:
        return HTMLResponse("Google sign-in failed. Send /connect to the bot to try again.", status_code=400)
    if DRIVE_SCOPE not in tok.get("scope", "").split():
        return HTMLResponse(NO_DRIVE_PAGE, status_code=400)
    claims = _jwt_payload(tok["id_token"])
    refresh = tok.get("refresh_token")
    user_id = await pool().fetchval(
        """insert into users(google_sub, email, drive_refresh_token_enc) values($1,$2,$3)
           on conflict (google_sub) do update set email = excluded.email,
             drive_refresh_token_enc = coalesce(excluded.drive_refresh_token_enc, users.drive_refresh_token_enc)
           returning id""",
        claims["sub"], claims.get("email"), encrypt(refresh) if refresh else None)
    # Don't link the chat that asked for the sign-in link: a link can be forwarded to someone else
    # (phishing). Link whichever chat sends back the one-time code shown only to the person who signed in.
    return HTMLResponse(_finish_page(ident[0], await create_link_code(user_id)))
