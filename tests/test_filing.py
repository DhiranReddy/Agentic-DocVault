import json

import pytest

from app import main
from app.channels import Incoming
from app.integrations import drive, llm
from app.services import docs, extract, filing, saving
from tests.fakes import FakeChat


@pytest.fixture
async def user(db):
    user_id = await db.fetchval("insert into users(google_sub) values('owner') returning id")
    await db.execute("insert into chat_identities(channel, external_id, user_id) values('telegram','42',$1)",
                     user_id)
    main._hits.clear()
    return user_id


async def test_ai_receives_document_instructions_and_only_users_folders(db, user, monkeypatch):
    other = await db.fetchval("insert into users(google_sub) values('other') returning id")
    for owner, folder, sha in [(user, "Finance/Taxes", "a"), (other, "Private/Other", "b")]:
        await docs.insert_doc(
            owner, drive_file_id=sha, title="Tax document", mime="application/pdf", size=1, sha256=sha,
            doc_type="other", doc_date=None, issuer="", summary="", keywords="", content_text="",
            source_channel="telegram", location=folder)
    await docs.add_chat_message(user, "user", "Please organize my tax records")
    prompts = []

    async def choose(prompt):
        prompts.append(prompt)
        return {"location": "Finance/Taxes"}

    monkeypatch.setattr(llm, "json_call", choose)
    msg = Incoming("telegram", "42", "1", file_ref="F", file_name="tax.pdf", caption="file my tax bill")
    meta = extract.DocMeta("Tax bill", "bill", None, "", "Annual tax", "tax")
    assert await filing.choose_location(user, msg, meta, "tax bill text") == "Finance/Taxes"
    context = json.loads(prompts[0].split("Context (JSON):\n", 1)[1])
    assert context["existing_indexed_folders"] == ["Finance/Taxes"]
    assert context["user_caption"] == "file my tax bill"
    assert context["recent_user_messages"] == ["Please organize my tax records"]
    assert context["document"]["title"] == "Tax bill"


@pytest.mark.parametrize("output", [
    None, "", "../private", "/absolute", "a//b", "a/" + "x" * 81, "IDs/2345 6789 0123",
])
async def test_invalid_ai_locations_are_not_used(user, monkeypatch, output):
    async def choose(prompt):
        return {"location": output}

    monkeypatch.setattr(llm, "json_call", choose)
    msg = Incoming("telegram", "42", "1", file_ref="F", file_name="resume.pdf")
    meta = extract.DocMeta("Resume", "other", None, "", "", "")
    with pytest.raises(filing.FolderSelectionError):
        await filing.choose_location(user, msg, meta, "")


async def test_ai_selected_folder_is_used_for_saving(db, user, monkeypatch):
    async def describe(*args):
        return extract.DocMeta("Resume", "other", None, "", "Work history", ""), ""

    prompts = []
    async def choose(prompt):
        prompts.append(prompt)
        return {"location": "Careers/Recruiters"}

    uploads = []
    async def upload(user_id, folder, name, data, mime):
        uploads.append((folder, name, data))
        return "drive-id", folder, "folder-id"

    monkeypatch.setattr(extract, "describe", describe)
    monkeypatch.setattr(llm, "json_call", choose)
    monkeypatch.setattr(drive, "upload_to_location", upload)
    chat = FakeChat({"F": b"resume bytes"})
    msg = Incoming("telegram", "42", "1", file_ref="F", file_name="resume.docx",
                   mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                   caption="Put it with my job applications")
    await saving.save_incoming_file(user, msg, chat)
    assert uploads[0][0] == "Careers/Recruiters"
    assert "job applications" in prompts[0]
    assert await db.fetchval("select location from documents where user_id=$1", user) == "Careers/Recruiters"
    assert chat.texts[-1].endswith("Folder: DocVault/Careers/Recruiters")


async def test_ai_failure_asks_for_folder_then_saves_only_after_reply(db, user, monkeypatch):
    async def describe(*args):
        return extract.DocMeta("Resume", "other", None, "", "", ""), ""

    async def fail(prompt):
        raise RuntimeError("model unavailable")

    uploads = []
    async def upload(user_id, folder, name, data, mime):
        uploads.append((folder, data))
        return "drive-id", folder, "folder-id"

    monkeypatch.setattr(extract, "describe", describe)
    monkeypatch.setattr(llm, "json_call", fail)
    monkeypatch.setattr(drive, "upload_to_location", upload)
    chat = FakeChat({"F": b"resume bytes"})
    await main.handle(Incoming("telegram", "42", "1", file_ref="F", file_name="resume.pdf",
                               mime="application/pdf"), chat)
    assert not uploads
    assert "haven't saved" in chat.texts[-1]
    assert await db.fetchval("select count(*) from documents") == 0
    await main.handle(Incoming("telegram", "42", "2", text="../unsafe"), chat)
    assert not uploads
    await main.handle(Incoming("telegram", "42", "3", text="Career/Onboarding"), chat)
    assert uploads == [("Career/Onboarding", b"resume bytes")]
    assert await db.fetchval("select count(*) from pending_filings") == 0
    assert chat.texts[-1].endswith("Folder: DocVault/Career/Onboarding")


async def test_pending_folder_request_is_bound_to_chat_and_can_be_cancelled(db, user, monkeypatch):
    async def describe(*args):
        return extract.DocMeta("Resume", "other", None, "", "", ""), ""

    async def fail(prompt):
        return {"location": None}

    monkeypatch.setattr(extract, "describe", describe)
    monkeypatch.setattr(llm, "json_call", fail)
    chat = FakeChat({"F": b"resume bytes"})
    msg = Incoming("telegram", "42", "1", file_ref="F", file_name="resume.pdf", mime="application/pdf")
    await saving.save_incoming_file(user, msg, chat)
    assert not await filing.pending_reply(user, Incoming("telegram", "43", "2", text="Private"), chat)
    assert await filing.pending_reply(user, Incoming("telegram", "42", "3", text="/cancel"), chat)
    assert "not saved" in chat.texts[-1]
    assert await db.fetchval("select count(*) from pending_filings") == 0


async def test_failed_folder_prompt_does_not_leave_actionable_request(db, user):
    class BrokenChat(FakeChat):
        async def send_text(self, text):
            raise RuntimeError("chat unavailable")

    msg = Incoming("telegram", "42", "1", file_ref="F", file_name="resume.pdf")
    with pytest.raises(RuntimeError, match="chat unavailable"):
        await filing.request_folder(user, msg, BrokenChat())
    assert await db.fetchval("select count(*) from pending_filings") == 0
