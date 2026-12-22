"""The web pages: public home, privacy and terms (Google's brand verification needs all three), plus the
sign-in, import and error pages. Paperwork on a desk: sheets, folder tabs, a filing stamp. Phones to wide screens."""
from html import escape
from urllib.parse import urlparse

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from app.core.config import settings

router = APIRouter()

CSS = """
:root{--desk:#eef0f5;--paper:#fff;--ink:#15173a;--muted:#5f6380;--line:#dcdfe9;--violet:#5432d3;--red:#d33a2c;
  --mark:#ffe45e;--sans:"Bricolage Grotesque",system-ui,-apple-system,"Segoe UI",sans-serif;
  --mono:ui-monospace,SFMono-Regular,Menlo,monospace;--wrap:1180px;--pad:clamp(18px,4vw,44px)}
*{box-sizing:border-box;margin:0;padding:0}
html{scroll-behavior:smooth;-webkit-text-size-adjust:100%}
body{background:var(--desk);color:var(--ink);font-family:var(--sans);font-size:17px;line-height:1.55;
  font-optical-sizing:auto;-webkit-font-smoothing:antialiased}
a{color:inherit}
img,svg{display:block;max-width:100%}
.wrap{max-width:var(--wrap);margin:0 auto;padding:0 var(--pad)}
mark{background:linear-gradient(transparent 12%,var(--mark) 12%,var(--mark) 88%,transparent 88%);color:inherit;padding:0 3px;margin:0 -1px}
.btn{display:inline-flex;align-items:center;justify-content:center;gap:10px;height:50px;padding:0 24px;border-radius:999px;
  font:600 16px/1 var(--sans);text-decoration:none;white-space:nowrap;border:1.5px solid transparent;cursor:pointer;
  transition:transform .15s ease,box-shadow .15s ease}
.btn:hover{transform:translateY(-2px);box-shadow:0 6px 0 -2px rgba(21,23,58,.18)}
.btn.primary{background:var(--ink);color:#fff}
.btn.ghost{border-color:var(--ink);color:var(--ink)}
.btn.small{height:40px;padding:0 18px;font-size:15px}
.btn svg{flex:none}
:focus-visible{outline:2.5px solid var(--violet);outline-offset:3px;border-radius:8px}

/* header and footer */
.top .wrap{display:flex;align-items:center;justify-content:space-between;gap:16px;height:76px}
.brand{display:flex;align-items:center;gap:10px;font-weight:700;font-size:20px;letter-spacing:-.02em;text-decoration:none}
.mark{width:32px;height:32px;border-radius:8px 8px 8px 2px;background:var(--ink);display:flex;align-items:center;justify-content:center;flex:none}
.links{display:flex;gap:28px;font-size:15px;color:var(--muted)}
.links a{text-decoration:none}.links a:hover{color:var(--ink)}
.top nav+.actions,.top .actions{display:flex;gap:8px}
footer{margin-top:clamp(72px,10vw,120px);border-top:1px solid var(--line)}
footer .wrap{display:flex;flex-wrap:wrap;gap:12px 28px;justify-content:space-between;align-items:center;padding-top:28px;padding-bottom:36px;
  font-size:15px;color:var(--muted)}
footer nav{display:flex;flex-wrap:wrap;gap:8px 22px}
footer a{text-decoration:none}footer a:hover{color:var(--ink)}

/* home: hero */
.hero .wrap{display:grid;grid-template-columns:minmax(0,1.12fr) minmax(0,.88fr);align-items:center;gap:clamp(32px,5vw,72px);
  padding-top:clamp(24px,6vw,72px)}
h1{font-weight:800;font-size:clamp(42px,6vw,82px);line-height:.94;letter-spacing:-.045em;margin-bottom:26px;text-wrap:balance}
.lead{font-size:clamp(17px,1.8vw,20px);color:var(--muted);max-width:30em}
.ctas{display:flex;flex-wrap:wrap;gap:10px;margin-top:32px}
.fine{margin-top:16px;font-size:14px;color:var(--muted)}

/* the desk: a bill, renamed, read and stamped */
.desk{position:relative;padding:10px 0 70px 6%}
.doc{transform:rotate(2deg)}
.fname{display:inline-flex;align-items:center;gap:8px;background:var(--paper);border-radius:10px 10px 0 0;padding:10px 16px 8px;
  font-size:14px;font-weight:600;max-width:100%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.paper{position:relative;background:var(--paper);border-radius:0 14px 14px 14px;padding:clamp(22px,3vw,32px);
  box-shadow:0 1px 0 var(--line),0 30px 60px -30px rgba(21,23,58,.35)}
.ph{display:flex;justify-content:space-between;align-items:baseline;gap:12px;padding-bottom:16px;border-bottom:2px solid var(--ink)}
.ph b{font-size:22px;font-weight:800;letter-spacing:-.02em}.ph span{font-size:13px;color:var(--muted);text-align:right}
.paper dl{display:grid;gap:10px;margin:18px 0 22px;font-size:15px}
.paper dl div{display:flex;justify-content:space-between;gap:12px;border-bottom:1px dashed var(--line);padding-bottom:8px}
.paper dt{color:var(--muted)}.paper dd{font-weight:600}
.rule{height:7px;border-radius:4px;background:var(--desk);margin-top:9px;width:var(--w,100%)}
.stamp{display:inline-flex;flex-direction:column;align-items:center;gap:2px;color:var(--violet);border:3px solid currentColor;
  border-radius:10px;padding:6px 14px 7px;font-weight:800;font-size:22px;letter-spacing:.08em;line-height:1;text-transform:uppercase;
  box-shadow:inset 0 0 0 2px var(--paper),inset 0 0 0 3.5px currentColor;mix-blend-mode:multiply;opacity:.92}
.stamp small{font-size:11px;letter-spacing:.04em;font-weight:600;text-transform:none}
.paper .stamp{position:absolute;right:clamp(14px,4vw,34px);bottom:clamp(20px,5vw,44px);transform:rotate(-9deg);
  animation:stamp .5s cubic-bezier(.3,1.6,.6,1) .7s both}
@keyframes stamp{from{opacity:0;transform:rotate(-20deg) scale(1.9)}to{opacity:.92;transform:rotate(-9deg) scale(1)}}
.desk .chat{position:absolute;left:0;bottom:0;display:flex;flex-direction:column;gap:6px;width:min(300px,78%)}
.me,.bot{width:fit-content;max-width:100%;padding:10px 14px;border-radius:18px;font-size:15px;line-height:1.35}
.me{align-self:flex-end;background:var(--ink);color:#fff;border-bottom-right-radius:5px}
.bot{background:var(--paper);border-bottom-left-radius:5px;box-shadow:0 1px 0 var(--line),0 12px 24px -14px rgba(21,23,58,.4)}
.bot b,.me b{font-weight:700}
.file{display:flex;gap:10px;align-items:center}
.file i{flex:none;width:26px;height:32px;border-radius:4px 9px 4px 4px;background:var(--desk);font-style:normal;font-size:8px;font-weight:800;
  color:var(--violet);display:flex;align-items:flex-end;justify-content:center;padding-bottom:4px}
.me .file i{background:rgba(255,255,255,.16);color:#fff}
.dim{opacity:.68;font-size:13px}

/* home: how it works, as folder tabs */
section{scroll-margin-top:24px}
.how{padding-top:clamp(80px,11vw,140px)}
.h2{font-size:clamp(32px,4.6vw,56px);font-weight:800;letter-spacing:-.04em;line-height:1}
.how .sub{color:var(--muted);margin:14px 0 34px;max-width:32em}
.how input{position:absolute;opacity:0;pointer-events:none}
.tabs{display:flex;gap:4px;overflow-x:auto;scrollbar-width:none;padding-top:4px}
.tabs::-webkit-scrollbar{display:none}
.tabs label{flex:none;cursor:pointer;font-size:16px;font-weight:600;color:var(--muted);padding:12px 22px 11px;border-radius:14px 14px 0 0;
  background:#e2e5ee;transition:background .15s ease,color .15s ease}
.tabs label:hover{color:var(--ink);background:#d9dce8}
.panel{display:none;grid-template-columns:minmax(0,1fr) minmax(0,1.1fr);gap:clamp(24px,4vw,56px);align-items:center;
  background:var(--paper);border-radius:0 22px 22px 22px;padding:clamp(22px,4vw,48px)}
.shot{display:flex;flex-direction:column;gap:8px;background:var(--desk);border-radius:18px;padding:clamp(18px,3vw,28px);min-height:200px;justify-content:center}
.text h3{font-weight:800;font-size:clamp(26px,3vw,34px);letter-spacing:-.03em;line-height:1.05;margin-bottom:14px}
.text p{color:var(--muted);max-width:28em}
#t1:checked~.panels .p1,#t2:checked~.panels .p2,#t3:checked~.panels .p3,#t4:checked~.panels .p4,#t5:checked~.panels .p5{display:grid}
#t1:checked~.tabs [for=t1],#t2:checked~.tabs [for=t2],#t3:checked~.tabs [for=t3],#t4:checked~.tabs [for=t4],#t5:checked~.tabs [for=t5]{color:var(--ink);background:var(--paper)}
#t1:focus-visible~.tabs [for=t1],#t2:focus-visible~.tabs [for=t2],#t3:focus-visible~.tabs [for=t3],#t4:focus-visible~.tabs [for=t4],#t5:focus-visible~.tabs [for=t5]{outline:2.5px solid var(--violet);outline-offset:-3px}

/* home: your data */
.big{padding-top:clamp(80px,11vw,140px)}
.display{font-size:clamp(52px,11vw,150px);font-weight:800;letter-spacing:-.06em;line-height:.86}
.big .intro{display:grid;grid-template-columns:minmax(0,1.3fr) minmax(0,.7fr);gap:24px 48px;align-items:end}
.big .intro p{color:var(--muted);max-width:26em}
.cols{display:grid;grid-template-columns:minmax(0,1.15fr) minmax(0,.85fr);gap:14px;margin-top:clamp(36px,5vw,56px)}
.box{background:var(--paper);border-radius:22px;padding:clamp(20px,3vw,30px)}
.box h3{font-size:15px;font-weight:600;color:var(--muted);margin-bottom:14px}
.files{list-style:none;font-size:15.5px}
.files li{display:grid;grid-template-columns:22px minmax(0,1fr) auto;gap:12px;align-items:center;padding:11px 0;border-top:1px solid var(--line)}
.files li span{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.files li em{font-style:normal;font-size:13px;color:var(--muted)}
.files .new{background:linear-gradient(90deg,transparent,#fff7c7 8%,#fff7c7 92%,transparent)}
.files .in{padding-left:20px}
.checks{list-style:none;display:flex;flex-direction:column;gap:14px;font-size:16px}
.checks li{display:grid;grid-template-columns:22px 1fr;gap:12px}
.checks li::before{content:"";width:18px;height:18px;margin-top:3px;border-radius:50%;border:2px solid var(--violet);
  background:radial-gradient(var(--violet) 0 3px,transparent 3.5px)}
.band{margin-top:14px;background:var(--ink);color:#fff;border-radius:22px;padding:clamp(28px,5vw,52px);display:flex;flex-wrap:wrap;
  gap:24px 40px;align-items:center;justify-content:space-between}
.band h3{font-size:clamp(30px,4vw,48px);font-weight:800;letter-spacing:-.04em;line-height:1}
.band p{color:rgba(255,255,255,.72);margin-top:10px;max-width:30em}
.band .btn{background:var(--mark);color:var(--ink)}

/* privacy, terms */
.prose{max-width:760px;margin-top:clamp(20px,5vw,48px);background:var(--paper);border-radius:22px;padding:clamp(26px,6vw,64px)}
.prose h1{font-size:clamp(40px,6vw,64px);margin-bottom:26px}
.prose h2{font-size:24px;font-weight:700;margin:40px 0 10px;letter-spacing:-.02em}
.prose p,.prose li{color:#33365a;max-width:36em}
.prose ul{padding-left:20px;display:flex;flex-direction:column;gap:10px;margin:12px 0}
.prose li::marker{color:var(--violet)}
.prose a{color:var(--violet);text-underline-offset:3px}
code{font-family:var(--mono);font-size:.86em;background:var(--desk);padding:2px 6px;border-radius:6px}

/* sign-in, import and error pages */
.center{display:flex;justify-content:center;padding:clamp(20px,7vh,80px) var(--pad) 0}
.sheet{position:relative;width:100%;max-width:560px;background:var(--paper);border-radius:22px;padding:clamp(26px,6vw,44px);
  box-shadow:0 30px 60px -36px rgba(21,23,58,.35)}
.sheet .stamp{transform:rotate(-4deg);font-size:15px;padding:7px 12px}
.sheet .stamp.alert{color:var(--red)}
.sheet h1{font-size:clamp(34px,6vw,48px);line-height:1;margin:22px 0 14px}
.sheet p{color:var(--muted)}
.sheet .btn{margin-top:26px}
.btn.block{display:flex;width:100%;height:56px;font-size:17px}
.ok{display:inline-flex;align-items:center;gap:10px;font-weight:600;margin-top:4px}
.ok::before{content:"✓";width:24px;height:24px;border-radius:50%;background:var(--violet);color:#fff;display:inline-flex;align-items:center;justify-content:center;font-size:13px}
.help{margin-top:24px;border-top:1px solid var(--line);padding-top:16px;font-size:15px;color:var(--muted)}
.help summary{cursor:pointer;color:var(--ink);font-weight:600;list-style:none}
.help summary::-webkit-details-marker{display:none}
.help summary::after{content:" +";color:var(--muted)}
.help[open] summary::after{content:" –"}
.help p{margin:10px 0}
.code{display:flex;align-items:center;justify-content:space-between;gap:10px;background:var(--desk);
  border-radius:12px;padding:6px 6px 6px 14px;font-family:var(--mono);font-size:14px;color:var(--ink);overflow-wrap:anywhere}
.code button{flex:none;height:36px;padding:0 16px;border-radius:999px;border:0;background:var(--ink);color:#fff;font:600 14px var(--sans);cursor:pointer}

@media (max-width:960px){
  .hero .wrap{grid-template-columns:1fr}
  .desk{max-width:560px;width:100%;margin:0 auto}
  .panel,.big .intro,.cols{grid-template-columns:1fr}
}
@media (max-width:720px){
  .links{display:none}
  .top .wrap{height:64px}
  .desk{padding:0 0 96px 3%}
  .doc{transform:rotate(1.5deg)}
  .ctas .btn{flex:1 1 0;padding:0 16px}
  .top .btn.small{height:38px;padding:0 14px;font-size:14px}
  .tabs label{padding:10px 16px 9px;font-size:15px}
  .files li em{display:none}
  .band .btn{width:100%}
}
@media (max-width:380px){.ctas{flex-direction:column}.ctas .btn{flex:none;width:100%}}
@media (prefers-reduced-motion:reduce){*{transition:none!important;animation:none!important;scroll-behavior:auto!important}}
"""

_MARK = ('<span class="mark"><svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true">'
         '<path d="M2 4.5A1.5 1.5 0 0 1 3.5 3h3l1.5 1.5h4.5A1.5 1.5 0 0 1 14 6v5.5a1.5 1.5 0 0 1-1.5 1.5h-9A1.5 1.5 0 0 1 2 11.5z" '
         'fill="none" stroke="#ffe45e" stroke-width="1.7" stroke-linejoin="round"/></svg></span>')

_FOLDER = ('<svg width="20" height="16" viewBox="0 0 20 16" aria-hidden="true"><path d="M1 3a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8'
           'a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2z" fill="#5432d3" opacity=".22"/></svg>')
_FILE = ('<svg width="16" height="18" viewBox="0 0 16 18" aria-hidden="true"><path d="M3 .75h6.5L14.25 5.5v10A1.75 1.75 0 0 1 12.5 17.25h-9'
         'A1.75 1.75 0 0 1 1.75 15.5v-13A1.75 1.75 0 0 1 3.5.75z" fill="#fff" stroke="#15173a" stroke-width="1.5"/></svg>')
_SEND = ('<svg width="18" height="18" viewBox="0 0 24 24" aria-hidden="true"><path d="M21.5 3.5 2.8 10.7c-.9.4-.9 1.6 0 1.9l4.6 1.5'
         ' 1.8 5.6c.3.8 1.3 1 1.9.4l2.6-2.5 4.8 3.5c.7.5 1.6.1 1.8-.7L22.9 4.8c.2-.9-.6-1.6-1.4-1.3z" fill="currentColor"/></svg>')


def _bot_url() -> str:
    return f"https://t.me/{escape(settings.telegram_bot_username)}" if settings.telegram_bot_username else ""


def _runs() -> str:
    return f"{escape(settings.operator_name)} runs this DocVault service. " if settings.operator_name else ""


def _contact() -> str:
    if not settings.contact_email:
        return "the operator of this service"
    mail = escape(settings.contact_email)
    return f'<a href="mailto:{mail}">{mail}</a>'


def layout(title: str, main: str, *, nav: bool = True) -> str:
    """A complete page in the DocVault style. `main` is trusted HTML; escape anything user-supplied."""
    bot = _bot_url()
    links = ('<nav class="links" aria-label="Main"><a href="/#how">How it works</a><a href="/#privacy">Your data</a>'
             '<a href="/privacy">Privacy</a><a href="/terms">Terms</a></nav>') if nav else ""
    actions = ""
    if nav and bot:
        actions = f'<div class="actions"><a class="btn primary small" href="{bot}">Open in Telegram</a></div>'
    operator = f", run by {escape(settings.operator_name)}" if settings.operator_name else ""
    contact = f'<a href="mailto:{escape(settings.contact_email)}">Contact</a>' if settings.contact_email else ""
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(title)}</title>
<meta name="description" content="Forward your documents to a chat bot. DocVault files them in your own Google Drive and sends them back when you ask.">
<meta name="theme-color" content="#eef0f5">
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Crect width='32' height='32' rx='8' fill='%2315173a'/%3E%3Cpath d='M8 12a2 2 0 0 1 2-2h4l2 2h6a2 2 0 0 1 2 2v6a2 2 0 0 1-2 2H10a2 2 0 0 1-2-2z' fill='none' stroke='%23ffe45e' stroke-width='2.4' stroke-linejoin='round'/%3E%3C/svg%3E">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Bricolage+Grotesque:opsz,wght@12..96,400..800&display=swap">
<style>{CSS}</style>
</head>
<body>
<header class="top"><div class="wrap"><a class="brand" href="/">{_MARK}DocVault</a>{links}{actions}</div></header>
<main>{main}</main>
<footer><div class="wrap"><span>© DocVault{operator}</span>
<nav aria-label="Footer"><a href="/">Home</a><a href="/privacy">Privacy policy</a><a href="/terms">Terms of service</a>{contact}</nav></div></footer>
</body>
</html>"""


def _page(title: str, body: str, status_code: int = 200) -> HTMLResponse:
    """Privacy and terms: long-form text."""
    return HTMLResponse(layout(title, f'<div class="wrap"><article class="prose">{body}</article></div>'),
                        status_code=status_code)


def card_page(title: str, label: str, heading: str, body: str, *, status_code: int = 200, alert: bool = False) -> HTMLResponse:
    """Sign-in, import and error pages: one sheet of paper with a status stamp. `heading` and `body` are trusted HTML."""
    cls = "stamp alert" if alert else "stamp"
    main = f'<div class="center"><div class="sheet"><div class="{cls}">{escape(label)}</div><h1>{heading}</h1>{body}</div></div>'
    return HTMLResponse(layout(title, main, nav=False), status_code=status_code)


def problem(heading: str, text: str, *, label: str = "Something went wrong", status_code: int = 400) -> HTMLResponse:
    """An error page with a way back to the bot. `text` is plain text."""
    bot = _bot_url()
    button = f'<a class="btn primary" href="{bot}">Open the bot</a>' if bot else ""
    return card_page("DocVault", label, escape(heading), f"<p>{escape(text)}</p>{button}",
                     status_code=status_code, alert=True)


def _tab(n: int, name: str, chat: str, text: str) -> str:
    return f"""<div class="panel p{n}" role="tabpanel"><div class="shot">{chat}</div>
<div class="text"><h3>{name}</h3><p>{text}</p></div></div>"""


_PDF = '<div class="file"><i>PDF</i><div>{}<div class="dim">{}</div></div></div>'
_JPG = _PDF.replace(">PDF<", ">JPG<")
_STEPS = [
    ("Save a document",
     '<div class="me">' + _JPG.format("IMG_4471.jpg", "photo, 2.1 MB") + '</div>'
     '<div class="bot">Saved: <b>2026-11 Electricity Bill - TSSPDCL</b><br><span class="dim">Folder: DocVault/Bills/Electricity</span></div>',
     "Forward it from any chat, snap a photo, or email it in. DocVault reads it, gives it a name you'd recognise, "
     "and files it in a folder in your own Google Drive."),
    ("Find it later",
     '<div class="me">send my passport</div><div class="bot">' + _PDF.format("Passport.pdf", "from your Drive") + '</div>',
     "Ask the way you'd ask a friend: “my passport”, “last month's rent receipt”, “both of them”. "
     "The file comes back in seconds."),
    ("Ask what it says",
     '<div class="me">when is the electricity bill due?</div>'
     '<div class="bot">Due <b>20 Dec 2026</b>, amount <b>₹1,240</b>. The bill is attached.</div>',
     "Policy numbers, due dates, amounts. DocVault answers from the document itself and attaches it, "
     "so you can check."),
    ("Share it safely",
     '<div class="me">email my rent agreement to my CA</div>'
     '<div class="bot">Here\'s the draft: to, subject, documents.<br><b>Send exactly this?</b> Reply yes or no.</div>',
     "Email a document or share it from Drive. You see the exact draft first, and nothing goes out until you "
     "reply yes."),
    ("Get reminders",
     '<div class="bot">Reminder: your <b>Car Insurance</b> expires on 3 Jan 2027 (in 7 days).</div>',
     "Passports, insurance, bills: DocVault messages you 30, 7 and 1 days before something expires or falls due."),
]


@router.get("/", include_in_schema=False)
async def home():
    bot = _bot_url()
    start = f'<a class="btn primary" href="{bot}">{_SEND}Open in Telegram</a>' if bot else ""
    if settings.whatsapp_display_number and settings.whatsapp_token:
        start += f'<a class="btn ghost" href="https://wa.me/{escape(settings.whatsapp_display_number)}">Open in WhatsApp</a>'
    radios = "".join(f'<input type="radio" name="how" id="t{i}" aria-label="{name}"{" checked" if i == 1 else ""}>'
                     for i, (name, _, _) in enumerate(_STEPS, 1))
    tabs = "".join(f'<label for="t{i}">{name}</label>' for i, (name, _, _) in enumerate(_STEPS, 1))
    panels = "".join(_tab(i, name, chat, text) for i, (name, chat, text) in enumerate(_STEPS, 1))
    band = (f'<div class="band"><div><h3>Forward your first document</h3><p>Free, with no app to install. '
            f'Connect Google Drive in one tap, then send the bot a bill, an ID or a ticket.</p></div>'
            f'<a class="btn" href="{bot}">{_SEND}Start on Telegram</a></div>') if bot else ""
    main = f"""
<section class="hero"><div class="wrap">
  <div>
    <h1>Every document you own, one message away.</h1>
    <p class="lead">Forward bills, IDs and tickets to a chat bot. It names each one, files it in your own Google Drive,
    and sends it back the moment you ask.</p>
    <div class="ctas">{start}<a class="btn ghost" href="#how">See how it works</a></div>
    <p class="fine">Free. No app to install. Your files stay in your Drive.</p>
  </div>
  <div class="desk" aria-hidden="true">
    <div class="doc">
      <div class="fname">{_FILE}2026-11 Electricity Bill - TSSPDCL.pdf</div>
      <div class="paper">
        <div class="ph"><b>TSSPDCL</b><span>Electricity bill<br>November 2026</span></div>
        <dl>
          <div><dt>Units used</dt><dd>162 kWh</dd></div>
          <div><dt>Due date</dt><dd><mark>20 Dec 2026</mark></dd></div>
          <div><dt>Amount due</dt><dd><mark>₹1,240</mark></dd></div>
        </dl>
        <div class="rule" style="--w:92%"></div><div class="rule" style="--w:70%"></div><div class="rule" style="--w:48%"></div>
        <div class="stamp">Filed<small>Bills / Electricity</small></div>
      </div>
    </div>
    <div class="chat">
      <div class="me">when is it due?</div>
      <div class="bot">20 Dec, <b>₹1,240</b>. Here's the bill.</div>
    </div>
  </div>
</div></section>

<section id="how" class="wrap how">
  <h2 class="h2">Send it once. Ask for it any time.</h2>
  <p class="sub">Everything happens in the chat you already use. Pick what you want to do:</p>
  {radios}
  <div class="tabs" role="tablist">{tabs}</div>
  <div class="panels">{panels}</div>
</section>

<section id="privacy" class="wrap big">
  <div class="intro">
    <h2 class="display">Your Drive. Your&nbsp;files.</h2>
    <p>DocVault only sees what you send it. Files live in your Google Drive, not on our servers, and one command deletes everything we keep.</p>
  </div>
  <div class="cols">
    <div class="box"><h3>Google Drive › DocVault</h3><ul class="files">
      <li>{_FOLDER}<span>Bills</span><em>12 files</em></li>
      <li class="in">{_FOLDER}<span>Electricity</span><em>5 files</em></li>
      <li class="new in">{_FILE}<span>2026-11 Electricity Bill - TSSPDCL.pdf</span><em>just now</em></li>
      <li>{_FOLDER}<span>IDs</span><em>4 files</em></li>
      <li>{_FOLDER}<span>Travel</span><em>9 files</em></li>
      <li>{_FILE}<span>Passport.pdf</span><em>Mar 2026</em></li></ul></div>
    <div class="box"><h3>Private by design</h3><ul class="checks">
      <li>Opens only the files it saved or you picked, never the rest of your Drive</li>
      <li>Aadhaar, PAN, passport and card numbers are masked to the last 4 digits in what we store</li>
      <li>Nothing is shared or emailed without your “yes”</li>
      <li><span><code>/deleteaccount</code> removes everything we stored</span></li></ul></div>
  </div>
  {band}
</section>"""
    return HTMLResponse(layout("DocVault: your documents, one message away", main))


@router.get("/privacy", include_in_schema=False)
async def privacy():
    llm_host = escape(urlparse(settings.llm_base_url).hostname or "the configured AI model provider")
    providers = [
        "<li><strong>Google</strong>: sign-in and Google Drive, where your files are stored. These web pages also load their fonts from Google Fonts.</li>",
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
<p>{_runs()}This page explains what DocVault stores and why.</p>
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
<p>Send <code>/deleteaccount</code> to the bot, then <code>/deleteaccount confirm</code>. This deletes everything DocVault stored about you and revokes its
access to your Google account. Files in your Google Drive are not deleted. You can also revoke access at any time
at <a href="https://myaccount.google.com/permissions">myaccount.google.com/permissions</a>.</p>
<h2>Contact</h2>
<p>Questions or requests: {_contact()}.</p>""")


@router.get("/terms", include_in_schema=False)
async def terms():
    return _page("DocVault terms of service", f"""<h1>Terms of service</h1>
<p>By using DocVault you agree to these terms. {_runs()}</p>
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
