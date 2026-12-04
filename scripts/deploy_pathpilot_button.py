"""Add the local demo link to the existing Campaign layout, preserving its other elements."""
import asyncio
import io
import json
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import httpx

from app.config import Settings
from app.salesforce_rest import SalesforceRESTClient

NS = "http://soap.sforce.com/2006/04/metadata"
Q = lambda tag: f"{{{NS}}}{tag}"
ET.register_namespace("", NS)


async def main():
    async with httpx.AsyncClient(timeout=30, trust_env=False) as client:
        rest = SalesforceRESTClient(Settings(), client)
        instance, token = await rest.oauth.authenticate()
        envelope = ET.Element("{http://schemas.xmlsoap.org/soap/envelope/}Envelope")
        header = ET.SubElement(envelope, "{http://schemas.xmlsoap.org/soap/envelope/}Header")
        ET.SubElement(ET.SubElement(header, Q("SessionHeader")), Q("sessionId")).text = token
        body = ET.SubElement(envelope, "{http://schemas.xmlsoap.org/soap/envelope/}Body")
        read = ET.SubElement(body, Q("readMetadata"))
        ET.SubElement(read, Q("type")).text = "Layout"
        ET.SubElement(read, Q("fullNames")).text = "Campaign-Campaign Layout"
        response = await client.post(instance + "/services/Soap/m/64.0",
                                     content=ET.tostring(envelope),
                                     headers={"Content-Type": "text/xml", "SOAPAction": "readMetadata"})
        response.raise_for_status()
        layout = ET.fromstring(response.content).find(".//" + Q("records"))
        assert layout is not None and layout.find(Q("fullName")) is not None, "Layout read failed"
        layout.tag = Q("Layout")
        layout.attrib.clear()
        if not any(node.text == "Open_PathPilot_AI" for node in layout.findall(Q("customButtons"))):
            ET.SubElement(layout, Q("customButtons")).text = "Open_PathPilot_AI"
        layout[:] = sorted(layout, key=lambda node: node.tag)
        link = ET.Element(Q("WebLink"))
        for key, value in {
            "fullName": "Open_PathPilot_AI", "availability": "online", "displayType": "button",
            "encodingKey": "UTF-8", "hasMenubar": "false", "hasScrollbars": "true",
            "height": "800", "isResizable": "true", "linkType": "url",
            "masterLabel": "Investigate with PathPilot AI", "openType": "newWindow",
            "position": "none", "protected": "false", "showsLocation": "true",
            "showsStatus": "true", "url": "http://127.0.0.1:8000/launch?campaign_id={!Campaign.Id}",
        }.items():
            ET.SubElement(link, Q(key)).text = value
        obj = ET.Element(Q("CustomObject"))
        link.tag = Q("webLinks")
        obj.append(link)
        manifest = ET.Element(Q("Package"))
        for kind, name in (("WebLink", "Campaign.Open_PathPilot_AI"), ("Layout", "Campaign-Campaign Layout")):
            group = ET.SubElement(manifest, Q("types"))
            ET.SubElement(group, Q("members")).text = name
            ET.SubElement(group, Q("name")).text = kind
        ET.SubElement(manifest, Q("version")).text = "64.0"
        data = io.BytesIO()
        root = Path("salesforce/force-app/main/default")
        with ZipFile(data, "w") as archive:
            for path, node in (("package.xml", manifest), ("objects/Campaign.object", obj),
                               ("layouts/Campaign-Campaign Layout.layout", layout)):
                archive.writestr(path, ET.tostring(node, encoding="utf-8", xml_declaration=True))
        link.tag = Q("WebLink")
        for path, node in (("objects/Campaign/webLinks/Open_PathPilot_AI.webLink-meta.xml", link),
                           ("layouts/Campaign-Campaign Layout.layout-meta.xml", layout)):
            destination = root / path
            destination.parent.mkdir(parents=True, exist_ok=True)
            ET.ElementTree(node).write(destination, encoding="utf-8", xml_declaration=True)
        options = {"rollbackOnError": True, "singlePackage": True, "testLevel": "NoTestRun"}
        result = await rest.request("POST", rest.api + "/metadata/deployRequest", files={
            "entity_content": (None, json.dumps({"deployOptions": options}), "application/json"),
            "file": ("button.zip", data.getvalue(), "application/zip"),
        })
        for _ in range(60):
            result = await rest.request("GET", rest.api + "/metadata/deployRequest/" + result["id"],
                                        params={"includeDetails": "true"})
            result = result.get("deployResult", result)
            if result["done"]:
                break
            await asyncio.sleep(2)
        print(result["status"])
        for failure in result.get("details", {}).get("componentFailures", []):
            print(failure.get("problem"))
        assert result["success"], "Button deployment failed"


if __name__ == "__main__":
    asyncio.run(main())
