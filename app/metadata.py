import httpx
from .config import TMDB_API_KEY, TVDB_API_KEY

TMDB = "https://api.themoviedb.org/3"

async def tmdb_get(path, params=None):
    if not TMDB_API_KEY:
        return None
    p = dict(params or {})
    p["api_key"] = TMDB_API_KEY
    async with httpx.AsyncClient(timeout=15) as client:
        r = await client.get(TMDB + path, params=p)
        r.raise_for_status()
        return r.json()

async def resolve_external_id(external_id):
    """Resolve IMDb or TVDB ID through TMDB's /find endpoint."""
    if not TMDB_API_KEY:
        return None
    source = "imdb_id" if external_id.startswith("tt") else "tvdb_id"
    data = await tmdb_get(f"/find/{external_id}", {"external_source": source})
    if not data:
        return None
    for kind in ("movie_results", "tv_results", "tv_episode_results"):
        if data.get(kind):
            obj = data[kind][0]
            return {"kind": "movie" if kind == "movie_results" else "series",
                    "tmdb_id": obj.get("id"),
                    "title": obj.get("title") or obj.get("name"),
                    "original_title": obj.get("original_title") or obj.get("original_name"),
                    "year": (obj.get("release_date") or obj.get("first_air_date") or "")[:4],
                    "overview": obj.get("overview", "")}
    return None

async def get_series_episode(tmdb_id, season, episode):
    data = await tmdb_get(f"/tv/{tmdb_id}/season/{season}/episode/{episode}")
    if not data:
        return None
    show = await tmdb_get(f"/tv/{tmdb_id}")
    return {
        "kind": "series", "title": (show or {}).get("name", ""),
        "original_title": (show or {}).get("original_name", ""),
        "episode_title": data.get("name", ""),
        "season": season, "episode": episode,
        "overview": data.get("overview", ""),
        "year": (data.get("air_date") or "")[:4],
        "duration": (data.get("runtime") or (show or {}).get("episode_run_time") or [None])[0]
    }

async def get_movie(tmdb_id):
    data = await tmdb_get(f"/movie/{tmdb_id}")
    if not data:
        return None
    return {
        "kind": "movie", "title": data.get("title", ""),
        "original_title": data.get("original_title", ""),
        "year": (data.get("release_date") or "")[:4],
        "overview": data.get("overview", ""),
        "duration": data.get("runtime")
    }

async def resolve_tvdb_with_api(tvdb_id):
    # TVDB v4 requires a user-supplied API key and login/token flow.
    # TMDB /find is preferred for this MVP; this function reserves the adapter.
    return await resolve_external_id(str(tvdb_id))
