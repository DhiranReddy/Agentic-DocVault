"""The web pages: public home, privacy and terms (Google's brand verification needs all three), plus the
sign-in, import and error pages. Every page sits in one white frame on a mint backdrop; phones to wide screens."""
from html import escape
from pathlib import Path
from urllib.parse import urlparse

from fastapi import APIRouter
from fastapi.responses import FileResponse, HTMLResponse

from app.core.config import settings

router = APIRouter()

CSS = """
:root{--mint:#a9eecf;--mint-2:#d4f7e6;--ink:#10201a;--muted:#4f6259;--line:rgba(16,32,26,.09);--green:#0f8a4e;
  --deep:#064a2b;--glow:#2fe38f;--red:#c8372b;--sans:"Instrument Sans",system-ui,-apple-system,"Segoe UI",sans-serif;
  --mono:ui-monospace,SFMono-Regular,Menlo,monospace;--gap:clamp(10px,3.2vw,48px);--pad:clamp(20px,5vw,72px);--r:28px}
*{box-sizing:border-box;margin:0;padding:0}
html{scroll-behavior:smooth;-webkit-text-size-adjust:100%}
body{min-height:100vh;color:var(--ink);font-family:var(--sans);font-size:17px;line-height:1.55;-webkit-font-smoothing:antialiased;
  background:radial-gradient(60% 50% at 12% 18%,rgba(255,255,255,.75),transparent 70%),
    radial-gradient(50% 45% at 88% 85%,rgba(255,255,255,.6),transparent 70%),
    linear-gradient(160deg,#bdf3da 0%,var(--mint) 45%,#9be9c4 100%) fixed;padding:var(--gap)}
a{color:inherit}
img,svg{display:block;max-width:100%}
.btn{display:inline-flex;align-items:center;justify-content:center;gap:12px;height:54px;padding:0 26px;border-radius:10px;
  font:500 17px/1 var(--sans);text-decoration:none;white-space:nowrap;border:1px solid transparent;cursor:pointer;
  transition:background .15s ease,transform .15s ease}
.btn.primary{background:var(--ink);color:#fff}
.btn.primary:hover{background:#1f3a2e}
.btn.ghost{border-color:rgba(16,32,26,.22);color:var(--ink);background:rgba(255,255,255,.5)}
.btn.ghost:hover{background:#fff}
.btn.small{height:44px;padding:0 20px;font-size:16px;border-radius:8px}
.btn svg{flex:none;transition:transform .15s ease}.btn:hover svg.arrow{transform:translateX(3px)}
:focus-visible{outline:2.5px solid var(--green);outline-offset:3px;border-radius:8px}

/* the white frame every page sits in */
.frame{position:relative;border-radius:var(--r);border:2px solid rgba(255,255,255,.95);overflow:hidden;
  background:radial-gradient(38% 55% at 0% 62%,rgba(150,234,192,.75),transparent 70%),
    radial-gradient(45% 40% at 20% 100%,rgba(160,236,198,.7),transparent 70%),
    radial-gradient(40% 45% at 100% 95%,rgba(150,234,192,.6),transparent 70%),
    radial-gradient(70% 60% at 45% 20%,#fff 0%,rgba(255,255,255,.96) 55%,rgba(240,253,246,.94) 100%);
  box-shadow:0 30px 70px -50px rgba(6,74,43,.35)}
.top{display:grid;grid-template-columns:1fr auto 1fr;align-items:center;gap:16px;height:clamp(76px,8vw,124px);margin:0 var(--pad);
  border-bottom:1px solid var(--line)}
.brand{font-weight:700;font-size:clamp(19px,1.5vw,24px);letter-spacing:-.02em;text-decoration:none;justify-self:start}
.links{display:flex;gap:clamp(28px,3vw,52px);font-size:clamp(16px,1.2vw,19px)}
.links a{text-decoration:none;color:#2c3a33}.links a:hover{color:var(--ink)}
.links a:first-child{font-weight:600;color:var(--ink)}
.top .btn{justify-self:end}
footer{display:flex;flex-wrap:wrap;gap:12px 28px;justify-content:space-between;align-items:center;padding:28px var(--pad) 12px;
  font-size:15px;color:var(--deep)}
footer nav{display:flex;flex-wrap:wrap;gap:8px 24px}
footer a{text-decoration:none}footer a:hover{text-decoration:underline}

/* home: hero, after the reference: copy low on the left, the 3D object large on the right */
.hero{position:relative;display:flex;align-items:flex-end;padding:0 var(--pad) clamp(48px,9vh,130px);
  min-height:clamp(560px,calc(100svh - 2 * var(--gap) - clamp(76px,8vw,124px)),1000px)}
.hero-copy{position:relative;z-index:1;max-width:min(620px,48%)}
h1{font-weight:500;font-size:clamp(40px,4.4vw,76px);line-height:1.08;letter-spacing:-.03em}
.lead{font-size:clamp(16px,1.25vw,20px);color:#24302a;max-width:30em;margin-top:clamp(14px,1.6vw,24px)}
.ctas{display:flex;flex-wrap:wrap;gap:12px;margin-top:clamp(24px,3vw,44px)}
.hero .btn.primary{height:clamp(52px,4vw,62px);padding:0 clamp(26px,2.2vw,36px);border-radius:8px;font-size:clamp(16px,1.25vw,20px);gap:18px}
.object{position:absolute;right:clamp(0px,3vw,60px);top:50%;width:min(46%,680px);height:auto;transform:translateY(-50%);
  filter:drop-shadow(0 40px 50px rgba(6,74,43,.22))}
.object img{width:100%;height:auto}

/* home: sections below the frame */
.card{margin-top:var(--gap);border-radius:var(--r);border:1.5px solid rgba(255,255,255,.9);background:rgba(255,255,255,.72);
  backdrop-filter:blur(14px);padding:clamp(28px,5vw,72px) var(--pad)}
section{scroll-margin-top:var(--gap)}
.h2{font-size:clamp(32px,4.2vw,56px);font-weight:500;letter-spacing:-.035em;line-height:1.02}
.sub{color:var(--muted);margin-top:14px;max-width:32em}
.how input{position:absolute;opacity:0;pointer-events:none}
.tabs{display:flex;gap:6px;margin:36px 0 20px;padding:5px;width:fit-content;max-width:100%;overflow-x:auto;scrollbar-width:none;
  border-radius:12px;background:rgba(16,32,26,.06)}
.tabs::-webkit-scrollbar{display:none}
.tabs label{flex:none;cursor:pointer;font-size:16px;font-weight:500;color:var(--muted);padding:10px 18px;border-radius:8px;
  transition:background .15s ease,color .15s ease}
.tabs label:hover{color:var(--ink)}
.panel{display:none;grid-template-columns:minmax(0,1fr) minmax(0,1.1fr);gap:clamp(24px,5vw,72px);align-items:center}
.shot{display:flex;flex-direction:column;gap:8px;border-radius:20px;padding:clamp(20px,3vw,32px);min-height:220px;justify-content:center;
  background:linear-gradient(150deg,#e9fcf2,#c7f4dd)}
.text h3{font-weight:500;font-size:clamp(26px,2.8vw,34px);letter-spacing:-.03em;line-height:1.08;margin-bottom:14px}
.text p{color:var(--muted);max-width:28em}
#t1:checked~.panels .p1,#t2:checked~.panels .p2,#t3:checked~.panels .p3,#t4:checked~.panels .p4,#t5:checked~.panels .p5{display:grid}
#t1:checked~.tabs [for=t1],#t2:checked~.tabs [for=t2],#t3:checked~.tabs [for=t3],#t4:checked~.tabs [for=t4],#t5:checked~.tabs [for=t5]{color:#fff;background:var(--ink)}
#t1:focus-visible~.tabs [for=t1],#t2:focus-visible~.tabs [for=t2],#t3:focus-visible~.tabs [for=t3],#t4:focus-visible~.tabs [for=t4],#t5:focus-visible~.tabs [for=t5]{outline:2.5px solid var(--green);outline-offset:2px}
.me,.bot{width:fit-content;max-width:100%;padding:10px 14px;border-radius:16px;font-size:15px;line-height:1.38}
.me{align-self:flex-end;background:var(--ink);color:#fff;border-bottom-right-radius:5px}
.bot{background:#fff;border-bottom-left-radius:5px;box-shadow:0 10px 24px -16px rgba(6,74,43,.5)}
.bot b,.me b{font-weight:600}
.file{display:flex;gap:10px;align-items:center}
.file i{flex:none;width:26px;height:32px;border-radius:4px 9px 4px 4px;background:#d9f7e8;font-style:normal;font-size:8px;font-weight:700;
  color:var(--deep);display:flex;align-items:flex-end;justify-content:center;padding-bottom:4px}
.me .file i{background:rgba(255,255,255,.16);color:#fff}
.dim{opacity:.7;font-size:13px}
.intro{display:grid;grid-template-columns:minmax(0,1.2fr) minmax(0,.8fr);gap:20px 56px;align-items:end}
.intro p{color:var(--muted);max-width:26em}
.cols{display:grid;grid-template-columns:minmax(0,1.15fr) minmax(0,.85fr);gap:16px;margin-top:clamp(32px,5vw,56px)}
.box{background:#fff;border-radius:20px;padding:clamp(20px,3vw,30px);box-shadow:0 20px 40px -34px rgba(6,74,43,.5)}
.box h3{font-size:15px;font-weight:500;color:var(--muted);margin-bottom:12px}
.files{list-style:none;font-size:15.5px}
.files li{display:grid;grid-template-columns:22px minmax(0,1fr) auto;gap:12px;align-items:center;padding:11px 8px;border-top:1px solid var(--line)}
.files li span{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.files li em{font-style:normal;font-size:13px;color:var(--muted)}
.files .new{background:#e3faef;border-radius:10px;border-top-color:transparent}
.files .new+li{border-top-color:transparent}
.files .in{padding-left:28px}
.checks{list-style:none;display:flex;flex-direction:column;gap:14px;font-size:16px}
.checks li{display:grid;grid-template-columns:22px 1fr;gap:12px}
.checks li::before{content:"✓";width:22px;height:22px;margin-top:1px;border-radius:50%;background:var(--green);color:#fff;
  font-size:12px;font-weight:700;display:flex;align-items:center;justify-content:center}
.band{margin-top:var(--gap);border-radius:var(--r);background:var(--ink);color:#fff;padding:clamp(32px,5vw,64px) var(--pad);
  display:flex;flex-wrap:wrap;gap:24px 40px;align-items:center;justify-content:space-between;
  background:radial-gradient(60% 120% at 100% 100%,rgba(47,227,143,.28),transparent 60%),var(--ink)}
.band h3{font-size:clamp(30px,3.8vw,48px);font-weight:500;letter-spacing:-.035em;line-height:1.05}
.band p{color:rgba(255,255,255,.7);margin-top:10px;max-width:30em}
.band .btn{background:#c9fbe2;color:var(--ink)}.band .btn:hover{background:#fff}

/* privacy, terms */
.prose{max-width:760px;padding:clamp(28px,5vw,64px) var(--pad) clamp(40px,6vw,80px)}
.prose h1{font-size:clamp(40px,5.4vw,64px);margin-bottom:26px}
.prose h2{font-size:24px;font-weight:600;margin:40px 0 10px;letter-spacing:-.02em}
.prose p,.prose li{color:#2f4239;max-width:36em}
.prose ul{padding-left:20px;display:flex;flex-direction:column;gap:10px;margin:12px 0}
.prose li::marker{color:var(--green)}
.prose a{color:var(--green);text-underline-offset:3px}
code{font-family:var(--mono);font-size:.86em;background:rgba(16,32,26,.07);padding:2px 6px;border-radius:6px}

/* sign-in, import and error pages */
.center{display:flex;justify-content:center;padding:clamp(36px,9vh,110px) var(--pad) clamp(48px,10vh,120px)}
.sheet{width:100%;max-width:560px}
.status{display:inline-flex;align-items:center;gap:8px;height:32px;padding:0 14px;border-radius:999px;font-size:14px;font-weight:500;
  background:#d6f8e7;color:var(--deep)}
.status::before{content:"";width:8px;height:8px;border-radius:50%;background:var(--green);box-shadow:0 0 0 4px rgba(15,138,78,.18)}
.status.alert{background:#fde3df;color:#8a2219}.status.alert::before{background:var(--red);box-shadow:0 0 0 4px rgba(200,55,43,.18)}
.sheet h1{font-size:clamp(36px,5.4vw,56px);line-height:1.02;margin:22px 0 14px}
.sheet p{color:var(--muted)}
.sheet .btn{margin-top:28px}
.btn.block{display:flex;width:100%;height:58px;font-size:18px}
.ok{display:inline-flex;align-items:center;gap:10px;font-weight:500;margin-top:4px}
.ok::before{content:"✓";width:24px;height:24px;border-radius:50%;background:var(--green);color:#fff;display:inline-flex;align-items:center;justify-content:center;font-size:13px}
.help{margin-top:26px;border-top:1px solid var(--line);padding-top:16px;font-size:15px;color:var(--muted)}
.help summary{cursor:pointer;color:var(--ink);font-weight:500;list-style:none}
.help summary::-webkit-details-marker{display:none}
.help summary::after{content:" +";color:var(--muted)}
.help[open] summary::after{content:" –"}
.help p{margin:10px 0}
.code{display:flex;align-items:center;justify-content:space-between;gap:10px;background:#fff;border:1px solid var(--line);
  border-radius:12px;padding:6px 6px 6px 14px;font-family:var(--mono);font-size:14px;color:var(--ink);overflow-wrap:anywhere}
.code button{flex:none;height:36px;padding:0 16px;border-radius:8px;border:0;background:var(--ink);color:#fff;font:500 14px var(--sans);cursor:pointer}

@media (max-width:960px){
  .links{gap:24px;font-size:16px}
  .hero{flex-direction:column;align-items:stretch;min-height:0;padding-top:24px}
  .object{position:static;transform:none;width:min(440px,82%);margin:0 auto 24px}
  .hero-copy{max-width:none}
  .panel,.intro,.cols{grid-template-columns:1fr}
}
@media (max-width:720px){
  :root{--r:22px}
  .links{display:none}
  .top{grid-template-columns:1fr auto;height:72px}
  .btn{height:52px}
  .ctas .btn{flex:1 1 0;padding:0 16px}
  .top .btn.small{height:40px;padding:0 14px;font-size:15px}
  .tabs label{padding:9px 14px;font-size:15px}
  .files li em{display:none}
  .band .btn{width:100%}
}
@media (max-width:400px){.ctas{flex-direction:column}.ctas .btn{flex:none;width:100%}}
@media (max-width:360px){.top .btn{display:none}}  /* the hero's button is right below */

/* motion: one load sequence, a floating object, reveals on scroll, chat messages that arrive */
@keyframes up{from{translate:0 105%}}
@keyframes rise{from{opacity:0;translate:0 22px;filter:blur(6px)}}
@keyframes drop{from{opacity:0;translate:0 -14px}}
@keyframes object-in{from{opacity:0;scale:.82;rotate:-28deg;filter:blur(8px)}}
@keyframes float{50%{translate:0 -16px}}
@keyframes pop{from{opacity:0;scale:.85;translate:0 10px}}
@keyframes fade{from{opacity:0;translate:0 12px}}
@keyframes drift{to{transform:translate3d(6vw,4vh,0) scale(1.15)}}
@keyframes ping{75%,to{scale:2.6;opacity:0}}
@keyframes shine{from{translate:-120% 0}to{translate:220% 0}}
body::before{content:"";position:fixed;inset:-20vh -20vw;z-index:-1;pointer-events:none;
  background:radial-gradient(30% 35% at 25% 30%,rgba(255,255,255,.55),transparent 70%),
    radial-gradient(28% 32% at 75% 70%,rgba(120,228,175,.45),transparent 70%);
  animation:drift 18s ease-in-out infinite alternate}
.top{animation:drop .8s cubic-bezier(.2,.8,.2,1) both}
.line{display:block;overflow:hidden;padding-bottom:.06em;margin-bottom:-.06em}
.line>span{display:block;animation:up 1s cubic-bezier(.2,.85,.2,1) both}
.line+.line>span{animation-delay:.12s}
.lead{animation:rise .9s cubic-bezier(.2,.8,.2,1) .35s both}
.ctas{animation:rise .9s cubic-bezier(.2,.8,.2,1) .5s both}
.object img{animation:object-in 1.6s cubic-bezier(.16,.84,.24,1) .1s both,float 7s ease-in-out 1.7s infinite}
.btn.primary{position:relative;overflow:hidden;isolation:isolate}
.btn.primary::after{content:"";position:absolute;inset:0;z-index:-1;width:45%;
  background:linear-gradient(100deg,transparent,rgba(255,255,255,.22),transparent);translate:-120% 0}
.btn.primary:hover::after{animation:shine .8s ease}
.links a{background:linear-gradient(currentColor,currentColor) 0 100%/0 1.5px no-repeat;padding-bottom:3px;transition:background-size .3s ease,color .2s}
.links a:hover{background-size:100% 1.5px}
.panel{animation:fade .5s ease both}
.shot>*{animation:pop .45s cubic-bezier(.2,.9,.3,1.25) both}
.shot>:nth-child(2){animation-delay:.45s}
.text{animation:fade .6s ease .1s both}
.live{position:relative;display:inline-flex;align-items:center;gap:7px}
.live::before{content:"";width:7px;height:7px;border-radius:50%;background:var(--green);box-shadow:0 0 0 0 var(--green)}
.live::after{content:"";position:absolute;left:0;top:50%;margin-top:-3.5px;width:7px;height:7px;border-radius:50%;background:var(--green);animation:ping 1.8s cubic-bezier(0,0,.2,1) infinite}
.files li{transition:background .2s}.files li:hover{background:#f1fbf6}
.box,.band{transition:translate .3s ease,box-shadow .3s ease}
.box:hover{translate:0 -4px;box-shadow:0 30px 50px -34px rgba(6,74,43,.55)}
@supports (animation-timeline:view()){
  @keyframes reveal{from{opacity:0;translate:0 70px;scale:.97}}
  @keyframes turn{to{rotate:40deg}}
  .card,.band,.cols>.box{animation:reveal linear both;animation-timeline:view();animation-range:entry 0% cover 28%}
  .object{animation:turn linear both;animation-timeline:scroll(root);animation-range:0 100vh}
}
@media (prefers-reduced-motion:reduce){*,*::before,*::after{transition:none!important;animation:none!important;scroll-behavior:auto!important}}
"""

_FOLDER = ('<svg width="20" height="16" viewBox="0 0 20 16" aria-hidden="true"><path d="M1 3a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8'
           'a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2z" fill="#0f8a4e" opacity=".3"/></svg>')
_FILE = ('<svg width="16" height="18" viewBox="0 0 16 18" aria-hidden="true"><path d="M3 .75h6.5L14.25 5.5v10A1.75 1.75 0 0 1 12.5 17.25h-9'
         'A1.75 1.75 0 0 1 1.75 15.5v-13A1.75 1.75 0 0 1 3.5.75z" fill="#fff" stroke="#10201a" stroke-width="1.5"/></svg>')
_ARROW = ('<svg class="arrow" width="22" height="14" viewBox="0 0 22 14" aria-hidden="true"><path d="M1 7h19m-6-6 6 6-6 6" fill="none" '
          'stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>')


def _bot_url() -> str:
    return f"https://t.me/{escape(settings.telegram_bot_username)}" if settings.telegram_bot_username else ""


def _runs() -> str:
    return f"{escape(settings.operator_name)} runs this DocVault service. " if settings.operator_name else ""


def _contact() -> str:
    if not settings.contact_email:
        return "the operator of this service"
    mail = escape(settings.contact_email)
    return f'<a href="mailto:{mail}">{mail}</a>'


def layout(title: str, main: str, *, nav: bool = True, after: str = "") -> str:
    """A complete page in the DocVault style: `main` sits in the white frame with the header, `after` below it.
    Both are trusted HTML; escape anything user-supplied."""
    bot = _bot_url()
    links = ('<nav class="links" aria-label="Main"><a href="/#how">How it works</a><a href="/#privacy">Your data</a>'
             '<a href="/privacy">Privacy</a></nav>') if nav else "<span></span>"
    actions = f'<a class="btn primary small" href="{bot}">Open Telegram</a>' if nav and bot else ""
    operator = f", run by {escape(settings.operator_name)}" if settings.operator_name else ""
    contact = f'<a href="mailto:{escape(settings.contact_email)}">Contact</a>' if settings.contact_email else ""
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(title)}</title>
<meta name="description" content="Forward your documents to a chat bot. DocVault files them in your own Google Drive and sends them back when you ask.">
<meta name="theme-color" content="#a9eecf">
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Crect width='32' height='32' rx='8' fill='%2310201a'/%3E%3Cpath d='M8 12a2 2 0 0 1 2-2h4l2 2h6a2 2 0 0 1 2 2v6a2 2 0 0 1-2 2H10a2 2 0 0 1-2-2z' fill='none' stroke='%232fe38f' stroke-width='2.4' stroke-linejoin='round'/%3E%3C/svg%3E">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Instrument+Sans:wght@400..700&display=swap">
<style>{CSS}</style>
</head>
<body>
<div class="frame">
<header class="top"><a class="brand" href="/">DocVault</a>{links}{actions}</header>
<main>{main}</main>
</div>
{after}
<footer><span>© DocVault{operator}</span>
<nav aria-label="Footer"><a href="/">Home</a><a href="/privacy">Privacy policy</a><a href="/terms">Terms of service</a>{contact}</nav></footer>
</body>
</html>"""


def _page(title: str, body: str, status_code: int = 200) -> HTMLResponse:
    """Privacy and terms: long-form text."""
    return HTMLResponse(layout(title, f'<article class="prose">{body}</article>'), status_code=status_code)


def card_page(title: str, label: str, heading: str, body: str, *, status_code: int = 200, alert: bool = False) -> HTMLResponse:
    """Sign-in, import and error pages: a status badge, a heading and a next step. `heading` and `body` are trusted HTML."""
    cls = "status alert" if alert else "status"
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


@router.get("/static/hero.webp", include_in_schema=False)
async def hero_image():
    # a pre-rendered 3D image (see the hero); a week of caching, rename the file when it changes
    return FileResponse(Path(__file__).parent / "static" / "hero.webp", media_type="image/webp",
                        headers={"Cache-Control": "public, max-age=604800"})


@router.get("/", include_in_schema=False)
async def home():
    bot = _bot_url()
    start = f'<a class="btn primary" href="{bot}">Open in Telegram{_ARROW}</a>' if bot else ""
    if settings.whatsapp_display_number and settings.whatsapp_token:
        start += f'<a class="btn ghost" href="https://wa.me/{escape(settings.whatsapp_display_number)}">Open in WhatsApp</a>'
    radios = "".join(f'<input type="radio" name="how" id="t{i}" aria-label="{name}"{" checked" if i == 1 else ""}>'
                     for i, (name, _, _) in enumerate(_STEPS, 1))
    tabs = "".join(f'<label for="t{i}">{name}</label>' for i, (name, _, _) in enumerate(_STEPS, 1))
    panels = "".join(_tab(i, name, chat, text) for i, (name, chat, text) in enumerate(_STEPS, 1))
    band = (f'<div class="band"><div><h3>Forward your first document</h3><p>Free, with no app to install. '
            f'Connect Google Drive in one tap, then send the bot a bill, an ID or a ticket.</p></div>'
            f'<a class="btn" href="{bot}">Start on Telegram{_ARROW}</a></div>') if bot else ""
    hero = f"""
<section class="hero">
  <div class="object"><img src="/static/hero.webp" width="1100" height="1086" alt="" fetchpriority="high"></div>
  <div class="hero-copy">
    <h1><span class="line"><span>Your Documents,</span></span><span class="line"><span>One Message Away</span></span></h1>
    <p class="lead">Forward bills, IDs and tickets to a chat bot. Filed in your own Google Drive, sent back the moment you ask.</p>
    <div class="ctas">{start}</div>
  </div>
</section>"""
    after = f"""
<section id="how" class="card how">
  <h2 class="h2">Send it once. Ask for it any time.</h2>
  <p class="sub">Everything happens in the chat you already use. Pick what you want to do:</p>
  {radios}
  <div class="tabs" role="tablist">{tabs}</div>
  <div class="panels">{panels}</div>
</section>

<section id="privacy" class="card">
  <div class="intro">
    <h2 class="h2">Your Drive. Your files.</h2>
    <p>DocVault only sees what you send it. Files live in your Google Drive, not on our servers, and one command deletes everything we keep.</p>
  </div>
  <div class="cols">
    <div class="box"><h3>Google Drive › DocVault</h3><ul class="files">
      <li>{_FOLDER}<span>Bills</span><em>12 files</em></li>
      <li class="in">{_FOLDER}<span>Electricity</span><em>5 files</em></li>
      <li class="new in">{_FILE}<span>2026-11 Electricity Bill - TSSPDCL.pdf</span><em class="live">just now</em></li>
      <li>{_FOLDER}<span>IDs</span><em>4 files</em></li>
      <li>{_FOLDER}<span>Travel</span><em>9 files</em></li>
      <li>{_FILE}<span>Passport.pdf</span><em>Mar 2026</em></li></ul></div>
    <div class="box"><h3>Private by design</h3><ul class="checks">
      <li>Opens only the files it saved or you picked, never the rest of your Drive</li>
      <li>Aadhaar, PAN, passport and card numbers are masked to the last 4 digits in what we store</li>
      <li>Nothing is shared or emailed without your “yes”</li>
      <li><span><code>/deleteaccount</code> removes everything we stored</span></li></ul></div>
  </div>
</section>
{band}"""
    return HTMLResponse(layout("DocVault: your documents, one message away", hero, after=after))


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
