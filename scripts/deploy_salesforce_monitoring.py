"""Validate or deploy the scoped Lightning monitoring package via Salesforce Metadata REST."""

import argparse
import asyncio
import io
import json
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZIP_DEFLATED, ZipFile

SOURCE = Path("salesforce/force-app/main/default")
MANIFEST = Path("salesforce/manifest/pathpilot-monitoring.xml")
NAMESPACE = "http://soap.sforce.com/2006/04/metadata"
COMPONENTS = {
    "ApexPage": ("pages", ".page"),
    "ContentAsset": ("contentassets", ".asset"),
    "CustomApplication": ("applications", ".app"),
    "CustomObject": ("objects", ".object"),
    "CustomTab": ("tabs", ".tab"),
    "Dashboard": ("dashboards", ".dashboard"),
    "FlexiPage": ("flexipages", ".flexipage"),
    "Layout": ("layouts", ".layout"),
    "ListView": ("objects", ".listView"),
    "PermissionSet": ("permissionsets", ".permissionset"),
    "Report": ("reports", ".report"),
    "ReportType": ("reportTypes", ".reportType"),
}


STAGES = {
    "core": {"ContentAsset", "CustomApplication", "CustomObject", "CustomTab", "ListView", "PermissionSet"},
    "report-types": {"ReportType"},
    "reports": {"Report"},
    "dashboard": {"Dashboard", "ApexPage"},
    "all": set(COMPONENTS),
}


def package(stage="all"):
    manifest = ElementTree.parse(MANIFEST).getroot()
    namespace = {"m": NAMESPACE}
    ElementTree.register_namespace("", NAMESPACE)
    for entry in list(manifest.findall("m:types", namespace)):
        if entry.findtext("m:name", namespaces=namespace) not in STAGES[stage]:
            manifest.remove(entry)
    list_views = {}
    data = io.BytesIO()
    with ZipFile(data, "w", ZIP_DEFLATED) as archive:
        archive.writestr("package.xml", ElementTree.tostring(manifest, encoding="utf-8", xml_declaration=True))
        for entry in manifest.findall("m:types", namespace):
            kind = entry.findtext("m:name", namespaces=namespace)
            directory, suffix = COMPONENTS[kind]
            for item in entry.findall("m:members", namespace):
                name = item.text
                if kind == "ListView":
                    obj, view = name.split(".", 1)
                    path = SOURCE / directory / obj / "listViews" / (view + suffix + "-meta.xml")
                    list_views.setdefault(obj, []).append(ElementTree.parse(path).getroot())
                elif kind == "CustomObject":
                    path = SOURCE / directory / name / (name + suffix + "-meta.xml")
                    list_views.setdefault(name, []).insert(0, ElementTree.parse(path).getroot())
                elif kind in {"ContentAsset", "ApexPage"}:
                    path = f"{directory}/{name}{suffix}"
                    archive.write(SOURCE / (path + "-meta.xml"), path + "-meta.xml")
                    archive.write(SOURCE / path, path)
                elif kind in {"Report", "Dashboard"} and "/" not in name:
                    folder_suffix = f".{kind.lower()}Folder-meta.xml"
                    archive.write(SOURCE / f"{directory}/{name}{folder_suffix}", f"{directory}/{name}-meta.xml")
                else:
                    path = f"{directory}/{name}{suffix}"
                    archive.write(SOURCE / (path + "-meta.xml"), path)
        ElementTree.register_namespace("", NAMESPACE)
        for name, nodes in list_views.items():
            root = ElementTree.Element(f"{{{NAMESPACE}}}CustomObject")
            for node in nodes:
                if node.tag.endswith("}CustomObject"):
                    root.extend(node)
                else:
                    node.tag = f"{{{NAMESPACE}}}listViews"
                    root.append(node)
            archive.writestr(
                f"objects/{name}.object", ElementTree.tostring(root, encoding="utf-8", xml_declaration=True)
            )
    return data.getvalue()


async def deploy(apply, stage="all"):
    import httpx

    from app.config import Settings
    from app.salesforce_rest import SalesforceRESTClient, SalesforceUnavailable, record_id

    settings = Settings()
    if settings.salesforce_mode != "live":
        raise SalesforceUnavailable("Set SALESFORCE_MODE=live for metadata deployment.")
    path = "/metadata/deployRequest"
    options = {"checkOnly": not apply, "singlePackage": True, "rollbackOnError": True, "testLevel": "NoTestRun"}
    async with httpx.AsyncClient(timeout=40, trust_env=False) as client:
        rest = SalesforceRESTClient(settings, client)
        result = await rest.request("POST", rest.api + path, files={
            "entity_content": (None, json.dumps({"deployOptions": options}), "application/json"),
            "file": ("pathpilot-monitoring.zip", package(stage), "application/zip"),
        })
        identifier = record_id(result["id"])
        print(f"{stage}: metadata request {identifier}", flush=True)
        for _ in range(75):
            result = await rest.request("GET", f"{rest.api}{path}/{identifier}", params={"includeDetails": "true"})
            result = result.get("deployResult", result)
            if result.get("done"):
                break
            await asyncio.sleep(2)
        print(result.get("status"), result.get("numberComponentsDeployed"), "components")
        failures = result.get("details", {}).get("componentFailures", [])
        if isinstance(failures, dict):
            failures = [failures]
        for failure in failures:
            print(f"{failure.get('fullName')}: {failure.get('problem')}")
        return 0 if result.get("success") else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Deploy instead of validating only.")
    parser.add_argument("--stage", choices=STAGES, default="all", help="Deploy a scoped set of components.")
    args = parser.parse_args()
    from app.salesforce_rest import SalesforceUnavailable

    try:
        raise SystemExit(asyncio.run(deploy(args.apply, args.stage)))
    except SalesforceUnavailable as error:
        raise SystemExit(str(error)) from None
