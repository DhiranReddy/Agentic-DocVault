import base64
import json
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
import respx
from fastapi import FastAPI

from app import auth

TOKEN_URL = "https://oauth2.googleapis.com/token"


def _id_token(sub, email):
    enc = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()
    return f"{enc({'alg': 'none'})}.{enc({'sub': sub, 'email': email})}.sig"


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(auth.router)
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


@pytest.fixture
def linked(monkeypatch):
    calls = []

    async def fake(channel, external_id):
        calls.append((channel, external_id))

    monkeypatch.setattr(auth, "notify_linked", fake)
    return calls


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
    assert await auth.consume_link_token(t) == ("telegram", "42")
    assert await auth.consume_link_token(t) is None


async def test_consume_expired_or_used_token_returns_none(db):
    t = _token_from(await auth.create_link("telegram", "42"))
    await db.execute("update link_tokens set expires_at = now() - interval '1 second'")
    assert await auth.consume_link_token(t) is None
    assert await auth.consume_link_token("unknown") is None


async def test_start_redirects_to_google_with_drive_file_scope(client):
    r = await client.get("/auth/google/start", params={"t": "X"})
    assert r.status_code == 307
    loc = urlparse(r.headers["location"])
    q = parse_qs(loc.query)
    assert loc.netloc == "accounts.google.com"
    assert q["scope"] == ["openid email https://www.googleapis.com/auth/drive.file"]
    assert q["state"] == ["X"]
    assert q["access_type"] == ["offline"]
    assert q["prompt"] == ["consent"]
    assert q["redirect_uri"] == ["https://docvault.test/auth/google/callback"]


@respx.mock
async def test_callback_links_identity_and_stores_encrypted_token(db, client, linked):
    respx.post(TOKEN_URL).respond(json={"access_token": "a", "refresh_token": "r", "id_token": _id_token("g1", "e@x")})
    t = _token_from(await auth.create_link("telegram", "42"))
    r = await client.get("/auth/google/callback", params={"code": "c", "state": t})
    assert r.status_code == 200
    assert "Connected" in r.text
    uid = await auth.user_for_identity("telegram", "42")
    assert uid is not None
    enc = await db.fetchval("select drive_refresh_token_enc from users where id=$1", uid)
    assert enc != "r" and auth.decrypt(enc) == "r"
    assert linked == [("telegram", "42")]


@respx.mock
async def test_second_channel_links_same_user(db, client, linked):
    respx.post(TOKEN_URL).mock(side_effect=[
        httpx.Response(200, json={"access_token": "a", "refresh_token": "r", "id_token": _id_token("g1", "e@x")}),
        httpx.Response(200, json={"access_token": "a", "id_token": _id_token("g1", "e@x")}),
    ])
    for ch, ext in [("telegram", "42"), ("whatsapp", "9199")]:
        t = _token_from(await auth.create_link(ch, ext))
        assert (await client.get("/auth/google/callback", params={"code": "c", "state": t})).status_code == 200
    a = await auth.user_for_identity("telegram", "42")
    assert a == await auth.user_for_identity("whatsapp", "9199")
    # refresh token kept when Google omits it on re-consent
    assert auth.decrypt(await db.fetchval("select drive_refresh_token_enc from users where id=$1", a)) == "r"


@respx.mock
async def test_callback_bad_state_shows_error_and_links_nothing(db, client, linked):
    token_route = respx.post(TOKEN_URL).respond(json={})
    r = await client.get("/auth/google/callback", params={"code": "c", "state": "bogus"})
    assert r.status_code == 400
    assert "This link expired, send any message to the bot for a new one." in r.text
    assert not token_route.called
    assert linked == []
    assert await db.fetchval("select count(*) from chat_identities") == 0


@respx.mock
async def test_delete_account_revokes_and_removes_user(db, client, linked):
    respx.post(TOKEN_URL).respond(json={"access_token": "a", "refresh_token": "r", "id_token": _id_token("g1", "e@x")})
    revoke = respx.post("https://oauth2.googleapis.com/revoke").respond(500)
    t = _token_from(await auth.create_link("telegram", "42"))
    await client.get("/auth/google/callback", params={"code": "c", "state": t})
    uid = await auth.user_for_identity("telegram", "42")
    await auth.delete_account(uid)
    assert revoke.called
    assert await auth.user_for_identity("telegram", "42") is None
    assert await db.fetchval("select count(*) from users") == 0
