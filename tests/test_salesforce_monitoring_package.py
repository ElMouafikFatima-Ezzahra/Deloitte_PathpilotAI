"""Offline checks for the scoped Metadata API ZIP; no org or secrets required."""

import io
import unittest
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from scripts.deploy_salesforce_monitoring import NAMESPACE, STAGES, package

NS = {"m": NAMESPACE}


class MonitoringPackageTests(unittest.TestCase):
    def test_every_stage_has_valid_xml_and_no_flow_or_data(self):
        for stage in STAGES:
            with self.subTest(stage=stage), ZipFile(io.BytesIO(package(stage))) as archive:
                self.assertIsNone(archive.testzip())
                manifest = ET.fromstring(archive.read("package.xml"))
                kinds = set()
                for entry in manifest.findall("m:types", NS):
                    kinds.add(entry.findtext("m:name", namespaces=NS))
                    self.assertEqual(entry[-1].tag, f"{{{NAMESPACE}}}name")
                self.assertTrue(kinds <= STAGES[stage])
                for name in archive.namelist():
                    self.assertFalse(name.startswith(("flows/", "seed/")))
                    if not name.endswith(".asset"):
                        ET.fromstring(archive.read(name))

    def test_core_is_independent_of_reports(self):
        with ZipFile(io.BytesIO(package("core"))) as archive:
            names = archive.namelist()
            self.assertIn("applications/PathPilot_Campaign_Monitoring.app", names)
            self.assertIn("tabs/PathPilot_Anomaly__c.tab", names)
            self.assertFalse(any(n.startswith(("reports/", "dashboards/", "reportTypes/")) for n in names))
            self.assertNotIn(b"CAMPAIGN.TYPE", archive.read("objects/Campaign.object"))

    def test_report_folders_are_not_serialized_as_reports(self):
        with ZipFile(io.BytesIO(package("reports"))) as archive:
            name = "reports/PathPilot_Monitoring_Reports-meta.xml"
            self.assertEqual(ET.fromstring(archive.read(name)).tag, f"{{{NAMESPACE}}}ReportFolder")
            for p in archive.namelist():
                if p.endswith(".report"):
                    root = ET.fromstring(archive.read(p))
                    self.assertIsNotNone(root.find("m:format", NS))
                    self.assertIsNone(root.find("m:topRows", NS))

    def test_dashboard_metadata_uses_grid_layout_and_report_references(self):
        with ZipFile(io.BytesIO(package("dashboard"))) as archive:
            base = "dashboards/PathPilot_Monitoring_Dashboards"
            self.assertEqual(ET.fromstring(archive.read(base + "-meta.xml")).tag, f"{{{NAMESPACE}}}DashboardFolder")
            root = ET.fromstring(archive.read(base + "/Campaign_Performance_Monitor.dashboard"))
            self.assertIsNone(root.find("m:dashboardGridLayout", NS))
            components = root.findall("m:gridLayout/m:dashboardGridComponents/m:dashboardComponent", NS)
            self.assertEqual(len(components), 5)
            for c in components:
                self.assertIsNone(c.find("m:summaryColumn", NS))
                self.assertTrue(c.findtext("m:report", namespaces=NS).startswith("PathPilot_Monitoring_Reports/"))
                if c.findtext("m:componentType", namespaces=NS) != "Table":
                    self.assertIsNotNone(c.find("m:chartSummary/m:column", NS))


if __name__ == "__main__":
    unittest.main()
