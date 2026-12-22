from datetime import date

import pytest

from app.services import extract
from app.integrations import llm
from app.services.extract import DocMeta
from tests.fakes import FakeLLM
from tests.pdfs import image_pdf, png, text_pdf

GOOD = {"title": "Electricity Bill", "doc_type": "bill", "doc_date": "2026-12-05", "issuer": "TSSPDCL",
        "summary": "Dec bill", "keywords": "power"}


@pytest.fixture
def fake_llm(monkeypatch):
    calls = []

    def install(result):
        async def fake(prompt, images=[], model=None):
            calls.append({"prompt": prompt, "images": images, "model": model})
            if isinstance(result, Exception):
                raise result
            return result
        monkeypatch.setattr(llm, "json_call", fake)
        return calls
    return install


async def test_json_call_parses_first_json_block(monkeypatch):
    fc = FakeLLM(['Sure! ```json\n{"title": "X", "n": {"a": 1}}\n``` done'])
    monkeypatch.setattr(llm, "client", lambda: fc)
    assert await llm.json_call("hi", images=[png()]) == {"title": "X", "n": {"a": 1}}
    sent = fc.sent[0]
    assert sent["model"] == "text-model"
    parts = sent["messages"][0]["content"]
    assert parts[0] == {"type": "text", "text": "hi"}
    assert parts[1]["image_url"]["url"].startswith("data:image/png;base64,")


async def test_json_call_without_json_raises(monkeypatch):
    monkeypatch.setattr(llm, "client", lambda: FakeLLM(["no json here"]))
    with pytest.raises(ValueError):
        await llm.json_call("hi")


def test_read_text_pdf():
    text, images = extract.read_content(text_pdf("Electricity Bill TSSPDCL December 2026"), "application/pdf")
    assert "Electricity Bill" in text
    assert images == []


def test_read_scanned_pdf_renders_max_3_pages():
    text, images = extract.read_content(image_pdf(5), "application/pdf")
    assert text == ""
    assert len(images) == 3
    assert all(i.startswith(b"\xff\xd8") and len(i) <= extract.MAX_IMAGE_BYTES for i in images)


def test_read_image_and_unknown_and_broken():
    assert extract.read_content(b"not really a jpeg", "image/jpeg") == ("", [])
    assert extract.read_content(b"PK..", "application/vnd.openxmlformats-officedocument.wordprocessingml.document") == ("", [])
    assert extract.read_content(b"not a pdf", "application/pdf") == ("", [])


async def test_describe_parses_llm_json(fake_llm):
    calls = fake_llm(GOOD)
    meta, content = await extract.describe(text_pdf("Electricity Bill"), "application/pdf", "scan.pdf", None)
    assert meta == DocMeta("Electricity Bill", "bill", date(2026, 12, 5), "TSSPDCL", "Dec bill", "power")
    assert "Electricity Bill" in content
    assert calls[0]["model"] is None  # text model


async def test_describe_uses_vision_model_for_images(fake_llm):
    calls = fake_llm(GOOD)
    await extract.describe(png(), "image/png", "photo.jpg", "my bill")
    assert calls[0]["model"] == "vision-model"
    assert len(calls[0]["images"]) == 1
    assert "my bill" in calls[0]["prompt"]


@pytest.mark.parametrize("result", [ValueError("bad json"), {**GOOD, "doc_type": "invoice"}, {"summary": "x"}])
async def test_describe_falls_back_on_bad_json_or_type(fake_llm, result):
    fake_llm(result)
    meta, _ = await extract.describe(text_pdf("Hello"), "application/pdf", "my_scan.pdf", None)
    assert meta == DocMeta("my_scan", "other", None, "", "", "")


async def test_describe_bad_date_becomes_none(fake_llm):
    fake_llm({**GOOD, "doc_date": "sometime"})
    meta, _ = await extract.describe(text_pdf("Hello"), "application/pdf", "a.pdf", None)
    assert meta.doc_date is None and meta.title == "Electricity Bill"


async def test_unknown_mime_skips_llm(fake_llm):
    calls = fake_llm(GOOD)
    meta, content = await extract.describe(b"PK..", "application/msword", "Rent Agreement.docx", "lease 2026")
    assert calls == []
    assert meta.title == "Rent Agreement" and meta.doc_type == "other" and meta.summary == "lease 2026"
    assert content == ""


def test_drive_name():
    meta = DocMeta("Electricity Bill", "bill", date(2026, 12, 5), "TSSPDCL", "", "")
    assert extract.drive_name(meta, ".pdf", date(2026, 12, 8)) == "2026-12 Electricity Bill - TSSPDCL.pdf"
    bare = DocMeta("Electricity Bill", "bill", None, "", "", "")
    assert extract.drive_name(bare, ".pdf", date(2026, 12, 8)) == "2026-12 Electricity Bill.pdf"
    odd = DocMeta('A/B: "C"?', "bill", None, "X|Y", "", "")
    assert extract.drive_name(odd, ".jpg", date(2026, 1, 2)) == "2026-01 AB C - XY.jpg"


def test_big_photo_shrunk_for_vision_model():
    """NVIDIA's hosted vision models reject inline images over ~180k base64 chars."""
    import io
    from PIL import Image
    buf = io.BytesIO()
    Image.effect_noise((3000, 4000), 64).convert("RGB").save(buf, "JPEG", quality=95)
    assert len(buf.getvalue()) > 1_000_000
    text, images = extract.read_content(buf.getvalue(), "image/jpeg")
    assert len(images) == 1 and images[0].startswith(b"\xff\xd8")
    assert len(images[0]) <= extract.MAX_IMAGE_BYTES
    assert max(Image.open(io.BytesIO(images[0])).size) <= 1600


async def test_describe_reads_files_off_the_event_loop(fake_llm, monkeypatch):
    import threading
    fake_llm(GOOD)
    seen = []

    def fake_read(data, mime):
        seen.append(threading.current_thread() is threading.main_thread())
        return "text", []
    monkeypatch.setattr(extract, "read_content", fake_read)
    await extract.describe(b"x", "application/pdf", "a.pdf", None)
    assert seen == [False]


@pytest.mark.parametrize("raw,masked", [
    ("Aadhaar 2345 6789 0123 issued", "Aadhaar XXXX XXXX 0123 issued"),
    ("aadhaar no 234567890123.", "aadhaar no XXXX XXXX 0123."),
    ("PAN: ABCDE1234F", "PAN: XXXXXX234F"),
    ("Passport No. K8765432", "Passport No. XXXX5432"),
    ("Card 4111 1111 1111 1234 exp", "Card XXXX XXXX XXXX 1234 exp"),
    ("Call 9876543210, bill 1,234.00, order 2026-12-05", "Call 9876543210, bill 1,234.00, order 2026-12-05"),
])
def test_mask_ids(raw, masked):
    assert extract.mask_ids(raw) == masked


async def test_describe_masks_ids_before_storage(fake_llm):
    fake_llm({**GOOD, "title": "Aadhaar Card 2345 6789 0123", "doc_type": "id", "summary": "PAN ABCDE1234F holder"})
    meta, content = await extract.describe(text_pdf("Aadhaar 2345 6789 0123"), "application/pdf", "a.pdf", None)
    assert meta.title == "Aadhaar Card XXXX XXXX 0123"
    assert meta.summary == "PAN XXXXXX234F holder"
    assert "2345 6789" not in content and "XXXX XXXX 0123" in content


async def test_fallback_caption_masked(fake_llm):
    fake_llm(GOOD)
    meta, _ = await extract.describe(b"PK..", "application/msword", "id.docx", "aadhaar 2345 6789 0123")
    assert meta.summary == "aadhaar XXXX XXXX 0123"


async def test_describe_reads_expiry(fake_llm):
    fake_llm({**GOOD, "expires_on": "2027-01-07"})
    meta, _ = await extract.describe(text_pdf("Passport"), "application/pdf", "p.pdf", None)
    assert meta.expires_on == date(2027, 1, 7)
