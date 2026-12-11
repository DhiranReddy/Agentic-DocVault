"""Runtime configuration.

Secrets (tokens, passwords, keys) come from ``config/config.yaml``; everything else has its default
here. Any setting can also be set with its environment variable, which wins over both, so hosting
platforms and Docker can configure the app without a file. Precedence, highest first:

1. Real environment variables.
2. ``.env`` in the working directory; it never overrides (1).
3. ``config/config.yaml`` (secrets only), or the file named by ``CONFIG_FILE``.
4. The defaults below.

An empty value counts as unset at every level, and so does a ``"<...>"`` placeholder in the YAML.
Set ``ENV_FILE`` or ``CONFIG_FILE`` to an empty string to skip that file. See README.md, Configuration.

Every value is a string. Empty means "not configured", and the optional features check for that.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field, fields
from typing import Any

import yaml
from dotenv import load_dotenv

DEFAULT_ENV_FILE = ".env"
DEFAULT_CONFIG_FILE = os.path.join("config", "config.yaml")


def _plain(env: str, default: str = "") -> Any:
    """A non-secret setting: default here, override with the environment variable."""
    return field(default=default, metadata={"env": env, "secret": None})


def _secret(env: str, key: str) -> Any:
    """A secret: ``section.key`` in config.yaml, or the environment variable."""
    return field(default="", metadata={"env": env, "secret": key})


@dataclass(frozen=True)
class Settings:
    # -- app --
    log_level: str = _plain("LOG_LEVEL", "INFO")  # DEBUG, INFO, WARNING, ERROR or CRITICAL
    # Public https URL of this server, no trailing slash; builds sign-in and webhook links.
    public_base_url: str = _plain("PUBLIC_BASE_URL")
    # Shown on the public privacy and terms pages.
    operator_name: str = _plain("OPERATOR_NAME")
    contact_email: str = _plain("CONTACT_EMAIL")
    # Optional: a Telegram chat that receives server errors.
    admin_telegram_chat_id: str = _plain("ADMIN_TELEGRAM_CHAT_ID")
    # Sent by the scheduler as X-Cron-Secret to POST /cron/daily.
    cron_secret: str = _secret("CRON_SECRET", "security.cron_secret")

    # -- database --
    database_url: str = _secret("DATABASE_URL", "database.url")

    # -- security --
    # Encrypts users' Drive tokens. Generate once and never change it.
    fernet_key: str = _secret("FERNET_KEY", "security.fernet_key")

    # -- telegram --
    telegram_bot_username: str = _plain("TELEGRAM_BOT_USERNAME")
    telegram_bot_token: str = _secret("TELEGRAM_BOT_TOKEN", "telegram.bot_token")
    telegram_webhook_secret: str = _secret("TELEGRAM_WEBHOOK_SECRET", "telegram.webhook_secret")

    # -- google (sign-in, Drive, and the Picker for /import) --
    google_client_id: str = _plain("GOOGLE_CLIENT_ID")
    google_app_id: str = _plain("GOOGLE_APP_ID")
    google_client_secret: str = _secret("GOOGLE_CLIENT_SECRET", "google.client_secret")
    google_api_key: str = _secret("GOOGLE_API_KEY", "google.api_key")

    # -- llm (any OpenAI-compatible endpoint) --
    llm_base_url: str = _plain("LLM_BASE_URL", "https://integrate.api.nvidia.com/v1")
    llm_model: str = _plain("LLM_MODEL")  # must support tool calling
    llm_vision_model: str = _plain("LLM_VISION_MODEL")  # must accept images
    # Optional JSON merged into every request, e.g. {"chat_template_kwargs": {"enable_thinking": false}}
    # turns off "thinking" on NVIDIA's Nemotron models (8 s -> under 1 s per call).
    llm_extra_body: str = _plain("LLM_EXTRA_BODY")
    llm_api_key: str = _secret("LLM_API_KEY", "llm.api_key")

    # -- whatsapp (optional) --
    whatsapp_phone_number_id: str = _plain("WHATSAPP_PHONE_NUMBER_ID")
    whatsapp_display_number: str = _plain("WHATSAPP_DISPLAY_NUMBER")
    whatsapp_reminder_template: str = _plain("WHATSAPP_REMINDER_TEMPLATE")
    whatsapp_token: str = _secret("WHATSAPP_TOKEN", "whatsapp.token")
    whatsapp_app_secret: str = _secret("WHATSAPP_APP_SECRET", "whatsapp.app_secret")
    whatsapp_verify_token: str = _secret("WHATSAPP_VERIFY_TOKEN", "whatsapp.verify_token")

    # -- postmark email (optional) --
    postmark_inbound_address: str = _plain("POSTMARK_INBOUND_ADDRESS")
    postmark_from_email: str = _plain("POSTMARK_FROM_EMAIL")
    postmark_webhook_secret: str = _secret("POSTMARK_WEBHOOK_SECRET", "postmark.webhook_secret")
    postmark_server_token: str = _secret("POSTMARK_SERVER_TOKEN", "postmark.server_token")


def _file_path(env: str, default: str) -> str:
    value = os.getenv(env)
    return default if value is None else value.strip()


# Without these the bot can't work; only database_url stops the server from starting.
REQUIRED = ("database_url", "fernet_key", "public_base_url", "telegram_bot_token", "telegram_bot_username",
            "telegram_webhook_secret", "google_client_id", "google_client_secret", "llm_api_key", "llm_model",
            "llm_vision_model")


def missing_settings(s: Settings) -> list[str]:
    return [name for name in REQUIRED if not getattr(s, name)]


def _read_secrets(path: str) -> dict[str, dict[str, Any]]:
    if not path or not os.path.isfile(path):
        return {}
    with open(path, encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    known: dict[str, set[str]] = {}
    for setting in fields(Settings):
        if setting.metadata["secret"]:
            section, key = setting.metadata["secret"].split(".")
            known.setdefault(section, set()).add(key)
    hint = "config.yaml holds only secrets; set other settings as environment variables (see README.md, Configuration)"
    if not isinstance(data, dict):
        raise ValueError(f"{path}: expected sections such as 'telegram:' at the top level")
    for section, values in data.items():
        if section not in known:
            raise ValueError(f"{path}: unknown section '{section}'. {hint}")
        if values is None:
            continue
        if not isinstance(values, dict):
            raise ValueError(f"{path}: section '{section}' must contain key: value pairs")
        unknown = set(values) - known[section]
        if unknown:
            raise ValueError(f"{path}: unknown key(s) in '{section}': {', '.join(sorted(map(str, unknown)))}. {hint}")
    return data


def _value(setting, secrets: dict[str, dict[str, Any]]) -> str:
    raw = os.getenv(setting.metadata["env"])
    if raw is not None and raw.strip():
        return raw.strip()
    if setting.metadata["secret"]:
        section, key = setting.metadata["secret"].split(".")
        from_file = str((secrets.get(section) or {}).get(key) or "").strip()
        if from_file and not (from_file.startswith("<") and from_file.endswith(">")):  # "<...>" is a placeholder
            return from_file
    return setting.default


def load_settings() -> Settings:
    """Build a :class:`Settings` snapshot from the environment, ``.env`` and ``config/config.yaml``."""
    env_file = _file_path("ENV_FILE", DEFAULT_ENV_FILE)
    if env_file:
        load_dotenv(env_file, override=False)  # no-op when the file doesn't exist
    secrets = _read_secrets(_file_path("CONFIG_FILE", DEFAULT_CONFIG_FILE))
    return Settings(**{s.name: _value(s, secrets) for s in fields(Settings)})


settings = load_settings()
