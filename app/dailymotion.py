import re
import httpx
from urllib.parse import quote
from .config import SEARCH_LIMIT

API = "https://api.dailymotion.com"

async def search_videos(query):
    params = {
        "search": query,
        "limit": SEARCH_LIMIT,
        "fields": "id,title,duration,thumbnail_url,url,owner.screenname,created_time"
    }
    async with httpx.AsyncClient(timeout=20, follow_redirects=True) as client:
        r = await client.get(f"{API}/videos", params=params)
        r.raise_for_status()
        data = r.json()
        return data.get("list", [])

def make_queries(meta):
    title = meta.get("original_title") or meta.get("title") or ""
    alt = meta.get("title") or title
    year = meta.get("year") or ""
    if meta["kind"] == "series":
        s, e = int(meta["season"]), int(meta["episode"])
        return list(dict.fromkeys([
            f'{title} S{s:02d}E{e:02d}',
            f'{title} {s}x{e:02d}',
            f'{alt} season {s} episode {e}',
            f'{title} episode {e}',
        ]))
    return list(dict.fromkeys([f"{title} {year}".strip(), title, alt]))

def score_video(video, meta):
    title = (video.get("title") or "").lower()
    target = (meta.get("original_title") or meta.get("title") or "").lower()
    score = 0
    if target and target in title:
        score += 45
    elif any(w in title for w in target.split() if len(w) > 2):
        score += 15
    if meta["kind"] == "series":
        s, e = int(meta["season"]), int(meta["episode"])
        patterns = [rf"s0?{s}[\s._-]*e0?{e}\b", rf"\b{s}x0?{e}\b",
                    rf"season\s*{s}.*episode\s*{e}\b"]
        if any(re.search(p, title) for p in patterns):
            score += 55
        elif re.search(rf"\bepisode\s*0?{e}\b", title):
            score += 15
        else:
            score -= 25
        duration = video.get("duration") or 0
        expected = meta.get("duration") or 0
        if expected and duration >= expected * 45:
            score += 20
        elif expected and duration and duration < expected * 30:
            score -= 40
    else:
        year = str(meta.get("year") or "")
        if year and year in title:
            score += 15
        duration = video.get("duration") or 0
        if duration >= 3600:
            score += 15
        elif duration < 900:
            score -= 35
    return score

async def find_matches(meta, max_results=5):
    seen, candidates = set(), []
    for query in make_queries(meta):
        try:
            videos = await search_videos(query)
        except Exception:
            continue
        for v in videos:
            vid = v.get("id")
            if not vid or vid in seen:
                continue
            seen.add(vid)
            v["_score"] = score_video(v, meta)
            candidates.append(v)
    candidates.sort(key=lambda x: x["_score"], reverse=True)
    return [v for v in candidates if v["_score"] >= 35][:max_results]

async def extract_hls(video_id):
    """Resolve a public Dailymotion video to a playable HLS variant."""
    headers = {"User-Agent": "Mozilla/5.0"}
    async with httpx.AsyncClient(timeout=20, follow_redirects=True, headers=headers) as client:
        await client.get("https://www.dailymotion.com/", headers=headers)
        r = await client.get(f"https://www.dailymotion.com/player/metadata/video/{video_id}")
        r.raise_for_status()
        data = r.json()
        qualities = data.get("qualities") or {}
        auto = qualities.get("auto") or []
        if auto and auto[0].get("url"):
            master = auto[0]["url"]
            mr = await client.get(master)
            mr.raise_for_status()
            text = mr.text
            variants = re.findall(r'^(https?://[^\\r\\n]+)', text, re.M)
            if variants:
                return variants[-1]
            return master
    return None
