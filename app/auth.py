import base64
import json
import logging
import secrets
from collections.abc import Awaitable, Callable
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
EXPIRED_PAGE = "This link expired, send any message to the bot for a new one."


async def _noop(channel: str, external_id: str) -> None:
    pass


# main.py replaces this to send "Connected" through the right channel
notify_linked: Callable[[str, str], Awaitable[None]] = _noop


def _fernet() -> Fernet:
    return Fernet(settings.fernet_key.encode())


def encrypt(s: str) -> str:
    return _fernet().encrypt(s.encode()).decode()


def decrypt(s: str) -> str:
    return _fernet().decrypt(s.encode()).decode()


def _redirect_uri() -> str:
    return f"{settings.public_base_url}/auth/google/callback"


async def create_link(channel: str, external_id: str) -> str:
    token = secrets.token_urlsafe(24)
    await pool().execute(
        "insert into link_tokens(token, channel, external_id, expires_at) "
        "values($1,$2,$3, now() + interval '15 minutes')", token, channel, external_id)
    return f"{settings.public_base_url}/auth/google/start?t={token}"


async def consume_link_token(token: str) -> tuple[str, str] | None:
    r = await pool().fetchrow(
        "update link_tokens set used_at = now() where token=$1 and used_at is null and expires_at > now() "
        "returning channel, external_id", token)
    return (r["channel"], r["external_id"]) if r else None


async def user_for_identity(channel: str, external_id: str) -> int | None:
    return await pool().fetchval(
        "select user_id from chat_identities where channel=$1 and external_id=$2", channel, external_id)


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


@router.get("/auth/google/callback")
async def google_callback(state: str, code: str | None = None, error: str | None = None):
    ident = await consume_link_token(state)
    if not ident:
        return HTMLResponse(EXPIRED_PAGE, status_code=400)
    if error or not code:
        return HTMLResponse("Sign-in was cancelled. Send any message to the bot to try again.", status_code=400)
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
        return HTMLResponse("Google sign-in failed. Send any message to the bot to try again.", status_code=400)
    tok = r.json()
    claims = _jwt_payload(tok["id_token"])
    refresh = tok.get("refresh_token")
    user_id = await pool().fetchval(
        """insert into users(google_sub, email, drive_refresh_token_enc) values($1,$2,$3)
           on conflict (google_sub) do update set email = excluded.email,
             drive_refresh_token_enc = coalesce(excluded.drive_refresh_token_enc, users.drive_refresh_token_enc)
           returning id""",
        claims["sub"], claims.get("email"), encrypt(refresh) if refresh else None)
    channel, external_id = ident
    await pool().execute(
        """insert into chat_identities(channel, external_id, user_id) values($1,$2,$3)
           on conflict (channel, external_id) do update set user_id = excluded.user_id""",
        channel, external_id, user_id)
    await notify_linked(channel, external_id)
    return HTMLResponse("Connected, go back to the chat.")
