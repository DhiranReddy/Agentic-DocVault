async def test_schema_creates_tables_and_tsvector(db):
    uid = await db.fetchval("insert into users(google_sub,email) values('s','e@x') returning id")
    await db.execute("""insert into documents(user_id,drive_file_id,title,mime,size,sha256,doc_type,summary,content_text,source_channel)
        values($1,'f','Electricity Bill','application/pdf',1,'h','bill','Dec bill','units consumed','telegram')""", uid)
    assert await db.fetchval("select search_tsv @@ websearch_to_tsquery('english','electricity') from documents")
    for t in ["chat_identities", "link_tokens", "chat_messages", "processed_updates"]:
        assert await db.fetchval("select to_regclass($1)", t)


async def test_every_migration_recorded_and_rerun_is_noop(db):
    from pathlib import Path
    from app import database as dbmod
    files = sorted(p.stem for p in (Path(dbmod.__file__).parent / "migrations").glob("*.sql"))
    assert files and files[0].startswith("001")
    assert [r["version"] for r in await db.fetch("select version from schema_migrations order by version")] == files
    await dbmod.migrate(db)  # second run applies nothing and doesn't fail
    assert await db.fetchval("select count(*) from schema_migrations") == len(files)


def test_neon_pooler_disables_statement_cache():
    from app import database as dbmod
    assert dbmod._pool_kwargs("postgresql://u:p@ep-x-pooler.us-east-2.aws.neon.tech/db")["statement_cache_size"] == 0
    assert "statement_cache_size" not in dbmod._pool_kwargs("postgresql://localhost/db")
