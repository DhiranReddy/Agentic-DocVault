from datetime import date

import httpx
import pytest

from app.services import extract, filing, saving
from app.integrations import drive
from app.channels import Incoming
from app.services.extract import DocMeta
from tests.fakes import FakeChat

META = DocMeta("Electricity Bill", "bill", date(2026, 12, 5), "TSSPDCL", "Dec bill", "power", date(2026, 12, 20))


@pytest.fixture
async def user(db):
    return await db.fetchval("insert into users(google_sub) values('g') returning id")


@pytest.fixture
def fake_drive(monkeypatch):
    state = {"uploads": [], "locations": [], "trashed": [], "fail": None}

    async def upload(user_id, name, data, mime):
        if state["fail"]:
            raise state["fail"]
        state["uploads"].append(name)
        return f"drv{len(state['uploads'])}"

    async def trash(user_id, file_id):
        state["trashed"].append(file_id)

    async def upload_to_location(user_id, location, name, data, mime):
        state["locations"].append(location)
        file_id = await upload(user_id, name, data, mime)
        return file_id, location, "folder-id"

    monkeypatch.setattr(drive, "upload", upload)
    monkeypatch.setattr(drive, "upload_to_location", upload_to_location)
    monkeypatch.setattr(drive, "trash", trash)
    return state


@pytest.fixture
def fake_describe(monkeypatch):
    async def describe(data, mime, filename, caption):
        return META, "units consumed"
    async def choose_location(user_id, msg, meta, content):
        return "Bills"
    monkeypatch.setattr(extract, "describe", describe)
    monkeypatch.setattr(filing, "choose_location", choose_location)


def _msg(name="bill.pdf", mime="application/pdf"):
    return Incoming(channel="telegram", external_id="42", update_id="1", file_ref="F", file_name=name, mime=mime)


async def test_saves_and_confirms_after_upload_and_insert(db, user, fake_drive, fake_describe):
    chat = FakeChat({"F": b"%PDF-bill"})
    await saving.save_incoming_file(user, _msg(), chat)
    row = await db.fetchrow("select * from documents")
    assert row["drive_file_id"] == "drv1" and row["title"] == "Electricity Bill"
    assert row["content_text"] == "units consumed" and row["source_channel"] == "telegram"
    assert row["expires_on"] == date(2026, 12, 20)
    assert fake_drive["uploads"] == ["2026-12 Electricity Bill - TSSPDCL.pdf"]
    assert fake_drive["locations"] == ["Bills"]
    assert chat.texts[-1] == "Saved: Electricity Bill\nFolder: DocVault/Bills"


async def test_saves_into_requested_location(db, user, fake_describe, monkeypatch):
    state = {}

    async def upload_to_location(user_id, location, name, data, mime):
        state.update(location=location, name=name)
        return "drv-location", location, "folder-location"

    async def download(ref):
        return b"%PDF-bill"

    monkeypatch.setattr(drive, "upload_to_location", upload_to_location)
    chat = FakeChat({"F": b"%PDF-bill"})
    await saving.save_incoming_file(user, _msg(), chat, location="Taxes/2026")
    row = await db.fetchrow("select location, drive_folder_id from documents")
    assert row["location"] == "Taxes/2026"
    assert row["drive_folder_id"] == "folder-location"
    assert state["location"] == "Taxes/2026"


async def test_duplicate_hash_not_uploaded(db, user, fake_drive, fake_describe):
    chat = FakeChat({"F": b"%PDF-bill"})
    await saving.save_incoming_file(user, _msg(), chat)
    await saving.save_incoming_file(user, _msg(), chat)
    assert len(fake_drive["uploads"]) == 1
    assert chat.texts[-1] == "Already saved as Electricity Bill"


async def test_concurrent_duplicate_insert_reports_already_saved(db, user, fake_drive, fake_describe, monkeypatch):
    from app.services import docs
    chat = FakeChat({"F": b"%PDF-bill"})
    await saving.save_incoming_file(user, _msg(), chat)
    real_find = docs.find_by_hash
    calls = {"n": 0}

    async def miss_first(u, sha):  # the racing request's check ran before the first insert landed
        calls["n"] += 1
        return None if calls["n"] == 1 else await real_find(u, sha)

    monkeypatch.setattr(docs, "find_by_hash", miss_first)
    await saving.save_incoming_file(user, _msg(), chat)
    assert chat.texts[-1] == "Already saved as Electricity Bill"
    assert fake_drive["trashed"] == ["drv2"]
    assert await db.fetchval("select count(*) from documents") == 1


async def test_revoked_drive_sends_reconnect_link(db, user, fake_drive, fake_describe):
    fake_drive["fail"] = drive.DriveAuthError("invalid_grant")
    chat = FakeChat({"F": b"%PDF-bill"})
    await saving.save_incoming_file(user, _msg(), chat)
    assert chat.texts[-1].startswith("Your Drive got disconnected, reconnect here: https://docvault.test/auth/google/start?t=")
    assert not any(t.startswith("Saved") for t in chat.texts)
    assert await db.fetchval("select count(*) from documents") == 0


async def test_upload_failure_never_says_saved(db, user, fake_drive, fake_describe):
    fake_drive["fail"] = httpx.ConnectError("down")
    chat = FakeChat({"F": b"%PDF-bill"})
    await saving.save_incoming_file(user, _msg(), chat)
    assert chat.texts == ["Couldn't save that, please try again."]
    assert await db.fetchval("select count(*) from documents") == 0


async def test_unknown_type_saved_with_filename_only(db, user, fake_drive, monkeypatch):
    from app.integrations import llm

    async def boom(*a, **k):
        raise AssertionError("LLM must not be called")
    monkeypatch.setattr(llm, "json_call", boom)
    chat = FakeChat({"F": b"PK\x03\x04docx"})
    await saving.save_incoming_file(user, _msg("Rent Agreement.docx", "application/msword"), chat, location="")
    row = await db.fetchrow("select title, doc_type from documents")
    assert (row["title"], row["doc_type"]) == ("Rent Agreement", "other")
    assert fake_drive["uploads"][0].endswith(" Rent Agreement.docx")
    assert chat.texts[-1] == "Saved: Rent Agreement\nFolder: DocVault"


async def test_file_over_limit_after_download_refused(db, user, fake_drive, fake_describe, monkeypatch):
    monkeypatch.setattr(saving, "MAX_FILE_BYTES", 10)
    chat = FakeChat({"F": b"x" * 11})
    await saving.save_incoming_file(user, _msg(), chat)
    assert chat.texts == ["That file is over 20 MB, I can't take it yet."]
    assert fake_drive["uploads"] == []


async def test_race_cleanup_failure_still_says_already_saved(db, user, fake_drive, fake_describe, monkeypatch):
    from app.services import docs
    chat = FakeChat({"F": b"%PDF-bill"})
    await saving.save_incoming_file(user, _msg(), chat)

    async def miss(u, sha):
        return None

    async def trash_fails(u, file_id):
        raise httpx.ConnectError("down")
    real_find = docs.find_by_hash
    calls = {"n": 0}

    async def miss_first(u, sha):
        calls["n"] += 1
        return None if calls["n"] == 1 else await real_find(u, sha)
    monkeypatch.setattr(docs, "find_by_hash", miss_first)
    monkeypatch.setattr(drive, "trash", trash_fails)
    await saving.save_incoming_file(user, _msg(), chat)
    assert chat.texts[-1] == "Already saved as Electricity Bill"
