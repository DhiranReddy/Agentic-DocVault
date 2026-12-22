import asyncio
import io
import logging
import re
import threading
from dataclasses import dataclass
from datetime import date
from pathlib import PurePath

import pypdfium2 as pdfium
from PIL import Image
from pypdf import PdfReader

from app.integrations import llm
from app.core.config import settings
from app.core.logging import event

log = logging.getLogger(__name__)

DOC_TYPES = {"bill", "id", "ticket", "certificate", "receipt", "contract", "medical", "other"}
IMAGE_MIMES = {"image/jpeg", "image/png", "image/webp"}
MAX_PAGES_RENDERED = 3
PROMPT_TEXT_CHARS = 12_000   # what the model reads
STORED_TEXT_CHARS = 100_000  # what search indexes
# NVIDIA's hosted vision models reject inline images over ~180k base64 chars (= ~135 KB raw)
MAX_IMAGE_BYTES = 130_000
_SHRINK_STEPS = [(1600, 80), (1600, 60), (1280, 60), (1024, 50), (800, 40)]
_pdfium_lock = threading.Lock()  # pdfium is not thread-safe


@dataclass
class DocMeta:
    title: str
    doc_type: str
    doc_date: date | None
    issuer: str
    summary: str
    keywords: str
    expires_on: date | None = None  # expiry date, or due date for bills


def _shrink(img: Image.Image) -> bytes:
    img = img.convert("RGB")
    for side, quality in _SHRINK_STEPS:
        small = img.copy()
        small.thumbnail((side, side))
        buf = io.BytesIO()
        small.save(buf, "JPEG", quality=quality)
        if buf.tell() <= MAX_IMAGE_BYTES:
            break
    return buf.getvalue()


def read_content(data: bytes, mime: str) -> tuple[str, list[bytes]]:
    """Blocking (PDF parsing, rendering, image encoding): call it via asyncio.to_thread."""
    if mime == "application/pdf":
        try:
            text = "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(data)).pages).strip()
            if text:
                return text, []
            with _pdfium_lock:
                pdf = pdfium.PdfDocument(data)
                pages = [pdf[i].render(scale=1.5).to_pil() for i in range(min(len(pdf), MAX_PAGES_RENDERED))]
            return "", [_shrink(p) for p in pages]
        except Exception:
            event(log, logging.WARNING, "pdf_unreadable", exc_info=True)
            return "", []
    if mime in IMAGE_MIMES:
        try:
            return "", [_shrink(Image.open(io.BytesIO(data)))]
        except Exception:
            event(log, logging.WARNING, "image_unreadable", exc_info=True)
    return "", []


# Mask government ID and card numbers before anything is stored (keep the last 4 so users can tell
# documents apart). The model still reads the original; only our database gets the masked copy.
_MASKS = [
    (re.compile(r"\b(?:\d{4}[ -]?){3}(\d{4})\b"), r"XXXX XXXX XXXX \1"),        # 16-digit card numbers
    (re.compile(r"\b[2-9]\d{3}[ -]?\d{4}[ -]?(\d{4})\b"), r"XXXX XXXX \1"),     # Aadhaar
    (re.compile(r"\b[A-Z]{5}\d(\d{3}[A-Z])\b"), r"XXXXXX\1"),                    # PAN
    (re.compile(r"\b[A-Z][1-9]\d{2}(\d{3}[1-9])\b"), r"XXXX\1"),                   # Indian passport
]


def mask_ids(s: str) -> str:
    for pattern, repl in _MASKS:
        s = pattern.sub(repl, s)
    return s


def _prompt(filename: str, caption: str | None, text: str) -> str:
    return f"""You are filing a personal document. Read it and answer with ONLY a JSON object:
{{"title": short human title like "Electricity Bill" or "Passport",
 "doc_type": one of {sorted(DOC_TYPES)},
 "doc_date": the document's own date as YYYY-MM-DD (issue/bill/travel date) or null,
 "issuer": organisation or person that issued it, or "",
 "expires_on": YYYY-MM-DD when it expires or must be renewed/paid (expiry, valid-until, payment due date), or null,
 "summary": one or two short lines on what it is,
 "keywords": space-separated words someone might search for it with, including synonyms}}

Original filename: {filename}
Sender's caption: {caption or ""}
Document text (may be empty if images are attached):
{text[:PROMPT_TEXT_CHARS]}"""


def _fallback(filename: str, caption: str | None) -> DocMeta:
    return DocMeta(mask_ids(PurePath(filename).stem) or "Document", "other", None, "", mask_ids(caption or ""), "")


def _parse_date(v) -> date | None:
    try:
        return date.fromisoformat(v) if v else None
    except (TypeError, ValueError):
        return None


async def describe(data: bytes, mime: str, filename: str, caption: str | None) -> tuple[DocMeta, str]:
    text, images = await asyncio.to_thread(read_content, data, mime)
    if not text and not images:
        return _fallback(filename, caption), ""
    try:
        j = await llm.json_call(_prompt(filename, caption, text), images,
                                settings.llm_vision_model if images else None)
        if not str(j.get("title") or "").strip() or j.get("doc_type") not in DOC_TYPES:
            raise ValueError(f"bad metadata: {j}")
        meta = DocMeta(mask_ids(str(j["title"]).strip()), j["doc_type"], _parse_date(j.get("doc_date")),
                       mask_ids(str(j.get("issuer") or "").strip()), mask_ids(str(j.get("summary") or "").strip()),
                       mask_ids(str(j.get("keywords") or "").strip()), _parse_date(j.get("expires_on")))
    except Exception:
        event(log, logging.WARNING, "metadata_extraction_failed", exc_info=True)
        meta = _fallback(filename, caption)
    return meta, mask_ids(text[:STORED_TEXT_CHARS])


def _clean(s: str) -> str:
    return re.sub(r'[/\\:*?"<>|]', "", s).strip()


def drive_name(meta: DocMeta, ext: str, now: date) -> str:
    when = (meta.doc_date or now).strftime("%Y-%m")
    issuer = _clean(meta.issuer)
    return f"{when} {_clean(meta.title)}" + (f" - {issuer}" if issuer else "") + ext
