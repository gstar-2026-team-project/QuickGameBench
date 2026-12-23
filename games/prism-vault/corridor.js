// All distances are measured along a level corridor. The floor, the moving
// emitters, the runner and the reactor use the same pinhole camera.
function createVaultCorridor(materials) {
  const horizon = 298,
    lens = 280,
    eye = 1.58,
    halfWidth = 2.25,
    height = 3.15,
    length = 5.15;
  const runnerDepth = (lens * eye) / (610 - horizon),
    coreHeight = 0.64;
  const projection = (x, y, z) => [
    384 + (lens * x) / z,
    horizon + (lens * (eye - y)) / z,
  ];
  const worldX = (screenX) => ((screenX - 384) * runnerDepth) / lens;
  const colors = new Uint32Array(
    materials.data.buffer,
    materials.data.byteOffset,
    512 * 512,
  );
  const cache = new Map();
  const bays = 4,
    bayLength = length / bays,
    top = 130,
    bottom = 641;
  const dxByColumn = Float64Array.from({length: 768}, (_, x) => (x - 384) / lens);
  const sideByColumn = dxByColumn.map(dx => halfWidth / Math.abs(dx));
  function renderRows(pixels, advance, opening, first, end) {
    const door = length - advance,
      beyond = door + length;
    for (let y = first; y < end; y++) {
      const dy = (horizon - y) / lens,
        floor = dy < 0;
      const horizontal = floor ? -eye / dy : (height - eye) / dy;
      for (let x = 9; x < 759; x++) {
        const dx = dxByColumn[x];
        const side = sideByColumn[x];
        const depth = Math.min(side, horizontal);
        const doorX = (dx * door) / halfWidth;
        const visibleDoor =
          door > 0.025 && door < depth && Math.abs(doorX) >= opening;
        let tx, ty, ox, oy;
        if (visibleDoor || beyond < depth) {
          const z = visibleDoor ? door : beyond;
          const slide = visibleDoor ? Math.sign(dx) * opening : 0;
          tx = ((dx * z) / halfWidth - slide + 1) * 0.5;
          ty = 1 - (eye + dy * z) / height;
          ox = oy = 256;
        } else if (side < horizontal) {
          const tile = (side + advance) / bayLength;
          tx = tile - Math.floor(tile);
          if (dx < 0) tx = 1 - tx;
          ty = 1 - (eye + dy * side) / height;
          ox = 256;
          oy = 0;
        } else {
          tx = ((dx * horizontal) / halfWidth + 1) * 0.5;
          const tile = (horizontal + advance) / bayLength;
          ty = 1 - (tile - Math.floor(tile));
          ox = 0;
          oy = floor ? 0 : 256;
        }
        const u = Math.min(255, Math.max(0, Math.floor(tx * 256)));
        const v = Math.min(255, Math.max(0, Math.floor(ty * 256)));
        pixels[(y - top) * 768 + x] = colors[(oy + v) * 512 + ox + u];
      }
    }
    for (let y = first; y < end; y++) {
      pixels.fill(0xff252b2a, (y - top) * 768, (y - top) * 768 + 9);
      pixels.fill(0xff252b2a, (y - top) * 768 + 759, (y - top + 1) * 768);
    }
  }
  function cameraAdvance(step) {
    const t = Math.max(0, (step - 4) / 15);
    return length * t * t * (3 - 2 * t);
  }
  let nextPose = 0, nextRow = top;
  function bake(rows) {
    if (nextPose > 19) return;
    let pixels = cache.get(nextPose);
    if (!pixels) {
      pixels = new Uint32Array(768 * (bottom - top));
      cache.set(nextPose, pixels);
    }
    const end = Math.min(bottom, nextRow + rows);
    renderRows(pixels, cameraAdvance(nextPose), Math.min(1, nextPose / 8), nextRow, end);
    nextRow = end;
    if (end === bottom) {
      nextPose++;
      nextRow = top;
    }
  }
  function draw(surface, game) {
    // Fill future camera poses over the approach, before the first door opens.
    while (nextPose <= game.travelStep) bake(bottom - top);
    if (game.frame > 0) bake(256);
    surface.words.fill(0xff191c1b, 0, top * 768);
    surface.words.set(cache.get(game.travelStep), top * 768);
  }
  return {
    draw,
    cameraAdvance,
    projection,
    worldX,
    length,
    runnerDepth,
    coreHeight,
  };
}
