import logging
from collections.abc import Callable
from datetime import date

from app.channels import Chat
from app.core.config import settings
from app.core.logging import event
from app.database import pool

log = logging.getLogger(__name__)

THRESHOLDS = (1, 7, 30)  # days before expiry / due date


def _text(title: str, doc_type: str, when: date, days: int) -> str:
    verb = "is due on" if doc_type == "bill" else "expires on"
    rel = "today" if days == 0 else "tomorrow" if days == 1 else f"in {days} days"
    return f"Reminder: your {title} {verb} {when.day} {when:%b %Y} ({rel})."


async def _deliver(user_id: int, text: str, chat_for: Callable[[str, str], Chat]) -> bool:
    chats = await pool().fetch(
        "select channel, external_id, last_seen_at > now() - interval '23 hours' as in_window "
        "from chat_identities where user_id=$1 order by last_seen_at desc", user_id)
    for c in chats:
        try:
            if c["channel"] == "whatsapp" and not c["in_window"]:
                if not settings.whatsapp_reminder_template:
                    continue  # WhatsApp drops free text 24h after the user's last message
                await chat_for(c["channel"], c["external_id"]).send_template(text)
            else:
                await chat_for(c["channel"], c["external_id"]).send_text(text)
            return True
        except Exception:
            event(log, logging.WARNING, "reminder_delivery_failed", channel=c["channel"], exc_info=True)
    return False


async def run(today: date, chat_for: Callable[[str, str], Chat]) -> int:
    """Send each doc at most one reminder per threshold; a doc saved late skips the thresholds it missed."""
    rows = await pool().fetch(
        """select d.id, d.user_id, d.title, d.doc_type, d.expires_on from documents d join users u on u.id = d.user_id
           where u.reminders_enabled and d.expires_on between $1::date and $1::date + $2::int""", today, max(THRESHOLDS))
    sent = 0
    for r in rows:
        days = (r["expires_on"] - today).days
        threshold = min(t for t in THRESHOLDS if t >= days)
        if await pool().fetchval("select 1 from reminders_sent where doc_id=$1 and days_before=$2", r["id"], threshold):
            continue
        if await _deliver(r["user_id"], _text(r["title"], r["doc_type"], r["expires_on"], days), chat_for):
            await pool().executemany(
                "insert into reminders_sent(doc_id, days_before) values($1,$2) on conflict do nothing",
                [(r["id"], t) for t in THRESHOLDS if t >= threshold])
            sent += 1
    event(log, logging.INFO, "reminders_completed", count=sent)
    return sent
