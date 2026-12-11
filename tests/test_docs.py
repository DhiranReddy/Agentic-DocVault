from datetime import date

from app.services import docs


async def _user(db, sub="s"):
    return await db.fetchval("insert into users(google_sub) values($1) returning id", sub)


async def _doc(u, title, sha, content="", doc_type="bill", doc_date=None, issuer=""):
    return await docs.insert_doc(
        u, drive_file_id=f"drv-{sha}", title=title, mime="application/pdf", size=1, sha256=sha,
        doc_type=doc_type, doc_date=doc_date, issuer=issuer, summary="", keywords="",
        content_text=content, source_channel="telegram")


async def test_search_finds_by_title_and_content(db):
    u = await _user(db)
    await _doc(u, "Electricity Bill", "a", content="units consumed")
    await _doc(u, "Passport", "b", doc_type="id")
    assert [d.title for d in await docs.search_docs(u, "electricity")] == ["Electricity Bill"]
    assert [d.title for d in await docs.search_docs(u, "units")] == ["Electricity Bill"]


async def test_search_tolerates_typo(db):
    u = await _user(db)
    await _doc(u, "Electricity Bill", "a")
    assert [d.title for d in await docs.search_docs(u, "electrcity")] == ["Electricity Bill"]


async def test_search_filters_type_and_date(db):
    u = await _user(db)
    await _doc(u, "Power bill November", "a", doc_date=date(2026, 11, 5))
    await _doc(u, "Power bill December", "b", doc_date=date(2026, 12, 5))
    got = await docs.search_docs(u, "bill", date_from=date(2026, 12, 1))
    assert [d.title for d in got] == ["Power bill December"]
    assert await docs.search_docs(u, "bill", doc_type="id") == []


async def test_search_scoped_to_user(db):
    a, b = await _user(db, "a"), await _user(db, "b")
    bdoc = await _doc(b, "Electricity Bill", "x")
    assert await docs.search_docs(a, "electricity") == []
    assert await docs.list_recent(a) == []
    assert await docs.get_doc(a, bdoc.id) is None
    await docs.rename_doc(a, bdoc.id, "hacked")
    await docs.delete_doc(a, bdoc.id)
    assert (await docs.get_doc(b, bdoc.id)).title == "Electricity Bill"


async def test_find_by_hash(db):
    u = await _user(db)
    d = await _doc(u, "Electricity Bill", "h1")
    assert (await docs.find_by_hash(u, "h1")).id == d.id
    assert await docs.find_by_hash(u, "nope") is None


async def test_recent_chat_returns_last_n_oldest_first(db):
    u = await _user(db)
    for i in range(1, 13):
        await docs.add_chat_message(u, "user", f"m{i}")
    assert [c for _, c in await docs.recent_chat(u, 10)] == [f"m{i}" for i in range(3, 13)]


async def test_public_excludes_content_and_drive_id(db):
    u = await _user(db)
    d = await _doc(u, "Electricity Bill", "a", content="secret text", doc_date=date(2026, 12, 5))
    assert set(d.public()) == {"doc_id", "title", "doc_type", "doc_date", "issuer", "summary", "expires_on",
                               "location"}
    assert d.public()["doc_date"] == "2026-12-05"
