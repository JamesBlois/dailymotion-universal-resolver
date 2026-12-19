import httpx
from .config import TMDB_API_KEY

TMDB = "https://api.themoviedb.org/3"
TIMEOUT = httpx.Timeout(15.0, connect=8.0)


async def tmdb_get(path, params=None):
    if not TMDB_API_KEY:
        return None
    query = dict(params or {})
    query["api_key"] = TMDB_API_KEY
    async with httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=True) as client:
        response = await client.get(f"{TMDB}{path}", params=query)
        if response.status_code == 404:
            return None
        response.raise_for_status()
        return response.json()


def _normalise_tmdb_id(value):
    value = str(value or "").strip()
    if value.startswith("tmdb:"):
        value = value.split(":", 1)[1]
    return value if value.isdigit() else None


async def resolve_external_id(external_id, media_type=None):
    """Resolve IMDb, TVDB, or direct TMDB IDs to a TMDB movie/series."""
    raw = str(external_id or "").strip()
    is_tvdb = raw.startswith("tvdb:")
    if is_tvdb:
        raw = raw.split(":", 1)[1]
    direct = None if is_tvdb else _normalise_tmdb_id(raw)
    if direct:
        # The caller's Stremio type disambiguates numeric TMDB IDs.
        kind = "movie" if media_type == "movie" else "series"
        data = await tmdb_get(f"/{kind}/{direct}")
        if data:
            return {
                "kind": kind, "tmdb_id": data.get("id"),
                "title": data.get("title") or data.get("name", ""),
                "original_title": data.get("original_title") or data.get("original_name", ""),
                "year": (data.get("release_date") or data.get("first_air_date") or "")[:4],
                "overview": data.get("overview", "")
            }
        return None

    if not TMDB_API_KEY or not raw:
        return None
    if raw.startswith("tt"):
        source = "imdb_id"
    else:
        source = "tvdb_id"
    data = await tmdb_get(f"/find/{raw}", {"external_source": source})
    if not data:
        return None

    if media_type == "movie":
        choices = [("movie", data.get("movie_results") or [])]
    else:
        choices = [("series", data.get("tv_results") or [])]
        # An IMDb/TVDB episode ID may map to an episode rather than a show.
        episodes = data.get("tv_episode_results") or []
        if episodes:
            episode = episodes[0]
            show_id = episode.get("show_id")
            if show_id:
                show = await tmdb_get(f"/tv/{show_id}")
                if show:
                    return {
                        "kind": "series", "tmdb_id": show_id,
                        "title": show.get("name", ""),
                        "original_title": show.get("original_name", ""),
                        "year": (show.get("first_air_date") or "")[:4],
                        "overview": show.get("overview", "")
                    }

    for kind, results in choices:
        if results:
            obj = results[0]
            return {
                "kind": kind, "tmdb_id": obj.get("id"),
                "title": obj.get("title") or obj.get("name", ""),
                "original_title": obj.get("original_title") or obj.get("original_name", ""),
                "year": (obj.get("release_date") or obj.get("first_air_date") or "")[:4],
                "overview": obj.get("overview", "")
            }
    return None


async def get_series_episode(tmdb_id, season, episode):
    data = await tmdb_get(f"/tv/{tmdb_id}/season/{season}/episode/{episode}")
    if not data:
        return None
    show = await tmdb_get(f"/tv/{tmdb_id}") or {}
    runtimes = show.get("episode_run_time") or []
    return {
        "kind": "series", "tmdb_id": tmdb_id,
        "title": show.get("name", ""),
        "original_title": show.get("original_name", ""),
        "episode_title": data.get("name", ""),
        "season": int(season), "episode": int(episode),
        "overview": data.get("overview", ""),
        "year": (data.get("air_date") or "")[:4],
        "duration": data.get("runtime") or (runtimes[0] if runtimes else None)
    }


async def get_movie(tmdb_id):
    data = await tmdb_get(f"/movie/{tmdb_id}")
    if not data:
        return None
    return {
        "kind": "movie", "tmdb_id": tmdb_id,
        "title": data.get("title", ""),
        "original_title": data.get("original_title", ""),
        "year": (data.get("release_date") or "")[:4],
        "overview": data.get("overview", ""),
        "duration": data.get("runtime")
    }


async def resolve_tvdb_with_api(tvdb_id):
    # TVDB IDs are mapped through TMDB's external-ID index.
    return await resolve_external_id(str(tvdb_id), "series")
