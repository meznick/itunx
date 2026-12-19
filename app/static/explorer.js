const $ = id => document.getElementById(id);
const esc = value => String(value).replaceAll("&","&amp;").replaceAll("<","&lt;")
  .replaceAll(">","&gt;").replaceAll('"',"&quot;");
const fmt = n => n.toLocaleString("en-US");
const hex = (n, width=8) => "0x" + n.toString(16).toUpperCase().padStart(width,"0");
const bytes = n => n < 1024 ? n+" B" : n < 1048576 ? (n/1024).toFixed(1)+" KB" : (n/1048576).toFixed(1)+" MB";
const trackId = (sid, index) => sid+"-t-"+index;
const PAGE = 100;
let summary, sections, selected, query = "", savedTree;
let expanded = new Set(["file","body"]), limits = new Map();
const nodes = new Map(), indexes = new Map(), pending = new Set(), failures = new Set();

async function getJSON(url) {
  const response = await fetch(url);
  if (!response.ok) throw new Error(url+" returned "+response.status);
  return response.json();
}

function renderOverview() {
  const {file,header,statistics:stats} = summary;
  $("file-meta").innerHTML = `<b>${esc(file.name)}</b> · ${bytes(file.size)} · iTunes ${esc(header.itunes_version)}`;
  $("updated").textContent = "Last updated "+header.update_timestamp;
  const metric = (name,value) => `<div><dt>${name}</dt><dd>${value}</dd></div>`;
  const c = header.counts;
  const minutes = Math.floor(stats.duration_ms / 60000);
  $("stats").innerHTML = metric("Tracks",fmt(c.tracks)) + metric("Albums",fmt(c.albums))
    + metric("Artists",fmt(c.artists)) + metric("Playlists",fmt(c.playlists))
    + metric("Duration",`${fmt(Math.floor(minutes/60))}h ${minutes%60}m`);

  $("ranking").innerHTML = stats.most_played.map((t,i) => `
    <li><button class="song" data-rank="${i}" title="${esc(t.title || "Untitled")} — ${esc(t.artist || "Unknown artist")} · Show in File Structure">
      <span class="rank">${String(i+1).padStart(2,"0")}</span>
      <span class="truncate"><b>${esc(t.title || "Untitled")}</b><small>${esc(t.artist || "Unknown artist")}</small></span>
      <span>${fmt(t.plays)} ${t.plays===1?"play":"plays"}</span>
    </button></li>`).join("") || '<li class="muted">No plays recorded</li>';

  const total = Object.values(stats.ratings).reduce((a,b) => a+b,0);
  const percent = total ? (100*stats.never_played/total).toFixed(1) : "0";
  $("plays").innerHTML = metric("Total plays",fmt(stats.total_plays))
    + metric("Never played",fmt(stats.never_played)+` <small>${percent}%</small>`);
  $("ratings").innerHTML = ["100","80","60","40","20","0","other"].map(score => {
    const count = stats.ratings[score];
    if (score==="other" && !count) return "";
    const neutral = score==="0" || score==="other";
    const label = neutral ? (score==="0" ? "Unrated" : "Nonstandard")
      : `<span class="stars" aria-label="${score/20} stars">${"★".repeat(score/20)}</span>`;
    return `<div class="rating"><span class="muted">${label}</span>
      <div class="track ${neutral?"neutral":""}"><i style="width:${100*count/(total||1)}%"></i></div>
      <span>${fmt(count)}</span></div>`;
  }).join("");
}

// All field offsets in the inspector are relative to the selected node.
function buildNodes() {
  const {file,header,body} = summary;
  const info = values => Object.entries(values).map(([label,value]) => ({label,value}));
  nodes.set("file", {title:file.name, type:"ITL file", space:"file", start:0, size:file.size,
    groups:{"File properties":info({
      "Modified":file.mtime, "iTunes":header.itunes_version, "Library version":header.lib_version,
      "Library PID":header.library_pid, "Sections":header.counts.sections,
      "Header":bytes(header.header_size), "Compressed body":bytes(body.compressed_size)
    })}});
  nodes.set("header",{title:"Header", path:file.name, type:"hdfm", space:"file", start:0,
    size:header.header_size, window:header.header_size, groups:{"Header fields":header.fields}});
  nodes.set("body",{title:"Body", path:file.name, type:"AES-128-ECB + zlib", start:0,
    size:body.decrypted_size, groups:{"Body properties":info({
      "Compressed on disk":bytes(body.compressed_size), "File offset":hex(header.header_size),
      "Encrypted prefix":bytes(body.crypt_len), "Decompressed":bytes(body.decrypted_size),
      "Sections":sections.length
    })}});
  for (const s of sections) {
    const groups = {"Section header · msdh":s.msdh_fields};
    if (s.fields.length) {
      const title = s.kind==="mlth" ? "Track schema · first record offsets" : "Database header · mfdh";
      groups[title] = s.fields.map(f => ({...f, label:f.label || f.name, value:f.value ?? f.type,
        offset:f.first_offset==null ? null : f.first_offset-s.offset, length:f.first_length}));
    }
    const count = s.item_count==null ? "" : fmt(s.item_count)+" "+s.count_label;
    nodes.set(s.id,{title:s.title,path:"Body",type:`${s.kind} · subtype ${s.subtype}`,
      start:s.offset,size:s.size,window:Math.max(512,(s.first_record_end||0)+32),
      note:[count,...s.contents].filter(Boolean).join(" · "),groups});
    if (s.first_item_offset==null) continue;
    const track = s.kind==="mlth";
    nodes.set(s.id+"-records",{title:track?"Track Records":"Playlist Records",
      path:"Body / "+s.title,type:track?"mith":"miph",start:s.first_item_offset,
      size:s.first_record_end+s.offset-s.first_item_offset, window:s.first_record_end,
      note:track?"Expand to browse tracks. Hex shows the first record.":"Playlist properties are not parsed. Hex shows the first record.",
      groups:{"Records":info({"Count":fmt(s.item_count),"First header":bytes(s.record_header_len)})}});
  }
}

async function loadIndex(sid) {
  if (indexes.has(sid) || pending.has(sid) || failures.has(sid)) return;
  pending.add(sid);
  try {
    const data = await getJSON("/api/tracks/index?section="+sid);
    indexes.set(sid,data.tracks.map(t => ({...t,
      search:[t.title,t.artist,t.pid,"0x"+t.pid].join("\n").toLowerCase()})));
  } catch {
    failures.add(sid);
  } finally {
    pending.delete(sid);
    renderTree();
  }
}

function treeRow(id,depth,title,meta="",branch=false) {
  const open = expanded.has(id);
  const toggle = branch
    ? `<button class="caret" aria-label="${open?"Collapse":"Expand"} ${esc(title)}" aria-expanded="${open}" data-toggle="${id}">${open?"⌄":"›"}</button>`
    : '<span class="leaf">·</span>';
  return `<div class="row ${selected===id?"current":""}" style="--depth:${depth}">${toggle}
    <button class="pick" data-node="${id}" aria-current="${selected===id}" title="${esc(title)}">
      <span class="truncate">${esc(title)}</span><small>${esc(meta)}</small>
    </button></div>`;
}

function trackRows(sid,tracks) {
  if (failures.has(sid)) return `<button class="retry" data-retry="${sid}">Unable to load tracks · Retry</button>`;
  if (!tracks) return '<div class="muted">Loading tracks…</div>';
  const {start,end} = limits.get(sid) || {start:0,end:PAGE};
  let html = start ? `<button class="more" data-earlier="${sid}">Show previous ${Math.min(start,PAGE)}</button>` : "";
  html += tracks.slice(start,end).map(t => treeRow(trackId(sid,t.index),4,
    `${t.index+1}. ${t.title||"Untitled"}${t.artist?" — "+t.artist:""}`)).join("");
  if (end<tracks.length) html += `<button class="more" data-more="${sid}">Show ${Math.min(PAGE,tracks.length-end)} more · ${fmt(tracks.length-end)} left</button>`;
  return html;
}

function renderTree() {
  const tree = $("tree");
  const focus = document.activeElement?.dataset;
  const matches = new Map();
  let count = 0;
  if (query) {
    for (const s of sections.filter(s => s.kind==="mlth")) {
      loadIndex(s.id);
      const tracks = indexes.get(s.id)?.filter(t => t.search.includes(query));
      matches.set(s.id,tracks);
      count += tracks?.length || 0;
    }
  }
  $("results").textContent = !query ? "" : pending.size ? "Searching…"
    : failures.size ? "Some tracks unavailable" : count ? fmt(count)+(count===1?" match":" matches") : "No matches";
  let html = treeRow("file",0,summary.file.name,bytes(summary.file.size),true);
  if (expanded.has("file")) {
    if (!query) html += treeRow("header",1,"Header",bytes(summary.header.header_size));
    html += treeRow("body",1,"Body",bytes(summary.body.decrypted_size),!!sections.length);
    if (expanded.has("body")) for (const s of sections) {
      if (query && (!matches.has(s.id) || matches.get(s.id)?.length===0)) continue;
      const rid = s.id+"-records", records = nodes.get(rid);
      const tracks = query ? matches.get(s.id) : indexes.get(s.id);
      const meta = query ? fmt(tracks?.length||0) : s.item_count==null ? bytes(s.size) : fmt(s.item_count);
      html += treeRow(s.id,2,s.title,meta,!!records);
      if (!records || !expanded.has(s.id)) continue;
      html += treeRow(rid,3,records.title,"",s.kind==="mlth");
      if (s.kind==="mlth" && expanded.has(rid)) {
        loadIndex(s.id);
        html += trackRows(s.id,tracks);
      }
    }
  }
  tree.innerHTML = html;
  for (const key of ["toggle","node","more","earlier"]) {
    if (focus?.[key]) tree.querySelector(`[data-${key}="${focus[key]}"]`)?.focus({preventScroll:true});
  }
  if (reveal && tree.querySelector(".current")) {
    const row = tree.querySelector(".current");
    tree.scrollTop += row.getBoundingClientRect().top-tree.getBoundingClientRect().top-tree.clientHeight/2;
    reveal = false;
  }
}

let reveal = false;
function search(value) {
  const next = value.trim().toLowerCase();
  if (next===query) return;
  if (!query) savedTree = {expanded,limits,scroll:$("tree").scrollTop};
  query = next;
  if (query) {
    expanded = new Set(["file","body"]);
    limits = new Map();
    for (const s of sections.filter(s => s.kind==="mlth")) {
      expanded.add(s.id);
      expanded.add(s.id+"-records");
    }
  } else {
    ({expanded,limits} = savedTree);
  }
  renderTree();
  $("tree").scrollTop = query ? 0 : savedTree.scroll;
}

$("query").oninput = e => search(e.target.value);
$("tree").onclick = e => {
  const button = e.target.closest("button");
  if (!button) return;
  const {node,toggle,more,earlier,retry} = button.dataset;
  if (node) {
    reveal = false;
    selectNode(node);
    if (matchMedia("(max-width:760px)").matches) $("inspector").scrollIntoView({block:"start"});
    return;
  }
  if (toggle) expanded.has(toggle) ? expanded.delete(toggle) : expanded.add(toggle);
  if (more || earlier) {
    const range = limits.get(more||earlier) || {start:0,end:PAGE};
    if (earlier) range.start = Math.max(0,range.start-PAGE);
    else range.end += PAGE;
    limits.set(more||earlier,range);
  }
  if (retry) failures.delete(retry);
  renderTree();
};

$("ranking").onclick = e => {
  const button = e.target.closest("[data-rank]");
  if (!button) return;
  const t = summary.statistics.most_played[button.dataset.rank];
  $("query").value = "";
  search("");
  for (const id of ["file","body",t.section,t.section+"-records"]) expanded.add(id);
  const start = Math.floor(t.index/PAGE)*PAGE;
  limits.set(t.section,{start,end:start+PAGE});
  reveal = true;
  selectNode(trackId(t.section,t.index));
  $("structure").scrollIntoView();
};

let noticeTimer;
function copyButton(value) {
  return `<button class="copy" title="Copy" data-copy="${esc(value)}">${esc(value)}</button>`;
}
document.addEventListener("click", async e => {
  const button = e.target.closest("[data-copy]");
  if (!button) return;
  try {
    await navigator.clipboard.writeText(button.dataset.copy);
    $("notice").textContent = "Copied";
  } catch {
    $("notice").textContent = "Clipboard unavailable";
  }
  clearTimeout(noticeTimer);
  noticeTimer = setTimeout(() => $("notice").textContent="",1800);
});

let fields = [];
function fieldTable(rows) {
  const body = rows.map(f => {
    const linked = f.offset!=null && f.length>0;
    const label = esc(f.label);
    const value = f.value==null || f.value==="" ? "–" : copyButton(f.value);
    const link = linked ? `class="field" data-field="${fields.push(f)-1}"` : "";
    return `<tr ${link}>
      <td title="${esc(f.type||"")}">${linked?`<button>${label}</button>`:label}</td>
      <td>${value}</td><td>${linked?copyButton("+"+hex(f.offset,2)):"–"}</td>
      <td>${linked?fmt(f.length)+" B":"–"}</td>
    </tr>`;
  }).join("");
  return `<table><thead><tr><th>Field</th><th>Value</th><th>Offset</th><th>Size</th></tr></thead><tbody>${body}</tbody></table>`;
}

function renderInspector(node) {
  $("selection").innerHTML = `<div class="path">${esc(node.path||"File Structure")}</div>
    <h3>${esc(node.title)}</h3>
    <div class="meta"><span>${esc(node.type)}</span><span>${node.space==="file"?"File":"Decompressed body"}
    ${copyButton(hex(node.start))}</span><span>${fmt(node.size)} B</span></div>`;
  fields = [];
  const unknown = [];
  let html = node.note ? `<p class="muted">${esc(node.note)}</p>` : "";
  for (const [title,group] of Object.entries(node.groups)) {
    const known = [];
    for (const f of group) {
      if (f.unknown || f.label.startsWith("Unknown")) unknown.push(f);
      else known.push(f);
    }
    if (known.length) html += `<h4>${esc(title)}</h4>`+fieldTable(known);
  }
  if (unknown.length) html += `<details><summary>Unknown fields (${unknown.length})</summary>${fieldTable(unknown)}</details>`;
  $("properties").innerHTML = html;
  $("properties").scrollTop = 0;
}

$("properties").onclick = e => {
  const row = e.target.closest("[data-field]");
  if (!row || e.target.closest("[data-copy]")) return;
  $("properties").querySelector(".active")?.classList.remove("active");
  row.classList.add("active");
  showHex(fields[row.dataset.field]);
};

// Keep the address and ASCII visible alongside the bytes on narrow screens.
let currentDump = null;
function bytesPerRow() {
  const pre = $("hex");
  const style = getComputedStyle(pre);
  const width = pre.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight);
  const chars = width / (parseFloat(style.fontSize)*0.61);
  return chars >= 79 ? 16 : chars >= 47 ? 8 : 4;
}
new ResizeObserver(() => {
  if (currentDump && currentDump.columns !== bytesPerRow()) {
    renderHex(currentDump.data,currentDump.field);
  }
}).observe($("hex"));

function renderHex(data,field) {
  const columns = bytesPerRow();
  currentDump = {data,field,columns};
  const list = data.bytes.match(/../g)||[];
  const from = field ? field.offset-data.offset : 0;
  const length = field ? Math.min(field.length,list.length-from) : Math.min(4,list.length);
  const mark = (value,i) => i>=from && i<from+length ? "<mark>"+value+"</mark>" : value;
  let html = "";
  for (let i=0;i<list.length;i+=columns) {
    const row = list.slice(i,i+columns);
    const raw = row.map((b,j) => mark(b,i+j)).join(" ");
    const ascii = row.map((b,j) => {
      const code = parseInt(b,16);
      return mark(code>=32 && code<127 ? esc(String.fromCharCode(code)) : ".",i+j);
    }).join("");
    html += `<div><span class="addr">${hex(data.start+i)}</span>  ${raw}${"   ".repeat(columns-row.length)}  <span class="ascii">|${ascii}|</span></div>`;
  }
  const pre = $("hex");
  pre.innerHTML = html || "No bytes";
  const first = data.start+from;
  const shown = field ? length : data.length;
  const address = data.space==="file"?"File":"Decompressed body";
  $("range").textContent = `${address} · ${hex(first)} – ${hex(first+Math.max(0,shown-1))} · ${fmt(shown)}${field?"":" of "+fmt(data.total)} B`;
  const hot = pre.querySelector("mark");
  const highlightedHeight = Math.ceil((from%columns+length)/columns)*(hot?.offsetHeight||0);
  pre.scrollTop = hot ? Math.max(0,hot.offsetTop-Math.max(8,(pre.clientHeight-highlightedHeight)/2)) : 0;
  pre.scrollLeft = hot ? Math.max(0,hot.offsetLeft-pre.clientWidth/2) : 0;
}

let hexTicket = 0;
const hexCache = new Map();
async function showHex(field=null) {
  const ticket = ++hexTicket;
  currentDump = null;
  const node = nodes.get(selected);
  const length = Math.min(node.window||512,8192);
  const offset = field && field.offset+field.length>length ? field.offset : 0;
  const key = selected+":"+offset;
  $("range").textContent = "";
  $("hex").textContent = "Loading bytes…";
  try {
    if (!hexCache.has(key)) {
      const request = getJSON(`/api/hex?node=${selected}&offset=${offset}&length=${length}`);
      hexCache.set(key,request);
      if (hexCache.size>100) hexCache.delete(hexCache.keys().next().value);
    }
    const data = await hexCache.get(key);
    if (ticket===hexTicket) renderHex(data,field);
  } catch {
    hexCache.delete(key);
    if (ticket===hexTicket) $("hex").textContent = "Hex unavailable. Select the node to retry.";
  }
}

let selectionTicket = 0;
async function selectNode(id) {
  const ticket = ++selectionTicket;
  ++hexTicket;
  currentDump = null;
  selected = id;
  const button = $("tree").querySelector(`[data-node="${id}"]`);
  if (reveal || !button) {
    renderTree();
  } else {
    const previous = $("tree").querySelector(".current");
    previous?.classList.remove("current");
    previous?.querySelector(".pick").setAttribute("aria-current","false");
    button.parentElement.classList.add("current");
    button.setAttribute("aria-current","true");
  }
  if (!nodes.has(id)) {
    const [sid,index] = id.split("-t-");
    $("selection").textContent = "Loading track…";
    $("properties").replaceChildren();
    $("range").textContent = $("hex").textContent = "";
    try {
      const t = await getJSON(`/api/tracks/detail?section=${sid}&index=${index}`);
      if (ticket!==selectionTicket) return;
      const section = nodes.get(sid);
      nodes.set(id,{title:t.title||"Untitled", path:`Body / ${section.title} / Track Records / #${t.index+1}`,
        type:"mith", start:t.offset, size:t.size, window:t.size, groups:{"Track properties":t.fields}});
    } catch {
      if (ticket===selectionTicket) $("selection").textContent = "Track unavailable. Select it again to retry.";
      return;
    }
  }
  renderInspector(nodes.get(id));
  showHex();
}

async function boot() {
  try {
    const [data,tree] = await Promise.all([getJSON("/api/summary"),getJSON("/api/sections")]);
    summary = data;
    sections = tree.sections;
    buildNodes();
    renderOverview();
    $("overview-content").hidden = false;
    $("structure").hidden = false;
    await selectNode("header");
  } catch (error) {
    $("file-meta").textContent = "Could not load library. Reload to retry.";
    console.error(error);
  }
}

boot();
