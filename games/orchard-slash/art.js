// The playfield and all translucent edges are prepainted at native resolution.
window.createOrchardArt = function(surface) {
  const {plate,atlas,frames} = window.orchardSheets;
  const background = Storybook.decodePNG(plate);
  const sprites = Storybook.sheet(atlas,{frames});
  const font = Storybook.sheet(StorybookAssets.serif.png, StorybookAssets.serif.meta);
  const stamp = (name,x,y) => surface.blit(sprites,name,x,y);

  function rectangle(x,y,w,h,r,g,b) {
    for (let j=Math.max(0,y); j<Math.min(768,y+h); j++) {
      for (let i=Math.max(0,x); i<Math.min(768,x+w); i++) {
        const offset=(768*j+i)*4;
        surface.rgba[offset]=r;surface.rgba[offset+1]=g;surface.rgba[offset+2]=b;
      }
    }
  }
  function stroke(s,frame) {
    const dx=s.x1-s.x0, dy=s.y1-s.y0, steps=Math.max(1,Math.abs(dx),Math.abs(dy));
    const bright=s.end-frame>=3;
    for (let i=0;i<=steps;i++) {
      const x=s.x0+Math.round(dx*i/steps), y=s.y0+Math.round(dy*i/steps);
      if (bright) rectangle(x-2,y-2,5,5,84,255,223);
      else rectangle(x-1,y-1,3,3,136,216,189);
    }
  }
  return function draw(game,pixel,title=false) {
    surface.rgba.set(background.data);
    for (const h of game.halves) stamp("half"+h.kind+h.side,pixel(h.x)-38,pixel(h.y)-38);
    for (const o of game.objects) {
      if (o.kind===4) stamp("bomb"+(Math.floor(game.frame/5)%2),pixel(o.x)-45,pixel(o.y)-50);
      else stamp("fruit"+o.kind,pixel(o.x)-38,pixel(o.y)-38);
    }
    for (const f of game.flashes) {
      const radius=12+(12-f.end+game.frame)*3;
      for (const [dx,dy] of [[1,0],[-1,0],[0,1],[0,-1],[1,1],[-1,1],[-1,-1],[1,-1]])
        rectangle(f.x+dx*radius-3,f.y+dy*radius-3,7,7,255,112,80);
    }
    for (const s of game.trail) stroke(s,game.frame);
    const [x,y]=game.cursor;
    if (game.target) {
      rectangle(x-4,y,9,1,248,241,214);rectangle(x,y-4,1,9,248,241,214);
    }
    // Keep the stage goal and clock readable when a swipe crosses the HUD.
    surface.rgba.set(background.data.subarray(0,84*768*4),0);
    rectangle(35,22,580,43,246,235,204);
    surface.text(font,`Stage ${game.stage}/5`,325,19,20,"center");
    surface.text(font,game.stageInstruction,325,41,20,"center");
    stamp("time"+Math.ceil((1440-game.frame)/24),637,38);
    rectangle(35,70,Math.floor(695*(1440-game.frame)/1440),3,192,229,161);
    if (title) {
      stamp("title",164,306);
    } else if (game.done) {
      // Leave the middle free for the team player's performance and replay controls.
      rectangle(198,121,372,103,23,55,54);
      rectangle(201,124,366,97,246,235,204);
      surface.text(font,game.won ? "You win!" : "Time's up.",384,129,30,"center");
      surface.text(font,`${game.cleared}/5 stages cleared`,384,178,20,"center");
    } else if (game.frame < game.bombNoticeUntil) {
      rectangle(246,89,276,33,246,235,204);
      surface.text(font,"Bomb hit. Try this stage again.",384,92,20,"center");
    }
    return surface.present();
  };
};
