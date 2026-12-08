async def test_schema_creates_tables_and_tsvector(db):
    uid = await db.fetchval("insert into users(google_sub,email) values('s','e@x') returning id")
    await db.execute("""insert into documents(user_id,drive_file_id,title,mime,size,sha256,doc_type,summary,content_text,source_channel)
        values($1,'f','Electricity Bill','application/pdf',1,'h','bill','Dec bill','units consumed','telegram')""", uid)
    assert await db.fetchval("select search_tsv @@ websearch_to_tsquery('english','electricity') from documents")
    for t in ["chat_identities", "link_tokens", "chat_messages", "processed_updates"]:
        assert await db.fetchval("select to_regclass($1)", t)
