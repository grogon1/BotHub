"use strict";
const $ = id => document.getElementById(id);
const state = {data: null, system: null, filter: "all", nav: "home", loading: false};

function element(tag, cls, value) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (value !== undefined && value !== null) node.textContent = String(value);
  return node;
}

function setMode(mode) {
  const value = mode === "classic" ? "classic" : "app";
  document.documentElement.dataset.ui = value;
  $("modeBtn").textContent = value === "app" ? "Classic view" : "App view";
  try { localStorage.setItem("ui_mode", value); } catch (_) {}
}
try { setMode(localStorage.getItem("ui_mode")); } catch (_) { setMode("app"); }
$("modeBtn").addEventListener("click", () => setMode(document.documentElement.dataset.ui === "app" ? "classic" : "app"));

function setNav(nav) {
  state.nav = nav;
  $("summaryPanel").hidden = !["home","bots"].includes(nav);
  $("servicePanel").hidden = !["home","bots"].includes(nav);
  $("hostPanel").hidden = !["home","status"].includes(nav);
  $("docsPanel").hidden = nav !== "links";
  $("changelogPanel").hidden = nav !== "changelog";
  document.querySelectorAll("[data-nav]").forEach(b => {
    if (b.dataset.nav === nav) b.setAttribute("aria-current","page");
    else b.removeAttribute("aria-current");
  });
}
document.querySelectorAll("[data-nav]").forEach(b => b.addEventListener("click", () => setNav(b.dataset.nav)));

function filters(rows) {
  const values = [["all","All"], ...Array.from(new Set(rows.map(r => String(r.category || "Services")))).sort().map(v => ["cat:"+v,v]),
    ...Array.from(new Set(rows.map(r => String(r.host)))).sort().map(v => ["host:"+v,v])];
  if (!values.some(([key]) => key === state.filter)) state.filter = "all";
  $("filterBar").replaceChildren(...values.map(([key,label]) => {
    const b = element("button","filter-pill" + (key===state.filter?" active":""),label);
    b.type = "button";
    b.setAttribute("aria-pressed", String(key===state.filter));
    b.addEventListener("click", () => {state.filter = key; renderServices();});
    return b;
  }));
}

function renderServices() {
  const d = state.data;
  if (!d) return;
  $("statTotal").textContent = d.summary.total;
  $("statOnline").textContent = d.summary.online;
  $("statOffline").textContent = d.summary.offline;
  $("demoNotice").hidden = !d.demo;
  $("statChecked").textContent = "Last checked: " + new Date(d.checked_at).toLocaleTimeString();
  filters(d.bots);
  const rows = d.bots.filter(b => state.filter==="all" || state.filter==="cat:"+(b.category||"Services") || state.filter==="host:"+b.host);
  $("botGrid").replaceChildren(...rows.map(b => {
    const card = element("article","card"), top = element("div","card-top"), name = element("div","card-title-wrap");
    name.append(element("div","card-category",b.category), element("h3","card-title",b.name));
    const status = element("div","status-dot-wrap "+(b.online?"online":"offline"));
    status.append(element("span","dot"), element("span","",b.online?"Online":"Offline"));
    top.append(name,status);
    const meta = element("div","meta-row");
    meta.append(element("span","badge",b.host));
    if (b.service_status) meta.append(element("span","badge",b.service_status));
    if (b.http_code !== null && b.http_code !== undefined) meta.append(element("span","badge","HTTP "+b.http_code));
    if (b.latency_ms !== null && b.latency_ms !== undefined) meta.append(element("span","badge",b.latency_ms+" ms"));
    card.append(top,element("p","card-desc",b.description),meta);
    return card;
  }));
  if (!rows.length) $("botGrid").append(element("div","empty-state","No services in this view."));
}
function metric(label, value) {
  const n = Number(value), display = Number.isFinite(n) ? Math.min(100,Math.max(0,n)) : 0;
  const row=element("div","metric"), bar=element("progress","");
  bar.max=100; bar.value=display; bar.setAttribute("aria-label",label+" utilization");
  row.append(element("span","muted",label),bar,element("strong","",Number.isFinite(n)?display.toFixed(1)+"%":"–"));
  return row;
}
function renderHosts() {
  if (!state.system) return;
  $("hostGrid").replaceChildren(...Object.entries(state.system.servers).map(([name,s]) => {
    const card=element("article","card host-card");
    card.append(element("h3","",name));
    if (!s || !s.cpu) {card.append(element("p","notice","Unreachable")); return card;}
    card.append(metric("CPU",s.cpu.pct),metric("RAM",s.ram?.pct),metric("Disk",s.disk?.pct));
    card.append(element("div","muted","Uptime "+(s.uptime?.human??"–")+" · ↓ "+(s.network?.rx_kbps??"–")+" KB/s · ↑ "+(s.network?.tx_kbps??"–")+" KB/s"));
    return card;
  }));
}
async function get(path) {
  const r=await fetch(path,{cache:"no-store"});
  if(!r.ok) throw new Error("HTTP "+r.status);
  return r.json();
}
async function refresh() {
  if(state.loading) return;
  state.loading=true; $("refreshBtn").disabled=true;
  try {
    [state.data,state.system]=await Promise.all([get("/api/status"),get("/api/system")]);
    renderServices(); renderHosts(); $("error").textContent="";
  } catch(e) { $("error").textContent="Refresh failed: "+e.message; }
  finally { state.loading=false; $("refreshBtn").disabled=false; }
}
$("refreshBtn").addEventListener("click",refresh);
get("/api/changelog").then(rows=>$("changelogList").replaceChildren(...rows.map(x=>element("p","muted",x.version+" · "+x.summary)))).catch(()=>{$("changelogList").textContent="Unavailable";});
refresh();
setInterval(refresh,10000);
