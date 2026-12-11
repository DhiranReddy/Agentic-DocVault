import dataclasses

import httpx
import pytest

from app import main, pages


@pytest.fixture
def client():
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test")


async def test_public_pages_reflect_configured_services(client, monkeypatch):
    configured = dataclasses.replace(
        pages.settings, operator_name="Acme <Labs>", contact_email="help@acme.test",
        whatsapp_token="", postmark_inbound_address="abc@inbound.postmarkapp.com")
    monkeypatch.setattr(pages, "settings", configured)

    home = (await client.get("/")).text
    assert "https://t.me/DocVaultBot" in home and "wa.me" not in home

    privacy = (await client.get("/privacy")).text
    assert "<code>llm.test</code>" in privacy and "Postmark" in privacy and "Meta (WhatsApp)" not in privacy
    assert "Acme &lt;Labs&gt;" in privacy and "mailto:help@acme.test" in privacy
    assert (await client.get("/terms")).status_code == 200
