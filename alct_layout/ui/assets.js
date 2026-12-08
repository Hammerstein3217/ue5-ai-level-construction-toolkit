"use strict";
const $=id=>document.getElementById(id);
let key, assets=[], signature, dragging=false, loading=false;
const channel=new BroadcastChannel("alct-asset-window");
channel.onmessage=({data})=>{
  if (data==="open") {channel.postMessage("ready");if(window.chrome?.webview) window.chrome.webview.postMessage("focus");else window.focus();}
};
function render() {
  const q=$("query").value.trim().toLocaleLowerCase(), category=$("category").value;
  const list=assets.filter(a=>(!category || a.category===category) && (a.label+" "+a.id).toLocaleLowerCase().includes(q));
  $("count").textContent=list.length===assets.length ? assets.length+" 项" : list.length+" / "+assets.length+" 项";
  const cards=list.map(a=>{
    const card=document.createElement("article");card.className="asset";card.draggable=true;card.tabIndex=0;
    card.title=a.label+" · "+a.id;card.dataset.asset=a.id;
    const img=new Image();img.className="preview";img.alt="";img.loading="lazy";img.draggable=false;
    img.src="/api/library/card/"+encodeURIComponent(a.id)+"?v="+encodeURIComponent(a.version);
    const desc=document.createElement("div");desc.className="description";
    const name=document.createElement("strong");name.textContent=a.label;
    const info=document.createElement("small");info.textContent=a.category+" · "+a.parts+" 件";
    desc.append(name,info);card.append(img,desc);
    card.ondragstart=e=>{dragging=true;e.dataTransfer.setData("application/x-alct-library-id",a.id);
      e.dataTransfer.setData("text/plain","ALCT-ASSET:"+a.id);e.dataTransfer.effectAllowed="copy";};
    card.ondragend=()=>{dragging=false;};return card;
  });
  if (!cards.length) {const msg=document.createElement("p");msg.textContent=assets.length?"没有匹配的资产。":"当前工程资产库为空。";cards.push(msg);}
  $("cards").replaceChildren(...cards);
}
async function refresh(){
  if(loading || dragging)return;
  loading=true;
  try {
    if(!key){const res=await fetch("/api/start");key=(await res.json()).key;}
    const res=await fetch("/api/library/list",{method:"POST",headers:{"X-ALCT-Key":key,"Content-Type":"application/json"},body:"{}"});
    if(!res.ok){key=null;throw Error("资产库连接失败");}
    const rows=(await res.json()).assets;
    const sig=JSON.stringify(rows);
    if(sig!==signature && !dragging){
      assets=rows.sort((a,b)=>a.label.localeCompare(b.label,"zh-CN") || a.id.localeCompare(b.id));
      const selected=$("category").value;
      const categories=[...new Set(assets.map(a=>a.category))].sort((a,b)=>a.localeCompare(b,"zh-CN"));
      $("category").replaceChildren(new Option("全部分类",""),...categories.map(c=>new Option(c,c)));
      $("category").value=categories.includes(selected)?selected:"";signature=sig;render();
    }
    $("hint").textContent="拖动资产到工作台视口放置";
  }catch(error){$("hint").textContent=error.message;}finally{loading=false;}
}
$("category").onchange=render;$("query").oninput=render;refresh();
setInterval(()=>{if(!document.hidden)refresh();},4000);
