(() => {
  "use strict";
  const SIZE=768,HORIZON=293,FOCAL=590,ROAD=5.4,CAMERA_HEIGHT=2.65;
  const CAMERA_COS=0,CAMERA_SIN=1,CAMERA_OFFSET=2;
  const colors=new Map();
  function ink(hex){
    if(colors.has(hex))return colors.get(hex);
    const n=parseInt(hex.slice(1),16);
    const pixel=new Uint32Array(Uint8Array.of(n>>>16,(n>>>8)&255,n&255,255).buffer)[0];
    colors.set(hex,pixel);return pixel;
  }
  const roadTones=Array.from({length:12},(_,i)=>ink('#'+[54+i,59+i,66+i].map(n=>n.toString(16)).join('')));
  const snowTones=Array.from({length:24},(_,i)=>ink('#'+[190+i,203+i,208+i].map(n=>n.toString(16)).join('')));
  const stripes=['#e0e8e4','#d56b40'].map(ink);
  function distanceLabel(metres,total){
    return Math.floor(metres).toLocaleString("en-US")+" / "+total.toLocaleString("en-US")+" m";
  }
  function span(out,pos,middle,k,left,right,color){
    const a=Math.max(0,Math.min(SIZE,Math.round(middle+left*k)));
    const b=Math.max(0,Math.min(SIZE,Math.round(middle+right*k)));
    if(b>a)out.fill(color,pos+a,pos+b);
  }
  class View {
    constructor(canvas){
      // Keep the projection in doubles as the straight gives way to the first bend.
      this.cameraTransform=new Float64Array(3);
      this.surface=new SummitPixels.Surface(canvas);
      const sky=SummitPixels.decodePNG(SummitPanorama);
      this.sky=new Uint32Array(sky.data.buffer,sky.data.byteOffset,sky.width*sky.height);
      this.skyWidth=sky.width;
      this.skyStrip=new Uint32Array((HORIZON+1)*SIZE);
      this.skyColumn=-1;
      this.rowDepth=new Float64Array(SIZE);
      this.rowScale=new Float64Array(SIZE);
      for(let y=HORIZON+1;y<SIZE;y++){
        const depth=FOCAL*CAMERA_HEIGHT/(y-HORIZON);
        this.rowDepth[y]=depth;this.rowScale[y]=FOCAL/depth;
      }
      this.pines=SummitPines.map(encoded=>{
        const {width,height,data}=SummitPixels.decodePNG(encoded);
        for(let i=3;i<data.length;i+=4)data[i]=data[i]>96?255:0;
        return {width,height,pixels:new Uint32Array(data.buffer,data.byteOffset,width*height),data};
      });
      const livery=SummitPixels.decodePNG(SummitLivery);
      this.skinWidth=livery.width;this.skinHeight=livery.height;
      const bytes=livery.data;
      for(let i=3;i<bytes.length;i+=4)bytes[i]=bytes[i]>70?255:0;
      this.skin={bytes,pixels:new Uint32Array(bytes.buffer,bytes.byteOffset,livery.width*livery.height)};
      this.fonts={};
      for(const [size,glyphs] of Object.entries(SummitType)){
        this.fonts[size]={};
        for(const [c,[width,bits]] of Object.entries(glyphs))
          this.fonts[size][c]={width,mask:Uint8Array.from(atob(bits),v=>v.charCodeAt(0))};
      }
      this.meshBuffers=new Map();
      for(const mesh of [SummitCar,SummitTrafficCar]){
        // Project shared mesh vertices once per car. Keep face order stable on depth ties.
        const vertices=new Map();
        const faces=mesh.map((face,index)=>{
          const points=face.v.map(vertex=>{
            if(!vertices.has(vertex)){
              const [x,y,z]=vertex,scale=FOCAL/(7.8+z);
              vertices.set(vertex,[0,0,0,(384+x*scale-266)*2,(HORIZON+(2.65-y)*scale-380)*2,7.8+z]);
            }
            return vertices.get(vertex);
          });
          this.finishColors(face.color);
          return {points,color:face.color,depth:0,index};
        });
        this.meshBuffers.set(mesh,{vertices:[...vertices],faces});
      }
      this.treeColumns=new Int32Array(SIZE);
      this.referenceDepth=new Float32Array(this.skinWidth*this.skinHeight).fill(Infinity);
      for(const f of SummitCar){
        const p=f.v.map(([x,y,z])=>{
          const d=7.8+z,k=FOCAL/d;
          return [(384+x*k-266)*2,(HORIZON+(2.65-y)*k-380)*2,1/d];
        });
        for(let i=2;i<p.length;i++)this.recordDepth(p[0],p[i-1],p[i]);
      }
      this.low=new Float64Array(SIZE);this.high=new Float64Array(SIZE);
      this.grain=new Uint8Array(4096);
      let seed=39;
      for(let i=0;i<this.grain.length;i++){
        seed=(Math.imul(seed,1664525)+1013904223)>>>0;this.grain[i]=seed>>>29;
      }
    }
    rect(x,y,w,h,color){
      const v=ink(color),left=Math.max(0,Math.round(x)),right=Math.min(SIZE,Math.round(x+w));
      if(left>=right)return;
      for(let row=Math.max(0,Math.round(y));row<Math.min(SIZE,Math.round(y+h));row++)
        this.surface.words.fill(v,row*SIZE+left,row*SIZE+right);
    }
    // Convex screen-space faces, sampled at the centre of each pixel row.
    poly(points,color,finish){
      if(points.length<3)return;
      let first=SIZE,last=0;
      for(const p of points){first=Math.min(first,p[1]);last=Math.max(last,p[1]);}
      first=Math.max(0,Math.ceil(first-.5));last=Math.min(SIZE,Math.ceil(last-.5));
      if(first>=last)return;
      const lo=this.low,hi=this.high;
      lo.fill(Infinity,first,last);hi.fill(-Infinity,first,last);
      for(let i=0;i<points.length;i++){
        let a=points[i],b=points[(i+1)%points.length];
        if(a[1]>b[1])[a,b]=[b,a];
        if(a[1]===b[1])continue;
        const start=Math.max(first,Math.ceil(a[1]-.5)),end=Math.min(last,Math.ceil(b[1]-.5));
        const slope=(b[0]-a[0])/(b[1]-a[1]);
        let x=a[0]+(start+.5-a[1])*slope;
        for(let y=start;y<end;y++,x+=slope){lo[y]=Math.min(lo[y],x);hi[y]=Math.max(hi[y],x);}
      }
      const pixel=ink(color),out=this.surface.words;
      const shades=finish?this.finishColors(color):null;
      for(let y=first;y<last;y++){
        const a=Math.max(0,Math.ceil(lo[y]-.5)),b=Math.min(SIZE,Math.ceil(hi[y]-.5));
        if(b>a){
          const shade=shades?shades[Math.min(63,Math.floor((y-first)*64/(last-first)))]:pixel;
          out.fill(shade,y*SIZE+a,y*SIZE+b);
        }
      }
    }
    finishColors(color){
      this.paintCache??=new Map();
      if(this.paintCache.has(color))return this.paintCache.get(color);
      const channels=[1,3,5].map(start=>parseInt(color.slice(start,start+2),16));
      const shades=new Uint32Array(64);
      for(let i=0;i<64;i++){
        const t=i/63;
        const gleam=Math.max(0,1-Math.abs(t-.28)*5.5);
        const shade=.67+.33*(1-t)+.23*gleam;
        const rgb=channels.map((c,k)=>Math.min(255,Math.round(c*shade+[26,37,43][k]*gleam+4*(1-t))));
        shades[i]=new Uint32Array(Uint8Array.from([...rgb,255]).buffer)[0];
      }
      this.paintCache.set(color,shades);return shades;
    }
    center(z){
      const point=this.course.sample(z);
      const camera=this.cameraTransform;
      return (point.x-this.camCurve.x)*camera[CAMERA_COS]-(point.z-this.camCurve.z)*camera[CAMERA_SIN]-camera[CAMERA_OFFSET];
    }
    project(z,x,h){
      const k=FOCAL/Math.max(.7,z-this.camZ);
      return [384+(this.center(z)+x)*k,HORIZON+(this.camH-h)*k];
    }
    text(str,x,y,size,color){
      const tint=ink(color),out=this.surface.rgba;
      const rgb=new Uint8Array(new Uint32Array([tint]).buffer);
      for(const char of str){
        const g=this.fonts[size][char];if(!g)continue;
        for(let j=0;j<g.mask.length;j++){
          const alpha=g.mask[j];if(!alpha)continue;
          const px=x+j%g.width,py=y+Math.floor(j/g.width);
          if(px<0||px>=SIZE||py<0||py>=SIZE)continue;
          const k=(py*SIZE+px)*4;
          for(let c=0;c<3;c++)out[k+c]=Math.floor((rgb[c]*alpha+out[k+c]*(255-alpha)+127)/255);
        }
        x+=g.width+1;
      }
    }
    snow(out,pos,middle,k,z,row,rowFine,far,start,end){
      for(let x=start;x<end;x++){
        const wx=(x-middle)/k;
        const dune=this.grain[row+(Math.floor(wx*.37+z*.12)&63)];
        const fine=this.grain[rowFine+(Math.floor(wx*3.5)&63)];
        out[pos+x]=snowTones[far?10+(dune>>1):5+dune+fine];
      }
    }
    asphalt(){
      const out=this.surface.words, skyX=Math.max(0,Math.min(this.skyWidth-SIZE,Math.round((this.skyWidth-SIZE)/2*(1+this.camCurve.heading/Math.PI))));
      if(skyX!==this.skyColumn){
        for(let y=0;y<=HORIZON;y++){
          const src=y*this.skyWidth+skyX;
          this.skyStrip.set(this.sky.subarray(src,src+SIZE),y*SIZE);
        }
        this.skyColumn=skyX;
      }
      out.set(this.skyStrip);
      const line=ink('#d5d8d2'),shoulder=ink('#9faaa9'),rubber=ink('#42484e');
      for(let y=HORIZON+1;y<SIZE;y++){
        const depth=this.rowDepth[y],z=this.camZ+depth,k=this.rowScale[y];
        const middle=384+this.center(z)*k, pos=y*SIZE;
        const far=depth>90, row=(Math.floor(z*.52)&63)*64;
        const rowFine=(Math.floor(z*4)&63)*64;
        const left=Math.max(0,Math.min(SIZE,Math.ceil(middle-(ROAD+.57)*k)));
        const right=Math.max(0,Math.min(SIZE,Math.floor(middle+(ROAD+.57)*k)));
        this.snow(out,pos,middle,k,z,row,rowFine,far,0,left);
        this.snow(out,pos,middle,k,z,row,rowFine,far,right,SIZE);
        span(out,pos,middle,k,-ROAD-.58,ROAD+.58,shoulder);
        const a=Math.max(0,Math.round(middle-ROAD*k)), b=Math.min(SIZE,Math.round(middle+ROAD*k));
        if(b>a){
          const tile=(Math.floor(z*7)&63)*64;
          for(let x=a;x<b;x++){
            const sample=this.grain[tile+((Math.floor((x-middle)/k*7))&63)];
            out[pos+x]=roadTones[(depth>80?5:2)+(sample>>(depth>80?2:1))];
          }
        }
        const curb=stripes[(Math.floor(z/4)&1)];
        span(out,pos,middle,k,-ROAD-.23,-ROAD,curb);span(out,pos,middle,k,ROAD,ROAD+.23,curb);
        span(out,pos,middle,k,-ROAD+.14,-ROAD+.21,line);span(out,pos,middle,k,ROAD-.21,ROAD-.14,line);
        if((z%15+15)%15<6){span(out,pos,middle,k,-1.88,-1.77,line);span(out,pos,middle,k,1.77,1.88,line);}
        if(depth<40){span(out,pos,middle,k,-3.90,-3.86,rubber);span(out,pos,middle,k,3.00,3.04,rubber);}
      }
    }
    pine(z,x,height,variant){
      const [cx,base]=this.project(z,x,0),h=height*FOCAL/(z-this.camZ);
      let image=this.pines[0];
      for(const mip of this.pines){if(mip.height<h)break;image=mip;}
      const w=h*image.width/image.height,left=cx-w*.5,top=base-h,scale=image.height/h;
      const x0=Math.max(0,Math.ceil(left)),x1=Math.min(SIZE,Math.ceil(left+w));
      if(x0>=x1)return;
      const columns=this.treeColumns;
      for(let x=x0;x<x1;x++){
        const col=Math.min(image.width-1,Math.floor((x-left)*scale));
        columns[x]=variant?image.width-1-col:col;
      }
      for(let y=Math.max(0,Math.ceil(top));y<Math.min(SIZE,Math.ceil(base));y++){
        const row=Math.min(image.height-1,Math.floor((y-top)*scale))*image.width;
        for(let x=x0;x<x1;x++){
          const k=row+columns[x];
          if(image.data[k*4+3])this.surface.words[y*SIZE+x]=image.pixels[k];
        }
      }
    }
    post(z,x,h){
      const p=this.project(z,x,0),t=this.project(z,x,h),w=Math.max(1,FOCAL*.12/(z-this.camZ));
      this.rect(p[0]-w/2,t[1],w,p[1]-t[1],'#536773');
      this.rect(p[0]-w/2,t[1],w,(p[1]-t[1])*.27,'#e39355');
    }
    chevron(z,direction){
      const lane=-direction*6.45,k=FOCAL/(z-this.camZ);
      const [cx,cy]=this.project(z,lane,2.3);
      this.rect(cx-.09*k,cy,.18*k,2.4*k,'#526475');
      this.rect(cx-1.05*k,cy-.72*k,2.1*k,1.44*k,'#ffcf68');
      const chevron=[[-.65,-.55],[-.10,-.55],[.59,0],[-.10,.55],[-.65,.55],[.04,0]];
      // Two convex strips form a direction arrow on the roadside board.
      const points=chevron.map(([x,y])=>[cx+x*k*direction,cy+y*k]);
      this.poly([points[0],points[1],points[2],points[5]],'#233647');
      this.poly([points[5],points[2],points[3],points[4]],'#233647');
    }
    gate(z,finish){
      const l=this.project(z,-5.8,0),r=this.project(z,5.8,0),t=this.project(z,0,5.5);
      const k=FOCAL/(z-this.camZ);
      for(const x of [l[0],r[0]])this.rect(x-k*.13,t[1],k*.26,l[1]-t[1],'#364752');
      this.rect(l[0],t[1],r[0]-l[0],k*.55,'#1e3341');
      const width=(r[0]-l[0])/18;
      for(let i=0;i<18;i++)this.rect(l[0]+i*width,t[1]+k*.05,width+.3,k*.17,finish&&i%2?'#263843':finish?'#f3ebe1':'#68dbd2');
    }
    // Project the rear-camera material back onto the moving mesh. Newly exposed
    // side faces retain their body paint when the reference sees them edge-on.
    recordDepth(a,b,c){
      const dx=b[0]-a[0],dy=b[1]-a[1],ex=c[0]-a[0],ey=c[1]-a[1],det=dx*ey-ex*dy;
      if(Math.abs(det)<.001)return;
      const minX=Math.max(0,Math.floor(Math.min(a[0],b[0],c[0]))),maxX=Math.min(this.skinWidth,Math.ceil(Math.max(a[0],b[0],c[0])));
      const minY=Math.max(0,Math.floor(Math.min(a[1],b[1],c[1]))),maxY=Math.min(this.skinHeight,Math.ceil(Math.max(a[1],b[1],c[1])));
      for(let y=minY;y<maxY;y++)for(let x=minX;x<maxX;x++){
        const u=((x+.5-a[0])*ey-(y+.5-a[1])*ex)/det;
        const v=(dx*(y+.5-a[1])-dy*(x+.5-a[0]))/det;
        if(u<0||v<0||u+v>1)continue;
        const d=1/(a[2]+u*(b[2]-a[2])+v*(c[2]-a[2]));
        const k=y*this.skinWidth+x;this.referenceDepth[k]=Math.min(this.referenceDepth[k],d);
      }
    }
    skinTriangle(a,b,c,skin,scale){
      const dx=b[0]-a[0],dy=b[1]-a[1],ex=c[0]-a[0],ey=c[1]-a[1];
      const det=dx*ey-ex*dy;
      const du=b[3]-a[3],dv=b[4]-a[4],eu=c[3]-a[3],ev=c[4]-a[4];
      if(Math.abs(det)<.3 || Math.abs(du*ev-eu*dv)*scale*scale<Math.abs(det)*.12)return;
      const ux=(du*ey-eu*dy)/det,uy=(dx*eu-ex*du)/det;
      const vx=(dv*ey-ev*dy)/det,vy=(dx*ev-ex*dv)/det;
      const dz=b[5]-a[5],ez=c[5]-a[5],zx=(dz*ey-ez*dy)/det,zy=(dx*ez-ex*dz)/det;
      const first=Math.max(0,Math.ceil(Math.min(a[1],b[1],c[1])-.5));
      const last=Math.min(SIZE,Math.ceil(Math.max(a[1],b[1],c[1])-.5));
      for(let y=first;y<last;y++){
        let left=Infinity,right=-Infinity;
        for(let edge=0;edge<3;edge++){
          const p=edge===0?a:edge===1?b:c,q=edge===0?b:edge===1?c:a;
          const row=y+.5;
          if((p[1]<=row && q[1]>row)||(q[1]<=row && p[1]>row)){
            const x=p[0]+(q[0]-p[0])*(row-p[1])/(q[1]-p[1]);
            left=Math.min(left,x);right=Math.max(right,x);
          }
        }
        const start=Math.max(0,Math.ceil(left-.5)),end=Math.min(SIZE,Math.ceil(right-.5));
        let u=a[3]+(start+.5-a[0])*ux+(y+.5-a[1])*uy;
        let v=a[4]+(start+.5-a[0])*vx+(y+.5-a[1])*vy;
        let depth=a[5]+(start+.5-a[0])*zx+(y+.5-a[1])*zy;
        for(let x=start;x<end;x++,u+=ux,v+=vx,depth+=zx){
          if(u<0||v<0||u>=this.skinWidth||v>=this.skinHeight)continue;
          const i=Math.floor(v)*this.skinWidth+Math.floor(u);
          if(depth<=this.referenceDepth[i]+.22 && skin.bytes[i*4+3])this.surface.words[y*SIZE+x]=skin.pixels[i];
        }
      }
    }
    tireSmoke(pose){
      const slip=Math.abs(pose.drift);
      if(slip<.08)return;
      for(const side of [-1,1])for(let i=0;i<4;i++){
        const age=((pose.distance*.27+i*.25)%1);
        const z=pose.distance-1.4-age*2.1;
        const x=pose.x+side*.82-pose.sideSpeed*age*.045;
        const [cx,cy]=this.project(z,x,.16+age*.28);
        const radius=FOCAL*(.11+.20*age)/(z-this.camZ),ry=radius*.57;
        const bytes=this.surface.rgba;
        for(let y=Math.max(0,Math.floor(cy-ry));y<Math.min(SIZE,cy+ry);y++){
          const dy=(y-cy)/ry;
          for(let px=Math.max(0,Math.floor(cx-radius));px<Math.min(SIZE,cx+radius);px++){
            const dx=(px-cx)/radius,alpha=(1-dx*dx-dy*dy)*(1-age)*.27*slip;
            if(alpha<=0)continue;
            const k=(y*SIZE+px)*4;
            bytes[k]+=(206-bytes[k])*alpha;bytes[k+1]+=(217-bytes[k+1])*alpha;bytes[k+2]+=(222-bytes[k+2])*alpha;
          }
        }
      }
    }
    car(z,x,h,yaw,mesh=SummitCar){
      const depth=z-this.camZ;
      yaw+=this.course.sample(z).heading-this.camCurve.heading;
      const k=FOCAL/Math.max(1,depth);
      const ground=this.project(z,x,0),radius=k*1.06;
      const shadow=[[ground[0]-radius,ground[1]-k*.07],[ground[0]-radius*.8,ground[1]+k*.33],[ground[0]+radius*.83,ground[1]+k*.32],[ground[0]+radius,ground[1]-k*.12],[ground[0],ground[1]-k*.48]];
      const sin=Math.sin(yaw),cos=Math.cos(yaw);
      const worldCenter=this.center(z)+x;
      const {vertices,faces}=this.meshBuffers.get(mesh);
      for(let i=0;i<vertices.length;i++){
        const source=vertices[i][0],p=vertices[i][1],vx=source[0],vy=source[1],vz=source[2];
        const d=depth+vz*cos-vx*sin,scale=FOCAL/Math.max(.7,d);
        p[0]=384+(worldCenter+vx*cos+vz*sin)*scale;
        p[1]=HORIZON+(this.camH-h-vy)*scale;
        p[2]=d;
      }
      for(const face of faces){
        let total=0;
        for(const point of face.points)total+=point[2];
        face.depth=total/face.points.length;
      }
      this.poly(shadow,'#343b43');
      faces.sort((a,b)=>b.depth-a.depth || a.index-b.index);
      for(const f of faces){
        this.poly(f.points,f.color,true);
        if(mesh===SummitCar)for(let i=2;i<f.points.length;i++)
          this.skinTriangle(f.points[0],f.points[i-1],f.points[i],this.skin,k/(FOCAL/7.8)/2);
      }
    }
    draw(r,pose=r){
      this.course=r.course;this.camZ=pose.distance-7.8;
      this.camH=CAMERA_HEIGHT;
      this.camCurve=this.course.sample(pose.distance);
      this.camCurve.heading=pose.cameraHeading;
      this.cameraTransform[CAMERA_COS]=Math.cos(this.camCurve.heading);
      this.cameraTransform[CAMERA_SIN]=Math.sin(this.camCurve.heading);
      this.cameraTransform[CAMERA_OFFSET]=pose.x-pose.cameraLane*.23;
      this.asphalt();
      const items=[],add=(z,draw)=>{if(z>this.camZ+1 && z<this.camZ+410)items.push({z,draw});};
      const first=Math.floor(this.camZ/13);
      for(let i=first;i<=first+33;i++){
        const z=i*13,hash=(Math.imul(i+322,1597334677)>>>0);
        for(const side of [-1,1]){
          const d=z+(side===1?6:0),x=side*(8+(hash>>>5)%12);
          add(d,()=>this.pine(d,x,4.6+(hash%11)*.48,hash&1));
          if(i%2===0)add(d,()=>this.post(d,side*5.85,1.1));
        }
      }
      for(const z of [16,790,1550,SummitRace.FINISH])add(z,()=>this.gate(z,z===SummitRace.FINISH));

      for(const bend of r.course.bends){
        for(const offset of [-84,-44,3,55,102]){
          const z=bend.start+offset;
          add(z,()=>this.chevron(z,bend.direction));
        }
      }
      for(const car of r.traffic){
        const z=car.distance-car.speed*(pose.trafficLag||0);
        add(z,()=>this.car(z,car.lane,0,0,SummitTrafficCar));
      }
      add(pose.distance,()=>this.car(pose.distance,pose.x,0,pose.heading-this.course.sample(pose.distance).heading));
      items.sort((a,b)=>b.z-a.z);for(const it of items)it.draw();
      this.tireSmoke(pose);this.hud(r);
      this.surface.present();
    }
    hud(r){
      const distance=distanceLabel(r.distance,SummitRace.FINISH);
      const light='#f8f5e8',mint='#98f0cd',panel='#162a36';
      this.poly([[18,16],[184,16],[168,96],[18,96]],panel);
      this.rect(18,16,5,80,mint);this.text('TIME LEFT',34,19,18,mint);
      this.text(String(Math.ceil((SummitRace.LIMIT-r.frame)/SummitRace.HZ))+' S',32,32,56,light);
      this.poly([[540,16],[750,16],[750,62],[531,62]],panel);
      this.text(distance,554,22,26,light);
      this.poly([[591,655],[749,655],[749,748],[574,748]],panel);
      this.text(String(Math.round(r.speed*3.6)),599,654,56,light);
      this.text('KM/H',604,719,18,mint);
      this.rect(241,736,291,4,'#63717a');this.rect(241,736,291*r.distance/SummitRace.FINISH,4,mint);
      if(r.done){
        this.rect(200,259,368,166,panel);
        this.text(r.reason==='FINISHED'?'FINISH':'TIME UP',251,273,56,light);
        if(r.reason==='FINISHED')this.text('TIME  '+(r.frame/SummitRace.HZ).toFixed(2)+' S',249,344,26,mint);
        this.text(distance,249,382,26,light);
      }
    }
  }
  globalThis.SummitView=View;
})();
