"""Read live CRM proof and verify the saved rehearsal, UI, artifacts, and mock approval."""
import asyncio

import httpx
from playwright.async_api import async_playwright

from app.config import Settings
from app.salesforce_rest import SalesforceRESTClient, canonical_id

CAMPAIGN = "701gL00002GUqF3QAL"
BASE = "http://127.0.0.1:8000"


async def main():
    settings = Settings()
    async with httpx.AsyncClient(timeout=25, trust_env=False) as client:
        rest = SalesforceRESTClient(settings, client)
        rows = (await client.get(BASE + "/api/v1/investigations")).json()
        run = next(row for row in rows if canonical_id(row["anomaly"]["campaign_id"]) == canonical_id(CAMPAIGN))
        assert run["status"] == "completed", run["status"]
        assert run["anomaly"]["source"] == "salesforce_polling"
        assert run["detail"]["outcome"] == "confirmed"
        assert sum(row["source_id"] == run["source_id"] for row in rows) == 1
        evidence = (await client.get(BASE + f"/api/v1/investigations/{run['id']}/evidence")).json()
        assertions = [item for item in evidence if item["kind"] == "assertion"]
        assert [item["passed"] for item in assertions] == [True, True, True, False, False]
        for kind in ("screenshot", "video"):
            artifacts = [item for item in evidence if item["kind"] == kind]
            assert len(artifacts) == 5
            for item in artifacts:
                response = await client.get(BASE + f"/api/v1/artifacts/{item['id']}")
                assert response.status_code == 200 and response.content
        ids = {item["id"] for item in evidence}
        report = run["detail"]["report"]
        assert report["findings"] and all(set(f["evidence_ids"]) <= ids and f["evidence_ids"] for f in report["findings"])
        print("Report", report["probable_cause"], flush=True)
        anomalies = await rest.query(f"SELECT Id, Metric_Snapshot__c FROM PathPilot_Anomaly__c WHERE Campaign__c = '{CAMPAIGN}'")
        anomaly = next(row for row in anomalies if canonical_id(row["Id"]) == run["source_id"].split(":")[-1])
        snapshot = await rest.record("PathPilot_Metric_Snapshot__c", anomaly["Metric_Snapshot__c"],
                                     ("Baseline__c", "Observed__c"))
        assert snapshot["Baseline__c"] == 24 and snapshot["Observed__c"] == 71
        async with async_playwright() as p:
            browser = await p.chromium.launch()
            page = await browser.new_page(viewport={"width": 1440, "height": 1000})
            await page.goto(BASE + f"/#/investigations/{run['id']}/report")
            await page.get_by_role("heading", name="Executive summary", exact=True).wait_for()
            await page.get_by_role("heading", name="Controlled checkout comparison").wait_for()
            await page.screenshot(path=str(settings.artifact_dir / "winter-rehearsal-dashboard.png"), full_page=True)
            await page.get_by_role("button", name="Approvals", exact=True).click()
            token = page.get_by_label("Reviewer token")
            await token.wait_for()
            await token.fill(settings.approval_token.get_secret_value())
            buttons = page.get_by_role("button", name="Approve simulation", exact=True)
            if await buttons.count() and not any(a["status"] == "simulated" for a in run["detail"]["actions"]):
                await buttons.first.click()
                await page.get_by_text("Simulated", exact=True).first.wait_for()
            await browser.close()
        print("PASS live Salesforce anomaly, unique completed investigation, 5 assertions, 10 artifacts, report UI and simulated approval")
        print("Rehearsal " + BASE + f"/#/investigations/{run['id']}/report")


if __name__ == "__main__":
    asyncio.run(main())
