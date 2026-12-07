"use strict";
const tournamentFeed = (() => {
  const root = "https://raw.githubusercontent.com/kimbbiru/handi-up/broadcast-data/broadcast-";
  const cached = {}, lastRead = {}, busy = {}, expanded = new Map();
  let active = "", league = "", lastLayout = "";
  let nextOriginCheck = 0;
  const formats = ["전체", "PBA", "LPBA", "KBF", "UMB", "장애인", "기타"];
  const stale = data => !data || !(Date.now() - Date.parse(data.checked) < 180000);
  const time = value => new Intl.DateTimeFormat("ko-KR",{timeZone:"Asia/Seoul",month:"short",day:"numeric",hour:"2-digit",minute:"2-digit",second:"2-digit",hour12:false}).format(new Date(value));

  function matchCard(row, live) {
    const link = element("a","matchCard");
    link.href = row.url; link.target = "_blank"; link.rel = "noopener noreferrer";
    const cover = element("div","matchCover");
    if (row.thumb) {
      const image = element("img"); image.loading = "lazy"; image.alt = ""; image.src = row.thumb;
      image.onerror = () => { image.hidden = true; };
      cover.append(image);
    }
    if (live) cover.append(element("strong","onAir","LIVE"));
    link.append(cover,element("span","matchSource",row.source+(row.date ? " · "+row.date : "")),element("strong","matchTitle",row.title));
    return link;
  }

  function draw(error=false) {
    if (!active) return;
    const live = active==="live", data = cached[active], expired = live && stale(data);
    const warnings = data?.errors || [];
    $("broadcastStatus").textContent = data
      ? (expired ? "중계 상태 갱신 대기" : live ? "중계 확인" : "다시보기 갱신") + " · "+time(data.checked)+" (한국시간)"
        +(error ? " · 최신 목록을 불러오지 못했습니다." : warnings.length ? " · 일부 출처 확인 지연" : "")
      : error ? "영상 목록을 불러오지 못했습니다." : "영상 목록을 확인하고 있습니다.";
    const signature = JSON.stringify([active,league,data?.checked,expired,error,[...expanded]]);
    if (lastLayout===signature) return;
    lastLayout=signature;
    const groups=new Map();
    for (const row of expired ? [] : data?.items || []) {
      if (league && !row.leagues.includes(league)) continue;
      if (!groups.has(row.event)) groups.set(row.event,[]);
      groups.get(row.event).push(row);
    }
    const sections=[];
    for (const [name,rows] of groups) {
      const section=element("section","matchGroup"), head=element("div","matchHeading");
      head.append(element("h2","",name),element("span","",rows.length+"개 경기 영상"));
      const grid=element("div","matchGrid"), key=active+"/"+name, limit=expanded.get(key)||4;
      grid.append(...rows.slice(0,limit).map(r=>matchCard(r,live)));
      section.append(head,grid);
      if (rows.length>limit) {
        const more=button("경기 더 보기 ("+(rows.length-limit)+")","chip",()=>{
          expanded.set(key,limit+12);draw();
        });
        more.setAttribute("aria-label",name+" 경기 더 보기");section.append(more);
      }
      sections.push(section);
    }
    if (!sections.length && data) sections.push(element("p","matchEmpty",expired ? "최근 중계 상태를 확인하고 있습니다."
      : live ? (warnings.length ? "확인된 출처에서 진행 중인 대회 중계가 없습니다." : "현재 진행 중인 대회 중계가 없습니다.")
      : "이 분류에 등록된 대회 영상이 없습니다."));
    $("broadcastGroups").replaceChildren(...sections);
  }

  async function refresh(force=false) {
    const mode=active;
    if (!mode || document.hidden || busy[mode]) return;
    const live=mode==="live", interval=live ? 15000 : 3600000;
    if (!force && Date.now()-(lastRead[mode]||0)<interval) { if(live) draw(); return; }
    busy[mode]=true;
    try {
      const read = async (url, headers={}) => {
        const response=await fetch(url,{headers,cache:"no-store",signal:AbortSignal.timeout(10000)});
        if(url.startsWith("https://api.github.com/")) {
          const left=Number(response.headers.get("x-ratelimit-remaining"));
          const reset=Number(response.headers.get("x-ratelimit-reset"))*1000;
          if(reset>Date.now()) nextOriginCheck=Date.now()+Math.max(15000,(reset-Date.now())/Math.max(1,left-5));
        }
        if(!response.ok) throw Error("feed");
        const data=await response.json();
        if(!Array.isArray(data.items)||!Number.isFinite(Date.parse(data.checked))) throw Error("feed");
        if(!cached[mode] || Date.parse(data.checked)>=Date.parse(cached[mode].checked)) cached[mode]=data;
      };
      // A raw branch URL can keep pointing to an older commit at the CDN.
      // Consult the origin for live status, respecting its advertised read budget.
      const feeds=[read(root+mode+".json?t="+Math.floor(Date.now()/(live?15000:60000)))];
      if(live && Date.now()>=nextOriginCheck){
        nextOriginCheck=Date.now()+75000;
        feeds.push(read("https://api.github.com/repos/kimbbiru/handi-up/contents/broadcast-live.json?ref=broadcast-data&t="+Math.floor(Date.now()/15000),
          {Accept:"application/vnd.github.raw+json"}));
      }
      const results=await Promise.allSettled(feeds);
      if(results.every(result=>result.status==="rejected")) throw Error("feed");
      lastRead[mode]=Date.now(); if(active===mode) draw();
    } catch {
      if (!live && !cached[mode]) {
        try {
          const response=await fetch("broadcast-archive.json");
          if(response.ok) cached[mode]=await response.json();
        } catch { /* The seed is optional when offline. */ }
      }
      if(active===mode) draw(true);
    } finally { busy[mode]=false; }
  }

  function open(mode) {
    if (mode===active) return;
    active=mode; league=""; lastLayout=""; expanded.clear();
    $("broadcasts").hidden=!mode;
    if (!mode) return;
    $("broadcastTitle").textContent=mode==="live" ? "LIVE" : "대회 다시보기";
    $("broadcastHelp").textContent=mode==="live" ? "진행 중인 경기를 자동으로 확인합니다." : "종료된 경기 영상 · 1시간마다 갱신";
    function filters(){
      $("broadcastFilters").replaceChildren(...formats.map((label,i)=>button(label,"chip",()=>{
        league=i ? label : "";filters();draw();
      },i ? league===label : !league)));
    }
    filters();draw();refresh(true);
  }
  setInterval(()=>refresh(),15000);
  document.addEventListener("visibilitychange",()=>{if(!document.hidden)refresh(true);});
  return {open};
})();
