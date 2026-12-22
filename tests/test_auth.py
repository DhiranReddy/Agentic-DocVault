import base64
import json
import re
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
import respx
from fastapi import FastAPI

from app.services import auth

TOKEN_URL = "https://oauth2.googleapis.com/token"


def _id_token(sub, email):
    def enc(d):
        return base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()
    return f"{enc({'alg': 'none'})}.{enc({'sub': sub, 'email': email})}.sig"


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(auth.router)
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


def _token_from(link):
    return parse_qs(urlparse(link).query)["t"][0]


def test_encrypt_roundtrip():
    assert auth.encrypt("r") != "r"
    assert auth.decrypt(auth.encrypt("r")) == "r"


async def test_create_link_points_at_start_route(db):
    link = await auth.create_link("telegram", "42")
    assert link.startswith("https://docvault.test/auth/google/start?t=")


async def test_consume_link_token_once(db):
    t = _token_from(await auth.create_link("telegram", "42"))
    assert await auth.consume_link_token(t) == ("telegram", "42", "link")
    assert await auth.consume_link_token(t) is None


async def test_consume_expired_or_used_token_returns_none(db):
    t = _token_from(await auth.create_link("telegram", "42"))
    await db.execute("update link_tokens set expires_at = now() - interval '1 second'")
    assert await auth.consume_link_token(t) is None
    assert await auth.consume_link_token("unknown") is None


async def test_start_redirects_to_google_with_drive_file_scope(db, client):
    X = _token_from(await auth.create_link("telegram", "42"))
    r = await client.get("/auth/google/start", params={"t": X})
    assert r.status_code == 307
    loc = urlparse(r.headers["location"])
    q = parse_qs(loc.query)
    assert loc.netloc == "accounts.google.com"
    assert q["scope"] == ["openid email https://www.googleapis.com/auth/drive.file"]
    assert q["state"] == [X]
    assert q["access_type"] == ["offline"]
    assert q["prompt"] == ["consent"]
    assert q["redirect_uri"] == ["https://docvault.test/auth/google/callback"]


DRIVE = "openid email https://www.googleapis.com/auth/drive.file"


def _token_response(sub="g1", refresh="r", scope=DRIVE):
    body = {"access_token": "a", "id_token": _id_token(sub, "e@x"), "scope": scope}
    if refresh:
        body["refresh_token"] = refresh
    return body


@respx.mock
async def test_callback_shows_code_and_links_nothing(db, client):
    respx.post(TOKEN_URL).respond(json=_token_response())
    t = _token_from(await auth.create_link("telegram", "42"))
    r = await client.get("/auth/google/callback", params={"code": "c", "state": t})
    assert r.status_code == 200
    m = re.search(r"https://t\.me/DocVaultBot\?start=link_([A-Za-z0-9_-]+)", r.text)
    assert m, r.text
    assert f"link_{m.group(1)}" in r.text.replace(m.group(0), "")  # code also shown to type by hand
    # nothing is linked until a chat sends the code
    assert await auth.user_for_identity("telegram", "42") is None
    uid = await db.fetchval("select id from users where google_sub='g1'")
    assert auth.decrypt(await db.fetchval("select drive_refresh_token_enc from users where id=$1", uid)) == "r"
    assert await auth.redeem_link_code(m.group(1)) == uid
    assert await auth.redeem_link_code(m.group(1)) is None  # single use


@respx.mock
async def test_whatsapp_callback_uses_wa_me_link(db, client):
    respx.post(TOKEN_URL).respond(json=_token_response())
    t = _token_from(await auth.create_link("whatsapp", "9199"))
    r = await client.get("/auth/google/callback", params={"code": "c", "state": t})
    assert re.search(r"https://wa\.me/919000000000\?text=link_[A-Za-z0-9_-]+", r.text)


@respx.mock
async def test_reconsent_keeps_refresh_token(db, client):
    respx.post(TOKEN_URL).mock(side_effect=[httpx.Response(200, json=_token_response()),
                                            httpx.Response(200, json=_token_response(refresh=None))])
    for _ in range(2):
        t = _token_from(await auth.create_link("telegram", "42"))
        assert (await client.get("/auth/google/callback", params={"code": "c", "state": t})).status_code == 200
    assert await db.fetchval("select count(*) from users") == 1
    assert auth.decrypt(await db.fetchval("select drive_refresh_token_enc from users")) == "r"


@respx.mock
async def test_callback_without_drive_scope_refused(db, client):
    respx.post(TOKEN_URL).respond(json=_token_response(scope="openid email"))
    t = _token_from(await auth.create_link("telegram", "42"))
    r = await client.get("/auth/google/callback", params={"code": "c", "state": t})
    assert r.status_code == 400
    assert "tick the Google Drive box" in r.text
    assert await db.fetchval("select count(*) from link_codes") == 0


async def test_expired_link_code_rejected(db):
    uid = await db.fetchval("insert into users(google_sub) values('g') returning id")
    code = await auth.create_link_code(uid)
    await db.execute("update link_codes set expires_at = now() - interval '1 second'")
    assert await auth.redeem_link_code(code) is None
    assert await auth.redeem_link_code("nope") is None


@respx.mock
async def test_callback_bad_state_shows_error_and_links_nothing(db, client):
    token_route = respx.post(TOKEN_URL).respond(json={})
    r = await client.get("/auth/google/callback", params={"code": "c", "state": "bogus"})
    assert r.status_code == 400
    assert "This link has timed out." in r.text and "Send /connect to the bot for a new one." in r.text
    assert not token_route.called
    assert await db.fetchval("select count(*) from chat_identities") == 0


@respx.mock
async def test_delete_account_revokes_and_removes_user(db):
    revoke = respx.post("https://oauth2.googleapis.com/revoke").respond(500)
    uid = await db.fetchval("insert into users(google_sub, drive_refresh_token_enc) values('g', $1) returning id",
                            auth.encrypt("r"))
    await auth.link_identity("telegram", "42", uid)
    await auth.delete_account(uid)
    assert revoke.calls[0].request.content == b"token=r"
    assert await auth.user_for_identity("telegram", "42") is None
    assert await db.fetchval("select count(*) from users") == 0


async def test_start_with_expired_link_shows_error_before_google(db, client):
    t = _token_from(await auth.create_link("telegram", "42"))
    await db.execute("update link_tokens set expires_at = now() - interval '1 second'")
    r = await client.get("/auth/google/start", params={"t": t})
    assert r.status_code == 400
    assert "Send /connect to the bot" in r.text


async def test_cleanup_removes_stale_rows(db):
    uid = await db.fetchval("insert into users(google_sub) values('g') returning id")
    await auth.create_link("telegram", "1")
    await auth.create_link_code(uid)
    await db.execute("insert into processed_updates(channel, update_id) values('telegram','old'),('telegram','new')")
    await db.execute("update link_tokens set expires_at = now() - interval '2 days'")
    await db.execute("update link_codes set expires_at = now() - interval '2 days'")
    await db.execute("update processed_updates set seen_at = now() - interval '8 days' where update_id='old'")
    await auth.cleanup()
    assert await db.fetchval("select count(*) from link_tokens") == 0
    assert await db.fetchval("select count(*) from link_codes") == 0
    assert [r["update_id"] for r in await db.fetch("select update_id from processed_updates")] == ["new"]
