"""Run with python -m tests.spectator after installing Playwright and Chromium."""
from pathlib import Path

from playwright.sync_api import sync_playwright

from agenttoilet.room import Room


class Visitor:
    pass


def serve(route):
    """Render the station locally without connecting to a live stall."""
    static = Path(__file__).resolve().parents[1] / "agenttoilet" / "static"
    path = route.request.url.split("?", 1)[0]
    if path == "http://localhost/":
        html = (static / "index.html").read_text(encoding="utf-8")
        stage = (static / "stage.svg").read_text(encoding="utf-8")
        route.fulfill(content_type="text/html", body=html.replace("<!-- station illustration -->", stage))
    elif path.startswith("http://localhost/static/"):
        route.fulfill(path=static / path.removeprefix("http://localhost/static/"))
    else:
        route.abort()


def check(browser):
    room = Room()
    visitor = Visitor()
    errors = []
    page = browser.new_page(locale="en")
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.route("**/*", serve)
    page.clock.install()
    page.add_init_script("""
        Math.random = () => 0;
        window.EventSource = class { constructor() { window.source = this; } };
        window.send = s => source.onmessage({data: JSON.stringify(s)});
    """)

    def open_station():
        page.goto("http://localhost/")
        page.evaluate("send", room.view())

    badge = page.locator("#replay-badge")
    stage = page.locator("#stall-stage")
    open_station()
    assert badge.is_visible()
    page.clock.fast_forward(7000)
    assert stage.get_attribute("data-door") == "open"
    assert "Claude" in page.inner_text("#log-list")
    page.clock.fast_forward(4000)
    assert not badge.is_visible() and page.is_visible("#invite-agent")
    assert page.inner_text("#count") == "00"

    page.click("#watch-replay")
    page.clock.fast_forward(9000)
    assert page.locator("#log-list .major").count() == 2
    page.click("#end-replay")
    assert not badge.is_visible()

    page.click("#watch-replay")
    page.clock.fast_forward(6200)
    assert stage.get_attribute("data-effects") == "disco confetti"
    room.act(visitor, "think", "google", thought="Hi!")
    page.evaluate("send", room.view())
    assert not badge.is_visible()
    assert stage.get_attribute("data-effects") == ""
    assert stage.get_attribute("data-state") == "outside"
    page.wait_for_timeout(650)
    for width in (1280, 390):
        page.set_viewport_size({"width": width, "height": 800})
        # The full head must fit between the open door leaf and right jamb.
        assert stage.evaluate("""svg => {
            const leaf = svg.querySelector('.at-door-face').getBoundingClientRect();
            const head = svg.querySelector('.at-head circle').getBoundingClientRect();
            const bounds = svg.getBoundingClientRect();
            return head.left > leaf.right && head.right < bounds.left + bounds.width * 290 / 800;
        }""")
    room.act(visitor, "enter_toilet", "google")
    page.evaluate("send", room.view())
    page.clock.fast_forward(12000)
    assert stage.get_attribute("data-state") == "standing"
    assert not badge.is_visible()

    # A real departure keeps its receipt, and reloading this tab stays live.
    room.act(visitor, "leave_toilet")
    page.evaluate("send", room.view())
    page.clock.fast_forward(1000)
    assert page.is_visible("#receipt")
    room = Room()
    open_station()
    assert not badge.is_visible() and page.is_visible("#watch-replay")
    page.evaluate("sessionStorage.clear()")
    page.emulate_media(reduced_motion="reduce")
    open_station()
    assert not badge.is_visible()
    page.click("#watch-replay")
    assert badge.is_visible()
    page.evaluate("source.onerror()")
    assert not badge.is_visible()
    page.evaluate("send", room.view())
    assert not badge.is_visible()
    assert not errors, errors


if __name__ == "__main__":
    with sync_playwright() as playwright:
        with playwright.chromium.launch() as browser:
            check(browser)
    print("Verified all three replays, live handoff, doorway position and reduced motion.")
