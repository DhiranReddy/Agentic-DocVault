import dataclasses
import os

import pytest

from app import main
from app.core import config


@pytest.fixture
def files(tmp_path, monkeypatch):
    def write(env_text: str, yaml_text: str) -> None:
        (tmp_path / ".env").write_text(env_text, encoding="utf-8")
        (tmp_path / "config.yaml").write_text(yaml_text, encoding="utf-8")
        monkeypatch.setenv("ENV_FILE", str(tmp_path / ".env"))
        monkeypatch.setenv("CONFIG_FILE", str(tmp_path / "config.yaml"))
    yield write
    for key in ("DATABASE_URL", "OPERATOR_NAME"):  # load_dotenv writes straight into os.environ
        os.environ.pop(key, None)


def test_environment_then_dotenv_then_secrets_file_then_default(files, monkeypatch):
    monkeypatch.setenv("POSTMARK_SERVER_TOKEN", "env-token")
    files("DATABASE_URL=postgresql://dotenv/db\nOPERATOR_NAME=Acme\n",
          'database:\n  url: "postgresql://yaml/db"\n'
          'postmark:\n  server_token: "yaml-token"\n')
    s = config.load_settings()
    assert s.postmark_server_token == "env-token"
    assert s.database_url == "postgresql://dotenv/db"
    assert s.operator_name == "Acme"
    assert s.log_level == "INFO"


def test_secrets_file_used_when_environment_is_blank_and_placeholders_ignored(files, monkeypatch):
    monkeypatch.setenv("POSTMARK_SERVER_TOKEN", "  ")
    files("", 'postmark:\n  server_token: "yaml-token"\ndatabase:\n  url: "<postgresql://user:pw@host/db>"\n')
    s = config.load_settings()
    assert s.postmark_server_token == "yaml-token"
    assert s.database_url == ""


@pytest.mark.parametrize("yaml_text, message", [
    ('telegram:\n  bot_tokn: "x"\n', r"unknown key\(s\) in 'telegram': bot_tokn"),
    ('telegram:\n  bot_username: "x"\n', r"unknown key\(s\) in 'telegram': bot_username\. config.yaml holds only secrets"),
    ('app:\n  log_level: "DEBUG"\n', "unknown section 'app'"),
    ('telegram: "x"\n', "must contain key: value pairs"),
])
def test_mistakes_in_secrets_file_are_reported(files, yaml_text, message):
    files("", yaml_text)
    with pytest.raises(ValueError, match=message):
        config.load_settings()


async def test_server_names_missing_settings_and_refuses_to_start_without_database(monkeypatch, caplog):
    monkeypatch.setattr(main, "settings", dataclasses.replace(main.settings, database_url="", llm_model=""))
    with pytest.raises(RuntimeError, match="DATABASE_URL is not set"):
        async with main.lifespan(main.app):
            pass
    missing = {r.event_fields["reason"] for r in caplog.records if getattr(r, "event_name", "") == "setting_missing"}
    assert missing == {"database_url", "llm_model"}
