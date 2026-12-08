"use strict";

let assetTool = "move", assetSpace = "local", assetGesture = null;
const pivotOffsets=new WeakMap();
const axisNames = ["X","Y","Z"], axisColors = ["#d85046","#30864e","#337dc4"];
const angleKeys = ["roll_deg","pitch_deg","yaw_deg"];

function rotationBasis(row) {
  const [y,p,r] = ["yaw_deg","pitch_deg","roll_deg"].map(k=>(row[k] || 0)*Math.PI/180);
  const cy=Math.cos(y), sy=Math.sin(y), cp=Math.cos(p), sp=Math.sin(p), cr=Math.cos(r), sr=Math.sin(r);
  return [[cp*cy,cp*sy,sp],[sr*sp*cy-cr*sy,sr*sp*sy+cr*cy,-sr*cp],
    [-cr*sp*cy-sr*sy,sr*cy-cr*sp*sy,cr*cp]];
}

function pivotOffset(row, basis) {
  if (pivotOffsets.has(row)) return pivotOffsets.get(row);
  const solidIds=new Set(row.components.filter(c=>c.shape.kind!=="anchor").map(c=>c.id));
  const low=[Infinity,Infinity,Infinity], high=[-Infinity,-Infinity,-Infinity];
  for (const {part,points} of state.viewport.bounds) {
    if (part.structure!==row.id || (solidIds.size && !solidIds.has(part.component))) continue;
    for (const point of points) {
      const offset=sub(point,row.location_cm);
      basis.forEach((axis,i)=>{
        const coordinate=dot(offset,axis);
        low[i]=Math.min(low[i],coordinate);
        high[i]=Math.max(high[i],coordinate);
      });
    }
  }
  const center=low.map((v,i)=>Number.isFinite(v) ? (v+high[i])/2 : 0);
  pivotOffsets.set(row,center);
  return center;
}

// Rotate the whole UE basis about the displayed world-space axis, then recover its Rotator.
function rotateAtPivot(original,axis,radians,pivot,offset) {
  const c=Math.cos(radians), s=Math.sin(radians);
  const basis=rotationBasis(original).map(v=>{
    const tangent=cross(axis,v), along=dot(axis,v)*(1-c);
    return v.map((n,i)=>n*c+tangent[i]*s+axis[i]*along);
  });
  const [x,y,z]=basis, horizontal=Math.hypot(x[0],x[1]);
  const yaw=horizontal>1e-8 ? Math.atan2(x[1],x[0]) : (original.yaw_deg || 0)*Math.PI/180;
  const roll=horizontal>1e-8 ? Math.atan2(-y[2],z[2]) :
    Math.atan2(Math.sign(x[2])*(y[0]*Math.cos(yaw)+y[1]*Math.sin(yaw)),y[1]*Math.cos(yaw)-y[0]*Math.sin(yaw));
  return {yaw_deg:yaw*180/Math.PI,pitch_deg:Math.atan2(x[2],horizontal)*180/Math.PI,roll_deg:roll*180/Math.PI,
    location_cm:sub(pivot,worldPoint({basis,position:[0,0,0]},offset))};
}

function previewPose(row) {
  const basis = rotationBasis(row);
  const apply = v=>[0,1,2].map(i=>dot(v,basis.map(axis=>axis[i])));
  const parts = new Map(row.components.map(c=>[c.id,c]));
  for (const entry of state.viewport.bounds) {
    if (entry.part.structure!==row.id) continue;
    const c=parts.get(entry.part.component);
    entry.part.position=apply(c.location_cm).map((v,i)=>v+row.location_cm[i]);
    entry.part.basis=rotationBasis(c).map(apply);
    Object.assign(entry,worldBounds(entry.part));
  }
  state.viewport.viewSet=null;
}

function beginCopyPreview(g) {
  const id="inst_"+crypto.randomUUID().replaceAll("-","").slice(0,18);
  const copy=structuredClone(g.original);
  const labels=new Set(state.layout.structures.map(s=>s.label));
  const base=Array.from(copy.label.replace(/ · 副本 \d+$/u,""));
  let n=1;
  do {
    const suffix=" · 副本 "+n++;
    copy.label=base.slice(0,120-suffix.length).join("")+suffix;
  } while (labels.has(copy.label));
  copy.id=id;
  g.pose=copy;
  g.before=state.viewport.bounds;
  const copies=g.before.filter(entry=>entry.part.structure===g.original.id).map(({part})=>
    worldBounds({...part,structure:id,alias:id+"/"+part.component}));
  state.viewport.setBounds([...g.before,...copies]);
}

function drawAssetHandles(overlay,cam) {
  const row=assetGesture?.pose || state.layout.structures.find(s=>s.id===state.choice.structure);
  if (!row?.library_id || boxMode() ||
      !state.viewport.visible.some(p=>p.structure===row.id)) return;
  const basis=rotationBasis(row);
  const offset=assetGesture?.offset || pivotOffset(row,basis);
  const origin=worldPoint({basis,position:row.location_cm},offset);
  if (cam.ahead(origin)<cam.near) return;
  const center=cam.project(origin);
  const scale=cam.cm*(cam.plan ? 1 : cam.ahead(origin)/cam.distance);
  const axes=assetSpace==="local" ? basis : identity;
  for (let i=0;i<3;i++) {
    const handle=svg("g",{"data-axis":axisNames[i],class:"asset-handle"});
    let path, direction;
    if (assetTool==="move") {
      const tip=cam.project(origin.map((v,k)=>v+axes[i][k]*60*scale));
      direction=[tip[0]-center[0],tip[1]-center[1]];
      if (Math.hypot(...direction)<8) continue;
      path="M"+center.slice(0,2).join(",")+"L"+tip.slice(0,2).join(",");
      const length=Math.hypot(...direction), [ux,uy]=direction.map(n=>n/length);
      const arrow=svg("polygon",{points:[tip,[tip[0]-9*ux-4*uy,tip[1]-9*uy+4*ux],
        [tip[0]-9*ux+4*uy,tip[1]-9*uy-4*ux]].map(p=>p.slice(0,2).join(",")).join(" "),
        fill:axisColors[i],"pointer-events":"all"});
      const text=svg("text",{x:tip[0]+3,y:tip[1]-3,fill:axisColors[i],"font-weight":"bold",
        "pointer-events":"bounding-box"});
      text.textContent=axisNames[i]; handle.append(arrow,text);
    } else {
      const axis=axes[i], a=unit(cross(axis,Math.abs(axis[2])>.8 ? identity[0] : identity[2])), b=cross(axis,a);
      path=Array.from({length:65},(_,j)=>{
        const t=j*Math.PI/32, p=origin.map((v,k)=>v+scale*48*(Math.cos(t)*a[k]+Math.sin(t)*b[k]));
        return (j ? "L" : "M")+cam.project(p).slice(0,2).join(",");
      }).join("");
    }
    handle.append(svg("path",{d:path,stroke:axisColors[i],"stroke-width":3,fill:"none"}),
      svg("path",{d:path,stroke:"transparent","stroke-width":16,"stroke-linecap":"round",
        fill:"none","pointer-events":"stroke"}));
    handle.onpointerdown=event=>{
      if (event.button!==0) return;
      event.preventDefault(); event.stopPropagation();
      if (state.busy || drag.start || assetGesture) return;
      const ray=cam.ray(...canvasPoint(event)), normal=axes[i];
      const startAngle=assetTool==="rotate" ? ringVector(ray,origin,normal) : null;
      assetGesture={original:row,pose:{...row,location_cm:[...row.location_cm]},cam,origin,offset,normal,startAngle,
        duplicate:event.altKey,layout:state.layout,direction,scale,start:[event.clientX,event.clientY],pointer:event.pointerId,moved:false};
      $("map").focus({preventScroll:true});
      overlay.setPointerCapture(event.pointerId);
    };
    overlay.append(handle);
  }
}

function ringVector(ray,origin,normal) {
  const projection=dot(ray.dir,normal);
  if (Math.abs(projection)<.02) return null;
  const t=dot(sub(origin,ray.origin),normal)/projection;
  return unit(ray.origin.map((v,i)=>v+t*ray.dir[i]-origin[i]));
}

function installAssetHandles() {
  try {assetSpace=localStorage.getItem("alct.assetSpace")==="world" ? "world" : "local";} catch {}
  const overlay=$("map-labels");
  window.addEventListener("pointermove",e=>{
    const g=assetGesture;
    if (!g || g.pointer!==e.pointerId) return;
    const dx=e.clientX-g.start[0], dy=e.clientY-g.start[1];
    if (!g.moved) {
      if (Math.hypot(dx,dy)<2) return;
      if (g.duplicate) beginCopyPreview(g);
      // Editing an instance at the edge of an auto-fitted scene must not move the camera.
      state.view.pivot=[...g.cam.target];
      state.view.fitCm=g.cam.cm*state.view.zoom;
    }
    g.moved=true;
    if (assetTool==="move") {
      const [x,y]=g.direction;
      const distance=60*g.scale*(dx*x+dy*y)/(x*x+y*y);
      g.pose.location_cm=g.original.location_cm.map((v,i)=>v+distance*g.normal[i]);
    } else {
      const end=ringVector(g.cam.ray(...canvasPoint(e)),g.origin,g.normal);
      const delta=g.startAngle && end ? Math.atan2(dot(g.normal,cross(g.startAngle,end)),dot(g.startAngle,end))
        : (dx-dy)*Math.PI/180;
      Object.assign(g.pose,rotateAtPivot(g.original,g.normal,delta,g.origin,g.offset));
    }
    previewPose(g.pose);
    scheduleMap();
  });
  function finish(e,commit) {
    const g=assetGesture;
    if (!g || g.pointer!==e.pointerId) return;
    assetGesture=null;
    if (overlay.hasPointerCapture(e.pointerId)) overlay.releasePointerCapture(e.pointerId);
    if (g.layout!==state.layout) return;
    if (g.duplicate && g.moved) {
      if (commit && !state.busy) commitDraggedCopy(g);
      else {state.viewport.setBounds(g.before);scheduleMap();}
    } else if (commit && g.moved) {
      applyInstancePose(g.original,g.pose);
    } else if (g.moved) {previewPose(g.original);renderMap();}
  }
  function cancelGesture() {
    if (assetGesture) finish({pointerId:assetGesture.pointer},false);
  }
  window.addEventListener("blur",cancelGesture);
  document.addEventListener("keydown",event=>{
    if (event.key==="Escape" && assetGesture) {event.preventDefault();cancelGesture();}
  });
  window.addEventListener("pointerup",e=>finish(e,true),true);
  window.addEventListener("pointercancel",e=>finish(e,false),true);
  overlay.onlostpointercapture=e=>{
    if (e.target===overlay && !overlay.hasPointerCapture(e.pointerId)) finish(e,false);
  };
}
