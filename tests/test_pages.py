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


async def test_every_page_uses_the_responsive_layout(client, db):
    # error pages too: people land on them from a sign-in link, on a phone
    responses = [await client.get(p) for p in ("/", "/privacy", "/terms")]
    responses.append(await client.get("/auth/google/start", params={"t": "bogus"}))
    responses.append(await client.get("/auth/google/callback", params={"state": "bogus", "code": "c"}))
    for r in responses:
        assert r.headers["content-type"].startswith("text/html")
        assert '<meta name="viewport" content="width=device-width, initial-scale=1">' in r.text
        assert 'class="brand"' in r.text and "@media" in r.text, r.request.url


async def test_home_explains_each_step_without_javascript(client):
    home = (await client.get("/")).text
    for tab in ("Save a document", "Find it later", "Ask what it says", "Share it safely", "Get reminders"):
        assert tab in home
    assert "<script" not in home  # the tabs are plain HTML and CSS
