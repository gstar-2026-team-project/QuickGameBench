// Distances and lateral positions are metres. Velocities are metres per second.
(() => {
  "use strict";
  const HZ=24, DT=1/HZ, FINISH=2340, LIMIT=60*HZ;
  const clamp=(value,low,high)=>Math.max(low,Math.min(high,value));
  const approach=(value,target,delta)=>value+clamp(target-value,-delta,delta);
  const smooth=t=>t*t*(3-2*t);
  const ASPHALT_EDGE=4.8, ROAD_STEP=4, BEND_TRANSITION=22;
  const YAW_PER_SIDE_SPEED=.019, DRIFT_YAW=.22, SIDE_DECELERATION=38;
  function curvature(bend,z){
    const into=Math.min(z-bend.start,bend.end-z);
    return bend.curvature*smooth(clamp(into/BEND_TRANSITION,0,1));
  }
  function randomSource(seed){
    let n=seed>>>0;
    return ()=>{n=(Math.imul(n,1664525)+1013904223)>>>0;return n/4294967296;};
  }

  // Course distance is arc length. Integrate the tangent for plan-view coordinates.
  class Pass {
    constructor(seed){
      const random=randomSource(seed);
      this.bends=[240,690,1110,1560,2000].map((z,i)=>{
        const start=z+Math.round(random()*38);
        const originalLength=150+Math.round(random()*12);
        const hairpin=[1,2,4].includes(i);
        const length=hairpin?BEND_TRANSITION+.8*(originalLength-BEND_TRANSITION):originalLength;
        const degrees=hairpin?135:i===0?65:45;
        return {start,end:start+length,direction:i%2?-1:1,hairpin,degrees};
      });
      this.direction=random()<.5?-1:1;
      for(const bend of this.bends){
        bend.direction*=this.direction;
        // The two 22 m smooth entry/exit transitions integrate to 22 m combined.
        bend.curvature=bend.direction*bend.degrees*Math.PI/180/(bend.end-bend.start-BEND_TRANSITION);
      }
      this.points=[{x:0,z:0,heading:0}];
      for(let station=0;station<FINISH+420;station+=ROAD_STEP){
        const mid=station+ROAD_STEP/2,b=this.bends.find(b=>mid>=b.start && mid<b.end);
        const previous=this.points.at(-1),turn=b && station>=b.start?curvature(b,mid)*ROAD_STEP:0;
        const tangent=previous.heading+turn/2;
        this.points.push({x:previous.x+ROAD_STEP*Math.sin(tangent),
          z:previous.z+ROAD_STEP*Math.cos(tangent),heading:previous.heading+turn});
      }
    }
    sample(station){
      const i=clamp(Math.floor(station/ROAD_STEP),0,this.points.length-2);
      const a=this.points[i],b=this.points[i+1],t=station/ROAD_STEP-i;
      return {x:a.x+(b.x-a.x)*t,z:a.z+(b.z-a.z)*t,heading:a.heading+(b.heading-a.heading)*t};
    }
    position(station,lane){
      const p=this.sample(station);
      return {x:p.x+lane*Math.cos(p.heading),z:p.z-lane*Math.sin(p.heading)};
    }
    locate(wx,wz,station){
      // Find the road cross-section through this world point, starting on the current branch.
      for(let i=0;i<8;i++){
        const p=this.sample(station);
        const along=(wx-p.x)*Math.sin(p.heading)+(wz-p.z)*Math.cos(p.heading);
        if(Math.abs(along)<1e-9)break;
        station+=along;
      }
      const p=this.sample(station);
      return {station,lane:(wx-p.x)*Math.cos(p.heading)-(wz-p.z)*Math.sin(p.heading)};
    }
  }

  class Race {
    constructor(seed=0){this.reset(seed);}
    reset(seed){
      this.course=new Pass(seed);
      this.frame=0;this.distance=0;this.x=0;this.sideSpeed=0;this.speed=0;
      this.cameraHeading=0;this.cameraLane=0;
      this.heading=0;this.steeringYaw=0;this.drift=0;this.sliding=false;
      this.stuckOnShoulder=false;
      this.held=new Set();
      const lane=2.9*this.course.direction;
      // These are starting positions. The first centre car reaches the straight
      // beyond the opening bend before a full-speed player can catch it.
      // The next centre car follows the same bend offset so it can be passed before turn 2.
      this.traffic=[
        [this.course.bends[0].end-55,0],
        [this.course.bends[0].end+12,-lane],
        [this.course.bends[0].end+44,0],[570,lane],[645,lane],
        [720,-lane],[785,lane],
        [875,-lane],[955,lane],[1048,0],
        [1150,-lane],[1215,lane],
        [1310,lane],[1368,-lane],[1427,0],[1495,-lane],
        [1567,-lane],[1640,lane]
      ].map(([distance,lane])=>({distance,lane,speed:11}));
      this.bendIndex=0;
      this.done=false;this.reason="";
    }
    advanceTraffic(previous,previousX){
      const length=4.2,width=1.88;
      for(const car of this.traffic){
        const oldZ=car.distance;
        car.distance+=car.speed*DT;
        const gap=oldZ-previous,next=car.distance-this.distance;
        if(Math.min(gap,next)>length || Math.max(gap,next)<-length)continue;
        if(Math.min(previousX,this.x)>car.lane+width || Math.max(previousX,this.x)<car.lane-width)continue;
        const rear=gap>=length-1e-8,front=gap<=-length+1e-8;
        // Touching bumpers only constrain motion that would close the gap.
        if((rear && next>=gap) || (front && next<=gap))continue;
        const hitAt=rear?length:front?-length:gap;
        const t=gap===next?0:clamp((hitAt-gap)/(next-gap),0,1);
        const hitX=previousX+(this.x-previousX)*t;
        if((rear || front) && Math.abs(hitX-car.lane)<width){
          this.distance=clamp(car.distance-hitAt,previous,FINISH);
          this.speed=car.speed;
        }else if(Math.abs(this.x-car.lane)<width){
          this.x=car.lane+(previousX<car.lane?-width:width);
          this.sideSpeed=0;
        }
      }
    }
    step(action={}){
      if(this.done)return;
      const down=new Set(action.keys_down||[]);
      for(const k of down)this.held.add(k);
      for(const k of action.keys_up||[])this.held.delete(k);
      const active=k=>down.has(k)||this.held.has(k);
      const steer=Number(active("ArrowRight"))-Number(active("ArrowLeft"));
      const gas=active("ArrowUp"),shoulder=Math.abs(this.x)>ASPHALT_EDGE;
      const bend=this.course.bends[this.bendIndex];
      const previous=this.distance;
      this.frame++;
      this.sliding=Boolean(!gas && steer && this.speed>=22 && !shoulder);
      const previousDrift=this.drift;
      this.drift=approach(this.drift,this.sliding?steer:0,DT*(this.sliding?4:6));
      const roadHeading=this.course.sample(previous).heading;
      const relative=this.heading-roadHeading;
      const inward=-Math.sign(this.x);
      const rejoining=this.stuckOnShoulder && gas && (steer===inward || (!steer && relative*inward>0));
      const target=shoulder?(rejoining?4:0):(gas?60:0);
      const acceleration=this.speed<target?17:shoulder?28:26;
      this.speed=approach(this.speed,target,DT*acceleration);
      const previousX=this.x;
      const oldHeading=this.heading;
      if(!steer || this.speed===0){
        // Unwind only the yaw from the last input, independent of the road ahead.
        const previousYaw=this.steeringYaw;
        this.steeringYaw=approach(previousYaw,0,DT*SIDE_DECELERATION*YAW_PER_SIDE_SPEED);
        this.heading+=this.steeringYaw-previousYaw+(this.drift-previousDrift)*DRIFT_YAW;
      }
      if(steer && this.speed>0){
        // Keep the original arcade response while the driver is steering.
        const travel=this.speed*DT;
        const load=bend?curvature(bend,previous+travel/2):0;
        const steering=steer*Math.min(6.8,this.speed*.34);
        const outward=-load*.30*this.speed*this.speed;
        this.sideSpeed=approach(this.sideSpeed,steering+outward,DT*30);
        this.x=clamp(previousX+this.sideSpeed*DT,-6.1,6.1);
        if(Math.abs(this.x)===6.1)this.sideSpeed=0;
        this.distance=Math.min(FINISH,previous+travel);
        this.steeringYaw=this.sideSpeed*YAW_PER_SIDE_SPEED;
        this.heading=this.course.sample(this.distance).heading+this.steeringYaw+this.drift*DRIFT_YAW;
      }else if(this.speed>0){
        const travelHeading=(oldHeading+this.heading)/2;
        const pos=this.course.position(previous,previousX),travel=this.speed*DT;
        const dx=Math.sin(travelHeading)*travel,dz=Math.cos(travelHeading)*travel;
        const next=this.course.locate(pos.x+dx,pos.z+dz,previous);
        this.distance=clamp(next.station,0,FINISH);
        this.x=clamp(next.lane,-6.1,6.1);
        if(this.x!==next.lane){
          // Stop at the point of contact on this trajectory, including between ticks.
          this.distance=previous;
          if(this.x!==previousX){
            let lo=0,hi=1;
            for(let i=0;i<24;i++){
              const t=(lo+hi)/2;
              const point=this.course.locate(pos.x+t*dx,pos.z+t*dz,previous);
              if(Math.abs(point.lane)>6.1)hi=t;
              else{lo=t;this.distance=point.station;}
            }
          }
          if(!rejoining)this.speed=0;
        }
        this.sideSpeed=(this.x-previousX)/DT;
      }else this.sideSpeed=0;
      this.advanceTraffic(previous,previousX);
      if(steer && this.distance!==previous){
        // Resume the original road-following view gradually when the driver turns.
        const targetHeading=this.course.sample(this.distance-7.8).heading;
        this.cameraHeading=approach(this.cameraHeading,targetHeading,1.1*DT);
        this.cameraLane=approach(this.cameraLane,this.x,6.8*DT);
      }
      if(Math.abs(this.x)<=ASPHALT_EDGE)this.stuckOnShoulder=false;
      else if(this.speed===0)this.stuckOnShoulder=true;
      if(bend && this.distance>=bend.end)this.bendIndex++;
      const finished=this.distance>=FINISH;
      this.done=finished || this.frame>=LIMIT;
      this.reason=finished?"FINISHED":this.done?"TIME UP":"";
    }
    get score(){return this.distance;}
    get gameplay(){
      return {distance_metres:this.distance,course_metres:FINISH,bends_passed:this.bendIndex,
        finish_seconds:this.reason==="FINISHED"?this.frame/HZ:null};
    }
  }
  const api={Race,FINISH,HZ,LIMIT};
  if(typeof module!=="undefined" && module.exports)module.exports=api;
  else globalThis.SummitRace=api;
})();
