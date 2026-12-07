"use strict";
const infoState = {ranking:"PBA",schedule:"전체",news:"전체",purpose:"전체",period:"진행·예정",region:""};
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
 ["당구장·커뮤니티","대대당구","핸디별 구장 대회 · 신청","https://xn--2e0b78huaa.com/competitions/list"],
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
 node.replaceChildren(...values.map(v=>button(labels[v]||v,"chip",()=>{infoState[field]=v;showBriefing(route);},infoState[field]===v)));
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
 const stories=Object.entries(data.news).flatMap(([source,feed])=>feed.items.map(a=>({...a,source}))).sort((a,b)=>b.date.localeCompare(a.date));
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
function scheduleView(data,out){
 const categories=["전체",...Object.keys(rankLabels),"KBF 대회","KBF 지역","지역 협회","당구장·동호인"];
 choices($("briefFilters"),categories,"schedule","schedule",rankLabels);
 const form=element("div","eventFilters");
 for(const [label,field,values] of [["목적","purpose",["전체","관람","선수 출전","동호인 참가"]],["기간","period",["진행·예정","지난 대회","전체"]]]){
  const wrap=element("label","",label+" "),select=element("select");
  for(const v of values)select.append(new Option(v,v));select.value=infoState[field];
  select.onchange=()=>{infoState[field]=select.value;showBriefing("schedule");};wrap.append(select);form.append(wrap);
 }
 const search=element("input");search.type="search";search.placeholder="지역·장소·대회명 검색";search.setAttribute("aria-label",search.placeholder);search.value=infoState.region;
 form.append(search);out.append(form);
 const events=Object.values(data.calendar||{}).flatMap(s=>s.items);
 events.push({name:"경기도의장배 전국 3쿠션 당구대회",start:"2026-12-09",end:"2026-12-11",place:"경기 시흥",groups:["KBF 지역","지역 협회"],url:eventSources[7][3]});
 const today=new Intl.DateTimeFormat("sv-SE",{timeZone:"Asia/Seoul"}).format(new Date());
 const list=element("div","events");out.append(list);
 function display(){
  const category=infoState.schedule;
  const selected=events.filter(e=>{
   const audiences=e.audiences|| (e.groups.includes("당구장·동호인")?["동호인 참가"]:e.groups.some(g=>/^(L?PBA|UMB)/.test(g))?["선수 출전"]:[]);
   return (category==="전체"||e.groups.includes(category)||category.startsWith("UMB")&&e.groups.includes("UMB 오픈"))
    && (infoState.period==="전체"||(infoState.period==="지난 대회"?e.end<today:e.end>=today))
    && (infoState.purpose==="전체"||infoState.purpose==="관람"||audiences.includes(infoState.purpose))
    && (e.name+" "+e.place).toLowerCase().includes(infoState.region.trim().toLowerCase());
  }).sort((a,b)=>infoState.period==="지난 대회"?b.start.localeCompare(a.start):a.start.localeCompare(b.start));
  list.replaceChildren();
  for(const e of selected){
   const link=sourceLink("",e.url,"eventRow"),info=element("div");info.append(element("small","",e.groups.join(" · ")),element("h3","",e.name));
   if(e.place)info.append(element("p","",e.place));
   link.append(element("time","",e.start+(e.start!==e.end?" ~ "+e.end:"")),info,element("span","","↗"));list.append(link);
  }
  if(!selected.length)list.append(element("p","subtle","조건에 맞는 일정이 없습니다. 아래 주최처에서 추가 공지를 확인할 수 있습니다."));
 }
 search.oninput=()=>{infoState.region=search.value;display();};display();
 const directory=element("details","directory"),summary=element("summary","","주최처 · 지역별 공지와 참가 신청");directory.open=true;directory.append(summary);out.append(directory);
 for(const group of [...new Set(eventSources.map(s=>s[0]))]){
  const section=element("div","sourceGroup");section.append(element("h3","",group));
  for(const [,name,description,url] of eventSources.filter(s=>s[0]===group)){const link=sourceLink(name+" ↗",url);link.append(element("small","",description));section.append(link);}
  directory.append(section);
 }
}
function showBriefing(route){
 const data=window.HANDI_BRIEFING||{ranks:{},news:{},calendar:{}};
 $("briefTitle").textContent={ranking:"선수 랭킹",schedule:"대회 스케줄",news:"당구 뉴스"}[route];
 const out=$("briefContent");out.replaceChildren();
 ({ranking:rankingView,schedule:scheduleView,news:newsView})[route](data,out);
}
