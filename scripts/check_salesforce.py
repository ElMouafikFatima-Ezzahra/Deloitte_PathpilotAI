"""Read-only Milestone 1 smoke check. Run as python -m scripts.check_salesforce."""

import argparse
import asyncio
import sys

import httpx
from pydantic import ValidationError

from app.config import Settings
from app.salesforce import ANOMALY_FIELDS, ANOMALY_OBJECT, METRIC_FIELDS, METRIC_OBJECT, LiveSalesforceProvider
from app.salesforce_rest import SalesforceUnavailable, record_id


async def check(args) -> int:
    settings = Settings()
    if settings.salesforce_mode != "live":
        print("Set SALESFORCE_MODE=live in .env before running the smoke check.")
        return 2
    failed = []

    async def probe(label, operation):
        try:
            value = await operation
        except (SalesforceUnavailable, ValidationError) as error:
            failed.append(label)
            message = str(error) if isinstance(error, SalesforceUnavailable) else "Salesforce returned malformed records."
            print(f"FAIL  {label} — {message}")
            return None
        print(f"PASS  {label}")
        return value

    async with httpx.AsyncClient(timeout=8, trust_env=False) as client:
        provider = LiveSalesforceProvider(settings, client)
        rest = provider.rest
        if await probe("OAuth Client Credentials", rest.oauth.authenticate()) is None:
            return 1
        await probe("Organization REST connectivity", rest.request("GET", f"{rest.api}/limits"))
        campaigns = await probe("SOQL access", rest.query("SELECT Id FROM Campaign ORDER BY LastModifiedDate DESC LIMIT 1"))
        campaign_id = args.campaign_id or settings.salesforce_smoke_campaign_id or (
            campaigns[0]["Id"] if campaigns else None
        )
        if campaign_id:
            await probe("Campaign describe and record read", provider.read_campaign(campaign_id))
        else:
            failed.append("Campaign read")
            print("FAIL  Campaign read — Create a Campaign and pass its record ID with --campaign-id.")

        async def fields(object_name, required):
            describe = await rest.describe(object_name)
            missing = set(required) - {field["name"] for field in describe.get("fields", [])}
            if not describe.get("queryable") or missing:
                raise SalesforceUnavailable(f"Check object Read and field access. Missing fields: {', '.join(sorted(missing))}")
            return describe

        metric = await probe("CRM metric object and fields", fields(METRIC_OBJECT, METRIC_FIELDS))
        anomaly = await probe("CRM anomaly object and fields", fields(ANOMALY_OBJECT, ANOMALY_FIELDS))
        if campaign_id and metric:
            metrics = await probe("CRM metric query", provider.get_campaign_metrics(campaign_id))
            if metrics is not None:
                print(f"      CRM snapshots returned: {len(metrics)}")
                if not metrics:
                    failed.append("Seeded metric data")
        if campaign_id and anomaly:
            rows = await probe("CRM anomaly query", rest.query(
                f"SELECT Id FROM {ANOMALY_OBJECT} WHERE Campaign__c = '{record_id(campaign_id)}' "
                "AND Status__c = 'Detected' LIMIT 1"
            ))
            if rows is not None:
                if rows:
                    await probe("Detected anomaly and linked metric",
                                provider.normalize(await provider.anomaly(rows[0]["Id"]), "polling"))
                else:
                    failed.append("Salesforce detection")
                    print("FAIL  Salesforce detection — Activate the detection Flow and seed a new spike.")
        if provider.data360.configured and campaign_id:
            history = await probe("Data 360 query", provider.data360.get_campaign_metrics(campaign_id))
            if history is not None:
                print(f"      Data 360 snapshots returned: {len(history)}")
        else:
            print("SKIP  Data 360 — Configure an object mapping to test it.")
        if args.case or settings.salesforce_smoke_case:
            case = await probe("Case describe", rest.describe("Case"))
            if case and not case.get("createable"):
                failed.append("Case Create permission")
                print("FAIL  Case Create permission — Grant Create to the intended integration user if required.")
            elif case:
                print("PASS  Case Create permission reported by describe")
    return int(bool(failed))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--campaign-id")
    parser.add_argument("--case", action="store_true", help="Check Case createability using describe only.")
    try:
        sys.exit(asyncio.run(check(parser.parse_args())))
    except SalesforceUnavailable as error:
        print(f"FAIL  {error}")
        sys.exit(1)
