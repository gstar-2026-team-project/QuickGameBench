// Fixed-step adapter for the shared player and Harbor engine.
(() => {
  "use strict";
  const params = new URLSearchParams(location.search), stepMode = params.get("mode") === "step";
  // People play through the player, with the same frames and timing as solvers: it takes over this page.
  if (!stepMode && location.protocol !== "file:") {
    const player = document.createElement("script");
    player.src = "../player.js?gameRev=" + encodeURIComponent(new URL(document.currentScript.src).searchParams.get("v"));
    document.body.append(player);
    return;
  }

  const rulesUrl = new URL("game.json", document.currentScript.src);
  rulesUrl.search = new URL(document.currentScript.src).search;
  const { Race, HZ } = SummitRace;
  // Milestones, in game.json's order: the gates the car passes, in metres along the course, and its top speed.
  const GATES = { start_gate: 16, first_gate: 790, second_gate: 1550, finish_line: SummitRace.FINISH };
  const TOP_SPEED = 60;  // m/s, 216 km/h on asphalt
  const MILESTONES = ["start_gate", "top_speed", "first_gate", "second_gate", "finish_line"];
  const view = new SummitView(document.getElementById("screen")), race = new Race(0), surface = view.surface;
  const prior = new Uint32Array(surface.words.length);
  let milestones = {}, changed = true;

  function reach() {
    const reached = id => { if (milestones[id] === null) milestones[id] = race.frame; };
    for (const [id, z] of Object.entries(GATES)) if (race.distance >= z) reached(id);
    if (race.speed >= TOP_SPEED) reached("top_speed");
  }

  // ---------- the step-mode contract ----------
  const env = {
    fps: HZ,
    size: 768,
    reset(seed = 0) {
      race.reset(seed);
      milestones = Object.fromEntries(MILESTONES.map(id => [id, null]));
      surface.resetDelta(); view.draw(race); changed = true;
      return this.state();
    },
    step(action = {}) {
      if (race.done) { changed = false; return this.state(); }
      prior.set(surface.words);
      race.step(action); reach(); view.draw(race);
      changed = false;
      for (let i = 0; i < prior.length; i++) if (surface.words[i] !== prior[i]) { changed = true; break; }
      return this.state();
    },
    state() { return { frame: race.frame, score: race.score, done: race.done, changed, gameplay: race.gameplay, milestones: { ...milestones } }; },
    frameRGB: () => surface.rgb(),
    frameDelta: () => surface.delta(),
    frameDeltaBytes: () => surface.delta(true),
  };

  if (stepMode) {
    if (params.get("debug")) window.summitRush = { race, view };  // lets tests read the rules' state and set up a scene
    // The result's performance comes from performance.js, with game.json, loaded before the first reset (see ../result.js).
    RealtimeResult.load(rulesUrl.href).then(info => {
      window.realtimeEnv = RealtimeResult.publish(env, info);
      window.realtimeEnv.reset(Number(params.get("seed") || 0));
    }, e => console.error(`${e.message}: the game needs its game.json in step mode`));
    return;
  }

  // Opened as a local file: play directly with a 24 fps clock, for development.
  const empty = () => ({ keys_down: [], keys_up: [] });
  let pending = empty(), started = false, seed = Number(params.get("seed") || 0);
  window.addEventListener("keydown", (e) => {
    if (e.repeat) return;
    if (!started || race.done) { if (e.key === "Enter") { started = true; env.reset(seed++); pending = empty(); } return; }
    e.preventDefault();
    pending.keys_down.push(e.key);
  });
  window.addEventListener("keyup", (e) => { if (started) pending.keys_up.push(e.key); });
  env.reset(seed);
  view.rect(204, 330, 360, 60, "#162a36");
  view.text("PRESS ENTER TO START", 230, 345, 26, "#f8f5e8");
  surface.present();
  setInterval(() => { if (started && !race.done) env.step(pending); pending = empty(); }, 1000 / HZ);
})();
