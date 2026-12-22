"use strict";
const tournamentFeed = (() => {
  const root = "https://raw.githubusercontent.com/kimbbiru/handi-up/broadcast-data/broadcast-";
  const cached = {}, busy = {}, expanded = new Map();
  let active = "", league = "", lastLayout = "";
  let replayOrder = "time";
  const queries = {archive:"", live:""};
  const searchText = value => value.normalize("NFKC").toLocaleLowerCase().replace(/[^\p{L}\p{N}]+/gu,"");
  const favorites = {player:new Map(), event:new Map()};
  const favoritePrefix = "solo-handicap-up.v1.broadcast-favorite.";
  let onlyFavorites = false;

  function loadFavorites() {
    for (const [kind,names] of Object.entries(favorites)) {
      names.clear();
      const prefix = favoritePrefix + kind + ".";
      try {
        for (const key of Object.keys(localStorage)) {
          if (!key.startsWith(prefix)) continue;
          const name = localStorage.getItem(key);
          if (name && key === prefix + searchText(name)) names.set(searchText(name),name);
        }
      } catch { /* Browsing remains available when storage is disabled. */ }
    }
  }

  function changeFavorite(kind,name,save) {
    const id = searchText(name);
    if (!id) { notify("선수 이름을 입력해 주세요."); return false; }
    const key = favoritePrefix + kind + "." + id;
    try {
      if (save) localStorage.setItem(key,name);
      else localStorage.removeItem(key);
    } catch { notify("이 브라우저에서 찜 목록을 저장할 수 없습니다."); return false; }
    loadFavorites();
    updateFavorites();
    notify(name + (save ? " 찜했습니다." : " 찜을 해제했습니다."));
    return true;
  }

  function updateFavorites() {
    const empty=favorites.player.size+favorites.event.size===0;
    if(empty)onlyFavorites=false;
    $("watchOnly").disabled=empty;
    $("watchTotals").textContent = "선수 "+favorites.player.size+"명 · 대회 "+favorites.event.size+"개";
    const chips = [];
    for (const [kind,names] of Object.entries(favorites)) {
      const label = kind === "player" ? "선수" : "대회";
      for (const name of [...names.values()].sort((a,b)=>a.localeCompare(b,"ko"))) {
        const chip = button(label+" · "+name+" ×","chip",()=>changeFavorite(kind,name,false));
        chip.setAttribute("aria-label",label+" "+name+" 찜 해제");
        chips.push(chip);
      }
    }
    $("watchList").replaceChildren(...chips);
    lastLayout = "";
    draw();
  }

  function openFavorites() {
    loadFavorites();
    onlyFavorites = favorites.player.size + favorites.event.size > 0;
    if (onlyFavorites) queries[active] = "";
    $("watchPlayerForm").reset();
    $("watchManager").open = false;
    const ranks = Object.values(window.HANDI_BRIEFING?.ranks || {});
    const names = new Set(ranks.flatMap(rank=>(rank.rows || []).map(row=>row[1])).filter(Boolean));
    $("watchNames").replaceChildren(...[...names].sort((a,b)=>a.localeCompare(b,"ko")).map(name=>new Option(name,name)));
    $("watchPlayerForm").onsubmit = event => {
      event.preventDefault();
      if (changeFavorite("player",$("watchPlayer").value.trim(),true)) $("watchPlayerForm").reset();
    };
    $("watchAll").onclick = () => { onlyFavorites=false; draw(); };
    $("watchOnly").onclick = () => { onlyFavorites=true; draw(); };
    updateFavorites();
  }

  window.addEventListener("storage",event=>{
    if (active && (event.key === null || event.key.startsWith(favoritePrefix))) {
      loadFavorites();
      updateFavorites();
    }
  });
  let nextOriginCheck = 0, liveFromOrigin = false;
  const formats = ["전체", "PBA", "LPBA", "PBA 팀리그", "KBF", "UMB", "장애인", "기타"];
  function rowLeagues(row) {
    // The offline seed and cached feeds can predate the team-league category.
    const name = row.event+" "+row.title;
    if (/팀\s*리그|team[\s-]*league/i.test(name) && /(?:^|[^a-z])pba/i.test(name) && !row.leagues.includes("장애인"))
      return ["PBA 팀리그"];
    return row.leagues;
  }
  const stale = data => !data || !(Date.now() - Date.parse(data.checked) < 180000);
  // The PBA Tour's own livestream player reads Billiboard's table feed.
  // Inactive tables also have URLs, so a link alone cannot confirm a broadcast.
  let nextTableCheck = 0, tableChecked = 0, onAirTables = new Map();
  function pbaTables(feed) {
    if (feed?.result !== "success" || !Array.isArray(feed.channel)) throw Error("PBA live tables");
    const tables=new Map();
    for (const table of feed.channel) {
      if (table?.liveYN !== "Y" || !table.player1?.trim() || !table.player2?.trim()) continue;
      const id=/^https:\/\/www\.youtube\.com\/watch\?v=([\w-]{11})(?:&|$)/.exec(table.liveUrl)?.[1];
      if (id) tables.set("yt:"+id,[table.player1,table.player2]);
    }
    return tables;
  }
  async function checkPbaTables() {
    if (Date.now()<nextTableCheck) return;
    const started=Date.now();
    nextTableCheck=started+30000;
    try {
      const response=await fetch("https://code.billiboard.co.kr/gni/youtube/",{
        cache:"no-store",credentials:"omit",referrerPolicy:"no-referrer",signal:AbortSignal.timeout(5000)});
      if (!response.ok) return;
      onAirTables=pbaTables(await response.json());
      tableChecked=started;
    } catch { /* The last successful observation expires on its own clock. */ }
  }
  function observedMatches(data) {
    if (data?.billiboard || !data?.candidates?.length || stale(data) || Date.now()-tableChecked>=180000) return [];
    const state = data.youtubeState || {}, shown = new Set(data.items.map(row=>row.id));
    const ended = new Set(state.endedStreams || []);
    const now = Date.now();
    return data.candidates.filter(row=>{
      const id = row.id.slice(3), players = onAirTables.get(row.id);
      if (!players || row.endedAt || shown.has(row.id) || ended.has(id) ||
          state.quietUntil?.[id] > now/1000 || id in (state.upcomingChecks || {})) return false;
      return !data.items.some(item=>item.event===row.event &&
        players.every(name=>searchText(item.title).includes(searchText(name))));
    });
  }
  const time = value => new Intl.DateTimeFormat("ko-KR",{timeZone:"Asia/Seoul",month:"short",day:"numeric",hour:"2-digit",minute:"2-digit",second:"2-digit",hour12:false}).format(new Date(value));
  const matchClock = new Intl.DateTimeFormat("ko-KR",{timeZone:"Asia/Seoul",year:"numeric",month:"2-digit",day:"2-digit",hour:"2-digit",minute:"2-digit",hourCycle:"h23"});

  function stageOf(text, teamLeague) {
    const s = (text || "").normalize("NFKC").replace(/_/g," ").toUpperCase();
    // SOOP's FINAL-8 and FINAL-4 are knockout bracket sizes, not finals.
    const size = s.match(/\bFINAL\s*[-:]\s*(2|4|8|16|32|64|128|256)\b|\b(?:RO(?:UND\s+OF\s*)?|LAST\s*|L)\s*(128|64|32|16|8|4|2)\b|(256|128|96|64|48|32|24|16|8|4|2)\s*강/);
    const code = !teamLeague && s.match(/\bR(128|64|32|16|8|4)\b/);
    const n = size ? Number(size.slice(1).find(Boolean)) : code ? Number(code[1]) : 0;
    if (n) return {rank:10000-n, label:n===2 ? "결승" : n+"강"};
    if (/준\s*준\s*결승|쿼터\s*파이널|\b(?:QF|QUARTER[ -]?FINALS?)\b/.test(s)) return {rank:9992,label:"8강"};
    if (/준\s*결승|세미\s*파이널|\b(?:SF|SEMI[ -]?FINALS?)\b/.test(s)) return {rank:9996,label:"4강"};
    if (/결승(?!\s*(?:진출|진출권|티켓|행))|파이널|\bFINALS?\b|^F$|\[[^\]]*\sF\]/.test(s)) return {rank:9998,label:"결승"};
    const numbered = s.match(/(?:제\s*)?(\d{1,2})\s*(?:라운드|R\b)|\b(?:ROUND\s*|R)(\d{1,2})\b/);
    if (numbered) {
      const round=Number(numbered[1] || numbered[2]);
      return {rank:1000+round,label:round+"라운드"};
    }
    if (/조별|조\s*리그|GROUP\s+STAGE/.test(s)) return {rank:500,label:"조별리그"};
    const qualifying=s.match(/\b(P{0,3}Q|QUAL)\b/);
    if (qualifying) return {rank:100-(qualifying[1].match(/P/g)||[]).length,label:"예선 · "+qualifying[1]};
    if (/예선|QUALIF/.test(s)) return {rank:100,label:"예선"};
    return null;
  }

  function replayInfo(row) {
    const teamLeague = rowLeagues(row).includes("PBA 팀리그");
    const stage = stageOf(row.stage,teamLeague) || stageOf(row.title,teamLeague);
    for (const [value,label,isMatch] of [[row.matchAt,"경기",true],[row.airedAt,"중계 시작",true],[row.publishedAt,"게시",false]]) {
      const at=Date.parse(value);
      if (Number.isFinite(at)) return {stage,at,isMatch,caption:label+" "+matchClock.format(at)};
    }
    return {stage,at:Date.parse(row.date)||0,isMatch:false,caption:row.date ? "기록일 "+row.date : "시간 미확인"};
  }

  function newest(a,b) {
    return b.info.at-a.info.at || Number(b.info.isMatch)-Number(a.info.isMatch) || a.row.id.localeCompare(b.row.id);
  }

  function matchCard(row, live, info) {
    const link = element("a","matchCard");
    link.href = row.url; link.target = "_blank"; link.rel = "noopener noreferrer";
    const cover = element("div","matchCover");
    if (row.thumb) {
      const image = element("img"); image.loading = "lazy"; image.alt = ""; image.src = row.thumb;
      image.onerror = () => { image.hidden = true; };
      cover.append(image);
    }
    if (live) cover.append(element("strong","onAir",row.id.startsWith("yt:") ? "YouTube LIVE" : "SOOP LIVE"));
    else if (row.endedAt) cover.append(element("strong","replayBadge","다시보기"));
    if (info?.stage) cover.append(element("strong","matchStage",info.stage.label));
    const when = row.endedAt && !live ? "중계 종료 "+matchClock.format(Date.parse(row.endedAt)) : info ? info.caption : row.date;
    const title = element("strong","matchTitle",row.title);
    prependVideoSource(title,link.href);
    link.append(cover,element("span","matchSource",row.source+(when ? " · "+when : "")),title);
    if(!live){
      const views=Number.isSafeInteger(row.views)?"조회수 "+row.views.toLocaleString("ko-KR")+"회":row.metricsChecked?"조회수 미제공":"조회수 확인 전";
      link.append(element("small","matchSource replayMetrics",duration(row.seconds)+" · "+views));
    }
    return link;
  }

  function liveHealth(data) {
    const window = data.freshness;
    const health = data.health;
    if (!Number.isFinite(window?.since) || !Array.isArray(window?.gaps))
      return health?.success ? "전체 출처 수집 성공 " + time(health.success) : "전체 출처 확인 중";
    const now = Math.floor(Date.now()/1000);
    const start = Math.max(window.since, now-86400);
    const seconds = now-start;
    if (seconds <= 0) return "갱신 지연률 측정 시작";
    const intervals = [...window.gaps, [Date.parse(data.checked)/1000+180, now]];
    let end = start, delayed = 0;
    for (const [from,to] of intervals) {
      delayed += Math.max(0, Math.min(to,now)-Math.max(from,end));
      end = Math.max(end,Math.min(to,now));
    }
    const rate = (100*delayed/seconds).toFixed(3)+"%";
    const period = seconds >= 86400 ? "최근 24시간" : "관측 "+Math.floor(seconds/60)+"분";
    return period+" · 피드 갱신 지연률 "+rate+" (3분 초과)";
  }

  const quarterHour=15*60000, hour=4*quarterHour;
  let nextArchiveRead=0;
  function missingReplayTick(now=Date.now()){
    // Allow a minute for collection and publication, even after a mid-slot handoff.
    const expected=Math.floor((now-60000)/quarterHour)*quarterHour;
    return !cached.recent || Date.parse(cached.recent.checked)<expected;
  }
  function replayWindow(now=Date.now()){
    if(Date.parse(cached.recent?.until)>now)return true;
    const calendar=window.HANDI_BRIEFING?.calendar || {};
    return ["PBA","LPBA","KBF","UMB"].some(tour=>(calendar[tour]?.items || []).some(event=>{
      if(event.cancelledBy || event.cancellationUrl)return false;
      const start=Date.parse(event.start+"T00:00:00+09:00");
      const end=Date.parse((event.end || event.start)+"T00:00:00+09:00");
      return start<=end && start<=now && now<end+27*hour;
    }));
  }
  function replayHelp(){
    return replayWindow() ? "종료된 경기 영상 · 대회 기간에는 최신 영상을 15분마다 확인합니다." : "종료된 경기 영상 · 1시간마다 갱신";
  }
  function replayRows(archive,recent,additional=cached.backfill){
    const rows=archive?.items || [];
    const fresh=recent && (!archive || Date.parse(recent.checked)>Date.parse(archive.checked));
    if(!fresh && !additional)return rows;
    const ids=new Set(rows.map(row=>row.id));
    const merged=rows.slice();
    for(const row of [...(fresh ? recent.items : []),...(additional || [])]){
      if(ids.has(row.id))continue;
      ids.add(row.id);
      merged.push(row);
    }
    return merged.sort((a,b)=>b.date.localeCompare(a.date));
  }
  const readFailed={};
  const resultKey = name => searchText(name.replace(/(_오디오X| 다시보기)$/, ""));
  let resultIndex;

  async function resultFile(key) {
    if (!/^[a-zA-Z0-9_-]+$/.test(key)) throw new Error("Invalid result file");
    const response = await fetch("match-results/" + key + ".json", {
      cache:"no-cache", signal:AbortSignal.timeout(15000)
    });
    if (!response.ok) throw new Error("Results unavailable");
    return response.json();
  }

  function resultLink(id, official) {
    if (official && /^https:\/\/kbfapp\.cuesco\.net\/competitions\/result\?gx=\d+&sx=\d+&mx=\d+$/.test(official)) {
      const link = element("a","resultSource","KBF 공식 결과 ↗");
      link.href = official;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      return link;
    }
    const link = element("a","resultSource",id ? "비쿠 레코드 ↗" : "비쿠 레코드 대회 목록 ↗");
    link.href = "https://records.bqu.kr/events" + (id ? "/" + encodeURIComponent(id) : "");
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    return link;
  }

  function resultTable(matches, caption, replays, winners, team=false) {
    const table = element("table","resultTable");
    table.append(element("caption","",caption));
    const header = table.createTHead().insertRow();
    for (const title of team ? ["팀명","승수"] : ["선수명","이닝","득점","에버리지"]) {
      const th = element("th","",title);
      th.scope = "col";
      header.append(th);
    }
    for (const match of matches) {
      const [, ,group,sets,sides]=match;
      const body = table.createTBody();
      const context = [];
      if (group) context.push(/^[A-Z0-9]+$/.test(group) ? group+"조" : group);
      if (sets) context.push("세트 " + sets.join(" : "));
      if (context.length) {
        const cell = body.insertRow().insertCell();
        cell.colSpan = 4;
        cell.className = "scoreContext";
        cell.textContent = context.join(" · ");
      }
      sides.forEach(([name,innings,score,average],i)=>{
        const line = body.insertRow();
        const player = element("th","",name);
        if (winners?.get(match)===i) {
          line.className="drawWin";
          player.append(" · 승");
        }
        player.scope = "row";
        line.append(player);
        if (!team) line.insertCell().textContent = innings ?? "—";
        line.insertCell().textContent = score;
        if (!team) line.insertCell().textContent = average == null ? "—" : average.toFixed(3);
      });
      const videos=replays?.get(match);
      if(videos?.length){
        const cell=body.insertRow().insertCell();
        cell.colSpan=team ? 2 : 4;
        cell.className="resultVideoCell";
        cell.append(resultVideos(videos));
      }
    }
    return table;
  }

  let rivals;
  function setBoard(match, frame) {
    const [,,,sets,players,info] = match;
    const table=element("table","setBoard");
    const labels=["결과","선수명",frame ? "득점/이닝" : "세트","Avg","HR"];
    const head=table.createTHead().insertRow();
    labels.forEach((text,i)=>{
      const th=element("th","",text);
      th.scope="col";
      if(i>=3) th.title=i===3 ? "에버리지" : "하이런";
      head.append(th);
    });
    const body=table.createTBody();
    const scores=frame ? frame[2].map(row=>row[0]) : sets;
    players.forEach(([name,,,avg],i)=>{
      const [country,high]=info.players[i];
      const line=body.insertRow();
      const badge=line.insertCell();
      if(scores[i]>scores[1-i]) {
        line.className="setWinner";
        const win=element("span","setWin","W");
        win.setAttribute("aria-label","승리");
        badge.append(win);
      }
      const th=element("th");
      th.scope="row";
      if(/^[A-Z]{2}$/.test(country||"")){
        const flag=element("span","setNation",String.fromCodePoint(...[...country].map(c=>127397+c.charCodeAt(0))));
        flag.title=country;
        th.append(flag," ");
      }
      th.append(name);
      line.append(th);
      const row=frame?.[2][i];
      line.insertCell().textContent=row ? row[0]+"P / "+(row[1]??"—") : sets[i];
      const average=row ? row[2] : avg;
      line.insertCell().textContent=average==null ? "—" : average.toFixed(3);
      line.insertCell().textContent=(row ? row[3] : high)??"—";
    });
    return table;
  }

  function setCard(event,match,videos) {
    const [,,,,players,info]=match;
    const card=element("article","setCard");
    const bar=element("div","setBar");
    const time=(info.time||"").slice(2,16).replace("T"," ");
    bar.append(element("span","",[info.number && "No. "+info.number,time].filter(Boolean).join(" · ")));
    const history=element("p","setNote");
    history.hidden=true;
    if(info.pair){
      const compare=button("상대 전적","setAction",async()=>{
        history.hidden=!history.hidden;
        compare.setAttribute("aria-expanded",String(!history.hidden));
        if(history.hidden)return;
        history.textContent="상대 전적 확인 중…";
        try {
          rivals ||= await resultFile("rivals");
          const wins=[...rivals[info.pair]];
          if(info.reverse) wins.reverse();
          history.textContent=players[0][0]+" "+wins[0]+"승 · "+players[1][0]+" "+wins[1]+"승 (현재 경기 포함, 이 앱에 수록된 세트제 경기 기준)";
        } catch { history.textContent="상대 전적을 불러오지 못했습니다."; }
      });
      compare.setAttribute("aria-expanded","false");
      bar.append(compare);
    }
    const detail=element("div","setFrames");
    detail.hidden=true;
    const show=button("세트 결과","setAction",()=>{
      detail.hidden=!detail.hidden;
      show.setAttribute("aria-expanded",String(!detail.hidden));
      show.textContent=detail.hidden ? "세트 결과" : "접기";
      if(detail.childElementCount || detail.hidden)return;
      const record=resultLink(event.id);
      record.href+="?match="+encodeURIComponent(info.match);
      record.textContent="경기 기록지 ↗";
      const totals=element("div","setTotals");
      for(const [name,inn,pts] of players) totals.append(element("span","",name+" "+pts+"점 / "+(inn??"—")+"이닝"));
      totals.append(record);
      detail.append(totals);
      for(const frame of [...info.frames].sort((a,b)=>b[0]-a[0])){
        const heading=element("h4","",frame[0]+"세트"+(frame[1] ? " · GP"+frame[1] : ""));
        detail.append(heading,setBoard(match,frame));
      }
    });
    show.setAttribute("aria-expanded","false");
    bar.append(show);
    card.append(bar,history,setBoard(match));
    if(videos?.length)card.append(resultVideos(videos));
    card.append(detail);
    return card;
  }

  // A title must identify both opponents on opposite sides of a matchup.
  function replayNames(player,org) {
    const base=player.replace(/\s*\([^)]*\)/g,"").trim();
    const names=new Set([player,base]);
    if(org==="UMB"){
      const parts=base.match(/^([A-ZÀ-ÖØ-Þ'-]+(?: [A-ZÀ-ÖØ-Þ'-]+)*) (.+)$/);
      if(parts){
        const [,surname,given]=parts;
        names.add(given+" "+surname);
        names.add(given.split(/[\s-]+/).map(x=>x[0]).join("")+surname);
        if(surname.length>=5)names.add(surname);
      }
    }
    if(base.includes(","))names.add(base.split(",").reverse().join(","));
    return [...names].map(searchText).filter(Boolean);
  }

  function replaySide(text) {
    return text.normalize("NFKC").replace(/\([^)]*\)/g," ").replace(/[\u0300-\u036f]/g,"")
      .toLowerCase().replace(/[^\p{L}\p{N}]+/gu," ").trim().split(/\s+/);
  }

  function replayOpponent(tokens,names,fromLeft) {
    let key="";
    for(let i=0;i<Math.min(9,tokens.length);i++){
      key=fromLeft ? key+tokens[i] : tokens[tokens.length-1-i]+key;
      if(names.includes(key))return true;
    }
    return false;
  }

  function replayCandidate(row,reviewed=false) {
    if(!(row.publishedAt || (reviewed && row.verifiedReplayAt)) || (row.airedAt && !row.endedAt))return;
    const video=row.id.match(/^yt:([\w-]{11})$/);
    const vod=row.id.match(/^soop:(\d+)$/);
    if(!video && !vod)return;
    const url=video ? "https://www.youtube.com/watch?v="+video[1] : "https://vod.sooplive.com/player/"+vod[1];
    if(row.url!==url)return;
    const title=row.title.normalize("NFKC");
    if(/명장면|모음|인터뷰|시상식|예고|미리보기|퍼펙트\s*큐|shorts/i.test(title))return;
    // Some manually verified SOOP titles separate the letters in "vs".
    const matchup=reviewed && vod ? title.replace(/\bv\s+s\b/gi,"vs") : title;
    const parts=matchup.split(/\s*(?:vs\.?|(?<!\d):|대결|⚔)\s*/i);
    if(parts.length!==2)return;
    const fromTitle=/512\s*강/.test(title)?{rank:9488}:stageOf(title,false) ||
      (/\d차\s*리그/.test(title)?{rank:500}:null);
    const fromFeed=stageOf(row.stage,false);
    if(!reviewed && fromTitle && fromFeed && fromTitle.rank!==fromFeed.rank)return;
    const stage=fromFeed||fromTitle;
    if(!reviewed && (!stage || (stage.rank<9000 && stage.rank!==500 && (stage.rank<97 || stage.rank>100))))return;
    const set=title.match(/(?:제\s*)?(\d+)\s*(?:세트|SET\b)/i);
    const clip=/하이라이트|승부치기|베스트|HIGHLIGHT|\bHL\b/i.test(title);
    const full=/풀\s*(?:영상|경기)|FULL\s*(?:MATCH|GAME)|전체\s*경기/i.test(title);
    if(!clip && !full && !set && row.seconds && row.seconds<300)return;
    const division=title.replace(/PBA[\s·/&#-]+LPBA/gi,"");
    const group=title.match(/(?:^|[\s[(])([A-H]|\d{1,2})\s*조(?=\s|$|[\])])/i);
    return {row,url,rank:stage?.rank,left:replaySide(parts[0]),right:replaySide(parts[1]),
      group:group?.[1].toUpperCase(),clipSet:clip && set?Number(set[1]):0,
      division:/LPBA/i.test(division)?"LPBA":/PBA/i.test(division)?"PBA":"",
      kind:clip?"하이라이트":set?"세트":full?"풀영상":"다시보기",set:!clip && set?Number(set[1]):0};
  }

  function matchReplays(events,rows) {
    const matches=new Map(), index=new Map(), keys=new Map(), seen=new Set();
    const reviewed=new Map();
    // A full table recording can contain several independently verified matches.
    const chapters=new Map();
    for(const event of events){
      for(const [video,[i,title]] of Object.entries(event.reviewedReplays||{})){
        // @ is a chapter. @~ records an estimated start from the official game clock.
        // Only manually checked recordings can specify missing seconds before a segment.
        const chapter=video.match(/^(yt:[\w-]{11})@(?:(\d+)|~(\d+)\+(?:([1-9]\d*)\+)?(\d{10}))$/) ||
          video.match(/^(soop:\d+)@([1-9]\d*)$/);
        if(chapter){
          const id=chapter[1];
          if(!chapters.has(id))chapters.set(id,new Map());
          const times=chapters.get(id), start=Number(chapter[2]||chapter[3]);
          times.set(start,times.has(start)?null:{match:event.matches[i],title,gameTime:Number(chapter[5]||0),missing:Number(chapter[4]||0)});
          continue;
        }
        reviewed.set(video,reviewed.has(video)?null:{match:event.matches[i],title});
      }
      const candidates=new Map();
      const entrants=new Map((event.draw||[]).map(r=>[r.index,r.entrants]));
      const worldCup=event.org==="UMB" && event.aliases.some(name=>name.includes("월드컵"));
      const hasQ=event.matches.some(m=>m[0]==="리그" && m[1]==="Q");
      for(const [index,match] of event.matches.entries()){
        const [phase,label]=match;
        const rubber=phase==="세부 경기" && event.rubbers?.[index];
        if(phase!=="리그" && phase!=="토너먼트" && !rubber)continue;
        // A recording headed by team names can be a single doubles rubber.
        // Aggregate links only from the individual games listed on the team sheet.
        if(event.rubbers && !rubber)continue;
        const ids=entrants.get(index)||event.leagueEntrants?.[index]||[];
        const names=match[4].map((player,i)=>{
          const aliases=event.playerNames?.[ids[i]]||[];
          const name=rubber ? player[0].split(" · ")[0] : player[0];
          return [name,...aliases].flatMap(name=>replayNames(name,event.org));
        });
        const ranks=[];
        if(phase==="토너먼트" || rubber){
          const size=({"결승":2,"준결승":4})[label]||parseInt(label,10);
          ranks.push(10000-size);
        } else if(/^(?:P{0,3}Q)$/.test(label)){
          ranks.push(101-label.length);
        } else {
          ranks.push(500);
          // The World Cup's L32 and the PBA World Championship's 32강 are groups.
          if(worldCup || label==="32강 조별 리그")ranks.push(9968);
          if(event.org==="UMB" && !worldCup && !hasQ)ranks.push(100);
        }
        for(const rank of ranks){
          if(!candidates.has(rank))candidates.set(rank,[]);
          candidates.get(rank).push({match,names});
        }
      }
      for(const key of new Set(event.aliases.map(resultKey))){
        if(!index.has(key))index.set(key,[]);
        index.get(key).push({event,candidates});
      }
    }
    for(const row of rows){
      if(seen.has(row.id))continue;
      if(chapters.has(row.id)){
        const soop=row.id.startsWith("soop:");
        const canonical=soop ? "https://vod.sooplive.com/player/"+row.id.slice(5) :
          "https://www.youtube.com/watch?v="+row.id.slice(3);
        if(!row.publishedAt || (row.airedAt && !row.endedAt) || row.url!==canonical)continue;
        seen.add(row.id);
        for(const [start,entry] of chapters.get(row.id)){
          if(!entry?.match || entry.title!==row.title || !(start>0 && start<row.seconds))continue;
          if(entry.gameTime){
            const game=entry.gameTime*1000, stream=Date.parse(row.airedAt);
            const end=Date.parse(row.endedAt);
            // Never infer a cut from duration alone. Reject an edited or replaced recording.
            if(entry.missing && !(Math.abs(end-stream-(Number(row.seconds)+entry.missing)*1000)<1500))continue;
            if(!(Math.abs(game-stream-(start+entry.missing)*1000)<1500 && game<end))continue;
          }
          if(!matches.has(entry.match))matches.set(entry.match,[]);
          const url=soop ? canonical+"?change_second="+start : canonical+"&t="+start+"s";
          // A SOOP recording can retain the previous table pairing in its title.
          const players=soop ? entry.match[4].map(p=>p[0]).join(" vs ") : "";
          matches.get(entry.match).push({row,url,start,players,estimated:!!entry.gameTime,kind:"경기 시작",set:0});
        }
        // Some long streams also have a separate match identified by the title.
        if(!reviewed.has(row.id) && ![...chapters.get(row.id).values()].some(v=>v?.gameTime))continue;
      }
      // Human reviews bind one specific title and video ID to an exact match.
      // Keep the same URL, live status and set checks used for automatic links.
      if(reviewed.has(row.id)){
        const review=reviewed.get(row.id);
        if(!review?.match || review.title!==row.title)continue;
        const replay=replayCandidate(row,true);
        if(!replay)continue;
        const set=replay.set||replay.clipSet, sets=review.match[3];
        if(set && (!sets || set>sets[0]+sets[1]))continue;
        seen.add(row.id);
        if(!matches.has(review.match))matches.set(review.match,[]);
        matches.get(review.match).push(replay);
        continue;
      }
      if(!keys.has(row.event))keys.set(row.event,index.get(resultKey(row.event)));
      const groups=keys.get(row.event);
      if(!groups)continue;
      const replay=replayCandidate(row);
      if(!replay)continue;
      const found=new Set();
      for(const {event,candidates} of groups){
        if(replay.division && event.org==="PBA" && replay.division!==event.division)continue;
        if(row.date && Date.parse(row.date)<Date.parse(event.start)-86400000)continue;
        if(event.org==="KBF"){
          if(event.id.startsWith("kbf:club:")){
            // During a backfill, some full-table videos and later re-uploads
            // carry the last pair's names. Reviewed links were handled above.
            if(row.id.startsWith("soop:") && event.soopReviewedThrough &&
               row.date && row.date<=event.soopReviewedThrough)continue;
            if(!/생활체육|동호인|동호회/.test(row.title) || /단체전/.test(row.title)!==(event.division==="TEAM"))continue;
            // "캐롬 A,B,C조" names a section, "남자 개인전 A조" is the actual draw.
            const group=row.title.match(/개인전\s*([A-Z])\s*조/);
            if(group && !event.title.endsWith(group[1]+"조"))continue;
          }else if(/생활체육|동호인|동호회/.test(row.title) && !/생활체육|동호인|동호회/.test(event.title))continue;
          if(/복식/.test(row.title) && !/복식/.test(event.title))continue;
          if(/개인전/.test(row.title) && /복식/.test(event.title))continue;
          if(event.division==="MEN" && /여자|일반부\(여\)/.test(row.title))continue;
          if(event.division==="WOMEN" && /남자|일반부\(남\)/.test(row.title))continue;
        }
        for(const {match,names} of candidates.get(replay.rank)||[]){
          const [phase,,group,sets]=match;
          if(phase==="리그"){
            if(group && replay.group && group.toUpperCase()!==replay.group)continue;
            if(/FINAL[-: ]+32/i.test(row.stage+" "+row.title))continue;
          } else if(/조별|조\s*리그|GROUP\s+STAGE/i.test(row.title))continue;
          const set=replay.set||replay.clipSet;
          if(set && (!sets || set>sets[0]+sets[1]))continue;
          if(names.some((side,i)=>replayOpponent(replay.left,side,false) &&
              replayOpponent(replay.right,names[1-i],true)))found.add(match);
        }
      }
      if(found.size!==1)continue;
      seen.add(row.id);
      const [match]=found;
      if(!matches.has(match))matches.set(match,[]);
      matches.get(match).push(replay);
    }
    const order=["풀영상","다시보기","경기 시작","세트","하이라이트"];
    for(const recordings of matches.values()){
      recordings.sort((a,b)=>order.indexOf(a.kind)-order.indexOf(b.kind) || a.set-b.set ||
        (b.row.seconds||0)-(a.row.seconds||0));
    }
    for(const event of events){
      if(!event.rubbers)continue;
      const ties=new Map(event.draw.map(g=>[g.match,event.matches[g.index]]));
      for(const [i,r] of Object.entries(event.rubbers)){
        const tie=ties.get(r.tie), game=event.matches[i];
        const videos=matches.get(game);
        if(!tie || !videos?.length)continue;
        if(!matches.has(tie))matches.set(tie,[]);
        const players=game[4].map(p=>p[0].split(" · ")[0]).join(" vs ");
        for(const video of videos){
          video.players=players;
          matches.get(tie).push({...video,rubber:game[2]});
        }
      }
    }
    return matches;
  }

  function replayLink(replay,label) {
    const link=element("a","drawReplay",label+" ↗");
    link.href=replay.url;
    link.target="_blank";
    link.rel="noopener noreferrer";
    const offset=replay.estimated ? " · 경기 기록과 송출 시각으로 추정한 시작점입니다. 실제 시작과 차이가 있을 수 있습니다." :
      replay.start ? " · 전체 영상 "+duration(replay.start)+"부터" : "";
    link.title=(replay.players ? replay.players+" · "+replay.row.event : replay.row.title)+offset;
    link.setAttribute("aria-label",label+" · "+link.title+" (새 탭)");
    return link;
  }

  function resultVideos(videos) {
    const links=element("div","resultVideos");
    for(const replay of videos){
      const source=replay.row.source==="SOOP"?"SOOP":"YouTube";
      const label=replay.start ? source+(replay.estimated?" 약 ":" ")+duration(replay.start)+"부터" :
        replay.set ? replay.set+"세트" : replay.clipSet ?
        replay.clipSet+"세트 하이라이트" : source+" "+replay.kind;
      const prefix=replay.rubber ? replay.rubber+" · " : "";
      links.append(replayLink(replay,(links.childElementCount?"":"▶ ")+prefix+label));
    }
    return links;
  }

  function replayPanel(recordings) {
    const panel=element("section","drawReplays");
    if(!recordings.length){
      panel.append(element("span","subtle","이 경기와 일치하는 다시보기 영상이 아직 없습니다."));
      return panel;
    }
    const sets=element("div","replaySets");
    for(const replay of recordings){
      const source=replay.row.source==="SOOP"?"SOOP":"YouTube";
      if(replay.set) {
        sets.append(replayLink(replay,replay.set+"세트"));
      } else {
        const link=replayLink(replay,"▶ "+source+" "+replay.kind);
        link.append(element("small","",replay.start ? "전체 영상 "+duration(replay.start)+"부터" :
          replay.row.source+(replay.row.seconds?" · "+duration(replay.row.seconds):"")));
        panel.append(link);
      }
    }
    if(sets.childElementCount)panel.append(sets);
    return panel;
  }

  function roundSize(label) {
    if (label==="결승") return 2;
    if (label==="준결승") return 4;
    return /^\d+강$/.test(label) ? parseInt(label,10) : Infinity;
  }

  // Only join adjacent knockout rounds through an unambiguous entrant ID.
  function bracketModel(event) {
    const rounds = new Map(), appearances = new Map();
    const games = event.draw.map(record=>{
      const match=event.matches[record.index], label=match[1];
      const size=roundSize(label);
      const game={...record,matchId:record.match,match,label,size,prior:[null,null],next:null};
      if (!rounds.has(size)) rounds.set(size,[]);
      rounds.get(size).push(game);
      for (const id of game.entrants) {
        if (!id) continue;
        const key=size+"/"+id;
        appearances.set(key,appearances.has(key) ? null : game);
      }
      return game;
    });
    for (const game of games) {
      const id=game.entrants[game.winner];
      if (!id || appearances.get(game.size+"/"+id)!==game) continue;
      const next=appearances.get(game.size/2+"/"+id);
      if (next) {
        game.next=next;
        next.prior[next.entrants.indexOf(id)]=game;
      }
    }
    for (const round of rounds.values()) round.sort((a,b)=>String(a.number).localeCompare(String(b.number),"ko",{numeric:true}));
    return {games,rounds,sizes:[...rounds.keys()].sort((a,b)=>b-a)};
  }

  function drawView(event,model,scroll,summary,filter,choice,replays) {
    const {sizes,rounds,games}=model;
    const query=searchText(filter.value);
    const wide=window.matchMedia("(min-width: 760px)").matches;
    const end=sizes.indexOf(Number(choice.value));
    const columns=sizes.slice(Math.max(0,end-(wide?2:1)),end+1);
    const board=element("div","drawBoard");
    const title=element("div","drawTitle");
    const move=(step)=>{
      choice.value=String(sizes[end+step]);
      choice.onchange();
    };
    const arrow=(step,text,label)=>{
      const control=button(text,"chip",()=>move(step));
      control.disabled=!sizes[end+step];
      control.setAttribute("aria-label",label);
      return control;
    };
    scroll.replaceChildren(board);
    scroll.scrollTop=0;
    function describe(game) {
      return [game.label,game.number && "No. "+game.number,event.rubbers?"승수":game.match[3]?"세트":"점수"].filter(Boolean).join(" · ");
    }

    function inspect(game,origin,offset) {
      const pane=element("div","drawDetail");
      const back=button("‹ 대진표","chip",()=>{
        scroll.replaceChildren(board);
        scroll.scrollTop=offset;
        origin.focus({preventScroll:true});
      });
      const heading=element("div","drawTitle");
      heading.append(back,element("strong","",describe(game)));
      pane.append(heading);
      if(!event.rubbers)pane.append(replayPanel(replays.get(game.match)||[]));
      if(game.match[5]) pane.append(setCard(event,game.match));
      else {
        const table=resultTable([game.match],"경기 기록",null,null,!!event.rubbers);
        if(!event.rubbers){
          table.tHead.rows[0].append(element("th","","HR"));
          game.high.forEach((value,i)=>table.tBodies[0].rows[i].insertCell().textContent=value??"—");
        }
        if(game.winner!=null) table.tBodies[0].rows[game.winner].className="drawWin";
        const link=resultLink(event.id,game.kbf && event.kbfResult);
        if (!game.kbf) {
          link.href+="?match="+encodeURIComponent(game.matchId);
          link.textContent="경기 기록지 ↗";
        }
        pane.append(table,link);
        if(event.rubbers){
          const wins=new Map();
          for(const [i,r] of Object.entries(event.rubbers)){
            if(r.tie===game.matchId)wins.set(event.matches[i],r.winner);
          }
          if(wins.size)pane.append(resultTable([...wins.keys()],"세부 경기",replays,wins));
        }
      }
      const steps=element("div","drawSteps");
      for (const [i,previous] of game.prior.entries()) {
        if(previous) steps.append(button("‹ "+game.match[4][i][0]+" · "+previous.label,"chip",()=>inspect(previous,origin,offset)));
      }
      if(game.next) steps.append(button(game.next.label+" 경기 ›","chip forward",()=>inspect(game.next,origin,offset)));
      pane.append(steps);
      scroll.replaceChildren(pane);
      scroll.scrollTop=0;
      back.focus({preventScroll:true});
    }

    function card(game,highlight="") {
      const [,,,sets,players]=game.match;
      const node=button("","drawGame",()=>inspect(game,node,scroll.scrollTop));
      node.dataset.round=game.label;
      const primary=replays.get(game.match)?.[0];
      const direct=primary && !primary.set && primary.kind!=="하이라이트";
      const header=element("span","drawMeta",direct ? game.label+" · "+(event.rubbers?"승수":sets?"세트":"점수") : describe(game));
      node.title=describe(game)+" 경기 기록";
      node.append(header);
      players.forEach(([name,,score],i)=>{
        const won=game.winner===i;
        const row=element("span","drawSide"+(won?" drawWin":""));
        if (highlight && searchText(name).includes(highlight)) row.classList.add("drawHit");
        const value=element("b","",String(sets ? sets[i] : score));
        row.append(element("span","drawName",name));
        if(won) row.append(element("small","",game.size===2?"우승":"승"));
        row.append(value);
        node.append(row);
      });
      if(!direct)return node;
      const tile=element("div","drawTile");
      tile.append(node,replayLink(primary,primary.rubber?"▶ "+primary.rubber:"▶ 영상"));
      return tile;
    }

    if(query) {
      const paths=new Map();
      for(const game of games) game.match[4].forEach(([name],i)=>{
        if(!searchText(name).includes(query)) return;
        const key=game.entrants[i] || game.index+"/"+i;
        if(!paths.has(key))paths.set(key,{name,games:[]});
        paths.get(key).games.push(game);
      });
      summary.replaceChildren(element("span","","전체 라운드 · "+paths.size+"명/팀"),resultLink(event.id,event.kbfResult));
      if(!paths.size) board.append(element("p","subtle","일치하는 선수가 없습니다."));
      for(const path of paths.values()) {
        path.games.sort((a,b)=>b.size-a.size);
        board.append(element("h3","setRound",path.name+" · "+path.games.length+"경기"));
        const list=element("div","drawPath");
        path.games.forEach((game,i)=>{
          const node=card(game,query);
          if(game.next && game.next===path.games[i+1])node.classList.add("drawLinked");
          list.append(node);
        });
        board.append(list);
      }
      return;
    }
    const labels=columns.map(n=>rounds.get(n)[0].label);
      summary.replaceChildren(element("span","","경기를 누르면 상세 기록이 열립니다."),resultLink(event.id,event.kbfResult));
    title.append(arrow(-1,"‹","이전 라운드"),element("strong","",labels.join("  →  ")),arrow(1,"›","다음 라운드"));
    board.append(title);
    const shown=new Set();
    function tree(group,layer) {
      const grid=element("div","drawGrid");
      grid.style.setProperty("--cols",String(layer+1));
      function place(game,col,line,out) {
        if(shown.has(game))return;
        shown.add(game);
        const cell=element("div","drawCell"+(out?" "+out:""));
        cell.style.gridColumn=String(col+1);
        cell.style.gridRow=line+" / span "+2**col;
        cell.append(card(game));
        grid.append(cell);
        if(!col)return;
        game.prior.forEach((previous,side)=>{
          const slot=line+side*2**(col-1);
          if(!previous || previous.size!==columns[col-1]){
            const gap=element("div","drawGap");
            gap.style.gridColumn=String(col);
            gap.style.gridRow=slot+" / span "+2**(col-1);
            gap.append(element("span","",game.match[4][side][0]),element("span","","이전 경기 미확인"));
            grid.append(gap);
            return;
          }
          cell.classList.add("drawIn");
          place(previous,col-1,slot,side?"drawUp":"drawDown");
        });
      }
      group.forEach((game,i)=>place(game,layer,1+i*2**layer,""));
      board.append(grid);
    }
    for(let col=columns.length-1;col>=0;col--){
      const group=rounds.get(columns[col]).filter(game=>!shown.has(game));
      if(!group.length)continue;
      if(col<columns.length-1)board.append(element("h3","setRound",labels[col]+" · 다음 경기 연결 미확인"));
      tree(group,col);
    }
  }

  function resultView(container, events) {
    const controls = element("div","resultControls");
    const division = element("select");
    division.setAttribute("aria-label","세부 종목");
    const priority = {PBA:0,LPBA:1,MEN:2,WOMEN:3};
    const club=e=>e.id.startsWith("kbf:club:");
    events.sort((a,b)=>club(a)-club(b) || (priority[a.division]??4)-(priority[b.division]??4)
      || b.start.localeCompare(a.start) || (club(a)?a.title.localeCompare(b.title,"ko"):0));
    events.forEach((e,i)=>{
      const label = e.org==="KBF" ? e.title.split(" · ").pop() : e.division;
      division.add(new Option(label+" · "+e.start,i));
    });
    if (events.length>1) {
      const index = events.findIndex(e=>e.division===league);
      if (index>=0) division.selectedIndex=index;
      controls.append(division);
    }
    const tabs = element("div","resultStages");
    const roundChoice = element("select","resultRound");
    roundChoice.setAttribute("aria-label","라운드 선택");
    const filter = element("input");
    filter.type = "search";
    filter.placeholder = "선수명 검색";
    filter.setAttribute("aria-label","결과에서 선수명 검색");
    const summary = element("p","resultSummary");
    summary.setAttribute("role","status");
    const scroll = element("div","resultScroll");
    scroll.tabIndex = 0;
    const search = element("div","resultSearch");
    search.append(roundChoice,filter);
    controls.append(tabs,search,summary);
    container.append(controls,scroll);

    const dialog=container.closest("dialog");
    let linked, archive, recent, backfill;
    function recordings(){
      if(!linked || archive!==cached.archive || recent!==cached.recent || backfill!==cached.backfill){
        backfill=cached.backfill;
        archive=cached.archive;
        recent=cached.recent;
        const rows=replayRows(archive,recent);
        const late=events.flatMap(e=>e.clubReplays||[]);
        linked=matchReplays(events,late.length ? [...rows,...late] : rows);
      }
      return linked;
    }
    const wide=window.matchMedia("(min-width: 760px)");
    const resize=()=>{if(dialog.classList.contains("withDraw"))roundChoice.onchange();};
    wide.addEventListener("change",resize);
    dialog.addEventListener("close",()=>wide.removeEventListener("change",resize),{once:true});
    function selectDivision() {
      const event = events[division.selectedIndex];
      const model=event.draw?.length ? bracketModel(event) : null;
      const winners=new Map((event.draw||[]).map(r=>[event.matches[r.index],r.winner]));
      for(const [i,r] of Object.entries(event.rubbers||{})) winners.set(event.matches[i],r.winner);
      const phases = [...new Set(event.matches.map(m=>m[0]))];
      let selected = phases.includes("토너먼트") ? "토너먼트" : phases[0];
      filter.value = "";
      function updateRounds() {
        if(selected==="대진표"){
          roundChoice.replaceChildren(...[...model.sizes].reverse().map(n=>new Option(model.rounds.get(n)[0].label,String(n))));
          roundChoice.selectedIndex=0;
          roundChoice.hidden=model.sizes.length<2;
          return;
        }
        const labels = [...new Set(event.matches.filter(row=>row[0]===selected).map(row=>row[1]))];
        if (selected==="토너먼트" || selected==="세부 경기") labels.sort((a,b)=>roundSize(a)-roundSize(b));
        roundChoice.replaceChildren(new Option("전체 라운드",""));
        for (const label of labels) roundChoice.add(new Option(label,label));
        roundChoice.hidden=labels.length<2;
      }
      updateRounds();
      function render() {
        for (const tab of tabs.children) tab.setAttribute("aria-pressed",String(tab.dataset.stage===selected));
        const query = searchText(filter.value);
        const bracket=selected==="대진표";
        dialog.classList.toggle("withDraw",bracket);
        roundChoice.hidden=bracket ? !!query || model.sizes.length<2 : roundChoice.options.length<3;
        filter.placeholder=bracket?"선수 진출 경로 검색":"선수명 검색";
        if(bracket) return drawView(event,model,scroll,summary,filter,roundChoice,recordings());
        const replays=recordings();
        const rounds = new Map();
        let count = 0;
        let withVideo = 0;
        for (const match of event.matches) {
          const [phase,round,,,players] = match;
          if (roundChoice.value && roundChoice.value!==round) continue;
          if (phase!==selected || !players.some(row=>searchText(row[0]).includes(query))) continue;
          if (!rounds.has(round)) rounds.set(round,[]);
          rounds.get(round).push(match);
          if(replays.has(match))withVideo++;
          count++;
        }
        const status = event.matches.length<event.total ? " · "+(event.note||"일부 미확인") : "";
        const videoCount=withVideo ? " · 영상 "+withVideo+"경기" : "";
        summary.replaceChildren(element("span","",selected+" "+count+"경기"+videoCount+status),resultLink(event.id,event.kbfResult));
        const nodes = [];
        for (const option of roundChoice.options) {
          const label=option.value, rows=rounds.get(label);
          if (!rows) continue;
          rows.sort((a,b)=>a[2].localeCompare(b[2],"ko",{numeric:true}));
          const title=label+" · "+rows.length+"경기";
          if (rows.some(row=>row[5])) {
            nodes.push(element("h3","setRound",title));
            for (const row of rows) nodes.push(row[5] ? setCard(event,row,replays.get(row)) : resultTable([row],label,replays));
          } else nodes.push(resultTable(rows,title,replays,winners,!!event.rubbers && selected==="토너먼트"));
        }
        scroll.replaceChildren(...(count ? nodes : [element("p","subtle","이 단계에 검색한 선수의 경기가 없습니다.")]));
        scroll.scrollTop = 0;
      }
      tabs.replaceChildren();
      const views=["리그","토너먼트","세부 경기","기타"].filter(p=>phases.includes(p));
      if(model) views.push("대진표");
      for (const stage of views) {
        const label=stage==="대진표"?stage:stage+" 결과";
        const tab = button(label,"chip",()=>{selected=stage;updateRounds();render();});
        tab.dataset.stage = stage;
        tabs.append(tab);
      }
      filter.oninput = render;
      roundChoice.onchange = render;
      render();
    }
    division.onchange = selectDivision;
    selectDivision();
  }

  const clubDirectory = "KBF 생활체육 결과";
  async function openResults(name, clubOnly=false) {
    const dialog = element("dialog","resultDialog");
    dialog.setAttribute("aria-labelledby","resultTitle");
    const header = element("div","resultHeader");
    const title = element("h2","",clubOnly ? name.split(" · ").slice(2).join(" · ") : name);
    title.id = "resultTitle";
    const close = button("닫기","chip",()=>dialog.close());
    header.append(title,close);
    const content = element("div","resultBody");
    content.append(element("p","subtle","경기 결과를 불러오고 있습니다."));
    dialog.append(header,content);
    dialog.onclose = ()=>dialog.remove();
    document.body.append(dialog);
    dialog.showModal();
    try {
      if (name===clubDirectory) {
        const manifest = await resultFile("index");
        const names=Object.keys(manifest).filter(k=>k.startsWith("KBF 생활체육 · ")).sort().reverse();
        const list=element("div","chips");
        for(const key of names) {
          list.append(button(key.slice("KBF 생활체육 · ".length),"chip",()=>{
            dialog.close();
            openResults(key,true);
          }));
        }
        content.replaceChildren(names.length ? list : element("p","subtle","아직 등록된 생활체육 결과가 없습니다."));
        return;
      }
      if (!resultIndex) {
        const manifest = await resultFile("index");
        const index = new Map();
        for (const [alias,ids] of Object.entries(manifest)) {
          const key = resultKey(alias);
          if (!index.has(key)) index.set(key,new Set());
          for (const id of ids) index.get(key).add(id);
        }
        resultIndex = index;
      }
      if (!dialog.open) return;
      const ids = resultIndex.get(resultKey(name));
      if (!ids?.size) {
        content.replaceChildren(element("p","subtle","이 대회에 연결된 경기 기록이 아직 없습니다."),resultLink());
        return;
      }
      const events = await Promise.all([...ids].map(resultFile));
      if (!dialog.open) return;
      content.replaceChildren();
      resultView(content,events);
    } catch {
      resultIndex = null;
      content.replaceChildren(element("p","subtle","경기 기록을 불러오지 못했습니다."),
        button("다시 시도","chip",()=>{dialog.close();openResults(name,clubOnly);}));
    }
  }

  function draw(error=readFailed[active]) {
    if (!active) return;
    const live = active==="live", data = cached[active], expired = live && stale(data);
    const recent = !live && cached.recent;
    if(!live)$("broadcastHelp").textContent=replayHelp();
    const warnings = data?.errors || [];
    $("broadcastStatus").textContent = data
      ? (expired ? "중계 상태 갱신 대기" : live ? "중계 목록 갱신" : "전체 다시보기 갱신") + " · "+time(data.checked)+" (한국시간)"
        +(error ? (live?" · 최신 목록을 불러오지 못했습니다.":" · 저장된 다시보기 목록 표시") : warnings.length ? " · 일부 출처 확인 지연" : "")
        +" · "+(live ? liveHealth(data) : collectionHealth(data.health,1))
      : error ? "영상 목록을 불러오지 못했습니다." : "영상 목록을 확인하고 있습니다.";
    if(live && data?.discovery==="atom") $("broadcastStatus").textContent+=data.officialChecked ? " · SOOP · 빌리보드 · YouTube 확인 기준" : " · SOOP 및 빌리보드 확인 기준";
    if(!live && replayWindow()){
      const delayed=readFailed.recent || missingReplayTick();
      $("broadcastStatus").textContent+=(recent ? " · 최신 경기 확인 "+time(recent.checked) : "")
        +(delayed ? " · 최신 경기 확인 지연" : recent.errors?.length ? " · 최신 경기 일부 출처 확인 지연" : "");
    }
    const query = queries[active].trim();
    const words = query.split(/\s+/).map(searchText).filter(Boolean);
    const observed = live ? observedMatches(data) : [];
    const signature = JSON.stringify([active,league,query,onlyFavorites,replayOrder,data?.checked,recent?.checked,!live && cached.backfill?.length,expired,error,observed.map(row=>row.id),[...expanded]]);
    if (lastLayout===signature) return;
    lastLayout=signature;
    $("watchAll").setAttribute("aria-pressed",String(!onlyFavorites));
    $("watchOnly").setAttribute("aria-pressed",String(onlyFavorites));
    const players = [...favorites.player.keys()];
    const groups=new Map();
    let count=0;
    function matchesFilters(row) {
      if (league && !rowLeagues(row).includes(league)) return false;
      if (onlyFavorites && !favorites.event.has(searchText(row.event))) {
        const title = searchText(row.title);
        if (!players.some(name=>title.includes(name))) return false;
      }
      if (query) {
        const fields=[row.event,row.title].map(searchText);
        if (!words.length || !words.every(word=>fields.some(field=>field.includes(word)))) return false;
      }
      return true;
    }
    const rows = live ? data?.items || [] : replayRows(data,recent);
    for (const row of expired ? [] : observed.length ? rows.concat(observed) : rows) {
      if (live && row.endedAt) continue;
      if (!live && row.id.startsWith("yt:") && (!(row.publishedAt || row.verifiedReplayAt) || (row.airedAt && !row.endedAt))) continue;
      if (!matchesFilters(row)) continue;
      if (!groups.has(row.event)) groups.set(row.event,[]);
      groups.get(row.event).push(row);
      count++;
    }
    const incomplete = live && (expired || error || warnings.length > 0);
    $("broadcastCount").textContent=(query || onlyFavorites) && data && !expired && !(incomplete && !count) ? groups.size+"개 대회 · "+count+"개 영상" : "";
    const sections=[];
    for (const [name,rows] of groups) {
      const section=element("section","matchGroup"), head=element("div","matchHeading");
      const saved = favorites.event.has(searchText(name));
      const star = button(saved ? "★ 찜함" : "☆ 대회 찜","chip",()=>changeFavorite("event",name,!saved),saved);
      star.setAttribute("aria-label",name+(saved ? " 찜 해제" : " 대회 찜"));
      const heading = element("h2","",name);
      if (!live) {
        const result = button("결과","chip resultButton",()=>openResults(name));
        result.setAttribute("aria-label",name+" 결과");
        result.setAttribute("aria-haspopup","dialog");
        const pair = element("div","resultHeading");
        pair.append(heading,result);
        head.append(pair);
      } else head.append(heading);
      head.append(star,element("span","",rows.length+"개 경기 영상"));
      const grid=element("div","matchGrid"), key=active+"/"+name, limit=live ? rows.length : expanded.get(key)||4;
      if (live) {
        grid.append(...rows.slice(0,limit).map(r=>matchCard(r,true)));
      } else {
        const matches=rows.map(row=>({row,info:replayInfo(row)}));
        matches.sort((a,b)=>{
          if (replayOrder==="round") {
            const difference=(b.info.stage?.rank ?? -1)-(a.info.stage?.rank ?? -1);
            if (difference) return difference;
          }
          return newest(a,b);
        });
        grid.append(...matches.slice(0,limit).map(({row,info})=>matchCard(row,false,info)));
      }
      section.append(head,grid);
      if (rows.length>limit) {
        const more=button("경기 더 보기 ("+(rows.length-limit)+")","chip",()=>{
          expanded.set(key,limit+12);draw();
        });
        more.setAttribute("aria-label",name+" 경기 더 보기");section.append(more);
      }
      sections.push(section);
    }
    if (incomplete) {
      const youtubeDelayed = warnings.some(name=>name!=="SOOP" && name!=="빌리보드");
      const delayed = [youtubeDelayed && "YouTube", ...["SOOP","빌리보드"].filter(name=>warnings.includes(name))].filter(Boolean);
      const message = expired || error ? "최신 중계 목록을 확인하지 못했습니다." : delayed.join("·")+" 중계 상태 확인이 지연되고 있습니다.";
      const boardDelayed = warnings.includes("빌리보드") && data?.tableLastSuccess;
      const last = boardDelayed || (youtubeDelayed && data?.youtubeLastSuccess);
      const previous = last || data?.health?.success;
      const pending = Object.values(data?.billiboard?.pending || {}).sort((a,b)=>Number(a.table)-Number(b.table));
      const byTime = new Map();
      for (const {table,lastLiveAt} of pending) {
        if (!byTime.has(lastLiveAt)) byTime.set(lastLiveAt,[]);
        byTime.get(lastLiveAt).push(table);
      }
      for (const [lastLiveAt,tables] of byTime) {
        sections.push(element("p","subtle",tables.join("·")+"번 테이블 · 상태 확인 지연"+
          (lastLiveAt ? " · 마지막 송출 확인 "+time(lastLiveAt)+" (한국시간)" : "")));
      }
      sections.push(element("p","subtle",message+(previous ? " · "+(boardDelayed?"빌리보드":last?"YouTube":"전체 출처")+" 마지막 정상 확인 "+time(previous)+" (한국시간)" : "")));
    }
    if (!sections.length && data) sections.push(element("p","matchEmpty",expired ? "최근 중계 상태를 확인하고 있습니다."
      : onlyFavorites && !favorites.player.size && !favorites.event.size ? "선수나 대회를 찜하면 여기에 경기가 표시됩니다."
      : query && rows.length ? "이 분류에는 검색어와 일치하는 경기가 없습니다."
      : onlyFavorites ? (live ? "현재 목록에 찜한 선수나 대회의 생중계가 없습니다." : "현재 분류에 찜한 선수나 대회의 영상이 없습니다.")
      : live ? (data.discovery==="atom" && !data.officialChecked ? "SOOP과 빌리보드에서 현재 확인된 생중계가 없습니다." : "현재 진행 중인 대회 중계가 없습니다.")
      : "이 분류에 등록된 대회 영상이 없습니다."));
    $("broadcastGroups").replaceChildren(...sections);
  }

  const replayCacheName="handiup-replays-"+new URL("./",location.href).pathname;
  const replayCacheKey=new URL("broadcast-archive.json",location.href).href;
  async function savedReplays(){
    if(!("caches" in window))return;
    const response=await (await caches.open(replayCacheName)).match(replayCacheKey);
    if(response)return response.json();
  }
  function validFeed(data){
    return Array.isArray(data?.items) && Number.isFinite(Date.parse(data.checked));
  }
  async function keepReplays(data){
    if(!("caches" in window))return;
    const cache=await caches.open(replayCacheName);
    const prior=await cache.match(replayCacheKey);
    if(prior && Date.parse(prior.headers.get("Last-Modified"))>=Date.parse(data.checked))return;
    await cache.put(replayCacheKey,new Response(JSON.stringify(data),{headers:{
      "Content-Type":"application/json","Last-Modified":new Date(data.checked).toUTCString()
    }}));
  }
  let pollTimer;
  async function refresh() {
    clearTimeout(pollTimer);
    const mode=active;
    if (!mode || document.hidden) return;
    if (mode==="live") draw();
    if (busy[mode]) return;
    const live=mode==="live", fast=!live && replayWindow();
    busy[mode]=true;
    try {
      const read = async (url, headers={}, target=mode) => {
        const response=await fetch(url,{headers,cache:"no-store",signal:AbortSignal.timeout(10000)});
        const origin=url.startsWith("https://api.github.com/");
        if(origin) {
          const left=Number(response.headers.get("x-ratelimit-remaining"));
          const reset=Number(response.headers.get("x-ratelimit-reset"))*1000;
          if(reset>Date.now()) nextOriginCheck=Date.now()+Math.max(15000,(reset-Date.now())/Math.max(1,left-5));
        }
        if(!response.ok) throw Error("feed");
        const data=await response.json();
        if(!validFeed(data)) throw Error("feed");
        const checked=Date.parse(data.checked), previous=Date.parse(cached[target]?.checked);
        if(!cached[target] || checked>previous || (live && checked===previous && origin && !liveFromOrigin)){
          cached[target]=data;
          if(live){
            liveFromOrigin=origin;
            readFailed[mode]=false;
            lastLayout="";
            if(active===mode)draw();
          }
        }
      };
      // A raw branch URL can keep pointing to an older commit at the CDN.
      // Consult the origin for live status, respecting its advertised read budget.
      const suffix=mode+".json?t="+Math.floor(Date.now()/(live?15000:60000));
      const needArchive=!live && (!fast || !cached.archive || Date.now()>=nextArchiveRead);
      const feeds=[(async()=>{
        if(!live && !needArchive)return;
        let failed = false;
        try { await read(root+suffix); }
        catch (error) {
          if (!live) throw error;
          failed = true;
        }
        if (live && (failed || stale(cached.live))) {
          await read(root.replace("/broadcast-data/", "/refs/heads/broadcast-data/")+suffix);
        }
      })()];
      if(!live){
        if(!cached.backfill)feeds.push((async()=>{
          const response=await fetch("match-results/extra/replays.json",{
            cache:"no-cache",signal:AbortSignal.timeout(8000)
          });
          if(!response.ok)return;
          const items=await response.json();
          if(Array.isArray(items))cached.backfill=items;
        })());
        feeds.push((async()=>{
          const url=root+"recent.json?t="+Math.floor(Date.now()/60000);
          try {
            await read(url,{},"recent");
            readFailed.recent=false;
          } catch { readFailed.recent=true; }
          // A cached branch tip can predate the most recent quarter-hour update.
          if(fast && (readFailed.recent || missingReplayTick())){
            try {
              await read(url.replace("/broadcast-data/","/refs/heads/broadcast-data/"),{},"recent");
              readFailed.recent=false;
            } catch { /* Keep the most recent successful read and its timestamp. */ }
          }
        })());
      }
      if(live && Date.now()>=nextOriginCheck){
        nextOriginCheck=Date.now()+75000;
        feeds.push(read("https://api.github.com/repos/kimbbiru/handi-up/contents/broadcast-live.json?ref=broadcast-data&t="+Math.floor(Date.now()/15000),
          {Accept:"application/vnd.github.raw+json"}));
      }
      const results=await Promise.allSettled(feeds);
      if(live ? results.every(result=>result.status==="rejected") : results[0].status==="rejected") throw Error("feed");
      if(needArchive)nextArchiveRead=Date.now()+hour;
      if (live && !cached.live?.billiboard && cached.live?.candidates?.length) {
        await checkPbaTables();
      }
      readFailed[mode]=false; if(active===mode) draw();
      if(needArchive)await keepReplays(cached[mode]).catch(()=>{});
    } catch {
      readFailed[mode]=true;
      if (!live && !cached[mode]) {
        try {
          const saved=await savedReplays().catch(()=>null);
          if(validFeed(saved))cached[mode]=saved;
          else{
            const response=await fetch("broadcast-archive.json");
            if(response.ok){
              const seed=await response.json();
              if(validFeed(seed))cached[mode]=seed;
            }
          }
        } catch { /* The seed is optional when offline. */ }
      }
      if(active===mode) draw(true);
    } finally {
      busy[mode]=false;
      if (active===mode && !document.hidden) {
        // Check shortly after the worker's quarter-hour tick. Re-evaluate at KST midnight.
        const now=Date.now();
        let interval=hour;
        if(!live && replayWindow(now)){
          interval=quarterHour-((now+quarterHour-90000)%quarterHour);
          const remaining=Date.parse(cached.recent?.until)-now;
          if(remaining>0)interval=Math.min(interval,remaining);
          interval=Math.min(interval,24*hour-((now+6*hour)%(24*hour))); // 03:00 KST
          if(readFailed.recent || missingReplayTick(now))interval=Math.min(interval,60000);
          if(nextArchiveRead>now)interval=Math.min(interval,nextArchiveRead-now);
        }else if(!live){
          interval=Math.min(hour,24*hour-((now+9*hour)%(24*hour)));
        }
        pollTimer=setTimeout(refresh, live || readFailed[mode] ? 15000 : interval);
      }
    }
  }

  function open(mode) {
    if (mode===active) return;
    clearTimeout(pollTimer);
    active=mode; league=""; lastLayout=""; expanded.clear();
    $("broadcasts").hidden=!mode;
    if (!mode) return;
    openFavorites();
    $("broadcastTitle").textContent=mode==="live" ? "LIVE" : "대회 다시보기";
    const input=$("broadcastQuery");
    input.value=queries[mode];
    input.oninput=()=>{queries[mode]=input.value;draw();};
    $("replayOrderLabel").hidden=mode==="live";
    $("replayOrder").value=replayOrder;
    $("replayOrder").onchange=event=>{replayOrder=event.target.value;draw();};
    $("broadcastHelp").textContent=mode==="live" ? "진행 중인 경기를 자동으로 확인합니다." : replayHelp();
    function filters(){
      $("broadcastFilters").replaceChildren(...formats.map((label,i)=>button(label,"chip",()=>{
        league=i ? label : "";filters();draw();
      },i ? league===label : !league)));
      if (mode!=="live") {
        const clubs=button(clubDirectory,"chip",()=>openResults(clubDirectory));
        clubs.setAttribute("aria-haspopup","dialog");
        $("broadcastFilters").append(clubs);
      }
    }
    filters();draw();refresh();
  }
  window.addEventListener("online", refresh);
  window.addEventListener("pageshow", event=>{if(event.persisted)refresh();});
  document.addEventListener("visibilitychange", ()=>{
    if (document.hidden) clearTimeout(pollTimer);
    else refresh();
  });
  return {open};
})();
