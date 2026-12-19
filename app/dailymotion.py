import re
import httpx
from urllib.parse import urljoin
from .config import SEARCH_LIMIT

API = "https://api.dailymotion.com"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
      "AppleWebKit/537.36 Chrome/120.0 Safari/537.36")


async def search_videos(query):
    params = {
        "search": query,
        "limit": max(1, min(SEARCH_LIMIT, 100)),
        "fields": "id,title,duration,thumbnail_url,url,owner.screenname,created_time"
    }
    async with httpx.AsyncClient(timeout=18, follow_redirects=True,
                                 headers={"User-Agent": UA}) as client:
        response = await client.get(f"{API}/videos", params=params)
        response.raise_for_status()
        payload = response.json()
        return payload.get("list", []) if isinstance(payload, dict) else []


def make_queries(meta):
    title = (meta.get("original_title") or meta.get("title") or "").strip()
    alt = (meta.get("title") or title).strip()
    year = str(meta.get("year") or "")
    if meta.get("kind") == "series":
        season, episode = int(meta["season"]), int(meta["episode"])
        episode_title = (meta.get("episode_title") or "").strip()
        queries = [
            f"{title} S{season:02d}E{episode:02d}",
            f"{title} {season}x{episode:02d}",
            f"{alt} S{season:02d}E{episode:02d}",
            f"{title} season {season} episode {episode}",
            f"{title} episode {episode}",
        ]
        if episode_title:
            queries.insert(0, f"{title} {episode_title}")
        return list(dict.fromkeys(q for q in queries if q.strip()))
    return list(dict.fromkeys(q for q in [
        f"{title} {year}".strip(), title, alt,
    ] if q))


def _clean(value):
    return re.sub(r"[^a-z0-9]+", " ", (value or "").lower()).strip()


def score_video(video, meta):
    video_title = _clean(video.get("title"))
    target = _clean(meta.get("original_title") or meta.get("title"))
    score = 0
    if target and target in video_title:
        score += 45
    else:
        words = [w for w in target.split() if len(w) > 2]
        if words:
            score += round(35 * sum(w in video_title for w in words) / len(words))

    if meta.get("kind") == "series":
        season, episode = int(meta["season"]), int(meta["episode"])
        patterns = [
            rf"\bs0?{season}\s*e0?{episode}\b",
            rf"\b{season}\s*x\s*0?{episode}\b",
            rf"\bseason\s*{season}\s*episode\s*0?{episode}\b",
        ]
        if any(re.search(p, video_title) for p in patterns):
            score += 60
        elif re.search(rf"\bepisode\s*0?{episode}\b", video_title):
            score += 18
        else:
            score -= 30

        episode_title = _clean(meta.get("episode_title"))
        if episode_title and episode_title in video_title:
            score += 25
        duration = int(video.get("duration") or 0)
        expected = int(meta.get("duration") or 0) * 60
        if expected and duration:
            if duration >= expected * 0.65:
                score += 10
            elif duration < 180:
                score -= 15
    else:
        year = str(meta.get("year") or "")
        if year and year in video_title:
            score += 15
        duration = int(video.get("duration") or 0)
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
        except (httpx.HTTPError, ValueError):
            continue
        for video in videos:
            video_id = video.get("id")
            if not video_id or video_id in seen:
                continue
            seen.add(video_id)
            video["_score"] = score_video(video, meta)
            candidates.append(video)
    candidates.sort(key=lambda item: item["_score"], reverse=True)
    # Episode-title matches are allowed even when uploaders omit SxxExx tags.
    threshold = 30 if meta.get("kind") == "series" else 35
    return [v for v in candidates if v["_score"] >= threshold][:max_results]


def _find_media_urls(value, quality="auto"):
    """Collect progressive MP4 and HLS URLs from Dailymotion player metadata."""
    found = []
    if isinstance(value, dict):
        current_quality = str(value.get("quality") or value.get("name") or quality)
        for key, child in value.items():
            if key in ("url", "src") and isinstance(child, str):
                lower = child.lower().split("?", 1)[0]
                if ".m3u8" in lower or ".mp4" in lower:
                    found.append({
                        "url": child,
                        "format": "hls" if ".m3u8" in lower else "mp4",
                        "quality": current_quality,
                        "type": str(value.get("type") or "")
                    })
            else:
                found.extend(_find_media_urls(child, current_quality))
    elif isinstance(value, list):
        for child in value:
            found.extend(_find_media_urls(child, quality))
    elif isinstance(value, str):
        lower = value.lower().split("?", 1)[0]
        if ".m3u8" in lower or ".mp4" in lower:
            found.append({
                "url": value,
                "format": "hls" if ".m3u8" in lower else "mp4",
                "quality": quality,
                "type": ""
            })
    return found


def _quality_rank(item):
    match = re.search(r"(\d{3,4})", str(item.get("quality") or ""))
    return int(match.group(1)) if match else 0


def _choose_variant(master_text, master_url):
    lines = [line.strip() for line in master_text.splitlines() if line.strip()]
    variants = []
    pending_bandwidth = 0
    for line in lines:
        if line.startswith("#EXT-X-STREAM-INF"):
            match = re.search(r"BANDWIDTH=(\d+)", line)
            pending_bandwidth = int(match.group(1)) if match else 0
        elif not line.startswith("#") and ".m3u8" in line:
            variants.append((pending_bandwidth, urljoin(master_url, line)))
            pending_bandwidth = 0
    if variants:
        variants.sort(key=lambda item: item[0])
        capped = [item for item in variants if item[0] <= 4_000_000]
        return (capped or variants)[-1][1]
    return master_url


async def extract_streams(video_id):
    """Resolve public Dailymotion player metadata into MP4 and/or HLS streams."""
    headers = {"User-Agent": UA, "Referer": "https://www.dailymotion.com/"}
    async with httpx.AsyncClient(timeout=20, follow_redirects=True,
                                 headers=headers) as client:
        await client.get("https://www.dailymotion.com/")
        response = await client.get(
            f"https://www.dailymotion.com/player/metadata/video/{video_id}"
        )
        response.raise_for_status()
        payload = response.json()
        media = _find_media_urls(payload)
        results, seen = [], set()
        # Prefer progressive MP4 URLs when available; retain HLS as a fallback.
        media.sort(key=lambda item: (
            0 if item["format"] == "mp4" else 1,
            -_quality_rank(item)
        ))
        for item in media:
            url = item["url"]
            if url in seen:
                continue
            seen.add(url)
            if item["format"] == "hls":
                try:
                    playlist = await client.get(url)
                    playlist.raise_for_status()
                    # Keep the master playlist intact. It lets Stremio's HLS
                    # player select a rendition adaptively instead of forcing
                    # one child playlist that may be too large or incompatible.
                    # Relative variant/segment URLs are resolved by the player
                    # against this master URL.
                    if "#EXT-X-STREAM-INF" in playlist.text:
                        item["quality"] = "Adaptive HLS"
                except httpx.HTTPError:
                    continue
            results.append({
                "url": url,
                "format": item["format"],
                "quality": item["quality"]
            })
        return results


async def extract_hls(video_id):
    """Backward-compatible helper returning the best available HLS URL."""
    streams = await extract_streams(video_id)
    return next((item["url"] for item in streams if item["format"] == "hls"), None)


async def probe_stream(item):
    """Check whether a resolved media URL actually serves playable bytes."""
    url = item.get("url") or ""
    headers = {
        "User-Agent": UA,
        "Referer": "https://www.dailymotion.com/",
        "Origin": "https://www.dailymotion.com",
        "Range": "bytes=0-1023",
        "Accept": "*/*",
        "Accept-Encoding": "identity",
    }
    result = {"format": item.get("format"), "quality": item.get("quality")}
    try:
        async with httpx.AsyncClient(timeout=12, follow_redirects=True,
                                     headers=headers) as client:
            if item.get("format") == "mp4":
                response = await client.get(url)
                result.update({
                    "status": response.status_code,
                    "content_type": response.headers.get("content-type"),
                    "content_range": response.headers.get("content-range"),
                    "accept_ranges": response.headers.get("accept-ranges"),
                    "bytes_received": len(response.content),
                    "final_host": response.url.host,
                    "playable_probe": response.status_code in (200, 206)
                        and len(response.content) > 0
                })
                return result

            playlist = await client.get(url, headers={k: v for k, v in headers.items() if k != "Range"})
            result.update({
                "playlist_status": playlist.status_code,
                "playlist_type": playlist.headers.get("content-type"),
                "playlist_bytes": len(playlist.content),
                "final_host": playlist.url.host,
            })
            if playlist.status_code != 200:
                result["playable_probe"] = False
                return result

            lines = [line.strip() for line in playlist.text.splitlines() if line.strip()]
            media_url = None
            if any(line.startswith("#EXT-X-STREAM-INF") for line in lines):
                variants = []
                bandwidth = 0
                for line in lines:
                    if line.startswith("#EXT-X-STREAM-INF"):
                        match = re.search(r"BANDWIDTH=(\\d+)", line)
                        bandwidth = int(match.group(1)) if match else 0
                    elif not line.startswith("#"):
                        variants.append((bandwidth, urljoin(str(playlist.url), line)))
                if variants:
                    variants.sort(key=lambda pair: pair[0])
                    variant = await client.get(variants[0][1], headers={k: v for k, v in headers.items() if k != "Range"})
                    result["variant_status"] = variant.status_code
                    if variant.status_code == 200:
                        lines = [line.strip() for line in variant.text.splitlines() if line.strip()]
                        playlist = variant
            for line in lines:
                if not line.startswith("#"):
                    media_url = urljoin(str(playlist.url), line)
                    break
            if not media_url:
                result["playable_probe"] = False
                result["reason"] = "No media segment found in playlist"
                return result
            segment = await client.get(media_url)
            result.update({
                "segment_status": segment.status_code,
                "segment_type": segment.headers.get("content-type"),
                "segment_bytes": len(segment.content),
                "playable_probe": segment.status_code in (200, 206) and len(segment.content) > 0
            })
            return result
    except Exception as exc:
        result.update({"playable_probe": False, "error": f"{type(exc).__name__}: {str(exc)[:180]}"})
        return result
