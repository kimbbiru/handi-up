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
    details.append(watchTitle(item),
      element("div","rankTags",tags.length ? tags.map(tag => "#"+tag).join(" ") : "등록된 태그 없음"),
      element("small","",item.channel + " · 조회수 " + item.views.toLocaleString("ko-KR") + "회"));
    entry.append(preview,details);
    row.append(entry);
    list.append(row);
  }
  $("toolsBody").replaceChildren(element("p","",ranked.length ? "전체 채널에서 확인된 조회수 기준 · " + ranked.length + "편" : "조회수가 확인된 영상이 없습니다."),list);
  $("lessonDialog").showModal();
  $("lessonDialog").scrollTop = 0;
}
