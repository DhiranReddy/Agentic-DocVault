"""Prepare and approve outbound document deliveries."""
import json
import logging
import mimetypes
import re

from app.channels import Chat
from app.core.logging import event
from app.database import pool
from app.integrations import drive, outbound_email
from app.services import docs

log = logging.getLogger(__name__)

MAX_DOCUMENTS = 10
MAX_ATTACHMENT_BYTES = 7 * 1024 * 1024
EMAIL_RE = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$")
YES = {"yes", "y"}
NO = {"no", "n", "cancel"}


async def prepare(
    user_id: int, channel: str, external_id: str, chat: Chat, args: dict,
) -> dict:
    method = args.get("method")
    recipient = args.get("recipient")
    ids = args.get("doc_ids")
    subject = args.get("subject", "")
    message = args.get("message")
    role = args.get("role", "reader")
    if method not in ("email", "drive"):
        return {"error": "Choose email or drive."}
    if not isinstance(recipient, str) or not EMAIL_RE.fullmatch(recipient.strip()):
        return {"error": "Provide one valid recipient email address."}
    if (not isinstance(ids, list) or not 1 <= len(ids) <= MAX_DOCUMENTS
            or any(type(i) is not int or i <= 0 for i in ids) or len(set(ids)) != len(ids)):
        return {"error": f"Choose 1 to {MAX_DOCUMENTS} distinct documents."}
    if not isinstance(message, str) or not message.strip() or len(message) > 1200:
        return {"error": "Provide a message of 1 to 1200 characters."}
    if not isinstance(subject, str) or len(subject) > 150 or "\n" in subject or "\r" in subject:
        return {"error": "Subject must be a single line of at most 150 characters."}
    if method == "email" and not subject.strip():
        return {"error": "An email subject is required."}
    if role not in ("reader", "commenter"):
        return {"error": "Drive access must be reader or commenter."}

    documents = []
    for doc_id in ids:
        doc = await docs.get_doc(user_id, doc_id)
        if not doc:
            return {"error": "A selected document was not found in your vault."}
        documents.append({
            "id": doc.id, "file_id": doc.drive_file_id, "title": doc.title,
            "mime": doc.mime, "location": doc.location,
        })

    payload = {
        "method": method, "recipient": recipient.strip(), "documents": documents,
        "subject": subject.strip(), "message": message.strip(), "role": role,
    }
    lines = [
        "Review your draft before sending:",
        f"Delivery: {'Email attachments' if method == 'email' else 'Google Drive access'}",
        f"To: {payload['recipient']}",
        *([f"Subject: {payload['subject']}"] if method == "email"
          else [f"Access: {role} (Google sends one notification per document)"]),
        "Documents:",
        *[f"- {doc['title']}{mimetypes.guess_extension(doc['mime'] or '') or ''} "
          f"(ID {doc['id']}, folder: {doc['location'] or 'DocVault'})" for doc in documents],
        f"\nMessage:\n{payload['message']}",
        "\nSend exactly this? Reply yes or no within 15 minutes. To change it, reply no and make a new request.",
    ]
    preview = "\n".join(lines)
    if len(preview) > 3500:
        return {"error": "The draft is too long to preview in chat. Choose fewer documents or a shorter message."}

    await pool().execute(
        "delete from delivery_drafts where user_id=$1 and channel=$2 and external_id=$3 and expires_at <= now()",
        user_id, channel, external_id)
    draft_id = await pool().fetchval(
        """insert into delivery_drafts(user_id, channel, external_id, payload, state)
           values($1,$2,$3,$4::jsonb,'preparing') on conflict do nothing returning id""",
        user_id, channel, external_id, json.dumps(payload))
    if draft_id is None:
        return {"error": "A draft is already pending in this chat. Reply yes or no first."}
    try:
        await chat.send_text(preview)
        activated = await pool().fetchval(
            "update delivery_drafts set state='ready' where id=$1 and state='preparing' "
            "and expires_at > now() returning id", draft_id)
        if activated is None:
            raise RuntimeError("The delivery draft expired before it could be activated")
        event(log, logging.INFO, "delivery_draft_previewed", method=method, channel=channel,
              document_count=len(documents))
    except Exception:
        await pool().execute("delete from delivery_drafts where id=$1 and state='preparing'", draft_id)
        raise
    return {"status": "delivery_previewed"}


async def reply(user_id: int, channel: str, external_id: str, text: str) -> str | None:
    row = await pool().fetchrow(
        "select id, state, expires_at > now() as valid from delivery_drafts "
        "where user_id=$1 and channel=$2 and external_id=$3", user_id, channel, external_id)
    if not row:
        return None
    if not row["valid"]:
        event(log, logging.WARNING, "delivery_draft_expired", channel=channel)
        await pool().execute("delete from delivery_drafts where id=$1 and expires_at <= now()", row["id"])
        return "That draft expired. Please request a new one."
    if row["state"] != "ready":
        return "Your draft is still being prepared. Please wait for the preview."
    answer = text.strip().lower().strip(".!")
    if answer not in YES | NO:
        return "Please reply yes to send the displayed draft, or no to cancel and make changes."
    record = await pool().fetchrow(
        "delete from delivery_drafts where id=$1 and state='ready' and expires_at > now() returning payload",
        row["id"])
    if not record:
        return "This draft is no longer available. Please request a new one."
    if answer in NO:
        event(log, logging.INFO, "delivery_draft_cancelled", channel=channel)
        return "Draft cancelled. Nothing was sent; you can request a new draft."
    event(log, logging.INFO, "delivery_draft_approved", channel=channel)
    return await _deliver(user_id, json.loads(record["payload"]))


async def _deliver(user_id: int, draft: dict) -> str:
    current = []
    for snapshot in draft["documents"]:
        doc = await docs.get_doc(user_id, snapshot["id"])
        if (not doc or doc.drive_file_id != snapshot["file_id"]
                or doc.title != snapshot["title"] or doc.mime != snapshot["mime"]
                or doc.location != snapshot["location"]):
            event(log, logging.WARNING, "delivery_document_changed")
            return "A document changed or is no longer available. Nothing was sent; please create a new draft."
        current.append(doc)
    if draft["method"] == "email":
        try:
            attachments = []
            total = 0
            for doc in current:
                data = await drive.download(user_id, doc.drive_file_id)
                total += len(data)
                if total > MAX_ATTACHMENT_BYTES:
                    event(log, logging.WARNING, "email_attachments_too_large")
                    return "Attachments exceed the 7 MiB email limit. Nothing was sent; choose smaller files."
                name = doc.title + (mimetypes.guess_extension(doc.mime or "") or "")
                attachments.append((name, data, doc.mime or "application/octet-stream"))
            await outbound_email.send_attachments(
                draft["recipient"], draft["subject"], draft["message"], attachments)
        except Exception:
            event(log, logging.ERROR, "email_delivery_unconfirmed", exc_info=True, method="email")
            return ("Email delivery failed or could not be confirmed. Check with the recipient before "
                    "creating another draft to avoid duplicates.")
        event(log, logging.INFO, "email_provider_accepted", method="email", document_count=len(current))
        return f"Email sent to {draft['recipient']} with {len(current)} document(s)."

    completed = []
    for doc in current:
        try:
            await drive.share_file(user_id, doc.drive_file_id, draft["recipient"], draft["role"], draft["message"])
        except Exception:
            event(log, logging.ERROR, "drive_sharing_unconfirmed", method="drive",
                  document_count=len(completed), exc_info=True)
            names = ", ".join(completed) if completed else "none"
            return (f"Drive sharing stopped. Confirmed shared: {names}. "
                    f"Sharing of {doc.title} could not be confirmed; remaining documents were not attempted. "
                    "Check Drive permissions before trying again.")
        completed.append(doc.title)
    event(log, logging.INFO, "drive_sharing_completed", method="drive", document_count=len(completed))
    return f"Shared {len(completed)} document(s) with {draft['recipient']} via Google Drive."
