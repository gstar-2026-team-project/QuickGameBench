(() => {
  const controls = PrismPad;
  const normalize = (k) => (k.length === 1 ? k.toLowerCase() : k);
  const canvas = /** @type {HTMLCanvasElement} */ (
    document.querySelector("#screen")
  );
  const params = new URLSearchParams(location.search);
  const rgbOnly = params.get("mode") === "step" && params.get("output") === "rgb";
  const surface = new Storybook.Surface(canvas, !rgbOnly);
  const draw = createVaultArt(surface, controls.buttons);
  const game = new PrismVault.Game();
  const emptyAction = () => ({
    mouse: null,
    mouse_down: [],
    mouse_up: [],
    keys_down: [],
    keys_up: [],
  });

  const revision = new URL(document.currentScript.src).searchParams.get("v");
  const practice = params.get("mode") !== "step";
  let changed;
  let milestones;
  const env = {
    fps: PrismVault.FPS,
    size: 768,
    state() {
      return { frame: game.frame, score: game.cores, done: game.done, changed, milestones: { ...milestones } };
    },
    reset(seed = 0) {
      game.reset(seed);
      milestones = Object.fromEntries(Array.from({ length: PrismVault.GOAL }, (_, i) => [`gate_${i + 1}`, null]));
      surface.resetDelta();
      changed = true;
      draw(game);
      return this.state();
    },
    step(action) {
      changed = !game.done;
      if (changed) {
        const previous = game.cores;
        game.step(action);
        if (game.cores > previous) milestones[`gate_${game.cores}`] = game.frame;
        changed = draw(game, false, practice);
      }
      return this.state();
    },
    frameRGB() {
      return surface.frameRGB();
    },
    frameDelta() {
      return surface.frameDelta();
    },
    frameDeltaBytes() {
      return surface.frameDelta(true);
    },
    framePatches() {
      return surface.framePatches();
    },
  };

  if (params.get("mode") === "step") {
    RealtimeResult.load("game.json?v=" + revision).then(info => {
      window.realtimeEnv = RealtimeResult.publish(env, info);
      window.realtimeEnv.reset(Number(params.get("seed") || 0));
    });
    return;
  }
  if (location.protocol !== "file:") {
    const player = document.createElement("script");
    player.src = "../player.js?gameRev=" + revision;
    document.body.append(player);
    return;
  }

  let pending = emptyAction(),
    started = false,
    seed = Number(params.get("seed") || 0);
  function position(e) {
    const r = canvas.getBoundingClientRect();
    pending.mouse = [
      Math.round(((e.clientX - r.left) * 768) / r.width),
      Math.round(((e.clientY - r.top) * 768) / r.height),
    ];
  }
  window.addEventListener("keydown", (event) => {
    const key = normalize(event.key);
    if (
      ![
        "Enter",
        "ArrowLeft",
        "ArrowRight",
        "ArrowUp",
        "ArrowDown",
        " ",
      ].includes(key)
    )
      return;
    event.preventDefault();
    if (event.repeat) return;
    if (!started || game.done) {
      if (key === "Enter") {
        started = true;
        env.reset(seed++);
        pending = emptyAction();
      }
    } else pending.keys_down.push(key);
  });
  window.addEventListener("keyup", (event) =>
    pending.keys_up.push(normalize(event.key)),
  );
  window.addEventListener("blur", () =>
    pending.keys_up.push(...game.held, ...pending.keys_down),
  );
  controls.bind(
    canvas,
    (action) => {
      if (action.keys_down) pending.keys_down.push(...action.keys_down);
      if (action.keys_up) pending.keys_up.push(...action.keys_up);
    },
    () => {
      if (!started || game.done) {
        started = true;
        env.reset(seed++);
        pending = emptyAction();
      }
    },
  );
  let pointer = null;
  canvas.addEventListener("pointermove", (e) => {
    if (
      e.pointerId === pointer ||
      (pointer === null && e.pointerType === "mouse")
    )
      position(e);
  });
  canvas.addEventListener("pointerdown", (e) => {
    if (
      e.pointerType === "touch" ||
      e.button !== 0 ||
      pointer !== null ||
      !e.isPrimary
    )
      return;
    pointer = e.pointerId;
    canvas.setPointerCapture(pointer);
    if (!started || game.done) {
      started = true;
      env.reset(seed++);
      pending = emptyAction();
    }
    position(e);
    pending.mouse_down.push("left");
  });
  function release(e) {
    if (
      pointer === null ||
      (e instanceof PointerEvent && e.pointerId !== pointer)
    )
      return;
    if (e.type === "pointerup") position(e);
    const id = pointer;
    pointer = null;
    pending.mouse_up.push("left");
    if (canvas.hasPointerCapture(id)) canvas.releasePointerCapture(id);
  }
  for (const type of ["pointerup", "pointercancel", "lostpointercapture"])
    canvas.addEventListener(type, release);
  window.addEventListener("blur", release);
  canvas.addEventListener("contextmenu", (e) => e.preventDefault());
  env.reset(seed);
  draw(game, true);
  setInterval(() => {
    if (started && !game.done) env.step(pending);
    pending = emptyAction();
  }, 1000 / PrismVault.FPS);
})();
