from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from .config import APP_NAME, MAX_STREAMS, TMDB_API_KEY
from .metadata import resolve_external_id, get_series_episode, get_movie
from .dailymotion import find_matches, extract_hls
from .cache import get, set_

app = FastAPI(title=APP_NAME)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["GET", "HEAD", "OPTIONS"],
    allow_headers=["*"],
)

MANIFEST = {
    "id": "com.dailymotion.universal.resolver",
    "version": "0.2.0",
    "name": "Dailymotion Universal Resolver",
    "description": "Searches public Dailymotion videos for movie and episode streams.",
    "resources": ["stream"],
    "types": ["movie", "series"],
    "idPrefixes": ["tt", "tvdb:", "tmdb:"],
    "behaviorHints": {"configurable": False, "configurationRequired": False}
}


@app.get("/")
async def root():
    return {"name": APP_NAME, "status": "ok", "manifest": "/manifest.json"}


@app.get("/health")
async def health():
    return {"ok": True, "tmdb_configured": bool(TMDB_API_KEY)}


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
    if base.startswith(("tmdb:", "tvdb:")):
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
            meta = await get_series_episode(meta_ref["tmdb_id"], season, episode)
        else:
            meta = await get_movie(meta_ref["tmdb_id"])
        if not meta:
            return {"streams": []}

        matches = await find_matches(meta, MAX_STREAMS)
        streams = []
        for video in matches:
            try:
                hls = await extract_hls(video["id"])
            except Exception as exc:
                print(f"Dailymotion extraction failed for {video.get('id')}: {type(exc).__name__}")
                continue
            if not hls:
                continue
            streams.append({
                "name": "Dailymotion",
                "title": f"{video.get('title', 'Dailymotion video')[:100]}",
                "url": hls,
                "behaviorHints": {"notWebReady": False}
            })
        set_(cache_key, streams)
        return {"streams": streams}
    except Exception as exc:
        print(f"Stream resolver error: {type(exc).__name__}: {exc}")
        return {"streams": []}
