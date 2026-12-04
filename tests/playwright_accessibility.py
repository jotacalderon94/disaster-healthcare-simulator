"""Exercise the integrated dashboard against its saved API artifacts.

Start backend :8000 and frontend :3000, then run with Python + Playwright.
"""

import os
from pathlib import Path
import tempfile

from playwright.sync_api import expect, sync_playwright


BASE_URL = os.environ.get("DEMO_URL", "http://127.0.0.1:3000")
TAB_NAMES = ["Population", "Hospitals", "Earthquake", "Demand", "Capacity", "Accessibility"]


def select_tab(page, name):
    page.get_by_role("tab", name=name, exact=True).click()
    expect(page.locator(f"#side-panel-{name.lower()}")).to_be_visible()


def main():
    screenshots = Path(tempfile.mkdtemp(prefix="palisades-browser-"))
    errors = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 1440, "height": 1000})
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(BASE_URL)
        tabs = page.get_by_role("tab")
        expect(tabs).to_have_count(6)
        expect(page.get_by_role("tablist", name="Dashboard panels")).to_be_visible()
        expect(page.locator("#side-panel-population")).to_be_visible()

        # Every original panel remains selectable and the new scenario is additive.
        for name in TAB_NAMES[1:5]:
            select_tab(page, name)
        select_tab(page, "Accessibility")
        expect(page.get_by_test_id("delayed-population")).to_have_text("0")
        expect(page.locator(".access-empty")).to_be_visible()
        expect(page.locator('path[stroke="#2257ac"]')).to_have_count(1)
        expect(page.locator('path[stroke="#d47615"]')).to_have_count(1)
        expect(page.get_by_text("Palisades scenario includes hospitals classified Basic, Standby, or Comprehensive ED.")).to_be_visible()

        # A frozen threshold or broken change handler must change the saved result.
        slider = page.get_by_label("Additional travel time threshold")
        slider.focus()
        slider.press("Home")
        for _ in range(4):
            slider.press("ArrowRight")
        expect(slider).to_have_value("5")
        expect(page.get_by_test_id("delayed-population")).to_have_text("1,201")
        expect(page.locator(".access-empty")).to_have_count(0)

        # Choosing a newly unreachable block removes only the closure-case route.
        examples = page.get_by_label("Sample Census block")
        examples.select_option("060378005063004")
        expect(page.locator('path[stroke="#2257ac"]')).to_have_count(1)
        expect(page.locator('path[stroke="#d47615"]')).to_have_count(0)
        expect(page.get_by_text("A baseline path exists; no path remains in the closure case under the modeled restrictions.")).to_be_visible()
        examples.select_option("060378005062005")
        expect(page.locator('path[stroke="#d47615"]')).to_have_count(1)

        # A map click updates the selected block even when it has no baseline path.
        page.locator(".county-map").scroll_into_view_if_needed()
        point = page.locator('path[fill="#86918a"]').evaluate_all("""elements => {
            for (const element of elements) {
                const box = element.getBoundingClientRect();
                const x = box.x + box.width / 2, y = box.y + box.height / 2;
                if (document.elementFromPoint(x, y) === element) return {x, y};
            }
            return null;
        }""")
        assert point, "No exposed baseline-unreachable block marker"
        page.mouse.click(point["x"], point["y"])
        expect(page.get_by_text("No baseline path: model connectivity limitation.")).to_be_visible()
        examples.select_option("060378005062005")

        page.get_by_text("Inspect the three road matches", exact=True).click()
        expect(page.get_by_text("southbound entry only · 1 directed segments")).to_have_count(2)
        page.get_by_text("Sources & model assumptions", exact=True).click()
        expect(page.get_by_role("link", name="CAL FIRE")).to_have_count(1)

        # Leaving Accessibility clears its overlays and preserves county simulation state.
        select_tab(page, "Earthquake")
        expect(page.locator(".access-map-legend")).to_have_count(0)
        expect(page.locator('path[stroke="#b83235"]')).to_have_count(0)
        page.get_by_label("Earthquake scenario").select_option("ci39645386")
        page.get_by_role("button", name="Run exposure analysis").click()
        expect(page.locator(".exposure-result-heading strong")).to_have_text("Ojai")
        expect(page.locator(".impact-legend")).to_be_visible()
        select_tab(page, "Accessibility")
        expect(page.get_by_label("Additional travel time threshold")).to_have_value("5")
        expect(page.get_by_test_id("delayed-population")).to_have_text("1,201")
        expect(page.locator(".impact-legend")).to_have_count(0)
        select_tab(page, "Earthquake")
        expect(page.locator(".exposure-result-heading strong")).to_have_text("Ojai")
        expect(page.locator(".impact-legend")).to_be_visible()

        page.wait_for_function("""Array.from(document.querySelectorAll('.leaflet-tile-loaded'))
            .some(image => image.naturalWidth > 0 && getComputedStyle(image).opacity === '1')""")
        for summary in page.locator("details[open] summary").all():
            summary.click()
        page.evaluate("scrollTo(0, 0)")
        page.screenshot(path=str(screenshots / "desktop.png"), full_page=True)
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), "Desktop horizontal overflow"

        mobile = browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
        mobile.on("pageerror", lambda error: errors.append(str(error)))
        mobile.goto(BASE_URL)
        select_tab(mobile, "Accessibility")
        expect(mobile.get_by_test_id("delayed-population")).to_have_text("0")
        expect(mobile.locator('path[stroke="#d47615"]')).to_have_count(1)
        mobile.wait_for_function("""Array.from(document.querySelectorAll('.leaflet-tile-loaded'))
            .some(image => image.naturalWidth > 0 && getComputedStyle(image).opacity === '1')""")
        assert mobile.evaluate("document.documentElement.scrollWidth <= innerWidth"), "Mobile horizontal overflow"
        mobile.screenshot(path=str(screenshots / "mobile.png"), full_page=True)

        # Fail the actual HTTP boundary once; retry must load the included artifact.
        retry_page = browser.new_page()
        failures = [True]

        def fail_once(route):
            if failures:
                failures.pop()
                route.fulfill(status=503, content_type="application/json", body='{"detail":"temporarily unavailable"}', headers={"Access-Control-Allow-Origin": "*"})
            else:
                route.continue_()

        retry_page.route("**/api/simulations/accessibility/palisades-20250108", fail_once)
        retry_page.goto(BASE_URL)
        select_tab(retry_page, "Accessibility")
        expect(retry_page.get_by_role("button", name="Retry analysis")).to_be_visible()
        retry_page.get_by_role("button", name="Retry analysis").click()
        expect(retry_page.get_by_test_id("delayed-population")).to_have_text("0")
        browser.close()

    assert not errors, errors
    print("PASS: six tabs, paired routes, threshold, map selection, policy disclosure, county scenario restore, responsive width, retry, no uncaught page errors")
    print(f"Screenshots: {screenshots}")


if __name__ == "__main__":
    main()
