"""Public metadata returned by SOOP station VOD > All."""
import json
import re
from urllib.parse import urlencode
import broadcasts as b


def station_page(owner,page,keyword=""):
    if not re.fullmatch(r"[A-Za-z0-9_]+",owner):
        raise ValueError("Invalid SOOP channel ID")
    params=urlencode(dict(startDate="",endDate="",keyword=keyword,orderBy="reg_date",perPage=60,page=page,
                          field="title" if keyword else "title,contents,user_nick,user_id"))
    url=f"https://api-channel.sooplive.com/v1.3/channel/{owner}/vod/all/streamer?"+params
    data=json.loads(b.read(url))
    meta=data["meta"]
    if int(meta["currentPage"])!=page or not isinstance(data["contents"],list):
        raise ValueError("Unexpected station page")
    rows=[]
    for item in data["contents"]:
        v=item.get("ucc") or {}
        public=(item.get("authNo")==101 and v.get("flag")=="SUCCEED" and v.get("paidPpv") is False)
        rows.append(dict(title_no=str(item["titleNo"]),title=item.get("titleName"),user_id=item.get("userId"),
                         user_nick=item.get("userNick"),auth="OPEN_ALL" if public else "",grade=v.get("grade"),
                         file_type=v.get("fileType"),reg_date=item.get("regDate"),thumbnail_path=v.get("thumb"),
                         vod_category_name="당구" if "당구" in (v.get("categoryTags") or []) else "",
                         vod_duration=v.get("totalFileDuration"),view_cnt=(item.get("count") or {}).get("readCnt")))
    return {"DATA":rows,"HAS_MORE_LIST":page<int(meta["totalPages"]),"TOTAL_CNT":int(meta["totalItems"])}


def scan_lessons(owner,state,consume,cutoff,terms=(),keyword=""):
    """Scan newest first until the prior head, the ten-year boundary, or the physical last page."""
    import time
    page=state.get("page",1)
    # A weekly complete pass also finds older VODs that become public.
    stop_at=set(state.get("head",[])) if state.get("fullReview",0)>time.time() else set()
    while True:
        data=station_page(owner,page,keyword)
        # Each accepted title must contain at least one of the supplied literal terms.
        # Search those terms individually on very large mixed-content stations.
        if terms and page == 1 and data["TOTAL_CNT"] > 50000:
            searches = state.setdefault("terms", {})
            for term in terms:
                scan_lessons(owner,searches.setdefault(term,{}),consume,cutoff,keyword=term)
            return
        items=data["DATA"]
        ids=[x["title_no"] for x in items]
        if page==1:
            state["newHead"]=ids[:8]
        if (not items and data["HAS_MORE_LIST"]) or (ids and ids[:3]==state.get("last")):
            raise ValueError("station pagination stalled")
        for item in items:
            if item.get("user_id")==owner:
                consume(item)
        dated=[x["reg_date"][:10] for x in items if x.get("reg_date")]
        beyond_window=bool(dated) and len(dated)==len(items) and max(dated)<cutoff
        if not data["HAS_MORE_LIST"] or stop_at.intersection(ids) or beyond_window:
            state.update(head=state.pop("newHead",[]),page=1)
            state.pop("last",None)
            if not stop_at:
                state["fullReview"]=int(time.time())+7*86400
            return
        page+=1
        state.update(page=page,last=ids[:3])
        time.sleep(.2)
