import asyncio
import json
import secrets
import time

import httpx

from app import auth
from app.config import settings
from app.db import pool

TOKEN_URL = "https://oauth2.googleapis.com/token"
FILES = "https://www.googleapis.com/drive/v3/files"
UPLOAD = "https://www.googleapis.com/upload/drive/v3/files"
FOLDER_NAME = "DocVault"

# ponytail: per-process access-token cache; fine for one instance
_tokens: dict[int, tuple[str, float]] = {}


class DriveAuthError(Exception):
    """The user's Google refresh token is missing, revoked or expired."""


class DriveFileGone(Exception):
    """The file was deleted from the user's Drive outside DocVault."""


# ponytail: per-process locks; with several instances add a conditional update on drive_folder_id
_folder_locks: dict[int, asyncio.Lock] = {}


async def access_token(user_id: int, force: bool = False) -> str:
    cached = _tokens.get(user_id)
    if cached and not force and cached[1] > time.time():
        return cached[0]
    enc = await pool().fetchval("select drive_refresh_token_enc from users where id=$1", user_id)
    if not enc:
        raise DriveAuthError("no refresh token")
    async with httpx.AsyncClient(timeout=15) as c:
        r = await c.post(TOKEN_URL, data={
            "client_id": settings.google_client_id,
            "client_secret": settings.google_client_secret,
            "refresh_token": auth.decrypt(enc),
            "grant_type": "refresh_token",
        })
    if r.status_code == 400 and r.json().get("error") == "invalid_grant":
        _tokens.pop(user_id, None)
        raise DriveAuthError("invalid_grant")
    r.raise_for_status()
    body = r.json()
    _tokens[user_id] = (body["access_token"], time.time() + body.get("expires_in", 3600) - 60)
    return body["access_token"]


async def _request(user_id: int, method: str, url: str, **kw) -> httpx.Response:
    """Authenticated Drive call: on 401 refresh once and retry; a second 401 means access is gone."""
    async with httpx.AsyncClient(timeout=60) as c:
        for force in (False, True):
            headers = {**kw.pop("headers", {}), "Authorization": f"Bearer {await access_token(user_id, force)}"}
            kw["headers"] = headers
            r = await c.request(method, url, **kw)
            if r.status_code != 401:
                return r
    _tokens.pop(user_id, None)
    raise DriveAuthError("401 after refresh")


async def ensure_folder(user_id: int) -> str:
    async with _folder_locks.setdefault(user_id, asyncio.Lock()):  # an album's first files arrive together
        return await _ensure_folder(user_id)


async def _ensure_folder(user_id: int) -> str:
    folder = await pool().fetchval("select drive_folder_id from users where id=$1", user_id)
    if folder:
        return folder
    r = await _request(user_id, "POST", FILES, params={"fields": "id"},
                       json={"name": FOLDER_NAME, "mimeType": "application/vnd.google-apps.folder"})
    r.raise_for_status()
    folder = r.json()["id"]
    await pool().execute("update users set drive_folder_id=$2 where id=$1", user_id, folder)
    return folder


async def _upload_into(user_id: int, folder: str, name: str, data: bytes, mime: str) -> httpx.Response:
    boundary = secrets.token_hex(16)
    meta = json.dumps({"name": name, "parents": [folder]})
    body = (f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n{meta}\r\n"
            f"--{boundary}\r\nContent-Type: {mime}\r\n\r\n").encode() + data + f"\r\n--{boundary}--".encode()
    return await _request(user_id, "POST", UPLOAD, params={"uploadType": "multipart", "fields": "id,trashed"},
                          content=body, headers={"Content-Type": f"multipart/related; boundary={boundary}"})


async def upload(user_id: int, name: str, data: bytes, mime: str) -> str:
    r = await _upload_into(user_id, await ensure_folder(user_id), name, data, mime)
    # 404: user deleted the DocVault folder. trashed: user put it in the trash, so this file is in the
    # trash too and Drive would purge it in 30 days. Either way: make a new folder and upload again once.
    if r.status_code == 404 or (r.status_code == 200 and r.json().get("trashed")):
        await pool().execute("update users set drive_folder_id=null where id=$1", user_id)
        r = await _upload_into(user_id, await ensure_folder(user_id), name, data, mime)
    r.raise_for_status()
    return r.json()["id"]


def _check(r, file_id: str):
    if r.status_code == 404:
        raise DriveFileGone(file_id)
    r.raise_for_status()
    return r


async def metadata(user_id: int, file_id: str) -> dict:
    r = await _request(user_id, "GET", f"{FILES}/{file_id}", params={"fields": "name,mimeType,size,trashed"})
    return _check(r, file_id).json()


async def download(user_id: int, file_id: str) -> bytes:
    return _check(await _request(user_id, "GET", f"{FILES}/{file_id}", params={"alt": "media"}), file_id).content


async def rename(user_id: int, file_id: str, name: str) -> None:
    _check(await _request(user_id, "PATCH", f"{FILES}/{file_id}", json={"name": name}), file_id)


async def trash(user_id: int, file_id: str) -> None:
    try:
        _check(await _request(user_id, "PATCH", f"{FILES}/{file_id}", json={"trashed": True}), file_id)
    except DriveFileGone:
        pass  # already gone is as good as trashed
