"""Seed synthetic CRM snapshots for an existing Campaign. Writes require --write."""

import argparse
import asyncio
import csv
import re
import sys
from datetime import UTC, datetime, timedelta

import httpx

from app.config import ROOT, Settings
from app.salesforce import METRIC_OBJECT
from app.salesforce_rest import SalesforceRESTClient, SalesforceUnavailable, canonical_id, record_id


async def seed(args):
    settings = Settings()
    identifier = record_id(args.campaign_id)
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", args.run_key):
        raise SalesforceUnavailable("Use 1–40 letters, digits, hyphens or underscores for --run-key.")
    filename = "winter_rewards_2026.csv" if args.dataset == "winter-rewards" else "metric_snapshots.csv"
    table = ROOT / "salesforce" / "seed" / filename
    with table.open(encoding="utf-8", newline="") as file:
        rows = list(csv.DictReader(file))
    if not args.write:
        print(f"Preview: {len(rows)} synthetic snapshots for Campaign {identifier}, run key {args.run_key}.")
        print("Use --write to send them after activating the detection Flow.")
        return
    if settings.salesforce_mode != "live":
        raise SalesforceUnavailable("Set SALESFORCE_MODE=live before seeding real Salesforce.")
    end = datetime.now(UTC)
    periods = []
    for row in reversed(rows):
        start = end - timedelta(hours=int(row["window_hours"]))
        periods.append((start, end))
        end = start
    async with httpx.AsyncClient(timeout=10, trust_env=False) as client:
        rest = SalesforceRESTClient(settings, client)
        await rest.record("Campaign", identifier, ("Id",))
        for index, (row, (start, end)) in enumerate(zip(rows, reversed(periods))):
            if args.phase == "baseline" and index != 0 or args.phase == "anomaly" and index == 0:
                continue
            key = f"{canonical_id(identifier)}-{args.run_key}-{row['key']}"
            path = f"{rest.api}/sobjects/{METRIC_OBJECT}/Snapshot_Key__c/{key}"
            try:
                existing = await rest.request("GET", path)
            except SalesforceUnavailable as error:
                if error.status != 404:
                    raise
            else:
                print(f"Existing  {row['key']} ({existing['Id']})")
                continue
            fields = {
                "Campaign__c": identifier, "Metric_Name__c": row["metric_name"],
                "Observed_At__c": end.isoformat(), "Window_End__c": end.isoformat(),
                "Window_Start__c": start.isoformat(),
                "Baseline__c": float(row["baseline"]), "Observed__c": float(row["observed"]),
                "Threshold__c": float(row["threshold"]), "Segment__c": row["segment"],
                "Journey_Step__c": row["step"], "Sample_Size__c": int(row["sample_size"]),
            }
            if args.landing_url:
                fields["Landing_URL__c"] = args.landing_url
            result = await rest.request("PATCH", path, json=fields)
            print(f"Saved     {row['key']} ({result.get('id') or 'existing external ID'})")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--campaign-id", required=True)
    parser.add_argument("--run-key", default="demo")
    parser.add_argument("--dataset", choices=("registration", "winter-rewards"), default="registration")
    parser.add_argument("--landing-url")
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--phase", choices=("all", "baseline", "anomaly"), default="all")
    try:
        asyncio.run(seed(parser.parse_args()))
    except SalesforceUnavailable as error:
        print(f"FAIL  {error}")
        sys.exit(1)
