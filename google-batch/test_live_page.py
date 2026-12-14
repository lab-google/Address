"""Exercise the browser against a real GAS deployment and live Actions runs."""

import argparse
import csv
import io
import json
import os
import re
from pathlib import Path

from playwright.sync_api import sync_playwright

SITE = "https://lab-google.github.io/Address/google-batch/"
ASSETS = Path(__file__).resolve().parent
LANDMARKS = ("臺北市信義區信義路五段7號", "臺北市中正區忠孝西路一段49號")
HEADERS = ["地址", "正規化後地址", "緯度", "經度"]
DIRTY = ("臺北市中正區忠孝西路一段49號", "台北市中正區忠孝西路一段四十九號四F之一")


def check(browser, device, addresses, preview):
    with browser.new_context(accept_downloads=True, **device) as context:
        page = context.new_page()
        if preview:
            # Serve this checkout's static assets at the real reCAPTCHA origin.
            # All GAS, reCAPTCHA and GitHub traffic goes to the live services.
            assets = {"": "index.html", "config.json": "config.json",
                      "public-key.json": "public-key.json"}
            for path in assets:
                page.route(SITE + path, lambda route: route.fulfill(
                    path=ASSETS / assets[route.request.url.removeprefix(SITE)]))
        page.goto(SITE, wait_until="domcontentloaded")
        page.locator("#addresses").fill("\n".join(addresses))
        if json.loads((ASSETS / "config.json").read_text())["captchaSiteKey"]:
            print("Complete reCAPTCHA in the browser. The test will click Search.", flush=True)
            page.wait_for_function("window.grecaptcha && grecaptcha.getResponse()", timeout=180_000)
        page.locator("#submit").click()
        page.wait_for_function("JSON.parse(sessionStorage.getItem('addressJob') || 'null')?.run", timeout=60_000)
        run_id = page.evaluate("JSON.parse(sessionStorage.getItem('addressJob')).run")
        assert str(run_id).isdigit()
        assert page.locator('a[href*="github.com/"]').count() == 0
        page.locator("#execution").wait_for(state="visible", timeout=60_000)
        page.locator("#progress").wait_for(state="visible", timeout=60_000)
        page.reload(wait_until="domcontentloaded")
        page.locator("#results").wait_for(state="visible", timeout=45 * 60_000)
        assert page.evaluate("JSON.parse(sessionStorage.getItem('addressJob')).run") == run_id
        assert page.locator('a[href*="github.com/"]').count() == 0
        assert page.locator("#logs div").count() > 0
        assert page.locator("thead th").all_text_contents() == HEADERS
        rows = page.locator("#rows tr").evaluate_all("""rs => rs.map(r => Array.from(r.cells, c => Array.from(c.childNodes).filter(n => n.nodeType===3).map(n=>n.textContent).join('')))""")
        assert page.locator("#worker-log-panel").is_visible()
        assert page.locator("#worker-logs div").count() >= len(addresses)+1
        assert [row[0] for row in rows] == list(addresses)
        for _, normalized, lat, lng in rows:
            assert normalized and 21 <= float(lat) <= 26 and 119 <= float(lng) <= 123
        if tuple(addresses)==DIRTY:
            assert rows[1][1].endswith("49號4樓之1")
            assert abs(float(rows[1][2])-float(rows[0][2]))<0.0001
            assert abs(float(rows[1][3])-float(rows[0][3]))<0.0001
            assert "未驗證室別" in page.locator("#rows tr").nth(1).inner_text()
        with page.expect_download() as download:
            page.locator("#csv").click()
        exported = download.value.path().read_text(encoding="utf-8-sig")
        assert list(csv.reader(io.StringIO(exported, newline=""))) == [HEADERS, *rows]
        print(f"Verified {len(rows)} result(s), reload, private progress and CSV.", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preview", action="store_true")
    parser.add_argument("--mobile-only", action="store_true")
    parser.add_argument("--dirty-only", action="store_true")
    args = parser.parse_args()
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=not bool(json.loads((ASSETS / "config.json").read_text())["captchaSiteKey"]), channel=os.getenv("ADDRESS_BROWSER_CHANNEL", "chrome"))
        if args.dirty_only:
            check(browser, {"viewport": {"width": 1280, "height": 900}}, DIRTY, args.preview)
        else:
            if not args.mobile_only:
                check(browser, {"viewport": {"width": 1280, "height": 900}}, LANDMARKS[:1], args.preview)
            check(browser, p.devices["Pixel 7"], LANDMARKS, args.preview)
        browser.close()
