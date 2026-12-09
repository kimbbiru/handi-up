"use strict";
const infoState = {ranking:"PBA",schedule:"전체",news:"전체",social:"전체",purpose:"전체",period:"진행·예정",region:"",scheduleMode:"달력",day:"",openOnly:false};
const defaultEntryFilters = {region:"",individual:"",team:"",division:"기본"};
const entryFilters = {...defaultEntryFilters};
const entryRegions = ["강원","경기","경남","경북","광주","대구","대전","부산","서울","세종","울산","인천","전남","전북","제주","충남","충북","해외","지역 미확인"];
let savedEntryProfile=null;
function validEntryProfile(profile){
 const score=value=>typeof value==="string" && (value==="" || (/^[1-9]\d*$/.test(value) && Number.isSafeInteger(Number(value))));
 return profile && (profile.region==="" || entryRegions.includes(profile.region))
  && ["기본","여성"].includes(profile.division) && score(profile.individual) && score(profile.team);
}
function restoreScheduleProfile(){
 savedEntryProfile=null;
 try{
  const record=JSON.parse(localStorage.getItem(scheduleProfileKey));
  if(validEntryProfile(record))savedEntryProfile={region:record.region,individual:record.individual,team:record.team,division:record.division};
 }catch{ /* An unreadable profile opens the default calendar. */ }
 Object.assign(entryFilters,savedEntryProfile||defaultEntryFilters);
 Object.assign(infoState,{openOnly:!!savedEntryProfile,scheduleMode:savedEntryProfile?"목록":"달력",
  schedule:"전체",boardMode:false,purpose:"전체",period:"진행·예정",region:"",day:""});
}
const rankLabels = {"PBA":"PBA","LPBA":"LPBA","KBF 남자":"KBF 전문선수 남자","KBF 여자":"KBF 전문선수 여자","UMB 남자":"UMB 3쿠션 남자","UMB 여자":"UMB 3쿠션 여자"};
const officialRanks = {
 PBA:"https://www.pbatour.org/ko/stats/ranking_point/index?leagueCode=PBA1",
 LPBA:"https://www.pbatour.org/ko/stats/ranking_point/index?leagueCode=LPBA1",
 KBF:"https://www.k-billiards.or.kr/posts/ranking/index",UMB:"https://www.umb-carom.org/ranking"
};
const eventSources = [
 ["프로·전문선수","PBA TOUR 전체 일정","정규 투어 · 드림투어 · 팀리그","https://pbatour.org/ko/tournament/schedule/index"],
 ["프로·전문선수","대한당구연맹","국내외 공인 대회 공고","https://www.k-billiards.or.kr/"],
 ["프로·전문선수","KBF 대회 플랫폼","대회 요강 · 남녀 세부 종목 · 대진표","https://kbfapp.cuesco.net/competitions"],
 ["프로·전문선수","UMB 캘린더","월드컵 · 남녀 세계선수권","https://www.umb-carom.org/calendar"],
 ["지역·생활체육","KBF 디비전","지역별 생활체육 리그","https://kbfnow.or.kr/"],
 ["지역·생활체육","한국동호인당구협회","동호인 개인전 · 스카치","https://ikaba.org/"],
 ["지역·생활체육","서울특별시당구연맹","서울 대회 게시판","http://www.seoulbf.or.kr/bbs/board.php?bo_table=info_game"],
 ["지역·생활체육","경기도당구연맹","경기 시·군 대회 공지 및 접수","https://www.gbpa.or.kr/gbpa/competition_list.php"],
 ["지역·생활체육","전국 시·도 당구연맹","지역별 연맹 안내","https://www.k-billiards.or.kr/html/show/league"],
 ["당구장·커뮤니티","당구맵","전국 대회 일정·참가 요강","https://www.dangumap.com/대회/"],
 ["당구장·커뮤니티","대대당구","핸디별 구장 대회 · 신청","https://xn--2e0b78huaa.com/competitions/list"],
 ["당구장·커뮤니티","동호인 대회 공고 게시판","공개 모집·접수 안내","https://cafe.naver.com/f-e/cafes/24485008/menus/265?viewType=L"],
 ["당구장·커뮤니티","당구대회 모아","지역별 대회 포스터와 요강","https://www.billiardmoa.com/"],
 ["당구장·커뮤니티","빌리보드","당구클럽 대회 공지","https://www.billiboard.co.kr/web/help/news.asp"],
 ["당구장·커뮤니티","MK빌리어드뉴스 대회정보","전국대회와 지역 오픈전 소식","https://mkbn.mk.co.kr/m/list/contest/"],
 ["당구장·커뮤니티","네이버 카페","3쿠션 대회 모집 검색","https://section.cafe.naver.com/ca-fe/home/search/articles?q=3쿠션%20대회"],
 ["당구장·커뮤니티","다음 카페","3쿠션 대회 커뮤니티 검색","https://search.daum.net/search?w=cafe&q=3쿠션%20대회"]
];
function sourceLink(label,url,cls="sourceLink"){
 const a=element("a",cls,label);a.href=url;a.target="_blank";a.rel="noopener noreferrer";return a;
}
function choices(node,values,field,route,labels={}){
 const existing=Array.from(node.children);
 if(existing.length===values.length && existing.every((b,i)=>b.dataset.field===field && b.dataset.value===values[i])){
  for(const b of existing){
   const label=labels[b.dataset.value]||b.dataset.value;
   if(b.textContent!==label)b.textContent=label;
   b.setAttribute("aria-pressed",String(infoState[field]===b.dataset.value));
  }
  return;
 }
 node.replaceChildren(...values.map(value=>{
  const chip=button(labels[value]||value,"chip",()=>{infoState[field]=value;if(field==="schedule")infoState.boardDay="";showBriefing(route);},infoState[field]===value);
  chip.dataset.field=field;chip.dataset.value=value;return chip;
 }));
}
function rankingView(data,out){
 choices($("briefFilters"),Object.keys(rankLabels),"ranking","ranking",rankLabels);
 const key=infoState.ranking,rank=data.ranks[key];
 out.append(element("h2","",rankLabels[key]+" 선수 랭킹"));
 if(!rank){out.append(element("p","","순위 자료를 준비하고 있습니다."));return;}
 out.append(element("p","subtle",rank.edition+" 기준 · "+rank.rows.length+"명 · 비쿠 레코드 집계"));
 const links=element("div","sourceLinks");links.append(sourceLink("협회 공식 랭킹 ↗",officialRanks[key.split(" ")[0]]),sourceLink("집계 원문 ↗",rank.url));out.append(links);
 const table=element("table","rankTable"),head=table.createTHead().insertRow(),body=table.createTBody();
 for(const label of ["순위","선수","포인트"]){const cell=element("th","",label);cell.scope="col";head.append(cell);}
 for(const row of rank.rows){const tr=body.insertRow();for(const value of row)tr.insertCell().textContent=value;}
 out.append(table);
}
function newsView(data,out){
 const stories=Object.entries(data.news).flatMap(([source,feed])=>feed.items.map(a=>({
  ...a,source,topic:a.topic==="산업·장비" ? "용품" : a.topic
 }))).sort((a,b)=>b.date.localeCompare(a.date));
 const themes=[...new Set(stories.map(a=>a.topic))];
 choices($("briefFilters"),["전체",...themes],"news","news");
 for(const theme of themes.filter(t=>infoState.news==="전체"||infoState.news===t)){
  const grid=element("div","newsGrid");
  out.append(element("h2","",theme),grid);
  for(const a of stories.filter(s=>s.topic===theme)){
   const link=sourceLink("",a.url,"newsCard"),image=element("img");
   image.src=a.image;image.alt="";image.loading="lazy";image.referrerPolicy="no-referrer";
   image.onerror=()=>{image.hidden=true;};
   link.append(image,element("small","",a.source+(a.date?" · "+a.date:"")),element("h3","",a.title),element("p","",a.summary));grid.append(link);
  }
 }
 if(!themes.length)out.append(element("p","","현재 불러온 뉴스가 없습니다."));
}
const kstDay = new Intl.DateTimeFormat("sv-SE",{timeZone:"Asia/Seoul"});
const entryMaxAge = 12*60*60*1000;
let nextEntryUpdate;
let lastEntryRead=Date.now(),readingEntries=false;
function refreshScheduleIfDue(){
 if(readingEntries||Date.now()-lastEntryRead<300000||!["schedule","news","ranking"].includes(page()))return;
 lastEntryRead=Date.now();readingEntries=true;
 const script=document.createElement("script");
 script.src="briefing-data.js?refresh="+lastEntryRead;
 script.onload=()=>{if(["schedule","news","ranking"].includes(page()))showBriefing(page());};
 for(const event of ["load","error"])script.addEventListener(event,()=>{readingEntries=false;script.remove();},{once:true});
 document.head.append(script);
}
function registration(e,today,now=Date.now()){
 if(e.cancelledBy||e.cancellationUrl)return "대회 취소";
 if(e.end<today || (e.entryUntil && e.entryUntil<today) || Date.parse(e.entryDeadline)<=now || e.entryState==="closed")return "접수 마감";
 if(Date.parse(e.entryFrom)>now || e.entryState==="upcoming")return "접수 예정";
 if(!["open","waitlist"].includes(e.entryState))return "접수 여부 미확인";
 if(!(Date.parse(e.entryChecked)+entryMaxAge>now))return "접수 재확인 필요";
 if(e.entryState==="waitlist")return "대기 접수";
 return e.entryUrl || e.entryPortal ? "신청 가능" : "접수 여부 미확인";
}
function deadlineText(e){
 if(!e.entryUntil)return "마감일 미확인";
 const cutoff=e.entryDeadline && new Date(e.entryDeadline);
 let hhmm=cutoff ? new Intl.DateTimeFormat("ko-KR",{timeZone:"Asia/Seoul",hour:"2-digit",minute:"2-digit",hourCycle:"h23"}).format(cutoff) : "";
 if(hhmm==="00:00" && kstDay.format(cutoff)>e.entryUntil)hhmm="24:00";
 return "신청 마감 "+e.entryUntil+(hhmm?" "+hhmm:"");
}
const eventPinPrefix="solo-handicap-up.v1.event-pin.";
let pinnedKeys=new Set(),pinClock;
function eventPinKey(e){
 if(e.stableId)return eventPinPrefix+e.stableId;
 const dedicated=/\/competitions\/[^/]+\/detail$|\/events\/\d+|[?&](?:pIdx|TourCode|bc_id)=/i.test(e.url);
 return eventPinPrefix+(dedicated?e.url:e.name.normalize("NFKC").replace(/\s+/g,"")+"|"+e.start);
}
function pinSnapshot(e){
 return {name:e.name,start:e.start,end:e.end,place:e.place,url:e.url,eligibility:e.eligibility,fee:e.fee,entryUntil:e.entryUntil,entryDeadline:e.entryDeadline,entryState:e.entryState,cancelledBy:e.cancelledBy,cancellationUrl:e.cancellationUrl};
}
function eventPinKeys(e) {
 return [...new Set([eventPinKey(e), ...[e.noticePinId,...(e.pinAliases||[])].filter(Boolean).map(id=>eventPinPrefix+id)])];
}
function pinButton(e,keys=eventPinKeys(e)){
 const kept=keys.some(key=>pinnedKeys.has(key));
 const control=button(kept?"★ 찜 해제":"☆ 찜하기","chip pinButton",()=>{
  try{
   if(kept){for(const key of keys)localStorage.removeItem(key);}
   else localStorage.setItem(keys[0],JSON.stringify(pinSnapshot(e)));
  }catch{notify("대회 찜을 변경할 수 없습니다. 브라우저 저장 설정을 확인하세요.");return;}
  if(page()==="schedule")showBriefing("schedule");else renderPinnedEvents(page());
  notify(kept?"대회 찜을 해제했습니다.":"이 브라우저에 대회를 찜했습니다.");
 },kept);
 control.setAttribute("aria-label",e.name+" · "+(kept?"찜 해제":"찜하기"));
 return control;
}
function compareEntryDeadlines(a,b){
 const cutoff=e=>{
  const time=Date.parse(e.entryDeadline);
  return {day:e.entryUntil || (Number.isFinite(time)?kstDay.format(time):"9999"),time};
 };
 const left=cutoff(a),right=cutoff(b);
 return left.day.localeCompare(right.day) || (Number.isFinite(left.time) && Number.isFinite(right.time)
  ? left.time-right.time : Number(Number.isFinite(right.time))-Number(Number.isFinite(left.time)));
}
function timeToDeadline(e,now){
 const today=kstDay.format(now),cutoff=Date.parse(e.entryDeadline);
 if(e.entryState==="closed"||e.end<today||(e.entryUntil && e.entryUntil<today)||cutoff<=now)return "접수 마감";
 if(!e.entryUntil)return "마감일 미확인";
 const days=Math.round((Date.parse(e.entryUntil)-Date.parse(today))/86400000);
 if(days>0)return "D-"+days;
 if(!Number.isFinite(cutoff))return "오늘 마감 · 시간 미공개";
 const minutes=Math.ceil((cutoff-now)/60000),hours=Math.floor(minutes/60);
 return "오늘 마감 · "+(hours?hours+"시간 ":"")+(minutes%60||!hours?(minutes%60)+"분 ":"")+"남음";
}
function renderPinnedEvents(route,events){
 const panel=$("pinnedEvents");clearTimeout(pinClock);
 panel.hidden=true;panel.replaceChildren();pinnedKeys=new Set();
 if(!["schedule","short","long","saved"].includes(route))return;
 const records=[];
 try{
  for(const key of Object.keys(localStorage).filter(k=>k.startsWith(eventPinPrefix))){
   try{
    const e=JSON.parse(localStorage.getItem(key));
    if(!e||typeof e.name!=="string"||!/^https?:\/\//i.test(e.url)||!/^\d{4}-\d{2}-\d{2}$/.test(e.end))continue;
    records.push([key,e]);pinnedKeys.add(key);
   }catch{ /* Other pins can still be displayed. */ }
  }
 }catch{return;}
 if(!records.length)return;
 const current=new Map();
 for(const e of events||scheduleEvents(window.HANDI_BRIEFING||{})){
  for(const key of eventPinKeys(e))current.set(key,e);
 }
 const groups=new Map();
 for(const [key,saved] of records){
  const live=current.get(key),record=live?pinSnapshot(live):displayEvent(saved);
  const groupKey=live?eventPinKey(live):key;
  if(!groups.has(groupKey))groups.set(groupKey,{record,live,keys:[]});
  groups.get(groupKey).keys.push(key);
  if(live && JSON.stringify(record)!==JSON.stringify(saved)){
   try{if(localStorage.getItem(key)!==null)localStorage.setItem(key,JSON.stringify(record));}catch{}
  }
 }
 const rows=[...groups.values()];
 panel.hidden=false;
 panel.append(element("h2","","찜한 대회"),element("small","subtle","신청 마감순 · 한국시간"));
 const list=element("div","pinList");panel.append(list);
 function update(){
  const now=Date.now(),rank=e=>timeToDeadline(e,now)==="접수 마감"?2:e.entryUntil?0:1;
  rows.sort((a,b)=>rank(a.record)-rank(b.record)||compareEntryDeadlines(a.record,b.record));
  for(const [i,row] of rows.entries()){
   const e=row.record;
   if(!row.node){
    row.node=element("article","pinRow");row.time=element("strong","pinTime");
    const info=element("div");info.append(sourceLink(e.name,e.url,"eventTitle"),element("small","subtle",deadlineText(e)+(row.live?"":" · 마지막 확인 정보")));
    info.append(element("small","subtle",[e.start && ("개최 "+e.start+(e.end!==e.start?" ~ "+e.end:"")),e.place].filter(Boolean).join(" · ")));
    if(e.eligibility || e.fee){
     const details=element("details","pinTerms");
     details.append(element("summary","","참가 조건 보기"));
     const facts=element("dl","entryFacts");
     for(const [label,value] of [["참가 자격",e.eligibility],["참가비",e.fee]])
      if(value)facts.append(element("dt","",label),element("dd","",value));
     details.append(facts);info.append(details);
    }
    if(row.live && (row.live.entryUrl || row.live.entryPortal)){
     row.entry=sourceLink("",row.live.entryUrl || row.live.entryPortal,"entryLink");
     info.append(row.entry);
    }
    row.node.append(row.time,info,pinButton(e,row.keys));
   }
   row.time.textContent=timeToDeadline(e,now);
   if(row.entry){
    const state=registration(row.live,kstDay.format(now),now);
    row.entry.hidden=!["신청 가능","대기 접수"].includes(state);
    row.entry.textContent=state==="대기 접수"?"대기 신청 ↗":row.live.entryUrl?"참가 신청·접수 현황 ↗":"협회 출전 접수처 ↗";
   }
   if(list.children[i]!==row.node)list.insertBefore(row.node,list.children[i]||null);
  }
  pinClock=setTimeout(update,60000-now%60000+20);
 }
 update();
}
const scheduleCategories = [...Object.keys(rankLabels),"KBF 대회","KBF 지역","지역 협회","당구장·동호인"];
function scheduleText(value){
 return value.replace(/파\s*두\s*스(?!배)(?:\s*빌리어드)?/giu,"").replace(/\[\s*\]|\(\s*\)/g,"").replace(/\s{2,}/g," ").trim();
}
function displayEvent(item){
 const row={...item};
 for(const key of ["name","place","fee","eligibility","posterNote","region"]){
  if(typeof row[key]==="string")row[key]=scheduleText(row[key]);
 }
 row.name=row.name||"당구 대회";
 return row;
}
function noticeGroups(item){
 const named=(item.groups||[]).filter(g=>scheduleCategories.includes(g)&&g!=="당구장·동호인");
 if(named.length)return named;
 const hosts=[item.posterOrganizer,item.posterOperator].filter(Boolean).join(" ");
 const text=[item.name,hosts].filter(Boolean).join(" ").normalize("NFKC").toUpperCase().replace(/(?:L?PBA|KBF|UMB)\s*(?:룰|규칙|규정|공인구|방식|세트제|2인\s*(?:팀\s*)?리그|선수\s*(?:제외|불가|초청|참가\s*(?:불가|가능)))/g,"");
 const groups=[];
 if(/(?:^|[^A-Z])PBA(?![A-Z])/.test(text))groups.push("PBA");
 if(/(?:^|[^A-Z])LPBA(?![A-Z])/.test(text))groups.push("LPBA");
 if(groups.length)return groups;
 const federation=/대한\s*당구\s*연맹|\bKBF\b/.test(text);
 const regional=/(?:시|도|군|구|서울|경기|부산|인천|대구|대전|울산|광주|충북|충남|전북|전남|경북|경남|제주|강원)\s*당구\s*(?:협회|연맹)|(?:시장|도지사|군수|구청장|의장)\s*배/.test(text);
 const sex=gender=>gender==="남자"?/남자|남성|남녀|남\s*[·/]\s*여|MEN['’]?S?\b/i.test(text.replace(/WOMEN['’]?S?/gi,"")):/여자|여성|남녀|남\s*[·/]\s*여|WOMEN|LADIES/i.test(text);
 if(/\bUMB\b|세계\s*3쿠션\s*선수권|3쿠션\s*월드컵/.test(text)){
  const divisions=["남자","여자"].filter(sex);
  return (divisions.length?divisions:["남자","여자"]).map(g=>"UMB "+g);
 }
 if(federation){
  if(/전문|선수권|선수부/.test(text)&&!/동호인|생활체육/.test(text)){
   for(const gender of ["남자","여자"])if(sex(gender))groups.push("KBF "+gender);
  }
  if(regional||/지역|디비전/.test(text))groups.push("KBF 지역");
  return groups.length?groups:["KBF 대회"];
 }
 return regional||/캐롬\s*연합회/.test(hosts)||/당구\s*협회장\s*배/.test(text)?["지역 협회"]:["당구장·동호인"];
}
function scheduleGroupLabels(e){
 return e.groups.map(g=>rankLabels[g]||g).join(" · ");
}
function scheduleEvents(data){
 const events=new Map();
 const key=e=>scheduleText(e.name).normalize("NFKC").replace(/\s+/g,"")+":"+e.start+":"+e.end;
 const calendar=data.calendar||{};
 for(const [source,feed] of Object.entries(calendar)){
  if(source==="당구맵"||source==="대한체육회"||source==="파두스"||source==="경기도당구연맹")continue;
  for(const item of feed.items)events.set(key(item),{...item,entryChecked:feed.checked});
 }
 const regional=calendar["경기도당구연맹"];
 for(const item of regional?.items||[]){
  const id=key(item),primary=events.get(id);
  const regionalCutoff=item.entryUntil && {entryUntil:item.entryUntil,entryDeadline:item.entryDeadline,url:item.deadlineSource||item.url};
  if(!primary){events.set(id,{...item,regionalCutoff,entryChecked:regional.checked});continue;}
  const merged={...item,...primary,regionalCutoff,
   entryChecked:primary.entryState?primary.entryChecked:regional.checked,
   groups:[...new Set([...primary.groups,...item.groups])],
   audiences:[...new Set([...(primary.audiences||[]),...(item.audiences||[])])],
   pinAliases:[...new Set([...(primary.pinAliases||[]),eventPinKey(item).slice(eventPinPrefix.length)])]};
  if(item.rulesUrl){
   merged.regionalRules=item.rulesUrl;
   for(const field of ["fee","eligibility"]){
    if(!primary[field] && item[field])merged[field]="경기도당구연맹 접수 기준 · "+item[field];
   }
  }
  events.set(id,merged);
 }
 const board=calendar["대한체육회"];
 for(const item of board?.items||[]){
  const id=key(item),existing=events.get(id);
  if(!existing && !item.name.includes("3쿠션"))continue;
  const audiences=[...new Set([...(item.audiences||[]),...(existing?.audiences||[])])];
  events.set(id,{...item,...existing,audiences:audiences.length?audiences:undefined,entryDivision:item.entryDivision||existing?.entryDivision,entryUrl:item.entryUrl||existing?.entryUrl,entryPortal:item.entryPortal||existing?.entryPortal,entryUntil:item.entryUntil,
   entryFrom:item.entryFrom,entryDeadline:item.entryDeadline,entryState:item.entryState,entryChecked:board.checked,
   deadlineSource:item.entryUntil ? (item.deadlineSource||item.entryUrl||item.url) : undefined});
 }
 for(const item of calendar["파두스"]?.items||[]){
  const candidate=item.calendarMatch && key({...item,name:item.calendarMatch});
  const id=candidate && events.has(candidate)?candidate:key(item),existing=events.get(id);
  if(existing){
   events.set(id,{...item,...existing,entryUntil:existing.entryUntil||item.entryUntil,
    entryDeadline:existing.entryDeadline||(!existing.entryUntil||existing.entryUntil===item.entryUntil?item.entryDeadline:undefined),
    deadlineSource:existing.entryUntil ? (existing.deadlineSource||existing.url) : item.deadlineSource,
    stableId:existing.stableId,noticePinId:item.stableId,noticeUrl:item.url});
  }else{
   events.set(id,{...item,groups:noticeGroups(item),audiences:item.audiences||(/동호인|아마추어/.test(item.eligibility||"")?["동호인 참가"]:undefined),noticeUrl:item.url,entryChecked:item.entryChecked||calendar["파두스"].checked});
  }
 }
 for(const item of calendar["파두스"]?.items||[]){
  for(const part of item.otherDivisions||[]){
   const official=part.officialUrl && [...events.values()].find(e=>e.url===part.officialUrl && e.start===part.start && e.end===part.end);
   if(official){
    Object.assign(official,{name:part.name,noticeUrl:item.url,postId:item.postId,posterUrl:item.posterUrl});
   }else{
    const row={...part,place:item.place,region:item.region,url:item.url,noticeUrl:item.url,postId:item.postId,
     groups:noticeGroups(item),posterUrl:item.posterUrl,stableId:item.stableId+"-"+part.start};
    events.set(key(row),row);
   }
  }
 }
 for(const item of calendar["당구맵"]?.items||[]){
  const id=key(item);
  const matches=item.matchedUrls?.length ? [...events.values()].filter(e=>e.start===item.start &&
   [e.url,e.noticeUrl,e.regionalRules].some(url=>item.matchedUrls.includes(url))) : [];
  const existing=matches.length===1?matches[0]:events.get(id);
  if(!existing){
   events.set(id,{...item,mapUrl:item.url,groups:noticeGroups(item)});
   continue;
  }
  existing.mapUrl=item.url;
  const reviewed=new Set(item.reviewedFields||[]);
  for(const field of ["posterUrl","posterNote","originalNoticeUrl","entryNote","fee","eligibility","rulesUrl"]){
   if(reviewed.has(field) && (!existing.regionalCutoff || !existing[field] || field==="originalNoticeUrl"))existing[field]=item[field];
  }
  if(reviewed.has("groups") && existing.groups.every(g=>g==="당구장·동호인"))existing.groups=item.groups;
  if(reviewed.has("entryUntil") && !existing.entryDivision && !existing.regionalCutoff &&
     (!existing.entryUntil || existing.entryUntil===item.entryUntil || existing.deadlineSource===item.url)){
   const keepTime=existing.entryUntil===item.entryUntil?existing.entryDeadline:undefined;
   Object.assign(existing,{entryUntil:item.entryUntil,entryDeadline:item.entryDeadline||keepTime,deadlineSource:item.deadlineSource});
  }
  if(item.eligibility && /공고 제목 기준|세부 조건 원문 확인/.test(existing.eligibility||"") &&
     !item.eligibility.startsWith("공고 제목 기준")){
   existing.eligibility=item.eligibility;
  }
  if(item.fee && /기준 미표기/.test(existing.fee||"") && /팀당|1인|인당/.test(item.fee)){
   existing.fee=item.fee;
  }
  for(const field of ["region","place","eligibility","fee","posterUrl","originalNoticeUrl","smsEntryGuide","rulesUrl","cancellationUrl"]){
   if(!existing[field] && item[field])existing[field]=item[field];
  }
  if(!existing.entryUntil && item.entryUntil && !existing.entryDivision && !existing.regionalCutoff){
   existing.entryUntil=item.entryUntil;
   existing.entryDeadline=item.entryDeadline;
   existing.deadlineSource=item.deadlineSource;
  }
 }
 return [...events.values()].map(displayEvent);
}
function entryInfo(e,today){
 if(e.cancellationUrl && !e.cancelledBy)return sourceLink("대회 취소 안내 ↗",e.cancellationUrl,"entryLink");
 if(e.cancelledBy)return sourceLink("주최 측 취소 공지 ↗","https://cafe.naver.com/pardus/"+e.cancelledBy,"entryLink");
 const state=registration(e,today),closed=state==="접수 마감";
 if(e.entryUrl){
  return sourceLink(closed?"마감된 참가 신청 안내 ↗":state==="대기 접수"?"대기 신청 ↗":"참가 신청·접수 현황 ↗",e.entryUrl,"entryLink");
 }
 if(e.entryPortal)return sourceLink(closed?"접수 마감 · 협회 접수처 ↗":"협회 출전 접수처 ↗",e.entryPortal,"entryLink");
 if(/^https:\/\//i.test(e.smsEntryGuide||""))return sourceLink(closed?"마감된 문자 접수 안내 ↗":"문자 접수 방법 보기 ↗",e.smsEntryGuide,"entryLink");
 if(e.groups.some(g=>g.startsWith("UMB")))return sourceLink("UMB 대회별 접수 안내 ↗","https://www.umb-carom.org/active-events","entryLink");
 if(e.url.includes("kbfapp.cuesco.net/"))return sourceLink("KBF 참가 신청 공고 ↗","https://result.sports.or.kr/BI/INF101.do","entryLink");
 if(e.noticeUrl)return sourceLink("대회 접수 공고 ↗",e.noticeUrl,"entryLink");
 return element("small","subtle","개별 참가 신청 링크 미확인");
}
function separateRegionalCutoff(e){
 const c=e.regionalCutoff;
 return c && (c.entryUntil!==e.entryUntil || c.entryDeadline!==e.entryDeadline) ? c : null;
}
function deadlineOn(e,day){
 return !e.cancelledBy && !e.cancellationUrl && (e.entryUntil===day || separateRegionalCutoff(e)?.entryUntil===day);
}
function entryFacts(event){
 const facts=element("dl","entryFacts");
 if(event.startTime)facts.append(element("dt","","경기 시작"),element("dd","",event.startTime));
 for(const [label,value] of [["참가 자격",event.eligibility],["참가비",event.fee]]){
  facts.append(element("dt","",label),element("dd","",value||"주최처 요강 확인"));
 }
 if(event.entryDivision && event.entryUrl){
  const source=element("dd");source.append(sourceLink(event.entryDivision+" · 공식 참가 구분 ↗",event.entryUrl));
  facts.append(element("dt","","참가 구분"),source);
 }
 if(event.entryUntil && /^https?:\/\//i.test(event.deadlineSource||"")){
  const source=element("dd");
  source.append(sourceLink((separateRegionalCutoff(event)?deadlineText(event):event.entryUntil)+" 마감 근거 보기 ↗",event.deadlineSource));
  facts.append(element("dt","",separateRegionalCutoff(event) && event.entryUrl?.includes("result.sports.or.kr/")?"대한체육회 마감":"신청 마감 근거"),source);
 }
 const regional=separateRegionalCutoff(event);
 if(regional){
  const link=element("dd");link.append(sourceLink(deadlineText(regional)+" · 지역 요강 ↗",regional.url));
  facts.append(element("dt","","경기도당구연맹 마감"),link);
 }
 if(event.entryNote)facts.append(element("dt","","접수 안내"),element("dd","",event.entryNote));
 if(!event.entryUntil && event.deadlineCheck){
  const stamp=new Intl.DateTimeFormat("ko-KR",{timeZone:"Asia/Seoul",month:"long",day:"numeric",hour:"2-digit",minute:"2-digit"}).format(new Date(event.deadlineCheck));
  facts.append(element("dt","","마감일 확인"),element("dd","","미확인 · "+stamp+" 확인 시도"));
 }
 if(event.rulesUrl){
  const link=element("dd");link.append(sourceLink(event.rulesUrl===event.mapUrl?"당구맵 대회 요강 ↗":"일정·접수 요강 ↗",event.rulesUrl));
  facts.append(element("dt","","대회 요강"),link);
 }
 if(event.mapUrl && event.mapUrl!==event.rulesUrl){
  const link=element("dd");link.append(sourceLink("당구맵 대회 정보 ↗",event.mapUrl));
  facts.append(element("dt","","대회 정보"),link);
 }
 if(event.originalNoticeUrl && event.originalNoticeUrl!==event.noticeUrl){
  const link=element("dd");link.append(sourceLink("주최 측 공고 원문 ↗",event.originalNoticeUrl));
  facts.append(element("dt","","공고 원문"),link);
 }
 if(event.regionalRules && event.regionalRules!==event.rulesUrl){
  const link=element("dd");link.append(sourceLink("경기도당구연맹 접수 요강 ↗",event.regionalRules));
  facts.append(element("dt","","지역 접수 요강"),link);
 }
 if(event.postId && event.noticeUrl){
  const primary=new URL(event.noticeUrl);
  if(primary.hostname==="cafe.naver.com" && primary.pathname.endsWith("/"+event.postId)){
   const ids=[...new Set([event.postId,...(event.repostIds||[])])].filter(Number.isSafeInteger);
   const cell=element("dd"),group=element("details");
   group.append(element("summary","","공고 "+ids.length+"건 보기"));
   const links=element("div","sourceLinks");
   for(const id of ids){
    const url=new URL(String(id),primary);
    links.append(sourceLink((id===event.postId?"대표 공고":"관련 공고")+" "+id+" ↗",url.href));
   }
   group.append(links);cell.append(group);facts.append(element("dt","","공고 원문"),cell);
  }
 }
 if(event.posterUrl){
  const source=element("dd");source.append(sourceLink(event.posterNote?"포스터 원문 ↗":"게시판 대표 이미지 ↗",event.posterUrl));
  if(event.posterNote)source.append(document.createTextNode(" · "+event.posterNote));
  facts.append(element("dt","",event.posterNote?"포스터":"이미지"),source);
 }
 return facts;
}
function matchesHandicap(value,bounds){
 if(value==="")return true;
 const points=Number(value);
 return Number.isInteger(points)&&points>0&&bounds!=null
  && points>=(bounds.min??0)&&points<=(bounds.max??Infinity);
}
function matchesEntryFilters(event){
 const individual=entryFilters.division==="여성"?(event.women||event.individual):event.individual;
 return (!entryFilters.region || (event.region||"지역 미확인")===entryFilters.region)
  && matchesHandicap(entryFilters.individual,individual) && matchesHandicap(entryFilters.team,event.team);
}
function entryFilterControls(display){
 const form=element("fieldset","entryFilterBox");
 form.append(element("legend","","지역·핸디 조건"));
 const fields=element("div","entryFields");
 function field(label,control){
  const wrap=element("label","",label);control.setAttribute("aria-label",label);wrap.append(control);fields.append(wrap);
 }
 function dropdown(label,key,options){
  const select=element("select");
  for(const [name,value] of options)select.append(new Option(name,value));
  select.value=entryFilters[key];
  select.onchange=()=>{entryFilters[key]=select.value;display();};
  field(label,select);
 }
 dropdown("개최 지역","region",[["전체 지역",""],...entryRegions.map(r=>[r,r])]);
 dropdown("개인 핸디 기준","division",[["기본","기본"],["여성","여성"]]);
 for(const [key,label] of [["individual","개인 핸디"],["team","팀 합산 핸디"]]){
  const input=element("input");input.type="number";input.inputMode="numeric";input.min="1";input.step="1";
  input.value=entryFilters[key];input.placeholder="점수 입력";
  input.oninput=()=>{entryFilters[key]=input.validity.badInput?"?":input.value;display();};
  field(label,input);
 }
 const reset=button("조건 초기화","chip",()=>{
  Object.assign(entryFilters,defaultEntryFilters);showBriefing("schedule");
 });
 fields.append(reset);form.append(fields,element("small","subtle","핸디를 입력하면 해당 점수의 출전 조건이 확인된 대회만 표시합니다."));
 const controls=element("div","profileActions");
 controls.append(button("내 조건 저장","chip",()=>{
  const profile={...entryFilters};
  for(const key of ["individual","team"])if(profile[key]!=="")profile[key]=String(Number(profile[key]));
  if(!validEntryProfile(profile)){notify("핸디는 1 이상의 정수로 입력하세요.");return;}
  try{
   localStorage.setItem(scheduleProfileKey,JSON.stringify(profile));
   savedEntryProfile=profile;Object.assign(entryFilters,profile);showBriefing("schedule");
   notify("내 조건을 이 브라우저에 저장했습니다.");
  }catch{notify("내 조건을 저장할 수 없습니다. 브라우저 저장 설정을 확인하세요.");}
 }));
 if(savedEntryProfile){
  const p=savedEntryProfile;
  const summary=[p.region||"전체 지역",p.division==="여성"?"여성 기준":"",p.individual&&"개인 "+p.individual+"점",p.team&&"팀 합산 "+p.team+"점"].filter(Boolean);
  controls.append(element("small","subtle","저장된 내 조건 · "+summary.join(" · ")),button("저장된 조건 삭제","chip",()=>{
   try{
    localStorage.removeItem(scheduleProfileKey);savedEntryProfile=null;Object.assign(entryFilters,defaultEntryFilters);
    showBriefing("schedule");notify("이 브라우저에 저장된 대회 조건을 삭제했습니다.");
   }catch{notify("저장된 조건을 삭제할 수 없습니다. 브라우저 저장 설정을 확인하세요.");}
  }));
 }else controls.append(element("small","subtle","이 브라우저에 저장하면 다음 방문부터 내 조건에 맞는 접수 중 대회가 먼저 열립니다."));
 form.append(controls);
 return form;
}
function dayDetails(events,day,today){
 const wrap=element("section","dayDetails");
 wrap.setAttribute("aria-label","선택한 날짜의 대회");
 const heading=element("h3","",Number(day.slice(5,7))+"월 "+Number(day.slice(8))+"일 대회");
 wrap.append(heading,element("small","dayCount",events.length+"개"));
 if(!events.length)wrap.append(element("p","dayEmpty","이 날짜에는 현재 조건에 맞는 개최·신청 마감 일정이 없습니다."));
 for(const e of events){
  const card=element("article","dayCard");
  const venue=element("p","dayVenue","장소 · "+(e.place||"주최처 공지 확인"));
  const labels=element("div","dateKinds");
  if(e.start<=day && day<=e.end)labels.append(element("span","eventTally",(e.cancelledBy||e.cancellationUrl)?"취소":"개최"));
  if(deadlineOn(e,day))labels.append(element("span","deadlineTally","신청 마감"));
  card.append(labels,element("small","",scheduleGroupLabels(e)),element("h4","",e.name),venue,element("p","dayRange",((e.cancelledBy||e.cancellationUrl)?"취소된 일정 ":"개최 ")+e.start+(e.start===e.end?"":" ~ "+e.end)),element("p","entryNote",deadlineText(e)+" · "+registration(e,today)));
  const actions=element("div","dayActions");
  actions.append(entryInfo(e,today),sourceLink("대회 공지 ↗",e.url),pinButton(e));
  card.append(entryFacts(e),actions);wrap.append(card);
 }
 return wrap;
}
function monthCalendar(container,events,today,posts=null,eventsByPost=null){
 const dayField=posts?"boardDay":"day";
 const day=infoState[dayField]||(posts?.length?posts.reduce((d,p)=>p.posted>d?p.posted:d,""):today), month=day.slice(0,7);
 const [year,number]=month.split("-").map(Number);
 const monthDate=(offset,d)=>new Date(Date.UTC(year,number-1+offset,d));
 const iso=date=>date.toISOString().slice(0,10);
 const size=monthDate(1,0).getUTCDate();
 const byDay=new Map();
 for(let i=1;i<=size;i++){
  const key=iso(monthDate(0,i));
  byDay.set(key,posts?posts.filter(p=>p.posted===key):events.filter(e=>deadlineOn(e,key) || (e.start<=key && key<=e.end)));
 }
 function select(key,focusDay=false){
  infoState[dayField]=key;
  monthCalendar(container,events,today,posts,eventsByPost);
  if(focusDay)container.querySelector('[aria-pressed="true"].calendarDay')?.focus({preventScroll:true});
 }
 function move(offset){
  const last=monthDate(offset+1,0).getUTCDate();
  select(iso(monthDate(offset,Math.min(Number(day.slice(8)),last))),true);
 }
 const sheet=element("section","calendarSheet");
 const toolbar=element("div","monthTools"),monthHeading=element("h3","",year+"년 "+number+"월");
 const prev=button("‹","monthArrow",()=>move(-1)),next=button("›","monthArrow",()=>move(1));
 prev.setAttribute("aria-label","이전 달");next.setAttribute("aria-label","다음 달");
 toolbar.append(prev,monthHeading,next,button("오늘","todayButton",()=>select(today,true)));
 const grid=element("div","monthGrid"), weekdays=["일","월","화","수","목","금","토"];
 grid.setAttribute("role","group");grid.setAttribute("aria-label",monthHeading.textContent+" 대회 달력");
 for(const w of weekdays)grid.append(element("span","weekday",w));
 for(let i=0;i<monthDate(0,1).getUTCDay();i++)grid.append(element("span","calendarBlank"));
 for(const [key,items] of byDay){
  const cell=button("","calendarDay",()=>{
   select(key,true);
   if(matchMedia("(max-width:760px)").matches)container.querySelector(".dayDetails").scrollIntoView({block:"nearest"});
  },key===day);
  cell.dataset.date=key;
  const held=items.filter(e=>!e.cancelledBy && !e.cancellationUrl && e.start<=key && key<=e.end).length;
  const cancelled=items.filter(e=>e.cancelledBy||e.cancellationUrl).length;
  const deadlines=items.filter(e=>deadlineOn(e,key)).length;
  cell.setAttribute("aria-label",posts?key+" · 공고 게시 "+items.length+"건":key+" · 개최 "+held+"건 · 신청 마감 "+deadlines+"건"+(cancelled?" · 취소 "+cancelled+"건":""));
  if(key===today)cell.setAttribute("aria-current","date");
  cell.append(element("span","dayNumber",String(Number(key.slice(8)))));
  if(posts && items.length)cell.append(element("span","eventTally","게시 "+items.length));
  if(cancelled)cell.append(element("span","deadlineTally","취소 "+cancelled));
  if(held)cell.append(element("span","eventTally","개최 "+held));
  if(deadlines)cell.append(element("span","deadlineTally","마감 "+deadlines));
  grid.append(cell);
 }
 const legend=element("div","calendarKey");legend.append(element("span","eventTally",posts?"파두스 공고 게시":"대회 개최"));
 if(!posts)legend.append(element("span","deadlineTally","참가 신청 마감"));
 sheet.append(toolbar,legend,grid);
 container.replaceChildren(sheet,posts?boardDayDetails(byDay.get(day)||[],day,eventsByPost):dayDetails(byDay.get(day)||[],day,today));
}
const regionAliases = {서울:"서울시 서울특별시",경기:"경기도",부산:"부산시 부산광역시",대구:"대구시 대구광역시",인천:"인천시 인천광역시",광주:"광주시 광주광역시",대전:"대전시 대전광역시",울산:"울산시 울산광역시",세종:"세종시 세종특별자치시",강원:"강원도 강원특별자치도",충북:"충청북도",충남:"충청남도",전북:"전라북도 전북특별자치도",전남:"전라남도",경북:"경상북도",경남:"경상남도",제주:"제주도 제주특별자치도"};
function matchesScheduleSearch(event,terms){
 const text=[event.name,event.place,event.region,regionAliases[event.region]].filter(Boolean).join(" ").normalize("NFKC").toLowerCase();
 return terms.every(term=>text.includes(term));
}
function boardPostRow(post,eventsByPost){
 const row=element("p","noticeSources");
 row.append(element("small","subtle",scheduleGroupLabels(post)+" · "+(post.pinned?"고정 공지 · ":"")+"게시 "+post.posted+" "),
  sourceLink(post.name+" ↗","https://cafe.naver.com/pardus/"+post.postId));
 for(const event of eventsByPost.get(post.postId)||[]){
  const jump=button(((event.cancelledBy||event.cancellationUrl)?"취소 일정 ":"경기 일정 ")+event.start,"chip",()=>{
   Object.assign(infoState,{schedule:"전체",boardMode:false,scheduleMode:"달력",day:event.start,openOnly:false,region:"",purpose:"전체"});
   showBriefing("schedule");
   $("briefContent").querySelector(".dayDetails")?.scrollIntoView({block:"nearest"});
  });
  jump.setAttribute("aria-label",event.name+" · "+event.start+" 일정 보기");row.append(jump);
 }
 return row;
}
function boardDayDetails(posts,day,eventsByPost){
 const section=element("section","dayDetails");
 section.append(element("h3","",day+" 게시 공고 · "+posts.length+"건"),...posts.map(post=>boardPostRow(post,eventsByPost)));
 return section;
}
function indexBoardEvents(events){
 const eventsByPost=new Map();
 for(const event of events){
  const original=/^https:\/\/cafe\.naver\.com\/pardus\/(\d+)\/?$/.exec(event.originalNoticeUrl||"");
  const ids=[event.postId,...(event.repostIds||[]),original && Number(original[1])];
  for(const id of new Set(ids.filter(Number.isSafeInteger))){
   if(!eventsByPost.has(id))eventsByPost.set(id,[]);
   eventsByPost.get(id).push(event);
  }
 }
 return eventsByPost;
}
function classifyBoardPosts(posts,eventsByPost,notices){
 const pending=new Map(notices.map(row=>[row.postId,row]));
 return posts.map(post=>{
  const linked=eventsByPost.get(post.postId)||[];
  const groups=new Set(linked.flatMap(event=>event.groups.flatMap(g=>g==="UMB 오픈"?["UMB 남자","UMB 여자"]:[g])).filter(g=>scheduleCategories.includes(g)));
  return {...post,groups:groups.size?[...groups]:noticeGroups(pending.get(post.postId)||post)};
 });
}
function boardView(out,posts,isCalendar,eventsByPost){
 const search=element("input");
 search.type="search";search.placeholder="공고 제목·글 번호 검색";search.setAttribute("aria-label",search.placeholder);
 search.value=infoState.boardSearch||"";
 const filter=element("div","eventFilters");filter.append(search);out.append(filter);
 const status=element("p","subtle"),list=element("div",isCalendar?"calendarLayout":"boardResults");
 status.setAttribute("role","status");
 let limit=50;
 const more=button("공고 더 보기","chip",()=>{limit+=50;display();});
 function display(){
  const terms=search.value.trim().normalize("NFKC").toLowerCase().split(/\s+/);
  const matches=posts.filter(p=>terms.every(term=>(p.name+" "+p.postId).normalize("NFKC").toLowerCase().includes(term)));
  status.textContent="게시일 기준 · "+matches.length.toLocaleString("ko-KR")+"건";
  more.hidden=isCalendar||limit>=matches.length;
  if(isCalendar)monthCalendar(list,[],kstDay.format(Date.now()),matches,eventsByPost);
  else list.replaceChildren(...matches.slice(0,limit).map(post=>boardPostRow(post,eventsByPost)));
 }
 search.oninput=()=>{infoState.boardSearch=search.value;infoState.boardDay="";limit=50;display();};
 out.append(status,list,more);display();
}
function scheduleView(data,out){
 refreshScheduleIfDue();
 const events=scheduleEvents(data),eventsByPost=indexBoardEvents(events);
 const board=data.calendar?.["파두스"]||{};
 const boardPosts=classifyBoardPosts(board.boardPosts||[],eventsByPost,board.notices||[])
  .filter(post=>infoState.schedule==="전체"||post.groups.includes(infoState.schedule));
 const viewingPosts=!!infoState.boardMode;
 choices($("briefFilters"),["전체",...scheduleCategories],"schedule","schedule",rankLabels);
 const modes=element("div","scheduleModes");modes.setAttribute("role","group");modes.setAttribute("aria-label","일정 표시 방식");
 for(const mode of ["달력","목록"])modes.append(button(mode,"chip",()=>{infoState.scheduleMode=mode;showBriefing("schedule");},infoState.scheduleMode===mode));
 const openToggle=button("지금 신청 가능","chip openOnly",()=>{
  infoState.openOnly=!infoState.openOnly;
  if(infoState.openOnly){
   if(infoState.scheduleMode!=="달력" || !infoState.day)infoState.scheduleMode="목록";
   infoState.period="진행·예정";
  }
  showBriefing("schedule");
 },infoState.openOnly);
 const switches=element("div","scheduleSwitches");switches.append(modes);if(!viewingPosts)switches.append(openToggle);
 switches.append(button("파두스 공고 "+boardPosts.length.toLocaleString("ko-KR")+"건","chip",()=>{
  infoState.boardMode=!viewingPosts;infoState.boardDay="";showBriefing("schedule");
 },viewingPosts));out.append(switches);
 if(viewingPosts){
  clearTimeout(nextEntryUpdate);
  renderPinnedEvents("schedule",events);
  boardView(out,boardPosts,infoState.scheduleMode==="달력",eventsByPost);return;
 }
 const isCalendar=infoState.scheduleMode==="달력",form=element("div","eventFilters");
 for(const [label,field,values] of [["목적","purpose",["전체","관람","선수 출전","동호인 참가"]],["기간","period",["진행·예정","지난 대회","전체"]]]){
  if((isCalendar || infoState.openOnly) && field==="period")continue;
  const wrap=element("label","",label+" "),select=element("select");
  for(const v of values)select.append(new Option(v,v));select.value=infoState[field];
  select.onchange=()=>{infoState[field]=select.value;showBriefing("schedule");};wrap.append(select);form.append(wrap);
 }
 const search=element("input");search.type="search";search.placeholder="지역·장소·대회명 검색";search.setAttribute("aria-label",search.placeholder);search.value=infoState.region;
 form.append(search);out.append(form);
 renderPinnedEvents("schedule",events);
 if(infoState.openOnly)out.append(entryFilterControls(display));
 const summaryLine=element("p","entrySummary");summaryLine.setAttribute("role","status");out.append(summaryLine);
 const list=element("div",isCalendar?"calendarLayout":"events");out.append(list);
 function display(){
  const now=Date.now(),today=kstDay.format(now);
  clearTimeout(nextEntryUpdate);
  const midnight=Date.parse(today+"T00:00:00+09:00")+86400000;
  const boundaries=events.flatMap(e=>[Date.parse(e.entryDeadline),Date.parse(e.entryFrom),Date.parse(e.entryChecked)+entryMaxAge]);
  const next=Math.min(midnight,...boundaries.filter(t=>t>now));
  nextEntryUpdate=setTimeout(()=>{if(list.isConnected && !out.closest("[hidden]"))display();},next-now+10);
  const category=infoState.schedule;
  const terms=infoState.region.normalize("NFKC").trim().toLowerCase().split(/\s+/).filter(Boolean);
  const selected=events.filter(e=>{
   const audiences=e.audiences|| (e.groups.includes("당구장·동호인")?["동호인 참가"]:e.groups.some(g=>/^(L?PBA|UMB)/.test(g))?["선수 출전"]:[]);
   return (category==="전체"||e.groups.includes(category)||category.startsWith("UMB")&&e.groups.includes("UMB 오픈"))
    && (!infoState.openOnly||(registration(e,today,now)==="신청 가능" && matchesEntryFilters(e)))
    && (isCalendar||infoState.period==="전체"||(infoState.period==="지난 대회"?e.end<today:e.end>=today))
    && (infoState.purpose==="전체"||infoState.purpose==="관람"||audiences.includes(infoState.purpose))
    && matchesScheduleSearch(e,terms);
  }).sort((a,b)=>infoState.openOnly?compareEntryDeadlines(a,b):!isCalendar&&infoState.period==="지난 대회"?b.start.localeCompare(a.start):a.start.localeCompare(b.start));
  summaryLine.hidden=!infoState.openOnly;
  summaryLine.textContent="신청 가능 "+selected.length+"개"+(isCalendar?" · 전체 기간":" · 마감 빠른 순")+" · 한국시간";
  if(isCalendar){monthCalendar(list,selected,today);return;}
  list.replaceChildren();
  for(const e of selected){
   const row=element("article","eventRow"),info=element("div");info.append(element("small","",scheduleGroupLabels(e)),sourceLink(e.name,e.url,"eventTitle"));
   if(e.place)info.append(element("p","",e.place));
   info.append(entryFacts(e),element("p","entryNote",deadlineText(e)+" · "+registration(e,today)));
   if(infoState.openOnly&&e.entryChecked)info.append(element("small","subtle","접수 확인 "+stamp(e.entryChecked)));
   const actions=element("div","dayActions");actions.append(entryInfo(e,today),pinButton(e));
   const dates=new Map([[e.start,"개최일"]]);
   if(e.entryUntil)dates.set(e.entryUntil,e.entryUntil===e.start?"개최·마감일":"마감일");
   const regional=separateRegionalCutoff(e);
   if(regional && regional.entryUntil!==e.entryUntil)
    dates.set(regional.entryUntil,(dates.has(regional.entryUntil)?"개최·":"")+"지역 마감일");
   for(const [date,label] of dates){
    const jump=button(label+" 달력","chip",()=>{
     infoState.day=date;infoState.scheduleMode="달력";showBriefing("schedule");
     const dayDetails=$("briefContent").querySelector(".dayDetails");
     if(dayDetails){dayDetails.tabIndex=-1;dayDetails.focus();}
    });
    jump.setAttribute("aria-label",e.name+" · "+date+" "+label+" 달력");
    actions.append(jump);
   }
   row.append(element("time","",((e.cancelledBy||e.cancellationUrl)?"취소된 일정 ":"개최 ")+e.start+(e.start!==e.end?" ~ "+e.end:"")),info,actions);list.append(row);
  }
  if(!selected.length)list.append(element("p","subtle",infoState.openOnly?"현재 조건에서 접수 중으로 확인된 대회가 없습니다.":"조건에 맞는 일정이 없습니다. 아래 주최처에서 추가 공지를 확인할 수 있습니다."));
 }
 search.oninput=()=>{infoState.region=search.value;display();};display();
 const notices=(data.calendar?.["파두스"]?.notices||[]).filter(n=>infoState.schedule==="전체"||noticeGroups(n).includes(infoState.schedule));
 if(!infoState.openOnly&&notices.length){
  const section=element("details","directory");
  section.append(element("summary","","개최일 확인 중인 대회 공고 "+notices.length+"건"));
  for(const article of notices){
   const row=element("p","noticeSources");
   row.append(element("small","",scheduleGroupLabels({groups:noticeGroups(article)})),sourceLink(displayEvent(article).name+" ↗",article.url));
   if(article.posterUrl)row.append(sourceLink("게시판 대표 이미지 ↗",article.posterUrl));
   section.append(row);
  }
  out.append(section);
 }
 const directory=element("details","directory"),summary=element("summary","","주최처 · 지역별 공지와 참가 신청");directory.open=true;directory.append(summary);out.append(directory);
 for(const group of [...new Set(eventSources.map(s=>s[0]))]){
  const section=element("div","sourceGroup");section.append(element("h3","",group));
  for(const [,name,description,url] of eventSources.filter(s=>s[0]===group)){const link=sourceLink(name+" ↗",url);link.append(element("small","",description));section.append(link);}
  directory.append(section);
 }
}
const socialAccounts={player:"",supplier:""};
const socialRoles={"국내 선수":"player","국내 용품 업체":"supplier"};
function socialView(_data,out){
 const feed=window.HANDI_SOCIAL || {items:[],feeds:{}};
 const platforms=["인스타그램","페이스북","X","스레드"];
 choices($("briefFilters"),["전체",...Object.keys(socialRoles),...platforms],"social","social");
 const selected=infoState.social;
 const role=socialRoles[selected];
 const accounts=(feed.accounts || []).filter(a=>a.role===role);
 const current=accounts.find(a=>a.handle===socialAccounts[role]);
 if(role && accounts.length){
   const tools=element("div","sourceLinks"),label=element("label","channelLabel","계정 선택");
   const select=element("select");
   select.append(new Option("전체 "+accounts.length+"개 계정",""));
   for(const a of accounts) select.append(new Option(a.name+" (@"+a.handle+")",a.handle));
   select.value=current?.handle || "";
   select.onchange=()=>{socialAccounts[role]=select.value;showBriefing("social");};
   label.append(select);tools.append(label);
   if(current)tools.append(sourceLink("@"+current.handle+" 인스타그램 ↗","https://www.instagram.com/"+current.handle+"/"));
   out.append(tools);
 }
 const items=feed.items.filter(row=>(selected==="전체" || row.platform===selected || (role && row[role]))
   && (!current || row.source==="@"+current.handle))
   .sort((a,b)=>Date.parse(b.date)-Date.parse(a.date));
 const checks=Object.entries(feed.feeds).filter(([name])=>selected==="전체" || selected===name || (role && name==="인스타그램"));
 const last=checks.map(([,status])=>status.checked).sort().pop();
 const delayed=checks.filter(([,status])=>current ? status.failures.includes("@"+current.handle) : status.failures.length).map(([name])=>name);
 const reason=current?feed.feeds["인스타그램"]?.failureReasons?.["@"+current.handle]:"";
 const previews=items.filter(row=>row.image).length;
 out.append(element("p","subtle socialStatus",items.length+"건 · 미리보기 주소 "+previews+"건 · 대체 "+(items.length-previews)+"건 · 1시간마다 수집 (매시 47분 예정)"+(last?" · 최근 확인 "+stamp(last)+" (한국시간)":"")
   +(reason?" · "+reason:delayed.length?" · 일부 출처 확인 지연 ("+delayed.join(", ")+")":"")));
 function card(row){
   const link=sourceLink("",row.postUrl||row.url,"newsCard socialCard");
   const cover=element("div","socialCover"), image=element("img");
   image.alt="";image.loading="lazy";image.referrerPolicy="no-referrer";
   const credit=element("span","socialFallback","대체 이미지");
   function useFallback(){
     image.onerror=null;image.remove();credit.hidden=false;
     cover.dataset.platform=row.platform;
     const name=element("strong","previewHeadline",row.title);
     name.setAttribute("aria-hidden","true");
     cover.prepend(element("span","previewPlatform",row.platform),name);
   }
   cover.append(image,credit);
   if(row.image && row.image.startsWith("https://")){
     credit.hidden=true;image.onerror=useFallback;image.src=row.image;
   }else useFallback();
   const date=kstDay.format(new Date(row.date));
   link.append(cover,element("small","",[row.player ? row.player+" 선수" : row.supplier,row.platform,date].filter(Boolean).join(" · ")),element("h3","",row.title),
     element("p","",row.postUrl ? "게시물 원문 보기 ↗" : row.source==="Google 뉴스 색인" ? "Google 뉴스 경유 · 게시물 보기 ↗" : row.source+" · 원문 보기 ↗"));
   return link;
 }
 for(const [category,group] of [["국내 선수",items.filter(r=>r.player)],["국내 용품 업체",items.filter(r=>r.supplier)],["당구",items.filter(r=>!r.player && !r.supplier)]]){
   if(!group.length)continue;
   const grid=element("div","newsGrid socialGrid");
   const preview=!role && socialRoles[category] && group.length>6;
   let shown=0;
   const more=button("게시물 더 보기","chip socialMore",appendPage);
   function appendPage(){
     const batch=group.slice(shown,shown+(preview?6:30));
     grid.append(...batch.map(card));shown+=batch.length;more.hidden=shown>=group.length;
   }
   appendPage();
   out.append(element("h2","",category+" 소식"),grid);
   if(preview)out.append(button(category+" 소식 "+group.length+"건 모두 보기","chip socialMore",()=>{
     infoState.social=category;socialAccounts[socialRoles[category]]="";showBriefing("social");$("briefTitle").scrollIntoView({block:"start"});
   }));
   else if(shown<group.length)out.append(more);
 }
 if(!items.length)out.append(element("p","matchEmpty","아직 수집된 공개 당구 소식이 없습니다."));
}
function showBriefing(route){
 const data=window.HANDI_BRIEFING||{ranks:{},news:{},calendar:{}};
 $("briefTitle").textContent={ranking:"선수 랭킹",schedule:"대회 스케줄",news:"당구 뉴스",social:"당구 SNS 소식"}[route];
 const health=window.HANDI_UPDATES?.menus?.[route], status=$("briefHealth");
 status.textContent=collectionHealth(health,route==="social"?1:6);
 if(/^\d+$/.test(health?.scheduledRun)){
  status.append(" · ",sourceLink("예약 실행 상세 ↗","https://github.com/kimbbiru/handi-up/actions/runs/"+health.scheduledRun));
 }
 const failed=route==="social"?Object.entries(window.HANDI_SOCIAL?.feeds||{}).filter(([,feed])=>feed.failures?.length).map(([name])=>name):data.failedSources?.[{news:"news",schedule:"calendar",ranking:"ranks"}[route]];
 if(failed?.length)status.append(" · 재확인 중 "+failed.map(name=>name==="파두스"?"동호인 대회 공고":name).join(", "));
 const out=$("briefContent");out.replaceChildren();
 ({ranking:rankingView,schedule:scheduleView,news:newsView,social:socialView})[route](data,out);
}
