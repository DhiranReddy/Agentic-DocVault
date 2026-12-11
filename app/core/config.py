import os
from dataclasses import dataclass, fields


@dataclass(frozen=True)
class Settings:
    log_level: str = "INFO"
    database_url: str = ""
    telegram_bot_token: str = ""
    telegram_webhook_secret: str = ""
    telegram_bot_username: str = ""
    google_client_id: str = ""
    google_client_secret: str = ""
    public_base_url: str = ""
    fernet_key: str = ""
    llm_base_url: str = ""
    llm_api_key: str = ""
    llm_model: str = ""
    llm_vision_model: str = ""
    whatsapp_token: str = ""
    whatsapp_phone_number_id: str = ""
    whatsapp_app_secret: str = ""
    whatsapp_verify_token: str = ""
    whatsapp_display_number: str = ""
    whatsapp_reminder_template: str = ""
    admin_telegram_chat_id: str = ""
    cron_secret: str = ""
    postmark_inbound_address: str = ""
    postmark_webhook_secret: str = ""
    google_api_key: str = ""
    google_app_id: str = ""
    postmark_server_token: str = ""
    postmark_from_email: str = ""
    operator_name: str = ""
    contact_email: str = ""


settings = Settings(**{f.name: os.environ.get(f.name.upper(), f.default) for f in fields(Settings)})
