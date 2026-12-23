"use strict";

(async () => {
  const params = new URLSearchParams(location.search);
  if (location.protocol !== "file:" && params.get("mode") !== "step") {
    const script = document.createElement("script");
    script.src = "../player.js?gameRev=remap-2";
    document.body.append(script);
    return;
  }
  function loadImage(src) {
    const image = new Image();
    image.src = src;
    return image.decode().then(() => image);
  }
  const [info, reef, sheet, atlas] = await Promise.all([
    RealtimeResult.load("game.json?v=remap-2"), loadImage("assets/reef.webp?v=remap-2"), loadImage("assets/sprites.png?v=remap-2"),
    RealtimeResult.load("assets/sprites.json?v=remap-2"),
  ]);
  const canvas = document.getElementById("screen");
  const view = new TideView(canvas, reef, sheet, atlas);
  let round;
  function state(changed) {
    return { frame: round.frame, score: round.score, done: !!round.reason, reason: round.reason,
      hearts: round.hearts, changed, milestones: { ...round.milestones } };
  }
  const published = RealtimeResult.publish({
    fps: 24, size: 768,
    reset(seed = 0) {
      round = new TideRound(seed);
      view.draw(round);
      return state(true);
    },
    step(action) {
      if (round.reason) return state(false);
      round.step(action);
      view.draw(round);
      return state(true);
    },
    frameDeltaBytes() {
      const rgba = view.ctx.getImageData(0, 0, 768, 768).data;
      const rgb = new Uint8Array(768 * 768 * 3);
      for (let src = 0, dst = 0; src < rgba.length; src += 4) {
        rgb[dst++] = rgba[src]; rgb[dst++] = rgba[src + 1]; rgb[dst++] = rgba[src + 2];
      }
      return {x: 0, y: 0, w: 768, h: 768, rgb};
    },
    frameRGB() {
      const {rgb} = this.frameDeltaBytes();
      if (rgb.toBase64) return rgb.toBase64();
      const chunks = [];
      for (let i = 0; i < rgb.length; i += 32768) chunks.push(String.fromCharCode(...rgb.subarray(i, i + 32768)));
      return btoa(chunks.join(""));
    },
  }, info);
  let latest;
  const env = {
    ...published,
    reset(seed) { latest = published.reset(seed); return structuredClone(latest); },
    step(action) { latest = published.step(action); return structuredClone(latest); },
    state() { return structuredClone(latest); },
  };
  const seed = Number(params.get("seed") || 0);
  env.reset(seed);
  window.realtimeEnv = env;
  if (params.get("mode") === "step") return;

  const welcome = document.getElementById("welcome");
  const restart = document.getElementById("restart");
  let input = null, clock = null;
  function start() {
    welcome.close();
    restart.hidden = true;
    input = null;
    env.reset(seed);
    clock = setInterval(() => {
      const next = env.step({ mouse: input });
      input = null;
      if (next.done) { clearInterval(clock); restart.hidden = false; restart.focus(); }
    }, 1000 / env.fps);
  }
  function steer(event) {
    const box = canvas.getBoundingClientRect();
    input = [768 * (event.clientX - box.left) / box.width, 768 * (event.clientY - box.top) / box.height];
  }
  canvas.addEventListener("pointerdown", event => { canvas.setPointerCapture(event.pointerId); steer(event); });
  canvas.addEventListener("pointermove", steer);
  document.getElementById("brief").textContent = info.brief;
  document.getElementById("start").onclick = restart.onclick = start;
  welcome.addEventListener("cancel", event => event.preventDefault());
  welcome.showModal();
})().catch(error => {
  document.body.textContent = "Tide Turn could not load its game files.";
  console.error(error);
});
