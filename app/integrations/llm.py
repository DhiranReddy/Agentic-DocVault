import base64
import json
import re

from openai import AsyncOpenAI

from app.core.config import settings

_client: AsyncOpenAI | None = None


def client() -> AsyncOpenAI:
    global _client
    if _client is None:
        _client = AsyncOpenAI(base_url=settings.llm_base_url, api_key=settings.llm_api_key, timeout=60)
    return _client


async def chat(**kw):
    """chat.completions.create with LLM_EXTRA_BODY added; every model call goes through here."""
    extra = json.loads(settings.llm_extra_body) if settings.llm_extra_body else None
    return await client().chat.completions.create(**kw, **({"extra_body": extra} if extra else {}))


def _image_mime(data: bytes) -> str:
    if data.startswith(b"\x89PNG"):
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return "image/jpeg"


async def json_call(prompt: str, images: list[bytes] = [], model: str | None = None) -> dict:
    """One-shot call that must answer with a JSON object; raises ValueError if it doesn't."""
    content = [{"type": "text", "text": prompt}] + [
        {"type": "image_url", "image_url": {"url": f"data:{_image_mime(i)};base64,{base64.b64encode(i).decode()}"}}
        for i in images
    ]
    resp = await chat(
        model=model or settings.llm_model, messages=[{"role": "user", "content": content}], temperature=0)
    text = resp.choices[0].message.content or ""
    m = re.search(r"\{.*\}", text, re.DOTALL)
    if not m:
        raise ValueError(f"no JSON object in reply: {text[:200]!r}")
    return json.loads(m.group(0))
