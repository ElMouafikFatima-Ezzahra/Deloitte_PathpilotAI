"""Verify secured manual launch and a fresh live investigation without external deliveries."""
import asyncio
from uuid import uuid4

import httpx
from playwright.async_api import async_playwright

from app.config import Settings

BASE = "http://127.0.0.1:8000"
CAMPAIGN = "701gL00002GUqF3QAL"


async def main():
    settings = Settings()
    async with httpx.AsyncClient(trust_env=False, timeout=25) as client:
        integration = (await client.get(BASE + "/api/v1/integrations")).json()
        assert integration["salesforce"]["trigger"] == "manual"
        assert integration["salesforce"]["polling_state"] is None
        body = {"campaign_id": CAMPAIGN, "request_id": str(uuid4())}
        response = await client.post(BASE + "/api/v1/launch", json=body, headers={"Origin": BASE})
        assert response.status_code == 401
        response = await client.post(BASE + "/api/v1/launch/session", json={"token": "wrong"},
                                     headers={"Origin": BASE})
        assert response.status_code == 401
        response = await client.post(BASE + "/api/v1/launch/session",
                                     json={"token": settings.approval_token.get_secret_value()},
                                     headers={"Origin": "https://untrusted.invalid"})
        assert response.status_code == 403
        async with async_playwright() as p:
            browser = await p.chromium.launch()
            page = await browser.new_page(viewport={"width": 1440, "height": 900})
            await page.goto(BASE + "/launch?campaign_id=" + CAMPAIGN)
            await page.get_by_label("Reviewer token").fill(settings.approval_token.get_secret_value())
            await page.get_by_role("button", name="Sign in and investigate").click()
            await page.wait_for_url("**/#/investigations/*/activity")
            identifier = page.url.split("/investigations/")[1].split("/")[0]
            print("Manual investigation " + identifier, flush=True)
            for _ in range(70):
                run = (await client.get(BASE + "/api/v1/investigations/" + identifier)).json()
                if run["status"] in {"completed", "failed"}:
                    break
                await asyncio.sleep(2)
            assert run["status"] == "completed", run["detail"].get("error", run["status"])
            assert run["anomaly"]["source"] == "salesforce_manual"
            assert run["anomaly"]["baseline_value"] == 24 and run["anomaly"]["observed_value"] == 71
            assert run["detail"]["outcome"] == "confirmed"
            assert all(a["status"] == "pending" for a in run["detail"]["actions"])
            evidence = (await client.get(BASE + f"/api/v1/investigations/{identifier}/evidence")).json()
            assert [e["passed"] for e in evidence if e["kind"] == "assertion"] == [True, True, True, False, False]
            assert len([e for e in evidence if e["kind"] == "video"]) == 5
            assert len([e for e in evidence if e["kind"] == "screenshot"]) == 5
            await page.get_by_role("button", name="Report", exact=True).click()
            await page.get_by_role("heading", name="Executive summary", exact=True).wait_for()
            await page.screenshot(path=str(settings.artifact_dir / "manual-launch-report.png"), full_page=True)
            # Replay this launch's request ID to verify deduplication.
            request_id = run["anomaly"]["correlation_id"]
            response = await page.request.post(BASE + "/api/v1/launch",
                data={"campaign_id": CAMPAIGN, "request_id": request_id}, headers={"Origin": BASE})
            result = await response.json()
            assert response.status == 200 and result["duplicate"] and result["investigation_id"] == identifier
            await browser.close()
            print("PASS authenticated launch, manual-only trigger, real CRM, five browser runs, report UI, replay deduplication and pending human approvals")
            print(BASE + f"/#/investigations/{identifier}/report")


if __name__ == "__main__":
    asyncio.run(main())
