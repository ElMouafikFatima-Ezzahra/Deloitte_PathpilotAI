"""Authenticated browser launch from a native Salesforce Campaign button."""
import hashlib
import hmac
import time
from uuid import UUID

from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel

from app.contracts import SalesforceId
from app.salesforce import ANOMALY_OBJECT, LiveSalesforceProvider
from app.salesforce_rest import SalesforceUnavailable, canonical_id

COOKIE = "pathpilot_launch"


def install_manual_launch(app, settings):
    secret = settings.approval_token.get_secret_value()

    def signature(value):
        return hmac.new(secret.encode(), value.encode(), hashlib.sha256).hexdigest()

    def authenticated(request):
        value = request.cookies.get(COOKIE, "")
        expires, _, digest = value.partition(".")
        return bool(secret and expires.isdigit() and time.time() < int(expires)
                    and hmac.compare_digest(signature(expires), digest))

    def same_origin(request):
        if request.headers.get("origin") != settings.pathpilot_url.rstrip("/"):
            raise HTTPException(403, "Open this page from the configured PathPilot origin.")

    class Login(BaseModel):
        token: str

    class Launch(BaseModel):
        campaign_id: SalesforceId
        request_id: UUID

    @app.post("/api/v1/launch/session")
    async def login(body: Login, request: Request):
        same_origin(request)
        if not secret or not hmac.compare_digest(body.token.encode(), secret.encode()):
            raise HTTPException(401, "Invalid reviewer token")
        expires = str(int(time.time()) + 8 * 3600)
        response = JSONResponse({"authenticated": True})
        response.set_cookie(COOKIE, expires + "." + signature(expires), max_age=8 * 3600,
                            httponly=True, secure=settings.pathpilot_url.startswith("https:"),
                            samesite="lax")
        return response

    @app.post("/api/v1/launch")
    async def launch(body: Launch, request: Request):
        same_origin(request)
        if not authenticated(request):
            raise HTTPException(401, "Sign in with your reviewer token first.")
        provider = app.state.salesforce
        if not isinstance(provider, LiveSalesforceProvider):
            raise HTTPException(409, "Live Salesforce is required.")
        campaign = canonical_id(body.campaign_id)
        if campaign not in {canonical_id(key) for key in settings.salesforce_campaign_mappings}:
            raise HTTPException(403, "This campaign has no authorized investigation mapping.")
        event_id = f"manual:{campaign}:{body.request_id}"
        existing = app.state.store.source_id(event_id)
        if existing:
            return {"investigation_id": existing, "duplicate": True}
        try:
            await provider.read_campaign(body.campaign_id)
            rows = await provider.rest.query(
                f"SELECT Id FROM {ANOMALY_OBJECT} WHERE Campaign__c = '{body.campaign_id}' "
                "AND Status__c = 'Detected' ORDER BY Detected_At__c DESC, Id DESC LIMIT 1"
            )
            if not rows:
                raise HTTPException(409, "No detected Salesforce anomaly is available for this campaign.")
            event = await provider.normalize(await provider.anomaly(rows[0]["Id"]), "manual")
            event = event.model_copy(update={
                "event_id": event_id, "correlation_id": str(body.request_id),
            })
            return app.state.enqueue(event)
        except SalesforceUnavailable as error:
            raise HTTPException(503, str(error)) from None

    @app.get("/launch", response_class=HTMLResponse)
    async def launch_page(campaign_id: SalesforceId, request: Request):
        signed_in = authenticated(request)
        return """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Investigate with PathPilot AI</title>
<link rel="stylesheet" href="/assets/theme.css"><style>
body{font-family:Inter,Arial,sans-serif;background:#16451F;color:white;margin:0;display:grid;min-height:100vh;place-items:center}
main{max-width:520px;padding:40px}img{width:260px}input,button{box-sizing:border-box;width:100%;padding:14px;margin-top:16px;font:inherit}
button{background:#9CD706;border:0;font-weight:bold;cursor:pointer}#status{line-height:1.7}
</style></head><body><main><img src="/assets/brand/logo-dark.png" alt="PathPilot AI">
<h1>Investigate with PathPilot AI</h1><p id="status">Retrieve the campaign and latest detected anomaly from Salesforce CRM.</p>
<form id="login"><label>Reviewer token<input type="password" id="token" required autocomplete="current-password"></label>
<button>Sign in and investigate</button></form><script>
const campaign_id=CAMPAIGN, signedIn=SIGNED_IN;
const request_id=crypto.randomUUID();
const form=document.getElementById('login'), status=document.getElementById('status');
async function post(path,body){const response=await fetch(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
const result=await response.json();if(!response.ok)throw new Error(result.detail||'Request failed');return result;}
async function launch(){form.hidden=true;status.textContent='Retrieving live Salesforce context and starting your investigation…';
try{const result=await post('/api/v1/launch',{campaign_id,request_id});location.replace('/#/investigations/'+result.investigation_id+'/activity');}
catch(error){status.textContent=error.message;form.hidden=false;}}
form.onsubmit=async event=>{event.preventDefault();try{await post('/api/v1/launch/session',{token:document.getElementById('token').value});document.getElementById('token').value='';await launch();}
catch(error){status.textContent=error.message;}};
if(signedIn)launch();
</script></main></body></html>""".replace("CAMPAIGN", '"' + campaign_id + '"').replace("SIGNED_IN", str(signed_in).lower())
