"""Cold-load timing for the decision-desk table mode.

Runs a fresh Chromium (no warm cache), opens the generated page from disk,
switches to table mode and waits until all 163 body rows exist.  Reports the
navigation-to-table time taken from performance.now(), plus any page errors.
"""

from __future__ import annotations

import json
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "deliverables" / "美股前100投资决策面板.html"


def _launch(play):
    """Prefer the locally installed Edge/Chrome; the bundled build may be absent."""

    last_error: Exception | None = None
    for options in ({"channel": "msedge"}, {"channel": "chrome"}, {}):
        try:
            return play.chromium.launch(**options)
        except Exception as exc:  # noqa: BLE001 - fall through to the next browser
            last_error = exc
    raise RuntimeError("no chromium-family browser available") from last_error


def main() -> int:
    report: dict = {"page": PAGE.name}
    with sync_playwright() as play:
        browser = _launch(play)
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        errors: list[str] = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(PAGE.as_uri(), wait_until="load")
        load_ms = page.evaluate("performance.now()")
        page.click("[data-mode=table]")
        page.click("[data-zone=all]")
        page.wait_for_function(
            "document.querySelectorAll('table.tbl tbody tr').length === 163", timeout=15000
        )
        table_ms = page.evaluate("performance.now()")
        rows = page.locator("table.tbl tbody tr").count()
        headers = page.locator("table.tbl thead th").count()
        first_header = page.locator("table.tbl thead th button").first
        first_header.click()
        aria = page.locator("table.tbl thead th").first.get_attribute("aria-sort")
        empty_text = page.inner_text("#tablewrap")[:200]
        page.screenshot(path=str(ROOT / ".tmp" / "desk_table.png"), full_page=False)
        report.update({
            "rows": rows,
            "headers": headers,
            "load_ms": round(load_ms, 1),
            "navigation_to_table_ms": round(table_ms, 1),
            "sort_aria_after_click": aria,
            "page_errors": errors,
            "viewport": "1440x900, cold chromium",
            "sample_text": empty_text.replace("\n", " ")[:120],
        })
        browser.close()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if not report["page_errors"] and report["rows"] == 163 else 1


if __name__ == "__main__":
    raise SystemExit(main())
