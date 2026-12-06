"use strict";

const $ = id => document.getElementById(id);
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
const defaultView = () => ({zoom: 1, pan: [0, 0]});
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
  $("task-profile").disabled = state.busy || !state.defaultTaskProfile;
  $("author").disabled = $("task-profile").disabled;
  $("load-draft").disabled = state.busy || !$("draft-select").value;
  $("revise").disabled = state.busy || !state.layout;
  const urban = state.taskProfiles?.[$("task-profile").value]?.city_planning === true;
  $("city-plan").hidden = !urban;
  $("city-plan").disabled = state.busy || !state.layout || !urban;
  $("open-terrain").disabled = state.busy || !state.layout;
  $("terrain-import").disabled = state.busy;
  $("terrain-read-level").disabled = state.busy;
  $("terrain-export-composed").disabled = state.busy || !state.layout?.heightfield;
  $("open-build").disabled = state.busy || !state.review?.passed;
  $("build").disabled = state.busy || !state.approval || !$("target-confirm").checked;
  for (const id of ["target-mode", "target", "target-confirm"]) $(id).disabled = state.busy;
  $("build-close").disabled = state.building;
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
  state.viewport.setScene(scene);
  if (state.layout?.id !== layout.id) {
    $("route-overlay").checked = !denseRoutes(layout);
  }
  if (!keepView || state.layout?.task_profile !== layout.task_profile) {
    $("task-profile").value = layout.task_profile ?? state.defaultTaskProfile;
  }
  state.layout = layout;
  state.review = result;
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
}

function button(text, fn, className = "") {
  const target = element("button", text, className);
  target.type = "button";
  target.onclick = fn;
  return target;
}

function choose(region, structure = null, component = null) {
  state.choice = {region, structure, component};
  state.tab = "inspect";
  render();
}

function renderBuildingFocus() {
  const rows = state.layout?.building_access || [];
  const building = rows.find(row=>row.id === state.buildingFocus);
  const list = $("building-focus"), floors = $("level-focus");
  list.replaceChildren(new Option("整张 R03 · 可进入建筑", ""), ...rows.map(row=>new Option(row.label,row.id)));
  list.hidden = !rows.length;
  list.value = building?.id || "";
  floors.replaceChildren(new Option("整栋剖视", ""), ...(building?.levels || []).map((level,i)=>new Option(level.label, String(i))));
  floors.hidden = !building;
  floors.value = state.levelFocus ?? "";
}
$("building-focus").onchange = () => {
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
  state.levelFocus = $("level-focus").value || null;
  $("floor-plan").hidden = state.levelFocus === null;
  state.view = defaultView();
  const b = (state.layout.building_access || []).find(row=>row.id === state.buildingFocus);
  if (b && state.levelFocus !== null) state.choice = {region:b.levels[Number(state.levelFocus)].regions[0]};
  render();
};

$("floor-plan").onclick = () => {
  state.plan = !state.plan;
  $("floor-plan").textContent = state.plan ? "斜俯视" : "楼层平面";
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
  document.querySelector(".view-caption").textContent = state.plan && visibleRegions && state.levelFocus!==null
    ? "楼层平面 · 正交俯视" : "45° 斜俯视 · 固定视角";
  const camera = state.viewport.render(state.layout, v, {
    shell: !building && $("shell").checked,
    visibleStructures,
    plan: Boolean(building && state.levelFocus !== null && state.plan),
    color(part) {
      const selected = part.structure === state.choice.structure &&
        (!state.choice.component || part.component === state.choice.component);
      if (part.color_hex) return selected ? blend(rgb(part.color_hex), rgb("#f8dea0"), .24) : rgb(part.color_hex);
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
  const cutRoofs = building || $("shell").checked ? [] : state.viewport.instances.filter(part=>part.role==="roof").map(part=>{
    const [[x0,y0,z],[x1,y1]]=part.bounds;
    const points = [[x0,y0,z],[x1,y0,z],[x1,y1,z],[x0,y1,z]].map(point=>
      camera.project(worldPoint(part,point)).slice(0,2).join(","));
    return svg("polygon",{points:points.join(" "),class:"section-roof"});
  });
  const paths = !showRoutes ? [] : [...state.layout.connections].sort((a,b)=>+primary.has(b.id)-+primary.has(a.id)).map(link=>{
    const main=primary.has(link.id);
    if (visibleRegions && !(visibleRegions.has(link.from) && visibleRegions.has(link.to))) return null;
    if (!active && !building && (interiorRegions.has(link.from) || interiorRegions.has(link.to))) return null;
    const selected=!active || active.connections.some(id=>id.replace(/^-/,"")===link.id);
    if (!selected && denseRoutes(state.layout)) return null;
    const points=link.points_cm.map(p=>{
      const [x,y]=camera.project(p);
      return x+","+(y-(main?3:6));
    });
    return svg("polyline",{points:points.join(" "),class:main?"route-main":"route-branch",opacity:selected?1:.22});
  });
  const items = state.layout.regions.filter(r=>visibleRegions ? visibleRegions.has(r.id) : !interiorRegions.has(r.id) || entries.has(r.id)).map(r => {
    const entry = !building && entries.get(r.id);
    const title = entry ? entry.number : building ? r.label.split(" · ").at(-1) : r.label;
    const [x0,y0,x1,y1] = r.bounds_cm;
    const ramp = r.type==="vertical" && state.viewport.instances.find(p=>p.region===r.id && p.role==="ramp");
    const z = ramp ? worldPoint(ramp,blend(...ramp.bounds,.5))[2] : r.floor_z_cm+14;
    const [x,y] = camera.project(entry ? [entry.point[0],entry.point[1],entry.point[2]+245] : [(x0+x1)/2,(y0+y1)/2,z]);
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
  const axesOrigin = camera.project([0,0,0]), size = camera.cm*22;
  for(const [index,[name,color]] of [["X","#e6947e"],["Y","#a4edc7"],["Z","#92b9e8"]].entries()) {
    const p=[0,0,0]; p[index]=size;
    const [x,y] = sub(camera.project(p),axesOrigin);
    if(Math.hypot(x,y)<2) continue;
    triad.append(svg("line",{x1:0,y1:0,x2:x,y2:y,stroke:color}));
    const label=svg("text",{x:x+Math.sign(x)*5,y:y+Math.sign(y)*5,fill:color});
    label.textContent=name; triad.append(label);
  }
  overlay.replaceChildren(...cutRoofs,...paths.filter(Boolean),...items,triad);
  $("zoom").textContent=Math.round(v.zoom*100)+"%";
  $("scale").textContent=camera.cm.toFixed(1)+" m / 100 px";
}

function renderLeft() {
  const list = $("regions");
  list.replaceChildren();
  state.layout.regions.forEach((region, index) => {
    const group = element("div", undefined, "region-group");
    const row = button(region.label, () => choose(region.id), "region-row" +
      (state.choice.region === region.id ? " selected" : ""));
    const swatch = element("span", undefined, "swatch");
    swatch.style.background = palette[index % palette.length];
    row.prepend(swatch);
    group.append(row);
    for (const structure of state.layout.structures.filter(s => s.region === region.id)) {
      const selected = state.choice.structure === structure.id;
      group.append(button(structure.label, () => choose(region.id, structure.id, structure.components[0].id),
        "structure-row" + (selected ? " selected" : "")));
    }
    list.append(group);
  });
  $("region-count").textContent = state.layout.regions.length + " 个区域";
}

function renderInspect() {
  const panel = $("inspect");
  panel.replaceChildren();
  const selected = state.layout.structures.find(s => s.id === state.choice.structure);
  const region = state.layout.regions.find(r => r.id === state.choice.region);
  if (!selected) {
    if (!region) { panel.append(element("p", "在三维预览中选取区域或构件。")); return; }
    const [x0,y0,x1,y1] = region.bounds_cm;
    panel.append(element("h2", region.label), element("h3", "空间功能"), element("p", region.function),
      element("h3", "范围"), element("p", (x1-x0)/100 + " × " + (y1-y0)/100 + " m"),
      element("p", "地面标高 " + region.floor_z_cm + " cm"));
    if (region.landmark) panel.append(element("h3", "地标"), element("p", region.landmark));
    if (region.open_space_reason) panel.append(element("h3", "留白意图"), element("p", region.open_space_reason));
    return;
  }
  panel.append(element("h2", selected.label), element("p", region.label + "／" + roleNames[selected.role]));
  panel.append(element("h3", "设计意图"), element("p", selected.intent));
  const controls = element("div", undefined, "edit-row");
  const edits = ["X", "Y", "Z", "旋转 °"].map((caption, i) => {
    const label = element("label", caption);
    const input = element("input");
    input.type = "number"; input.step = "any"; input.required = true;
    input.value = i === 3 ? selected.yaw_deg || 0 : selected.location_cm[i];
    label.append(input); controls.append(label); return input;
  });
  panel.append(controls, button("应用结构变换", () => run(async () => {
    if (edits.some(input => !input.reportValidity())) return;
    const next = structuredClone(state.layout);
    const row = next.structures.find(x => x.id === selected.id);
    row.location_cm = edits.slice(0,3).map(input => Number(input.value));
    row.yaw_deg = Number(edits[3].value);
    await showLayout(next, null, true);
    status("变换已更新，已重新审查。");
  })));
  panel.append(element("h3", "组件"));
  const entries = element("div", undefined, "stack");
  for (const component of selected.components) {
    entries.append(button(component.label + "  ·  " + component.shape.kind,
      () => choose(region.id, selected.id, component.id), "component-btn" +
      (state.choice.component === component.id ? " on" : "")));
  }
  panel.append(entries);
  const part = state.review.parts.find(p => p.structure === selected.id && p.component === state.choice.component);
  const source = selected.components.find(c => c.id === state.choice.component);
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

function renderReview() {
  const panel = $("review");
  const r = state.review;
  panel.replaceChildren();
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
      const item = button(issue.message, () => {
        const structure = state.layout.structures.find(s => s.id === (issue.actual?.structure || issue.id));
        if (structure) choose(structure.region, structure.id, issue.actual?.component || structure.components[0].id);
        else if (state.layout.regions.some(r => r.id === issue.id)) choose(issue.id);
        else {
          const route = state.layout.routes.find(r => r.id === issue.id || r.connections.includes(issue.id));
          selectRoute(route?.id || null);
        }
      }, "issue " + issue.severity);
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
  $("review-tab").textContent = "审查 " + state.review.score + " 分";
  $("inspect-tab").classList.toggle("on", state.tab === "inspect");
  $("review-tab").classList.toggle("on", state.tab === "review");
  $("inspect").hidden = state.tab !== "inspect";
  $("review").hidden = state.tab !== "review";
  renderLeft(); renderMap(); renderInspect(); renderReview(); refreshActions();
}

const drag = {start:null, pending:false};
function scheduleMap() {
  if (drag.pending) return;
  drag.pending=true;
  requestAnimationFrame(()=>{drag.pending=false;renderMap();});
}
$("map").addEventListener("pointerdown", event => {
  if (event.button !== 0 || !state.layout) return;
  drag.start={x:event.clientX,y:event.clientY,pan:[...state.view.pan],moved:false};
  $("map").setPointerCapture(event.pointerId);
});
$("map").addEventListener("pointermove", event => {
  const start=drag.start;
  if (!start) return;
  const dx=event.clientX-start.x,dy=event.clientY-start.y;
  if (!start.moved && Math.hypot(dx,dy)<4) return;
  start.moved=true;
  $("map").classList.add("grabbed");
  state.view.pan=[start.pan[0]+dx,start.pan[1]+dy];
  scheduleMap();
});
$("map").addEventListener("pointerup", event => {
  const start=drag.start;
  drag.start=null;
  $("map").classList.remove("grabbed");
  if (!start || start.moved) return;
  const bounds = $("map").getBoundingClientRect();
  const part=state.viewport.pick([event.clientX-bounds.left,event.clientY-bounds.top]);
  if (part) choose(part.region,part.structure,part.component);
});
$("map").addEventListener("pointercancel",()=>{
  drag.start=null;$("map").classList.remove("grabbed");
});
function zoom(factor) {
  state.view.zoom=Math.max(.25,Math.min(7,state.view.zoom*factor));
  scheduleMap();
}
$("map").addEventListener("wheel", event => {
  if (!state.layout) return;
  event.preventDefault();zoom(event.deltaY>0?.9:1.1);
},{passive:false});
$("map").addEventListener("keydown",event=>{
  if (!state.layout || !["ArrowLeft","ArrowRight","ArrowUp","ArrowDown"].includes(event.key)) return;
  event.preventDefault();
  const offset={ArrowLeft:[-16,0],ArrowRight:[16,0],ArrowUp:[0,-16],ArrowDown:[0,16]}[event.key];
  state.view.pan=state.view.pan.map((value,i)=>value+offset[i]);
  scheduleMap();
});
new ResizeObserver(scheduleMap).observe($("map"));
$("zoom-in").onclick=()=>zoom(1.25);
$("zoom-out").onclick=()=>zoom(.8);
$("zoom").onclick=()=>{state.view=defaultView();renderMap();};
$("shell").onchange = renderMap;
$("route-overlay").onchange = renderMap;
$("inspect-tab").onclick = () => { state.tab = "inspect"; render(); };
$("review-tab").onclick = () => { state.tab = "review"; render(); };

function clearDraftLink() {
  const url = new URL(location.href);
  if (!url.searchParams.has("draft")) return;
  url.searchParams.delete("draft");
  history.replaceState(null, "", url);
}

async function openSavedDraft(id) {
  const {layout} = await request("/api/drafts/" + encodeURIComponent(id));
  state.attempts = [];
  await showLayout(layout);
  history.replaceState(null, "", "/?draft=" + encodeURIComponent(id));
  status("已打开草案 · " + layout.title);
}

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
$("open-json").onclick = () => $("json-file").click();
async function importJson(file) {
  if (!file) return;
  state.attempts = []; await showLayout(JSON.parse(await file.text()));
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
$("download").onclick = () => {
  const blob = new Blob([JSON.stringify(state.layout, null, 2)+"\n"], {type:"application/json"});
  const url = URL.createObjectURL(blob); const a = element("a");
  a.href = url; a.download = state.layout.id + ".paper.json"; a.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
};
$("save").onclick = () => run(async () => {
  const saved = await request("/api/save", {layout:state.layout});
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
  return {brief, attachment, metrics:state.metrics,
    task_profile:$("task-profile").value,
    current:revision ? state.layout : null};
}

async function authorLayout(revision) {
  const generated = await job("/api/author", await authorInputs(revision));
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
  $("build-preview").textContent = map + "\n修订 " + data.revision + " · 审查 " + data.score + " 分" +
    (replacement ? "\n将替换整个 Level，包含原有 Actor 和地形。仅存在于目标关卡中的手工改动会留在备份中。" :
      "\n新增 " + changes.create + " · 重建 " + changes.rebuild + " · 移动 " + changes.update + " · 删除 " + changes.remove) +
    (data.write_batches?.length ? "\n预计施工 " + data.write_batches.length + " 批" : "") +
    (batch ? "\n合批后预计 " + batch.ue_actors + " 个 Actor，源构件仍可编辑。" :
      replacement ? "\n预计生成 " + changes.create + " 个 Actor。" : "") +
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
    $("project").textContent = "UE · " + initial.project;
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
    status("已载入示例。可以输入需求、上传参考或导入布局。");
  } catch (error) { status(error.message, true); }
})();
