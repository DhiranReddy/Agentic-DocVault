import json

import httpx
import pytest
import respx

from app.services import auth
from app.integrations import drive

TOKEN = "https://oauth2.googleapis.com/token"
FILES = "https://www.googleapis.com/drive/v3/files"
UPLOAD = "https://www.googleapis.com/upload/drive/v3/files"


@pytest.fixture(autouse=True)
def _clear_cache():
    drive._tokens.clear()


async def _user(db):
    return await db.fetchval(
        "insert into users(google_sub, drive_refresh_token_enc) values('g', $1) returning id", auth.encrypt("r"))


@respx.mock
async def test_upload_creates_folder_once_and_returns_id(db):
    u = await _user(db)
    tok = respx.post(TOKEN).respond(json={"access_token": "a", "expires_in": 3600})
    folder = respx.post(FILES).respond(json={"id": "fold1"})
    up = respx.post(UPLOAD).mock(side_effect=[httpx.Response(200, json={"id": "f1"}),
                                              httpx.Response(200, json={"id": "f2"})])
    assert await drive.upload(u, "a.pdf", b"%PDF", "application/pdf") == "f1"
    assert await drive.upload(u, "b.pdf", b"%PDF", "application/pdf") == "f2"
    assert folder.call_count == 1
    assert json.loads(folder.calls[0].request.content) == {"name": "DocVault", "mimeType": "application/vnd.google-apps.folder"}
    assert tok.call_count == 1
    for call in up.calls:
        body = call.request.content
        assert b'"parents": ["fold1"]' in body and b"%PDF" in body
        assert call.request.headers["authorization"] == "Bearer a"
    assert await db.fetchval("select drive_folder_id from users where id=$1", u) == "fold1"


@respx.mock
async def test_missing_folder_recreated(db):
    u = await _user(db)
    await db.execute("update users set drive_folder_id='gone' where id=$1", u)
    respx.post(TOKEN).respond(json={"access_token": "a", "expires_in": 3600})
    respx.post(FILES).respond(json={"id": "fold2"})
    respx.post(UPLOAD).mock(side_effect=[httpx.Response(404, json={}), httpx.Response(200, json={"id": "f1"})])
    assert await drive.upload(u, "a.pdf", b"x", "application/pdf") == "f1"
    assert await db.fetchval("select drive_folder_id from users where id=$1", u) == "fold2"


@respx.mock
async def test_invalid_grant_raises_drive_auth_error(db):
    u = await _user(db)
    respx.post(TOKEN).respond(400, json={"error": "invalid_grant"})
    with pytest.raises(drive.DriveAuthError):
        await drive.upload(u, "a.pdf", b"x", "application/pdf")


async def test_missing_refresh_token_raises_drive_auth_error(db):
    u = await db.fetchval("insert into users(google_sub) values('g') returning id")
    with pytest.raises(drive.DriveAuthError):
        await drive.download(u, "f1")


@respx.mock
async def test_401_refreshes_once_then_succeeds(db):
    u = await _user(db)
    tok = respx.post(TOKEN).mock(side_effect=[httpx.Response(200, json={"access_token": "old", "expires_in": 3600}),
                                              httpx.Response(200, json={"access_token": "new", "expires_in": 3600})])
    dl = respx.get(f"{FILES}/f1").mock(side_effect=[httpx.Response(401), httpx.Response(200, content=b"data")])
    assert await drive.download(u, "f1") == b"data"
    assert tok.call_count == 2
    assert dl.calls[1].request.headers["authorization"] == "Bearer new"
    assert dl.calls[1].request.url.params["alt"] == "media"


@respx.mock
async def test_second_401_raises_drive_auth_error(db):
    u = await _user(db)
    respx.post(TOKEN).respond(json={"access_token": "a", "expires_in": 3600})
    respx.get(f"{FILES}/f1").respond(401)
    with pytest.raises(drive.DriveAuthError):
        await drive.download(u, "f1")


@respx.mock
async def test_trash_sets_trashed_true_and_rename_sets_name(db):
    u = await _user(db)
    respx.post(TOKEN).respond(json={"access_token": "a", "expires_in": 3600})
    route = respx.patch(f"{FILES}/f1").respond(json={"id": "f1"})
    await drive.trash(u, "f1")
    await drive.rename(u, "f1", "New.pdf")
    assert json.loads(route.calls[0].request.content) == {"trashed": True}
    assert json.loads(route.calls[1].request.content) == {"name": "New.pdf"}


@respx.mock
async def test_trashed_folder_replaced(db):
    """Deleting the folder in Drive's UI only trashes it; files uploaded into it are trashed too."""
    u = await _user(db)
    await db.execute("update users set drive_folder_id='intrash' where id=$1", u)
    respx.post(TOKEN).respond(json={"access_token": "a", "expires_in": 3600})
    respx.post(FILES).respond(json={"id": "fold2"})
    up = respx.post(UPLOAD).mock(side_effect=[httpx.Response(200, json={"id": "f1", "trashed": True}),
                                              httpx.Response(200, json={"id": "f2", "trashed": False})])
    assert await drive.upload(u, "a.pdf", b"x", "application/pdf") == "f2"
    assert up.calls[0].request.url.params["fields"] == "id,trashed"
    assert b'"parents": ["fold2"]' in up.calls[1].request.content
    assert await db.fetchval("select drive_folder_id from users where id=$1", u) == "fold2"


@respx.mock
async def test_concurrent_first_uploads_create_one_folder(db):
    import asyncio
    u = await _user(db)
    respx.post(TOKEN).respond(json={"access_token": "a", "expires_in": 3600})
    ids = iter(["fold1", "fold2"])

    async def slow_create(request):
        await asyncio.sleep(0.05)  # both uploads are mid-flight before either stores its folder
        return httpx.Response(200, json={"id": next(ids)})
    folder = respx.post(FILES).mock(side_effect=slow_create)
    assert await asyncio.gather(drive.ensure_folder(u), drive.ensure_folder(u)) == ["fold1", "fold1"]
    assert folder.call_count == 1


@respx.mock
async def test_file_gone_from_drive(db):
    u = await _user(db)
    respx.post(TOKEN).respond(json={"access_token": "a", "expires_in": 3600})
    respx.get(f"{FILES}/f1").respond(404)
    respx.patch(f"{FILES}/f1").respond(404)
    with pytest.raises(drive.DriveFileGone):
        await drive.download(u, "f1")
    with pytest.raises(drive.DriveFileGone):
        await drive.rename(u, "f1", "x.pdf")
    await drive.trash(u, "f1")  # already gone counts as trashed


def test_clean_location_normalizes_nested_folder_path():
    assert drive.clean_location(r"Taxes\2026/Reports") == "Taxes/2026/Reports"
    assert drive.clean_location("  <Private>/../") == "Private"


@respx.mock
async def test_move_and_share_file(db):
    u = await _user(db)
    await db.execute("update users set drive_folder_id='root' where id=$1", u)
    respx.post(TOKEN).respond(json={"access_token": "a", "expires_in": 3600})
    respx.get(FILES).respond(json={"files": [{"id": "dest"}]})
    move = respx.patch(f"{FILES}/f1").respond(json={"id": "f1"})
    respx.get(f"{FILES}/f1").mock(side_effect=[
        httpx.Response(200, json={"parents": ["old"]}),
        httpx.Response(200, json={"webViewLink": "https://drive.google.com/file/d/f1/view"}),
    ])
    perm = respx.post(f"{FILES}/f1/permissions").respond(json={"id": "perm"})
    await drive.move_file(u, "f1", "Taxes/2026")
    link = await drive.share_file(u, "f1", "friend@example.com", "reader", "Please review.")
    assert link == "https://drive.google.com/file/d/f1/view"
    assert move.calls[0].request.url.params["addParents"] == "dest"
    assert move.calls[0].request.url.params["removeParents"] == "old"
    assert json.loads(perm.calls[0].request.content) == {
        "type": "user", "role": "reader", "emailAddress": "friend@example.com"}
    assert perm.calls[0].request.url.params["emailMessage"] == "Please review."
