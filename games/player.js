// Human player for the realtime games.
//
// Server mode: frames come from framework.server as raw RGB over WebSocket, and keyboard and
// mouse actions go back on the same connection. Used with a local server.
// Browser mode: with no server (GitHub Pages, a plain static server), the game runs in a
// hidden frame on this page, and each frame is drawn as the game drew it.
// People cannot pause: the player never sends Escape, which a game server takes as a pause (see framework/server.py),
// and the game never sees it.
//
// It runs on games/, the list of games, and on each game's own page, games/<name>/, whose index.html loads this script in its place.
// The game comes from that path or from the game parameter, and without one the page lists the games, on a game server,
// or else sends people to the homepage's grid of games (../index.html#games), which is the site's list.
// server is the base URL of a game server, and seed fixes the game's seed, else the game's own seed in its game.json, else a random one.
(() => {
  "use strict";
  const SIZE = 768, FPS = 24, PAUSE = "Escape";  // a game server's pause key, which the player never sends
  // Paths are resolved from this script's own location, the site's games/ folder, so the page can be anywhere.
  const ROOT = new URL("../", document.currentScript.src);
  const at = path => new URL(path, ROOT).href;
  const params = new URLSearchParams(location.search);
  const gameRevision = new URL(document.currentScript.src).searchParams.get("gameRev");
  const gameAsset = path => {
    const url = new URL(at(path));
    if (gameRevision) url.searchParams.set("v", gameRevision);
    return url.href;
  };
  const GAME = params.get("game") || (location.pathname.match(/\/games\/([^/]+)\/(?:index\.html)?$/) || [])[1] || null;
  // username names the person playing, and goes with each game they send, for the humans' leaderboard.
  // username.js keeps it on every link to another of the site's pages.
  const USERNAME = (params.get("username") || "").trim().slice(0, 32);
  // exam is the id of a sitting of the exam (../exam/), which plays each game here in turn, and goes with each game too,
  // so the humans' leaderboard leaves the exam's games out. In the exam, the end screen goes on to the next game, or
  // with last, the exam's last game, finishes the exam, rather than playing this one again.
  const EXAM = (params.get("exam") || "").slice(0, 64), LAST = params.has("last");
  const $ = id => document.getElementById(id);
  // A phone: a touchscreen with no pointer to hover. The list of games puts first those its tags say it can play.
  const PHONE = matchMedia("(hover: none) and (pointer: coarse)").matches;
  // In a frame on another page, such as the homepage's, the game alone fills the frame, with no way back, and the page
  // is told when a game is over.
  const EMBEDDED = window.top !== window.self;
  const inExam = () => EXAM && EMBEDDED;
  // How the start and end screens say to start, by the game's tags: Enter for a game that needs the keyboard, else a
  // click for one that needs the mouse, else a tap or Enter. Enter and a click or tap start every game alike.
  let needsKeyboard = false, needsMouse = false;
  const startHint = again => {
    if (again && inExam()) return `Click or press <kbd>Enter</kbd> ${LAST ? "to finish the exam" : "for the next game"}`;
    const what = again ? "play again" : "start";
    if (needsKeyboard) return `Press <kbd>Enter</kbd> to ${what}`;
    if (needsMouse) return `Click to ${what}`;
    return `Tap or press <kbd>Enter</kbd> to ${what}`;
  };

  // The page itself: replaces whatever was there, such as a game's own canvas.
  document.head.querySelectorAll("style").forEach(style => style.remove());
  // The site's bar, as on every page, then the player's own look.
  document.head.append(Object.assign(document.createElement("link"), { rel: "stylesheet", href: gameAsset("games/site-bar.css") }));
  const css = document.createElement("link");
  css.rel = "stylesheet";
  css.href = gameAsset("games/player.css");
  document.head.append(css);
  document.head.append(Object.assign(document.createElement("script"), { src: at("games/username.js") }));
  // The site's mark, as on its other pages (../index.html): the tab's icon.
  const MARK = `<rect width="32" height="32" rx="7" fill="#6ea2ff"/><path d="M6.9 7.5v17l11.8-8.5zM15.4 7.5v17l11.8-8.5z" fill="#12141c"/>`;
  document.head.append(Object.assign(document.createElement("link"), {
    rel: "icon", href: "data:image/svg+xml," + encodeURIComponent(`<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">${MARK}</svg>`),
  }));
  document.body.innerHTML = `
<header class="top home" id="home" hidden></header>
<div class="stage">
  <canvas id="view" width="768" height="768" tabindex="0" aria-label="Game"></canvas>
  <div class="overlay" id="overlay">
    <div>
      <h1 id="title">Loading…</h1>
      <p id="mode"></p>
      <p id="brief"></p>
      <p id="hint"></p>
      <p id="notice"></p>
    </div>
  </div>
</div>
<div class="games" id="games" hidden>
  <header class="top" id="games-bar" data-current="games"></header>
  <main class="wrap">
    <h1>Games</h1>
    <p class="intro">Each game has one goal and ends on its own within a minute. It runs in real time and does not wait for you.</p>
    <ul id="game-list"></ul>
  </main>
</div>`;
  if (EMBEDDED) document.body.classList.add("embedded");
  // The site's bar, as on every page, which site-bar.js draws once it loads: on a game's page, with its way back to the
  // games, and above the list of games.
  $("home").dataset.games = $("games-bar").dataset.games = at("games/");
  document.head.append(Object.assign(document.createElement("script"), { src: gameAsset("games/site-bar.js") }));
  // A bar's links changed: drawn again at once if site-bar.js has drawn the bar already, and else drawn so when it loads.
  const setBar = (bar, data) => { Object.assign(bar.dataset, data); window.siteBar?.(bar); };

  // A game's brief is plain text, where [Key] marks a key and is drawn as a key cap.
  const showBrief = (el, text) => {
    el.replaceChildren();
    (text || "").split(/\[([^\]]+)\]/).forEach((part, i) => {
      if (i % 2) { const key = document.createElement("kbd"); key.textContent = part; el.append(key); }
      else el.append(part);
    });
  };

  // The bar above a game, its link to the games keeping the server if one was given.
  if (GAME && !EMBEDDED) {
    $("home").hidden = false;
    document.body.classList.add("barred");
    if (params.get("server")) setBar($("home"), { games: at("games/?server=" + encodeURIComponent(params.get("server"))) });
  }

  // ---------- with no game chosen, list the games ----------
  // On the site, with no game server behind it, the homepage's grid of games is the list, so this page sends people
  // there, ?username= and all. A game server serves only the games, so it lists them here, and so does the site with
  // ?server=, as the games' links must keep the server.
  if (!GAME) {
    (async () => {
      document.querySelector(".stage").hidden = true;
      const json = url => fetch(url, { cache: "no-store" }).then(r => r.ok ? r.json() : null).catch(() => null);
      const served = await json(at("api/games"));
      if (!served && !params.get("server")) { location.replace(new URL(`${location.search}#games`, ROOT).href); return; }
      document.body.classList.add("list");
      document.title = "QuickGameBench games";
      $("games").hidden = false;
      // A game server serves only the games, so the site's other pages are not there to link to.
      if (served) setBar($("games-bar"), { links: "" });
      const names = (served || await json(at("games/index.json")) || { games: [] }).games;
      // Every game's game.json at once, so the whole list appears together.
      const infos = await Promise.all(names.map(name =>
        fetch(at(`games/${encodeURIComponent(name)}/game.json`)).then(r => r.json()).catch(() => ({}))));
      // On a phone, the games its tags say it can play come first, each group in the list's own order.
      const later = i => PHONE && !(infos[i].tags || {}).plays_on_phone ? 1 : 0;
      const order = names.map((_, i) => i).sort((a, b) => later(a) - later(b) || a - b);
      // Each game is a card that opens it: its thumbnail, a frame from the middle of the oracle's game (games/thumbnails.py),
      // its title, its brief, and what a person needs to play it, by its tags.
      const TAGS = [["needs_keyboard", "Keyboard"], ["needs_mouse", "Mouse"], ["plays_on_phone", "Phone"]];
      for (const i of order) {
        const name = names[i];
        const info = { title: name, brief: "", ...infos[i] };
        const li = document.createElement("li"), a = document.createElement("a");
        a.className = "game";
        a.href = at(`games/${encodeURIComponent(name)}/`) + (params.get("server") ? `?server=${encodeURIComponent(params.get("server"))}` : "");
        const img = document.createElement("img");
        img.src = at(`games/${encodeURIComponent(name)}/thumbnail.webp`); img.alt = "";
        img.width = img.height = 384; img.loading = "lazy";
        img.onerror = () => img.remove();
        const text = document.createElement("div"); text.className = "text";
        const title = document.createElement("h2"); title.textContent = info.title;
        const p = document.createElement("p"); showBrief(p, info.brief);
        text.append(title, p);
        const tags = document.createElement("div"); tags.className = "tags";
        for (const [tag, label] of TAGS) if ((info.tags || {})[tag]) tags.append(Object.assign(document.createElement("span"), { textContent: label }));
        if (tags.children.length) text.append(tags);
        a.append(img, text); li.append(a); $("game-list").append(li);
      }
    })();
    return;
  }
  const view = $("view"), vctx = view.getContext("2d");
  const emptyAction = () => ({ mouse: null, mouse_down: [], mouse_up: [], keys_down: [], keys_up: [] });

  let transport = null;   // {kind: "server", base} or {kind: "browser"}
  let session = null;     // the running game, if any

  // ---------- drawing (shared) ----------
  // latest: the newest frame not yet drawn, {rgb} from a server or {canvas} in the browser
  let latest = null;
  const image = vctx.createImageData(SIZE, SIZE);
  function draw() {
    if (!latest) return;
    if (latest.rgb) {
      const rgb = latest.rgb, px = image.data;
      for (let i = 0, j = 0; i < rgb.length; i += 3, j += 4) { px[j] = rgb[i]; px[j + 1] = rgb[i + 1]; px[j + 2] = rgb[i + 2]; px[j + 3] = 255; }
      vctx.putImageData(image, 0, 0);
    } else vctx.drawImage(latest.canvas, 0, 0, SIZE, SIZE);
    latest = null;
  }
  (function paint() { requestAnimationFrame(paint); draw(); })();

  // ---------- input (shared) ----------
  const SCROLL_KEYS = new Set(["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", " "]);
  const held = new Set();
  function send(part) { if (session && !session.done) session.act({ ...emptyAction(), ...part }); }
  window.addEventListener("keydown", e => {
    if (!session || session.done) {
      if (e.key === "Enter") { e.preventDefault(); start(); }
      return;
    }
    if (SCROLL_KEYS.has(e.key)) e.preventDefault();
    if (e.key === PAUSE || e.repeat || held.has(e.key)) return;
    held.add(e.key);
    send({ keys_down: [e.key] });
  });
  window.addEventListener("keyup", e => { if (held.delete(e.key)) send({ keys_up: [e.key] }); });
  window.addEventListener("blur", () => { if (held.size) { send({ keys_up: [...held] }); held.clear(); } });
  const toGame = e => {
    const r = view.getBoundingClientRect();
    const clamp = v => Math.max(0, Math.min(SIZE - 1, Math.round(v)));
    return [clamp((e.clientX - r.left) / r.width * SIZE), clamp((e.clientY - r.top) / r.height * SIZE)];
  };
  const BUTTONS = ["left", "middle", "right"];
  let moved = null;
  // Capture the steering finger so a drag can finish outside the square player.
  let steeringPointer = null;
  const slices = GAME === "orchard-slash";
  if (slices) view.style.touchAction = "none";
  view.addEventListener("pointermove", e => {
    if (slices && e.pointerId === steeringPointer) {
      for (const point of e.getCoalescedEvents?.() || []) send({mouse:toGame(point)});
      send({mouse:toGame(e)});
    } else if (!slices || (steeringPointer === null && e.pointerType === "mouse")) moved = toGame(e);
  });
  view.addEventListener("pointerdown", e => {
    if (slices) {
      if (steeringPointer !== null || e.button !== 0 || !e.isPrimary) return;
      steeringPointer = e.pointerId; moved = null;
      view.setPointerCapture(e.pointerId);
    }
    send({ mouse: toGame(e), mouse_down: [BUTTONS[e.button] || "left"] });
  });
  function endSteering(point = null) {
    if (steeringPointer === null) return;
    const id = steeringPointer;
    steeringPointer = null; moved = null;
    send({mouse:point, mouse_up:["left"]});
    if (view.hasPointerCapture(id)) view.releasePointerCapture(id);
  }
  view.addEventListener("pointerup", e => {
    if (!slices) send({ mouse: toGame(e), mouse_up: [BUTTONS[e.button] || "left"] });
    else if (e.pointerId === steeringPointer) endSteering(toGame(e));
  });
  if (slices) {
    for (const type of ["pointercancel","lostpointercapture"])
      view.addEventListener(type, e => { if (e.pointerId === steeringPointer) endSteering(); });
    window.addEventListener("blur", () => endSteering());
  }
  view.addEventListener("contextmenu", e => e.preventDefault());
  // A click or tap on the start or end screen starts a game, as Enter does, but not one on a link there.
  $("overlay").addEventListener("click", e => { if ((!session || session.done) && !e.target.closest("a")) start(); });
  setInterval(() => { if (moved) { send({ mouse: moved }); moved = null; } }, 1000 / FPS);

  // ---------- server mode ----------
  function startServer(seed) {
    const ws = new WebSocket(transport.base.replace(/^http/, "ws").replace(/\/?$/, "/") + `ws/${encodeURIComponent(GAME)}`);
    ws.binaryType = "arraybuffer";
    ws.onopen = () => ws.send(JSON.stringify({ type: "hello", solver: { name: "human" }, environment: seed === null ? { game: GAME } : { game: GAME, seed } }));
    const s = {
      done: false,
      act: a => { if (ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify(a)); },
      stop: () => ws.close(),
    };
    ws.onmessage = e => {
      if (typeof e.data === "string") {
        if (JSON.parse(e.data).type === "end") { s.ended = true; finish(true); }
        return;
      }
      latest = { rgb: new Uint8Array(e.data, 8) };
    };
    ws.onclose = e => { if (s.ended) return; if (!s.done && e.code !== 1000) fail(`The game server closed the connection${e.reason ? ": " + e.reason : ""}.`); else finish(false); };
    ws.onerror = () => fail("Could not reach the game server at " + transport.base);
    return s;
  }

  // ---------- browser mode ----------
  // ---------- logging people's games ----------
  // In the browser no game server records the game, so the player records it, in the format of
  // framework/RECORDINGS.md, and streams it to the logging endpoint (deploy/recordings/) as it is played, and the site's
  // page of recordings, ../recordings/, shows it to whoever sent it. It sends the game's seed and actions alone, no
  // frames: the games are deterministic, so the seed and actions redraw every frame, as framework/replay.py does on any
  // computer with the repository, for the game as it is now. The game's start goes first, then each second a part with the actions since the last, then its
  // end, with every action and what the game ended on, so saving a game sends a few kilobytes. A page closed before its
  // game is saved sends what it still has as the game's end, marked as left if the game had not ended.
  // ?log=<url> sends it to a local endpoint instead, on localhost or 127.0.0.1, and no other, so a link cannot send a
  // person's games anywhere else, and ?log=off not at all. The player sends a random id kept in this browser, which the
  // page of recordings finds the browser's own games by.
  const LOCAL_LOG = (url => { try { return ["localhost", "127.0.0.1"].includes(new URL(url).hostname) ? url : null; } catch (_) { return null; } })(params.get("log"));
  const LOG_URL = params.get("log") === "off" ? null : LOCAL_LOG || "https://recordings.quickgamebench.com";
  const PART_EVERY = 1000;  // milliseconds between parts
  const SEND_WAITS = [2, 4, 8, 16, 30];  // seconds before each further try at sending to the endpoint
  const endpoint = path => LOG_URL.replace(/\/?$/, "/") + path;
  // A game's page among the site's recordings, which asks the endpoint the game went to for it, as this browser, by the id
  // the player keeps here.
  const recordingOf = id => at(`recordings/?id=${encodeURIComponent(id)}`) + (LOCAL_LOG ? `&log=${encodeURIComponent(LOCAL_LOG)}` : "");
  function stored(key, make) {
    try { return localStorage.getItem(key) ?? (localStorage.setItem(key, make()), localStorage.getItem(key)); } catch (_) { return make(); }
  }
  // A request to the endpoint, sent as plain text, which needs no preflight. The endpoint can be out of reach for a
  // moment: a lost connection, a server error or too many games from this address is tried again, after 2, 4, 8, 16
  // and 30 seconds. A request it refuses is not.
  async function posted(path, data, retrying = () => {}) {
    const body = JSON.stringify(data);
    for (let attempt = 1; ; attempt++) {
      let r = null;
      try { r = await fetch(endpoint(path), { method: "POST", body }); }
      catch (e) { if (attempt === SEND_WAITS.length + 1) throw e; }
      if (r && r.ok) return r.json();
      if (r && r.status < 500 && r.status !== 429 || attempt === SEND_WAITS.length + 1)
        throw new Error((await r.json().catch(() => ({}))).error || `status ${r.status}`);
      retrying(attempt + 1, SEND_WAITS.length + 1);
      await new Promise(ok => setTimeout(ok, SEND_WAITS[attempt - 1] * 1000));
    }
  }
  function recorder(seed, brief) {
    const meta = {
      game: GAME, solver: { name: "human" }, seed, brief, started: Date.now() / 1000,
      page: location.origin + location.pathname,  // where it was played, to play it again
      player: stored("realtime-player", () => crypto.randomUUID()),
      ...(USERNAME ? { username: USERNAME } : {}),
      ...(EXAM ? { exam: EXAM } : {}),
    };
    // The actions waiting to be sent, and every action, which goes again with the end, so the endpoint stores the game
    // without reading its parts back.
    const actions = [], allActions = [];
    // The game on the endpoint, {id, key}, once it answers the start, and the parts it has. The actions on their way,
    // which a page that closes sends again, a part on its way, a failure that stops the stream, what the end sets in the
    // meta once the game is over, and whether the end has been sent, by the game or by the page as it closed.
    let game = null, parts = 0, onTheWay = [], sending = null, failed = null, end = null, ended = false;
    const started = LOG_URL && posted("games/start", { meta }).then(answer => { game = answer; });
    if (started) started.catch(e => { failed ??= e; });
    const timer = LOG_URL && setInterval(() => {
      if (!sending && !failed) sending = part().catch(e => { failed ??= e; clearInterval(timer); }).finally(() => { sending = null; });
    }, PART_EVERY);
    // The next part, with the actions waiting, if there are any.
    async function part() {
      await started;
      if (!actions.length) return;
      onTheWay = actions.splice(0);
      await posted(`games/${game.id}/part`, { key: game.key, part: parts, actions: onTheWay, frames: [] });
      parts++;
      onTheWay = [];
    }
    const ending = (state, frameCount) => ({ ended: Date.now() / 1000, score: state.score, performance: performanceOf(state.done, state),
      frames: frameCount, done: state.done, ...resultsOf(state) });
    return {
      action(n, a) { actions.push({ frame: n, action: a }); allActions.push({ frame: n, action: a }); },
      // The game's end, once it is over, with every action and what the end sets in the meta. It needs no part, so it does
      // not wait for one on its way.
      async send(state, frameCount, retrying = () => {}) {
        if (!LOG_URL) return null;
        clearInterval(timer);
        end = ending(state, frameCount);
        await started;
        if (failed) throw failed;
        if (ended) return game.id;  // ended by the page as it closed, and shown again from the browser's cache
        onTheWay = actions.splice(0);
        const answer = await posted(`games/${game.id}/end`, { key: game.key, parts, actions: allActions, lines: [], frames: [], meta: end }, retrying);
        ended = true;
        return answer.id;
      },
      // As the page closes before the game is saved: what it still has, as the game's end, marked as left if the game had
      // not ended. An end that does come after it changes nothing.
      leave(state, frameCount) {
        if (!game || ended || failed) return;
        ended = true;
        clearInterval(timer);
        const data = { key: game.key, parts: parts + (sending ? 1 : 0), actions: [...onTheWay, ...actions], frames: [],
          meta: end || { ...ending(state, frameCount), performance: null, left: true } };
        const body = JSON.stringify(data);
        navigator.sendBeacon(endpoint(`games/${game.id}/end`), body.length < 60_000 ? body : JSON.stringify({ ...data, actions: [] }));
      },
    };
  }
  const isEmpty = a => !a.mouse && !a.mouse_down.length && !a.mouse_up.length && !a.keys_down.length && !a.keys_up.length;

  // The game in step mode, in a hidden frame. One is loaded ahead, so Enter starts the game at once.
  let nextFrame = null;
  function loadFrame() {
    const frame = document.createElement("iframe");
    frame.hidden = true;
    frame.src = gameAsset(`games/${encodeURIComponent(GAME)}/index.html?mode=step`);
    document.body.appendChild(frame);
    // The game defines realtimeEnv once it has loaded its game.json, a moment after the page itself.
    const ready = () => new Promise((ok, bad) => {
      const t0 = performance.now();
      (function check() {
        let env;
        try { env = frame.contentWindow.realtimeEnv; } catch (_) { return ok(frame); }  // a file page: startBrowser explains
        if (env || performance.now() - t0 > 10000) return ok(frame);
        setTimeout(check, 10);
      })();
    });
    return new Promise((ok, bad) => { frame.onload = () => ready().then(ok); frame.onerror = bad; });
  }

  async function startBrowser(seed) {
    const frame = await (nextFrame || loadFrame());
    nextFrame = loadFrame();  // ready for the next game
    let env, source;
    try { env = frame.contentWindow.realtimeEnv; source = frame.contentDocument.getElementById("screen"); }
    catch (_) { throw new Error("Open this page through a web server (for example `python3 -m http.server` in the repository) rather than as a file."); }
    if (!env || !source) throw new Error(`Game ${GAME} did not load.`);

    let pending = emptyAction();
    const merge = a => {
      if (slices && (a.mouse || a.mouse_down.length || a.mouse_up.length)) {
        (pending.pointer_path ??= []).push({mouse:a.mouse, mouse_down:a.mouse_down, mouse_up:a.mouse_up});
      }
      if (a.mouse) pending.mouse = a.mouse;
      for (const k of ["mouse_down", "mouse_up", "keys_down", "keys_up"]) pending[k].push(...(a[k] || []));
    };
    let state = env.reset(seed);
    const rec = recorder(seed, gameBrief);
    latest = { canvas: source };
    let frameNo = 0, running = true, next = performance.now() + 1000 / FPS;
    // A page closed before the game is saved sends what it has as the game's end.
    const leave = () => rec.leave(state, frameNo);
    if (LOG_URL) addEventListener("pagehide", leave);
    const s = {
      done: false,
      act: merge,
      stop: () => { running = false; frame.remove(); },
    };
    // The game runs on the clock, in view or not, as a game cannot be paused: a hidden page gets no animation frames and
    // its timers fire about once a second at most, so each turn plays every step the clock has reached, up to two
    // seconds' worth, and a game further behind, such as one the browser froze, catches up over the next turns.
    function advance(now = performance.now()) {
      if (!running) return;
      let n = 0;
      while (now >= next && n < 2 * FPS && !state.done) {
        const a = pending;
        pending = emptyAction();
        frameNo++;
        if (!isEmpty(a)) rec.action(frameNo, JSON.parse(JSON.stringify(a)));
        state = env.step(a);
        latest = { canvas: source };
        next += 1000 / FPS; n++;
      }
      draw();  // right after stepping, so the screen is never a frame behind the game
      if (state.done) {
        running = false;
        finish(true, state);
        if (LOG_URL) {
          // In the exam, the end screen leads on to the next game and says nothing of the save unless it goes wrong: the
          // exam lists every game with its recording when it is over.
          if (!inExam()) $("mode").textContent = "Saving your game…";
          const say = (...text) => { if (session === s) $("mode").replaceChildren(...text); };  // on this game's end screen only
          saving(rec.send(state, frameNo, (attempt, of) => say(`Saving your game… (try ${attempt} of ${of})`))
            .then(id => inExam() || say("Your game recording is ", Object.assign(document.createElement("a"), { href: recordingOf(id), target: "_blank", textContent: "here" }), "."))
            .catch(e => say(`Your game could not be saved: ${e.message}`))
            .finally(() => removeEventListener("pagehide", leave)));
        }
      }
    }
    (function tick(now) { if (!running) return; requestAnimationFrame(tick); advance(now); })(performance.now());
    const clock = setInterval(() => { if (running) advance(); else clearInterval(clock); }, 250);
    return s;
  }

  // Every game still being saved, kept on the window, so a page that holds the player in a frame keeps the frame until
  // they are saved, even once another game has started.
  const unsaved = new Set();
  function saving(promise) {
    const update = () => { window.savingGame = unsaved.size ? Promise.allSettled([...unsaved]) : null; };
    unsaved.add(promise);
    update();
    promise.finally(() => { unsaved.delete(promise); update(); });
  }

  // ---------- session control ----------
  let gameSeed = null;  // the game's own seed, from its game.json, if it has one
  let gameBrief = "";  // the game's brief, from its game.json: the only game-specific text a player gets

  // The performance of a game: the one in the result the game published when it finished, from its performance.js, or 0
  // for an unfinished game, as a Harbor task's verifier gives it. A finished game with no result, from an older server, has none.
  function performanceOf(finished, end = {}) {
    if (!finished) return 0;
    const result = (end || {}).result;
    return result ? result.performance : null;
  }
  // What a game reports beyond its score, kept in recordings as the server keeps it: milestones, latency and gameplay if
  // the game has them, and the result it published when it finished.
  const resultsOf = state => Object.fromEntries(["milestones", "latency", "gameplay", "result"].filter(k => state && state[k] != null).map(k => [k, state[k]]));
  async function start() {
    if (!transport) return;  // the game is still loading
    // In the exam, once the game is over, its page is asked for the next game, but not in the first second, so the
    // game's own last click or key does not skip the end screen.
    if (inExam() && session && session.done) {
      if (performance.now() - overAt >= 1000) parent.postMessage({ type: "next-game", game: GAME }, location.origin);
      return;
    }
    if (session) session.stop();
    held.clear();
    // The URL's seed, else the game's own, else random: the browser needs one, and a server picks its own.
    const fixed = params.get("seed") !== null ? Number(params.get("seed")) : Number.isInteger(gameSeed) ? gameSeed : null;
    $("overlay").hidden = true;
    view.focus();
    try { session = transport.kind === "server" ? startServer(fixed) : await startBrowser(fixed ?? Math.floor(Math.random() * 2 ** 31)); }
    catch (e) { fail(e.message); }
  }

  // The end screen says only that the game is over: the performance, the raw score and the rest of the game's result are
  // for the framework, RL trainers and recordings, not shown. A page that holds the player in a frame is told, with
  // the game's name and its performance, null when a game server played it, so it can show what it likes beside the game.
  let overAt = 0;  // when the last game ended
  function finish(finished = true, end = {}) {
    if (!session || session.done) return;
    session.done = true;
    overAt = performance.now();
    if (finished && EMBEDDED) parent.postMessage({ type: "game-over", game: GAME, performance: performanceOf(true, end) }, location.origin);
    $("title").textContent = "Game complete";
    $("mode").textContent = "";
    $("notice").textContent = "";  // said once, at the start
    if (inExam()) $("brief").replaceChildren();  // the exam goes on to another game, with its own brief
    $("hint").innerHTML = startHint(true);
    $("overlay").hidden = false;
  }

  function fail(message) {
    if (session) { session.done = true; }
    $("title").textContent = "Something went wrong";
    $("mode").innerHTML = `<span class="error"></span>`;
    $("mode").firstChild.textContent = message;
    $("overlay").hidden = false;
  }

  // ---------- pick a transport ----------
  (async () => {
    // The game's description and the check for a game server, both at once.
    const local = fetch(gameAsset(`games/${encodeURIComponent(GAME)}/game.json`)).then(r => r.json()).catch(() => ({}));
    if (params.get("server")) transport = { kind: "server", base: params.get("server") };
    else {
      try {
        const r = await fetch(at("api/games"), { cache: "no-store" });
        if (r.ok) transport = { kind: "server", base: ROOT.href };
      } catch (_) { /* no server here */ }
      if (!transport) transport = { kind: "browser" };
    }
    // With no game server, the way back is to the homepage's grid of games, the site's list.
    if (transport.kind === "browser") setBar($("home"), { games: new URL("#games", ROOT).href });
    // A game server serves only the games, so the site's other pages are not there to link to.
    if (transport.kind === "server" && !params.get("server")) setBar($("home"), { links: "games" });
    if (transport.kind === "browser") nextFrame = loadFrame();
    let info = { title: GAME, brief: "", ...(await local) };
    if (params.get("server")) {  // a server elsewhere may know the game better than this page
      const base = transport.base.replace(/\/?$/, "/");
      try { info = { ...info, ...(await (await fetch(`${base}games/${encodeURIComponent(GAME)}/game.json`)).json()) }; } catch (_) {}
    }
    gameSeed = info.seed;
    needsKeyboard = !!(info.tags || {}).needs_keyboard; needsMouse = !!(info.tags || {}).needs_mouse;
    $("hint").innerHTML = startHint(false);
    document.title = info.title;
    $("title").textContent = info.title;
    $("mode").textContent = transport.kind === "server" ? "Streamed from the game server" : "";
    if (transport.kind === "browser" && LOG_URL) $("notice").textContent = USERNAME ? `Game actions are recorded, as ${USERNAME}.` : "Game actions are recorded.";
    gameBrief = info.brief || "";
    showBrief($("brief"), info.brief);
  })();
})();
