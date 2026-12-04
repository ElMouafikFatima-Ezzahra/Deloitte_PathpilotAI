import asyncio
import socket
from datetime import UTC, datetime
from ipaddress import ip_address
from pathlib import Path
from time import monotonic
from urllib.parse import urlsplit
from uuid import uuid4

from playwright.async_api import Error, Route, async_playwright

from app.config import Settings
from app.contracts import CampaignMapping, Evidence, EvidenceKind, TestProfile


def origin(url: str):
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username or parts.password:
        return None
    default = 443 if parts.scheme == "https" else 80
    try:
        return parts.scheme, parts.hostname, parts.port or default
    except ValueError:
        return None


class Browser:
    def __init__(self, settings: Settings):
        self.artifacts: Path = settings.artifact_dir
        demo = origin(settings.demo_origin)
        self.demo_origin = demo if settings.allow_local_demo_target and demo and (
            demo[1] in {"localhost", "127.0.0.1", "::1"}
        ) else None
        self.allowed = {value for item in settings.authorized_test_origins
                        if (value := origin(item)) and value[0] == "https"}

    async def register(self, identifier: str, mapping: CampaignMapping, profile: TestProfile, scenario: str | None = None):
        started = monotonic()
        promo = scenario in {"Promotion only", "Combined benefits", "Combined confirmation"}
        loyalty = scenario in {"Loyalty only", "Combined benefits", "Combined confirmation"}
        url = str(mapping.landing_url)
        target = origin(url)
        test_id = uuid4().hex[:12]
        records: list[Evidence] = []

        def add(kind: EvidenceKind, observed: str, passed=None, artifact=None):
            records.append(Evidence(
                id=uuid4().hex, test_id=test_id, kind=kind, profile=profile,
                target_url=url, expected=mapping.expected_behavior, observed=observed[:400],
                timestamp=datetime.now(UTC), passed=passed, artifact=artifact,
                scenario=scenario, promo=promo if scenario else None, loyalty=loyalty if scenario else None,
                duration_ms=int((monotonic() - started) * 1000),
            ))

        if target is None or (target != self.demo_origin and target not in self.allowed):
            add(EvidenceKind.TOOL, "Configured landing page is outside the authorized test origins.")
            return records
        if target != self.demo_origin and not await self.public_target(target):
            add(EvidenceKind.TOOL, "The live test origin did not resolve to public addresses.")
            return records
        if not mapping.form_submission_authorized:
            add(EvidenceKind.TOOL, "Campaign mapping does not authorize a synthetic form submission.")
            return records
        artifact_directory = self.artifacts / identifier / test_id

        async def restrict(route: Route):
            request = route.request
            if origin(request.url) != target:
                await route.abort("blockedbyclient")
            elif request.method not in {"GET", "HEAD"} and not (
                request.method == "POST" and request.resource_type in {"fetch", "xhr"}
                and urlsplit(request.url).path == ("/checkout" if mapping.journey == "checkout" else "/registration")
            ):
                await route.abort("blockedbyclient")
            else:
                try:
                    response = await route.fetch(max_redirects=0, max_retries=0, timeout=7000)
                    if 300 <= response.status < 400:
                        await route.abort("blockedbyclient")
                    else:
                        await route.fulfill(response=response)
                except Error:
                    await route.abort("failed")

        try:
            async with async_playwright() as playwright:
                engine = playwright.webkit if profile == TestProfile.WEBKIT else playwright.chromium
                options = {
                    TestProfile.DESKTOP: {"viewport": {"width": 1280, "height": 820}},
                    TestProfile.MOBILE: playwright.devices["Pixel 7"],
                    TestProfile.WEBKIT: playwright.devices["iPhone 13"],
                }[profile]
                browser = await engine.launch(timeout=10000)
                try:
                    context = await browser.new_context(
                        **options, service_workers="block", record_video_dir=artifact_directory,
                    )
                    video = None
                    try:
                        await context.route("**/*", restrict)
                        page = await context.new_page()
                        video = page.video
                        page.set_default_timeout(4500)
                        page.on("pageerror", lambda error: add(EvidenceKind.PAGE, str(error).splitlines()[0]))
                        page.on("console", lambda message: add(
                            EvidenceKind.CONSOLE, message.text
                        ) if message.type == "error" else None)
                        page.on("response", lambda response: add(
                            EvidenceKind.HTTP, f"HTTP {response.status} · {urlsplit(response.url).path}"
                        ) if response.status >= 400 and origin(response.url) == target else None)
                        page.on("requestfailed", lambda request: add(
                            EvidenceKind.REQUEST, f"{urlsplit(request.url).path} · {request.failure}"
                        ) if origin(request.url) == target else None)
                        if mapping.journey == "checkout":
                            await self.check_checkout(page, url, artifact_directory, add, promo, loyalty)
                        else:
                            await self.check_registration(page, url, artifact_directory, add)
                        # Hold the final frame after all checks so a short successful run is watchable.
                        await asyncio.sleep(0.8)
                    finally:
                        try:
                            await context.close()
                            if video is not None:
                                location = Path(await video.path())
                                if location.stat().st_size == 0:
                                    raise OSError("Empty Playwright video")
                                add(EvidenceKind.VIDEO, "Playwright recording of this browser check.",
                                    artifact=location.resolve().relative_to(self.artifacts.resolve()).as_posix())
                        except (Error, OSError, ValueError):
                            add(EvidenceKind.TOOL, "Playwright could not save the test recording.")
                finally:
                    await browser.close()
        except Error:
            add(EvidenceKind.TOOL, "Playwright could not start or finish the browser interaction.")
        return records

    @staticmethod
    async def public_target(target):
        try:
            addresses = await asyncio.get_running_loop().getaddrinfo(
                target[1], target[2], type=socket.SOCK_STREAM
            )
            return bool(addresses) and all(ip_address(address[4][0]).is_global for address in addresses)
        except (OSError, ValueError):
            return False

    async def check_registration(self, page, url, artifact_directory, add):
        response = await page.goto(url, wait_until="domcontentloaded")
        if not response or not response.ok:
            add(EvidenceKind.TOOL, "Landing page was unavailable during the browser check.")
            return
        elapsed = await page.evaluate("Math.round(performance.now())")
        add(EvidenceKind.PERFORMANCE, f"DOM ready after {elapsed} ms in this browser run.")
        await page.get_by_label("Full name", exact=True).fill("PathPilot QA")
        await page.get_by_label("Work email", exact=True).fill("pathpilot.qa@example.invalid")
        await page.get_by_role("button", name="Register", exact=True).click()
        try:
            await page.get_by_role("heading", name="Registration confirmed").wait_for(timeout=3200)
            add(EvidenceKind.ASSERTION, "Registration confirmation was visible after submission.", True)
        except Error:
            add(EvidenceKind.ASSERTION, "Registration confirmation did not appear after submission.", False)
        location = artifact_directory / "registration.png"
        try:
            await page.screenshot(path=location, full_page=True, timeout=4000)
            add(EvidenceKind.SCREENSHOT, "Browser state after the registration check.",
                artifact=location.relative_to(self.artifacts).as_posix())
        except Error:
            add(EvidenceKind.TOOL, "Playwright could not capture a screenshot.")


    async def check_checkout(self, page, url, artifact_directory, add, promo, loyalty):
        response = await page.goto(url, wait_until="domcontentloaded")
        if not response or not response.ok:
            add(EvidenceKind.TOOL, "Checkout landing page unavailable.")
            return
        await page.get_by_role("button", name="Add to cart", exact=True).first.click()
        await page.get_by_role("button", name="Continue to checkout", exact=True).click()
        if promo:
            await page.get_by_label("Promotional code", exact=True).fill("WINTER20")
        if loyalty:
            await page.get_by_label("Redeem loyalty points", exact=False).check()
        async with page.expect_response(lambda r: urlsplit(r.url).path == "/checkout" and r.request.method == "POST") as pending:
            await page.get_by_role("button", name="Place order", exact=True).click()
        response = await pending.value
        add(EvidenceKind.HTTP, f"HTTP {response.status} /checkout response: {await response.text()}")
        await page.locator("#confirmation:not([hidden]), #error:not(:empty)").first.wait_for()
        confirmed = await page.get_by_role("heading", name="Order confirmed", exact=True).is_visible()
        add(EvidenceKind.ASSERTION, "Order confirmation visible." if confirmed else
            "Order confirmation absent. Customer saw: " + await page.locator("#error").inner_text(), confirmed)
        location = artifact_directory / "checkout.png"
        await page.screenshot(path=location, full_page=True)
        add(EvidenceKind.SCREENSHOT, "Checkout result captured after submitting the order.",
            artifact=location.relative_to(self.artifacts).as_posix())
