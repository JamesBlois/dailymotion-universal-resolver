import re
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from .config import APP_NAME, MAX_STREAMS
from .metadata import resolve_external_id, get_series_episode, get_movie
from .dailymotion import find_matches, extract_hls
from .cache import get, set_

app = FastAPI(title=APP_NAME)

# Allow Stremio Web and other Stremio clients to fetch the addon manifest/streams.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

MANIFEST = {
    "id": "com.dailymotion.universal.resolver",
    "version": "0.1.0",
    "name": "Dailymotion Universal Resolver",
    "description": "Finds matching public Dailymotion videos for Stremio movie and series requests.",
    "resources": ["stream"],
    "types": ["movie", "series"],
    "idPrefixes": ["tt", "tvdb:", "tmdb:"],
    "behaviorHints": {"configurable": True, "configurationRequired": False}
}

@app.get("/")
async def root():
    return {"name": APP_NAME, "status": "ok", "manifest": "/manifest.json"}

@app.get("/health")
async def health():
    return {"ok": True}

@app.get("/manifest.json")
async def manifest():
    return MANIFEST

def parse_stream_id(media_type, raw_id):
    parts = raw_id.split(":")
    season = episode = None
    base = raw_id
    if media_type == "series" and len(parts) >= 3 and parts[-2].isdigit() and parts[-1].isdigit():
        base = ":".join(parts[:-2])
        season, episode = int(parts[-2]), int(parts[-1])
    if base.startswith("tmdb:"):
        base = base.split(":", 1)[1]
    if base.startswith("tvdb:"):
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
        meta = await resolve_external_id(base)
        if not meta:
            return {"streams": []}
        if media_type == "series":
            if season is None or episode is None:
                return {"streams": []}
            meta = await get_series_episode(meta["tmdb_id"], season, episode)
        else:
            meta = await get_movie(meta["tmdb_id"])
        if not meta:
            return {"streams": []}

        matches = await find_matches(meta, MAX_STREAMS)
        streams = []
        for index, video in enumerate(matches, 1):
            try:
                hls = await extract_hls(video["id"])
            except Exception:
                hls = None
            if not hls:
                continue
            streams.append({
                "name": "Dailymotion",
                "title": f"HLS | Match {index} | {video.get('title','')[:90]}",
                "url": hls,
                "behaviorHints": {"notWebReady": False}
            })
        set_(cache_key, streams)
        return {"streams": streams}
    except Exception as exc:
        print(f"stream resolver error: {type(exc).__name__}: {exc}")
        return {"streams": []}
