from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, HTMLResponse
from .config import APP_NAME, MAX_STREAMS, TMDB_API_KEY
from .metadata import resolve_external_id, get_series_episode, get_movie
from .dailymotion import find_matches, extract_streams, probe_stream
from .cache import get, set_

app = FastAPI(title=APP_NAME)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["GET", "HEAD", "OPTIONS"],
    allow_headers=["*"],
)

# Resolved Dailymotion CDN URLs may be signed and expire independently of
# the source video. Keep them briefly so Stremio is less likely to reuse a
# stale playback URL; metadata/search can be resolved again on the next call.
STREAM_URL_CACHE_TTL = 300

MANIFEST = {
    "id": "com.dailymotion.universal.resolver",
    "version": "0.3.5",
    "name": "Dailymotion Universal Resolver",
    "description": "Finds public Dailymotion streams for movies and episodes in Stremio.",
    "resources": ["stream"],
    "types": ["movie", "series"],
    "idPrefixes": ["tt", "tvdb:", "tmdb:"],
    "behaviorHints": {"configurable": False, "configurationRequired": False}
}


@app.get("/", response_class=HTMLResponse)
async def root():
    return """<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
    <title>Dailymotion Universal Resolver</title></head><body style="font:16px system-ui;max-width:760px;margin:48px auto;padding:0 20px">
    <h1>Dailymotion Universal Resolver</h1><p>Stremio stream-only addon: tìm nguồn video Dailymotion theo phim/tập đang mở.</p>
    <p><a href="/manifest.json">Manifest JSON</a> · <a href="/health">Health check</a></p>
    <p><a href="stremio://dailymotion-universal-resolver.onrender.com/manifest.json">Cài vào Stremio</a></p>
    <p>Addon cung cấp nguồn ở trang phim/tập; không tạo mục phim riêng trong Discover.</p>
    </body></html>"""


@app.get("/health")
async def health():
    return {"ok": True, "tmdb_configured": bool(TMDB_API_KEY)}


@app.get("/manifest.json")
async def manifest():
    return MANIFEST


@app.get("/debug/series/{external_id:path}")
async def debug_series(external_id: str, season: int = 1, episode: int = 1):
    """Safe diagnostic: metadata resolution and ranked Dailymotion candidates."""
    try:
        meta_ref = await resolve_external_id(external_id, "series")
        if not meta_ref:
            return {"ok": False, "stage": "metadata_lookup", "message": "ID chưa ánh xạ được qua TMDB/TVMaze"}
        meta = await get_series_episode(
            meta_ref["tmdb_id"], season, episode, meta_ref.get("tvmaze_id")
        )
        if not meta:
            return {"ok": False, "stage": "episode_metadata", "resolved": meta_ref}
        matches = await find_matches(meta, MAX_STREAMS)
        diagnostics = []
        # Probe the first two candidates so the debug page reveals whether
        # Dailymotion actually serves playlist/segment bytes to the server.
        for video in matches[:2]:
            try:
                media = await extract_streams(video["id"])
                playback = [await probe_stream(item) for item in media]
            except Exception as exc:
                playback = [{"playable_probe": False,
                             "error": f"{type(exc).__name__}: {str(exc)[:160]}"}]
            diagnostics.append({
                "id": video.get("id"), "title": video.get("title"),
                "duration": video.get("duration"), "score": video.get("_score"),
                "playback": playback
            })
        return {
            "ok": True, "stage": "dailymotion_search_and_playback_probe",
            "resolved": meta_ref, "episode": meta,
            "matches": diagnostics + [
                {"id": v.get("id"), "title": v.get("title"),
                 "duration": v.get("duration"), "score": v.get("_score")}
                for v in matches[2:]
            ]
        }
    except Exception as exc:
        return {"ok": False, "stage": "exception", "error": f"{type(exc).__name__}: {exc}"}




@app.get("/debug/playback/{video_id}")
async def debug_playback(video_id: str):
    """Probe the actual Dailymotion CDN response without exposing signed URLs."""
    try:
        resolved = await extract_streams(video_id)
        checks = []
        for item in resolved:
            check = await probe_stream(item)
            checks.append(check)
        return {
            "ok": bool(checks),
            "video_id": video_id,
            "stream_count": len(checks),
            "checks": checks,
            "hint": "A 403/404 or failed segment probe points to a CDN/token/access issue; a successful probe with Stremio still spinning points to client headers or HLS compatibility."
        }
    except Exception as exc:
        return {"ok": False, "video_id": video_id, "error": f"{type(exc).__name__}: {str(exc)[:180]}"}


def parse_stream_id(media_type, raw_id):
    parts = raw_id.split(":")
    season = episode = None
    base = raw_id
    if media_type == "series" and len(parts) >= 3 and parts[-2].isdigit() and parts[-1].isdigit():
        base = ":".join(parts[:-2])
        season, episode = int(parts[-2]), int(parts[-1])
    if base.startswith("tmdb:"):
        base = base.split(":", 1)[1]
    return base, season, episode


@app.get("/stream/{media_type}/{media_id:path}.json")
async def stream(media_type: str, media_id: str, request: Request):
    if media_type not in ("movie", "series"):
        return JSONResponse({"streams": []})
    base, season, episode = parse_stream_id(media_type, media_id)
    cache_key = f"{media_type}:{media_id}"
    cached = get(cache_key)
    if cached is not None:
        return {"streams": cached}

    try:
        meta_ref = await resolve_external_id(base, media_type)
        if not meta_ref or not meta_ref.get("tmdb_id"):
            return {"streams": []}
        if media_type == "series":
            if season is None or episode is None:
                return {"streams": []}
            meta = await get_series_episode(
                meta_ref["tmdb_id"], season, episode, meta_ref.get("tvmaze_id")
            )
        else:
            meta = await get_movie(meta_ref["tmdb_id"])
        if not meta:
            return {"streams": []}

        matches = await find_matches(meta, MAX_STREAMS)
        streams = []
        for video in matches:
            try:
                resolved_streams = await extract_streams(video["id"])
            except Exception as exc:
                print(f"Dailymotion extraction failed for {video.get('id')}: {type(exc).__name__}")
                continue
            for resolved in resolved_streams:
                label = "MP4" if resolved["format"] == "mp4" else "HLS"
                quality = resolved.get("quality") or ("Adaptive HLS" if resolved["format"] == "hls" else "Unknown quality")
                streams.append({
                    "name": f"Dailymotion {label}",
                    "title": f"{video.get('title', 'Dailymotion video')[:85]} · {quality}",
                    "url": resolved["url"],
                    # Dailymotion CDN may reject or throttle requests that do
                    # not carry the same browser identity/referrer as its player.
                    # Stremio forwards these headers when opening the media URL.
                    "behaviorHints": {
                        "notWebReady": False,
                        "proxyHeaders": {
                            "request": {
                                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36",
                                "Referer": "https://www.dailymotion.com/",
                                "Origin": "https://www.dailymotion.com"
                            }
                        }
                    }
                })
        # Do not cache empty results: temporary upstream failures must be retried.
        # A short TTL avoids returning stale/signed CDN URLs after they expire.
        if streams:
            set_(cache_key, streams, ttl=STREAM_URL_CACHE_TTL)
        return {"streams": streams}
    except Exception as exc:
        print(f"Stream resolver error: {type(exc).__name__}: {exc}")
        return {"streams": []}
