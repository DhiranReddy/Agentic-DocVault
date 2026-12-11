import hashlib
import logging
import mimetypes
from datetime import date
from pathlib import PurePath

import asyncpg

from app.services import auth, docs, extract, filing
from app.integrations import drive
from app.channels import Chat, Incoming
from app.core.logging import event

log = logging.getLogger(__name__)

MAX_FILE_BYTES = 20 * 1024 * 1024
TOO_BIG = "That file is over 20 MB, I can't take it yet."


async def save_incoming_file(user_id: int, msg: Incoming, chat: Chat, location: str | None = None) -> None:
    mime = msg.mime or "application/octet-stream"
    filename = msg.file_name or "document"
    ext = PurePath(filename).suffix or mimetypes.guess_extension(mime) or ""
    try:
        data = await chat.download(msg.file_ref)
        if len(data) > MAX_FILE_BYTES:  # channels that don't report size up front (WhatsApp)
            event(log, logging.WARNING, "file_too_large", channel=msg.channel)
            await chat.send_text(TOO_BIG)
            return
        sha = hashlib.sha256(data).hexdigest()
        if existing := await docs.find_by_hash(user_id, sha):
            event(log, logging.INFO, "duplicate_file_ignored", channel=msg.channel)
            await chat.send_text(f"Already saved as {existing.title}")
            return
        meta, content = await extract.describe(data, mime, filename, msg.caption)
        unfiled = False
        if location is None:
            try:
                location = await filing.choose_location(user_id, msg, meta, content)
            except filing.FolderSelectionError:  # never hold a file back over a folder name
                location, unfiled = "", True
        name = extract.drive_name(meta, ext, date.today())
        if location:
            file_id, saved_location, folder_id = await drive.upload_to_location(
                user_id, location, name, data, mime)
        else:
            file_id = await drive.upload(user_id, name, data, mime)
            saved_location = ""
            folder_id = None
        try:
            row = await docs.insert_doc(
                user_id, drive_file_id=file_id, title=meta.title, mime=mime, size=len(data), sha256=sha,
                doc_type=meta.doc_type, doc_date=meta.doc_date, issuer=meta.issuer, summary=meta.summary,
                keywords=meta.keywords, content_text=content, source_channel=msg.channel,
                expires_on=meta.expires_on, location=saved_location, drive_folder_id=folder_id)
        except asyncpg.UniqueViolationError:  # same file raced in twice; keep the first
            try:
                await drive.trash(user_id, file_id)
            except Exception:
                event(log, logging.WARNING, "duplicate_file_cleanup_failed", channel=msg.channel, exc_info=True)
            existing = await docs.find_by_hash(user_id, sha)
            await chat.send_text(f"Already saved as {existing.title if existing else meta.title}")
            return
        folder = f"DocVault/{saved_location}" if saved_location else "DocVault"
        event(log, logging.INFO, "document_saved", channel=msg.channel)
        hint = f'\nI couldn\'t pick a folder. Say "move {row.title} to Taxes/2026" to file it.' if unfiled else ""
        await chat.send_text(f"Saved: {row.title}\nFolder: {folder}{hint}")
    except drive.DriveAuthError:
        link = await auth.create_link(msg.channel, msg.external_id)
        await chat.send_text(f"Your Drive got disconnected, reconnect here: {link}")
    except Exception:
        event(log, logging.ERROR, "document_save_failed", channel=msg.channel, exc_info=True)
        await chat.send_text("Couldn't save that, please try again.")
