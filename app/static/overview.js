export const $ = id => document.getElementById(id);
export const esc = value => String(value).replaceAll("&","&amp;").replaceAll("<","&lt;")
  .replaceAll(">","&gt;").replaceAll('"',"&quot;");
export const fmt = n => n.toLocaleString("en-US");

const PAGE = 10;
const sum = (rows,key) => rows.reduce((total,row) => total+row[key],0);
const count = (n,unit) => fmt(n)+" "+unit+(n===1?"":"s");
const percent = (n,total) => (total ? 100*n/total : 0).toFixed(1)+"%";
const date = value => value?.slice(0,10) || "—";
const standard = n => n>0 && n<=100 && n%20===0;
const stars = n => standard(n) ? "★".repeat(n/20) : n ? "Nonstandard" : "Unrated";
const byPlays = (a,b) => b.play_count-a.play_count;
const byName = (a,b) => a.title.localeCompare(b.title);
const byDate = (key,order=-1) => (a,b) => order*(a[key]||"").localeCompare(b[key]||"");
const duration = ms => {
  const minutes = Math.floor(ms/60000);
  return fmt(Math.floor(minutes/60))+"h "+minutes%60+"m";
};

function groupTracks(tracks,key,albums) {
  const groups = new Map();
  for (const t of tracks) {
    const id = key==="album_id" ? t.album_id : t[key].trim();
    if (!id) continue;
    if (!groups.has(id)) groups.set(id,[]);
    groups.get(id).push(t);
  }
  return Array.from(groups,([id,items]) => {
    const first = items[0];
    const group = {
      title:id, tracks:items, play_count:sum(items,"play_count"),
      played:items.filter(t => t.play_count).length,
      date_added:items.reduce((latest,t) => t.date_added>latest?t.date_added:latest,""),
    };
    if (key==="album_id") {
      group.id = id;
      group.title = first.album || "Untitled album";
      group.artist = first.album_artist || first.artist || "Unknown artist";
      group.rating = albums[id]?.rating || 0;
      group.source = albums[id]?.source;
    }
    if (key==="artist") {
      group.albumIds = new Set(items.map(t => t.album_id).filter(Boolean));
      const rated = items.filter(t => standard(t.rating));
      group.rated = rated.length;
      group.rating = rated.length ? sum(rated,"rating")/rated.length : 0;
    }
    return group;
  });
}

export function buildLibrary({tracks,albums,artists}) {
  const groups = new Map(groupTracks(tracks,"artist").map(g => [g.title,g]));
  const records = artists.map(artist => ({
    ...(groups.get(artist.title) || {tracks:[],play_count:0,played:0,date_added:"",
      albumIds:new Set(),rated:0,rating:0}),
    ...artist, title:artist.title || "Unnamed artist",
  }));
  return {
    Tracks:tracks,
    Albums:groupTracks(tracks,"album_id",albums),
    Artists:records,
    Genres:groupTracks(tracks,"genre"),
  };
}

// A ranking determines which rows qualify, their order and the right-hand value.
const plays = {label:"Most Played", sort:byPlays, include:t => t.play_count,
  value:t => count(t.play_count,"play")};
const added = {label:"Recently Added", sort:byDate("date_added"), include:t => t.date_added,
  value:t => date(t.date_added)};
const never = {label:"Never Played", sort:byName, include:t => !t.play_count, value:() => "0 plays"};
const size = {label:"Most Tracks", sort:(a,b) => b.tracks.length-a.tracks.length,
  value:g => count(g.tracks.length,"track")};
const highest = {label:"Highest Rated", sort:(a,b) => b.rating-a.rating || byPlays(a,b),
  include:g => g.rating>0 && g.rating<=100, value:g => g.rated
    ? (g.rating/20).toFixed(1)+" ★ · "+fmt(g.rated)+" rated" : stars(g.rating)};
const unfinished = g => g.played>0 && g.played<g.tracks.length;
const allTracks = {label:"All Tracks", sort:byPlays, value:plays.value};
const trackOrder = {label:"Track Order", sort:(a,b) => a.disc_number-b.disc_number || a.track_number-b.track_number,
  value:t => stars(t.rating)+" · "+plays.value(t)};
const rankings = {
  Tracks:[plays,
    {label:"Recently Played", sort:byDate("play_date"), include:t => t.play_date, value:t => date(t.play_date)},
    added,
    {label:"Most Skipped", sort:(a,b) => b.skip_count-a.skip_count,
      include:t => t.skip_count, value:t => count(t.skip_count,"skip")},
    never,
    {label:"Rediscover", sort:byDate("play_date",1),
      include:t => standard(t.rating) && t.rating>=80 && t.play_date && t.play_count,
      value:t => date(t.play_date)},
    allTracks],
  Albums:[plays, highest, added,
    {label:"Unfinished", include:unfinished, sort:byPlays, value:g => g.played+" / "+g.tracks.length+" played"},
    {label:"All Albums",sort:byName,value:plays.value}],
  Artists:[plays, size, {label:"Most Albums", sort:(a,b) => b.albumIds.size-a.albumIds.size,
    value:g => count(g.albumIds.size,"album")}, highest, never,
    {label:"All Artists",sort:byName,value:plays.value}],
  Genres:[plays,size],
};

function subtitle(item) {
  if (!item.tracks) return item.artist || "Unknown artist";
  const meta = [count(item.tracks.length,"track")];
  if (item.artist) meta.unshift(item.artist);
  if (item.albumIds) meta.push(count(item.albumIds.size,"album"));
  if (item.source && item.rating) meta.push(item.source+" rating");
  return meta.join(" · ");
}

function song(item,position,value) {
  const sub = subtitle(item);
  const title = item.title || "Untitled";
  return `<li><button class="song" data-row="${position}" title="${esc(title+" — "+sub)}">
    <span class="rank">${String(position+1).padStart(2,"0")}</span>
    <span class="truncate"><b>${esc(title)}</b><small>${esc(sub)}</small></span>
    <span class="song-value">${esc(value)}</span>
  </button></li>`;
}

function trackDetails(t) {
  const seconds = Math.floor(t.total_time_ms/1000);
  const fields = {
    Artist:t.artist, Album:t.album, Genre:t.genre, Year:t.year || "—",
    Duration:Math.floor(seconds/60)+":"+String(seconds%60).padStart(2,"0"),
    Rating:stars(t.rating), Plays:fmt(t.play_count), Skips:fmt(t.skip_count),
    "Last played":date(t.play_date), Added:date(t.date_added)
  };
  return `<div class="track-detail"><h3>${esc(t.title || "Untitled")}</h3>
    <dl>${Object.entries(fields).map(([name,value]) =>
      `<div><dt>${name}</dt><dd>${esc(value || "—")}</dd></div>`).join("")}</dl></div>`;
}

function rail(n,total,neutral=false) {
  return `<span class="track ${neutral?"neutral":""}"><i style="width:${percent(n,total)}"></i></span>`;
}

export function mountOverview(data,{header,statistics},inspectTrack,inspectArtist) {
  const library = buildLibrary(data);
  const {Tracks:tracks,Albums:albums,Artists:artists,Genres:genres} = library;
  const tabs = [...Object.keys(library),"Playlists"];
  const total = statistics.total_plays;
  const stats = $("stats"), dashboard = $("dashboard");
  $("totals").textContent = [duration(statistics.duration_ms),
    (sum(tracks,"size_bytes")/1e9).toFixed(1)+" GB", count(total,"play")].join(" · ");
  stats.innerHTML = tabs.map(tab => `<button role="tab" id="tab-${tab}" aria-controls="dashboard">
    ${tab}<b>${fmt(library[tab]?.length ?? header.counts.playlists)}</b></button>`).join("");

  let tab, view, history, rows, actions;
  function openTab(index) {
    tab = tabs[index];
    history = [];
    view = {page:0,mode:0};
    for (const [i,button] of Array.from(stats.children).entries()) {
      button.setAttribute("aria-selected",i===index);
      button.tabIndex = i===index ? 0 : -1;
    }
    dashboard.setAttribute("aria-labelledby","tab-"+tab);
    render();
  }
  for (const [i,button] of Array.from(stats.children).entries()) {
    button.onclick = () => openTab(i);
    button.onkeydown = e => {
      const index = {ArrowLeft:(i+tabs.length-1)%tabs.length,ArrowRight:(i+1)%tabs.length,
        Home:0,End:tabs.length-1}[e.key];
      if (index===undefined) return;
      e.preventDefault();
      stats.children[index].focus();
      openTab(index);
    };
  }

  function drill(next) {
    view.scroll = $("ranking").scrollTop;
    view.sideScroll = $("insights").scrollTop;
    if (!view.track) history.push(view);
    view = next.track ? {...view,...next,sideScroll:0} : {mode:0,page:0,...next};
    render();
    $(next.track ? "inspect" : "back").focus({preventScroll:true});
  }
  function closeDetails() {
    if (view.track) view = history.pop();
  }
  function action(handler) {
    return `data-action="${actions.push(handler)-1}"`;
  }
  function filter(label,items,content,css="rating") {
    const active = view.filter?.label===label;
    const toggle = action(index => {
      view.sideScroll = $("insights").scrollTop;
      view.filter = active ? null : {label,items};
      view.page = view.scroll = 0;
      render();
      dashboard.querySelector(`[data-action="${index}"]`)?.focus({preventScroll:true});
    });
    return `<button class="${css}" ${toggle} aria-pressed="${active}" ${items.length?"":"disabled"}>${content}</button>`;
  }
  function bar(label,items,base,caption=label,neutral=false) {
    return filter(label,items,`<span>${caption}</span>${rail(items.length,base,neutral)}<span>${fmt(items.length)}</span>`);
  }
  function metric(label,value) {
    return `<div class="metric"><b>${value}</b>${label}</div>`;
  }
  function ratings(items) {
    const unusual = items.filter(t => t.rating && !standard(t.rating));
    return `<div class="ratings">${[100,80,60,40,20,0].map(score =>
      bar(stars(score),items.filter(t => t.rating===score),items.length,
        score ? `<span class="stars" aria-label="${score/20} stars">${stars(score)}</span>` : "Unrated",!score)
    ).join("")}${unusual.length ? bar("Nonstandard",unusual,items.length,"Nonstandard",true) : ""}</div>`;
  }

  function trackStats() {
    const unplayed = tracks.filter(never.include);
    return `<div class="metrics">${metric("Total plays",fmt(total))}
      ${filter("Never Played",unplayed,metric("Never played",fmt(unplayed.length)+
        " <small>"+percent(unplayed.length,tracks.length)+"</small>"),"metric-filter")}</div>
      <h3>Track Ratings</h3>${ratings(tracks)}`;
  }
  function albumStats() {
    const multi = albums.filter(g => g.tracks.length>1);
    return `<div class="bars wide">
      ${bar("All tracks played",multi.filter(g => g.played===g.tracks.length),albums.length)}
      ${bar("Partially played",multi.filter(unfinished),albums.length)}
      ${bar("Never played",multi.filter(g => !g.played),albums.length)}
      ${bar("Single-track albums",albums.filter(g => g.tracks.length===1),albums.length,"Single-track albums",true)}
      </div><h3>Album Ratings</h3>${ratings(albums)}`;
  }
  function artistStats() {
    const ranked = artists.filter(plays.include).sort(byPlays);
    const missing = tracks.filter(t => !t.artist.trim());
    const buckets = [["1 track",1,1],["2–5 tracks",2,5],["6–20 tracks",6,20],["21+ tracks",21,Infinity]];
    return `<div class="bars wide">${[5,10].map(n => {
      const top = ranked.slice(0,n);
      const nplays = sum(top,"play_count");
      const label = "Top "+n+" artists";
      return filter(label,top,`<span>${label}</span>${rail(nplays,total)}<span>${percent(nplays,total)}</span>`);
    }).join("")}
    ${bar("Never played",artists.filter(never.include),artists.length)}
    </div><h3>Tracks per Artist</h3><div class="ratings">
    ${buckets.map(([label,min,max]) =>
      bar(label,artists.filter(g => g.tracks.length>=min && g.tracks.length<=max),artists.length)).join("")}
    </div>${missingLink("No artist",missing)}`;
  }

  function missingLink(label,items) {
    return items.length ? `<button class="text-action" ${action(() => drill({group:{title:label,tracks:items}}))}>
      ${label} · ${count(items.length,"track")} ›</button>` : "";
  }
  function genreStats() {
    const top = [...genres].sort(byPlays).slice(0,5);
    return `<div class="legend"><span>Track share</span><span>Play share</span></div>
      <div class="comparisons">${top.map(g =>
        `<button class="compare" ${action(() => drill({group:g}))}>
          <b class="truncate">${esc(g.title)}</b>
          ${rail(g.tracks.length,tracks.length,true)}<span>${percent(g.tracks.length,tracks.length)}</span>
          ${rail(g.play_count,total)}<span>${percent(g.play_count,total)}</span></button>`
      ).join("") || '<span class="muted">No tagged genres</span>'}</div>
      ${missingLink("No genre",tracks.filter(t => !t.genre.trim()))}`;
  }
  function groupStats(g) {
    const nplays = sum(g.tracks,"play_count");
    const played = g.tracks.filter(t => t.play_count).length;
    const releases = g.albumIds ? albums.filter(a => g.albumIds.has(a.id)).sort(byName) : [];
    return `<div class="metrics">${metric("Tracks",fmt(g.tracks.length))}${metric("Plays",fmt(nplays))}</div>
      <div class="group-info">${esc(g.artist || "")}
      ${g.id ? `<div>${stars(g.rating)} ${g.rating && g.source ? "· "+g.source+" rating" : ""}</div>` : ""}
      <div>${duration(sum(g.tracks,"total_time_ms"))} · ${fmt(played)} of ${fmt(g.tracks.length)} tracks played</div>
      ${rail(played,g.tracks.length)}</div>
      ${releases.length ? `<h3>Albums</h3><div class="releases">${releases.map(a =>
        `<button ${action(() => drill({group:a}))}>${esc(a.title)} ›</button>`).join("")}</div>`
        : `<h3>Track Ratings</h3>${ratings(g.tracks)}`}`;
  }
  function insights() {
    const {group,track} = view;
    if (track) return ["Track Details",trackDetails(track)];
    if (group) return [group.title,groupStats(group)];
    switch (tab) {
      case "Tracks": return ["Listening Stats",trackStats()];
      case "Albums": return ["Album Listening",albumStats()];
      case "Artists": return ["Listening Distribution",artistStats()];
      case "Genres": return ["Top Genres by Plays",genreStats()];
    }
  }

  function render() {
    actions = [];
    if (tab==="Playlists") {
      dashboard.innerHTML = '<section class="panel placeholder"><h3>Playlists</h3><span class="muted">In progress</span></section>';
      return;
    }
    const {group,track,page,mode,filter:current} = view;
    const modes = group ? (group.id ? [trackOrder,allTracks,added] : [allTracks,added]) : rankings[tab];
    const ranking = modes[mode];
    const items = group?.tracks || library[tab];
    rows = current ? [...current.items].sort(byPlays)
      : items.filter(ranking.include || (() => true)).sort(ranking.sort);
    const start = page*PAGE;
    const [title,content] = insights();
    const back = history.length ? '<button id="back" class="text-action">← Back</button>' : "";
    const selector = current
      ? `<button id="clear" class="truncate" aria-label="Clear filter: ${current.label}">${current.label} ×</button>`
      : `<select id="sort" aria-label="Ranking">${modes.map((opt,i) =>
          `<option value="${i}" ${mode===i?"selected":""}>${opt.label}</option>`).join("")}</select>`;
    const list = rows.slice(start,start+PAGE).map((item,i) =>
      song(item,start+i,(current ? plays : ranking).value(item))).join("");
    const pager = `<div class="pager">
      <span aria-live="polite">${rows.length ? fmt(start+1)+"–"+fmt(Math.min(start+PAGE,rows.length))+" of " : ""}${fmt(rows.length)}</span>
      <button id="prev" aria-label="Previous page" ${page?"":"disabled"}>‹</button>
      <button id="next" aria-label="Next page" ${start+PAGE<rows.length?"":"disabled"}>›</button>
    </div>`;
    dashboard.innerHTML = `<section class="panel popular">
      <div class="heading">${back}${selector}${pager}</div>
      <ol id="ranking">${list || '<li class="muted">No matching entries</li>'}</ol>
    </section>
    <section class="panel listening">
      <div class="heading"><h3 class="truncate" title="${esc(title)}">${esc(title)}</h3>
        ${track ? '<button id="inspect" class="text-action">Inspect ↗</button>' : ""}</div>
      <div id="insights">${content}</div>
    </section>`;
    if (track) {
      const selected = rows.indexOf(track);
      $("ranking").querySelector(`[data-row="${selected}"]`)?.setAttribute("aria-current","true");
    }
    $("ranking").scrollTop = view.scroll || 0;
    $("insights").scrollTop = view.sideScroll || 0;
  }

  dashboard.onchange = e => {
    if (e.target.id==="sort") {
      closeDetails();
      view = {...view,page:0,mode:Number(e.target.value),scroll:0};
      render();
      $("sort").focus({preventScroll:true});
    }
  };
  dashboard.onclick = e => {
    const button = e.target.closest("button");
    if (!button) return;
    const {row,action} = button.dataset;
    if (action!==undefined) {
      actions[action](action);
      return;
    }
    if (row!==undefined) {
      const item = rows[row];
      if (tab==="Artists" && !view.group && item.section!==undefined) {
        inspectArtist(item);
        return;
      }
      drill(item.tracks ? {group:item} : {track:item});
      return;
    }
    switch (button.id) {
      case "inspect": inspectTrack(view.track); return;
      case "back": view = history.pop(); break;
      case "clear":
        closeDetails();
        view.filter = null;
        view.page = view.scroll = 0;
        break;
      case "prev": case "next":
        closeDetails();
        view.page += button.id==="next" ? 1 : -1;
        view.scroll = 0;
        break;
      default: return;
    }
    render();
    ($(button.id) || $("sort") || $("clear"))?.focus({preventScroll:true});
  };
  openTab(0);
}
