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

function camera(view, width, height, points, plan=false) {
  const diagonal = Math.SQRT1_2;
  const eye = plan ? [0,0,1] : [.5,-.5,diagonal];
  const right = plan ? [1,0,0] : [diagonal,diagonal,0], up = cross(eye,right);
  const extents = [right,up,eye].map(axis => extent(points, p => dot(axis,p)));
  const [mx,my,mz] = extents.map(([lo,hi]) => (lo+hi)/2);
  const [w,h,d] = extents.map(([lo,hi]) => hi-lo);
  const cm = Math.max(50/width,w/(width*.82),h/(height*.82)) / view.zoom;
  return {
    right, up, eye, cm, width, height, half: [width*cm/2,height*cm/2,Math.max(d*.8,1)],
    center: [mx-view.pan[0]*cm,my+view.pan[1]*cm,mz],
    project(p) {
      return [width/2+(dot(right,p)-this.center[0])/cm,height/2-(dot(up,p)-this.center[1])/cm,dot(eye,p)];
    },
  };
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
  const edges = [];
  if (creases.size < 8500) {
    for (const edge of creases.values()) {
      if (edge.count === 1 || edge.sharp) {
        for (const id of edge.ends) edges.push(...mesh.vertices[id],0,0,1);
      }
    }
  }
  return {vertices:new Float32Array(vertices),edges:new Float32Array(edges),triangles,points:mesh.vertices};
}

class GLViewport {
  constructor(gl) {
    this.gl = gl;
    const program = gl.createProgram();
    const sources = [
      [gl.VERTEX_SHADER,[
        "attribute vec3 aPosition; attribute vec3 aNormal;",
        "uniform mat3 uBasis,uCamera; uniform vec3 uPosition,uCenter,uHalf;",
        "uniform float uDepth; varying vec3 vNormal;",
        "void main(){ vec3 p = uBasis*aPosition + uPosition;",
        "vec3 q = (uCamera*p-uCenter)/uHalf;",
        "gl_Position = vec4(q.x,q.y,-q.z-uDepth,1.); vNormal=uBasis*aNormal; }",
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
    this.uniforms = Object.fromEntries(["Basis","Camera","Position","Center","Half","Color","Light","Depth","Shaded"]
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
    gl.clearColor(.061,.098,.105,1);
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    const {right,up,eye} = view;
    gl.uniformMatrix3fv(u.Camera,false,[right[0],up[0],eye[0],right[1],up[1],eye[1],right[2],up[2],eye[2]]);
    gl.uniform3fv(u.Center,view.center);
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
    for (const [key,shape] of Object.entries(scene.meshes)) {
      const entry = faceData(shape);
      if (this.renderer) {
        entry.solid=this.renderer.buffer(entry.vertices);
        entry.wire=this.renderer.buffer(entry.edges);
      }
      this.meshes.set(key,entry);
    }
    this.instances = scene.instances;
  }

  render(layout,view,options) {
    const canvas = this.canvas;
    const width=canvas.clientWidth,height=canvas.clientHeight;
    if (!width || !height || !this.instances) return;
    const pixel = Math.min(2,window.devicePixelRatio || 1);
    const w=Math.round(width*pixel), h=Math.round(height*pixel);
    if (canvas.width!==w || canvas.height!==h) {canvas.width=w; canvas.height=h;}
    const regionMap = new Map(layout.regions.map(region=>[region.id,region]));
    const bounds = this.instances.filter(part=>!options.visibleStructures || options.visibleStructures.has(part.structure)).map(part=>({part,points:boundsPoints(part.bounds).map(p=>worldPoint(part,p))}));
    const fits = bounds.flatMap(entry=>entry.points);
    const shown = bounds.filter(({part,points})=>{
      if (options.shell) return true;
      if (part.role==="roof") return false;
      if (part.role!=="wall") return true;
      const ys=points.map(p=>p[1]), xs=points.map(p=>p[0]);
      const wallDepth=Math.max(...ys)-Math.min(...ys);
      const wallWidth=Math.max(...xs)-Math.min(...xs);
      return wallDepth>Math.min(120,wallWidth/3) || Math.min(...ys)>regionMap.get(part.region).bounds_cm[1]+70;
    }).map(entry=>entry.part);
    const cam = camera(view,width,height,fits,options.plan);
    this.camera=cam;
    this.visible=shown;
    const limits = [0,1].map(axis => extent(fits, p => p[axis]));
    const span = Math.max(...limits.map(([lo,hi])=>hi-lo));
    const gridStep = Math.max(100,Math.ceil(span/5500)*100);
    const [[x0,x1],[y0,y1]]=limits.map(([lo,hi])=>
      [Math.floor(lo/gridStep)*gridStep-gridStep*3,Math.ceil(hi/gridStep)*gridStep+gridStep*3]);
    const z = extent(fits, p => p[2])[0]-3;
    const grid=[];
    for(let x=x0;x<=x1;x+=gridStep) grid.push([x,y0,z],[x,y1,z]);
    for(let y=y0;y<=y1;y+=gridStep) grid.push([x0,y,z],[x1,y,z]);
    const entries = shown.map(part=>({part,mesh:this.meshes.get(part.mesh),color:options.color(part)}));
    if(this.renderer) this.drawGL(cam,w,h,grid,entries);
    else this.drawCanvas(cam,pixel,grid,entries);
    return cam;
  }

  drawGL(cam,w,h,grid,entries) {
    const gpu=this.renderer;
    gpu.begin(cam,w,h);
    gpu.stream(grid,rgb("#233637"),true);
    for (const {part,mesh,color} of entries) {
      gpu.draw(part,mesh.solid,color,1,false);
    }
    for (const {part,mesh,color} of entries) {
      if (part.role === "terrain") continue;
      const edge=blend(color,rgb("#1e2929"),.52);
      gpu.draw(part,mesh.wire,edge,0,true,.00025);
    }
  }

  drawCanvas(cam,pixel,grid,entries) {
    const ctx=this.context;
    ctx.setTransform(pixel,0,0,pixel,0,0);
    ctx.fillStyle="#10191b";
    ctx.fillRect(0,0,cam.width,cam.height);
    const draw=(pts,color,line)=>{
      ctx.beginPath();
      ctx.moveTo(pts[0][0],pts[0][1]);
      for(const [x,y] of pts.slice(1)) ctx.lineTo(x,y);
      if(line) {ctx.strokeStyle=color;ctx.stroke();}
      else {ctx.closePath();ctx.fillStyle=color;ctx.fill();}
    };
    for(let i=0;i<grid.length;i+=2) draw(grid.slice(i,i+2).map(p=>cam.project(p)),"#233637",true);
    const tris=[];
    for(const {part,mesh,color} of entries) {
      const projected=mesh.points.map(p=>cam.project(worldPoint(part,p)));
      for(const {ids,normal} of mesh.triangles) {
        const n=worldPoint({basis:part.basis,position:[0,0,0]},normal);
        const shade=.51+.49*Math.abs(dot(n,light));
        tris.push({points:ids.map(i=>projected[i]),color:css(color.map(v=>v*shade))});
      }
    }
    const depth=tri=>tri.points.reduce((sum,p)=>sum+p[2],0);
    for(const tri of tris.sort((a,b)=>depth(a)-depth(b))) draw(tri.points,tri.color,false);
  }

  pick(point) {
    const cam=this.camera;
    let best=-Infinity, chosen=null;
    for(const part of this.visible || []) {
      if (part.role === "terrain") continue;
      const projected=boundsPoints(part.bounds).map(p=>cam.project(worldPoint(part,p)));
      if(![0,1].every(i=>Math.min(...projected.map(p=>p[i]))-3<=point[i] &&
                          Math.max(...projected.map(p=>p[i]))+3>=point[i])) continue;
      const mesh=this.meshes.get(part.mesh);
      const coords=mesh.points.map(p=>cam.project(worldPoint(part,p)));
      for(const {ids:[a,b,c]} of mesh.triangles) {
        const depth=hitTriangle(point,coords[a],coords[b],coords[c]);
        if(depth>best) {best=depth;chosen=part;}
      }
    }
    return chosen;
  }
}
