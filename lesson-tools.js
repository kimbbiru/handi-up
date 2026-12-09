"use strict";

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
  return Number.isSafeInteger(record?.count) ? "YouTube 구독자 " + record.count.toLocaleString("ko-KR") + "명" : "YouTube 구독자 수 미확인";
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
    img.alt = ""; img.loading = "lazy"; img.src = thumbnail(item.id);
    img.onerror = () => {
      img.onerror = null;
      img.src = "thumbs/hero-carom.webp";
    };
    cover.append(img);
    preview.append(cover,saveButton(item));
    const details = element("div","rankDetails");
    const tags = unique([...item.shots,...item.topics]);
    details.append(watchTitle(item),
      element("div","rankTags",tags.length ? tags.map(tag => "#"+tag).join(" ") : "등록된 태그 없음"),
      element("small","",item.channel + " · 조회수 " + item.views.toLocaleString("ko-KR") + "회"));
    entry.append(preview,details);
    row.append(entry);
    list.append(row);
  }
  $("toolsBody").replaceChildren(element("p","",ranked.length ? "전체 채널에서 확인된 조회수 기준 · " + ranked.length + "편" : "조회수가 확인된 영상이 없습니다."),list);
  $("lessonDialog").showModal();
}

const youtubeScope = "https://www.googleapis.com/auth/youtube.force-ssl";

async function youtubeRequest(token, resource, params, body) {
  const url = new URL("https://www.googleapis.com/youtube/v3/" + resource);
  url.search = new URLSearchParams(params);
  const headers = {Authorization:"Bearer " + token};
  const options = {headers,cache:"no-store"};
  if (body) {
    headers["Content-Type"] = "application/json";
    Object.assign(options,{method:"POST",body:JSON.stringify(body)});
  }
  const response = await fetch(url,options);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error?.errors?.[0]?.reason || String(response.status));
  return data;
}

async function youtubePages(token, resource, params) {
  const rows = [];
  let pageToken = "";
  do {
    const query = {...params,maxResults:"50"};
    if (pageToken) query.pageToken = pageToken;
    const data = await youtubeRequest(token,resource,query);
    rows.push(...data.items);
    pageToken = data.nextPageToken;
  } while (pageToken);
  return rows;
}

function loadGoogleIdentity() {
  if (window.google?.accounts?.oauth2) return Promise.resolve();
  return new Promise((resolve,reject) => {
    const script = document.createElement("script");
    script.src = "https://accounts.google.com/gsi/client";
    script.onload = resolve;
    script.onerror = () => {script.remove(); reject(new Error("identityUnavailable"));};
    document.head.append(script);
  });
}

function openPracticeExport(library) {
  const dialog = $("lessonDialog");
  $("toolsTitle").textContent = "연습함에서 YouTube 재생목록으로";
  const videos = library.filter(item => /^[\w-]{11}$/.test(item.id));
  const selected = new Set();
  const controls = element("div","lessonActions");
  const choices = element("div","exportChoices");
  const feedback = element("p");
  feedback.setAttribute("role","status");
  const lists = element("select");
  lists.setAttribute("aria-label","내 YouTube 재생목록");
  lists.hidden = true;
  const config = window.HANDI_YOUTUBE_CLIENT_ID;
  let token = "", busy = false;
  const all = button("전체 선택","chip",() => {
    const enable = selected.size !== videos.length;
    for (const input of choices.querySelectorAll("input")) {
      input.checked = enable;
      if (enable) selected.add(input.value); else selected.delete(input.value);
    }
    sync();
  });
  const transfer = button("YouTube에서 일괄 저장","chip",() => {
    const payload = {v:1,title:"나혼자만핸디업 연습함",ids:[...selected]};
    const bytes = new TextEncoder().encode(JSON.stringify(payload));
    const encoded = btoa(Array.from(bytes,b => String.fromCharCode(b)).join(""))
      .replaceAll("+","-").replaceAll("/","_").replace(/=+$/,"");
    window.open("https://www.youtube.com/#sv-import=" + encoded,"_blank","noopener,noreferrer");
    feedback.textContent = "YouTube 창에서 대상 재생목록을 고르고 추가를 확인하세요. 가져오기 창이 보이지 않으면 확장 설치 안내를 확인하세요.";
  });
  const connect = button("Google 계정 연결","chip",() => {
    const client = window.google.accounts.oauth2.initTokenClient({
      client_id:config,scope:youtubeScope,
      error_callback:() => { busy=false; sync(); feedback.textContent="연결 창을 닫았습니다. 다시 연결할 수 있습니다."; },
      callback:async result => {
        if (!dialog.open || !connect.isConnected) return;
        try {
          if (!result.access_token || !window.google.accounts.oauth2.hasGrantedAllScopes(result,youtubeScope)) throw new Error("access_denied");
          token = result.access_token;
          const playlists = await youtubePages(token,"playlists",{part:"snippet",mine:"true"});
          lists.replaceChildren(new Option("재생목록 선택",""),...playlists.map(p => new Option(p.snippet.title,p.id)));
          lists.hidden = false;
          feedback.textContent = playlists.length ? "저장할 재생목록을 선택하세요." : "YouTube에서 재생목록을 만든 후 다시 연결하세요.";
        } catch (e) {token=""; feedback.textContent="재생목록을 불러올 수 없습니다 ("+e.message+").";}
        busy=false; sync();
      }
    });
    busy=true; sync();
    try {client.requestAccessToken();} catch {busy=false; sync(); feedback.textContent="Google 연결 창을 열 수 없습니다.";}
  });
  const submit = button("재생목록에 추가","primary",async () => {
    const playlistId = lists.value;
    busy=true; sync();
    let added=0, skipped=0;
    try {
      const existing = new Set((await youtubePages(token,"playlistItems",{part:"contentDetails",playlistId})).map(row => row.contentDetails.videoId));
      for (const id of [...selected]) {
        if (existing.has(id)) skipped++;
        else {
          await youtubeRequest(token,"playlistItems",{part:"snippet"},{snippet:{playlistId,resourceId:{kind:"youtube#video",videoId:id}}});
          added++;
        }
        selected.delete(id);
        boxes.get(id).checked=false;
        feedback.textContent="추가 "+added+"편 · 이미 저장 "+skipped+"편 · 남은 선택 "+selected.size+"편";
      }
    } catch (error) {
      if (["authError","invalidCredentials","401"].includes(error.message)) {token=""; lists.hidden=true;}
      feedback.textContent="추가 "+added+"편 · 이미 저장 "+skipped+"편 · 남은 선택 "+selected.size+"편. 다시 시도할 수 있습니다 ("+error.message+").";
    } finally {busy=false; sync();}
  });
  const boxes = new Map();
  for (const item of videos) {
    const row = element("div","exportRow");
    const input = element("input");
    input.type="checkbox"; input.value=item.id; input.setAttribute("aria-label",item.title+" 선택");
    input.onchange=() => {if(input.checked)selected.add(item.id);else selected.delete(item.id);sync();};
    const link = watchTitle(item);
    boxes.set(item.id,input);
    row.append(input,link); choices.append(row);
  }
  const counter = element("span");
  let identityReady=false;
  function sync() {
    counter.textContent = selected.size + "편 선택";
    all.textContent = videos.length && selected.size===videos.length ? "전체 해제" : "전체 선택";
    all.disabled = busy || !videos.length;
    transfer.disabled = busy || !selected.size;
    connect.disabled = busy || !identityReady;
    submit.disabled = busy || !token || !lists.value || !selected.size;
    choices.inert=busy; lists.disabled=busy;
    $("toolsClose").disabled=busy;
  }
  const cancel = event => {if(busy)event.preventDefault();};
  dialog.addEventListener("cancel",cancel);
  dialog.addEventListener("close",() => {token="";dialog.removeEventListener("cancel",cancel);$("toolsClose").disabled=false;},{once:true});
  controls.append(all,transfer,counter);
  const account = element("div","lessonActions");
  if (config && videos.length) {
    account.append(connect,lists,submit);
    loadGoogleIdentity().then(()=>{if(connect.isConnected){identityReady=true;sync();}}).catch(()=>{feedback.textContent="Google 연결을 불러오지 못했습니다. 확장을 통한 일괄 저장을 이용하세요.";});
  }
  lists.onchange=sync;
  const help = videos.length ? "선택 후 같은 브라우저에서 YouTube에 로그인하고 저장할 재생목록을 고르세요." : "연습함에 저장된 YouTube 영상이 없습니다.";
  const instructions = element("p","","일괄 저장에는 YT Bulk Playlist Manager가 설치된 브라우저가 필요합니다. ");
  const guide = element("a","linkBtn","확장 설치 안내 ↗");
  guide.href = "https://github.com/062Leo/yt-bulk-playlist-manager#installation";
  guide.target="_blank"; guide.rel="noopener noreferrer"; instructions.append(guide);
  $("toolsBody").replaceChildren(element("p","",help + (library.length>videos.length ? " SOOP 영상은 YouTube 재생목록에 추가할 수 없습니다." : "")),instructions,controls,choices,account,feedback);
  sync(); dialog.showModal();
}
