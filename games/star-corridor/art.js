// All pictured art, text, and edge coverage are baked at native resolution.
window.starCorridorArt = (() => {
  "use strict";
  const {plate, atlas, frames} = window.orbitalSheets;
  const bytes = data => Uint8Array.fromBase64 ? Uint8Array.fromBase64(data) : data;
  const backdrop = Storybook.decodePNG(bytes(plate));
  const sprites = Storybook.sheet(bytes(atlas), {frames});
  const hud = Storybook.sheet(bytes(window.orbitalHud.png), window.orbitalHud);
  const SIZE = 768, TOP = 88, BOTTOM = 678;
  let surface;

  function sprite(name, x, y) {
    surface.blit(sprites, name, Math.round(x), Math.round(y));
  }

  // Integer rasterization keeps animated guides identical on every canvas backend.
  function line(x, y, endX, endY, rgb, width = 1, dash = 0, gap = 0) {
    x = Math.round(x); y = Math.round(y);
    endX = Math.round(endX); endY = Math.round(endY);
    const dx = Math.abs(endX - x), dy = -Math.abs(endY - y);
    const sx = x < endX ? 1 : -1, sy = y < endY ? 1 : -1;
    const radius = Math.floor(width / 2);
    let error = dx + dy, step = 0;
    for (;;) {
      if (!dash || step % (dash + gap) < dash) {
        for (let j = y-radius; j < y-radius+width; j++) {
          if (j < TOP || j >= BOTTOM) continue;
          for (let i = Math.max(0,x-radius); i < Math.min(SIZE,x-radius+width); i++) {
            const offset = (j*SIZE+i)*4;
            surface.rgba[offset] = rgb >> 16;
            surface.rgba[offset+1] = (rgb >> 8) & 255;
            surface.rgba[offset+2] = rgb & 255;
          }
        }
      }
      if (x === endX && y === endY) break;
      const twice = error*2;
      if (twice >= dy) { error += dy; x += sx; }
      if (twice <= dx) { error += dx; y += sy; }
      step++;
    }
  }

  function approach(game, position) {
    const next = game.schedule[game.wave];
    if (!next || next.id === 0 || game.frame >= game.release) return;
    const start = position(next,0), toward = position(next,6);
    const length = Math.hypot(toward.x-start.x,toward.y-start.y) || 1;
    const dx = (toward.x-start.x)/length, dy = (toward.y-start.y)/length;
    const x = Math.max(14,Math.min(754,start.x)), y = Math.max(101,Math.min(665,start.y));
    for (const distance of [-4,4]) {
      const xx = x+dx*distance, yy = y+dy*distance;
      for (const side of [-1,1])
        line(xx-4*dx+6*dy*side,yy-4*dy-6*dx*side,xx+2*dx,yy+2*dy,0xffb459,2);
    }
  }

  function drawEnemy(e,position) {
    const past = position(e,Math.max(0,e.age-5));
    line(past.x,past.y,e.x,e.y,0xa57772,3);
    if (e.lock) {
      const dx = e.lock.x-e.x, dy = e.lock.y-e.y, length = Math.hypot(dx,dy) || 1;
      line(e.x,e.y,e.x+820*dx/length,e.y+820*dy/length,0xf776a0,2,10,8);
      sprite("reticle",e.lock.x-27,e.lock.y-27);
    }
    sprite(e.kind+"open",e.x-40,e.y-30);
  }

  function disc(x, y, radius, color) {
    for (let row = -radius; row <= radius; row++) {
      const half = Math.floor(Math.sqrt(radius*radius - row*row));
      line(x-half, y+row, x+half, y+row, color);
    }
  }

  function explosion(burst, age) {
    const {x,y} = burst;
    // Short streaks travel past the fireball as its bright center burns away.
    for (let i=0; i<12; i++) {
      const angle = i*Math.PI/6 + 0.14*Math.sin(i*2);
      const dx = Math.cos(angle), dy = Math.sin(angle);
      const tip = 27 + (age+1)*(1.6 + (i%3)*0.8);
      const tail = tip - (18 - age/2);
      line(x+dx*tail,y+dy*tail,x+dx*tip,y+dy*tip,age<14 ? 0xffba54 : 0xde6334,age<10 ? 4 : 3);
    }
    for (let i=0; i<6; i++) {
      const angle = i*Math.PI/3 + 0.3;
      const distance = 9 + age*1.45;
      const cx = Math.round(x+Math.cos(angle)*distance), cy = Math.round(y+Math.sin(angle)*distance);
      const r = Math.max(2, Math.round(15 + (i%3)*2 - age*0.8));
      disc(cx,cy,r+2,0xaf402e);
      disc(cx,cy-1,r,age<14 ? 0xff923f : 0xe76532);
      if (age<13) disc(cx-2,cy-2,Math.max(2,r-4),0xffdb79);
    }
    if (age<9) disc(x,y,19-age*2,0xfff2c5);
  }

  function hullImpact(x, y, age) {
    // Four broken pieces of the shield move outward from the player.
    const spread = age * 1.2;
    const width = age<7 ? 5 : 3;
    for (const sx of [-1,1]) for (const sy of [-1,1]) {
      const cx = x + sx*(35+spread), cy = y + sy*(26+spread);
      line(cx-sx*20,cy,cx-sx*7,cy,0xff518a,width);
      line(cx-sx*7,cy,cx+sx*8,cy-sy*15,0xff518a,width);
      line(cx+sx*8,cy-sy*15,cx+sx*8,cy-sy*24,0xffb2d0,width-1);

      // Corner marks keep damage visible when the ship is near an edge.
      const left = sx<0 ? 5 : SIZE-6, top = sy<0 ? TOP+5 : BOTTOM-6;
      const reach = 53 - age*2;
      const color = age<10 ? 0xef457f : 0xa93e69;
      line(left-sx*reach,top,left-sx*10,top,color,width);
      line(left-sx*10,top,left,top-sy*10,color,width);
      line(left,top-sy*10,left,top-sy*reach,color,width);
    }
  }

  function draw(target,game,position) {
    surface = target;
    surface.rgba.set(backdrop.data);
    for (let i=0; i<23; i++) {
      const x = ((i*173-game.frame*(i%3+1))%800+800)%800-10, y = 94+(i*107)%570;
      line(x,y,x+2+i%3,y,0x63849b);
    }
    const {x,y} = game.ship;
    line(x+30,y,Math.min(x+85,SIZE-1),y,0x538a98,1,3,12);
    approach(game,position);
    for (const enemy of game.enemies) drawEnemy(enemy,position);
    sprite("engine"+Number(game.frame%6>=3),x-52,y-10);
    sprite("hero",x-32,y-23);
    if (game.frame<game.safeUntil) sprite("grace0",x-36,y-28);
    for (const shot of game.shots) {
      line(shot.x-14,shot.y,shot.x+9,shot.y,0x469ba4,5);
      line(shot.x-8,shot.y,shot.x+8,shot.y,0xffd78a,3);
    }
    if (game.bolt) {
      const b = game.bolt;
      line(b.x-1.8*b.vx,b.y-1.8*b.vy,b.x,b.y,0xf45790,4);
      sprite("bolt",b.x-11,b.y-11);
    }
    for (const burst of game.bursts) explosion(burst, game.frame-burst.frame);
    const damageAge = game.frame - game.damageFrame;
    if (damageAge < 16) hullImpact(x, y, damageAge);
    // Ships can cross the edge. Restore the two strips outside the playfield.
    const top = TOP*SIZE*4, bottom = BOTTOM*SIZE*4;
    surface.rgba.set(backdrop.data.subarray(0,top));
    surface.rgba.set(backdrop.data.subarray(bottom),bottom);
    for (let i=0;i<game.maxHull;i++) sprite("hull"+Number(i<game.hull),309+34*i,50);
    surface.blit(hud, "clearedLabel", 487, 22);
    surface.blit(hud, "cleared" + game.wave, 497, 40);
    sprite("time"+game.secondsLeft,672,40);
    surface.blit(hud, "controls", 184, 699);
    if (!game.done) {
      const label = game.retry && game.frame < game.release ? "Retry wave " : "Wave ";
      surface.blit(hud, label + (game.wave + 1), 37, 90);
      sprite("time" + game.waveSecondsLeft, 193, 84);
    }
    if (game.done) {
      const finalHit = game.bursts.at(-1);
      let cardY = 302;
      if (game.reason === "MISSION COMPLETE" && finalHit && Math.abs(finalHit.y-377)<145)
        cardY = finalHit.y < 377 ? 470 : 145;
      sprite(game.reason,110,cardY);
      surface.blit(hud, "summary" + game.wave + "-" + game.hull, 139, cardY+82);
    }
    if (surface.drawToCanvas) surface.ctx.putImageData(surface.image,0,0);
  }
  function title(target) {
    surface = target;
    sprite("Star Corridor",110,302);
    if (surface.drawToCanvas) surface.ctx.putImageData(surface.image,0,0);
  }
  return {draw,title};
})();
