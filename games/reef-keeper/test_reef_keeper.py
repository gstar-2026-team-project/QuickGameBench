"""Regress the authored wave, tap and recovery rules, the milestones and the performance in the browser."""
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright

from framework.browser import CHROME_ARGS
from games.test_games import _refusal


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as pw:
        browser = pw.chromium.launch(args=CHROME_ARGS)  # the game's page reads its game.json beside it
        yield browser
        browser.close()


@pytest.fixture(scope="module")
def model(browser):
    page = browser.new_page()
    page.add_script_tag(path=str(Path(__file__).parent.with_name("result.js")))
    page.add_script_tag(path=str(Path(__file__).with_name("performance.js")))
    page.evaluate("window.module = {exports:{}}")
    page.add_script_tag(path=str(Path(__file__).with_name("game.js")))
    def evaluate(script):
        return page.evaluate("""script => {
            const g = new module.exports.ReefKeeper(5);
            const console = {log(value) { result = JSON.parse(value); }};
            // The game's performance, by its performance.js, as the result it publishes would have it.
            const performance = () => RealtimeResult.performance({score: g.score, frames: g.frame, milestones: g.milestones});
            let result;
            eval(script);
            return result;
        }""", script)
    yield evaluate


def test_idle_loses_the_school_and_stops_immediately(model):
    result = model("""
      while (!g.done && g.frame < 1440) g.step({});
      const ended = g.frame;
      g.step({mouse:[0,0], mouse_down:['left']});
      console.log(JSON.stringify([g.fish.length, g.done, g.reason, g.score, ended, g.frame, g.milestones, performance()]));
    """)
    count, done, reason, score, at, after, milestones, performance = result
    assert (count, done, reason, score) == (0, True, "School lost", 0)
    assert 0 < at == after < 1440
    assert milestones == {"first_repel": None, "wave_5": None, "wave_9": None, "protected": None} and performance == 0

def test_bite_and_missed_pulse_still_allow_full_credit(model):
    result = model("""
      let missed = false, before = null;
      while (!g.done) {
        const s = g.sharks[0];
        if (g.fish.length < 3 && s && !missed) {
          g.step({mouse:[10,10],mouse_down:['left'],mouse_up:['left']});
          missed = true;
        } else if (g.fish.length < 3 && s) {
          g.step({mouse:[s.x,s.y],mouse_down:['left'],mouse_up:['left']});
        } else g.step({});
        if (g.frame === 1031) before = g.score;
      }
      console.log(JSON.stringify([g.frame,g.fish.length,g.repelled,before,g.score,g.reason,g.milestones,performance()]));
    """)
    *played, milestones, performance = result
    assert played == [1032, 2, 15, 15, 16, "Reef protected"]
    # Every milestone, the goal last, at the frame the tide turns.
    assert None not in milestones.values() and milestones["protected"] == 1032 == max(milestones.values())
    assert performance == 1


def test_a_miss_recharges_once_and_a_new_tap_can_rescue_the_same_fish(model):
    result = model("""
      while (!g.sharks[0]) g.step({});
      g.step({mouse:[0,0],mouse_down:['left']});
      for(let i=0;i<23;i++) g.step({mouse:[g.sharks[0].x,g.sharks[0].y],mouse_down:['left'],mouse_up:['left']});
      const before = g.repelled;
      g.step({mouse:[g.sharks[0].x,g.sharks[0].y],mouse_down:['left'],mouse_up:['left']});
      while (!g.sharks[0]) g.step({});
      // Moving the pointer over another shark without a new press cannot repel it.
      g.step({mouse:[g.sharks[0].x,g.sharks[0].y]});
      console.log(JSON.stringify([before,g.repelled,Boolean(g.sharks[0]),g.fish.length]));
    """)
    assert result == [0, 1, True, 3]


def test_late_waves_and_two_hit_sharks(model):
    result = model("""
      const sizes=[], hits=[];
      let wave = 0;
      while (!g.done) {
        if (wave !== g.wave) {
          wave = g.wave;
          sizes.push(g.sharks.length);
          hits.push(g.sharks.map(s => s.hitsLeft));
          if (g.sharks.length===2 && (g.sharks[0].face===g.sharks[1].face ||
              g.sharks[0].target===g.sharks[1].target)) throw Error('unreadable pair');
        }
        const s = g.sharks[0], before = g.repelled;
        const partial = s && s.hitsLeft===2;
        g.step(s ? {mouse:[s.x,s.y],mouse_down:['left'],mouse_up:['left']} : {});
        if (partial && (!g.sharks.includes(s) || s.hitsLeft!==1 || g.repelled!==before))
          throw Error('first pulse must leave one hit and award no repel');
      }
      console.log(JSON.stringify({sizes,hits,score:g.score,total:g.repelled}));
    """)
    assert result["sizes"] == [1]*8 + [2]*4
    assert result["hits"] == [[1]]*4 + [[2],[1],[2],[1]] + [[2,1]]*4
    assert (result["score"], result["total"]) == (16,16)


@pytest.mark.parametrize("waves, performance", [(0, 0), (1, 0.01), (4, 0.1), (8, 0.3), (12, 1)])
def test_the_performance_counts_the_highest_stage_reached(model, waves, performance):
    """A player that sends every shark away through this many waves and then stops: the first shark is the tutorial,
    0.01, a fish safe at wave 5, after the four waves of one plain shark, 0.1, at wave 9, after the four with sharks
    marked 2, 0.3, and until the tide turns, 1.0. Stopping costs the fish, one shark at a time, and ends the game."""
    result = model(f"""
      while (!g.done) {{
        const s = g.wave <= {waves} && g.sharks[0];
        g.step(s ? {{mouse:[s.x,s.y],mouse_down:['left'],mouse_up:['left']}} : {{}});
      }}
      console.log(JSON.stringify([g.milestones, g.reason, performance()]));
    """)
    milestones, reason, played = result
    assert played == performance
    assert reason == ("Reef protected" if waves == 12 else "School lost")
    reached = [id for id, frame in milestones.items() if frame is not None]
    assert reached == ["first_repel", "wave_5", "wave_9", "protected"][:[0, 0.01, 0.1, 0.3, 1].index(performance)]


def test_the_result_the_page_publishes_is_kept_by_the_logging_endpoint(browser):
    """The result has milestones and gameplay, which the logging endpoint, deploy/recordings/rules.js, must accept, or
    people's games of it cannot be saved."""
    page = browser.new_page()
    page.goto(Path(__file__).with_name("index.html").as_uri() + "?mode=step")
    page.wait_for_function("() => window.realtimeEnv !== undefined")
    result = page.evaluate("""() => {
        const env = realtimeEnv;
        let s = env.reset(5);
        while (!s.done) s = env.step({});
        return s.result;
    }""")
    page.close()
    assert result["performance"] == 0 and list(result["milestones"]) == ["first_repel", "wave_5", "wave_9", "protected"]
    assert result["gameplay"] == {"fish_surviving": 0, "sharks_repelled": 0}
    assert _refusal({"game": "reef-keeper", "score": result["score"], "frames": result["frames"], "milestones": result["milestones"],
                     "gameplay": result["gameplay"], "result": result}) is None
