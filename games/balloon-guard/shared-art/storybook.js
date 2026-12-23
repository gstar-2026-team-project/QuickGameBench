/* Load vendor/fast-png.js first. All coordinates and glyph metrics are native pixels. */
(() => {
  "use strict";
  const SIZE = 768;
  const integer = Number.isSafeInteger;

  function decodePNG(input) {
    const bytes = typeof input === "string" ? Uint8Array.from(atob(input), c => c.charCodeAt(0)) : input;
    if (!(bytes instanceof Uint8Array) || bytes.length < 33 || bytes[24] !== 8 || bytes[25] !== 6) {
      throw new TypeError("Expected an 8-bit RGBA PNG");
    }
    const {width, height, data} = StorybookPNG.decode(bytes, {checkCrc: true});
    return {width, height, data};
  }

  function sheet(bytes, metadata) {
    const sprite = decodePNG(bytes);
    for (const [name, rect] of Object.entries(metadata.frames)) {
      const {x, y, w, h} = rect;
      if (![x,y,w,h].every(integer) || x < 0 || y < 0 || w < 1 || h < 1 ||
          x+w > sprite.width || y+h > sprite.height) throw new RangeError("Invalid atlas frame: " + name);
    }
    return {...sprite, frames: metadata.frames, sizes: metadata.sizes};
  }

  function rgbBytes(data, x, y, w, h) {
    const rgb = new Uint8Array(w*h*3);
    for (let row = 0, j = 0; row < h; row++) {
      let i = ((y+row)*SIZE+x)*4;
      for (let col = 0; col < w; col++, i+=4) {
        rgb[j++] = data[i]; rgb[j++] = data[i+1]; rgb[j++] = data[i+2];
      }
    }
    return rgb;
  }

  function rgb64(data, x, y, w, h) {
    const rgb = rgbBytes(data, x, y, w, h);
    if (rgb.toBase64) return rgb.toBase64();
    let str = "";
    for (let i = 0; i < rgb.length; i+=32768) str += String.fromCharCode(...rgb.subarray(i,i+32768));
    return btoa(str);
  }

  const TILE = 32;
  function tileChanged(current, previous, x, y) {
    for (let row = y; row < y + TILE; row++) {
      const begin = row * SIZE + x;
      for (let i = begin; i < begin + TILE; i++) {
        if (current[i] !== previous[i]) return true;
      }
    }
    return false;
  }

  class Surface {
    constructor(canvas, drawToCanvas = true) {
      this.drawToCanvas = drawToCanvas;
      if (canvas.width !== SIZE || canvas.height !== SIZE) throw new RangeError("Expected a 768 Ã— 768 canvas");
      this.ctx = canvas.getContext("2d", {alpha: false});
      this.image = this.ctx.createImageData(SIZE, SIZE);
      this.rgba = this.image.data;
      this.words = new Uint32Array(this.rgba.buffer, this.rgba.byteOffset, SIZE*SIZE);
      this.clear();
      this.lastPresentation = null;
      this.resetDelta();
    }

    clear(r = 247, g = 239, b = 218) {
      for (let i = 0; i < this.rgba.length; i+=4) {
        this.rgba[i] = r; this.rgba[i+1] = g; this.rgba[i+2] = b; this.rgba[i+3] = 255;
      }
    }

    blit(sprite, frame, x, y) {
      if (!integer(x) || !integer(y)) throw new TypeError("Use whole-pixel coordinates");
      const rect = sprite.frames[frame];
      if (!rect) throw new RangeError("Unknown atlas frame: " + frame);
      const left = Math.max(0, -x), right = Math.min(rect.w, SIZE-x);
      const top = Math.max(0, -y), bottom = Math.min(rect.h, SIZE-y);
      const src = sprite.data, dst = this.rgba;
      for (let row = top; row < bottom; row++) {
        let s = ((rect.y+row)*sprite.width+rect.x+left)*4;
        let d = ((y+row)*SIZE+x+left)*4;
        for (let col = left; col < right; col++, s+=4, d+=4) {
          const a = src[s+3];
          if (a === 0) continue;
          if (a === 255) {
            dst[d] = src[s]; dst[d+1] = src[s+1]; dst[d+2] = src[s+2];
          } else {
            for (let k = 0; k < 3; k++) dst[d+k] = Math.floor((src[s+k]*a + dst[d+k]*(255-a) + 127)/255);
          }
        }
      }
    }

    text(font, str, x, y, size, align = "left") {
      const face = font.sizes[size];
      if (!face || !["left","centre","center","right"].includes(align)) throw new RangeError("Unknown size or alignment");
      const glyphs = Array.from(str, char => face.glyphs[char] ?? face.glyphs["?"]);
      const width = glyphs.reduce((sum, glyph) => sum + glyph.advance, 0);
      if (align === "right") x -= width;
      if (align === "centre" || align === "center") x -= Math.floor(width/2);
      for (const glyph of glyphs) {
        if (glyph.frame) this.blit(font, glyph.frame, x+glyph.left, y+glyph.top);
        x += glyph.advance;
      }
      return width;
    }

    present() {
      // Repainting the same scene is common; delta reads have an independent checkpoint.
      if (this.lastPresentation) {
        let i = 0;
        while (i < this.words.length && this.words[i] === this.lastPresentation[i]) i++;
        if (i === this.words.length) return false;
      }
      if (this.drawToCanvas) this.ctx.putImageData(this.image, 0, 0);
      if (this.lastPresentation) this.lastPresentation.set(this.words);
      else this.lastPresentation = this.words.slice();
      return true;
    }

    frameRGB() { return rgb64(this.rgba,0,0,SIZE,SIZE); }
    resetDelta() { this.lastDelta = null; }

    framePatches() {
      if (!this.lastDelta) return [this.frameDelta()];
      // Moving birds and the pointer often occupy opposite corners. Group
      // adjacent dirty tiles on a row without sending the wash between them.
      const patches = [];
      const previous = this.lastDelta, current = this.words;
      for (let y = 0; y < SIZE; y += TILE) {
        let start = -1;
        for (let x = 0; x <= SIZE; x += TILE) {
          const changed = x < SIZE && tileChanged(current, previous, x, y);
          if (changed && start < 0) start = x;
          if (!changed && start >= 0) {
            const w = x - start;
            patches.push({x:start, y, w, h:TILE, rgb:rgb64(this.rgba,start,y,w,TILE)});
            start = -1;
          }
        }
      }
      if (patches.length) previous.set(current);
      return patches;
    }

    frameDelta(binary = false) {
      let left = 0, top = 0, right = SIZE-1, bottom = SIZE-1;
      if (this.lastDelta) {
        left = top = SIZE; right = bottom = -1;
        for (let y = 0, i = 0; y < SIZE; y++) {
          for (let x = 0; x < SIZE; x++, i++) {
            if (this.words[i] === this.lastDelta[i]) continue;
            left = Math.min(left,x); right = Math.max(right,x);
            top = Math.min(top,y); bottom = y;
          }
        }
        if (right < left) return null;
        this.lastDelta.set(this.words);
      } else this.lastDelta = this.words.slice();
      const w = right-left+1, h = bottom-top+1;
      const encode = binary ? rgbBytes : rgb64;
      return {x:left, y:top, w, h, rgb:encode(this.rgba,left,top,w,h)};
    }
  }

  globalThis.Storybook = Object.freeze({decodePNG, sheet, Surface});
})();
