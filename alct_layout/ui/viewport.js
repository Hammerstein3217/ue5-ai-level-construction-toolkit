"use strict";

const dot = (a,b) => a[0]*b[0]+a[1]*b[1]+a[2]*b[2];
const sub = (a,b) => a.map((v,i) => v-b[i]);
const cross = (a,b) => [a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]];
const unit = v => {const norm = Math.hypot(...v); return norm ? v.map(a => a/norm) : [0,0,1];};
const identity = [[1,0,0],[0,1,0],[0,0,1]];
const worldPoint = (part,p) => part.position.map((v,i) => v+p[0]*part.basis[0][i]+p[1]*part.basis[1][i]+p[2]*part.basis[2][i]);
const boundsPoints = ([a,b]) => [a[0],b[0]].flatMap(x => [a[1],b[1]].flatMap(y => [a[2],b[2]].map(z => [x,y,z])));
const blend = (a,b,t) => a.map((v,i) => v+(b[i]-v)*t);
const rgb = str => str.slice(1).match(/.{2}/g).map(s => parseInt(s,16)/255);
const css = color => "rgb(" + color.map(x => Math.round(x*255)).join(",") + ")";
const light = unit([-.4,-.54,.8]);

function extent(points, project) {
  let low = Infinity, high = -Infinity;
  for (const point of points) {
    const value = project(point);
    low = Math.min(low, value);
    high = Math.max(high, value);
  }
  return [low, high];
}

function eyeAxis(yaw,pitch) {
  return [Math.cos(yaw)*Math.cos(pitch),Math.sin(yaw)*Math.cos(pitch),Math.sin(pitch)];
}

function flightDirection(keys,yaw,pitch) {
  const forward=Number(keys.has("KeyW"))-Number(keys.has("KeyS"));
  const side=Number(keys.has("KeyD"))-Number(keys.has("KeyA"));
  const vertical=Number(keys.has("KeyE"))-Number(keys.has("KeyQ"));
  const eye=eyeAxis(yaw,pitch);
  const direction=[-forward*eye[0]-side*Math.sin(yaw),-forward*eye[1]+side*Math.cos(yaw),vertical-forward*eye[2]];
  const norm=Math.max(1,Math.hypot(...direction));
  return direction.map(v=>v/norm);
}

function wheelFlightSpeed(current,delta,mode) {
  const notches=mode===1 ? delta/3 : mode===2 ? delta : delta/100;
  return Math.min(8,Math.max(1/8,current*2**(-notches/3)));
}

function camera(view, width, height, points, plan=false, spans=null) {
  const {yaw,pitch} = view;
  const eye = plan ? [0,0,1] : eyeAxis(yaw,pitch);
  const right = plan ? [1,0,0] : [-Math.sin(yaw),Math.cos(yaw),0], up = cross(eye,right);
  spans ??= [0,1,2].map(i=>extent(points,p=>p[i]));
  const target = view.pivot || spans.map(([lo,hi])=>(lo+hi)/2);
  const radius = Math.max(30, Math.hypot(...spans.map(([a,b])=>b-a))/2);
  const farExtent = Math.max(...boundsPoints([spans.map(s=>s[0]),spans.map(s=>s[1])]).map(p=>Math.abs(dot(sub(p,target),eye))));
  const cm = (view.fitCm || 2.15*radius/Math.min(width,height))/view.zoom;
  const distance = view.flyDistance ?? cm*Math.min(width,height)*(2.8/2.15);
  const depthRange = Math.max(2*distance,farExtent+1);
  const center = [dot(target,right),dot(target,up),dot(target,eye)];
  const position = target.map((n,i)=>n+eye[i]*distance);
  return {
    right,up,eye,cm,width,height,center,target,position,plan,distance,near:1,
    ahead(p) {return plan ? Infinity : distance-(dot(eye,p)-center[2]);},
    clip(points,closed=true) {
      if (plan || points.every(p=>this.ahead(p)>=this.near)) return points;
      const result=[];
      let a=closed ? points.at(-1) : points[0], za=this.ahead(a);
      for (const b of points) {
        const zb=this.ahead(b);
        if ((za>=this.near)!==(zb>=this.near)) result.push(blend(a,b,(this.near-za)/(zb-za)));
        if (zb>=this.near) result.push(b);
        a=b;za=zb;
      }
      return result;
    },
    half:[width*cm/2,height*cm/2,depthRange], perspective:plan ? 0 : depthRange/distance,
    project(p) {
      const depth = dot(eye,p)-center[2], w = plan ? 1 : 1-depth/distance;
      return [width/2+(dot(right,p)-center[0])/(cm*w),height/2-(dot(up,p)-center[1])/(cm*w),depth/w];
    },
    ray(x,y) {
      const onPlane = target.map((n,i)=>n+(x-width/2)*cm*right[i]+(height/2-y)*cm*up[i]);
      return plan ? {origin:onPlane.map((n,i)=>n+distance*eye[i]),dir:eye.map(n=>-n)}
                  : {origin:position,dir:unit(sub(onPlane,position))};
    },
  };
}

// Frustum planes face inward. A box is outside only when even its furthest corner is outside.
function viewPlanes(cam) {
  const planes=[];
  const add=(normal,origin,offset)=>planes.push([...normal,offset-dot(normal,origin)]);
  for (const [i,axis] of [cam.right,cam.up].entries()) {
    for (const sign of [-1,1]) {
      if (cam.plan) add(axis.map(v=>sign*v),cam.target,cam.half[i]);
      else add(axis.map((v,k)=>sign*v-cam.eye[k]*cam.half[i]/cam.distance),cam.position,0);
    }
  }
  if (!cam.plan) add(cam.eye.map(v=>-v),cam.position,-cam.near);
  return planes;
}

function worldBounds(part) {
  const points=boundsPoints(part.bounds).map(v=>worldPoint(part,v));
  const [[x0,x1],[y0,y1],[z0,z1]]=[0,1,2].map(i=>extent(points,p=>p[i]));
  return {part,points,min:[x0,y0,z0],max:[x1,y1,z1]};
}

function inFrustum({min,max},planes) {
  for (const [x,y,z,w] of planes) {
    if (x*(x>=0 ? max[0]:min[0])+y*(y>=0 ? max[1]:min[1])+z*(z>=0 ? max[2]:min[2])+w < -.01) return false;
  }
  return true;
}

// Keep dashed SVG strokes crossing the near plane from expanding to millions of pixels.
function overlaySegment(camera,a,b,offsetY=0) {
  const edge=camera.clip([a,b],false);
  if (edge.length!==2) return "";
  const [x,y0]=camera.project(edge[0]), [x1,y1]=camera.project(edge[1]);
  const y=y0+offsetY, dx=x1-x, dy=y1-y0;
  let start=0,end=1;
  for (const [origin,delta,limit] of [[x,dx,camera.width],[y,dy,camera.height]]) {
    if (!delta) {
      if (origin < -4 || origin > limit+4) return "";
      continue;
    }
    const a=(-4-origin)/delta, b=(limit+4-origin)/delta;
    start=Math.max(start,Math.min(a,b)); end=Math.min(end,Math.max(a,b));
    if (start>end) return "";
  }
  return "M"+(x+start*dx).toFixed(1)+","+(y+start*dy).toFixed(1)+
         "L"+(x+end*dx).toFixed(1)+","+(y+end*dy).toFixed(1);
}

function faceData(mesh) {
  const vertices = [], creases = new Map(), triangles = [];
  for (const ids of mesh.triangles) {
    const [a,b,c] = ids.map(i => mesh.vertices[i]);
    const n = cross(sub(b,a),sub(c,a));
    if (Math.hypot(...n) < 1e-8) continue;
    const normal = unit(n);
    for (const p of [a,b,c]) vertices.push(...p,...normal);
    triangles.push({ids, normal});
    for (let i=0;i<3;i++) {
      const ends = [ids[i],ids[(i+1)%3]].sort((a,b) => a-b), key = ends.join(",");
      const edge = creases.get(key);
      if (edge) {
        edge.count++;
        edge.sharp ||= Math.abs(dot(edge.normal,normal)) < .88;
      } else creases.set(key,{ends,normal,count:1,sharp:false});
    }
  }
  const edges = [], creaseKeys = new Set();
  if (creases.size < 8500) {
    for (const [key,edge] of creases) {
      if (edge.count === 1 || edge.sharp) {
        creaseKeys.add(key);
        for (const id of edge.ends) edges.push(...mesh.vertices[id],0,0,1);
      }
    }
  }
  return {vertices:new Float32Array(vertices),edges:new Float32Array(edges),creaseKeys,triangles,points:mesh.vertices};
}

class GLViewport {
  constructor(gl) {
    this.gl = gl;
    const program = gl.createProgram();
    const sources = [
      [gl.VERTEX_SHADER,[
        "attribute vec3 aPosition; attribute vec3 aNormal;",
        "uniform mat3 uBasis,uCamera; uniform vec3 uPosition,uCenter,uHalf;",
        "uniform float uDepth,uPerspective,uNear; varying vec3 vNormal;",
        "void main(){ vec3 p = uBasis*aPosition + uPosition;",
        "vec3 q = (uCamera*p-uCenter)/uHalf;",
        "float w=1.-q.z*uPerspective; float z=uPerspective>0. ? w-2.*uNear-uDepth*uNear : -q.z-uDepth;",
        "gl_Position = vec4(q.xy,z,w); vNormal=uBasis*aNormal; }",
      ].join("\n")],
      [gl.FRAGMENT_SHADER,[
        "precision mediump float; varying vec3 vNormal;",
        "uniform vec3 uColor,uLight; uniform float uShaded;",
        "void main(){ float n = abs(dot(normalize(vNormal),uLight));",
        "gl_FragColor = vec4(uColor * mix(1.,.51+.49*n,uShaded),1.); }",
      ].join("\n")],
    ];
    for (const [type,source] of sources) {
      const shader = gl.createShader(type);
      gl.shaderSource(shader,source);
      gl.compileShader(shader);
      if (!gl.getShaderParameter(shader,gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(shader));
      gl.attachShader(program,shader);
      gl.deleteShader(shader);
    }
    gl.linkProgram(program);
    if (!gl.getProgramParameter(program,gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(program));
    gl.useProgram(program);
    this.attributes = ["aPosition","aNormal"].map(name => gl.getAttribLocation(program,name));
    this.uniforms = Object.fromEntries(["Basis","Camera","Position","Center","Half","Color","Light","Depth","Shaded","Perspective","Near"]
      .map(name => [name,gl.getUniformLocation(program,"u"+name)]));
    for (const index of this.attributes) gl.enableVertexAttribArray(index);
    gl.uniform3fv(this.uniforms.Light,light);
    gl.enable(gl.DEPTH_TEST);
    gl.depthFunc(gl.LEQUAL);
    this.scratch = gl.createBuffer();
  }

  buffer(data) {
    const gl = this.gl;
    if (!data.length) return null;
    const buffer = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER,buffer);
    gl.bufferData(gl.ARRAY_BUFFER,data,gl.STATIC_DRAW);
    return {buffer,count:data.length/6};
  }

  release(data) {
    for (const mesh of data.values()) {
      if (mesh.solid) this.gl.deleteBuffer(mesh.solid.buffer);
      if (mesh.wire) this.gl.deleteBuffer(mesh.wire.buffer);
    }
  }

  begin(view,w,h) {
    const gl = this.gl, u = this.uniforms;
    gl.viewport(0,0,w,h);
    gl.clearColor(.88,.9,.89,1);
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    const {right,up,eye} = view;
    gl.uniformMatrix3fv(u.Camera,false,[right[0],up[0],eye[0],right[1],up[1],eye[1],right[2],up[2],eye[2]]);
    gl.uniform3fv(u.Center,view.center);
    gl.uniform1f(u.Perspective,view.perspective);
    gl.uniform1f(u.Near,view.near/view.distance);
    gl.uniform3fv(u.Half,view.half);
  }

  draw(part,surface,color,shaded,lines,bias=0) {
    if (!surface) return;
    const gl = this.gl, u = this.uniforms;
    gl.uniformMatrix3fv(u.Basis,false,part.basis.flat());
    gl.uniform3fv(u.Position,part.position);
    gl.uniform3fv(u.Color,color);
    gl.uniform1f(u.Depth,bias);
    gl.uniform1f(u.Shaded,shaded);
    gl.bindBuffer(gl.ARRAY_BUFFER,surface.buffer);
    for (const [i,index] of this.attributes.entries()) gl.vertexAttribPointer(index,3,gl.FLOAT,false,24,i*12);
    gl.drawArrays(lines?gl.LINES:gl.TRIANGLES,0,surface.count);
  }

  stream(vertices,color,lines,bias=0) {
    if (!vertices.length) return;
    const gl = this.gl;
    const data = new Float32Array(vertices.length*6);
    vertices.forEach((point,i) => data.set([...point,0,0,1],i*6));
    gl.bindBuffer(gl.ARRAY_BUFFER,this.scratch);
    gl.bufferData(gl.ARRAY_BUFFER,data,gl.DYNAMIC_DRAW);
    this.draw({basis:identity,position:[0,0,0]},{buffer:this.scratch,count:vertices.length},color,0,lines,bias);
  }
}

function hitTriangle([x,y],a,b,c) {
  const area=(b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0]);
  if (Math.abs(area)<1e-8) return -Infinity;
  const u=((x-a[0])*(c[1]-a[1])-(y-a[1])*(c[0]-a[0]))/area;
  const v=((b[0]-a[0])*(y-a[1])-(b[1]-a[1])*(x-a[0]))/area;
  return u<0 || v<0 || u+v>1 ? -Infinity : a[2]+u*(b[2]-a[2])+v*(c[2]-a[2]);
}

class AlctViewport {
  constructor(canvas) {
    this.canvas = canvas;
    const gl = canvas.getContext("webgl",{antialias:true,alpha:false});
    this.renderer = gl ? new GLViewport(gl) : null;
    this.context = gl ? null : canvas.getContext("2d");
    canvas.dataset.renderer=gl?"webgl":"canvas";
    this.meshes = new Map();
  }

  setScene(scene) {
    this.renderer?.release(this.meshes);
    this.meshes.clear();
    this.addMeshes(scene.meshes);
    this.setBounds(scene.instances.map(worldBounds));
  }

  addMeshes(meshes) {
    for (const [key,shape] of Object.entries(meshes)) {
      if (this.meshes.has(key)) continue;
      const entry = faceData(shape);
      if (this.renderer) {
        entry.solid=this.renderer.buffer(entry.vertices);
        entry.wire=this.renderer.buffer(entry.edges);
      }
      this.meshes.set(key,entry);
    }
  }

  appendScene(scene) {
    this.addMeshes(scene.meshes);
    this.setBounds(this.bounds.concat(scene.instances.map(worldBounds)));
  }

  setBounds(bounds) {
    this.bounds=bounds;
    this.instances=bounds.map(entry=>entry.part);
    this.viewSet=null;
    this.roofs=this.bounds.filter(entry=>entry.part.role==="roof");
  }

  render(layout,view,options) {
    const canvas = this.canvas;
    const width=canvas.clientWidth,height=canvas.clientHeight;
    if (!width || !height || !this.instances) return;
    const pixel = Math.min(2,window.devicePixelRatio || 1);
    const w=Math.round(width*pixel), h=Math.round(height*pixel);
    if (canvas.width!==w || canvas.height!==h) {canvas.width=w; canvas.height=h;}
    const key=options.focusKey ?? options.visibleStructures;
    if (!this.viewSet || this.viewSet.key!==key || this.viewSet.shell!==options.shell) {
      this.viewSet=this.prepareView(layout,options,key);
    }
    const {shown,spans,grid}=this.viewSet;
    const cam=camera(view,width,height,null,options.plan,spans);
    this.camera=cam;
    this.planes=viewPlanes(cam);
    this.onScreen=shown.filter(entry=>inFrustum(entry,this.planes)).map(entry=>entry.part);
    const entries=this.onScreen.map(part=>({part,mesh:this.meshes.get(part.mesh),color:options.color(part)}));
    const lines = options.lines !== false;
    if(this.renderer) this.drawGL(cam,w,h,lines ? grid : [],entries,lines);
    else this.drawCanvas(cam,pixel,lines ? grid : [],entries,lines);
    return cam;
  }

  prepareView(layout,options,key) {
    const regionMap=new Map(layout.regions.map(r=>[r.id,r]));
    const bounds=options.visibleStructures ? this.bounds.filter(e=>options.visibleStructures.has(e.part.structure)) : this.bounds;
    const spans=[0,1,2].map(i=>[extent(bounds,e=>e.min[i])[0],extent(bounds,e=>e.max[i])[1]]);
    const shown=bounds.filter(({part,min,max})=>{
      if (options.shell) return true;
      if (part.role==="roof") return false;
      if (part.role!=="wall") return true;
      return max[1]-min[1]>Math.min(120,(max[0]-min[0])/3) || min[1]>regionMap.get(part.region).bounds_cm[1]+70;
    });
    this.visible=shown.map(entry=>entry.part);
    const limits=spans.slice(0,2);
    const span = Math.max(...limits.map(([lo,hi])=>hi-lo));
    const gridStep = Math.max(100,Math.ceil(span/5500)*100);
    const [[x0,x1],[y0,y1]]=limits.map(([lo,hi])=>
      [Math.floor(lo/gridStep)*gridStep-gridStep*3,Math.ceil(hi/gridStep)*gridStep+gridStep*3]);
    const z = spans[2][0]-3;
    const grid=[];
    for(let x=x0;x<=x1;x+=gridStep) grid.push([x,y0,z],[x,y1,z]);
    for(let y=y0;y<=y1;y+=gridStep) grid.push([x0,y,z],[x1,y,z]);
    return {key,shell:options.shell,spans,shown,grid};
  }

  drawGL(cam,w,h,grid,entries,lines=true) {
    const gpu=this.renderer;
    gpu.begin(cam,w,h);
    gpu.stream(grid,rgb("#b5bfbe"),true);
    for (const {part,mesh,color} of entries) {
      gpu.draw(part,mesh.solid,color,1,false);
    }
    if (!lines) return;
    for (const {part,mesh,color} of entries) {
      if (part.role === "terrain") continue;
      const edge=blend(color,rgb("#182328"),.83);
      gpu.draw(part,mesh.wire,edge,0,true,.00025);
    }
  }

  drawCanvas(cam,pixel,grid,entries,lines=true) {
    const ctx=this.context;
    ctx.setTransform(pixel,0,0,pixel,0,0);
    ctx.fillStyle="#e0e6e3";
    ctx.fillRect(0,0,cam.width,cam.height);
    const draw=(pts,color,line)=>{
      ctx.beginPath();
      ctx.moveTo(pts[0][0],pts[0][1]);
      for(const [x,y] of pts.slice(1)) ctx.lineTo(x,y);
      if(line) {ctx.strokeStyle=color;ctx.stroke();}
      else {ctx.closePath();ctx.fillStyle=color;ctx.fill();}
    };
    for(let i=0;i<grid.length;i+=2) {
      const segment=cam.clip(grid.slice(i,i+2),false);
      if(segment.length===2) draw(segment.map(p=>cam.project(p)),"#b5bfbe",true);
    }
    const tris=[];
    for(const {part,mesh,color} of entries) {
      const world=mesh.points.map(p=>worldPoint(part,p));
      const projected=world.map(p=>cam.ahead(p)>=cam.near ? cam.project(p) : null);
      for(const {ids,normal} of mesh.triangles) {
        let points=ids.map(i=>projected[i]);
        const clipped=points.includes(null);
        if (clipped) points=cam.clip(ids.map(i=>world[i])).map(p=>cam.project(p));
        if (points.length<3) continue;
        const n=worldPoint({basis:part.basis,position:[0,0,0]},normal);
        const shade=.51+.49*Math.abs(dot(n,light));
        tris.push({points,color:css(color.map(v=>v*shade)),mesh,ids,clipped});
      }
    }
    const depth=tri=>tri.points.reduce((sum,p)=>sum+p[2],0)/tri.points.length;
    for(const tri of tris.sort((a,b)=>depth(a)-depth(b))) {
      draw(tri.points,tri.color,false);
      if (!lines || tri.clipped) continue;
      for (let i=0;i<3;i++) {
        const key=[tri.ids[i],tri.ids[(i+1)%3]].sort((a,b)=>a-b).join(",");
        if (tri.mesh.creaseKeys.has(key)) draw([tri.points[i],tri.points[(i+1)%3]],"#38413f",true);
      }
    }
  }

  pick(point) {
    return this.surface(point)?.part;
  }

  surface(point, includeTerrain=false) {
    const cam=this.camera;
    let best=-Infinity, chosen=null;
    for(const part of this.onScreen || this.visible || []) {
      if (!includeTerrain && part.role === "terrain") continue;
      const corners=boundsPoints(part.bounds).map(p=>worldPoint(part,p));
      if (!this.boundsHit(corners,ps=>[0,1].every(i=>ps.some(p=>p[i]<=point[i]+3) && ps.some(p=>p[i]>=point[i]-3)))) continue;
      for(const poly of this.projectFaces(part)) {
        for(let i=2;i<poly.length;i++) {
          const depth=hitTriangle(point,poly[0],poly[i-1],poly[i]);
          if(depth>best) {best=depth;chosen=part;}
        }
      }
    }
    if (!chosen) return null;
    const depth = cam.plan ? best : best / (1 + best/cam.distance);
    const ray = cam.ray(...point);
    const t = (depth - dot(sub(ray.origin,cam.target),cam.eye)) / dot(ray.dir,cam.eye);
    return {part:chosen, position:ray.origin.map((v,i)=>v+t*ray.dir[i])};
  }

  boundsHit(corners,test) {
    const cam=this.camera, front=corners.filter(p=>cam.ahead(p)>=cam.near);
    return front.length>0 && (front.length<corners.length || test(front.map(p=>cam.project(p))));
  }

  *projectFaces(part) {
    const cam=this.camera, mesh=this.meshes.get(part.mesh);
    const world=mesh.points.map(p=>worldPoint(part,p));
    const projected=world.map(p=>cam.ahead(p)>=cam.near ? cam.project(p) : null);
    for (const {ids} of mesh.triangles) {
      const face=ids.map(i=>projected[i]);
      if (face.every(Boolean)) yield face;
      else if (face.some(Boolean)) yield cam.clip(ids.map(i=>world[i])).map(p=>cam.project(p));
    }
  }

  selectRect(start, end, floorZ) {
    const cam = this.camera;
    const x0 = Math.min(start[0],end[0]), x1 = Math.max(start[0],end[0]);
    const y0 = Math.min(start[1],end[1]), y1 = Math.max(start[1],end[1]);
    const center = [(x0+x1)/2,(y0+y1)/2], half = [(x1-x0)/2,(y1-y0)/2];
    const intersects = points => [0,1].every(i =>
      points.some(p => p[i] >= center[i]-half[i]) && points.some(p => p[i] <= center[i]+half[i]));
    // Rectangle axes plus the three triangle edge normals form a complete separating-axis test.
    const hits = tri => intersects(tri) && tri.every((a,i) => {
      const b = tri[(i+1)%tri.length], nx = a[1]-b[1], ny = b[0]-a[0];
      const radius = Math.abs(nx)*half[0] + Math.abs(ny)*half[1];
      const side = tri.map(p => nx*(p[0]-center[0]) + ny*(p[1]-center[1]));
      return Math.min(...side) <= radius && Math.max(...side) >= -radius;
    });
    const parts = [];
    for (const part of this.onScreen || this.visible || []) {
      if (part.role === "terrain") continue;
      const corners = boundsPoints(part.bounds).map(p=>worldPoint(part,p));
      if (!this.boundsHit(corners,intersects)) continue;
      for (const poly of this.projectFaces(part)) {
        if (hits(poly)) {parts.push({part,corners});break;}
      }
    }
    const rays = [[x0,y0],[x1,y0],[x1,y1],[x0,y1]].map(([x,y])=>cam.ray(x,y));
    const distances = rays.map(({origin,dir})=>(floorZ-origin[2])/dir[2]);
    const onFloor = distances.every(t=>Number.isFinite(t) && t>0 && t<1e7);
    const footprint = rays.map(({origin,dir},i)=>{
      const t = onFloor ? distances[i] : dot(sub(cam.target,origin),cam.eye)/dot(dir,cam.eye);
      return origin.map((n,j)=>n+dir[j]*t);
    });
    return {parts,footprint,onFloor,direction:cam.ray(...center).dir};
  }
}
