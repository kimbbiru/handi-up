"""Optional, public-only YouTube reads. Credentials never enter checkpoints or URLs."""
import json
import os
import re
from datetime import datetime, timedelta
from urllib.parse import urlencode
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.error import HTTPError
from zoneinfo import ZoneInfo

import collect as c
import discovery
import creator_scan
from collections import Counter
from lesson_history import relevant
from youtube_history_api import (duration, lesson_format,
                                 ApiError, playlist_form, resume_time)

SCOPE = "https://www.googleapis.com/auth/youtube.readonly"
PACIFIC = ZoneInfo("America/Los_Angeles")
SECRET = "HANDI_YT_READONLY"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def read_json(req):
    try:
        with build_opener(NoRedirect).open(req, timeout=12) as response:
            return json.load(response)
    except HTTPError as exc:
        try:
            reason = json.load(exc)["error"]["errors"][0]["reason"]
        except (KeyError, IndexError, ValueError, TypeError):
            reason = str(exc.code)
        raise ApiError(reason, exc.headers.get("Retry-After")) from None


def token(config):
    form = {k:config[k] for k in ("client_id","client_secret","refresh_token")}
    form["grant_type"] = "refresh_token"
    result = read_json(Request("https://oauth2.googleapis.com/token", data=urlencode(form).encode()))
    if set(result.get("scope","").split()) != {SCOPE}:
        raise ApiError("scope")
    return result["access_token"]


class Reader:
    def __init__(self, config, budget, now, limit=1200):
        self.budget = budget
        self.limit = limit
        self.used = 0
        self.config = config
        self.access = None
        today = now.astimezone(PACIFIC).date().isoformat()
        if today != budget.get("day"):
            budget.update(day=today, data=0, search=0)

    def __call__(self, endpoint, **params):
        required = {"channels":"id","videos":"id","playlistItems":"playlistId","search":"q"}
        if (endpoint not in required or not params.get(required[endpoint])
                or set(params) - {"id","part","playlistId","pageToken","videoId","maxResults",
                                  "q","order","publishedAfter","publishedBefore","type"}):
            raise ValueError("Unsupported request")
        group = "search" if endpoint == "search" else "data"
        if self.used >= self.limit or self.budget[group] >= (discovery.DAILY_SEARCH if group == "search" else (2200 if self.limit==8 else discovery.DAILY_DATA)):
            raise ApiError("localLimit")
        if not self.access:
            self.access = token(self.config)
        self.used += 1
        self.budget[group] += 1
        query = urlencode({k:v for k,v in params.items() if v})
        data = read_json(Request("https://www.googleapis.com/youtube/v3/"+endpoint+"?"+query,
                                 headers={"Authorization":"Bearer "+self.access}))
        # Some empty list responses omit items. Never advance on a truncated page.
        empty_kind = {"playlistItems":"youtube#playlistItemListResponse", "search":"youtube#searchListResponse", "channels":"youtube#channelListResponse", "videos":"youtube#videoListResponse"}
        if (endpoint in empty_kind and isinstance(data,dict) and "items" not in data
                and data.get("kind") == empty_kind[endpoint] and not data.get("nextPageToken")
                and isinstance(data.get("pageInfo"),dict) and data["pageInfo"].get("totalResults") == 0):
            return dict(data,items=[])
        if not isinstance(data,dict) or not isinstance(data.get("items"),list):
            raise ValueError("Incomplete list")
        return data


def public_video(item):
    return (item.get("status",{}).get("privacyStatus") == "public"
            and item.get("snippet",{}).get("liveBroadcastContent") == "none"
            and not item.get("liveStreamingDetails"))


def video_batch(request, ids):
    if not ids:
        return []
    return request("videos",part="snippet,contentDetails,statistics,status,liveStreamingDetails",
                   id=",".join(ids))["items"]


def channels(request, names, stats, state, now):
    uploads = state.setdefault("uploads", {})
    today = now.date().isoformat()
    ids = [cid for cid in names if re.fullmatch(r"UC[\w-]{22}",cid,re.ASCII)
           and (stats.get(cid,{}).get("checked") != today or cid not in uploads)]
    for i in range(0,len(ids),50):
        batch = ids[i:i+50]
        try:
            rows = request("channels",part="statistics,contentDetails",id=",".join(batch))["items"]
        except ApiError as exc:
            if str(exc) not in {"channelNotFound","channelForbidden"}:
                raise
            continue
        except (ValueError,KeyError):
            # Keep existing stats and cursors. Missing channels are retried on the next run.
            print("Incomplete channel list, retrying later:",len(batch))
            continue
        for row in rows:
            cid = row["id"]
            if cid not in batch:
                continue
            values = row.get("statistics",{})
            record = dict(name=names[cid],checked=today)
            if values.get("hiddenSubscriberCount"):
                record["hidden"] = True
            elif str(values.get("subscriberCount","")).isdigit():
                record["count"] = int(values["subscriberCount"])
            stats[cid] = record
            pid = row.get("contentDetails",{}).get("relatedPlaylists",{}).get("uploads")
            if pid and uploads.get(cid,{}).get("id") != pid:
                uploads[cid] = {"id":pid}


def sync(request, saved, candidates, existing, known, blocked, stats, now, *, screen=None):
    from public_lessons import merge, FORM, BROADCAST
    old, atom = saved["official"], saved["atom"]
    state = atom.setdefault("officialRead", {})
    names = {**old["channels"], **json.loads((c.ROOT/"lesson-sources.json").read_text("utf8"))}
    channels(request,names,stats,state,now)
    by_id = {row["id"]:row for row in existing}
    pending = atom["pending"]
    checked = now.date().isoformat()
    forms = state.setdefault("formats", {})
    lookup = state.setdefault("formatQueue", {})
    reviewed = state.setdefault("reviewed", {})
    report = state["last"] = dict(added=0, refreshed=0, pages=0, searches=0, queries=[],
        checked=now.isoformat(timespec="seconds"), skips=Counter(), sources=Counter(), formats=Counter(),
        replayPages=0, replayFound=0, ocrChecks=0, recovered=0, newChannels=0, candidates=0)
    seen = set()
    enroll = {}
    publisher_counts = Counter(row.get("channelId") for row in existing)
    scout = creator_scan.Scout(state, names, now, report)
    for row in existing:
        cid = row.get("channelId")
        if cid and cid not in names and creator_scan.CHANNEL.fullmatch(cid):
            scout.track(cid,"prior",row.get("channel",""),0)
            if publisher_counts[cid] >= 2:
                enroll[cid] = row["channel"]
    for cid in lookup.values():
        scout.track(cid,"pending",priority=0)
    def consume(ids, owner=None, source="uploads"):
        batch = list(dict.fromkeys(v for v in ids if c.ID.fullmatch(v) and v not in blocked))
        if source != "refresh":
            report["skips"]["blocked"] += sum(v in blocked for v in ids)
            for vid in batch:
                if vid not in known and vid not in seen:
                    scout.reason(vid,source,"unavailable")
            report["skips"]["duplicate"] += sum(v in known or v in seen for v in batch)
            batch = [v for v in batch if v not in known and v not in seen]
            report["candidates"] += len(batch)
        rows = []
        details = {}
        proofs = {}
        returned = set()
        for item in video_batch(request,batch):
            vid = item["id"]
            if vid not in batch or vid in returned:
                continue
            returned.add(vid)
            if not public_video(item):
                if source != "refresh":
                    report["skips"]["notPublicOrStream"] += 1
                    scout.reason(vid,source,"notPublicOrStream")
                continue
            sn = item["snippet"]
            cid = sn["channelId"]
            if not creator_scan.CHANNEL.fullmatch(cid) or (owner and owner != cid):
                scout.reason(vid,source,"wrongChannel")
                report["skips"]["wrongChannel"] += 1
                continue
            date = datetime.fromisoformat(sn["publishedAt"].replace("Z","+00:00")).astimezone(c.KST)
            seconds = duration(item["contentDetails"]["duration"])
            if date > now or not seconds:
                report["skips"]["missingDurationOrFuture"] += 1
                scout.reason(vid,source,"missingDurationOrFuture")
                continue
            day = date.date().isoformat()
            metrics = dict(seconds=seconds,published=day,metadataChecked=checked)
            views = item.get("statistics",{}).get("viewCount")
            if str(views).isdigit():
                metrics.update(views=int(views), viewsChecked=checked)
            if vid in known:
                if vid in by_id and by_id[vid].get("channelId") == cid:
                    by_id[vid].update(metrics)
                    report["refreshed"] += 1
                continue
            seen.add(vid)
            if BROADCAST.search(sn["title"]):
                scout.reason(vid,source,"broadcast")
                report["skips"]["broadcast"] += 1
                continue
            if not relevant(sn["title"],sn["channelTitle"]):
                if vid in scout.proofs and scout.proofs[vid][0] == cid:
                    proofs[vid] = scout.proofs[vid][1]
                elif creator_scan.specialty(sn,publisher_counts[cid]):
                    proofs[vid] = {"specialist":True}
                else:
                    scout.queue(sn,vid,cid,source)
                    report["skips"]["notLesson"] += 1
                    continue
            scout.track(cid,source,sn["channelTitle"],0)
            pid = candidates.get(vid,"")
            form = FORM.get(pid[:4]) if pid[4:] == cid[2:] else None
            form = lesson_format(form or forms.get(vid),seconds,date.date())
            if not form:
                report["skips"]["formatPending"] += 1
                lookup[vid] = cid
                scout.reason(vid,source,"formatPending")
                continue
            scout.reason(vid,source,"conflict")
            rows.append(dict(id=vid,title=sn["title"],channel=sn["channelTitle"],
                             channelId=cid,published=day,forms=[form]))
            details[vid] = metrics
        if source != "refresh":
            report["skips"]["unavailable"] += len(batch)-len(returned)
        additions = merge(rows,pending,known,blocked,now,all_years=True,proofs=proofs)
        report["skips"]["conflict"] += len(rows)-len(additions)
        for vid,card in additions.items():
            card.update(details[vid])
        if screen is not None:
            original = set(additions)
            screen.filter(additions)
            for vid in original - additions.keys():
                lookup.pop(vid,None)
                scout.reason(vid,source,"quality")
                report["skips"]["quality"] += 1
        for vid,card in additions.items():
            scout.reason(vid,source,"added")
            if vid in proofs:
                report["specialist" if proofs[vid].get("specialist") else "recovered"] += 1
            report["sources"][source] += 1
            report["formats"][card["format"]] += 1
            cid = card["channelId"]
            publisher_counts[cid] += 1
            if cid not in names and publisher_counts[cid] >= 2:
                enroll[cid] = card["channel"]
            existing.append(card)
            known.add(vid)
            by_id[vid] = card
            lookup.pop(vid,None)
            report["added"] += 1

    channels_budget = getattr(request, "budget", {})
    def room():
        return min(getattr(request, "limit", 1200) - getattr(request, "used", 0),
                   discovery.DAILY_DATA - channels_budget.get("data", 0))

    def refresh_metrics():
        # Only spend the remaining allowance after discovery.
        refresh = state.setdefault("refresh", {})
        refresh_ids = sorted((v for v in by_id if c.ID.fullmatch(v) and v not in blocked
                             and refresh.get(v,"") < checked and by_id[v].get("metadataChecked") != checked),
                             key=lambda v:(refresh.get(v,""),bool(by_id[v].get("seconds")),v))[:min(1000, max(0, room()-1)*50)]
        for i in range(0,len(refresh_ids),50):
            batch = refresh_ids[i:i+50]
            consume(batch,source="refresh")
            refresh.update(dict.fromkeys(batch,checked))


    for task, args in ((scout.find, (request,)),
                       (discovery.search, (request, old, state, now, consume, report)),
                       (discovery.replays, (request, state, now, report))):
        try:
            task(*args)
        except (OSError, ValueError, KeyError, TypeError, IndexError):
            report["skips"][task.__name__+"Interrupted"] += 1

    scout.playlists(request,consume,room)
    scout.probe(request,consume,room)
    scout.fallback(request,consume,room,atom.get("failedFeeds",[]))
    scout.revisit(reviewed,known,blocked,seen,consume,room)
    checks = [v for v in candidates if v not in known and v not in blocked and v not in reviewed][:1000]
    for i in range(0,len(checks),50):
        batch = checks[i:i+50]
        consume(batch,source="seed")
        reviewed.update(dict.fromkeys(batch,checked))

    # Only advance an upload or search cursor after its video details have been processed.
    uploads = state["uploads"]
    for cid,entry in sorted(uploads.items(),key=lambda p:p[1].get("at",0)):
        if report["pages"] >= 150 or room() < 3:
            break
        if entry.get("next",0) > now.timestamp():
            continue
        entry["at"] = int(now.timestamp())
        try:
            result = request("playlistItems",part="contentDetails,status",playlistId=entry["id"],
                             maxResults=50,pageToken=entry.get("cursor"))
        except ApiError as exc:
            if str(exc) in {"invalidPageToken","playlistNotFound","playlistItemsNotAccessible"}:
                entry.pop("cursor",None)
                entry.update(next=int(now.timestamp())+86400,done=False)
                continue
            raise
        ids = [x["contentDetails"]["videoId"] for x in result["items"]
               if x.get("status",{}).get("privacyStatus")=="public"]
        consume(ids,cid)
        cursor = result.get("nextPageToken")
        entry.update(cursor=cursor,done=not cursor,next=0 if cursor else int(now.timestamp())+7*86400)
        report["pages"] += 1
    scout.thumbnails(consume, room, seen)
    # Probe leads found by rechecks and OCR even if the first search had no hits.
    scout.probe(request,consume,room,20)
    # Re-read matched IDs in batches. A short duration alone is not format evidence.
    resolved = []
    for vid in list(lookup)[:200]:
        if room() < 8:
            break
        cid = lookup.pop(vid)
        if vid in known or vid in blocked:
            continue
        lookup[vid] = cid
        report["formatChecks"] += 1
        try:
            match = playlist_form(request,vid,cid)
        except ApiError as exc:
            if str(exc) not in {"backendError","503","404","forbidden"}:
                raise
            report["retryErrors"]["format"] += 1
            continue
        except (OSError, ValueError, KeyError):
            report["retryErrors"]["format"] += 1
            continue
        if match:
            forms[vid] = match
            seen.discard(vid)
            resolved.append(vid)
    for i in range(0,len(resolved),50):
        consume(resolved[i:i+50],source="format")
    old["channels"].update(enroll)
    report["newChannels"] = len(enroll)
    names.update(enroll)
    scout.finish(enroll,known,blocked)
    # Fetch public stats for newly enrolled channels.
    if enroll and room()>len(enroll)//50+1:
        channels(request,enroll,stats,state,now)
    report.update(completed=sum(bool(uploads.get(cid,{}).get("done")) for cid in names),
                  channels=len(names),pendingChannels=sum(cid not in uploads for cid in names))

    report["waitingFormat"] = len(lookup)
    report["remaining"] = len(set(candidates)-known-set(reviewed)-blocked)
    report["total"] = len(candidates)
    report["reviewed"] = len(reviewed)
    refresh_metrics()
    return report


def read_retry_at(state):
    """Respect both the service backoff and the local Pacific-day allowance."""
    after = state.get("after", 0)
    budget = state.get("budget", {})
    if budget.get("data", 0) >= discovery.DAILY_DATA and budget.get("day"):
        midnight = datetime.fromisoformat(budget["day"]).replace(tzinfo=PACIFIC) + timedelta(days=1)
        return max(after, int(midnight.timestamp()))
    return after


def resume_due(atom, now):
    reader = atom.get("officialRead", {})
    due = read_retry_at(reader)
    last = atom.get("last", {}).get("oauth", {})
    return bool(due and now.timestamp() >= due and
                (last.get("status") == "paused" or (
                    last.get("status") in ("ok", "partial") and
                    reader.get("budget", {}).get("data", 0) >= discovery.DAILY_DATA)))


def run_optional(saved, candidates, existing, known, blocked, now, *, screen=None):
    from collection_updates import js_value
    from lesson_history import packed, atomic
    config = os.getenv(SECRET)
    if not config:
        return {"status":"off"}
    state = saved["atom"].setdefault("officialRead", {})
    due = read_retry_at(state)
    if due > now.timestamp():
        return {"status":"paused", "retryAt":datetime.fromtimestamp(due, c.KST).isoformat()}
    state.pop("after", None)
    stats_path = c.ROOT/"channel-stats.js"
    stats = js_value(stats_path.read_text("utf8"))
    state["last"] = {}
    try:
        reader = Reader(json.loads(config),state.setdefault("budget",{}),now)
        sync(reader,saved,candidates,existing,known,blocked,stats,now,screen=screen)
        status = "ok"
    except (ApiError, OSError, ValueError, KeyError, TypeError, AttributeError, IndexError) as exc:
        status = "paused" if isinstance(exc, ApiError) and str(exc) in {
            "quotaExceeded","dailyLimitExceeded","localLimit","429","rateLimitExceeded"} else "error"
        until = resume_time(str(exc),getattr(exc,"retry_after",None),1,now)
        if str(exc) == "localLimit" and read_retry_at(state) > now.timestamp():
            state["after"] = read_retry_at(state)
        else:
            state["after"] = max(int(now.timestamp())+3600,int(until.timestamp()))
        state["last"]["retryAt"] = datetime.fromtimestamp(read_retry_at(state), c.KST).isoformat()
        print("Read-only collection interrupted:",type(exc).__name__,status)
    if any(k.endswith("Interrupted") for k in state["last"].get("skips", {})) and status == "ok":
        status = "partial"
    state["last"]["budget"] = dict(state.get("budget", {}))
    atomic(stats_path,b"window.HANDI_CHANNEL_STATS = "+packed(stats)+b";\n")
    return dict(state["last"],status=status)


def confirm_live(data, prior, request, now):
    """Only positive public video evidence, with Billiboard taking precedence."""
    import broadcasts as b
    protected = b.protected_ids(data)
    roster = dict(b.CHANNELS.values())
    records = {}
    for item in [*prior.get("items",[]),*data.get("candidates",[])]:
        key = item.get("id","")
        if key.startswith("yt:") and c.ID.fullmatch(key[3:]) and key not in protected and not item.get("table"):
            records[key[3:]] = item
    # Include the most recent upload IDs for the configured channels, even when Atom is stale.
    if prior.get("uploadNext",0) <= now.timestamp():
        ids = []
        for cid in roster:
            try:
                result = request("playlistItems",part="contentDetails,status",playlistId="UU"+cid[2:],maxResults=6)
            except ApiError as exc:
                if str(exc) in {"playlistNotFound","playlistItemsNotAccessible"}:
                    continue
                raise
            ids.extend(r["contentDetails"]["videoId"] for r in result["items"]
                       if r.get("status",{}).get("privacyStatus")=="public")
        prior.update(uploadNext=int(now.timestamp())+900,ids=ids)
    for vid in prior.get("ids",[]):
        if "yt:"+vid not in protected and c.ID.fullmatch(vid):
            records.setdefault(vid,None)
    found = []
    ended = []
    for i in range(0,min(100,len(records)),50):
        batch = list(records)[i:i+50]
        for item in video_batch(request,batch):
            vid = item["id"]
            sn, stream = item.get("snippet",{}), item.get("liveStreamingDetails",{})
            cid = sn.get("channelId")
            if vid not in batch or cid not in roster or item.get("status",{}).get("privacyStatus")!="public":
                continue
            if stream.get("actualEndTime"):
                ended.append(vid)
                continue
            if sn.get("liveBroadcastContent")!="live" or not stream.get("actualStartTime"):
                continue
            started = datetime.fromisoformat(stream["actualStartTime"].replace("Z","+00:00"))
            if started > now:
                continue
            row = b.youtube_row(vid,sn["title"],roster[cid],started.astimezone(c.KST).date().isoformat(),
                                sn.get("description",""),confirmed_stream=True)
            if row:
                row.update(thumb=f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg",airedAt=stream["actualStartTime"])
                found.append(row)
    prior.update(items=found,ended=ended,checked=int(now.timestamp()),failed=False)


def supplement_live(data, previous):
    import broadcasts as b
    if not os.getenv(SECRET):
        return
    now = datetime.fromisoformat(data["checked"])
    epoch = int(now.timestamp())
    prior = dict(previous.get("verifiedStreams",{}))
    if epoch >= prior.get("next",0):
        prior["next"] = epoch+120
        try:
            request = Reader(json.loads(os.environ[SECRET]),prior.setdefault("budget",{}),now,8)
            confirm_live(data,prior,request,now)
        except (ApiError,OSError,KeyError,TypeError,ValueError,AttributeError,IndexError) as exc:
            prior.update(failed=True,next=max(epoch+300,int(resume_time(str(exc),getattr(exc,"retry_after",None),1,now).timestamp())))
    data["verifiedStreams"] = prior
    if prior.get("failed") or epoch-prior.get("checked",0)>150:
        data["errors"].append("YouTube 방송 상태")
        return
    data["officialChecked"] = prior["checked"]
    protected = b.protected_ids(data)
    data["items"].extend(x for x in prior["items"] if x["id"] not in protected)
    data["youtubeState"]["endedStreams"] = prior.get("ended",[])
    visible = b.protected_ids(data)
    data["candidates"] = [x for x in data["candidates"] if x["id"] not in visible]
