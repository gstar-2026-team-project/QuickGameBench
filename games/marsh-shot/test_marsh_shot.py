"""Wave progression, replay and terminal timing through the public step interface."""
import asyncio

from games.test_games import _evaluate, _refusal


def test_partial_pair_restarts_with_both_birds_and_preserves_points():
    scores, result = asyncio.run(_evaluate("marsh-shot", """() => {
        const env = realtimeEnv;
        env.reset(5);
        const shot = mouse => env.step({mouse,mouse_down:["left"],mouse_up:["left"]});
        const scores = [[396,335],[106,197],[662,442],[0,0],[0,0],[662,442],[328,369]]
            .map(p => shot(p).score);
        let s;
        do { s = env.step({}); } while (!s.done);
        return [scores,s.result];
    }"""))
    assert scores == [5, 15, 15, 15, 15, 15, 35]
    assert result["score"] == 35 and result["performance"] == 0.1  # three waves cleared, by performance.js
    assert result["frames"] == 960 and result["gameplay"] == {"waves_cleared": 3}
    assert _refusal({"game": "marsh-shot", "score": result["score"], "frames": result["frames"], "gameplay": result["gameplay"], "result": result}) is None


def test_final_frame_can_clear_the_fifth_wave():
    end, later = asyncio.run(_evaluate("marsh-shot", """() => {
        const env = realtimeEnv;
        env.reset(5);
        for (let i = 0; i < 953; i++) env.step({});
        // Its 150-pixel traverse puts it near the end of the pass on frame 954.
        let s;
        for (const mouse of [[255,309],[106,197],[662,442],[328,369],[91,385],[657,256],[318,158]])
            s = env.step({mouse,mouse_down:["left"],mouse_up:["left"]});
        return [s.result,env.step({}).result];
    }"""))
    assert end == later and end["score"] == 100 and end["performance"] == 1
    assert end["frames"] == end["milestones"]["wave_5"] == 960


def test_opening_glide_and_seeded_pair_launches():
    values = asyncio.run(_evaluate("marsh-shot", """() => {
        const env = realtimeEnv;
        env.reset(5);
        for (let i=0; i<24; i++) env.step({});
        return [[366,326],[106,197],[662,442],[328,369],[91,385],[657,256],[318,158]]
          .map(mouse => env.step({mouse,mouse_down:["left"],mouse_up:["left"]}).score);
    }"""))
    assert values == [5,15,15,35,60,60,100]


def test_the_score_is_never_drawn():
    """The panel right of the shots stays the same as the score rises, and the end card has only its title."""
    hud, brightest, score = asyncio.run(_evaluate("marsh-shot", """() => {
        const env = realtimeEnv;
        const crop = (x0, y0, x1, y1) => {
            const rgb = atob(env.frameRGB()), rows = [];
            for (let y = y0; y < y1; y++) rows.push(rgb.slice((y*768+x0)*3, (y*768+x1)*3));
            return rows.join("");
        };
        env.reset(5);
        const before = crop(660, 702, 745, 754);
        const shot = mouse => env.step({mouse,mouse_down:["left"],mouse_up:["left"]});
        for (const p of [[396,335],[106,197],[662,442],[0,0],[0,0],[662,442],[328,369]]) shot(p);
        const after = crop(660, 702, 745, 754);
        let s;
        do { s = env.step({}); } while (!s.done);
        // Below the title, where the score used to be.
        const card = Array.from(crop(190, 376, 578, 420), c => c.charCodeAt(0));
        return [before === after, Math.max(...card), s.score];
    }"""))
    assert hud and brightest < 80 and score == 35
