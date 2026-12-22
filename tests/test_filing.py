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


@pytest.mark.parametrize("ai", [RuntimeError("model unavailable"), {"location": None}])
async def test_ai_folder_failure_still_saves_to_docvault_root(db, user, monkeypatch, ai):
    async def describe(*args):
        return extract.DocMeta("Resume", "other", None, "", "", ""), ""

    async def choose(prompt):
        if isinstance(ai, Exception):
            raise ai
        return ai

    uploads = []
    async def upload(user_id, name, data, mime):
        uploads.append(data)
        return "drive-id"

    monkeypatch.setattr(extract, "describe", describe)
    monkeypatch.setattr(llm, "json_call", choose)
    monkeypatch.setattr(drive, "upload", upload)
    chat = FakeChat({"F": b"resume bytes"})
    await main.handle(Incoming("telegram", "42", "1", file_ref="F", file_name="resume.pdf",
                               mime="application/pdf"), chat)
    assert uploads == [b"resume bytes"]
    assert await db.fetchval("select location from documents where user_id=$1", user) == ""
    assert "Folder: DocVault" in chat.texts[-1] and "move Resume to" in chat.texts[-1]
