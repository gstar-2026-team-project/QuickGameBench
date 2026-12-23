"""The site's page of recordings, recordings/index.html, with the site served from this checkout and the logging endpoint
stood in for: the games it lists, as this browser, a sitting of the exam, or every game with the team's passcode, and
each game, which its id opens for anyone."""

import json
import re
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

ROOT = Path(__file__).resolve().parents[1]
SITE, ENDPOINT, PASSCODE = "https://quickgamebench.com", "https://recordings.quickgamebench.com", "the-teams-passcode"
MINE, OTHER = "browser-mine", "browser-other"
GAMES = [
    {"id": "20261220-101500-clear-two-aaaaaa", "game": "clear-two", "received": 1797790000, "score": 2, "performance": 1.0, "frames": 120,
     "player": MINE, "username": "<b>ann</b>"},
    {"id": "20261220-101000-circles-bbbbbb", "game": "circles", "received": 1797789700, "score": 1, "performance": None, "frames": 50,
     "player": OTHER, "username": None, "left": True, "exam": "a-sitting"},
]
ACTIONS = [{"frame": 5, "action": {"keys_down": ["ArrowLeft"]}}, {"frame": 30, "action": {"mouse": [300, 400], "mouse_down": ["left"]}}]


def meta(game: dict) -> dict:
    # A page anyone could have sent, which the game's page never links to.
    return {**game, "seed": 3, "page": "https://elsewhere.example/play", "milestones": {"first": 20, "goal": None}}


@pytest.fixture
def page():
    """A page of the site, which records the endpoint's requests in page.asked."""
    playwright = pytest.importorskip("playwright.sync_api")
    with playwright.sync_playwright() as pw:
        for options in ({}, {"channel": "chrome"}):
            try:
                browser = pw.chromium.launch(**options)
                break
            except Exception:
                browser = None
        if browser is None:
            pytest.skip("needs headless Chromium or Chrome")
        context = browser.new_context()
        tab = context.new_page()
        tab.asked = []

        def site(route):
            path = ROOT / urlsplit(route.request.url).path.lstrip("/")
            path = path / "index.html" if path.is_dir() else path
            if not path.is_file():
                return route.fulfill(status=404)
            route.fulfill(body=path.read_bytes(), content_type="text/html" if path.suffix == ".html" else
                          "text/css" if path.suffix == ".css" else "application/javascript")

        def endpoint(route):
            url = urlsplit(route.request.url)
            if route.request.method == "OPTIONS":  # the browser asking whether it may bring the passcode's header
                return route.fulfill(status=204, headers={"Access-Control-Allow-Origin": "*", "Access-Control-Allow-Headers": "Content-Type, Authorization"})
            query = {k: v[0] for k, v in parse_qs(url.query, keep_blank_values=True).items()}
            passcode = route.request.headers.get("authorization", "").removeprefix("Bearer ") if "authorization" in route.request.headers else None
            tab.asked.append((url.path, query, passcode))
            if passcode is not None and passcode != PASSCODE:
                return route.fulfill(status=403, body="That is not the team's passcode.", headers={"Access-Control-Allow-Origin": "*"})
            everyone = passcode == PASSCODE
            # A sitting's games when the request brings its id, as the endpoint lists them, and else the browser's, or every game.
            listed = [g for g in GAMES if g.get("exam") == query["exam"]] if query.get("exam") else [g for g in GAMES if everyone or g["player"] == query.get("player")]
            parts = url.path.split("/")
            found = next((g for g in GAMES if len(parts) > 2 and g["id"] == parts[2]), None)  # a game, for anyone with its id
            body = (json.dumps(listed) if url.path == "/games" else json.dumps(meta(found)) if found and parts[3] == "meta.json"
                    else "".join(json.dumps(a) + "\n" for a in ACTIONS) if found and parts[3] == "actions.jsonl" else None)
            route.fulfill(status=200 if body is not None else 404, body=body or "", headers={"Access-Control-Allow-Origin": "*"})

        context.route(f"{SITE}/**", site)
        context.route(f"{ENDPOINT}/**", endpoint)
        tab.elsewhere = []  # requests to any other site, which the page must never make
        context.route("https://elsewhere.example/**", lambda route: (tab.elsewhere.append(route.request.url), route.abort()))
        tab.goto(f"{SITE}/")  # the site's own origin, to keep this browser's id in, as the player does
        tab.evaluate(f"localStorage.setItem('realtime-player', '{MINE}')")
        yield tab
        browser.close()


def opened(page, query: str):
    page.goto(f"{SITE}/recordings/{query}")
    page.wait_for_function("document.getElementById('page').innerText.trim() !== 'Loading…'")


@pytest.mark.browser
def test_the_list_is_this_browsers_games_asked_for_by_its_id(page):
    opened(page, "")
    page.wait_for_selector("tbody tr")
    assert page.inner_text("h1") == "Recordings"
    rows = page.locator("tbody tr")
    assert rows.count() == 1
    assert "<b>ann</b>" in rows.first.inner_text()  # a name is shown as it was typed, never as markup
    assert page.locator("tbody b").count() == 0
    assert page.locator("tbody a").first.get_attribute("href") == f"?id={GAMES[0]['id']}"
    assert page.asked[0] == ("/games", {"player": MINE}, None)
    assert page.locator("a", has_text="Every browser's games").get_attribute("href") == "?all"


@pytest.mark.browser
def test_a_games_page_lists_every_action_taken_and_offers_its_two_files(page):
    opened(page, f"?id={GAMES[0]['id']}")
    assert page.inner_text("h1") == "Clear-Two · score 2 · performance 1.0"
    assert [re.sub(r"\s+", "", row.inner_text()) for row in page.locator(".game > .panel .action").all()] == ["0.21spress◀", "1.25sclickleftat300,400"]
    links = page.locator("a[download]")
    assert [links.nth(i).get_attribute("download") for i in range(links.count())] == ["meta.json", "actions.jsonl"]
    assert all(links.nth(i).get_attribute("href").startswith("blob:") for i in range(links.count()))  # made on the page
    assert page.locator("code").count() == 0  # the command is for the team's view
    assert page.locator("a", has_text="Play this game again").get_attribute("href") == "../games/clear-two/?seed=3"  # on this site
    assert "✓ first" in page.inner_text(".game") and "not reached" in page.inner_text(".game")
    assert page.locator("img, canvas, input[type=range]").count() == 0  # no frames, and nothing to scrub
    assert all(query == {"player": MINE} for _, query, _ in page.asked)


@pytest.mark.browser
def test_a_game_opens_for_anyone_with_its_id(page):
    opened(page, f"?id={GAMES[1]['id']}")  # played in another browser
    assert page.inner_text("h1") == "Circles · score 1"
    assert "left before the end" in page.inner_text("header.head")
    opened(page, "?id=20261220-000000-circles-cccccc")
    assert page.inner_text("#page") == "There is no game with this address."


@pytest.mark.browser
def test_a_sitting_of_the_exam_lists_its_games_in_any_browser(page):
    opened(page, "?exam=a-sitting")
    page.wait_for_selector("tbody tr")
    assert page.locator("tbody tr").count() == 1 and "Circles" in page.inner_text("tbody")
    assert page.locator("tbody a").first.get_attribute("href") == f"?exam=a-sitting&id={GAMES[1]['id']}"
    opened(page, f"?exam=a-sitting&id={GAMES[1]['id']}")
    assert page.locator("a", has_text="Recordings").get_attribute("href") == "?exam=a-sitting"
    assert all(query == {"player": MINE, "exam": "a-sitting"} for _, query, _ in page.asked)


@pytest.mark.browser
def test_only_the_list_of_every_game_needs_the_teams_passcode_asked_for_every_time(page):
    # A game of the team's view opens without it, and shows the command that renders it.
    opened(page, f"?all&id={GAMES[1]['id']}")
    assert page.inner_text("code") == f"uv run python -m framework.replay {ENDPOINT}/games/{GAMES[1]['id']} circles.webp"
    assert all(passcode is None for _, _, passcode in page.asked)
    opened(page, "?all")
    page.wait_for_selector("form.passcode")
    page.fill("form.passcode input", "a guess")
    page.click("form.passcode button")
    page.wait_for_selector("text=That is not the team's passcode.")
    page.fill("form.passcode input", PASSCODE)
    page.click("form.passcode button")
    page.wait_for_selector("tbody tr")
    assert page.locator("tbody tr").count() == 2
    assert page.locator("th").all_inner_texts()[-1] == "Player" and "browser-" in page.locator("tbody tr").first.inner_text()
    assert page.locator("tbody a").first.get_attribute("href") == f"?all&id={GAMES[0]['id']}"
    # In a header, never in an address, which logs keep.
    assert any(passcode == PASSCODE for _, _, passcode in page.asked) and all("passcode" not in query for _, query, _ in page.asked)
    # Opened again, the list asks again: the passcode is kept nowhere, and one a browser kept before is forgotten.
    page.evaluate(f"localStorage.setItem('realtime-passcode', '{PASSCODE}')")
    opened(page, "?all")
    page.wait_for_selector("form.passcode")
    assert page.locator("tbody tr").count() == 0
    assert page.evaluate("localStorage.getItem('realtime-passcode')") is None


@pytest.mark.browser
def test_log_names_only_a_local_endpoint_so_a_link_cannot_send_the_browsers_id_or_the_passcode_elsewhere(page):
    opened(page, "?all&log=https://elsewhere.example/")
    page.wait_for_selector("form.passcode")
    page.fill("form.passcode input", PASSCODE)
    page.click("form.passcode button")
    page.wait_for_selector("tbody tr")
    opened(page, f"?id={GAMES[0]['id']}&log=https://elsewhere.example/")
    assert page.elsewhere == [] and page.asked  # every request went to the endpoint, none elsewhere
    assert "log=" not in page.locator("a", has_text="Recordings").get_attribute("href")
