from dataclasses import dataclass
from datetime import date

from app.database import pool

_COLS = "id, drive_file_id, drive_folder_id, title, mime, doc_type, doc_date, issuer, summary, expires_on, location"


@dataclass
class DocRow:
    id: int
    drive_file_id: str
    drive_folder_id: str | None
    title: str
    mime: str
    doc_type: str
    doc_date: date | None
    issuer: str
    summary: str
    expires_on: date | None = None
    location: str = ""

    def public(self) -> dict:
        return {
            "doc_id": self.id,
            "title": self.title,
            "doc_type": self.doc_type,
            "doc_date": self.doc_date.isoformat() if self.doc_date else None,
            "issuer": self.issuer,
            "summary": self.summary,
            "expires_on": self.expires_on.isoformat() if self.expires_on else None,
            "location": self.location,
        }


def _row(r) -> DocRow | None:
    return DocRow(**dict(r)) if r else None


async def find_by_hash(user_id: int, sha256: str) -> DocRow | None:
    return _row(await pool().fetchrow(f"select {_COLS} from documents where user_id=$1 and sha256=$2", user_id, sha256))


async def has_drive_file(user_id: int, drive_file_id: str) -> bool:
    return bool(await pool().fetchval(
        "select 1 from documents where user_id=$1 and drive_file_id=$2", user_id, drive_file_id))


async def insert_doc(user_id: int, *, drive_file_id, title, mime, size, sha256, doc_type, doc_date,
                     issuer, summary, keywords, content_text, source_channel, expires_on=None,
                     location="", drive_folder_id=None) -> DocRow:
    return _row(await pool().fetchrow(
        f"""insert into documents(user_id, drive_file_id, title, mime, size, sha256, doc_type, doc_date,
                                  issuer, summary, keywords, content_text, source_channel, expires_on, location,
                                  drive_folder_id)
            values($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15,$16) returning {_COLS}""",
        user_id, drive_file_id, title, mime, size, sha256, doc_type, doc_date,
        issuer, summary, keywords, content_text, source_channel, expires_on, location, drive_folder_id))


async def search_docs(user_id: int, query: str, doc_type: str | None = None, date_from: date | None = None,
                      date_to: date | None = None, location: str | None = None, limit: int = 5) -> list[DocRow]:
    rows = await pool().fetch(
        f"""select {_COLS} from documents
            where user_id = $1
              and ($3::text is null or doc_type = $3)
              and ($4::date is null or doc_date >= $4)
              and ($5::date is null or doc_date <= $5)
              and ($7::text is null or location ilike $7 || '%')
              and (search_tsv @@ websearch_to_tsquery('english', $2) or similarity(title, $2) > 0.3)
            order by ts_rank(search_tsv, websearch_to_tsquery('english', $2)) + similarity(title, $2)
                   + 0.1 / (1 + extract(epoch from now() - created_at) / 2592000) desc
            limit $6""",
        user_id, query, doc_type, date_from, date_to, limit, location)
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


async def move_doc(user_id: int, doc_id: int, location: str, drive_folder_id: str) -> None:
    await pool().execute(
        "update documents set location=$3, drive_folder_id=$4 where user_id=$1 and id=$2",
        user_id, doc_id, location, drive_folder_id)


async def delete_doc(user_id: int, doc_id: int) -> None:
    await pool().execute("delete from documents where user_id=$1 and id=$2", user_id, doc_id)


async def add_chat_message(user_id: int, role: str, content: str) -> None:
    await pool().execute("insert into chat_messages(user_id, role, content) values($1,$2,$3)", user_id, role, content)


async def recent_chat(user_id: int, limit: int = 10) -> list[tuple[str, str]]:
    rows = await pool().fetch(
        "select role, content from (select id, role, content from chat_messages where user_id=$1 "
        "order by id desc limit $2) t order by id", user_id, limit)
    return [(r["role"], r["content"]) for r in rows]


async def recent_locations(user_id: int, limit: int = 30) -> list[str]:
    rows = await pool().fetch(
        "select location from documents where user_id=$1 and location <> '' "
        "group by location order by max(created_at) desc limit $2", user_id, limit)
    return [r["location"] for r in rows]


async def save_bundle(user_id: int, name: str, doc_ids: list[int]) -> list[str]:
    """Create or replace the user's bundle called `name` (case-insensitive). Ignores ids that aren't theirs."""
    async with pool().acquire() as conn, conn.transaction():
        await conn.execute("delete from bundles where user_id=$1 and lower(name)=lower($2)", user_id, name)
        bundle_id = await conn.fetchval("insert into bundles(user_id, name) values($1,$2) returning id", user_id, name)
        rows = await conn.fetch(
            """insert into bundle_docs(bundle_id, doc_id, position)
               select $1, d.id, array_position($3::bigint[], d.id) from documents d
               where d.user_id = $2 and d.id = any($3::bigint[])
               returning doc_id""", bundle_id, user_id, doc_ids)
        kept = {r["doc_id"] for r in rows}
        titles = {r["id"]: r["title"] for r in await conn.fetch(
            "select id, title from documents where id = any($1::bigint[])", list(kept))}
    return [titles[i] for i in doc_ids if i in kept]


async def get_bundle(user_id: int, name: str) -> list[DocRow] | None:
    bundle_id = await pool().fetchval(
        "select id from bundles where user_id=$1 and lower(name)=lower($2)", user_id, name)
    if bundle_id is None:
        return None
    rows = await pool().fetch(
        f"select {', '.join('d.' + c for c in _COLS.split(', '))} from bundle_docs b join documents d on d.id = b.doc_id "
        "where b.bundle_id=$1 order by b.position", bundle_id)
    return [_row(r) for r in rows]


async def list_bundles(user_id: int) -> list[tuple[str, list[str]]]:
    rows = await pool().fetch(
        """select b.name, coalesce(array_agg(d.title order by bd.position) filter (where d.id is not null), '{}') titles
           from bundles b left join bundle_docs bd on bd.bundle_id = b.id left join documents d on d.id = bd.doc_id
           where b.user_id=$1 group by b.id, b.name order by b.name""", user_id)
    return [(r["name"], list(r["titles"])) for r in rows]
