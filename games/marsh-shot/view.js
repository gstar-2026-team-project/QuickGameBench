// All visible marks come from native-size sheets. The shared surface owns RGB,
// delta and presentation checkpoints for both local and streamed play.
(() => {
  "use strict";
  const source = StorybookAssets.marshBirds;
  const art = Storybook.sheet(source.png, source.meta);

  const wingbeat = [0, 1, 2, 1];

  function pose(duck, frame) {
    const face = duck.facing;
    if (duck.phase === "hit") {
      const stage = Math.min(10,Math.floor((frame-duck.hitFrame)/4));
      return face + "_hit" + (stage ? "_" + stage : "");
    }
    if (duck.phase === "away") return face + "_away";
    const beat = Math.floor((frame + (duck.id - 1) * 3) / 3);
    // Spread the wings through the bank, then resume flapping on the crossing.
    const gliding = duck.bank === "turnUp" || duck.bank === "turnDown";
    return face + "_" + duck.bank + "_" + (gliding ? 0 : wingbeat[beat % wingbeat.length]);
  }

  function paint(surface, backdrop, game, prompt = "") {
    surface.rgba.set(backdrop);
    for (const duck of game.ducks) {
      if (duck.phase === "hit" && game.frame - duck.hitFrame >= 42) continue;
      const sprite = pose(duck,game.frame);
      const rect = art.frames[sprite];
      surface.blit(art,sprite,Math.round(duck.x/5)-rect.w/2,Math.round(duck.y/5)-rect.h/2);
    }
    const clock = Math.floor(game.secondsLeft / 60) + ":" + String(game.secondsLeft % 60).padStart(2, "0");
    surface.text(art, clock, 742, 16, 24, "right");
    // One row on the bar's midline, y 728: the wave beside its label, then the shells beside theirs.
    surface.text(art,game.waveNumber + " / " + game.waveCount,203,705,36);
    if (game.replaying && game.age < 24 && !game.done) surface.blit(art,"replay",276,711);
    for (let i=0;i<3;i++) surface.blit(art,i<game.shells?"try":"used",557+i*36,717);
    if (game.flash) {
      surface.blit(art,game.flash.hit?"tag":"splash",game.flash.x-27,game.flash.y-27);
    }
    surface.blit(art,"sight",game.aim[0]-30,game.aim[1]-30);
    if (game.done || prompt) {
      surface.blit(art,"card",160,283);
      const title = game.done ? (game.wavesCleared === game.waveCount ? "WAVES CLEARED" : "TIME UP") : "MARSH SHOT";
      surface.text(art,title,384,prompt ? 295 : 326,46,"centre");
      surface.text(art,prompt,384,355,24,"centre");
    }
    return surface.present();
  }
  window.createMarshPainter = surface => {
    surface.blit(art,"scene",0,0);
    const backdrop = surface.rgba.slice();
    return (game,prompt) => paint(surface,backdrop,game,prompt);
  };
})();
