"""Public home, privacy and terms pages (Google's OAuth brand verification requires all three)."""
from html import escape
from urllib.parse import urlparse

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from app.core.config import settings

router = APIRouter()

_STYLE = ("font-family:system-ui;max-width:40rem;margin:3rem auto;padding:0 1rem;line-height:1.5;color:#111")
_BUTTON = ("display:inline-block;margin:.25rem .5rem .25rem 0;padding:.8rem 1.2rem;background:#2563eb;"
           "color:#fff;border-radius:.5rem;text-decoration:none")


def _operator() -> str:
    return escape(settings.operator_name or "The operator of this DocVault service")


def _contact() -> str:
    if not settings.contact_email:
        return "the operator of this service"
    mail = escape(settings.contact_email)
    return f'<a href="mailto:{mail}">{mail}</a>'


def _page(title: str, body: str) -> HTMLResponse:
    return HTMLResponse(f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(title)}</title><body style="{_STYLE}">
{body}
<hr><p style="font-size:.9rem"><a href="/">Home</a> · <a href="/privacy">Privacy policy</a> ·
<a href="/terms">Terms of service</a> · Contact: {_contact()}</p>
</body></html>""")


def _chat_links() -> str:
    links = []
    if settings.telegram_bot_username:
        links.append(f'<a style="{_BUTTON}" href="https://t.me/{escape(settings.telegram_bot_username)}">'
                     "Open in Telegram</a>")
    if settings.whatsapp_display_number and settings.whatsapp_token:
        links.append(f'<a style="{_BUTTON}" href="https://wa.me/{escape(settings.whatsapp_display_number)}">'
                     "Open in WhatsApp</a>")
    return f"<p>{''.join(links)}</p>" if links else ""


@router.get("/", include_in_schema=False)
async def home():
    return _page("DocVault", f"""<h1>DocVault</h1>
<p>Forward your bills, IDs, tickets and certificates to a chat bot. DocVault files them in
<strong>your own Google Drive</strong> and sends them back when you ask in plain words,
like "electricity bill" or "my passport".</p>
{_chat_links()}
<h2>How it works</h2>
<ol>
<li>Message the bot and tap the link it sends to connect your Google Drive.</li>
<li>Forward any document or photo. It is saved in a <code>DocVault</code> folder in your Drive.</li>
<li>Ask for it later: "send my car insurance", "what's my passport expiry date?"</li>
</ol>
<p>DocVault can only see files it saved or that you pick for import. It never sees the rest of your Drive.
Send <code>/deleteaccount</code> at any time to remove everything DocVault stored; your Drive files stay yours.</p>""")


@router.get("/privacy", include_in_schema=False)
async def privacy():
    llm_host = escape(urlparse(settings.llm_base_url).hostname or "the configured AI model provider")
    providers = [
        "<li><strong>Google</strong>: sign-in and Google Drive, where your files are stored.</li>",
        "<li><strong>Telegram</strong>: delivers chat messages and files.</li>",
        f"<li><strong>AI model provider</strong> (<code>{llm_host}</code>): reads your documents and chat "
        "messages to name, file, search and answer questions about them. It receives the original document, "
        "including unmasked ID numbers.</li>",
    ]
    if settings.whatsapp_token:
        providers.append("<li><strong>Meta (WhatsApp)</strong>: delivers chat messages and files.</li>")
    if settings.postmark_inbound_address or settings.postmark_server_token:
        providers.append("<li><strong>Postmark</strong>: receives documents you forward by email and sends "
                         "emails you approve.</li>")
    return _page("DocVault privacy policy", f"""<h1>Privacy policy</h1>
<p>{_operator()} runs this DocVault service. This page explains what it stores and why.</p>
<h2>What we store</h2>
<ul>
<li>Your Google account ID and email address, and an encrypted token that lets DocVault use Google Drive
for you. DocVault requests only the <code>drive.file</code> scope, so it can access only files it created
or files you pick for import.</li>
<li>Your chat identities (for example your Telegram user ID or WhatsApp number).</li>
<li>For each document: its title, type, dates, issuer, a short summary, search keywords, folder location,
the Google Drive file ID, and its extracted text. Aadhaar, PAN, Indian passport and 16-digit card numbers are
masked to their last 4 digits before they are stored.</li>
<li>Your recent chat messages and the bot's replies, so it can understand follow-ups like "send the older one".</li>
<li>Your settings, saved bundles, and short-lived drafts and sign-in codes, which are deleted after they expire.</li>
<li>Documents still being processed are kept only until processing finishes.</li>
</ul>
<p>File contents are not kept on our servers after they are saved to your Drive. Application logs do not
contain document contents, file names, message text or recipients.</p>
<h2>How we use it</h2>
<p>Only to save, organise, find, send and remind you about your documents, at your request. We do not sell
your data, use it for advertising, or use it to train AI models.</p>
<h2>Who else processes it</h2>
<ul>{''.join(providers)}</ul>
<p>DocVault's use and transfer of information received from Google APIs adheres to the
<a href="https://developers.google.com/terms/api-services-user-data-policy">Google API Services User Data
Policy</a>, including the Limited Use requirements.</p>
<h2>Sharing documents</h2>
<p>DocVault shares or emails a document only after you approve the exact recipient and documents in your chat.</p>
<h2>Deleting your data</h2>
<p>Send <code>/deleteaccount</code> to the bot. This deletes everything DocVault stored about you and revokes its
access to your Google account. Files in your Google Drive are not deleted. You can also revoke access at any time
at <a href="https://myaccount.google.com/permissions">myaccount.google.com/permissions</a>.</p>
<h2>Contact</h2>
<p>Questions or requests: {_contact()}.</p>""")


@router.get("/terms", include_in_schema=False)
async def terms():
    return _page("DocVault terms of service", f"""<h1>Terms of service</h1>
<p>By using DocVault you agree to these terms. {_operator()} provides the service.</p>
<ul>
<li>DocVault stores your files in your own Google Drive. You remain responsible for your Google account and its
storage, and for keeping your own copies of important documents.</li>
<li>Only send documents you have the right to store and share.</li>
<li>AI can make mistakes. Check names, dates and answers before relying on them, and check the recipient
before you approve sharing or sending a document.</li>
<li>Don't use DocVault to send spam or unlawful content, or to try to access other people's documents.</li>
<li>The service is provided "as is", without warranties, and may change or stop. We may suspend accounts that
misuse it.</li>
<li>You can stop using DocVault at any time and delete your data with <code>/deleteaccount</code>.
See the <a href="/privacy">privacy policy</a> for how your data is handled.</li>
</ul>
<p>Questions: {_contact()}.</p>""")
