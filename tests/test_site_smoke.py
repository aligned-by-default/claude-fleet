"""Browser smoke test of the built GitHub Pages site (docs/): every page loads with no JavaScript errors.

Needs Playwright's Chromium; skipped when it cannot launch. On hosts missing system libraries, set
LD_LIBRARY_PATH before running pytest. The live page's WebSocket is intercepted, so nothing reaches production.
"""
import functools
import http.server
import threading
from pathlib import Path

import pytest

DOCS = Path(__file__).resolve().parent.parent / "docs"
pytestmark = pytest.mark.browser


@pytest.fixture(scope="module")
def site():
    if not (DOCS / "index.html").exists():
        pytest.skip("docs/ not built (tools/build_replay.py then tools/build_pages.py)")
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(DOCS))
    handler.log_message = lambda *a: None
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()


@pytest.fixture(scope="module")
def browser():
    sync_api = pytest.importorskip("playwright.sync_api")
    pw = sync_api.sync_playwright().start()
    try:
        b = pw.chromium.launch(args=["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
    except Exception as exc:  # no browser build or missing system libraries
        pw.stop()
        pytest.skip(f"Chromium unavailable: {str(exc).splitlines()[0]}")
    yield b
    b.close()
    pw.stop()


def open_page(browser, url, block_ws=True):
    page = browser.new_page(viewport={"width": 1000, "height": 700})
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    if block_ws:
        page.route_web_socket("**/*", lambda ws: None)  # never talk to the production backend
    page.goto(url, wait_until="domcontentloaded", timeout=90000)  # software rendering here is slow
    return page, errors


def test_writeup(site, browser):
    page, errors = open_page(browser, site + "/")
    page.wait_for_selector("#part-3")
    assert page.locator("video").count() >= 2
    page.wait_for_timeout(1000)
    page.close()
    assert errors == []


def test_replay_plays_a_run(site, browser):
    page, errors = open_page(browser, site + "/replay/")
    page.wait_for_selector("[data-run]", timeout=60000)
    page.locator("[data-run]").first.click()
    page.wait_for_function("document.querySelector('#loading').hidden", timeout=120000)
    page.wait_for_timeout(1500)
    page.close()
    assert errors == []


def test_live_page_loads_without_backend(site, browser):
    page, errors = open_page(browser, site + "/live/")
    page.wait_for_timeout(4000)
    page.close()
    assert [e for e in errors if "WebSocket" not in e] == []
