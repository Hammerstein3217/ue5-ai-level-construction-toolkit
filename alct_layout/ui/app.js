"use strict";

const $ = id => document.getElementById(id);
if (window.chrome?.webview) {
  document.documentElement.classList.add("studio");
  $("cli-state").hidden=false;
}
const element = (tag, text, className) => {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
};
const svg = (tag, attrs) => {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
  return node;
};
const defaultView = () => ({zoom:1,pivot:null,yaw:-Math.PI/4,pitch:Math.PI/4});
const denseRoutes = layout => layout.connections.length >= 40;
const state = {
  layout: null, review: null, choice: {}, view: defaultView(),
  route: null, tab: "inspect", file: null, approval: null, busy: false, lastResult: null, attempts: [],
  building: false,
};
const palette = ["#6bbda5", "#9eb980", "#b99b6d", "#70a9bd", "#a38dba", "#c79c92"];
const groupNames = {scale: "比例尺", clearance: "通行净空", openness: "空间收放", structure: "结构表达", flow: "动线"};
const designNames = {brief: "需求与约束", flow: "主线与支路", massing: "空间层级", wayfinding: "空间引导",
  pacing: "节奏", validation: "可验证性"};
const roleNames = {floor: "地坪", wall: "墙体", roof: "屋顶", structure: "结构", furniture: "布置",
  landmark: "地标", socket: "挂点", ramp: "坡道", stairs: "楼梯"};
const roleColors = {floor: "#49636a", wall: "#b1bcaf", roof: "#70867e", structure: "#d1b68c",
  furniture: "#988469", landmark: "#efc88a", socket: "#dbce90", ramp: "#a892b7", stairs: "#a892b7"};
const metricLabels = {source: "数据来源", capsule_diameter_cm: "胶囊直径 (cm)", capsule_height_cm: "胶囊高度 (cm)",
  speed_cm_s: "估时速度 (cm/s)", step_cm: "最大台阶 (cm)", slope_deg: "可行走坡角 (°)",
  width_margin_cm: "通行宽度余量 (cm)", height_margin_cm: "净高余量 (cm)"};

function status(message, error = false) {
  $("status").textContent = message;
  $("status").classList.toggle("error", error);
}

async function request(path, data) {
  const headers = {"X-ALCT-Key": state.key || ""};
  const options = {headers};
  if (data !== undefined) {
    headers["Content-Type"] = "application/json";
    options.method = "POST";
    options.body = JSON.stringify(data);
  }
  const response = await fetch(path, options);
  const body = await response.json();
  if (!response.ok) throw new Error(body.error?.message || "工作台请求失败。");
  return body;
}

async function job(path, data, onUpdate = () => {}) {
  const started = await request(path, data);
  for (;;) {
    const state = await request("/api/job/" + started.job);
    onUpdate(state);
    if (state.status === "done") return state.result;
    if (state.status === "failed") throw new Error(state.error.message);
    status(state.message);
    await new Promise(resolve => setTimeout(resolve, 750));
  }
}

async function run(task) {
  if (state.busy) return;
  state.busy = true;
  refreshActions();
  try { await task(); } catch (error) { status(error.message, true); }
  finally {
    state.busy = false;
    refreshActions();
  }
}

function refreshActions() {
  for (const id of ["save", "download", "open-json", "demo", "preview", "probe", "apply-metrics"]) {
    $(id).disabled = state.busy;
  }
  $("open-draft").disabled = state.busy || !state.key;
  $("open-level").disabled = state.busy || !state.key;
  $("task-profile").disabled = state.busy || !state.defaultTaskProfile;
  $("detail-level").disabled = state.busy;
  $("scene-style").disabled = state.busy;
  $("author").disabled = $("task-profile").disabled;
  $("design-prop").disabled = state.busy || !state.key;
  $("load-draft").disabled = state.busy || !$("draft-select").value;
  $("revise").disabled = state.busy || !state.layout;
  const urban = state.taskProfiles?.[$("task-profile").value]?.city_planning === true;
  $("city-plan").hidden = !urban;
  $("city-plan").disabled = state.busy || !state.layout || !urban;
  $("open-terrain").disabled = state.busy || !state.layout;
  $("terrain-import").disabled = state.busy;
  $("terrain-read-level").disabled = state.busy;
  $("terrain-export-composed").disabled = state.busy || !state.layout?.heightfield;
  $("open-build").disabled = state.busy || !state.layout;
  $("build").disabled = state.busy || !state.approval || !$("target-confirm").checked;
  for (const id of ["target-mode", "target", "target-confirm"]) $(id).disabled = state.busy;
  $("build-close").disabled = state.building;
  if (state.offline) {
    for (const id of ["open-level","open-build","probe","terrain-read-level","asset-add","preview","build"]) {
      $(id).disabled = true;
      $(id).title = "需要连接 UE 工程";
    }
  }
}

$("open-module").onclick = () => { if (state.layout && !state.busy) $("module-file").click(); };
$("module-file").onchange = () => run(async () => {
  const file = $("module-file").files[0];
  if (!file || !state.layout) return;
  const patch = JSON.parse(await file.text());
  const result = await request("/api/building-patch", {layout: state.layout, patch});
  await showLayout(result.layout, result.review);
  $("module-file").value = "";
  status("已合并楼栋变更，可查看分层或保存草案。");
});

$("open-terrain").onclick = () => {
  const source = state.layout?.heightfield;
  if (source) {
    $("terrain-grid").value = source.quads.map(n => n + 1).join(" ");
    $("terrain-origin").value = source.origin_cm.join(" ");
    $("terrain-cell").value = source.cell_cm;
  } else {
    $("terrain-grid").value = "253 253";
    $("terrain-origin").value = state.layout.regions.reduce(([x,y,z], region) =>
      [Math.min(x, region.bounds_cm[0]), Math.min(y, region.bounds_cm[1]), Math.min(z, region.floor_z_cm)],
      [Infinity, Infinity, Infinity]).join(" ");
    $("terrain-cell").value = 100;
  }
  for (const id of ["terrain-grid", "terrain-origin", "terrain-cell"]) $(id).disabled = !!source;
  $("terrain-export").disabled = !source?.heightmap_r16;
  $("terrain-export-composed").disabled = !source;
  $("terrain-level").value = $("terrain-level").value || state.lastResult?.data?.map || "";
  $("terrain-status").hidden = true;
  $("terrain-file").value = "";
  $("terrain-dialog").showModal();
};

function downloadHeightmap(encoded, name) {
  const binary = atob(encoded);
  const bytes = Uint8Array.from(binary, char => char.charCodeAt(0));
  const url = URL.createObjectURL(new Blob([bytes], {type:"application/octet-stream"}));
  const file = element("a");
  file.href = url;
  file.download = name + ".r16";
  file.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

$("terrain-export").onclick = () => downloadHeightmap(state.layout.heightfield.heightmap_r16,state.layout.id);
$("terrain-export-composed").onclick = () => run(async () => {
  const data = await request("/api/terrain/compose", {heightfield:state.layout.heightfield});
  downloadHeightmap(data.heightmap_r16,state.layout.id+"-composed");
});

$("terrain-read-level").onclick = () => run(async () => {
  const panel = $("terrain-status");
  panel.hidden = false;
  panel.textContent = "准备读取已保存的关卡…";
  try {
    const map = $("terrain-level").value.trim();
    if (!map.startsWith("/Game/")) throw new Error("请填写以 /Game/ 开头的 Level 包路径。");
    const result = await job("/api/terrain/read-level", {layout:state.layout,map}, update => {
      if (update.message) panel.textContent = update.message;
    });
    await showLayout(result.layout,null,true);
    $("terrain-dialog").close();
    const description = result.source_mode === "alct_layers" ? `手工层 ${result.manual_vertices} 个采样` : "读取关卡合成高程";
    status(`已读取 ${map} · ${description} · 可保存为草案`);
  } catch (error) {
    panel.textContent = error.message;
    throw error;
  }
});

$("terrain-import").onclick = () => run(async () => {
  const file = $("terrain-file").files[0];
  if (!file) throw new Error("请选择 R16 高度图。");
  if (file.size > 2 * 505 * 505) throw new Error("高度图超出当前 505 × 505 顶点上限。");
  const bytes = new Uint8Array(await file.arrayBuffer());
  let binary = "";
  for (let i = 0; i < bytes.length; i += 8192) binary += String.fromCharCode(...bytes.subarray(i, i + 8192));
  const readNumbers = id => $(id).value.trim().split(/\s+/).map(Number);
  const existing = state.layout.heightfield;
  const source = {quads:readNumbers("terrain-grid").map(n => n - 1), origin_cm:readNumbers("terrain-origin"),
    cell_cm:Number($("terrain-cell").value), heightmap_r16:btoa(binary), base_cm:0, patches:[]};
  if (existing?.material_path) source.material_path = existing.material_path;
  const result = await request("/api/terrain", {layout:state.layout, source});
  await showLayout(result.layout, null, true);
  $("terrain-dialog").close();
  status(`已导入 ${result.grid.quads.map(n => n + 1).join(" × ")} 高度图 · 间距 ${result.grid.cell_cm} cm`);
});

const assetMime = "application/x-alct-library-id";
$("open-assets").onclick=async ()=>{
  if (window.chrome?.webview) {
    try {await request("/api/library/window",{});} catch(error) {status(error.message,true);}
  } else {
    const shelf=window.open("/assets","alct-asset-library","popup,width=470,height=790,resizable=yes");
    if (shelf) shelf.focus(); else status("浏览器阻止了资产库窗口，请允许本地工作台打开弹窗。",true);
  }
};

$("asset-add").onclick = ()=>{
  $("asset-result").textContent="";
  $("asset-dialog").showModal();
};
$("asset-register").onclick = ()=>run(async ()=>{
  const result=$("asset-result");
  result.textContent="正在读取 UE 静态网格…";
  try {
    await job("/api/library/project",{path:$("asset-path").value.trim()});
    $("asset-dialog").close();
    status("工程网格已加入，可从资产库拖入场景。");
  } catch(error) {result.textContent=error.message; throw error;}
});
const dropZone = $("map").closest(".map-frame");
dropZone.addEventListener("dragover",event=>{
  if (state.layout && !state.busy && (event.dataTransfer.types.includes(assetMime) || event.dataTransfer.types.includes("text/plain"))) {
    event.preventDefault();
    event.dataTransfer.dropEffect="copy";
  }
});
dropZone.addEventListener("drop",event=>{
  const asset=event.dataTransfer.getData(assetMime) || /^ALCT-ASSET:([a-z][a-z0-9_]{0,23})$/.exec(event.dataTransfer.getData("text/plain"))?.[1];
  if (!asset) return;
  event.preventDefault();
  const point=canvasPoint(event);
  run(async ()=>{
    const hit=state.viewport.surface(point,true);
    if (!hit) throw new Error("请将资产拖到当前可见的地面或构件表面。");
    let region=hit.part.region;
    if (hit.part.role==="terrain") {
      const [x,y,z]=hit.position;
      const candidates=state.layout.regions.filter(r=>x>=r.bounds_cm[0] && y>=r.bounds_cm[1] &&
        x<=r.bounds_cm[2] && y<=r.bounds_cm[3]);
      region=candidates.sort((a,b)=>Math.abs(a.floor_z_cm-z)-Math.abs(b.floor_z_cm-z))[0]?.id || state.choice.region || region;
    }
    const position=hit.position.map(v=>Number(v.toFixed(2)));
    const previous=state.layout;
    const {structure,scene}=await request("/api/library/place-instance",{
      asset,region,position,known_meshes:[...state.viewport.meshes.keys()]
    });
    const id=structure.id;
    const next={...previous,structures:[...previous.structures,structure],
      ue_actor_groups:[...(previous.ue_actor_groups || []),{id,structures:[id]}]};
    if (previous.building_access) next.building_access=previous.building_access.map(building=>({...building,
      levels:building.levels.map(level=>level.regions.includes(region) ?
        {...level,structures:[...level.structures,id]} : level)}));
    state.viewport.appendScene(scene);
    lastInstanceEdit=null;
    commitInstanceEdit(next);
    appendStructureRow(regionRows.get(region).parentElement,structure);
    choose(region,id);
    status("资产已放置。可调整变换后保存草案。");
  });
});

function invalidateApproval() {
  state.approval = null;
  $("target-confirm").checked = false;
  $("target-confirm-wrap").hidden = true;
  $("build-preview").hidden = true;
  $("build-progress").hidden = true;
  refreshActions();
}

async function showLayout(layout, review = null, keepView = false) {
  const [result, scene] = await Promise.all([
    review || request("/api/review", {layout}),
    request("/api/scene", {layout}),
  ]);
  clearTimeout(editReviewTimer);
  state.reviewPending = false;
  state.reviewError = null;
  state.viewport.setScene(scene);
  state.levelOrigin = null;
  clearBox();
  if (state.layout?.id !== layout.id) {
    $("route-overlay").checked = !denseRoutes(layout);
  }
  if (!keepView || state.layout?.task_profile !== layout.task_profile) {
    $("task-profile").value = layout.task_profile ?? state.defaultTaskProfile;
  }
  lastInstanceEdit = null;
  state.layout = layout;
  if (!keepView) state.actorSnapshot=null;
  state.review = result;
  modeNotice();
  if (keepView) {
    const activeBuilding=layout.building_access?.find(b=>b.id===state.buildingFocus);
    if (!activeBuilding) state.buildingFocus=null;
    if (!activeBuilding?.levels[state.levelFocus]) {state.levelFocus=null;state.plan=false;}
    const chosen=layout.structures.find(s=>s.id===state.choice.structure);
    if (chosen) state.choice.region=chosen.region;
    if (!layout.regions.some(r=>r.id===state.choice.region)) state.choice={region:layout.regions[0].id};
    if (!layout.routes.some(r=>r.id===state.route)) state.route=null;
  }
  if (!keepView) {
    state.view = defaultView();
    const first = layout.structures.find(s => s.role === "landmark") || layout.structures[0];
    state.choice = {region: first.region, structure: first.id, component: first.components[0].id};
    state.route = null;
    state.buildingFocus = null;
    state.levelFocus = null;
    state.plan = false;
  }
  renderBuildingFocus();
  invalidateApproval();
  render();
  publishDisplayed(result.source_sha256);
}

function publishDisplayed(hash) {
  window.chrome?.webview?.postMessage({kind:"displayed",draft:state.layout.id,title:state.layout.title,
    layout_sha256:hash,instances:state.viewport.instances.length,renderer:$("map").dataset.renderer});
}

let editReviewTimer, reviewingEdit=false;
function refreshReviewTab() {
  $("review-tab").textContent=state.reviewPending ? (state.reviewError ? "审查失败" : "审查中…") : "审查 "+state.review.score+" 分";
  if (state.tab==="review") renderReview();
}

async function reviewEditedLayout() {
  if (reviewingEdit || !state.reviewPending) return;
  const snapshot=state.layout;
  reviewingEdit=true;
  try {
    const review=await request("/api/review",{layout:snapshot});
    if (snapshot!==state.layout) return;
    state.review=review;
    state.reviewPending=false;
    publishDisplayed(review.source_sha256);
  } catch (error) {
    if (snapshot!==state.layout) return;
    state.reviewError=error.message;
    status("布局审查失败 · "+error.message,true);
  } finally {
    reviewingEdit=false;
    if (snapshot===state.layout) {
      refreshReviewTab();
      refreshActions();
    } else if (state.reviewPending) {
      clearTimeout(editReviewTimer);
      editReviewTimer=setTimeout(reviewEditedLayout,150);
    }
  }
}

function commitInstanceEdit(next) {
  state.layout=next;
  state.levelOrigin=null;
  state.reviewPending=true;
  state.reviewError=null;
  clearBox();
  invalidateApproval();
  refreshReviewTab();
  publishDisplayed(null);
  clearTimeout(editReviewTimer);
  editReviewTimer=setTimeout(reviewEditedLayout,150);
}

function button(text, fn, className = "") {
  const target = element("button", text, className);
  target.type = "button";
  target.onclick = fn;
  return target;
}

function choose(region, structure = null, component = null) {
  state.issueMarker=null;
  state.choice = {region, structure, component};
  state.tab = "inspect";
  updatePanelVisibility();
  for (const row of $("regions").querySelectorAll(".selected")) row.classList.remove("selected");
  regionRows.get(region)?.classList.add("selected");
  structureRows.get(structure)?.classList.add("selected");
  renderInspect();
  scheduleMap();
}

function renderBuildingFocus() {
  const rows = state.layout?.building_access || [];
  const building = rows.find(row=>row.id === state.buildingFocus);
  const list = $("building-focus"), floors = $("level-focus");
  list.replaceChildren(new Option("全图", ""), ...rows.map(row=>new Option(row.label,row.id)));
  list.hidden = !rows.length;
  list.value = building?.id || "";
  floors.replaceChildren(new Option("整栋剖视", ""), ...(building?.levels || []).map((level,i)=>new Option(level.label, String(i))));
  floors.hidden = !building;
  floors.value = state.levelFocus ?? "";
}
$("building-focus").onchange = () => {
  clearBox();
  state.buildingFocus = $("building-focus").value;
  state.levelFocus = null;
  state.plan = false;
  $("floor-plan").hidden = true;
  state.view = defaultView();
  const b = (state.layout.building_access || []).find(row=>row.id === state.buildingFocus);
  if (b) state.choice = {region:b.levels[0].regions[0]};
  renderBuildingFocus();
  render();
};
$("level-focus").onchange = () => {
  clearBox();
  state.levelFocus = $("level-focus").value || null;
  $("floor-plan").hidden = state.levelFocus === null;
  state.view = defaultView();
  const b = (state.layout.building_access || []).find(row=>row.id === state.buildingFocus);
  if (b && state.levelFocus !== null) state.choice = {region:b.levels[Number(state.levelFocus)].regions[0]};
  render();
};

$("floor-plan").onclick = () => {
  state.plan = !state.plan;
  $("floor-plan").textContent = state.plan ? "返回透视" : "楼层平面";
  state.view = defaultView();
  renderMap();
};

function renderMap() {
  if (!state.layout) return;
  const overlay = $("map-labels");
  const map = $("map");
  const v = state.view;
  const paletteByRegion = new Map(state.layout.regions.map((r,i) => [r.id, palette[i % palette.length]]));
  const building = (state.layout.building_access || []).find(row=>row.id === state.buildingFocus);
  const levels = building ? (state.levelFocus === null ? building.levels : [building.levels[Number(state.levelFocus)]]) : null;
  const visibleStructures = levels && new Set(levels.flatMap(level=>level.structures));
  if (typeof assetGesture!=="undefined" && assetGesture?.duplicate &&
      visibleStructures?.has(assetGesture.original.id)) visibleStructures.add(assetGesture.pose.id);
  const visibleRegions = levels && new Set(levels.flatMap(level=>level.regions));
  const entries = new Map((state.layout.building_access || []).map((b,i)=>{
    const link=state.layout.connections.find(link=>link.id === b.entry);
    return [link.to, {id:b.id,title:b.label,number:String(i+1).padStart(2,"0"),point:link.points_cm.at(-1)}];
  }));
  const interiorRegions = new Set((state.layout.building_access || []).flatMap(b=>b.levels.flatMap(level=>level.regions)));
  if (building && Number(state.levelFocus)>0) {
    const below = building.levels[Number(state.levelFocus)-1];
    for (const id of below.structures) {
      if (state.layout.structures.some(group=>group.id===id && group.role==="stairs")) visibleStructures.add(id);
    }
  }
  $("floor-plan").hidden = !building || state.levelFocus === null;
  $("floor-plan").textContent = state.plan ? "返回透视" : "楼层平面";
  document.querySelector(".view-caption").textContent = state.plan && visibleRegions && state.levelFocus!==null
    ? "楼层平面 · 右键拖动平移" : "按住右键 · WASD 移动 · Q 降 E 升 · 滚轮调速 "+Number(flySpeed.toFixed(2))+"×";
  const camera = state.viewport.render(state.layout, v, {
    shell: $("shell").checked, lines: $("lines").checked,
    visibleStructures,focusKey:building ? building.id+"/"+state.levelFocus : "all",
    plan: Boolean(building && state.levelFocus !== null && state.plan),
    color(part) {
      if (state.box?.aliases.has(part.alias)) return rgb("#88f6bd");
      const selected = part.structure === state.choice.structure &&
        (!state.choice.component || part.component === state.choice.component);
      if (part.color_hex) return blend(rgb(part.color_hex),rgb(selected ? "#f8dea0" : "#faf7ec"),selected ? .48 : .22);
      if (selected) return rgb("#f8dea0");
      if (part.proxy) return rgb("#b28dc6");
      if (part.role === "floor") return blend(rgb("#19282c"),rgb(paletteByRegion.get(part.region)),.36);
      return rgb(roleColors[part.role]);
    },
  });
  if (!camera) return;
  overlay.setAttribute("viewBox", "0 0 "+camera.width+" "+camera.height);
  const routeOverlay = $("route-overlay");
  const showRoutes = routeOverlay.checked;
  for (const key of document.querySelectorAll("[data-route-key]")) key.hidden = !showRoutes;
  const primary = new Set(state.layout.routes[0].connections.map(id=>id.replace(/^-/,"")));
  const active = state.layout.routes.find(route=>route.id===state.route);
  const roofPaths=[];
  if (!building && !$("shell").checked) {
    for (const entry of state.viewport.roofs) {
      if (!inFrustum(entry,state.viewport.planes)) continue;
      const [a,b,c,d]=[0,4,6,2].map(i=>entry.points[i]);
      roofPaths.push(overlaySegment(camera,a,b),overlaySegment(camera,b,c),
                     overlaySegment(camera,c,d),overlaySegment(camera,d,a));
    }
  }
  const roofLines=roofPaths.join("");
  const cutRoofs=roofLines ? [svg("path",{d:roofLines,class:"section-roof"})] : [];
  const paths = !showRoutes ? [] : [...state.layout.connections].sort((a,b)=>+primary.has(b.id)-+primary.has(a.id)).map(link=>{
    const main=primary.has(link.id);
    if (visibleRegions && !(visibleRegions.has(link.from) && visibleRegions.has(link.to))) return null;
    if (!active && !building && (interiorRegions.has(link.from) || interiorRegions.has(link.to))) return null;
    const selected=!active || active.connections.some(id=>id.replace(/^-/,"")===link.id);
    if (!selected && denseRoutes(state.layout)) return null;
    const segments=[];
    for(let i=1;i<link.points_cm.length;i++) {
      const segment=overlaySegment(camera,link.points_cm[i-1],link.points_cm[i],main ? -3 : -6);
      if (segment) segments.push(segment);
    }
    if (!segments.length) return null;
    return svg("path",{d:segments.join(" "),class:main?"route-main":"route-branch",opacity:selected?1:.22});
  });
  const items = state.layout.regions.filter(r=>visibleRegions ? visibleRegions.has(r.id) : !interiorRegions.has(r.id) || entries.has(r.id)).map(r => {
    const entry = !building && entries.get(r.id);
    const title = entry ? entry.number : building ? r.label.split(" · ").at(-1) : r.label;
    const [x0,y0,x1,y1] = r.bounds_cm;
    const ramp = r.type==="vertical" && state.viewport.instances.find(p=>p.region===r.id && p.role==="ramp");
    const z = ramp ? worldPoint(ramp,blend(...ramp.bounds,.5))[2] : r.floor_z_cm+14;
    const anchor=entry ? [entry.point[0],entry.point[1],entry.point[2]+245] : [(x0+x1)/2,(y0+y1)/2,z];
    if(camera.ahead(anchor)<camera.near) return null;
    const [x,y] = camera.project(anchor);
    if (x < -100 || x > camera.width+100 || y < -30 || y > camera.height+30) return null;
    const g = svg("g",{transform:"translate("+x+" "+(y+14)+")",class:"zone-label"+
      (state.choice.region===r.id?" selected":""),tabindex:0,role:"button","aria-label":r.label});
    const width = Math.min(176,12*title.length+18);
    g.append(svg("rect",{x:-width/2,y:-10,width,height:20,rx:4}));
    const label=svg("text",{x:0,y:4});
    label.textContent=title;
    g.append(label);
    g.onclick=()=>{
      if (entry) {
        $("building-focus").value = entry.id;
        $("building-focus").dispatchEvent(new Event("change"));
      } else choose(r.id);
    };
    g.onkeydown=event=>{if(event.key==="Enter" || event.key===" ") {event.preventDefault();g.onclick();}};
    return g;
  });
  const triad = svg("g",{class:"view-axes",transform:"translate("+(camera.width-55)+" "+(camera.height-55)+")"});
  for(const [index,[name,color]] of [["X","#e6947e"],["Y","#a4edc7"],["Z","#92b9e8"]].entries()) {
    const x=22*camera.right[index], y=-22*camera.up[index];
    if(Math.hypot(x,y)<2) continue;
    triad.append(svg("line",{x1:0,y1:0,x2:x,y2:y,stroke:color}));
    const label=svg("text",{x:x+Math.sign(x)*5,y:y+Math.sign(y)*5,fill:color});
    label.textContent=name; triad.append(label);
  }
  overlay.replaceChildren(...cutRoofs,...paths.filter(Boolean),...items.filter(Boolean),triad);
  if (state.box) {
    const points = camera.clip(state.box.footprint).map(p=>camera.project(p).slice(0,2).join(",")).join(" ");
    overlay.append(svg("polygon",{points,fill:"none",stroke:"#87f8ba","stroke-dasharray":"5 4"}));
  }
  if (state.issueMarker?.layout===state.layout && camera.ahead(state.issueMarker.point)>camera.near) {
    const [cx,cy]=camera.project(state.issueMarker.point);
    overlay.append(svg("circle",{cx,cy,r:11,fill:"none",stroke:"#ff785d","stroke-width":3,"pointer-events":"none"}),
      svg("circle",{cx,cy,r:2.5,fill:"#ff785d","pointer-events":"none"}));
  }
  if (typeof drawAssetHandles==="function") drawAssetHandles(overlay,camera);
  $("zoom").textContent=Math.round(v.zoom*100)+"%";
  $("scale").textContent=(camera.plan ? "" : "焦平面 ")+camera.cm.toFixed(1)+" m / 100 px";
}

const regionRows=new Map(), structureRows=new Map();
function appendStructureRow(group,structure) {
  const selected=state.choice.structure===structure.id;
  const display = state.review?.outline?.structures?.[structure.id];
  const prefix = display?.folders[2] || structure.category || roleNames[structure.role];
  const item=button(prefix+" · "+(display?.label || structure.label),()=>choose(structure.region,structure.id,structure.components[0].id),
    "structure-row"+(selected ? " selected" : ""));
  structureRows.set(structure.id,item);
  group.append(item);
}

function renderLeft() {
  regionRows.clear();
  structureRows.clear();
  const list = $("regions");
  list.replaceChildren();
  state.layout.regions.forEach((region, index) => {
    const group = element("div", undefined, "region-group");
    const row = button(state.review?.outline?.regions?.[region.id] || region.label, () => choose(region.id), "region-row" +
      (state.choice.region === region.id ? " selected" : ""));
    const swatch = element("span", undefined, "swatch");
    swatch.style.background = palette[index % palette.length];
    row.prepend(swatch);
    group.append(row);
    regionRows.set(region.id,row);
    for (const structure of state.layout.structures.filter(s => s.region === region.id)) {
      appendStructureRow(group,structure);
    }
    list.append(group);
  });
  $("region-count").textContent = state.layout.regions.length + " 个区域";
}

let lastInstanceEdit = null;

// Rooms and connected structural geometry still use the authoritative scene compiler.
function localInstance(row) {
  return row.library_id && ["furniture","landmark","structure"].includes(row.role);
}

function validInstancePose(pose) {
  return pose.location_cm.every(n=>Number.isFinite(n) && Math.abs(n)<=90000) &&
    angleKeys.every(k=>Number.isFinite(pose[k] ?? 0) && Math.abs(pose[k] ?? 0)<=360);
}

function commitDraggedCopy({layout,original,pose,before}) {
  if (!validInstancePose(pose)) {
    state.viewport.setBounds(before);
    scheduleMap();
    status("坐标须在 ±90000 cm 内，角度须在 ±360° 内。",true);
    return;
  }
  const next={...layout,structures:[...layout.structures,pose],
    ue_actor_groups:[...(layout.ue_actor_groups || []),{id:pose.id,structures:[pose.id]}]};
  if (layout.building_access) next.building_access=layout.building_access.map(building=>({...building,
    levels:building.levels.map(level=>level.structures.includes(original.id) ?
      {...level,structures:[...level.structures,pose.id]} : level)}));
  run(async ()=>{
    const local=localInstance(pose);
    try {
      if (local) {
        // Match model.component_alias so picking, box selection and UE use the same component IDs.
        const entries=state.viewport.bounds.slice(before.length);
        const encoder=new TextEncoder();
        await Promise.all(entries.map(async ({part})=>{
          const key=encoder.encode(JSON.stringify([pose.id,part.component]));
          const digest=new Uint8Array(await crypto.subtle.digest("SHA-256",key));
          part.alias="p_"+Array.from(digest.subarray(0,10),b=>b.toString(16).padStart(2,"0")).join("");
        }));
        commitInstanceEdit(next);
        renderLeft();
      } else {
        await showLayout(next,null,true);
      }
    } catch (error) {
      if (state.layout===layout) {state.viewport.setBounds(before);scheduleMap();}
      throw error;
    }
    lastInstanceEdit={previous:layout,instance:original,bounds:local ? before : null,action:"复制"};
    choose(pose.region,pose.id);
    status("已复制并选中 · "+pose.label);
  });
}

function applyInstancePose(original,pose) {
  const next={...state.layout,structures:state.layout.structures.map(s=>s.id===original.id ? pose : s)};
  if (localInstance(original)) {
    if (!validInstancePose(pose)) {
      previewPose(original);
      scheduleMap();
      status("坐标须在 ±90000 cm 内，角度须在 ±360° 内。",true);
      return;
    }
    previewPose(pose);
    lastInstanceEdit=null;
    commitInstanceEdit(next);
    renderInspect();
    scheduleMap();
    status("已更新实例变换。");
  } else {
    run(async ()=>{
      try {await showLayout(next,null,true);}
      catch(error) {if (original.library_id) previewPose(original);scheduleMap();throw error;}
    });
  }
}

function removePlacedAsset(id) {
  const previous=state.layout;
  const instance=previous?.structures.find(row=>row.id===id && row.library_id);
  if (!instance || state.busy || drag.start || assetGesture) return;
  const next={...previous,structures:previous.structures.filter(s=>s.id!==id)};
  if (next.building_access) next.building_access=next.building_access.map(building=>({...building,
    levels:building.levels.map(level=>({...level,structures:level.structures.filter(key=>key!==id)}))}));
  if (next.ue_actor_groups) next.ue_actor_groups=next.ue_actor_groups.map(group=>({...group,
    structures:group.structures.filter(key=>key!==id)})).filter(group=>group.structures.length);
  const owned=ref=>typeof ref==="string" && ref.startsWith(id+"/");
  if (next.quality_checks) next.quality_checks=next.quality_checks.filter(c=>!owned(c.subject) && !owned(c.support));
  function deleted(bounds) {
    lastInstanceEdit={previous,instance,bounds,action:"删除"};
    choose(instance.region);
    status("已删除场景实例 · "+instance.label);
  }
  if (localInstance(instance) && next.structures.length) {
    const bounds=state.viewport.bounds;
    state.viewport.setBounds(bounds.filter(entry=>entry.part.structure!==id));
    commitInstanceEdit(next);
    structureRows.get(id)?.remove();
    structureRows.delete(id);
    deleted(bounds);
  } else {
    run(async ()=>{await showLayout(next,null,true);deleted(null);});
  }
}

function undoInstanceEdit() {
  if (!lastInstanceEdit || state.busy || drag.start || assetGesture) return;
  const {previous,instance,bounds,action}=lastInstanceEdit;
  function restored() {
    choose(instance.region,instance.id);
    status("已撤销"+action+" · "+instance.label);
  }
  if (bounds) {
    state.viewport.setBounds(bounds);
    lastInstanceEdit=null;
    commitInstanceEdit(previous);
    renderLeft();
    restored();
  } else {
    run(async ()=>{await showLayout(previous,null,true);restored();});
  }
}

function selectAssetTool(mode) {
  if (drag.start || assetGesture || assetTool===mode) return;
  assetTool=mode;
  redrawAssetHandles();
  for (const control of $("inspect").querySelectorAll("[aria-keyshortcuts]")) {
    const active=control.getAttribute("aria-keyshortcuts")===(mode==="move" ? "W" : "E");
    control.classList.toggle("primary",active);
    control.setAttribute("aria-pressed",String(active));
  }
}

function redrawAssetHandles() {
  const overlay=$("map-labels");
  overlay.querySelectorAll(".asset-handle").forEach(handle=>handle.remove());
  if (state.viewport.camera) drawAssetHandles(overlay,state.viewport.camera);

}

document.addEventListener("keydown",event=>{
  if (event.defaultPrevented || event.repeat || event.isComposing || event.altKey || event.shiftKey ||
      event.target.closest?.("input,textarea,select,[contenteditable=true]") || document.querySelector("dialog[open]")) return;
  if ((event.code==="KeyW" || event.code==="KeyE") && !event.ctrlKey && !event.metaKey &&
      !drag.start && typeof assetGesture!=="undefined" && !assetGesture && !boxMode() &&
      state.layout?.structures.some(s=>s.id===state.choice.structure && s.library_id)) {
    event.preventDefault();
    selectAssetTool(event.code==="KeyW" ? "move" : "rotate");
  } else if (event.key==="Delete" && !event.ctrlKey && !event.metaKey && !boxMode() &&
      state.layout?.structures.some(s=>s.id===state.choice.structure && s.library_id)) {
    event.preventDefault();
    removePlacedAsset(state.choice.structure);
  } else if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase()==="z" && lastInstanceEdit) {
    event.preventDefault();
    undoInstanceEdit();
  }
});

function editNames(panel, region, selected, source) {
  const box = element("details", undefined, "name-editor");
  box.append(element("summary", "编辑大纲名称和分类"));
  const fields = [
    [region,"label","区域名",240], [selected,"category","分类（留空使用结构角色）",60],
    [selected,"label","结构名",120]
  ];
  if (source) fields.push([source,"part","部位（相同名称归为一组）",48], [source,"label","构件名",160]);
  const inputs = fields.map(([obj,key,caption,limit]) => {
    const label = element("label",caption);
    const input = element("input");
    input.type = "text"; input.maxLength = limit; input.value = obj[key] || "";
    input.required = key==="label";
    label.append(input); box.append(label);
    return input;
  });
  box.append(button("应用名称", () => run(async () => {
    const next = structuredClone(state.layout);
    const owner = next.structures.find(s=>s.id===selected.id);
    const item = owner.components.find(c=>c.id===source?.id);
    const targets = [next.regions.find(r=>r.id===region.id),owner,owner,item,item];
    fields.forEach(([,key],i) => {
      const value = inputs[i].value.trim();
      if (inputs[i].required && !value) throw new Error("名称不能为空。");
      if (value) targets[i][key] = value;
      else delete targets[i][key];
    });
    await showLayout(next,null,true);
    status("大纲已更新。原始结构和构件 ID 保持不变。");
  })));
  panel.append(box);
}

function renderInspect() {
  const panel = $("inspect");
  panel.replaceChildren();
  if (lastInstanceEdit) panel.append(button("撤销"+lastInstanceEdit.action+" · "+lastInstanceEdit.instance.label,undoInstanceEdit));
  const selected = state.layout.structures.find(s => s.id === state.choice.structure);
  const region = state.layout.regions.find(r => r.id === state.choice.region);
  if (!selected) {
    if (!region) { panel.append(element("p", "在三维预览中选取区域或构件。")); return; }
    const [x0,y0,x1,y1] = region.bounds_cm;
    panel.append(element("h2", state.review.outline?.regions?.[region.id] || region.label), element("h3", "空间功能"), element("p", region.function),
      element("h3", "范围"), element("p", (x1-x0)/100 + " × " + (y1-y0)/100 + " m"),
      element("p", "地面标高 " + region.floor_z_cm + " cm"));
    if (region.landmark) panel.append(element("h3", "地标"), element("p", region.landmark));
    if (region.open_space_reason) panel.append(element("h3", "留白意图"), element("p", region.open_space_reason));
    return;
  }
  const display = state.review.outline?.structures?.[selected.id];
  panel.append(element("h2", display?.label || selected.label),
    element("p", display?.folders.join(" ／ ") || region.label + "／" + roleNames[selected.role]));
  panel.append(element("h3", "设计意图"), element("p", selected.intent));
  if (selected.library_id) {
    const tools=element("div",undefined,"pair");
    for (const [mode,title,key] of [["move","移动轴","W"],["rotate","旋转环","E"]]) {
      const control=button(title+" ("+key+")",()=>selectAssetTool(mode),assetTool===mode ? "primary" : "");
      control.setAttribute("aria-keyshortcuts",key);
      control.setAttribute("aria-pressed",String(assetTool===mode));
      tools.append(control);
    }
    const spaceLabel=element("label","手柄坐标系 ");
    const space=element("select");
    space.add(new Option("物体局部","local"));
    space.add(new Option("世界","world"));
    space.value=assetSpace;
    space.onchange=()=>{
      if (assetGesture || drag.start) {space.value=assetSpace;return;}
      assetSpace=space.value;
      try {localStorage.setItem("alct.assetSpace",assetSpace);} catch {}
      redrawAssetHandles();
    };
    spaceLabel.append(space);
    panel.append(tools,spaceLabel,element("small","Alt + 左键拖动手柄复制，Esc 取消。"),button("删除场景实例（Delete）",()=>removePlacedAsset(selected.id)));
  }
  const controls = element("div", undefined, "edit-row");
  const angles = typeof installAssetHandles==="function" ? ["yaw_deg","pitch_deg","roll_deg"] : ["yaw_deg"];
  const edits = ["X cm", "Y cm", "Z cm", ...["Yaw °","Pitch °","Roll °"].slice(0,angles.length)].map((caption, i) => {
    const label = element("label", caption);
    const input = element("input");
    input.type = "number"; input.step = "any"; input.required = true;
    input.value = i < 3 ? selected.location_cm[i] : selected[angles[i-3]] || 0;
    label.append(input); controls.append(label); return input;
  });
  panel.append(controls, button("应用结构变换", () => {
    if (state.busy || edits.some(input => !input.reportValidity())) return;
    const pose={...selected,location_cm:edits.slice(0,3).map(input=>Number(input.value))};
    angles.forEach((axis,i)=>pose[axis]=Number(edits[i+3].value));
    applyInstancePose(selected,pose);
  }));
  const source = selected.components.find(c => c.id === state.choice.component);
  const parts = new Map(state.review.parts.filter(p=>p.structure===selected.id).map(p=>[p.component,p]));
  const part = parts.get(state.choice.component);
  editNames(panel, region, selected, source);
  const canPack = selected.components.every(c=>!["asset","anchor"].includes(c.shape.kind)) ||
    (selected.components.length===1 && selected.components[0].shape.kind==="asset" &&
     selected.components[0].location_cm.every(v=>!v) &&
     !["yaw_deg","pitch_deg","roll_deg"].some(k=>selected.components[0][k]));
  if (canPack) {
    if (selected.components.every(c=>c.shape.kind!=="asset")) {
      panel.append(button("导出此结构 · GLB",()=>run(async()=>{
        const result = await request("/api/export-prop",{layout:state.layout,structure:selected.id});
        saveProp(result);
      })));
    }
    const label = element("label");
    const single = element("input");
    single.type="checkbox"; single.checked=!!selected.single_actor;
    single.disabled=!!Object.keys(selected.pivots_cm||{}).length || selected.components.some(c=>c.pbr);
    if (single.disabled) label.title="此结构的轴心或 PBR 材质依赖单 Actor 构建。";
    single.onchange=()=>run(async()=>{
      const next = structuredClone(state.layout);
      next.structures.find(row=>row.id===selected.id).single_actor=single.checked;
      await showLayout(next,null,true);
      status("已更新构建方式。预览构建时可核对 Actor 数量。");
    });
    label.append(single," 在 UE 中打包为单个 Actor");
    panel.append(label);
  }
  const detail = state.review.detail?.find(row=>row.id===selected.id);
  if (detail) {
    for (const note of detail.notes) panel.append(element("p",note));
    panel.append(button(detail.instance ? "AI 仅细化此实例" : "AI 仅细化此结构", () => run(async () => {
      const data = await authorInputs(true);
      const result = await job("/api/refine", {...data,structure:selected.id},progress=>{
        if (progress.message?.includes("模式")) $("mode-note").textContent=progress.message;
      });
      await showLayout(result.layout,result.review,true);
      state.attempts = [];
      clearDraftLink();
      status("已细化选中结构，整图纸面复查通过。请确认近景和装配关系。");
    })));
  }
  panel.append(element("h3", "组件 · " + selected.components.length));
  const entries = element("div", undefined, "stack");
  const groups = new Map();
  for (const component of selected.components) {
    const name = parts.get(component.id)?.outliner;
    const group = name ? name.folders[4] || "未分组" : component.part || "未分组";
    if (!groups.has(group)) groups.set(group,[]);
    const title = name?.label || component.label;
    const caption = title.startsWith(group+" · ") ? title.slice(group.length+3) : title;
    groups.get(group).push(button(caption + "  ·  " + component.shape.kind,
      () => choose(region.id, selected.id, component.id), "component-btn" +
      (state.choice.component === component.id ? " on" : "")));
  }
  for (const [group,items] of groups) {
    if (group!=="未分组" || groups.size>1) entries.append(element("strong",group+" · "+items.length));
    entries.append(...items);
  }
  panel.append(entries);
  if (part && source) {
    if (source.shape.kind === "asset") panel.append(element("p", "预览显示静态资产的尺寸代理。"));
    if (source.shape.kind !== "anchor") {
      const row = element("div", undefined, "color-controls");
      const label = element("label", "白盒颜色");
      const swatch = element("input");
      swatch.type = "color";
      swatch.value = source.color_hex || roleColors[selected.role];
      label.append(swatch);
      const changeColor = color => run(async () => {
        const next = structuredClone(state.layout);
        const component = next.structures.find(x => x.id === selected.id).components.find(x => x.id === source.id);
        if (color) {
          component.color_hex = color.toUpperCase();
          delete component.material_path;
        } else delete component.color_hex;
        await showLayout(next, null, true);
        status("组件配色已更新。构建时将写入 UE。");
      });
      row.append(label, button(source.material_path ? "改用颜色" : "应用颜色", () => changeColor(swatch.value)));
      if (source.color_hex) row.append(button("恢复默认", () => changeColor(null)));
      panel.append(row);
    }
    panel.append(element("h3", "ALCT 数学表达"), element("pre", part.formula, "code"),
      element("h3", "组件参数 · cm"), element("pre", JSON.stringify({
        object_id:part.alias, location_cm:source.location_cm, yaw_deg:source.yaw_deg || 0,
        pitch_deg:source.pitch_deg || 0, roll_deg:source.roll_deg || 0, shape:source.shape,
        color_hex:source.color_hex, material_path:source.material_path}, null, 2), "code"));
  }
}

function reviewLocation(issue) {
  const layout=state.layout, actual=issue.actual;
  const check=layout.quality_checks?.find(c=>c.id===issue.id);
  const [subject,part]=check?.subject?.split("/") || [];
  const structure=layout.structures.find(s=>s.id===(actual?.structure || subject || issue.id));
  const component=actual?.component || part;
  const point=actual?.point_cm || actual?.point || (["FLOATING_STRUCTURE","ENDPOINT","ROUTE_SUPPORT"].includes(issue.code) ? actual : null);
  const exact=Array.isArray(point) && point.every(Number.isFinite) ?
    (point.length===3 ? point : point.length===2 && Number.isFinite(check?.elevation_cm) ? [...point,check.elevation_cm] : null) : null;
  const link=layout.connections.find(l=>l.id===issue.id), route=layout.routes.find(r=>r.id===issue.id);
  const region=layout.regions.find(r=>r.id===issue.id);
  if (!(structure || exact || link || route || region)) return null;
  let points=[];
  if (structure) {
    points=state.viewport.bounds.filter(e=>e.part.structure===structure.id && (!component || e.part.component===component))
      .flatMap(e=>[e.min,e.max]);
  } else if (region) {
    const [x,y,X,Y]=region.bounds_cm; points=[[x,y,region.floor_z_cm],[X,Y,region.floor_z_cm+150]];
  } else if (link || route) {
    points=link?.points_cm || layout.connections.filter(l=>route.connections.some(id=>id.replace(/^-/,"")===l.id)).flatMap(l=>l.points_cm);
  }
  if (!points.length && !exact) return null;
  return {structure,component,exact,points,region,route,link};
}

function jumpToIssue(issue) {
  const target=reviewLocation(issue);
  if (!target) return;
  const {structure,component,exact,points,region,route,link}=target;
  const regionId=structure?.region || region?.id || link?.from;
  const building=state.layout.building_access?.find(b=>b.levels.some(l=>
    l.structures.includes(structure?.id) || l.regions.includes(regionId)));
  const level=building?.levels.findIndex(l=>l.structures.includes(structure?.id) || l.regions.includes(regionId));
  state.buildingFocus=building?.id || null;state.levelFocus=level>=0 ? String(level) : null;state.plan=false;
  clearBox();renderBuildingFocus();
  state.choice={region:structure?.region || region?.id || link?.from,structure:structure?.id,component};
  if (route || link) {state.route=route?.id || null;$("route-overlay").checked=true;}
  const spans=[0,1,2].map(i=>extent(points,p=>p[i]));
  const center=exact || spans.map(([a,b])=>(a+b)/2);
  const size=exact ? 420 : Math.max(220,Math.hypot(...spans.map(([a,b])=>b-a)));
  const cam=state.viewport.camera;
  state.view={...state.view,pivot:[...center],zoom:1,fitCm:1.55*size/Math.max(1,Math.min(cam.width,cam.height))};
  delete state.view.flyDistance;
  state.issueMarker={point:center,layout:state.layout};
  renderLeft();renderMap();
  status("已定位 · "+issue.message);
}

function renderReview() {
  const panel = $("review");
  const r = state.review;
  panel.replaceChildren();
  if (state.reviewPending) {
    panel.append(element("p",state.reviewError || "正在审查最新布局…"));
    if (state.reviewError) panel.append(button("重新审查",()=>{
      state.reviewError=null;
      refreshReviewTab();
      reviewEditedLayout();
    }));
    return;
  }
  const score = element("div", undefined, "score" + (r.passed ? "" : " bad"));
  const verdict = !r.passed ? "需要修改" :
    (r.city_plan?.mode === "review" && !r.design_review ? "纸面量化通过" : "可提交确认");
  score.append(element("strong", r.score + " / 100"),
    element("span", verdict, "pill"));
  panel.append(score);
  const list = element("div", undefined, "score-list");
  for (const [key, name] of Object.entries(groupNames)) {
    const row = element("div", undefined, "score-line");
    const progress = element("progress"); progress.value = r.scores[key]; progress.max = r.weights[key];
    row.append(element("span",name),progress,element("span",r.scores[key]+"/"+r.weights[key]));
    list.append(row);
  }
  panel.append(list);
  if (state.attempts.length) {
    panel.append(element("p", state.attempts.map(x => "第 " + x.attempt + " 轮 " +
      (x.score === undefined ? "格式待修正" : (x.score + " 分")) +
      (x.design_status === "needs_revision" ? "／设计返修" : "")).join(" · ")));
  }
  if (r.issues.length) {
    const issues = element("div", undefined, "issues");
    for (const issue of r.issues) {
      const location=reviewLocation(issue);
      const item=location ? button(issue.message+"　↗",()=>jumpToIssue(issue),"issue "+issue.severity)
        : element("div",issue.message,"issue "+issue.severity);
      if (location) item.title="定位到场景中的问题位置";
      item.append(element("small", issue.id + " · 实测 " + JSON.stringify(issue.actual) +
        " · 目标 " + JSON.stringify(issue.expected)));
      issues.append(item);
    }
    panel.append(issues);
  } else panel.append(element("p", "几何与尺度检查通过。"));
  if (r.city_plan) {
    const plan = r.city_plan;
    const modes = {review:"现状审查", create:"生成前规划", revise:"返修前规划"};
    panel.append(element("h3", "城市规划 · " + modes[plan.mode]));
    for (const [heading, rows] of [["保留条件", plan.preserve], ["待核实", plan.unknowns], ["UE 验证计划", plan.ue_checks]]) {
      if (!rows.length) continue;
      const card = element("details", undefined, "design-check");
      const list = element("ul", undefined, "playtest-list");
      rows.forEach(row => list.append(element("li", row)));
      card.append(element("summary", heading), list);
      panel.append(card);
    }
    const basis = {brief:"需求", reference:"参考", draft:"草案", inference:"推断"};
    for (const row of plan.decisions) {
      const card = element("details", undefined, "design-check");
      card.open = row.priority === "P0";
      card.append(element("summary", row.priority + " · " + row.id),
        element("p", basis[row.basis] + " · " + row.evidence), element("p", row.change), element("p", row.check));
      if (row.refs.length) card.append(element("small", row.refs.join(" · ")));
      panel.append(card);
    }
  }
  if (r.design_review) {
    const audit = r.design_review;
    const states = {passed: "通过", needs_revision: "需要修改", pending: "未完成"};
    panel.append(element("h3", "AI 设计自查 · " + states[audit.status]));
    if (audit.reason) panel.append(element("p", audit.reason, "warning"));
    for (const row of audit.checks) {
      const card = element("details", undefined, "design-check");
      card.open = row.status === "revise";
      card.append(element("summary", designNames[row.criterion] + (row.status === "revise" ? " · 返修" : " · 通过")),
        element("p", row.evidence));
      if (row.refs.length) card.append(element("p", row.refs.join(" · ")));
      if (row.fix) card.append(element("p", row.fix, "warning"));
      panel.append(card);
    }
    if (audit.playtest.length) {
      panel.append(element("h3", "UE 试玩任务"));
      const steps = element("ol", undefined, "playtest-list");
      audit.playtest.forEach(task => steps.append(element("li", task)));
      panel.append(steps);
    }
  }
  panel.append(element("h3", "引擎通行 · 未验证"), element("p", r.runtime["说明"]));
}

function selectRoute(id) {
  state.route = id;
  if (id) $("route-overlay").checked = true;
  render();
}

function render() {
  if (!state.layout) return;
  $("layout-title").textContent = state.layout.title;
  $("layout-intent").textContent = state.layout.intent;
  const list = $("routes"); list.replaceChildren();
  for (const route of state.layout.routes) {
    const estimated = state.review.routes.find(r => r.id === route.id);
    const item = button("", () => {
      selectRoute(state.route === route.id ? null : route.id);
    }, "route" + (state.route === route.id ? " on" : ""));
    const text = element("span");
    text.append(element("strong", route.label), element("small", route.intent));
    const time = element("span", undefined, "time");
    time.append(element("strong", estimated.seconds.toFixed(1) + " s"), element("small", estimated.distance_m + " m"));
    item.append(text,time); list.append(item);
  }
  refreshReviewTab();
  updatePanelVisibility();
  renderLeft(); renderMap(); renderInspect(); refreshActions();
}

function updatePanelVisibility() {
  $("inspect-tab").classList.toggle("on", state.tab === "inspect");
  $("review-tab").classList.toggle("on", state.tab === "review");
  $("inspect").hidden = state.tab !== "inspect";
  $("review").hidden = state.tab !== "review";

}

const drag = {start:null, pending:false};
const boxMode = () => $("box-mode").getAttribute("aria-pressed") === "true";
function clearBox() {
  state.box = null;
  $("box-outline").hidden = true;
  $("box-tools").hidden = !boxMode();
  $("box-summary").textContent = "拖框后自动复制定位文本。Esc 退出框选。";
  $("box-copy").disabled = true;
}
function setBoxMode(on) {
  $("box-mode").setAttribute("aria-pressed", String(on));
  $("map").closest(".map-frame").classList.toggle("selecting",on);
  $("box-tools").hidden = !on && !state.box;
  if (!state.box) clearBox();
  cancelMapDrag();
  $("box-outline").hidden = true;
}
$("box-mode").onclick = () => setBoxMode(!boxMode());
$("box-clear").onclick = () => {clearBox();renderMap();};
document.addEventListener("keydown",event=>{
  if (event.key === "Escape" && boxMode() && !document.querySelector("dialog[open]")) setBoxMode(false);
});
const coord = p => p.map(n => Number(n.toFixed(2))).join(", ");
function finishBox(start,end) {
  if (state.reviewPending) {
    status(state.reviewError || "布局正在审查，完成后可以框选并复制最新版本的坐标。",true);
    return;
  }
  const building = state.layout.building_access?.find(b=>b.id === state.buildingFocus);
  const level = building && state.levelFocus !== null ? building.levels[Number(state.levelFocus)] : null;
  const floorZ = state.layout.regions.find(r=>level?.regions.includes(r.id))?.floor_z_cm ?? 0;
  const {parts, footprint, direction,onFloor} = state.viewport.selectRect(start,end,floorZ);
  const origin = state.levelOrigin;
  const lines = [
    "ALCT Paper Layout 框选定位（UE 世界坐标 XYZ，厘米）",
    "工程 " + $("project").textContent + " | 布局 " + state.layout.title + " | layout_id " + state.layout.id,
    "layout_sha256 " + state.review.source_sha256,
    ...(origin ? ["构建源 " + origin.map + " | revision " + origin.revision] : []),
    ...(building ? ["建筑 " + building.id + (level ? " | 楼层 " + level.label : "")] : []),
    (onFloor ? "地板参考面 Z="+floorZ : "穿过观察中心的视图平面") + " | 世界坐标四角 " + footprint.map(p=>"("+coord(p)+")").join(" "),
    (state.viewport.camera.plan ? "正交" : "透视") + " | 相机位置 " + coord(state.viewport.camera.position),
    "投影方向 " + direction.map(n=>Number(n.toFixed(8))).join(", ") + " | 选择范围含当前显示层内前后重叠构件",
  ];
  const regions = new Set(parts.map(({part})=>part.region));
  const regionText = state.layout.regions.filter(r=>regions.has(r.id)).map(r=>r.id+" ("+r.label+")");
  if (parts.length) {
    const corners = parts.flatMap(p=>p.corners);
    const spans = [0,1,2].map(i=>extent(corners,p=>p[i]));
    lines.push("构件世界包围盒 min ("+coord(spans.map(s=>s[0]))+") max ("+coord(spans.map(s=>s[1]))+")",
      "区域 " + regionText.join(", "), "region_id\tstructure_id/component_id\tworld_xyz_cm");
    for (const {part} of parts) lines.push(part.region+"\t"+part.structure+"/"+part.component+"\t"+coord(part.position));
  } else lines.push("未命中构件，可用参考面四角定位空地。");
  state.box = {footprint, aliases:new Set(parts.map(({part})=>part.alias)), text:lines.join("\n")};
  $("box-tools").hidden = false;
  $("box-summary").textContent = "框选 " + parts.length + " 个构件 · " + regions.size + " 个区域";
  $("box-copy").disabled = false;
  copyBox();
  scheduleMap();
}
async function copyBox() {
  const selection = state.box;
  if (!selection) return;
  try {
    await navigator.clipboard.writeText(selection.text);
    if (selection === state.box) status("定位文本已复制，可直接粘贴到 CLI。");
  } catch {
    if (selection !== state.box) return;
    $("copy-text").value = selection.text;
    if (!$("copy-dialog").open) $("copy-dialog").showModal();
    $("copy-text").focus(); $("copy-text").select();
  }
}
$("box-copy").onclick = copyBox;
function canvasPoint(event) {
  const b = $("map").getBoundingClientRect();
  return [Math.max(0,Math.min(b.width,event.clientX-b.left)),Math.max(0,Math.min(b.height,event.clientY-b.top))];
}
function scheduleMap() {
  if (drag.pending) return;
  drag.pending=true;
  requestAnimationFrame(now=>{
    drag.pending=false;
    const flying=Boolean(drag.start?.fly && flyKeys.size);
    if (flying) flyStep(now);
    renderMap();
    if (flying) scheduleMap();
  });
}
const mapFrame=$("map").closest(".map-frame");
const flyKeys=new Set(), movementCodes=["KeyW","KeyA","KeyS","KeyD","KeyQ","KeyE"];
let lastFlyTime=0, flySpeed=1;
function updateFlyPivot(start) {
  const eye=eyeAxis(state.view.yaw,state.view.pitch);
  state.view.pivot=start.position.map((n,i)=>n-eye[i]*start.cam.distance);
}
function flyStep(now) {
  const start=drag.start;
  if (!start?.fly || !flyKeys.size) return;
  const seconds=Math.min(.1,Math.max(0,(now-lastFlyTime)/1000));
  lastFlyTime=now;
  const direction=flightDirection(flyKeys,state.view.yaw,state.view.pitch);
  const step=Math.max(375,Math.min(6000,start.cam.cm*180))*flySpeed*seconds;
  start.position=start.position.map((n,i)=>n+step*direction[i]);
  updateFlyPivot(start);
}
function turnHead(dx,dy) {
  state.view.yaw-=dx*.004;
  state.view.pitch=Math.max(-1.55,Math.min(1.55,state.view.pitch+dy*.004));
  updateFlyPivot(drag.start);
  scheduleMap();
}
document.addEventListener("mousemove",event=>{
  if (drag.start?.fly && document.pointerLockElement===$("map")) turnHead(event.movementX,event.movementY);
});
document.addEventListener("pointerlockchange",()=>{
  if (document.pointerLockElement===$("map")) {
    if (drag.start?.fly) drag.start.locked=true;
    else document.exitPointerLock();
  } else if (drag.start?.locked) cancelMapDrag();
});
mapFrame.addEventListener("contextmenu",event=>{
  if (event.target===$("map") || $("map-labels").contains(event.target)) event.preventDefault();
});
mapFrame.addEventListener("pointerdown", event => {
  if (typeof assetGesture!=="undefined" && assetGesture) return;
  const overLabel=event.button===2 && $("map-labels").contains(event.target);
  if (event.target!==$("map") && !overLabel) return;
  if (![0,1,2].includes(event.button) || drag.start || !state.layout || !state.viewport.camera) return;
  const cam=state.viewport.camera;
  event.preventDefault();
  $("map").focus({preventScroll:true});
  drag.start={x:event.clientX,y:event.clientY,cam,pivot:cam.target,yaw:state.view.yaw,pitch:state.view.pitch,
    orbit:!cam.plan && event.button===1 && event.altKey,fly:!cam.plan && event.button===2,
    button:event.button,pointerId:event.pointerId,moved:false,
    selectOnly:event.button===0 && state.layout.structures.some(s=>s.id===state.choice.structure && s.library_id)};
  if (event.button===0 && boxMode()) drag.start.corner = canvasPoint(event);
  $("map").setPointerCapture(event.pointerId);
  if (drag.start.fly) {
    drag.start.position=[...cam.position];
    state.view.flyDistance=cam.distance;
    if (event.isTrusted) $("map").requestPointerLock?.()?.catch?.(()=>{});
  }
});
$("map").addEventListener("pointermove", event => {
  const start=drag.start;
  if (!start || start.pointerId!==event.pointerId) return;
  if(start.fly) {
    if(document.pointerLockElement!==$("map")) turnHead(event.clientX-start.x,event.clientY-start.y);
    start.x=event.clientX;start.y=event.clientY;
    return;
  }
  const dx=event.clientX-start.x,dy=event.clientY-start.y;
  if (!start.moved && Math.hypot(dx,dy)<4) return;
  start.moved=true;
  if (start.corner) {
    const p = canvasPoint(event), a = start.corner, outline = $("box-outline");
    outline.hidden = false;
    Object.assign(outline.style,{left:Math.min(a[0],p[0])+"px",top:Math.min(a[1],p[1])+"px",
      width:Math.abs(p[0]-a[0])+"px",height:Math.abs(p[1]-a[1])+"px"});
    return;
  }
  if (start.selectOnly) return;
  $("map").classList.add("grabbed");
  if (start.orbit) {
    state.view.pivot=start.pivot;
    state.view.yaw=start.yaw-dx*.008;
    state.view.pitch=Math.max(-1.55,Math.min(1.55,start.pitch+dy*.008));
  } else {
    state.view.pivot=start.pivot.map((n,i)=>n+start.cam.cm*(-dx*start.cam.right[i]+dy*start.cam.up[i]));
  }
  scheduleMap();
});
$("map").addEventListener("pointerup", event => {
  const start=drag.start;
  if (!start || start.pointerId!==event.pointerId) return;
  if (start.fly) {cancelMapDrag();return;}
  drag.start=null;
  $("map").classList.remove("grabbed");
  if (start?.corner) {
    $("box-outline").hidden = true;
    const end = canvasPoint(event);
    if (Math.abs(end[0]-start.corner[0])>=2 && Math.abs(end[1]-start.corner[1])>=2) finishBox(start.corner,end);
    return;
  }
  if (!start || start.moved || start.button!==0) return;
  const bounds = $("map").getBoundingClientRect();
  const part=state.viewport.pick([event.clientX-bounds.left,event.clientY-bounds.top]);
  if (part) choose(part.region,part.structure,part.component);
});
function cancelMapDrag() {
  $("box-outline").hidden = true;
  drag.start=null;$("map").classList.remove("grabbed");
  flyKeys.clear();
  lastFlyTime=0;
  if(document.pointerLockElement===$("map")) document.exitPointerLock();
}
$("map").addEventListener("pointercancel",cancelMapDrag);
$("map").addEventListener("lostpointercapture",()=>{
  if (!drag.start?.fly || document.pointerLockElement!==$("map")) cancelMapDrag();
});
window.addEventListener("mouseup",event=>{if(event.button===2 && drag.start?.fly) cancelMapDrag();});
window.addEventListener("blur",cancelMapDrag);
document.addEventListener("visibilitychange",()=>{if(document.hidden) cancelMapDrag();});
window.addEventListener("keyup",event=>{flyKeys.delete(event.code);});
function zoom(factor) {
  const previous=state.view.zoom;
  state.view.zoom=Math.max(.08,Math.min(100,state.view.zoom*factor));
  if(state.view.flyDistance && !drag.start?.fly) state.view.flyDistance*=previous/state.view.zoom;
  scheduleMap();
}
mapFrame.addEventListener("wheel", event => {
  if (!state.layout || !event.deltaY) return;
  if (drag.start?.fly) {
    event.preventDefault();
    flySpeed=wheelFlightSpeed(flySpeed,event.deltaY,event.deltaMode);
    scheduleMap();
  } else if (event.target===$("map")) {
    event.preventDefault();
    zoom(event.deltaY>0?.9:1.1);
  }
},{passive:false});
$("map").addEventListener("keydown",event=>{
  if (!state.layout) return;
  if (drag.start?.fly) {
    if (event.code==="Escape") {cancelMapDrag();return;}
    if (movementCodes.includes(event.code)) {
      event.preventDefault();
      if (!flyKeys.size) lastFlyTime=performance.now();
      flyKeys.add(event.code);
      scheduleMap();
    }
    return;
  }
  if (!event.ctrlKey && !event.metaKey && event.key.toLowerCase()==="z") {
    const parts=state.viewport.visible.filter(p=>state.box ? state.box.aliases.has(p.alias) :
      p.structure===state.choice.structure && (!state.choice.component || p.component===state.choice.component));
    if (!parts.length) {state.view=defaultView();scheduleMap();return;}
    const corners=parts.flatMap(p=>boundsPoints(p.bounds).map(v=>worldPoint(p,v)));
    const spans=[0,1,2].map(i=>extent(corners,p=>p[i])), cam=state.viewport.camera;
    state.view.pivot=spans.map(([a,b])=>(a+b)/2);
    state.view.fitCm=Math.max(.2,1.3*Math.hypot(...spans.map(([a,b])=>b-a))/Math.min(cam.width,cam.height));
    delete state.view.flyDistance;
    state.view.zoom=1;scheduleMap();return;
  }
  if (!["ArrowLeft","ArrowRight","ArrowUp","ArrowDown"].includes(event.key)) return;
  event.preventDefault();
  const offset={ArrowLeft:[-16,0],ArrowRight:[16,0],ArrowUp:[0,-16],ArrowDown:[0,16]}[event.key];
  const cam=state.viewport.camera;
  state.view.pivot=cam.target.map((n,i)=>n+cam.cm*(-offset[0]*cam.right[i]+offset[1]*cam.up[i]));
  scheduleMap();
});
new ResizeObserver(scheduleMap).observe($("map"));
$("zoom-in").onclick=()=>zoom(1.25);
$("zoom-out").onclick=()=>zoom(.8);
$("zoom").onclick=()=>{state.view=defaultView();renderMap();};
$("shell").onchange = renderMap;
$("lines").onchange = renderMap;
$("route-overlay").onchange = renderMap;
$("inspect-tab").onclick = () => { state.tab = "inspect"; render(); };
$("review-tab").onclick = () => { state.tab = "review"; render(); };

function clearDraftLink() {
  const url = new URL(location.href);
  if (!url.searchParams.has("draft")) return;
  url.searchParams.delete("draft");
  history.replaceState(null, "", url);
}

async function openSavedDraft(id,keepView=false) {
  const {layout} = await request("/api/drafts/" + encodeURIComponent(id));
  if (keepView && state.savedRef===state.layout && JSON.stringify(state.layout)===JSON.stringify(layout)) return;
  state.attempts = [];
  await showLayout(layout,null,keepView && state.layout?.id===id);
  state.savedRef = layout;
  history.replaceState(null, "", "/?draft=" + encodeURIComponent(id));
  status("已打开草案 · " + layout.title);
}

// Native file notifications arrive during builds and drag gestures as well as while idle.
let pendingDisplay = null, liveTimer = null;
function applyDisplay(confirmed=false) {
  clearTimeout(liveTimer);
  if (!pendingDisplay) return;
  if (state.busy || !state.layout || drag.start || (typeof assetGesture!=="undefined" && assetGesture) || document.querySelector("dialog[open]")) {
    liveTimer=setTimeout(()=>applyDisplay(confirmed),350);
    return;
  }
  const {kind,draft}=pendingDisplay;
  const followed=new URLSearchParams(location.search).get("draft");
  if (kind==="changed" && followed!==draft) {pendingDisplay=null;return;}
  if (!confirmed && state.savedRef!==state.layout && state.layout!==state.demoRef) {
    $("live-update").hidden=false;
    $("live-update").textContent="载入外部更新 · "+draft;
    status("当前有未保存的布局。如需保留，可先导出 JSON。");
    return;
  }
  pendingDisplay=null;
  $("live-update").hidden=true;
  run(async ()=>{
    await openSavedDraft(draft,true);
    status("已同步 CLI 草案 · "+state.layout.title);
  });
}
$("live-update").onclick=()=>applyDisplay(true);
window.chrome?.webview?.addEventListener("message",event=>{
  const msg=event.data;
  if (!["changed","show"].includes(msg?.kind) || !/^[a-z][a-z0-9_]{0,23}$/.test(msg.draft)) return;
  if (msg.kind==="changed" && (pendingDisplay?.kind==="show" ||
      new URLSearchParams(location.search).get("draft")!==msg.draft)) return;
  pendingDisplay=msg;
  clearTimeout(liveTimer);
  liveTimer=setTimeout(()=>applyDisplay(),180);
});

$("open-draft").onclick = () => run(async () => {
  const {drafts} = await request("/api/drafts");
  const select = $("draft-select");
  const names = new Intl.DateTimeFormat(undefined, {dateStyle:"short", timeStyle:"short"});
  select.replaceChildren(...drafts.map(draft => {
    const option = element("option", draft.title + " · " + names.format(draft.modified * 1000));
    option.value = draft.id;
    return option;
  }));
  const note = $("draft-status");
  note.hidden = drafts.length > 0;
  note.textContent = drafts.length ? "" : "此工程还没有已保存的草案。";
  $("draft-dialog").showModal();
});
$("load-draft").onclick = () => run(async () => {
  const id = $("draft-select").value;
  if (!id) return;
  $("draft-dialog").close();
  await openSavedDraft(id);
});

$("demo").onclick = () => run(async () => {
  state.attempts = []; await showLayout(structuredClone(state.example)); clearDraftLink(); status("已载入示例。");
});
function updateLevelHint() {
  $("level-hint").textContent = $("level-source").value
    ? "恢复此关卡构建时保存的可编辑 Paper Layout。"
    : "使用 UE 后台读取磁盘关卡，查看并导出已加载 Actor 的变换、边界及网格引用。";
}

function updateLevelSources() {
  const row = state.levels.find(row => row.map === $("level-select").value);
  const sources = $("level-source");
  sources.replaceChildren();
  if (row) {
    for (const id of row.documents) sources.add(new Option("Paper Layout · " + id, id));
    sources.add(new Option("当前关卡 · Actor 快照", ""));
  }
  $("load-level").disabled = !row;
  updateLevelHint();
}

function filterLevels() {
  const query = $("level-search").value.trim().toLowerCase();
  const select = $("level-select");
  select.replaceChildren();
  for (const row of state.levels.filter(row => row.map.toLowerCase().includes(query))) {
    select.add(new Option(row.map, row.map));
  }
  updateLevelSources();
}

$("level-source").onchange = updateLevelHint;
$("level-search").oninput = filterLevels;
$("level-select").onchange = updateLevelSources;
$("open-level").onclick = () => run(async () => {
  const {levels} = await request("/api/levels", {});
  state.levels = levels.sort((a,b) => Number(!!b.documents.length) - Number(!!a.documents.length) || a.map.localeCompare(b.map));
  $("level-search").value = "";
  filterLevels();
  $("level-dialog").showModal();
});
$("load-level").onclick = () => run(async () => {
  const map = $("level-select").value;
  const document = $("level-source").value || null;
  $("level-dialog").close();
  const data = await job("/api/levels/read", {map, document});
  if (data.snapshot) { showSnapshot(data.snapshot); return; }
  await showLayout(data.layout);
  state.levelOrigin = {map,revision:data.revision};
  state.attempts = [];
  clearDraftLink();
  status("已打开构建源 · " + map + " · 修订 " + data.revision +
    (data.changed || data.manual_edits ? "。含独立的 UE 修改，查看实际 Actor 请选择「当前关卡 · Actor 快照」。" : ""));
});

function showSnapshot(snapshot) {
  if (typeof snapshot.map !== "string" || !Array.isArray(snapshot.actors) ||
      !snapshot.actors.every(a => a && typeof a.name === "string" && typeof a.class === "string")) {
    throw new Error("Actor 快照格式错误。");
  }
  state.actorSnapshot = snapshot;
  modeNotice();
  $("snapshot-info").textContent = snapshot.map + " · 已加载 " + snapshot.actors.length + " 个 Actor";
  $("snapshot-filter").value = "";
  filterActors();
  $("snapshot-dialog").showModal();
  status("已打开 Actor 快照 · " + snapshot.map);
}
function filterActors() {
  const query = $("snapshot-filter").value.trim().toLowerCase();
  const select = $("snapshot-actor");
  select.replaceChildren();
  state.actorSnapshot.actors.forEach((actor,i) => {
    const label = actor.name + " · " + actor.class;
    if (label.toLowerCase().includes(query)) select.add(new Option(label, String(i)));
  });
  showActor();
}
function showActor() {
  const index = $("snapshot-actor").value;
  $("snapshot-detail").textContent = index === "" ? "没有匹配的 Actor。" :
    JSON.stringify(state.actorSnapshot.actors[Number(index)], null, 2);
}
$("snapshot-filter").oninput = filterActors;
$("snapshot-actor").onchange = showActor;
$("snapshot-download").onclick = () => downloadJson(state.actorSnapshot, state.actorSnapshot.map.split("/").pop() + ".actors.json");
$("open-json").onclick = () => $("json-file").click();
async function importJson(file) {
  if (!file) return;
  const data = JSON.parse(await file.text());
  if (data.format === "alct.level-actors.v1") { showSnapshot(data); return; }
  state.attempts = []; await showLayout(data);
  clearDraftLink();
  status("已导入并审查 " + file.name);
}
$("json-file").onchange = event => {
  const file = event.target.files[0]; event.target.value = "";
  run(() => importJson(file));
};
$("reference").onchange = event => run(async () => {
  const file = event.target.files[0];
  if (!file) return;
  state.file = file;
  $("file-label").textContent = file.name;
  if (file.name.toLowerCase().endsWith(".json")) {
    const data = JSON.parse(await file.text());
    if (data.schema_version === "1.0" && data.structures && data.routes) {
      await importJson(file); state.file = null;
    } else {
      status("已添加结构化参考。生成时会读取其中的区域和连接。");
    }
  }
});
function downloadJson(data, filename) {
  const blob = new Blob([JSON.stringify(data, null, 2)+"\n"], {type:"application/json"});
  const url = URL.createObjectURL(blob); const a = element("a");
  a.href = url; a.download = filename; a.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
}
$("download").onclick = () => downloadJson(state.layout, state.layout.id + ".paper.json");
$("save").onclick = () => run(async () => {
  const saved = await request("/api/save", {layout:state.layout});
  state.savedRef=state.layout;
  history.replaceState(null, "", saved.url);
  status("草案已保存 · " + state.layout.title);
});

async function authorInputs(revision) {
  let brief = $("brief").value;
  let attachment = null;
  if (state.file) {
    const file = state.file;
    if (/\.(txt|md|json)$/i.test(file.name)) brief += "\n" + await file.text();
    else {
      if (file.size > 10 * 1024 * 1024) throw new Error("参考文件应小于 10 MB。");
      const format = file.type || (/\.pdf$/i.test(file.name) ? "application/pdf" :
        /\.png$/i.test(file.name) ? "image/png" : /\.webp$/i.test(file.name) ? "image/webp" : "image/jpeg");
      attachment = await new Promise((resolve,reject) => {
        const reader = new FileReader();
        reader.onerror = reject;
        reader.onload = () => resolve({kind:format,data:String(reader.result).split(",")[1]});
        reader.readAsDataURL(file);
      });
    }
  }
  return {brief, attachment, metrics:state.metrics || (revision ? state.layout?.metrics : null),
    task_profile:$("task-profile").value, detail_level:$("detail-level").value,
    scene_style:$("scene-style").value,
    style_context:revision ? null : sceneContext(),
    current:revision ? state.layout : null};
}

function sceneContext() {
  const snapshot = state.actorSnapshot;
  if (snapshot) {
    const actors = snapshot.actors.filter(a=>a.materials?.length || a.static_meshes?.length).slice(0,24)
      .map(({name,materials,static_meshes})=>({name,materials,static_meshes}));
    return {format:snapshot.format,map:snapshot.map,actors};
  }
  if (!state.layout || state.layout===state.demoRef) return null;
  const {title,intent,design_choice,structures} = state.layout;
  return {title,intent,design_choice,structures:structures.map(({label,role,intent,components})=>({
    label,role,intent,components:components.map(({material_path,pbr})=>({material_path,pbr}))
  }))};
}

function saveProp(result) {
  const bytes=Uint8Array.from(atob(result.zip),c=>c.charCodeAt(0));
  const url=URL.createObjectURL(new Blob([bytes],{type:"application/zip"}));
  const a=element("a");
  a.href=url; a.download=result.filename; a.click();
  setTimeout(()=>URL.revokeObjectURL(url),2000);
  $("mode-note").textContent=result.notice;
  const stats=result.stats;
  status("已导出 "+result.filename+" · UE 计划 1 个 Actor，"+stats.mesh_components+" 个组件，"+
          stats.material_sections+" 个材质分区。");
}
$("design-prop").onclick=()=>run(async()=>{
  const data=await authorInputs(false);
  const result=await job("/api/design-prop",data,progress=>{
    if (progress.message) $("mode-note").textContent=progress.message;
  });
  saveProp(result);
});
function modeNotice() {
  const style = $("scene-style").value;
  const stored = state.actorSnapshot ? null : state.layout?.design_choice;
  const pbr = style==="pbr" || (style==="auto" && stored?.style==="pbr");
  $("mode-note").textContent = pbr ?
    "场景为写实 PBR，将使用精制资产模式。重复摆放优先复用网格。" +
      (stored?.style==="pbr" ? stored.reason+" 重点部位为"+stored.focus : "") :
    state.actorSnapshot ? "新生成将参考已打开的关卡快照 "+state.actorSnapshot.map+"。资产名称不能单独证明风格。" :
    (state.review?.mode_notice ? "上次评估 · "+state.review.mode_notice : "生成前先评估风格。可附上当前场景截图。");
}
$("scene-style").onchange = modeNotice;
$("detail-level").onchange = modeNotice;

async function authorLayout(revision) {
  const generated = await job("/api/author", await authorInputs(revision), progress=>{
    if (progress.message?.includes("模式")) $("mode-note").textContent=progress.message;
  });
  state.attempts = generated.attempts;
  state.tab = "review";
  await showLayout(generated.layout, generated.review);
  clearDraftLink();
  status(generated.review.passed ? "布局已通过纸面量化检查和 AI 设计自查。" : "仍有审查项待处理。可查看问题并继续修改。");
}
$("author").onclick = () => run(() => authorLayout(false));
$("revise").onclick = () => run(() => authorLayout(true));
$("task-profile").onchange = refreshActions;
$("city-plan").onclick = () => run(async () => {
  const {city_plan} = await job("/api/city-plan", await authorInputs(true));
  state.review = {...state.review, city_plan};
  state.tab = "review";
  render();
  status("城市规划审查已保存，可查看道路、入口和待验证项。");
});

function renderMetrics(metrics) {
  const panel = $("metric-fields"); panel.replaceChildren();
  for (const [key,labelText] of Object.entries(metricLabels)) {
    const label = element("label", labelText, key === "source" ? "wide" : "");
    const input = element("input");
    input.id = "metric-" + key;
    input.type = key === "source" ? "text" : "number";
    input.step = "any";
    input.required = !key.endsWith("margin_cm");
    input.value = metrics?.[key] ?? "";
    label.append(input); panel.append(label);
  }
}
$("open-metrics").onclick = () => { renderMetrics(state.metrics); $("metrics-dialog").showModal(); };
$("probe").onclick = () => run(async () => {
  const data = await job("/api/metrics", {pawn_path:$("pawn").value});
  const speed = state.metrics?.speed_cm_s;
  if (speed) {
    data.source += "；估时沿用 " + state.metrics.source;
    data.speed_cm_s = speed;
  }
  renderMetrics(data); status("已读取角色默认数据。");
});
$("apply-metrics").onclick = () => run(async () => {
  const fields = Object.keys(metricLabels).map(key => [key, $("metric-"+key)]);
  if (fields.some(([,input]) => !input.reportValidity())) return;
  const metrics = Object.fromEntries(fields.filter(([,input]) => input.value !== "")
    .map(([key,input]) => [key, key === "source" ? input.value : Number(input.value)]));
  await showLayout({...state.layout, metrics}, null, true);
  state.metrics = metrics;
  $("metrics-dialog").close(); status("尺度已更新。");
});

function targetMode() {
  const mode = $("target-mode").value;
  $("target").readOnly = mode === "shared";
  $("target").value = mode === "shared" ? state.shared :
    mode === "replace" ? "" : "/Game/Levels/Testing/ALCT/Paper_" + state.layout.id;
  $("target").placeholder = mode === "replace" ? "输入要覆盖的 Level 包路径" : "";
  $("target-confirm-text").textContent = mode === "replace" ? "确认用当前草案替换整个目标 Level" : "确认布局与目标 Level";
  $("build").textContent = mode === "replace" ? "确认覆盖" : "确认并构建";
  invalidateApproval();
}

function showBuildProgress({kind, title, message, step, steps}) {
  const panel = $("build-progress"), bar = $("build-bar");
  panel.hidden = false;
  panel.dataset.status = kind;
  $("build-stage").textContent = title;
  if ($("build-status").textContent !== message) $("build-status").textContent = message;
  if (steps) {
    bar.max = steps;
    bar.value = kind === "done" ? steps : step - 1;
    bar.setAttribute("aria-valuetext", title);
  } else {
    bar.removeAttribute("value");
    bar.removeAttribute("aria-valuetext");
  }
  bar.hidden = !steps && kind !== "running";
}

function showBuildResult(data, steps) {
  const batches = data.verification.write_batches;
  showBuildProgress({kind:"done", title:data.replacement ? "覆盖完成" : "构建完成", steps, message:
    "已保存并重新载入校验 · " + data.map + "\n修订 " + data.revision + " · 已核对 " +
    data.verification.actor_count + " 个 Actor" + (batches?.length ? " · 写入 " + batches.length + " 批" : "") +
    (data.replacement?.backup_package ? "\n原关卡备份 " + data.replacement.backup_package : "") +
    "\n角色通行仍需在 UE 中试玩。"});
}

$("open-build").onclick = () => {
  targetMode();
  $("build-dialog").showModal();
};
$("target-mode").onchange = targetMode;
$("target").oninput = invalidateApproval;
$("target-confirm").onchange = refreshActions;
$("build-dialog").addEventListener("cancel", event => { if (state.building) event.preventDefault(); });
$("preview").onclick = () => run(async () => {
  invalidateApproval();
  const map = $("target").value.trim(), mode = $("target-mode").value;
  let data;
  try {
    data = await request("/api/preview", {layout:state.layout,map,mode});
  } catch (error) {
    $("build-elapsed").textContent = "";
    showBuildProgress({kind:"failed", title:"预览失败", message:error.message});
    throw error;
  }
  const terrain = data.terrain_edits;
  state.approval = terrain?.overlap_vertices || terrain?.stale_manual_snapshot ? null : data.approval;
  const changes = data.changes;
  const manual = data.manual_edits;
  const batch = data.performance;
  const replacement = data.replacement;
  $("build-preview").textContent = map + "\n修订 " + data.revision + " · 审查 " + (data.score==null ? "未计算" : data.score+" 分") +
    (replacement ? "\n将替换整个 Level，包含原有 Actor 和地形。仅存在于目标关卡中的手工改动会留在备份中。" :
      "\n新增 " + changes.create + " · 重建 " + changes.rebuild + " · 移动 " + changes.update + " · 删除 " + changes.remove) +
    (data.write_batches?.length ? "\n预计施工 " + data.write_batches.length + " 批" : "") +
    (batch ? "\n合批后预计 " + batch.ue_actors + " 个 Actor，源构件仍可编辑。" :
      replacement ? "\n预计生成 " + changes.create + " 个 Actor。" : "") +
    (batch?.packed?.length ? "\n单 Actor 资产 " + batch.packed.length + " 件，待创建或复用 " +
      batch.unique_packed_meshes + " 份网格，另计已入库引用。" +
      batch.packed.slice(0,6).map(row=>"\n" + row.id + " · " + row.source_actors + " → 1 Actor · " +
        row.mesh_components + " 个组件" + (row.material_sections ?
          " · " + row.material_sections + " 个材质分区 · " + row.triangles + " 个三角形" : "")).join("") +
      (batch.packed.length>6 ? "\n其余 " + (batch.packed.length-6) + " 件已计入总数。" : "") : "") +
    (batch?.actor_groups?.length ? "\n指定分组 " +
      batch.actor_groups.map(row => row.id + " " + row.source_actors + " → " + row.ue_actors).join(" · ") : "") +
    (manual ? "\n保留场景手工改动 · 移动 " + manual.moved + " · 已删除 " + manual.deleted +
      " · 手工副本 " + manual.duplicates + " · 受保护 Actor " + manual.external_preserved : "") +
    (terrain ? `\n地形更新 ${terrain.changed_samples} 个采样 · 保留 ${terrain.manual_vertices} 个手工采样` : "") +
    (terrain?.overlap_vertices ? `\n其中 ${terrain.overlap_vertices} 个采样与手工雕刻重叠。请调整修改范围后再构建。` : "") +
    (terrain?.stale_manual_snapshot ? "\n关卡中的手工地形和草案快照不同。请先重新读取该关卡。" : "") +
    (replacement ? "\n当前施工草案 " + replacement.previous_layouts.join("、") +
      "\n备份目录 " + replacement.backup_directory : "") +
    (mode === "existing" || mode === "replace" ? "\n请在 UE 中保存目标关卡并切换到其他关卡。" : "");
  $("build-preview").hidden = false; $("target-confirm-wrap").hidden = !state.approval;
  $("target-confirm").checked = false;
  status(state.approval ? "已预览。确认目标后可构建。" : "已预览。请处理地形预览中的提示。", !state.approval);
});
$("build").onclick = () => run(async () => {
  if (!state.approval || !$("target-confirm").checked) return;
  const input = {layout:state.layout, map:$("target").value.trim(), mode:$("target-mode").value,
    approval:state.approval};
  const started = performance.now();
  let latest = {};
  const updateElapsed = () => {
    const seconds = Math.floor((performance.now() - started) / 1000);
    $("build-elapsed").textContent = "已用时 " + Math.floor(seconds/60) + ":" + String(seconds%60).padStart(2,"0");
  };
  state.building = true;
  refreshActions();
  showBuildProgress({kind:"running", title:"正在构建", message:"正在提交到 UE。"});
  updateElapsed();
  $("build-status").focus();
  const clock = setInterval(updateElapsed, 1000);
  try {
    const data = await job("/api/build", input, update => {
      latest = update;
      if (update.status === "running" && update.step) {
        showBuildProgress({kind:"running", title:`第 ${update.step} / ${update.steps} 阶段`,
          message:update.message, step:update.step, steps:update.steps});
      }
    });
    updateElapsed();
    state.lastResult = {data, mode:input.mode, steps:latest.steps, elapsed:$("build-elapsed").textContent};
    $("last-result").hidden = false;
    invalidateApproval();
    showBuildResult(data, latest.steps);
    status("已构建并重载校验 · " + data.map + " · 修订 " + data.revision);
  } catch (error) {
    updateElapsed();
    const failed = latest.status === "failed";
    const title = failed ? "构建失败" : "构建结果未确认";
    invalidateApproval();
    showBuildProgress({kind:failed ? "failed" : "unknown", title,
      message:latest.message ? latest.message + "\n" + error.message : error.message,
      step:latest.step, steps:latest.steps});
    status(title + " · " + input.map, true);
  } finally {
    clearInterval(clock);
    state.building = false;
  }
});
$("last-result").onclick = () => {
  const {data, mode, steps, elapsed} = state.lastResult;
  $("target-mode").value = mode;
  targetMode();
  $("target").value = data.map;
  $("build-elapsed").textContent = elapsed;
  showBuildResult(data, steps);
  $("build-dialog").showModal();
};

(async () => {
  try {
    const hasLibrary = typeof installAssetHandles==="function";
    if (hasLibrary) installAssetHandles();
    else $("asset-library").hidden=true;
    state.viewport = new AlctViewport($("map"));
    const initial = await request("/api/start");
    state.key = initial.key; state.example = initial.example; state.metrics = initial.metrics;
    state.shared = initial.shared;
    state.defaultTaskProfile = initial.default_task_profile;
    state.taskProfiles = initial.task_profiles;
    $("task-profile").replaceChildren(...Object.entries(state.taskProfiles).map(([id, profile]) => {
      const option = element("option", profile.label);
      option.value = id;
      return option;
    }));
    state.offline = initial.offline;
    $("project").textContent = (state.offline ? "离线 · " : "UE · ") + initial.project;
    $("pawn").value = initial.pawn_path;
    const draftId = new URLSearchParams(location.search).get("draft");
    if (draftId !== null) {
      try { await openSavedDraft(draftId); }
      catch (error) {
        await showLayout(structuredClone(initial.example));
        status(error.message, true);
      }
      return;
    }
    await showLayout(structuredClone(initial.example));
    state.demoRef=state.layout;
    status("已载入示例。可以输入需求、上传参考或导入布局。");
  } catch (error) { status(error.message, true); }
})();
