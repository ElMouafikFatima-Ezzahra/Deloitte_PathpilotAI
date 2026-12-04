"""Execute genuine isolated browser comparisons against the authorized local checkout."""
import asyncio

from app.browser import Browser
from app.config import Settings
from app.contracts import EvidenceKind, TestProfile
from app.graph import CHECKOUT_SCENARIOS


async def main():
    settings = Settings()
    mapping = settings.salesforce_campaign_mappings["701gL00002GUqF3QAL"]
    browser = Browser(settings)
    for scenario in CHECKOUT_SCENARIOS:
        evidence = await browser.register("winter-local-check", mapping, TestProfile.DESKTOP, scenario)
        assertion = next((item for item in evidence if item.kind == EvidenceKind.ASSERTION), None)
        expected = scenario in CHECKOUT_SCENARIOS[:3]
        assert assertion is not None and assertion.passed == expected, scenario
        assert any(item.kind == EvidenceKind.VIDEO for item in evidence), scenario
        assert any(item.kind == EvidenceKind.SCREENSHOT for item in evidence), scenario
        print(scenario, "confirmed" if assertion.passed else "failed", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
