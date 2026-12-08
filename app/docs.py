from dataclasses import dataclass
from datetime import date

from app.db import pool

_COLS = "id, drive_file_id, title, mime, doc_type, doc_date, issuer, summary, expires_on"


@dataclass
class DocRow:
    id: int
    drive_file_id: str
    title: str
    mime: str
    doc_type: str
    doc_date: date | None
    issuer: str
    summary: str
    expires_on: date | None = None

    def public(self) -> dict:
        return {
            "doc_id": self.id,
            "title": self.title,
            "doc_type": self.doc_type,
            "doc_date": self.doc_date.isoformat() if self.doc_date else None,
            "issuer": self.issuer,
            "summary": self.summary,
            "expires_on": self.expires_on.isoformat() if self.expires_on else None,
        }


def _row(r) -> DocRow | None:
    return DocRow(**dict(r)) if r else None


async def find_by_hash(user_id: int, sha256: str) -> DocRow | None:
    return _row(await pool().fetchrow(f"select {_COLS} from documents where user_id=$1 and sha256=$2", user_id, sha256))


async def has_drive_file(user_id: int, drive_file_id: str) -> bool:
    return bool(await pool().fetchval(
        "select 1 from documents where user_id=$1 and drive_file_id=$2", user_id, drive_file_id))


async def insert_doc(user_id: int, *, drive_file_id, title, mime, size, sha256, doc_type, doc_date,
                     issuer, summary, keywords, content_text, source_channel, expires_on=None) -> DocRow:
    return _row(await pool().fetchrow(
        f"""insert into documents(user_id, drive_file_id, title, mime, size, sha256, doc_type, doc_date,
                                  issuer, summary, keywords, content_text, source_channel, expires_on)
            values($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14) returning {_COLS}""",
        user_id, drive_file_id, title, mime, size, sha256, doc_type, doc_date,
        issuer, summary, keywords, content_text, source_channel, expires_on))


async def search_docs(user_id: int, query: str, doc_type: str | None = None, date_from: date | None = None,
                      date_to: date | None = None, limit: int = 5) -> list[DocRow]:
    rows = await pool().fetch(
        f"""select {_COLS} from documents
            where user_id = $1
              and ($3::text is null or doc_type = $3)
              and ($4::date is null or doc_date >= $4)
              and ($5::date is null or doc_date <= $5)
              and (search_tsv @@ websearch_to_tsquery('english', $2) or similarity(title, $2) > 0.3)
            order by ts_rank(search_tsv, websearch_to_tsquery('english', $2)) + similarity(title, $2)
                   + 0.1 / (1 + extract(epoch from now() - created_at) / 2592000) desc
            limit $6""",
        user_id, query, doc_type, date_from, date_to, limit)
    return [_row(r) for r in rows]


async def list_recent(user_id: int, limit: int = 5) -> list[DocRow]:
    rows = await pool().fetch(
        f"select {_COLS} from documents where user_id=$1 order by created_at desc, id desc limit $2", user_id, limit)
    return [_row(r) for r in rows]


async def get_doc(user_id: int, doc_id: int) -> DocRow | None:
    return _row(await pool().fetchrow(f"select {_COLS} from documents where user_id=$1 and id=$2", user_id, doc_id))


async def get_content(user_id: int, doc_id: int) -> str | None:
    return await pool().fetchval("select content_text from documents where user_id=$1 and id=$2", user_id, doc_id)


async def rename_doc(user_id: int, doc_id: int, title: str) -> None:
    await pool().execute("update documents set title=$3 where user_id=$1 and id=$2", user_id, doc_id, title)


async def delete_doc(user_id: int, doc_id: int) -> None:
    await pool().execute("delete from documents where user_id=$1 and id=$2", user_id, doc_id)


async def add_chat_message(user_id: int, role: str, content: str) -> None:
    await pool().execute("insert into chat_messages(user_id, role, content) values($1,$2,$3)", user_id, role, content)


async def recent_chat(user_id: int, limit: int = 10) -> list[tuple[str, str]]:
    rows = await pool().fetch(
        "select role, content from (select id, role, content from chat_messages where user_id=$1 "
        "order by id desc limit $2) t order by id", user_id, limit)
    return [(r["role"], r["content"]) for r in rows]
