"use strict";

const $ = id => document.getElementById(id);
const storagePrefix = "solo-handicap-up.v1.";
const scheduleProfileKey = storagePrefix + "schedule-profile";
function catalogue() {
  const entries = new Map(STARTER_LESSONS.map(item => [item.id,item]));
  for (const source of [window.HANDI_SOOP_LESSONS || [], window.HANDI_HISTORY || [], window.HANDI_ARCHIVE?.lessons || []]) {
    for (const item of source) {
      const previous = entries.get(item.id);
      entries.set(item.id, previous ? {
        ...previous, ...item,
        shots: unique([...previous.shots, ...item.shots]),
        topics: unique([...previous.topics, ...item.topics]),
        caption: item.caption || previous.caption
      } : item);
    }
  }
  return entries;
}
let starter = catalogue();
const lessonFiles = ["history.js","archive.js","soop-lessons.js"];
let lessonRequest;
let attemptedLessons = false;
let finishedLessonRead = false;
let completeLessonRead = false;
function lessonRoute(route) {
  return ["short","long","saved"].includes(route);
}
function readScript(file, refresh=false) {
  return new Promise(resolve=>{
    const script=document.createElement("script");
    script.src=file+(refresh?"?refresh="+Date.now():"");
    for(const type of ["load","error"])script.addEventListener(type,()=>{script.remove();resolve(type==="load");},{once:true});
    document.head.append(script);
  });
}
function readLessons(refresh=false) {
  if(lessonRequest)return lessonRequest;
  attemptedLessons=true;
  lessonRequest=Promise.all(lessonFiles.map(file=>readScript(file,refresh))).then(results=>{
    finishedLessonRead=true;completeLessonRead=results.every(Boolean);starter=catalogue();loadLibrary();
    if(lessonRoute(page()))render();
    if(!refresh && results.every(Boolean) && navigator.serviceWorker && location.protocol!=="file:"){
      navigator.serviceWorker.ready.then(reg=>reg.active?.postMessage("cache-loaded-lessons")).catch(()=>{});
    }
    return results.every(Boolean);
  }).finally(()=>{lessonRequest=null;});
  return lessonRequest;
}
const videoIdPattern = /^(?:[\w-]{11}|soop:\d+)$/;
const systemTags = window.HANDI_SYSTEM_TAGS || {};
const systemSearch = new Map();
for (const [label, variants] of Object.entries(systemTags)) {
  for (const term of [label, ...variants]) {
    const key = flat(term);
    systemSearch.set(key, label);
    if (!key.endsWith("시스템") && !key.endsWith("system")) {
      systemSearch.set(key+"시스템", label);
      systemSearch.set(key+"system", label);
    }
  }
}
const aliases = {
  ...systemTags,
  "뒤돌리기":["뒤돌","뒤돌려치기"], "앞돌리기":["앞돌","앞돌려치기"],
  "옆돌리기":["옆돌","옆돌려치기","제각돌리기"], "빗겨치기":["비껴치기"],
  "두께":["두껍","두껍게","얇게","두터운"], "키스 피하기":["키스"],
  "스트로크":["스트록"], "긴각":["길게"], "짧은각":["짧게"],
  "무회전":["노잉글리시","노잉글리쉬","무시네루"], "당점":["팁"], "쿠션에 붙은 공":["쿠션에붙은"], "속도":["스피드"],
  "기본기":["기본","기초"], "뱅크샷":["뱅크","뱅킹샷"]
};
const selection = {channel:"", shots:new Set(), topics:new Set(), q:"", savedFormat:null, order:"latest", channelOrder:"name"};
let lessons, saved, noticeTimer;
const labelCollator = new Intl.Collator("ko", {numeric:true, sensitivity:"base"});
const labelKey = name => name.normalize("NFKC").replace(/^[^\p{L}\p{N}]+/u,"");
function subscriberRecord(videos) {
  const youtube = videos.filter(video => !video.id.startsWith("soop:"));
  if (!youtube.length) return null;
  const stats = window.HANDI_CHANNEL_STATS || {};
  const ids = new Set(youtube.map(video => video.channelId).filter(Boolean));
  const records = ids.size ? [...ids].map(id => stats[id]) :
    Object.values(stats).filter(record => record.name === youtube[0].channel);
  return records.length === 1 ? records[0] : undefined;
}

function subscriberLabel(record) {
  if (record === null) return "";
  if (record?.hidden) return "YouTube 구독자 비공개";
  return Number.isSafeInteger(record?.count) ? "YouTube 구독자 " + record.count.toLocaleString("ko-KR") + "명" + (record.checked ? " · "+record.checked+" 기준" : " · 이전 확인값") : "YouTube 구독자 수 미확인";
}

function topLessons(items) {
  return items.filter(item => Number.isSafeInteger(item.views) && item.views >= 0)
    .sort((a,b) => b.views - a.views || (b.published || "").localeCompare(a.published || "") || a.id.localeCompare(b.id))
    .slice(0,100);
}

function openLessonRanking(format, items) {
  const ranked = topLessons(items);
  $("toolsTitle").textContent = (format === "short" ? "숏폼" : "롱폼") + " 조회수 TOP 100";
  const list = element("ol","rankedLessons");
  for (const item of ranked) {
    const row = element("li");
    const entry = element("div","rankEntry");
    const preview = element("div","rankPreview");
    const cover = watchLink(item,"cover");
    const img = element("img");
    img.alt = ""; img.width = 320; img.height = 180;
    img.loading = list.childElementCount < 6 ? "eager" : "lazy";
    const candidates = [thumbnail(item.id), item.thumbnailUrl];
    if (!item.id.startsWith("soop:")) candidates.push("https://i.ytimg.com/vi/" + item.id + "/hqdefault.jpg");
    const urls = unique(candidates.filter(url => url && url !== "thumbs/hero-carom.webp"));
    function loadNext() {
      if (urls.length) img.src = urls.shift();
      else cover.replaceChildren(element("span","missingRankThumb","썸네일 미제공"));
    }
    img.onerror = loadNext;
    cover.append(img);
    loadNext();
    preview.append(cover,saveButton(item));
    const details = element("div","rankDetails");
    const tags = unique([...item.shots,...item.topics]);
    const meta = element("small");
    meta.append(lessonChannelLink(item), " · 조회수 " + item.views.toLocaleString("ko-KR") + "회");
    details.append(watchTitle(item),
      element("div","rankTags",tags.length ? tags.map(tag => "#"+tag).join(" ") : "등록된 태그 없음"),
      meta);
    entry.append(preview,details);
    row.append(entry);
    list.append(row);
  }
  $("toolsBody").replaceChildren(element("p","",ranked.length ? "전체 채널에서 확인된 조회수 기준 · " + ranked.length + "편" : "조회수가 확인된 영상이 없습니다."),list);
  $("lessonDialog").showModal();
  $("lessonDialog").scrollTop = 0;
}

function compareLabels(a,b) {
  const group = key => /^[가-힣ㄱ-ㅎㅏ-ㅣ\u1100-\u11ff]/u.test(key) ? 0 : /^[A-Za-z]/.test(key) ? 1 : 2;
  const x = labelKey(a), y = labelKey(b);
  return group(x)-group(y) || labelCollator.compare(x,y) || a.localeCompare(b,"ko",{sensitivity:"variant"});
}
function duration(seconds) {
  if (!Number.isSafeInteger(seconds) || seconds < 1) return "길이 미확인";
  const pad = n => String(n).padStart(2,"0");
  const mins = Math.floor(seconds / 60);
  return (mins >= 60 ? Math.floor(mins/60)+":"+pad(mins%60) : mins)+":"+pad(seconds%60);
}

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}
function button(text, className, handler, pressed) {
  const node = element("button", className, text);
  node.type = "button";
  node.onclick = handler;
  if (pressed !== undefined) node.setAttribute("aria-pressed", String(pressed));
  return node;
}
function notify(message) {
  $("notice").textContent = message;
  clearTimeout(noticeTimer);
  noticeTimer = setTimeout(() => { $("notice").textContent = ""; }, 3500);
}
function compareLessons(a,b) {
  if (selection.order === "views") {
    const aViews = Number.isSafeInteger(a.views) ? a.views : -1;
    const bViews = Number.isSafeInteger(b.views) ? b.views : -1;
    if (aViews !== bViews) return bViews - aViews;
  }
  return (b.published || "").localeCompare(a.published || "") || a.id.localeCompare(b.id);
}
function validLesson(item,id) {
  return item?.id === id && ["short","long"].includes(item.format) &&
    [item.title,item.channel,item.caption].every(value => typeof value === "string") &&
    [item.shots,item.topics].every(tags => Array.isArray(tags) && tags.every(t => typeof t === "string"));
}
let savedCopies = new Map();
function loadLibrary() {
  const videos = new Map(starter);
  saved = new Set();
  savedCopies = new Map();
  try {
    for (const key of Object.keys(localStorage)) {
      if (!key.startsWith(storagePrefix)) continue;
      const [kind,id] = key.slice(storagePrefix.length).split(".");
      if (!videoIdPattern.test(id)) continue;
      if (kind === "save") saved.add(id);
      if (kind !== "lesson") continue;
      try {
        const item = JSON.parse(localStorage.getItem(key));
        if (validLesson(item,id)) {
          const current=videos.get(id);
          const merged={...item,...current};
          if(item.tagReview==="manual")Object.assign(merged,{shots:item.shots,topics:item.topics,tagReview:"manual"});
          videos.set(id,merged);
        }
      } catch { /* Ignore an unreadable item; other lessons remain accessible. */ }
    }
    for (const id of saved) {
      const key = storagePrefix + "save." + id;
      try {
        const raw = localStorage.getItem(key);
        if (videos.has(id)) {
          if(completeLessonRead && raw!==null){
            const latest=JSON.stringify(videos.get(id));
            if(raw!==latest)localStorage.setItem(key,latest);
          }else if(raw && raw!=="1"){
            const copy=JSON.parse(raw);
            if(validLesson(copy,id))videos.set(id,copy);
          }
        } else {
          const copy = JSON.parse(raw);
          if (validLesson(copy,id)) savedCopies.set(id,copy);
        }
      } catch { /* Keep the bookmark even when the snapshot cannot be read or upgraded. */ }
    }
  } catch { notify("브라우저 저장소를 사용할 수 없습니다."); }
  lessons = [...videos.values()].sort(compareLessons);
}
function page() { return ["short","long","saved","ranking","schedule","news","social","tournaments","live"].includes(location.hash.slice(1)) ? location.hash.slice(1) : "short"; }
function selectedFormat() { return page() === "saved" ? selection.savedFormat : page(); }
function videoUrl(item) {
  if (/^soop:\d+$/.test(item.id)) return "https://vod.sooplive.com/player/" + item.id.slice(5);
  return "https://www.youtube.com/" + (item.format === "short" ? "shorts/" : "watch?v=") + item.id;
}
function thumbnail(id) {
  if (id.startsWith("soop:")) return (starter.get(id) || savedCopies.get(id))?.thumbnailUrl || "thumbs/hero-carom.webp";
  return starter.has(id) && !starter.get(id).remoteThumb ? "thumbs/" + id + ".jpg" : starter.get(id)?.thumbnailUrl || "https://i.ytimg.com/vi/" + id + "/hqdefault.jpg"; }
function flat(value) { return value.normalize("NFKC").toLowerCase().replace(/[\s~·_-]+/g,""); }
function unique(items) { return [...new Set(items)]; }
function clearFilters() {
  selection.year = "";
  selection.q = selection.channel = $("q").value = "";
  selection.shots.clear(); selection.topics.clear();
}
function matches(item, system) {
  if (selection.year && (item.published?.slice(0,4) || "pending") !== selection.year) return false;
  if (selection.channel && selection.channel !== item.channel) return false;
  for (const kind of ["shots","topics"]) {
    for (const tag of selection[kind]) if (!item[kind].includes(tag)) return false;
  }
  if (!selection.q) return true;
  if (system) return item.topics.includes(system);
  const tags = [...item.shots,...item.topics];
  const haystack = flat([item.title,item.channel,item.caption,...tags,...tags.flatMap(tag => aliases[tag] || [])].join(" "));
  return selection.q.trim().split(/\s+/).every(word => haystack.includes(flat(word)));
}
function toggleTag(kind,tag) {
  const active = selection[kind];
  if (active.has(tag)) active.delete(tag); else active.add(tag);
  render();
}
function filterRow(kind, label, tags) {
  const row = element("div","filterRow");
  const chips = element("div","chips");
  const ordered = [...tags].sort(compareLabels);
  for (const tag of ordered) chips.append(button(tag,"chip",() => toggleTag(kind,tag),selection[kind].has(tag)));
  if (ordered.length) row.append(element("strong","",label),chips);
  return row;
}
function bookmark(item) {
  try {
    const key = storagePrefix + "save." + item.id;
    if (saved.has(item.id)) localStorage.removeItem(key); else localStorage.setItem(key,JSON.stringify(item));
    loadLibrary(); render();
  } catch { notify("연습함을 저장할 수 없습니다. 브라우저 저장 설정을 확인하세요."); }
}
function prependVideoSource(title, url) {
  let host;
  try { host = new URL(url).hostname; } catch { return; }
  const youtube = /(^|\.)youtube\.com$/.test(host) || host === "youtu.be";
  const soop = /(^|\.)(sooplive\.com|afreecatv\.com)$/.test(host);
  if (!youtube && !soop) return;
  const icon = element("img","videoSourceIcon");
  icon.alt = icon.title = youtube ? "YouTube" : "SOOP";
  icon.src = youtube ? "thumbs/source-youtube.png" : "thumbs/source-soop.png";
  title.prepend(icon);
}

function watchTitle(item) {
  const link = watchLink(item);
  link.textContent = item.title;
  prependVideoSource(link,link.href);
  return link;
}

function watchLink(item,className) {
  const link = element("a",className);
  link.href = videoUrl(item); link.target = "_blank"; link.rel = "noopener noreferrer";
  link.setAttribute("aria-label", item.title + (item.id.startsWith("soop:") ? " · SOOP" : " · 유튜브") + "에서 보기 (새 창)");
  return link;
}
const phoneLessons = matchMedia("(max-width: 600px)");
function updateSaveButton(control) {
  const kept = saved.has(control.dataset.videoId);
  control.textContent = kept ? "★" : "☆";
  control.title = kept ? "연습함에서 빼기" : "연습함에 담기";
  control.setAttribute("aria-label",control.dataset.videoTitle + " · " + control.title);
  control.setAttribute("aria-pressed",String(kept));
}

function saveButton(item) {
  const control = button("","save",() => bookmark(item));
  control.dataset.videoId = item.id;
  control.dataset.videoTitle = item.title;
  updateSaveButton(control);
  return control;
}

function card(item) {
  const node = element("article","card");
  node.dataset.id = item.id;
  const cover = watchLink(item,"cover");
  const img = element("img"); img.alt = ""; img.loading = "lazy"; img.src = thumbnail(item.id);
  img.onerror = () => { img.hidden = true; };
  cover.append(img,element("span","duration",duration(item.seconds)));
  const save = saveButton(item);
  const info = element("div","info");
  const heading = element("h3");
  heading.append(watchTitle(item));
  const tags = element("div","tags");
  for (const kind of ["shots","topics"]) for (const tag of item[kind]) tags.append(button("#"+tag,"tag",() => toggleTag(kind,tag)));
  const meta = element("div","metadata");
  const date = element("time","",item.published ? item.published.replaceAll("-",".") : "게시일 미확인");
  if (item.published) date.dateTime = item.published;
  const views = element("span","",Number.isSafeInteger(item.views) ? "조회수 "+item.views.toLocaleString("ko-KR")+"회" : item.metricsStatus==="noResult" ? "조회수 · 원본 조회 불가" : item.metricsStatus==="missingFields" ? "조회수 미제공" : "조회수 미확인");
  if (Number.isSafeInteger(item.views) && item.viewsChecked) views.title = "조회수 확인 "+item.viewsChecked.slice(0,10);
  if (Number.isSafeInteger(item.views) && item.viewsStatus){
    views.append(" (이전 확인값"+(item.viewsChecked?" · "+item.viewsChecked.slice(0,10):"")+")");
  }
  if (!Number.isSafeInteger(item.views) && item.apiStatsAttempt && item.metricsStatus) {
    const checked=element("time","",item.apiStatsAttempt.slice(0,10).replaceAll("-",".")+" 확인");
    checked.dateTime=item.apiStatsAttempt.slice(0,10);
    views.append(" (",checked,")");
  }
  meta.append(date,views);
  info.append(heading,meta,tags);
  const evidence=item.thumbnailEvidence;
  if(evidence?.tags?.length && /^https:\/\/[^/]+\.ytimg\.com\//i.test(evidence.url)){
    info.append(sourceLink("썸네일 근거 · "+evidence.tags.map(t=>"#"+t).join(" "),evidence.url,"subtle"));
  }
  node.append(cover,save,info);
  return node;
}
function lessonChannelUrl(item) {
  if (/^soop:\d+$/.test(item.id)) {
    return /^[A-Za-z0-9_]+$/.test(item.stationId || "") ? "https://www.sooplive.com/station/" + item.stationId : "";
  }
  return /^[\w-]{11}$/.test(item.id) && /^UC[\w-]{22}$/.test(item.channelId || "")
    ? "https://www.youtube.com/channel/" + item.channelId : "";
}

function lessonChannelLink(item, label = item.channel) {
  const url = lessonChannelUrl(item);
  if (!url) return document.createTextNode(label);
  const platform = item.id.startsWith("soop:") ? "SOOP" : "YouTube";
  const link = sourceLink(label,url,"lessonChannel");
  link.title = item.channel + " · " + platform + " 채널 열기 (새 창)";
  link.setAttribute("aria-label",link.title);
  return link;
}

function channelHeading(name, videos) {
  const heading = element("h3");
  const channels = new Map();
  for (const video of videos) {
    const url = lessonChannelUrl(video);
    if (url) channels.set(url,video);
  }
  if (!channels.size) heading.textContent = name;
  for (const item of channels.values()) {
    const link = lessonChannelLink(item,name);
    if (channels.size > 1) {
      const platform = item.id.startsWith("soop:") ? "SOOP" : "YouTube";
      link.append(element("span","channelPlatform",platform));
    }
    heading.append(link);
  }
  return heading;
}

function channelShelf(name, videos, position, subscriber) {
  const section = element("section","shelf");
  const label = element("div","shelfLabel");
  const mark = element("span","monogram",Array.from(labelKey(name))[0] || "•");
  mark.setAttribute("aria-hidden","true");
  const heading = channelHeading(name,videos);
  const caption = element("div","channelCopy");
  caption.append(heading,element("small","","레슨 "+videos.length+"개"));
  const subscribers = subscriberLabel(subscriber);
  if (subscribers) caption.append(element("small","subscribers",subscribers));
  label.append(mark,caption);
  const row = element("div","strip");
  row.dataset.channel = name;
  row.setAttribute("aria-label",name+" 레슨, "+(selection.order==="views" ? "조회수 높은 순" : "게시일 최신순"));
  row.setAttribute("role","region");
  if (phoneLessons.matches) {
    const size = 6;
    const lastPage = Math.ceil(videos.length / size) - 1;
    let current = Math.min(position?.page || 0,lastPage);
    const controls = element("div","arrows");
    const prev = button("‹","",()=>show(current-1)), next = button("›","",()=>show(current+1));
    prev.setAttribute("aria-label",name+" 이전 영상");
    next.setAttribute("aria-label",name+" 다음 영상");
    const range = caption.querySelector("small");
    range.setAttribute("aria-live","polite");
    function show(pageIndex) {
      current = pageIndex;
      row.dataset.page = current;
      const start = current*size;
      const batch = videos.slice(start,start+size);
      row.replaceChildren(...batch.map(card));
      if (lastPage) range.textContent = (start+1)+"–"+(start+batch.length)+" / "+videos.length+"개";
      prev.disabled = current===0;
      next.disabled = current===lastPage;
    }
    controls.append(prev,next);
    if (lastPage) label.append(controls);
    show(current);
    section.append(label,row);
    return section;
  }
  const offset = position?.left || 0;
  row.tabIndex = 0;
  let drawn=0;
  function appendCards(){
    const batch=videos.slice(drawn,drawn+16);
    row.append(...batch.map(card));drawn+=batch.length;
  }
  appendCards();
  const controls = element("div","arrows");
  const step = direction => row.scrollBy({left:direction*row.clientWidth*0.85,behavior:matchMedia("(prefers-reduced-motion: reduce)").matches?"instant":"smooth"});
  const prev = button("‹","",()=>step(-1)), next = button("›","",()=>step(1));
  prev.setAttribute("aria-label",name+" 이전 영상");
  next.setAttribute("aria-label",name+" 다음 영상");
  controls.append(prev,next); label.append(controls);
  const update = () => {
    if(drawn<videos.length && row.scrollLeft+row.clientWidth*1.75>=row.scrollWidth)appendCards();
    const max = row.scrollWidth-row.clientWidth;
    controls.hidden = max < 2;
    prev.disabled = row.scrollLeft < 2;
    next.disabled = row.scrollLeft >= max-2;
  };
  row.onscroll = update;
  rowObserver.observe(row);
  row.updateControls = update;
  section.append(label,row);
  if (offset) requestAnimationFrame(()=>{
    while(drawn<videos.length && row.scrollWidth>0 && row.scrollWidth<offset+row.clientWidth)appendCards();
    row.scrollLeft=offset;
  });
  return section;
}
const rowObserver = new ResizeObserver(entries=>entries.forEach(({target})=>target.updateControls?.()));
let lastLayout = "";
function render() {
  if ($("lessonDialog").open) {
    $("toolsBody").querySelectorAll(".rankedLessons .save").forEach(updateSaveButton);
  }
  const route = page();
  const library = route === "saved"
    ? [...lessons.filter(item=>saved.has(item.id)), ...savedCopies.values()].sort(compareLessons)
    : lessons;
  const counts={short:0,long:0};
  if(route==="saved" && finishedLessonRead){
    for(const row of library)counts[row.format]++;
    if(!selection.savedFormat)selection.savedFormat=counts.short || !counts.long?"short":"long";
  }
  const format = selectedFormat();
  if(route!=="schedule")renderPinnedEvents(route);
  const items = library.filter(item => item.format === format);
  const name = format === "short" ? "숏폼" : "롱폼";
  $("shelfTitle").textContent = route === "saved" ? "내 연습함" : name + " 레슨관";
  $("savedCount").textContent = saved.size;
  for (const link of document.querySelectorAll("nav a")) {
    if (link.hash === "#"+route) link.setAttribute("aria-current","page"); else link.removeAttribute("aria-current");
  }
  const brief = ["ranking","schedule","news","social"].includes(route);
  const broadcast = route==="tournaments" || route==="live";
  $("library").hidden = $("sync").hidden = $("find").hidden = brief || broadcast;
  $("briefing").hidden = !brief;
  tournamentFeed.open(broadcast ? (route==="live" ? "live" : "archive") : "");
  if (broadcast) { document.querySelector(".hero").hidden = true; return; }
  if (brief) {

    document.querySelector(".hero").hidden = true;
    showBriefing(route);
    return;
  }
  if(!attemptedLessons)readLessons().then(ok=>{if(!ok)notify("일부 레슨을 불러오지 못했습니다. 페이지를 새로고침해 다시 시도해 주세요.");});
  $("count").classList.toggle("lessonTotals", finishedLessonRead);
  if(!finishedLessonRead){
    $("cards").replaceChildren();
    $("shelfTitle").textContent=route==="saved"?"내 연습함":name+" 레슨관";
    $("count").textContent="레슨 목록을 불러오는 중입니다.";
    $("heroMeta").textContent="";
    document.querySelector(".hero").hidden=route==="saved";
    return;
  }
  $("lessonActions").hidden = route === "saved";
  $("showLessonRanking").onclick = () => openLessonRanking(format,items);
  $("formats").hidden = route !== "saved";
  $("formats").replaceChildren(...["short","long"].map(f => button((f === "short" ? "숏폼 " : "롱폼 ")+counts[f]+"편","chip",() => {
    selection.savedFormat = f; clearFilters(); render();
  },f === format)));
  const channelOrder = route === "saved" ? "name" : selection.channelOrder;
  $("channelOrderLabel").hidden = route === "saved";
  $("channelOrder").value = channelOrder;
  const byChannel = new Map();
  for (const item of items) {
    if (!byChannel.has(item.channel)) byChannel.set(item.channel,[]);
    byChannel.get(item.channel).push(item);
  }
  const metrics = new Map();
  for (const [name,videos] of byChannel) {
    const subscriber = subscriberRecord(videos);
    const latest = videos.reduce((date,video) => video.published > date ? video.published : date,"");
    metrics.set(name,{subscriber,latest});
  }
  const channels = [...byChannel.keys()].sort((a,b) => {
    const left = metrics.get(a), right = metrics.get(b);
    if (channelOrder === "subscribers") {
      const difference = (right.subscriber?.count ?? -1) - (left.subscriber?.count ?? -1);
      if (difference) return difference;
    }
    if (channelOrder === "upload" && left.latest !== right.latest) return right.latest.localeCompare(left.latest);
    return compareLabels(a,b);
  });
  if (selection.channel && !channels.includes(selection.channel)) selection.channel = "";
  const system = systemSearch.get(flat(selection.q.trim().replace(/^#/, "")));
  const filtered = items.filter(item => matches(item, system));
  {
    const choices = element("select"); choices.setAttribute("aria-label","유튜버 선택");
    choices.append(new Option("전체 유튜버 ("+channels.length+"개 채널)",""));
    for (const c of channels) choices.append(new Option(c+" ("+byChannel.get(c).length+")",c));
    choices.value = selection.channel; choices.onchange = () => { selection.channel=choices.value; render(); };
    $("channels").replaceChildren(choices);
  }
  const years = items.map(i => i.published?.slice(0,4)).filter(Boolean);
  $("year").replaceChildren(new Option("전체 연도",""),...unique(years).sort().reverse().map(y => new Option(y+"년 ("+years.filter(v=>v===y).length+")",y)));
  if (years.length < items.length) $("year").append(new Option("게시일 미확인 ("+(items.length-years.length)+")","pending"));
  $("year").value = selection.year || "";
  const shots = unique([...items.flatMap(item => item.shots), ...selection.shots]);
  const topics = unique([...items.flatMap(item => item.topics), ...selection.topics]);
  $("filters").replaceChildren(
    filterRow("shots", "샷 종류", shots),
    filterRow("topics", "연습 주제", topics.filter(tag => !systemTags[tag])),
    filterRow("topics", "시스템별", topics.filter(tag => systemTags[tag]))
  );
  const groups = new Map();
  for (const item of filtered) {
    if (!groups.has(item.channel)) groups.set(item.channel,[]);
    groups.get(item.channel).push(item);
  }
  $("heroMeta").textContent = unique(lessons.map(i=>i.channel)).length+"개 채널 · "+lessons.length+"개 레슨";
  document.querySelector(".hero").hidden = route === "saved";
  $("count").textContent = groups.size+"개 채널 · "+filtered.length+"개 레슨　/　"+$("channelOrder").selectedOptions[0].textContent;
  $("lessonOrder").value = selection.order;
  const key = JSON.stringify([route,format,selection.order,selection.channel,selection.q,selection.year,...selection.shots,"/",...selection.topics]);
  const offsets = new Map();
  if (key===lastLayout) for (const row of $("cards").querySelectorAll(".strip")) {
    offsets.set(row.dataset.channel,{left:row.scrollLeft,page:Number(row.dataset.page)||0});
  }
  lastLayout = key;
  rowObserver.disconnect();
  $("cards").className = format;
  $("cards").replaceChildren(...channels.filter(c=>groups.has(c)).map(c=>channelShelf(c,groups.get(c),offsets.get(c),metrics.get(c).subscriber)));
  $("reset").hidden = !(selection.q || selection.channel || selection.year || selection.shots.size || selection.topics.size);
  $("empty").hidden = !!filtered.length;
  $("empty").textContent = route === "saved" && !items.length ? "저장한 "+name+" 레슨이 없습니다. 영상의 별을 눌러 연습함에 담으세요." : "조건에 맞는 레슨이 없습니다. 검색어나 필터를 바꿔보세요.";
}
$("toolsClose").onclick = () => $("lessonDialog").close();
$("q").oninput = () => { selection.q = $("q").value; render(); };
$("channelOrder").onchange = event => {
  selection.channelOrder = event.target.value;
  render();
};
$("lessonOrder").onchange = event => {
  selection.order = event.target.value;
  lessons.sort(compareLessons);
  render();
};
$("reset").onclick = () => { clearFilters(); render(); };
$("heroAction").onclick = () => $("library").scrollIntoView({block:"start"});
$("find").onclick = event => {event.preventDefault(); $("q").focus(); $("library").scrollIntoView({block:"start"});};
window.addEventListener("hashchange",() => {
  if(page()==="saved")selection.savedFormat=null;
  clearFilters();
  if (page()==="schedule") restoreScheduleProfile();
  render();
});
window.addEventListener("storage",event => {
  if (event.key!==null && !event.key.startsWith(storagePrefix)) return;
  if (page()==="schedule" && (event.key===scheduleProfileKey || event.key===null)) restoreScheduleProfile();
  loadLibrary(); render();
});
$("year").onchange = () => { selection.year=$("year").value; render(); };
const stamp = value => new Intl.DateTimeFormat("ko-KR",{timeZone:"Asia/Seoul",month:"short",day:"numeric",hour:"2-digit",minute:"2-digit",hour12:false}).format(new Date(value));
function collectionHealth(info,hours) {
  const display = value => value ? stamp(value) : "기록 대기";
  const overdue = Date.now()-Date.parse(info?.scheduled || info?.since) > hours*2*3600000;
  return "마지막 예약 실행 "+display(info?.scheduled)+" · 전체 출처 수집 성공 "+display(info?.success)
    +(info?.partial ? " · 최근 수집 일부 지연" : "")+(overdue ? " · 예약 실행 지연" : "");
}
async function checkSchedule(){
  const control=$("checkSchedule"), out=$("scheduleDiagnosis");
  control.disabled=true;
  out.textContent="GitHub 조회 중…";
  const repo="https://api.github.com/repos/kimbbiru/handi-up";
  async function read(path,raw=false){
    const res=await fetch(repo+path,{cache:"no-store",signal:AbortSignal.timeout(12000),
      headers:{Accept:raw?"application/vnd.github.raw+json":"application/vnd.github+json"}});
    if(!res.ok)throw new Error("HTTP "+res.status);
    return raw?res.text():res.json();
  }
  try{
    const branch=(await read("")).default_branch;
    const workflows=[["수집","refresh.yml"],["대회·LIVE","broadcasts.yml"],["예약 진단","schedule-diagnostic.yml"]];
    const results=await Promise.allSettled(workflows.map(async ([label,file])=>{
      const path="/actions/workflows/"+file;
      const ref=encodeURIComponent(branch);
      const [flow,events,config]=await Promise.all([read(path),read(path+"/runs?event=schedule&per_page=1&branch="+ref),
        read("/contents/.github/workflows/"+file+"?ref="+ref,true)]);
      const expressions=[...config.matchAll(/^\s*-\s*cron:\s*['"]([^'"]+)['"]/gm)].map(match=>match[1]);
      const row=element("p","",label+" · "+(flow.state==="active"?"활성":flow.state)+" · ");
      const run=events.workflow_runs[0];
      if(run)row.append(sourceLink("최근 예약 "+stamp(run.created_at)+" ↗",run.html_url));
      else row.append("예약 실행 기록 없음");
      row.append(" · 예약 이력 "+events.total_count+"건 · ",sourceLink("기본 브랜치 예약식 ↗","https://github.com/kimbbiru/handi-up/blob/"+ref+"/.github/workflows/"+file));
      if(expressions.length)row.append(element("small","subtle"," UTC "+expressions.join(" / ")));
      if(run && file!=="schedule-diagnostic.yml"){
        const labels={success:"성공",skipped:"건너뜀",failure:"실패",cancelled:"취소",in_progress:"진행 중",queued:"대기",waiting:"대기",pending:"대기",timed_out:"시간 초과"};
        try{
          const {jobs}=await read("/actions/runs/"+run.id+"/jobs?per_page=100");
          const build=jobs.find(job=>job.name==="build");
          const steps=build?.steps || [];
          const targets=[["레슨","Collect lessons from public YouTube feeds"],
            ["뉴스·랭킹·대회","Collect news, rankings and tournaments"],["SNS","Collect public billiards social posts"]];
          const state=item=>item ? (labels[item.conclusion || item.status] || item.conclusion || item.status) : "기록 대기";
          let details;
          if(file==="broadcasts.yml"){
            details=[["대회 다시보기","archive"],["LIVE","live"]].map(([label,name])=>label+" "+state(jobs.find(job=>job.name===name)));
          }else{
            details=targets.map(([name,step])=>name+" "+(build?.conclusion==="skipped"?"건너뜀":state(steps.find(s=>s.name===step))));
            details.push("배포 "+state(jobs.find(job=>job.name==="deploy")));
          }
          row.append(element("span","scheduleSteps"," · 최근 예약 작업 결과 · "+details.join(" · ")));
        }catch{
          row.append(" · 작업별 상태 조회 실패");
        }
      }
      return row;
    }));
    out.replaceChildren(element("p","","기본 브랜치 "+branch+" · "+stamp(Date.now())+" 조회 (한국시간)"),
      ...results.map((result,i)=>result.status==="fulfilled"?result.value:element("p","",workflows[i][0]+" · 조회 실패 · "+result.reason.message)));
  }catch(err){
    out.textContent="GitHub 예약 상태를 읽지 못했습니다. 위의 예약 실행 기록에서 확인할 수 있습니다. "+err.message;
  }finally{control.disabled=false;}
}
$("checkSchedule")?.addEventListener("click",checkSchedule);
function additionDetails(ids,kind){
  const panel=element("details","addedLessons"),list=element("ul");
  panel.append(element("summary","",kind+" "+ids.length.toLocaleString("ko-KR")+"편 보기"),list);
  let offset=0;
  const append=()=>{
    for(const id of ids.slice(offset,offset+20)){
      const row=element("li"),title=starter.get(id)?.title || id;
      const link = sourceLink(title,videoUrl(starter.get(id) || {id}));
      prependVideoSource(link,link.href);
      row.append(link);
      list.append(row);
    }
    offset=list.children.length;
    more.hidden=offset>=ids.length;
  };
  const more=button("다음 영상 더 보기","chip",append);
  panel.append(more);
  panel.ontoggle=()=>{if(panel.open && !offset)append();};
  return panel;
}
function syncDisplay() {
  const report = window.HANDI_UPDATES;
  const rows = report?.windows || [];
  const latest = rows[0];
  const count = n => "+" + n.toLocaleString("ko-KR") + "편";
  $("syncLine").textContent = latest ? stamp(latest.start)+" 구간 · 숏폼 "+count(latest.short)+" · 롱폼 "+count(latest.long) : "아직 집계된 기록이 없습니다.";
  $("syncDetail").textContent = "정기 수집은 한국시간 03:23 · 09:23 · 15:23 · 21:23입니다. 같은 6시간 구간의 재개분도 합산합니다.";
  const interval=6*3600000, offset=23*60000;
  const nextSlot=Math.floor((Date.now()-offset)/interval)*interval+interval+offset;
  $("syncDetail").textContent+=" 다음 정기 예약 "+stamp(nextSlot)+" (한국시간).";
  if(report?.lastRegularWindow){
    const slot=nextSlot-interval;
    const processed=Date.parse(report.lastRegularWindow)===slot;
    const record=rows.find(row=>Date.parse(row.start)===slot);
    const runs=record?.regularRuns;
    const label={schedule:"예약 실행",workflow_dispatch:"수동 실행",push:"코드 배포 시 실행"};
    $("syncDetail").textContent+=" "+stamp(slot)+" 정기 구간 · "+(processed?"수집 기록 있음":"수집 기록 대기")+".";
    if(runs){
      for(const [event,run] of Object.entries(runs)){
        if(label[event] && /^\d+$/.test(run.id))$("syncDetail").append(" ",sourceLink(label[event]+" "+stamp(run.checked)+" ↗","https://github.com/kimbbiru/handi-up/actions/runs/"+run.id));
      }
    }
  }
  if(report?.dedupSince)$("syncDetail").append(" "+stamp(report.dedupSince)+"부터 재수집된 영상 ID는 추가 편수에서 제외합니다.");
  const health=report?.menus?.lessons;
  $("lessonHealth").textContent = collectionHealth(health,6);
  const scheduledLink=$("scheduledRuns");
  if(scheduledLink){
    const exact=/^\d+$/.test(health?.scheduledRun);
    scheduledLink.href="https://github.com/kimbbiru/handi-up/actions/"+(exact?"runs/"+health.scheduledRun:"workflows/refresh.yml?query=event%3Aschedule");
    scheduledLink.textContent=exact?"마지막 레슨 예약 실행 상세 ↗":"GitHub 예약 실행 기록 ↗";
  }
  const feed=report?.atom;
  $("retryStatus").textContent = feed
    ? "YouTube 공개 피드 · 최근 확인 "+stamp(feed.checked)+" · 정상 "+feed.success+"개 · 지연 "+feed.errors+"개 · 형식 확인 대기 "+feed.pending+"편"
    : "YouTube 공개 피드 수집 전환 중 · 이전 기록을 표시합니다.";
  if (feed?.oauth?.status === "ok") {
    const o=feed.oauth;
    if (o.pendingChannels) $("retryStatus").textContent+=" · 업로드 목록 재확인 대기 "+o.pendingChannels+"곳";
    $("retryStatus").textContent+=" · 공개 업로드 목록 순회 완료 "+o.completed+"/"+o.channels+"곳 · 검색 "+o.searches+"페이지 · 영상 정보 갱신 "+o.refreshed+"편";
  } else if (feed?.oauth?.status && feed.oauth.status!=="off") {
    $("retryStatus").textContent+=" · YouTube 읽기 전용 조회 지연";
  } else if (feed?.history?.total) {
    const h=feed.history;
    $("retryStatus").textContent+=" · 보관한 영상 ID 중 확인 대기 "+h.remaining.toLocaleString("ko-KR")+"개 · 지난 과거 영상 확인에서 "+h.added+"편 추가"+(h.errors ? " · 조회 지연 "+h.errors+"개" : "");
  }
  const coverage=report?.coverage;
  const panel=$("coveragePanel");
  if(panel){
    panel.hidden=!coverage;
    if(coverage){
      const list=element("ul");
      const line=(label,r)=>{
        const states=Object.values(r.playlists || {});
        const missing=states.filter(s=>s==="unavailable").length;
        const ended=states.length?states.filter(s=>s==="ended").length:r.done;
        return element("li","",label+" · 종료 "+ended+"/"+r.total+" · 진행 "+r.started+" · 미시작 "+(r.total-ended-r.started-missing)+(missing?" · 미제공 "+missing:""));
      };
      for(const [year,r] of Object.entries(coverage.years))list.append(line(year+"년",r));
      const channels=element("details");
      channels.append(element("summary","","채널별 재생목록 "+coverage.channels.length+"곳"));
      const byChannel=element("ul");
      const states={ended:"종료",started:"진행 중",pending:"미시작",unavailable:"재생목록 미제공"};
      for(const r of [...coverage.channels].sort((a,b)=>compareLabels(a.name,b.name))){
        const entry=line(r.name,r);
        if(r.playlists){
          const parts=[["전체 업로드","uploads"],["숏폼","short"],["롱폼","long"]];
          entry.append(element("div","subtle",parts.map(([label,k])=>label+" "+(states[r.playlists[k]]||"미확인")).join(" · ")));
        }
        byChannel.append(entry);
      }
      channels.append(byChannel);
      const progress=coverage.progress || {};
      const messages=[];
      const discovery=feed?.oauth;
      if(discovery?.queries){
        const d=discovery, skipped=d.skips || {}, formats=d.formats || {};
        const details=element("details");
        details.append(element("summary","","YouTube 자동 수집 상세 · "+stamp(d.checked)));
        details.append(element("p","","읽기 전용 조회에서 숏폼 "+(formats.short||0)+"편 · 롱폼 "+(formats.long||0)+"편 추가 · 신규 채널 "+d.newChannels+"곳"));
        details.append(element("p","","업로드 목록 "+d.pages+"페이지 · 대회 다시보기 "+d.replayPages+"페이지 · 다시보기 확인 "+d.replayFound+"편 · 썸네일로 복구 "+d.recovered+"편"));
        details.append(element("p","","중복 "+(skipped.duplicate||0)+"건 · 레슨 근거 부족 "+(skipped.notLesson||0)+"건 · 비공개·방송 등 "+((skipped.notPublicOrStream||0)+(skipped.broadcast||0)+(skipped.unavailable||0))+"건 · 형식 판정 대기 "+(d.waitingFormat??"확인 중")));
        if(feed.history?.total)details.append(element("p","","보관 후보 "+feed.history.total+"편 중 미검토 "+feed.history.remaining+"편"));
        if(Array.isArray(d.promoted) && Number.isInteger(d.openCandidates)){
          details.append(element("p","","채널 직접 검색 "+d.channelQueries+"회 · 후보 조사 "+d.scannedChannels+"곳 · 추가 조사 대기 "+d.openCandidates+"곳 · 재생목록 검색 "+d.playlistQueries+"회"));
          details.append(element("p","","과거 후보 재검토 "+d.rechecked+"건 · 썸네일 판독 시도 "+d.ocrChecks+"건 · 형식 대조 "+d.formatChecks+"건 · 피드 대체 조회 "+d.fallbackPages+"건"));
          for(const [id,name] of d.promoted||[]){
            if(!/^UC[\w-]{22}$/.test(id))continue;
            const link=element("a","","신규 채널 · "+name+" ↗");
            link.href="https://www.youtube.com/channel/"+id;
            link.target="_blank"; link.rel="noopener noreferrer";
            const line=element("div"); line.append(link); details.append(line);
          }
        }
        const kinds={recent:"최신",creators:"레슨 탐색",history:"과거",channel:"채널",playlist:"재생목록"};
        const searches=element("ul");
        for(const [kind,q,start,count] of d.queries)searches.append(element("li","",kinds[kind]+" · "+q+(start?" · "+start+"부터":"")+" · 검색 결과 "+count+"건"));
        details.append(searches);
        messages.push(details);
      }
      if(coverage.nextUnstartedYear){
        const j=coverage.nextUnstartedYear;
        messages.push(element("p","","미시작 연도 검색 우선 대상 · "+j.start+" ~ "+j.end+" · "+j.query));
      }
      if(coverage.resumeQueue?.length){
        const queue=element("details"), list=element("ol");
        queue.append(element("summary","","이전 검색 보류 "+coverage.resumeQueue.length+"건"));
        for(const job of coverage.resumeQueue)list.append(element("li","",job.start+" ~ "+job.end+" · "+job.query));
        queue.append(list);messages.push(queue);
      }
      const scan=coverage.playlistScan;
      if(scan)messages.push(element("p","","최근 채널 과거 목록 조회 · "+stamp(scan.checked)+" · 전체 업로드 "+scan.uploads+"페이지 · 숏폼 "+scan.short+"페이지 · 롱폼 "+scan.long+"페이지"));
      if(coverage.daily?.total){
        messages.push(element("p","","검색 결과가 많은 달의 일별 검색 (검색어·날짜 기준) · 종료 "+coverage.daily.done+"/"+coverage.daily.total+"건 · 진행 "+coverage.daily.started+"건"));
        if(progress.lastDaily)messages.push(element("p","","최근 일별 검색 · "+progress.lastDaily.day+" · "+progress.lastDaily.query+" · "+stamp(progress.lastDaily.checked)));
      }
      if(Number.isInteger(coverage.awaitingFormat)){
        const last=coverage.formatReview;
        messages.push(element("p","","이전 검색의 숏폼·롱폼 판정 보류 "+coverage.awaitingFormat+"편"+(last?" · 최근 재조회 "+last.checked+" · "+last.examined+"편 중 형식 확인 "+last.resolved+"편":"")));
      }
      if(coverage.membership){
        const probe=coverage.membership;
        messages.push(element("p","","형식별 공식 재생목록 대조 · "+probe.checked+" · "+probe.examined+"편 중 일치 "+probe.matched+"편"));
      }
      if(coverage.curated){
        const c=coverage.curated;
        messages.push(element("p","","공개 레슨 재생목록 · 발견 "+c.known+"개 · 조회 시도 "+c.checked+"개 · 이전 검색 미완료 "+c.continuing+"개"));
      }
      const metrics=report.historyMetrics;
      if(metrics)messages.push(element("p","","과거 레슨 "+metrics.total.toLocaleString("ko-KR")+"편 · 조회수 미확인 "+metrics.noViews+"편 · 길이 미확인 "+metrics.noDuration+"편 · 이전 조회수 표시 "+metrics.previousViews+"편"));
      const review=report.thumbnailReview;
      if(review)messages.push(element("p","","과거 레슨 썸네일 문자 검토 · 1차 완료 "+review.reviewed.toLocaleString("ko-KR")+"편 · 1차 대기 "+(review.total-review.reviewed).toLocaleString("ko-KR")+"편 · 재검토 대기 "+review.retry.toLocaleString("ko-KR")+"편"));
      if(Number.isInteger(review?.legacyPending))messages.push(element("p","","썸네일에서 확인한 태그 근거 "+review.evidence.toLocaleString("ko-KR")+"편 · 기존 OCR 태그 근거 재확인 대기 "+review.legacyPending.toLocaleString("ko-KR")+"편"));
      if(progress.lastRead){
        const describe=p=>p.year+"년 ‘"+p.query+"’ · "+stamp(p.checked)+" · "+(p.finished?"마지막 페이지":"다음 페이지 저장");
        messages.push(element("p","","기록 시작 후 읽은 과거 검색 페이지 "+progress.pagesRead+"개 · 최근 "+describe(progress.lastRead)));
        if(progress.lastResume)messages.push(element("p","","저장 지점에서 재개한 검색 · "+describe(progress.lastResume)));
      }else messages.push(element("p","","과거 검색 기록이 없습니다."));
      $("historyCoverage").replaceChildren(...messages,list,channels);
    }
  }
  const labels = {checked:"확인 완료", limited:"호출 제한", partial:"일부 확인", initial:"초기 자료 포함"};
  $("updateRows").replaceChildren(...rows.map(entry=>{
    const tr = element("tr");
    const date = element("th","",stamp(entry.start));
    date.scope = "row";
    const status = (entry.initial && entry.status !== "initial" ? "초기 자료 포함 · " : "") + (labels[entry.status] || "확인 중");
    const statusCell=element("td","",status);
    for(const [kind, label] of [["schedule","예약"],["workflow_dispatch","수동"],["push","변경 배포"]]){
      const run=entry.lastRuns?.[kind];
      if(!run || !/^\d+$/.test(run.id))continue;
      const wrapper=element("div");
      wrapper.append(sourceLink(label+" 수집 "+stamp(run.checked)+" ↗","https://github.com/kimbbiru/handi-up/actions/runs/"+run.id));
      statusCell.append(wrapper);
    }
    for(const [form,label] of [["short","숏폼"],["long","롱폼"]]){
      const ids=entry.addedIds?.[form];
      if(ids?.length)statusCell.append(additionDetails(ids,label));
    }
    const missing=entry.short+entry.long-(entry.addedIds?.short?.length||0)-(entry.addedIds?.long?.length||0);
    if(missing>0)statusCell.append(element("small","subtle","영상별 기록이 없는 이전 집계 "+missing.toLocaleString("ko-KR")+"편"));
    tr.append(date,element("td","",count(entry.short)),element("td","",count(entry.long)),statusCell);
    return tr;
  }));
}
let refreshing = false;
async function refreshArchive() {
  const route=page();
  refreshScheduleIfDue();
  if(route==="live" || route==="tournaments")return;
  if(refreshing)return;
  const storedStatus=()=>{
    const last=window.HANDI_UPDATES?.menus?.lessons?.checked || window.HANDI_ARCHIVE?.checked;
    return "기기에 저장된 자료를 표시합니다."+(last?" 마지막 수집 확인 "+stamp(last)+" (한국시간)":"");
  };
  if(!navigator.onLine){
    if(lessonRoute(route))$("readStatus").textContent="오프라인입니다. "+storedStatus();
    return;
  }
  refreshing=true;
  try{
    if(!lessonRoute(route)){
      const files=route==="social"?["social-data.js","collection-updates.js"]:["collection-updates.js"];
      await Promise.all(files.map(file=>readScript(file,true)));
      if(page()===route)render();
      return;
    }
    if(lessonRequest)await lessonRequest;
    if(!lessonRoute(page()))return;
    const results=await Promise.all([readLessons(true),readScript("collection-updates.js",true)]);
    syncDisplay();
    $("readStatus").textContent=results.every(Boolean)?"최신 수집 결과를 읽었습니다.":"서버에서 일부 자료를 확인하지 못했습니다. "+storedStatus();
  }finally{refreshing=false;}
}
$("reread").onclick=refreshArchive;
setInterval(()=>{if(!document.hidden) refreshArchive();},300000);
document.addEventListener("visibilitychange",()=>{if(!document.hidden) refreshArchive();});
if (location.protocol !== "file:" && "serviceWorker" in navigator) navigator.serviceWorker.register("./sw.js").catch(()=>{});
const appDisplay = matchMedia("(display-mode: standalone), (display-mode: minimal-ui), (display-mode: window-controls-overlay)");
let installPrompt;
const installAction=$("installAction");
window.addEventListener("beforeinstallprompt",event=>{
  event.preventDefault();
  installPrompt=event;
  updateInstallHelp();
});
window.addEventListener("appinstalled",()=>{
  installPrompt=null;
  updateInstallHelp();
  if($("installGuide").open)$("installGuide").close();
});
if(installAction)installAction.onclick=async()=>{
  const prompt=installPrompt;
  if(!prompt)return;
  installPrompt=null;
  updateInstallHelp();
  try{
    await prompt.prompt();
    const choice=await prompt.userChoice;
    if(choice.outcome==="accepted" && $("installGuide").open)$("installGuide").close();
  }catch{notify("아래 브라우저 메뉴 안내로 설치할 수 있습니다.");}
};
function updateInstallHelp(){
  const installedView = appDisplay.matches || navigator.standalone === true;
  $("installHelp").hidden = installedView;
  if(installAction)installAction.hidden=installedView || !installPrompt;
  if (installedView && $("installGuide").open) $("installGuide").close();
}
$("installHelp").onclick = () => $("installGuide").showModal();
appDisplay.addEventListener("change",updateInstallHelp);
window.addEventListener("pageshow",updateInstallHelp);
updateInstallHelp();
function arrangeLessonTools() {
  const panel = $("filterPanel");
  if (phoneLessons.matches) {
    $("shelfTitle").after($("formats"));
  } else {
    panel.before($("formats"));
  }
  panel.querySelector("summary").textContent = phoneLessons.matches ? "필터" : "채널 · 연도 · 태그 필터";
}
arrangeLessonTools();
phoneLessons.addEventListener("change",()=>{ arrangeLessonTools(); render(); });
if (page()==="schedule") restoreScheduleProfile();
loadLibrary(); render(); syncDisplay();
