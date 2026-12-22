"""Index files the user picked from their existing Drive. They stay where they are; nothing is uploaded."""
import hashlib
import logging

from app.services import docs, extract, saving
from app.integrations import drive
from app.channels import Chat
from app.core.logging import event

log = logging.getLogger(__name__)


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


async def import_files(user_id: int, file_ids: list[str], chat: Chat) -> None:
    imported, native, too_big, dup, failed = [], 0, [], 0, []
    for fid in file_ids:
        try:
            if await docs.has_drive_file(user_id, fid):
                dup += 1
                continue
            meta = await drive.metadata(user_id, fid)
            mime, name = meta.get("mimeType", ""), meta.get("name", "file")
            if mime.startswith("application/vnd.google-apps.") or meta.get("trashed"):
                native += 1
                continue
            if int(meta.get("size") or 0) > saving.MAX_FILE_BYTES:
                too_big.append(name)
                continue
            data = await drive.download(user_id, fid)
            sha = hashlib.sha256(data).hexdigest()
            if await docs.find_by_hash(user_id, sha):
                dup += 1
                continue
            m, content = await extract.describe(data, mime, name, None)
            row = await docs.insert_doc(
                user_id, drive_file_id=fid, title=m.title, mime=mime, size=len(data), sha256=sha,
                doc_type=m.doc_type, doc_date=m.doc_date, issuer=m.issuer, summary=m.summary, keywords=m.keywords,
                content_text=content, source_channel="import", expires_on=m.expires_on)
            imported.append(row.title)
        except drive.DriveAuthError:
            await chat.send_text("Your Drive got disconnected. Send /connect to reconnect, then /import again.")
            return
        except Exception:
            event(log, logging.ERROR, "document_import_failed", exc_info=True)
            failed.append(fid)
    if not imported and dup and not (native or too_big or failed):
        await chat.send_text("Nothing new to import: those files are already in your vault.")
        return
    skipped = []
    if native:
        skipped.append("Google Docs/Sheets/folders can't be imported")
    if too_big:
        skipped.append("over 20 MB: " + ", ".join(too_big))
    if dup:
        skipped.append(f"{dup} already in your vault")
    if failed:
        skipped.append(f"{len(failed)} couldn't be read")
    text = f"Imported {_plural(len(imported), 'document')}" + (": " + ", ".join(imported) if imported else "") + "."
    if skipped:
        text += f" Skipped {native + len(too_big) + dup + len(failed)} ({'; '.join(skipped)})."
    event(log, logging.INFO, "import_completed", document_count=len(imported),
          count=native + len(too_big) + dup + len(failed))
    await chat.send_text(text)
