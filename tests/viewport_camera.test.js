// Run with node --test tests/viewport_camera.test.js.
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");
const source = fs.readFileSync(path.join(__dirname, "../alct_layout/ui/viewport.js"), "utf8");
const {camera, AlctViewport, viewPlanes, inFrustum, overlaySegment,flightDirection,wheelFlightSpeed} =
  vm.runInNewContext(source + "\n;({camera,AlctViewport,viewPlanes,inFrustum,overlaySegment,flightDirection,wheelFlightSpeed})");

test("Q/E move along world Z, cancel in combination, and respect diagonal speed",()=>{
  const direction=(...keys)=>Array.from(flightDirection(new Set(keys),1.2,.7),n=>n || 0);
  assert.deepEqual(direction("KeyE"),[0,0,1]);
  assert.deepEqual(direction("KeyQ"),[0,0,-1]);
  assert.deepEqual(direction("KeyQ","KeyE"),[0,0,0]);
  assert.ok(Math.abs(Math.hypot(...direction("KeyW","KeyA","KeyQ"))-1)<1e-10);
});

test("wheel speed is reversible, bounded, and supports all wheel delta modes",()=>{
  const fast=wheelFlightSpeed(1,-100,0);
  assert.ok(fast>1);
  assert.equal(wheelFlightSpeed(1,-3,1),fast);
  assert.equal(wheelFlightSpeed(1,-1,2),fast);
  assert.ok(Math.abs(wheelFlightSpeed(fast,100,0)-1)<1e-10);
  assert.equal(wheelFlightSpeed(1,-100000,0),8);
  assert.equal(wheelFlightSpeed(1,100000,0),1/8);
});

test("free camera clips geometry crossing the eye and cannot select geometry behind it",()=>{
  const view={yaw:0,pitch:0,pivot:[0,0,0],zoom:1,flyDistance:100};
  const cam=camera(view,800,600,[[-200,-100,-100],[200,100,100]]);
  const triangle=[[90,-5,-5],[110,0,5],[90,5,-5]];
  const clipped=cam.clip(triangle);
  assert.equal(clipped.length,4);
  for (const p of clipped) assert.ok(cam.ahead(p)>=cam.near-1e-8);
  const viewport=Object.create(AlctViewport.prototype);
  viewport.camera=cam;
  assert.ok(!viewport.boundsHit([[101,-5,0],[150,5,10]],()=>true));
  assert.ok(viewport.boundsHit(triangle,()=>false));
  assert.ok(cam.clip([[150,0,0],[160,0,0]],false).length===0);
});

for (const plan of [false,true]) {
  test("selection projects back to its dragged pixels after orbit and pan, plan="+plan,()=>{
    const part={role:"structure",position:[60,50,45],basis:[[1,0,0],[0,1,0],[0,0,1]],
      bounds:[[-20,-20,0],[20,20,0]],mesh:"plate"};
    const viewport=Object.create(AlctViewport.prototype);
    viewport.visible=[part];
    viewport.meshes=new Map([["plate",{points:[[-20,-20,0],[20,-20,0],[0,20,0]],triangles:[{ids:[0,1,2]}]}]]);
    for (const pitch of [-.7,0,.8]) {
      const cam=camera({yaw:1.9,pitch,zoom:1.5,pivot:[22,50,45]},900,560,[[-100,-100,-50],[150,140,130]],plan);
      viewport.camera=cam;
      const [x,y]=cam.project(part.position);
      const a=[x-6,y-6], b=[x+6,y+6];
      const hit=viewport.selectRect(b,a,0);
      assert.equal(hit.parts[0].part,part);
      for (const [i,expected] of [a,[b[0],a[1]],b,[a[0],b[1]]].entries()) {
        const pixel=cam.project(hit.footprint[i]);
        assert.ok(Math.hypot(pixel[0]-expected[0],pixel[1]-expected[1])<1e-6);
      }
    }
  });
}

test("frustum culling preserves spanning geometry and rejects offscreen boxes",()=>{
  const view={yaw:0,pitch:0,pivot:[0,0,0],fitCm:1,zoom:1,flyDistance:100};
  for (const plan of [true,false]) {
    const cam=camera(view,200,100,[[-200,-200,-100],[200,200,100]],plan);
    const planes=viewPlanes(cam);
    assert.ok(inFrustum({min:[-500,-500,-2],max:[500,500,2]},planes));
    assert.ok(!inFrustum({min:[0,200,-2],max:[2,202,2]},planes));
    if (!plan) {
      assert.ok(!inFrustum({min:[101,-1,-1],max:[105,1,1]},planes));
      assert.ok(inFrustum({min:[95,-1,-1],max:[105,1,1]},planes));
    }
  }
});

test("near-camera dashed overlays stay within the viewport and preserve crossing edges",()=>{
  const cam=camera({yaw:0,pitch:0,pivot:[0,0,0],fitCm:1,zoom:1,flyDistance:100},
    200,100,[[-200,-200,-100],[200,200,100]]);
  const path=overlaySegment(cam,[100,-500,0],[0,500,0],-3);
  assert.equal(path,"M-4.0,47.0L204.0,47.0");
  assert.equal(overlaySegment(cam,[100,500,0],[0,600,0]),"");
  assert.equal(overlaySegment(cam,[150,-1,0],[110,1,0]),"");
});
