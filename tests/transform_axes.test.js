const test=require("node:test");
const assert=require("node:assert/strict");
const fs=require("node:fs");
const vm=require("node:vm");
const path=require("node:path");
const source=["viewport.js","transform.js"].map(name=>
  fs.readFileSync(path.join(__dirname,"../alct_layout/ui",name),"utf8")).join("\n");
const {rotationBasis,rotateAtPivot,worldPoint}=vm.runInNewContext(source+
  "\n;({rotationBasis,rotateAtPivot,worldPoint})");

function close(actual,expected) {
  actual.forEach((v,i)=>assert.ok(Math.abs(v-expected[i])<1e-8,`${v} != ${expected[i]}`));
}

test("world Z and local X quarter turns preserve an offset pivot at arbitrary pitch",()=>{
  const offset=[21,-31,47];
  for (const pitch_deg of [0,41,90,-90]) {
    const row={yaw_deg:53,pitch_deg,roll_deg:-27,location_cm:[320,-85,123]};
    const basis=rotationBasis(row);
    const pivot=worldPoint({basis,position:row.location_cm},offset);
    const expectedWorld=basis.map(([x,y,z])=>[-y,x,z]);
    const expectedLocal=[basis[0],basis[2],basis[1].map(n=>-n)];
    for (const [axis,expected] of [[[0,0,1],expectedWorld],[basis[0],expectedLocal]]) {
      const pose=rotateAtPivot(row,axis,Math.PI/2,pivot,offset);
      const rotated=rotationBasis(pose);
      rotated.forEach((v,i)=>close(v,expected[i]));
      close(worldPoint({basis:rotated,position:pose.location_cm},offset),pivot);
    }
  }
});
