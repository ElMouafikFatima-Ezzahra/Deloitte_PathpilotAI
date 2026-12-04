from html import escape

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app.config import ROOT

app = FastAPI(title="PathPilot AI · Campaign test site")
static = ROOT / "frontend" / "public" / "assets"
app.mount("/assets", StaticFiles(directory=static, check_dir=False), name="assets")

CAMPAIGNS = {
    "summer-preview": ("Summer Offer", "Get more from your next customer journey.", "mobile"),
    "growth-summit": ("Growth Summit", "A working session for customer journey teams.", "service"),
    "partner-series": ("Partner Series", "A practical series for better digital experiences.", "control"),
}


class Registration(BaseModel):
    campaign: str
    name: str
    email: str


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.get("/", response_class=HTMLResponse)
@app.get("/campaign/{campaign}", response_class=HTMLResponse)
async def landing(campaign: str = "summer-preview"):
    if campaign == "winter-rewards":
        return (ROOT / "demo_website" / "winter.html").read_text(encoding="utf-8")
    if campaign not in CAMPAIGNS:
        raise HTTPException(404, "Campaign not found")
    title, tagline, scenario = CAMPAIGNS[campaign]
    script = """
      const form = document.querySelector('form');
      form.addEventListener('submit', (event) => {
        event.preventDefault();
        const values = new FormData(form);
        __CONTROLLED_BEHAVIOR__
        void completeRegistration(values);
      });
      async function completeRegistration(values) {
        const response = await fetch('/registration', {
          method: 'POST', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({campaign: form.dataset.campaign, name: values.get('name'), email: values.get('email')})
        });
        if (response.ok) {
          form.hidden = true;
          document.querySelector('#confirmation').hidden = false;
        } else {
          document.querySelector('#error').textContent = 'Registration is temporarily unavailable. Please try again.';
        }
      }
    """
    controlled_behavior = """
        if (/iPhone/.test(navigator.userAgent) && /AppleWebKit/.test(navigator.userAgent)) {
          throw new Error('Registration validation could not initialize on this device.');
        }
    """ if scenario == "mobile" else ""
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<link rel="stylesheet" href="/assets/theme.css"><link rel="icon" href="/assets/brand/icon.png">
<title>{escape(title)} | PathPilot AI</title>
<style>
body{{margin:0;background:var(--surface-muted);color:var(--ink);font-family:var(--font)}}
header{{padding:1.35rem max(5vw,1rem);background:var(--nav);color:var(--white);display:flex;
justify-content:space-between;align-items:center;gap:1rem}}
.brand{{font-weight:800;font-size:1.2rem}} .brand img{{width:13rem;vertical-align:middle}}
.tag{{font-size:.82rem;color:var(--nav-muted)}} main{{max-width:70rem;margin:auto;padding:4rem 5vw}}
.hero{{display:grid;grid-template-columns:1.3fr 1fr;gap:3rem;align-items:start}}
.copy{{background:var(--forest);color:var(--white);padding:clamp(1.5rem,5vw,5rem) 2rem;border-radius:1rem}}
.copy small{{color:var(--lime);font-weight:700}} h1{{font-size:clamp(2.3rem,5vw,4.5rem);letter-spacing:-.06em;
line-height:1;margin:1rem 0}} p{{line-height:1.6}} form,.confirmation{{background:var(--white);
border:1px solid var(--line);border-radius:1rem;padding:1.65rem}} label{{display:block;
font-size:.88rem;font-weight:600;margin:1rem 0 .35rem}} input{{box-sizing:border-box;width:100%;
padding:.75rem;border:1px solid var(--line-strong);border-radius:.4rem;font:inherit}}
button{{margin-top:1.25rem;width:100%;border:0;border-radius:.4rem;padding:.85rem;font:inherit;
font-weight:750;color:var(--ink);background:var(--lime);cursor:pointer}} #error{{color:var(--danger)}}
@media(max-width:720px){{main{{padding-top:1.5rem}} .hero{{grid-template-columns:1fr;gap:1rem}}}}
</style></head>
<body><header><div class="brand"><img src="/assets/brand/logo-dark.png" alt="PathPilot AI" onerror="this.replaceWith(document.createTextNode('PathPilot AI'))"></div>
<span class="tag">Campaign test site</span></header>
<main><div class="hero"><section class="copy"><small>PATHPILOT CAMPAIGNS</small><h1>{escape(title)}</h1>
<p>{escape(tagline)}</p><p>Register for access and receive confirmation as soon as you submit the form.</p></section>
<div><form data-campaign="{escape(campaign)}"><h2>Register your interest</h2>
<p>Use synthetic details for this demonstration.</p>
<label for="name">Full name</label><input id="name" name="name" required autocomplete="name">
<label for="email">Work email</label><input id="email" name="email" required type="email" autocomplete="email">
<button type="submit">Register</button><p id="error" role="alert"></p></form>
<div class="confirmation" id="confirmation" hidden><h2>Registration confirmed</h2><p>Thank you for registering.</p></div>
</div></div></main><script>{script.replace("__CONTROLLED_BEHAVIOR__", controlled_behavior)}</script></body></html>"""


@app.post("/registration")
async def submit(registration: Registration):
    campaign = CAMPAIGNS.get(registration.campaign)
    if not campaign:
        raise HTTPException(404, "Campaign not found")
    if campaign[2] == "service":
        return JSONResponse({"error": "Registration service unavailable"}, status_code=500)
    return {"registered": True}


class Checkout(BaseModel):
    promo: str = ""
    loyalty: bool = False


@app.post("/checkout")
async def checkout(order: Checkout):
    if order.promo.strip().upper() == "WINTER20" and order.loyalty:
        return JSONResponse({
            "error": "CHECKOUT_VALIDATION_FAILED",
            "code": "DISCOUNT_COMBINATION_VALIDATION_ERROR",
            "message": "Combined promotional discount and loyalty redemption could not be validated",
        }, status_code=422)
    return {"confirmed": True, "order": "DEMO-WINTER", "synthetic": True}
