import base64
import json
import re
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
import respx

from app.services import auth, docs, extract, importer
from app.integrations import drive
from app import main
from app.channels import Incoming
from app.services.extract import DocMeta
from tests.fakes import FakeChat

TOKEN_URL = "https://oauth2.googleapis.com/token"
SCOPE = "openid email https://www.googleapis.com/auth/drive.file"


def _id_token(sub):
    enc = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()
    return f"{enc({'alg': 'none'})}.{enc({'sub': sub})}.sig"


@pytest.fixture
async def user(db):
    uid = await db.fetchval("insert into users(google_sub) values('owner') returning id")
    await db.execute("insert into chat_identities(channel, external_id, user_id) values('telegram','42',$1)", uid)
    main._hits.clear()
    return uid


@pytest.fixture
def client():
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test")


async def _import_link():
    chat = FakeChat()
    await main.handle(Incoming("telegram", "42", "1", text="/import"), chat)
    return chat.texts[0].split(": ", 1)[1]


async def test_import_link_asks_google_again_without_offline_access(user, client):
    link = await _import_link()
    r = await client.get(urlparse(link).path, params=parse_qs(urlparse(link).query))
    q = parse_qs(urlparse(r.headers["location"]).query)
    assert r.status_code == 307 and q["access_type"] == ["online"] and q["prompt"] == ["select_account"]


@respx.mock
async def test_picker_page_for_owner_only(user, client, db):
    respx.post(TOKEN_URL).mock(side_effect=[
        httpx.Response(200, json={"access_token": "AT-owner", "scope": SCOPE, "id_token": _id_token("owner")}),
        httpx.Response(200, json={"access_token": "AT-other", "scope": SCOPE, "id_token": _id_token("someone")})])
    t = parse_qs(urlparse(await _import_link()).query)["t"][0]
    response = await client.get("/auth/google/callback", params={"code": "c", "state": t})
    page = response.text
    assert "AT-owner" in page and "gkey" in page and "123456" in page and "google.picker" in page
    assert 'src="https://apis.google.com/js/api.js"' in page
    policy = response.headers["content-security-policy"]
    assert "script-src" not in policy and "default-src" not in policy
    assert response.headers["referrer-policy"] == "strict-origin-when-cross-origin"
    code = re.search(r'const CODE = "([A-Za-z0-9_-]+)"', page).group(1)
    assert await auth.redeem_link_code(code) is None  # an import code can't link a chat
    # a leaked import link opened by someone else's Google account gets nothing
    t2 = parse_qs(urlparse(await _import_link()).query)["t"][0]
    r = await client.get("/auth/google/callback", params={"code": "c", "state": t2})
    assert r.status_code == 403 and "AT-other" not in r.text
    assert await db.fetchval("select count(*) from users") == 1


async def test_import_done_requires_valid_code(user, client, monkeypatch):
    ran = []

    async def fake_import(user_id, ids, chat):
        ran.append((user_id, ids))
    monkeypatch.setattr(importer, "import_files", fake_import)
    code = await auth.create_link_code(user, purpose="import")
    assert (await client.post("/import/done", json={"code": "bad", "ids": ["a"]})).status_code == 400
    assert (await client.post("/import/done", json={"code": code, "ids": ["a", "b"]})).status_code == 200
    assert (await client.post("/import/done", json={"code": code, "ids": ["a"]})).status_code == 400  # single use
    assert ran == [(user, ["a", "b"])]


async def test_import_indexes_files_in_place(user, monkeypatch):
    files = {
        "f1": {"name": "Rent Agreement.pdf", "mimeType": "application/pdf", "size": "100"},
        "f2": {"name": "Notes", "mimeType": "application/vnd.google-apps.document"},
        "f3": {"name": "Huge.pdf", "mimeType": "application/pdf", "size": str(30 * 1024 * 1024)},
    }

    async def metadata(u, fid):
        return files[fid]

    async def download(u, fid):
        return b"%PDF-" + fid.encode()

    async def upload(*a):
        raise AssertionError("imported files stay where they are")

    async def describe(data, mime, filename, caption):
        return DocMeta("Rent Agreement", "contract", None, "", "", ""), "lease text"
    monkeypatch.setattr(drive, "metadata", metadata)
    monkeypatch.setattr(drive, "download", download)
    monkeypatch.setattr(drive, "upload", upload)
    monkeypatch.setattr(extract, "describe", describe)
    chat = FakeChat()
    await importer.import_files(user, ["f1", "f2", "f3"], chat)
    await importer.import_files(user, ["f1"], chat)  # again: already in the vault
    rows = await docs.list_recent(user)
    assert [(r.title, r.drive_file_id) for r in rows] == [("Rent Agreement", "f1")]
    assert chat.texts[0] == ("Imported 1 document: Rent Agreement. Skipped 2 (Google Docs/Sheets/folders "
                             "can't be imported; over 20 MB: Huge.pdf).")
    assert chat.texts[1] == "Nothing new to import: those files are already in your vault."


async def test_import_with_revoked_drive_says_reconnect(user, monkeypatch):
    async def revoked(u, fid):
        raise drive.DriveAuthError("invalid_grant")
    monkeypatch.setattr(drive, "metadata", revoked)
    chat = FakeChat()
    await importer.import_files(user, ["f1"], chat)
    assert chat.texts == ["Your Drive got disconnected. Send /connect to reconnect, then /import again."]
