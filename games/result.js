// The result a game publishes in step mode when its episode ends, for the framework and RL trainers. See games/REQUIREMENTS.md.
//
// Each game's index.html loads this script, then the game's performance.js, then its own script. performance.js sets
// RealtimeResult.performance to the game's own function, which turns the result of a finished game into its performance,
// from 0.0 to 1.0, however that game sees fit. In step mode the game loads its game.json with RealtimeResult.load(),
// before the first reset, and then wraps its realtimeEnv with RealtimeResult.publish(env, info): from the step whose
// state has done true on, the state carries
//   result: {score, performance, frames, milestones, and latency and gameplay where the game reports them}
// where performance is the game's function applied to the rest of the result.
// A game defines no reward: the trainer alone defines one, from the score, milestones, latency and gameplay. Before done the
// state has no result, and the result stays the same on later steps until the next reset. reset and step stay synchronous.
// The player shows a person only the performance.
(() => {
  "use strict";

  // The result of a finished episode, from its final state and the game's performance function, which gets a copy of
  // the rest of the result, so it cannot change it.
  function of(info, state) {
    const rest = { frames: state.frame, milestones: { ...(state.milestones || {}) } };
    for (const k of ["latency", "gameplay"]) if (state[k] != null) rest[k] = JSON.parse(JSON.stringify(state[k]));
    const performance = info.performance(JSON.parse(JSON.stringify({ score: state.score, ...rest })));
    return { score: state.score, performance, ...rest };
  }

  // A JSON file beside the page, game.json among them. XMLHttpRequest rather than fetch, since a page opened as a file can
  // read files beside it only that way (framework/browser.py starts Chrome with --allow-file-access-from-files).
  function json(url) {
    return new Promise((ok, bad) => {
      const xhr = new XMLHttpRequest();
      xhr.open("GET", url);
      xhr.onload = () => {
        try { ok(JSON.parse(xhr.responseText)); } catch (e) { bad(new Error(`${url} is not JSON: ${e.message}`)); }
      };
      xhr.onerror = () => bad(new Error(`could not load ${url}`));
      xhr.send();
    });
  }

  // game.json, with the game's performance function, from its performance.js, as its performance. Any other JSON file,
  // such as a sprite atlas, is loaded as it is.
  function load(url = "game.json") {
    if (!new URL(url, location.href).pathname.endsWith("/game.json")) return json(url);
    if (typeof RealtimeResult.performance !== "function")
      return Promise.reject(new Error("the game's performance.js, loaded before its script, must set RealtimeResult.performance"));
    return json(url).then(info => ({ ...info, performance: RealtimeResult.performance }));
  }

  // The game's realtimeEnv, with the result added to every state from done on.
  function publish(env, info) {
    let result = null;
    const withResult = state => {
      if (state.done && result === null) result = of(info, state);
      return result === null ? state : { ...state, result: JSON.parse(JSON.stringify(result)) };
    };
    const { reset, step } = env;
    env.reset = function (seed) { result = null; return withResult(reset.call(this, seed)); };
    env.step = function (action) { return withResult(step.call(this, action)); };
    return env;
  }

  window.RealtimeResult = { of, load, publish };
})();
