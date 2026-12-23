import base64
import unittest
from pathlib import Path

import numpy as np
from playwright.sync_api import sync_playwright

from oracle.solver import target


class TideTurnTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.driver = sync_playwright().start()
        cls.browser = cls.driver.chromium.launch(args=["--allow-file-access-from-files"])
        cls.page = cls.browser.new_page()
        cls.page.goto(Path(__file__).with_name("index.html").as_uri() + "?mode=step")
        cls.page.wait_for_function("window.realtimeEnv !== undefined")

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.driver.stop()

    def reset(self, seed):
        return self.page.evaluate("seed => realtimeEnv.reset(seed)", seed)

    def swim(self, point, steps):
        return self.page.evaluate("""([point, steps]) => {
            let state;
            for (let i = 0; i < steps; i++) {
                state = realtimeEnv.step(i === 0 ? { mouse: point } : {});
                if (state.done) break;
            }
            return state;
        }""", [point, steps])

    def picture(self):
        encoded = self.page.evaluate("realtimeEnv.frameRGB()")
        return np.frombuffer(base64.b64decode(encoded), dtype=np.uint8).reshape(768, 768, 3)

    def test_idle_never_earns_a_bite(self):
        self.reset(5)
        state = self.swim(None, 1080)
        self.assertTrue(state["done"])
        self.assertLessEqual(state["frame"], 1080)
        for key in ("score", "performance"):
            self.assertEqual(state["result"][key], 0)

    def test_partial_score_survives_until_the_end(self):
        self.reset(5)
        first = self.swim([376, 360], 12)
        self.assertEqual(first["score"], 1)
        end = self.swim(None, 1080)
        self.assertEqual(end["result"]["score"], 1)
        self.assertEqual(end["result"]["performance"], 0.01)  # the first small fish, by performance.js

    def test_shark_costs_one_heart_at_either_grown_size(self):
        # Wait in the path of the first seed-5 crossing, including the overlap
        # after the initial hit. Protection prevents a second loss on this pass.
        for bites in (5, 7):
            with self.subTest(bites=bites):
                state = self.reset(5)
                while state["score"] < bites and not state["done"]:
                    state = self.swim(target(np.asarray(self.picture())), 8)
                self.assertEqual(state["score"], bites)
                self.assertEqual(state["hearts"], 3)
                after = self.swim([400, 194], 215 - state["frame"])
                self.assertFalse(after["done"])
                self.assertEqual(after["hearts"], 2)
                self.assertGreaterEqual(after["score"], bites)
                self.assertEqual(after["milestones"]["second_growth"] is not None, bites == 7)
                if bites == 7:
                    # At full size, only the shark can deal damage.
                    after = self.swim([400, 245], 245)
                    self.assertFalse(after["done"])
                    self.assertEqual(after["hearts"], 1)
                    end = self.swim([400, 261], 260)
                    self.assertEqual(end["reason"], "caught")
                    self.assertEqual(end["hearts"], 0)
                    self.assertEqual(end["result"]["score"], 7)

    def test_visible_goals_clear_and_input_replays(self):
        for seed in (0, 5, 17, 23):
            with self.subTest(seed=seed):
                state = self.reset(seed)
                actions = []
                while not state["done"]:
                    point = target(np.asarray(self.picture()))
                    actions.append(point)
                    state = self.swim(point, 8)
                self.assertEqual(state["reason"], "clear")
                self.assertEqual(state["result"]["score"], 8)
                self.assertEqual(state["result"]["performance"], 1)
                checkpoints = list(state["milestones"].values())
                self.assertEqual(checkpoints, sorted(set(checkpoints)))
                self.assertEqual(checkpoints[-1], state["frame"])
                self.assertGreaterEqual(checkpoints[-1] - checkpoints[-2], 14)
                self.assertEqual(self.page.evaluate("realtimeEnv.state()"), state)
                if seed == 0:
                    self.assertLess(state["hearts"], 3)
                self.assertEqual(self.swim([0, 0], 1)["result"], state["result"])
                final_frame = self.picture().tobytes()
                self.reset(seed)
                for point in actions:
                    replay = self.swim(point, 8)
                self.assertEqual(replay, state)
                self.assertEqual(self.picture().tobytes(), final_frame)


if __name__ == "__main__":
    unittest.main()
