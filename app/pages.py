"""The web pages: public home, privacy and terms (Google's brand verification needs all three), plus the
sign-in, import and error pages. One white, minimal layout; works from small phones to wide screens."""
from html import escape
from urllib.parse import urlparse

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from app.core.config import settings

router = APIRouter()

CSS = """
:root{--ink:#111214;--muted:#6b6e75;--line:#ececef;--soft:#f5f5f6;--orange:#ff5a1f;--orange-ink:#fff;
  --sans:"Outfit",system-ui,-apple-system,"Segoe UI",sans-serif;--mono:"JetBrains Mono",ui-monospace,monospace;
  --wrap:1160px;--pad:clamp(18px,4vw,40px)}
*{box-sizing:border-box;margin:0;padding:0}
html{scroll-behavior:smooth;-webkit-text-size-adjust:100%}
body{background:#fff;color:var(--ink);font-family:var(--sans);font-size:16px;line-height:1.55}
a{color:inherit}
img,svg{display:block;max-width:100%}
.wrap{max-width:var(--wrap);margin:0 auto;padding:0 var(--pad)}
.label{font-size:12px;font-weight:500;letter-spacing:.08em;text-transform:uppercase;color:var(--muted)}
.btn{display:inline-flex;align-items:center;justify-content:center;gap:8px;height:46px;padding:0 22px;border-radius:12px;
  font-size:13px;font-weight:500;letter-spacing:.05em;text-transform:uppercase;text-decoration:none;white-space:nowrap;
  border:1px solid transparent;cursor:pointer;font-family:inherit;transition:transform .15s ease,background .15s ease}
.btn:hover{transform:translateY(-1px)}
.btn.primary{background:var(--orange);color:var(--orange-ink)}
.btn.ghost{background:#fff;border-color:var(--line);color:var(--ink)}
.btn.small{height:38px;padding:0 16px;font-size:12px;border-radius:10px}
:focus-visible{outline:2px solid var(--orange);outline-offset:3px;border-radius:6px}

/* header and footer */
.top{position:sticky;top:0;z-index:10;background:rgba(255,255,255,.86);backdrop-filter:saturate(1.4) blur(12px);
  border-bottom:1px solid transparent}
.top .wrap{display:flex;align-items:center;justify-content:space-between;gap:16px;height:72px}
.brand{display:flex;align-items:center;gap:10px;font-weight:500;font-size:17px;letter-spacing:.02em;text-decoration:none}
.mark{width:30px;height:30px;border-radius:9px;background:var(--orange);display:flex;align-items:center;justify-content:center;flex:none}
.links{display:flex;gap:30px;font-size:13px;letter-spacing:.05em;text-transform:uppercase;color:var(--muted)}
.links a{text-decoration:none}.links a:hover{color:var(--ink)}
.top .actions{display:flex;gap:8px}
footer{border-top:1px solid var(--line);margin-top:clamp(64px,10vw,120px)}
footer .wrap{display:flex;flex-wrap:wrap;gap:12px 28px;justify-content:space-between;align-items:center;padding-top:28px;padding-bottom:36px;
  font-size:14px;color:var(--muted)}
footer nav{display:flex;flex-wrap:wrap;gap:8px 22px}
footer a{text-decoration:none}footer a:hover{color:var(--ink)}

/* home: hero */
.hero .wrap{display:grid;grid-template-columns:1.1fr .9fr;align-items:center;gap:40px;padding-top:clamp(28px,6vw,72px)}
.pill{display:inline-flex;align-items:center;gap:8px;padding:7px 14px;border:1px solid var(--line);border-radius:999px;font-size:13px;color:var(--muted)}
.pill i{width:7px;height:7px;border-radius:50%;background:var(--orange)}
h1{font-weight:400;font-size:clamp(40px,7.2vw,84px);line-height:1;letter-spacing:-.04em;margin:22px 0 22px}
.lead{font-size:clamp(16px,1.7vw,18px);color:var(--muted);max-width:470px}
.ctas{display:flex;flex-wrap:wrap;gap:10px;margin-top:30px}
.facts{display:flex;flex-wrap:wrap;gap:6px 18px;margin-top:22px;font-size:13.5px;color:var(--muted)}
.facts span::before{content:"✓";color:var(--orange);margin-right:6px}
.stage{display:flex;justify-content:center;padding:20px 0 30px}
.phone{width:min(310px,78vw);aspect-ratio:300/600;border-radius:46px;background:#111214;padding:11px;transform:rotate(-5deg);
  box-shadow:0 50px 80px -30px rgba(17,18,20,.35),0 0 0 1px rgba(255,255,255,.08) inset}
.screen{height:100%;border-radius:36px;background:#f3f4f6;overflow:hidden;font-size:13px;line-height:1.35}
.chathead{background:#fff;padding:34px 16px 12px;display:flex;gap:10px;align-items:center;border-bottom:1px solid var(--line)}
.chathead b{font-weight:500}.chathead small{display:block;color:var(--muted);font-size:11px}
.avatar{width:34px;height:34px;border-radius:50%;background:var(--orange);color:#fff;display:flex;align-items:center;justify-content:center;font-weight:500}
.msgs{padding:14px 12px;display:flex;flex-direction:column;gap:8px}
.me,.bot{max-width:84%;padding:8px 11px;border-radius:14px}
.me{align-self:flex-end;background:#ffe5da;border-bottom-right-radius:4px}
.bot{align-self:flex-start;background:#fff;border-bottom-left-radius:4px;box-shadow:0 1px 1px rgba(0,0,0,.04)}
.bot b,.me b{font-weight:500}
.file{display:flex;gap:8px;align-items:center}
.file i{flex:none;width:28px;height:34px;border-radius:5px;background:#fff;border:1px solid #f4b8a1;font-style:normal;font-size:8.5px;
  font-weight:600;color:var(--orange);display:flex;align-items:flex-end;justify-content:center;padding-bottom:4px}
.dim{color:var(--muted);font-size:11.5px}

/* home: how it works */
section{scroll-margin-top:84px}
.how{display:grid;grid-template-columns:220px 1fr;gap:20px;padding-top:clamp(64px,10vw,120px)}
.h2{font-size:clamp(26px,3.4vw,34px);font-weight:400;letter-spacing:-.02em}
.how input{position:absolute;opacity:0;pointer-events:none}
.tabs{display:flex;flex-wrap:wrap;gap:8px;margin:22px 0 20px}
.tabs label{cursor:pointer;font-size:14px;color:var(--muted);padding:8px 16px;border:1px solid var(--line);border-radius:999px;
  transition:background .15s ease,color .15s ease}
.tabs label:hover{color:var(--ink);border-color:#d8d8dc}
.panel{display:none;grid-template-columns:40px minmax(200px,260px) 1fr;gap:12px;align-items:stretch}
.num{font-size:14px;padding-top:8px}
.shot{min-height:220px;border-radius:18px;background:var(--soft);padding:18px 16px;display:flex;flex-direction:column;justify-content:center;gap:7px;font-size:12.5px;line-height:1.35}
.text{border:1px solid var(--line);border-radius:18px;padding:clamp(20px,3vw,28px)}
.text h3{font-weight:400;font-size:21px;margin-bottom:10px}
.text p{color:var(--muted);font-size:15px;max-width:460px}
.bar{grid-column:2/4;display:flex;align-items:center;gap:14px;margin-top:8px;font-size:13px;color:var(--muted)}
.bar span{flex:0 1 300px;height:2px;background:var(--line);position:relative}
.bar span::before{content:"";position:absolute;inset:0 auto 0 0;width:var(--w);background:var(--ink)}
.bar b{color:var(--ink);font-weight:500}
#t1:checked~.panels .p1,#t2:checked~.panels .p2,#t3:checked~.panels .p3,#t4:checked~.panels .p4,#t5:checked~.panels .p5{display:grid}
#t1:checked~.tabs [for=t1],#t2:checked~.tabs [for=t2],#t3:checked~.tabs [for=t3],#t4:checked~.tabs [for=t4],#t5:checked~.tabs [for=t5]{color:#fff;background:var(--ink);border-color:var(--ink)}
#t1:focus-visible~.tabs [for=t1],#t2:focus-visible~.tabs [for=t2],#t3:focus-visible~.tabs [for=t3],#t4:focus-visible~.tabs [for=t4],#t5:focus-visible~.tabs [for=t5]{outline:2px solid var(--orange);outline-offset:3px;border-radius:4px}

/* home: your drive */
.big{padding-top:clamp(70px,11vw,130px)}
.display{font-size:clamp(46px,11vw,128px);font-weight:500;letter-spacing:-.055em;line-height:.95;margin:16px 0 22px}
.big p{color:var(--muted);max-width:400px}
.cards{display:grid;grid-template-columns:1fr 1fr minmax(260px,.85fr);gap:12px;margin-top:36px}
.box{background:var(--soft);border-radius:20px;padding:8px}
.box .title{background:#fff;border-radius:12px;padding:12px 16px}
.tree{padding:20px 18px;font-size:14.5px;line-height:2.05;color:#3a3d42;overflow-wrap:anywhere}
.tree span{color:var(--muted)}.tree .hl{color:var(--orange)}
.tree div{padding-left:22px}
.tree svg{display:inline-block;vertical-align:-3px;margin-right:8px}
.checks{list-style:none;padding:18px;display:flex;flex-direction:column;gap:12px;font-size:14.5px;color:#3a3d42}
.checks li{display:flex;gap:10px}
.checks code{background:#fff}
.checks li::before{content:"";flex:none;width:8px;height:8px;border-radius:50%;background:var(--orange);margin-top:8px}
.cta-card{background:var(--orange);color:#fff;border-radius:20px;padding:26px;display:flex;flex-direction:column;justify-content:space-between;
  gap:40px;min-height:280px;text-decoration:none;transition:transform .15s ease}
.cta-card:hover{transform:translateY(-2px)}
.cta-card h3{font-weight:400;font-size:30px;letter-spacing:-.02em;line-height:1.1}
.cta-card div{display:flex;justify-content:space-between;align-items:flex-end;gap:16px;font-size:14px}
.cta-card div span{font-size:30px;line-height:1}
.cta-card p{color:#fff;opacity:.92;max-width:260px}

/* privacy, terms */
.prose{max-width:720px;padding-top:clamp(28px,6vw,64px)}
.prose h1{font-size:clamp(36px,6vw,60px);margin:14px 0 26px}
.prose h2{font-size:22px;font-weight:500;margin:36px 0 10px;letter-spacing:-.01em}
.prose p,.prose li{color:#3a3d42}
.prose ul{padding-left:20px;display:flex;flex-direction:column;gap:8px;margin:10px 0}
.prose a{color:var(--orange)}
code{font-family:var(--mono);font-size:.88em;background:var(--soft);padding:2px 6px;border-radius:6px}

/* sign-in, import and error pages */
.center{min-height:calc(100vh - 72px);display:flex;align-items:flex-start;justify-content:center;padding:clamp(20px,7vh,80px) var(--pad) 60px}
.sheet{width:100%;max-width:560px;background:var(--soft);border-radius:26px;padding:clamp(24px,5vw,40px)}
.sheet h1{font-size:clamp(32px,6vw,44px);line-height:1.05;margin:14px 0 14px}
.sheet p{color:var(--muted)}
.sheet .btn{margin-top:26px}
.sheet .btn.block{margin-top:28px}
.label.alert{color:var(--orange)}
.btn.block{display:flex;width:100%;height:54px;font-size:14px}
.ok{display:inline-flex;align-items:center;gap:8px;font-size:14px;color:var(--ink);margin-top:4px}
.ok::before{content:"✓";width:22px;height:22px;border-radius:50%;background:var(--ink);color:#fff;display:inline-flex;align-items:center;justify-content:center;font-size:12px}
.help{margin-top:22px;border-top:1px solid var(--line);padding-top:16px;font-size:14px;color:var(--muted)}
.help summary{cursor:pointer;color:var(--ink);list-style:none}
.help summary::-webkit-details-marker{display:none}
.help summary::after{content:" +";color:var(--muted)}
.help[open] summary::after{content:" –"}
.help p{margin:10px 0}
.code{display:flex;align-items:center;justify-content:space-between;gap:10px;background:#fff;border:1px solid var(--line);
  border-radius:12px;padding:6px 6px 6px 14px;font-family:var(--mono);font-size:13.5px;color:var(--ink);overflow-wrap:anywhere}
.code button{flex:none;height:34px;padding:0 14px;border-radius:9px;border:0;background:var(--soft);font:500 12px var(--sans);
  letter-spacing:.05em;text-transform:uppercase;cursor:pointer;color:var(--ink)}
.fine{margin-top:18px;font-size:13px;color:var(--muted)}

@media (max-width:960px){
  .hero .wrap{grid-template-columns:1fr;text-align:left}
  .stage{padding-top:10px}
  .how{grid-template-columns:1fr;gap:6px}
  .cards{grid-template-columns:1fr 1fr}
  .cta-card{grid-column:1/-1;min-height:200px}
}
@media (max-width:720px){
  .links{display:none}
  .top .wrap{height:64px}
  .top .actions .ghost{display:none}
  .panel{grid-template-columns:1fr}
  .num{display:none}
  .shot{min-height:0}
  .tabs label{font-size:13.5px;padding:7px 13px}
  .bar{grid-column:1}
  .cards{grid-template-columns:1fr}
  .phone{transform:none;width:min(272px,76vw);aspect-ratio:300/560;border-radius:40px;padding:9px}
  .screen{border-radius:32px;font-size:12px}
  .msgs .opt{display:none}
  .chathead{padding-top:26px}
  .stage{padding:8px 0 0}
  .hero .wrap{gap:28px}
  .ctas .btn{flex:1 1 0;padding:0 14px}
  .top .btn.small{height:34px;padding:0 12px;font-size:11px}
  h1{margin:18px 0 16px}
  .center{min-height:calc(100vh - 64px)}
}
@media (max-width:380px){.ctas{flex-direction:column}.ctas .btn{flex:none;width:100%}.facts{font-size:13px}}
@media (prefers-reduced-motion:reduce){*{transition:none!important;scroll-behavior:auto!important}}
"""

_MARK = ('<span class="mark"><svg width="15" height="15" viewBox="0 0 14 14" aria-hidden="true">'
         '<rect x="2" y="1" width="10" height="12" rx="2" fill="none" stroke="#fff" stroke-width="1.6"/>'
         '<path d="M4.5 5h5M4.5 8h5" stroke="#fff" stroke-width="1.6" stroke-linecap="round"/></svg></span>')


_FOLDER = ('<svg width="16" height="14" viewBox="0 0 16 14" aria-hidden="true"><path d="M1 3a2 2 0 0 1 2-2h3l2 2h5a2 2 0 0 1 2 2v6a2 2 0 0 1-2 2H3'
           'a2 2 0 0 1-2-2z" fill="#ffd9cb"/></svg>')
_FILE = ('<svg width="16" height="14" viewBox="0 0 16 14" aria-hidden="true"><path d="M4 .5h5l3.5 3.5v8a1.5 1.5 0 0 1-1.5 1.5H4A1.5 1.5 0 0 1 2.5 12V2'
         'A1.5 1.5 0 0 1 4 .5z" fill="#fff" stroke="#c9cad0"/></svg>')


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
    links = ('<nav class="links" aria-label="Main"><a href="/#how">How it works</a><a href="/#privacy">Security</a>'
             '<a href="/privacy">Privacy</a><a href="/terms">Terms</a></nav>') if nav else ""
    actions = ""
    if nav and bot:
        actions = f'<div class="actions"><a class="btn primary small" href="{bot}">Open in Telegram</a></div>'
    operator = f" · {escape(settings.operator_name)}" if settings.operator_name else ""
    contact = f'<a href="mailto:{escape(settings.contact_email)}">Contact</a>' if settings.contact_email else ""
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(title)}</title>
<meta name="description" content="Forward your documents to a chat bot. DocVault files them in your own Google Drive and sends them back when you ask.">
<meta name="theme-color" content="#ffffff">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Outfit:wght@400;500&family=JetBrains+Mono:wght@500&display=swap">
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
    return HTMLResponse(layout(title, f'<article class="wrap prose">{body}</article>'), status_code=status_code)


def card_page(title: str, label: str, heading: str, body: str, *, status_code: int = 200, alert: bool = False) -> HTMLResponse:
    """Sign-in, import and error pages: one card in the middle. `heading` and `body` are trusted HTML."""
    cls = "label alert" if alert else "label"
    main = f'<div class="center"><div class="sheet"><div class="{cls}">{escape(label)}</div><h1>{heading}</h1>{body}</div></div>'
    return HTMLResponse(layout(title, main, nav=False), status_code=status_code)


def problem(heading: str, text: str, *, label: str = "Something went wrong", status_code: int = 400) -> HTMLResponse:
    """An error page with a way back to the bot. `text` is plain text."""
    bot = _bot_url()
    button = f'<a class="btn primary" href="{bot}">Open the bot</a>' if bot else ""
    return card_page("DocVault", label, escape(heading), f"<p>{escape(text)}</p>{button}",
                     status_code=status_code, alert=True)


def _tab(n: int, name: str, chat: str, text: str) -> str:
    return f"""<div class="panel p{n}"><div class="num">0{n}</div><div class="shot">{chat}</div>
<div class="text"><h3>{name}</h3><p>{text}</p></div>
<div class="bar"><span style="--w:{n * 20}%"></span><div><b>0{n}</b>/05</div></div></div>"""


_PDF = '<div class="file"><i>PDF</i><div>{}<div class="dim">{}</div></div></div>'
_STEPS = [
    ("Save a document",
     '<div class="me">' + _PDF.format("electricity-nov.pdf", "248 KB") + '</div>'
     '<div class="bot">Saved: <b>Electricity Bill</b><br><span class="dim">Folder: DocVault/Bills/Electricity</span></div>',
     "Forward it from any chat, snap a photo, or email it in. DocVault reads it, gives it a clear name like "
     "“2026-11 Electricity Bill - TSSPDCL”, and files it in a folder in your own Google Drive."),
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
     '<div class="bot">Here\'s the draft: To, Subject, Documents.<br><b>Send exactly this?</b> yes / no</div>',
     "Email a document or share it from Drive. You see the exact draft first, and nothing goes out until you "
     "reply yes."),
    ("Get reminders",
     '<div class="bot">Reminder: your <b>Car Insurance</b> expires on 3 Jan 2027 (in 7 days).</div>',
     "Passports, insurance, bills: DocVault messages you 30, 7 and 1 days before something expires or falls due."),
]


@router.get("/", include_in_schema=False)
async def home():
    bot = _bot_url()
    start = f'<a class="btn primary" href="{bot}">Open in Telegram</a>' if bot else ""
    if settings.whatsapp_display_number and settings.whatsapp_token:
        start += f'<a class="btn ghost" href="https://wa.me/{escape(settings.whatsapp_display_number)}">Open in WhatsApp</a>'
    radios = "".join(f'<input type="radio" name="how" id="t{i}"{" checked" if i == 1 else ""}>' for i in range(1, 6))
    tabs = "".join(f'<label for="t{i}">{name}</label>' for i, (name, _, _) in enumerate(_STEPS, 1))
    panels = "".join(_tab(i, name, chat, text) for i, (name, chat, text) in enumerate(_STEPS, 1))
    cta = (f'<a class="cta-card" href="{bot}"><h3>Start on<br>Telegram</h3><div><p>Free, with no app to install. '
           f'Connect Google Drive in one tap and forward your first document.</p><span>↳</span></div></a>') if bot else ""
    main = f"""
<section class="hero"><div class="wrap">
  <div>
    <span class="pill"><i></i>Your documents, in your own Google Drive</span>
    <h1>Every document you own, one message away</h1>
    <p class="lead">Forward bills, IDs and tickets to a chat bot. They're filed in your Google Drive and sent back the moment you ask.</p>
    <div class="ctas">{start}<a class="btn ghost" href="#how">How it works</a></div>
    <div class="facts"><span>Free</span><span>No app to install</span><span>Files stay in your Drive</span></div>
  </div>
  <div class="stage" aria-hidden="true"><div class="phone"><div class="screen">
    <div class="chathead"><span class="avatar">D</span><div><b>DocVault</b><small>bot</small></div></div>
    <div class="msgs">
      <div class="me">{_PDF.format("electricity-nov.pdf", "248 KB")}</div>
      <div class="bot">Saved: <b>Electricity Bill</b><br><span class="dim">Folder: DocVault/Bills/Electricity</span></div>
      <div class="me">when is it due and how much?</div>
      <div class="bot">Due <b>20 Dec 2026</b>, amount <b>₹1,240</b>. Here's the bill.</div>
      <div class="bot">{_PDF.format("Electricity Bill.pdf", "from your Drive")}</div>
      <div class="me opt">send my passport too</div>
      <div class="bot opt">{_PDF.format("Passport.pdf", "0.9 s")}</div>
      <div class="bot">Reminder: your <b>Car Insurance</b> expires in 7 days.</div>
    </div>
  </div></div></div>
</div></section>

<section id="how" class="wrap how">
  <div class="label" style="padding-top:10px">How it works</div>
  <div>
    <div class="h2">I want to:</div>
    {radios}
    <div class="tabs" role="tablist">{tabs}</div>
    <div class="panels">{panels}</div>
  </div>
</section>

<section id="privacy" class="wrap big">
  <div class="label">Your data</div>
  <div class="display">Your Drive. Your&nbsp;files.</div>
  <p>DocVault only sees what you send it. Files live in your Google Drive, not on our servers, and one command deletes everything we keep.</p>
  <div class="cards">
    <div class="box"><div class="title">Filed for you</div><div class="tree">
      {_FOLDER}DocVault<div>{_FOLDER}Bills <span>/ Electricity</span><br>{_FOLDER}IDs<br>{_FOLDER}Travel <span>/ 2026</span><br>
      {_FILE}<span class="hl">2026-11 Electricity Bill - TSSPDCL.pdf</span><br>{_FILE}Passport.pdf</div></div></div>
    <div class="box"><div class="title">Private by design</div><ul class="checks">
      <li>Opens only the files it saved, never the rest of your Drive</li>
      <li>Aadhaar, PAN and card numbers masked to the last 4 digits</li>
      <li>Nothing is shared without your “yes”</li>
      <li><span><code>/deleteaccount</code> removes everything we stored</span></li></ul></div>
    {cta}
  </div>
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
<p>Send <code>/deleteaccount</code> to the bot. This deletes everything DocVault stored about you and revokes its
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
