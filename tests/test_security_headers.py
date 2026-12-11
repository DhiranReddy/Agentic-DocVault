import httpx
import pytest

from app.main import app
from app.core.security_headers import SecureFastAPI
from fastapi.responses import PlainTextResponse


@pytest.mark.parametrize("path,status", [("/healthz", 200), ("/missing", 404), ("/auth/google/start", 422)])
async def test_security_headers_on_success_and_handled_errors(path, status):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get(path)

    assert response.status_code == status
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "strict-origin-when-cross-origin"
    assert response.headers["permissions-policy"] == "camera=(), microphone=(), geolocation=()"
    assert response.headers["content-security-policy"] == "frame-ancestors 'none'; base-uri 'self'; object-src 'none'"
    assert "strict-transport-security" not in response.headers


async def test_hsts_only_for_https_not_untrusted_forwarded_header():
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/healthz", headers={"X-Forwarded-Proto": "https"})
        assert "strict-transport-security" not in response.headers
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://test") as client:
        response = await client.get("/healthz")
        assert response.headers["strict-transport-security"] == "max-age=31536000"


async def test_unhandled_server_error_has_security_headers():
    test_app = SecureFastAPI()

    @test_app.get("/error")
    async def fail():
        raise RuntimeError("failure")

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=test_app, raise_app_exceptions=False), base_url="https://test"
    ) as client:
        response = await client.get("/error")

    assert response.status_code == 500
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["content-security-policy"].startswith("frame-ancestors 'none'")
    assert response.headers["strict-transport-security"] == "max-age=31536000"


async def test_response_specific_policy_is_preserved():
    test_app = SecureFastAPI()

    @test_app.get("/")
    async def custom_policy():
        return PlainTextResponse("ok", headers={"Content-Security-Policy": "default-src 'none'"})

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=test_app), base_url="http://test") as client:
        response = await client.get("/")
    assert response.headers["content-security-policy"] == "default-src 'none'"
