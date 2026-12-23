// Standalone research frame transport. A delta is relative to the previous
// request for a delta, even when several simulation ticks elapsed between calls.
(() => {
  const size=768;
  function encode(bytes){
    if(bytes.toBase64)return bytes.toBase64();
    let s="";for(let i=0;i<bytes.length;i+=32768)s+=String.fromCharCode(...bytes.subarray(i,i+32768));
    return btoa(s);
  }
  function decodePNG(encoded){
    const bytes=Uint8Array.from(atob(encoded),c=>c.charCodeAt(0));
    return StorybookPNG.decode(bytes,{checkCrc:true});
  }
  class Surface {
    constructor(canvas){
      // The headless engine consumes the pixel buffer directly. Human players display the canvas.
      const params=new URLSearchParams(globalThis.location?.search);
      this.drawToCanvas=params.get("mode")!=="step" || params.get("output")!=="rgb";
      this.ctx=canvas.getContext("2d",{alpha:false});
      this.image=this.ctx.createImageData(size,size);
      this.rgba=this.image.data;this.rgba.fill(255);
      this.words=new Uint32Array(this.rgba.buffer);
      this.previous=null;
    }
    present(){if(this.drawToCanvas)this.ctx.putImageData(this.image,0,0);}
    resetDelta(){this.previous=null;}
    bytes(x,y,w,h){
      const pixels=new Uint8Array(w*h*3);
      for(let row=0,k=0;row<h;row++){
        let src=((y+row)*size+x)*4;
        for(let col=0;col<w;col++,src+=4){
          pixels[k++]=this.rgba[src];pixels[k++]=this.rgba[src+1];pixels[k++]=this.rgba[src+2];
        }
      }
      return pixels;
    }
    rgb(){return encode(this.bytes(0,0,size,size));}
    delta(raw=false){
      let left=0,top=0,right=size-1,bottom=size-1;
      if(this.previous){
        left=top=size;right=bottom=-1;
        for(let y=0,i=0;y<size;y++)for(let x=0;x<size;x++,i++){
          if(this.previous[i]!==this.words[i]){
            left=Math.min(left,x);right=Math.max(right,x);top=Math.min(top,y);bottom=y;
          }
        }
        if(bottom<0)return null;
      }else this.previous=new Uint32Array(this.words.length);
      this.previous.set(this.words);
      const w=right-left+1,h=bottom-top+1,bytes=this.bytes(left,top,w,h);
      return {x:left,y:top,w,h,rgb:raw?bytes:encode(bytes)};
    }
  }
  globalThis.SummitPixels={Surface,decodePNG};
})();
