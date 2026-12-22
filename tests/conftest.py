import os

# Tests use only the values below, never a developer's own .env or config.yaml.
os.environ["ENV_FILE"] = ""
os.environ["CONFIG_FILE"] = ""
os.environ.setdefault("FERNET_KEY", "x3LL1Yk1ZcG6pYw5d6wq7yqgS5sKqk0E1o3qkU9r0nE=")
os.environ.setdefault("PUBLIC_BASE_URL", "https://docvault.test")
os.environ.setdefault("TELEGRAM_BOT_TOKEN", "TT")
os.environ.setdefault("TELEGRAM_WEBHOOK_SECRET", "whsec")
os.environ.setdefault("TELEGRAM_BOT_USERNAME", "DocVaultBot")
os.environ.setdefault("CRON_SECRET", "cronsecret")
os.environ.setdefault("POSTMARK_INBOUND_ADDRESS", "abc123@inbound.postmarkapp.com")
os.environ.setdefault("POSTMARK_WEBHOOK_SECRET", "pmsecret")
os.environ.setdefault("GOOGLE_API_KEY", "gkey")
os.environ.setdefault("GOOGLE_APP_ID", "123456")
os.environ.setdefault("WHATSAPP_DISPLAY_NUMBER", "919000000000")
os.environ.setdefault("GOOGLE_CLIENT_ID", "gid")
os.environ.setdefault("GOOGLE_CLIENT_SECRET", "gsecret")
os.environ.setdefault("LLM_BASE_URL", "https://llm.test/v1")
os.environ.setdefault("LLM_API_KEY", "k")
os.environ.setdefault("LLM_MODEL", "text-model")
os.environ.setdefault("LLM_VISION_MODEL", "vision-model")
os.environ.setdefault("WHATSAPP_TOKEN", "WT")
os.environ.setdefault("WHATSAPP_PHONE_NUMBER_ID", "PN")
os.environ.setdefault("WHATSAPP_APP_SECRET", "wasecret")
os.environ.setdefault("WHATSAPP_VERIFY_TOKEN", "waverify")

import pytest
from app import database as dbmod

TEST_DSN = os.environ.get("TEST_DATABASE_URL", "postgresql://localhost/docvault_test")


@pytest.fixture(scope="session")
async def _pool():
    pool = await dbmod.init_pool(TEST_DSN)
    yield pool
    await pool.close()


@pytest.fixture
async def db(_pool):
    tables = await _pool.fetch("select tablename from pg_tables where schemaname='public' and tablename <> 'schema_migrations'")
    await _pool.execute("truncate " + ",".join(t["tablename"] for t in tables) + " restart identity cascade")
    return _pool
