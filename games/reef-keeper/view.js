function startReefPlayer(Game, fps, limit, brief) {
  const params = new URLSearchParams(location.search);
  const revision = new URL(document.currentScript.src).search;
  const localPlay = params.get("mode") === "practice" || (location.protocol === "file:" && params.get("mode") !== "step");
  if (!localPlay && params.get("mode") !== "step") {
    const player = document.createElement("script");
    player.src = "../player.js?gameRev=" + encodeURIComponent(new URLSearchParams(revision).get("v"));
    document.body.append(player);
    return;
  }
  const canvas = document.querySelector("canvas");
  const surface = new globalThis.Storybook.Surface(canvas);
  const source = globalThis.StorybookAssets.reef;
  const art = globalThis.Storybook.sheet(source.png, source.meta);
  const game = new Game();
  surface.blit(art,"scene",0,0);
  const backdrop = surface.rgba.slice();
  const text = (str,x,y,size,align="left") => surface.text(art,str,x,y,size,align);
  function centred(name,x,y) {
    const {w,h} = art.frames[name];
    surface.blit(art,name,Math.round(x-w/2),Math.round(y-h/2));
  }
  function draw(intro=false) {
    surface.rgba.set(backdrop);
    const frame = game.frame;
    const beat = Math.floor(frame / 6) % 3;
    for (const f of game.fish) centred("fish_"+f.face+"_"+((beat+f.id)%3),f.x,f.y);
    for (const d of game.departures) {
      const age = frame-d.at;
      if (age >= 17) continue;
      centred("shark_"+d.face+"_"+beat,d.x+d.face*age*11,d.y-age*3);
      if (d.caught) centred("lost_"+Math.min(4,Math.floor(age/3)),d.x,d.y);
    }
    for (const s of game.sharks) centred("shark_"+s.face+"_"+beat,s.x,s.y);
    for (const s of game.sharks) centred(s.tough?"hits_"+s.hitsLeft:"danger",s.x,s.y-37);
    const p = game.pulse;
    if (p && frame-p.at < 15) centred((p.hit?"hit_":"miss_")+Math.floor((frame-p.at)/3),p.x,p.y);
    surface.blit(art,"school",22,22);
    text(game.fish.length+" / 3",42,54,36);
    surface.blit(art,"tide",616,22);
    text("0:"+String(Math.ceil((limit-frame)/fps)).padStart(2,"0"),634,54,36);
    if (game.done || intro) {
      centred(intro?"intro":"card",384,378);
      text(intro?"Reef Keeper":game.reason,384,intro?283:325,46,"centre");
      if (intro) {
        brief.split("\n").forEach((line,i)=>text(line,384,348+i*29,24,"centre"));
        text("Tap to begin",384,443,24,"centre");
      } else {
        const count=game.fish.length;
        text(count ? count+" of 3 fish made it through the tide" : "The last fish was caught",384,388,24,"centre");
      }
      if (game.done && localPlay) {
        centred("status",384,711);
        text("Tap to play again",384,694,24,"centre");
      }
    } else {
      const prompt = frame < game.nextPulse ? "Pulse recharging" :
        p?.needsFollowup && frame-p.at < 18 ? "Tap again!" :
        game.departures.some(d => d.caught) ? "A fish was caught" :
        game.sharks.some(s => s.hitsLeft===2) ? "Marked 2? Tap twice" :
        p?.hit && frame-p.at < 22 ? "Shark turned away" :
        frame < 190 ? "Tap the approaching shark" : "Pulse ready";
      centred("status",384,711);
      text(prompt,384,694,24,"centre");
    }
    return surface.present();
  }
  let changed = true;
  const env = {
    fps,size:768,
    reset(seed=0) {
      game.reset(seed);
      surface.resetDelta();
      draw();
      changed=true;
      return this.state();
    },
    step(action) {
      if (game.done) changed=false;
      else { game.step(action); changed=draw(); }
      return this.state();
    },
    state() {
      return {
        frame: game.frame, score: game.score, done: game.done, changed,
        milestones: game.milestones,
        gameplay: {fish_surviving: game.fish.length, sharks_repelled: game.repelled},
      };
    },
    frameRGB:()=>surface.frameRGB(),
    frameDelta:()=>surface.frameDelta(),
    frameDeltaBytes:()=>surface.frameDelta(true),
  };
  const seed = Number(params.get("seed") || 0);
  if (!localPlay) {
    RealtimeResult.load("game.json" + revision).then(info => {
      globalThis.realtimeEnv = RealtimeResult.publish(env, info);
    });
    return;
  }
  env.reset(seed);
  let started=false, pending={};
  draw(true);
  canvas.addEventListener("pointerdown", event=>{
    if (!event.isPrimary || event.button!==0) return;
    event.preventDefault();
    if (!started || game.done) {
      const nextSeed = params.has("seed") ? seed : crypto.getRandomValues(new Uint32Array(1))[0];
      env.reset(nextSeed);
      started=true;
      pending={};
      return;
    }
    const r=canvas.getBoundingClientRect();
    pending={mouse:[Math.round((event.clientX-r.left)*768/r.width),Math.round((event.clientY-r.top)*768/r.height)],mouse_down:["left"],mouse_up:["left"]};
  });
  setInterval(()=>{if(started && !game.done) env.step(pending); pending={};},1000/fps);
}
