// The performance of finished games by each game's own performance.js, for scripts outside the browser, such as the
// leaderboards when a game's function changes and its recorded results are scored again.
//
//   echo '{"game": "clear-two", "result": {"score": 2, "frames": 900, "milestones": {...}}}' | node games/performance_of.mjs
//
// It reads one JSON line per finished game, {game, result}, where result has the result's score, frames and milestones, and
// its latency and gameplay where the game reports them, and writes each one's performance on a line of its own.
import { readFileSync } from "node:fs";
import { createInterface } from "node:readline";
import vm from "node:vm";

const functions = new Map();
// Each renamed game's old name, which its older results still have, to its name now.
const RENAMED = JSON.parse(readFileSync(new URL("index.json", import.meta.url), "utf8")).renamed || {};

function performance(game) {
  if (!/^[a-z0-9]+(-[a-z0-9]+)*$/.test(game)) throw new Error(`not a game's name: ${game}`);
  if (Object.hasOwn(RENAMED, game)) game = RENAMED[game];
  if (!functions.has(game)) {
    const context = { RealtimeResult: {} };
    vm.runInNewContext(readFileSync(new URL(`${game}/performance.js`, import.meta.url), "utf8"), context);
    functions.set(game, context.RealtimeResult.performance);
  }
  return functions.get(game);
}

for await (const line of createInterface({ input: process.stdin })) {
  if (!line.trim()) continue;
  const { game, result } = JSON.parse(line);
  console.log(JSON.stringify(performance(game)(JSON.parse(JSON.stringify(result)))));
}
