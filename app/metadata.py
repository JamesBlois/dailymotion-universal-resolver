import re
import httpx
from .config import TMDB_API_KEY

TMDB = "https://api.themoviedb.org/3"
TVMAZE = "https://api.tvmaze.com"
TIMEOUT = httpx.Timeout(15.0, connect=8.0)


async def _get_json(url, params=None):
    async with httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=True) as client:
        response = await client.get(url, params=params)
        if response.status_code == 404:
            return None
        response.raise_for_status()
        return response.json()


async def tmdb_get(path, params=None):
    if not TMDB_API_KEY:
        return None
    query = dict(params or {})
    query["api_key"] = TMDB_API_KEY
    return await _get_json(f"{TMDB}{path}", query)


def _normalise_tmdb_id(value):
    value = str(value or "").strip()
    if value.startswith("tmdb:"):
        value = value.split(":", 1)[1]
    return value if value.isdigit() else None


def _plain(value):
    return re.sub(r"[^a-z0-9]+", " ", (value or "").lower()).strip()


async def _tvmaze_show_from_imdb(imdb_id):
    try:
        return await _get_json(f"{TVMAZE}/lookup/shows", {"imdb": imdb_id})
    except (httpx.HTTPError, ValueError):
        return None


async def _tmdb_search_show(name, year=None):
    if not TMDB_API_KEY or not name:
        return None
    params = {"query": name, "include_adult": "false"}
    if year and str(year).isdigit():
        params["first_air_date_year"] = str(year)[:4]
    data = await tmdb_get("/search/tv", params)
    results = (data or {}).get("results") or []
    if not results:
        return None
    wanted = _plain(name)
    # Prefer exact/original title matches, then the most popular result.
    results.sort(key=lambda item: (
        0 if _plain(item.get("name")) == wanted or _plain(item.get("original_name")) == wanted else 1,
        -float(item.get("popularity") or 0)
    ))
    return results[0]


async def resolve_external_id(external_id, media_type=None):
    """Resolve IMDb, TVDB, or direct TMDB IDs to a TMDB movie/series."""
    raw = str(external_id or "").strip()
    is_tvdb = raw.startswith("tvdb:")
    if is_tvdb:
        raw = raw.split(":", 1)[1]
    direct = None if is_tvdb else _normalise_tmdb_id(raw)
    if direct:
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
    # IMDb is the canonical incoming identity. Resolve the same IMDb ID via
    # TVMaze as an episode-order/name cross-check, even when TMDB also matches.
    imdb_show = None
    if media_type != "movie" and raw.startswith("tt"):
        imdb_show = await _tvmaze_show_from_imdb(raw)

    source = "imdb_id" if raw.startswith("tt") else "tvdb_id"
    data = await tmdb_get(f"/find/{raw}", {"external_source": source})
    if data:
        if media_type == "movie":
            choices = [("movie", data.get("movie_results") or [])]
        else:
            choices = [("series", data.get("tv_results") or [])]
            episodes = data.get("tv_episode_results") or []
            if episodes:
                show_id = episodes[0].get("show_id")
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
                    "overview": obj.get("overview", ""),
                    **({"tvmaze_id": imdb_show.get("id")} if kind == "series" and imdb_show else {})
                }

    # Fallback: TMDB's /find index is incomplete for some older/documentary
    # series. TVMaze can resolve an IMDb show ID, then TMDB search supplies
    # the canonical ID used for episode metadata.
    if media_type != "movie" and raw.startswith("tt"):
        show = imdb_show
        if show:
            tmdb_show = await _tmdb_search_show(show.get("name"), (show.get("premiered") or "")[:4])
            if tmdb_show:
                return {
                    "kind": "series", "tmdb_id": tmdb_show.get("id"),
                    "title": tmdb_show.get("name") or show.get("name", ""),
                    "original_title": tmdb_show.get("original_name") or show.get("name", ""),
                    "year": (tmdb_show.get("first_air_date") or show.get("premiered") or "")[:4],
                    "overview": tmdb_show.get("overview") or show.get("summary") or "",
                    "tvmaze_id": show.get("id")
                }
    return None


async def _tvmaze_episode(show_id, season, episode):
    try:
        episodes = await _get_json(f"{TVMAZE}/shows/{show_id}/episodes")
        for item in episodes or []:
            if item.get("season") == int(season) and item.get("number") == int(episode):
                return item
    except (httpx.HTTPError, ValueError, TypeError):
        pass
    return None


async def get_series_episode(tmdb_id, season, episode, tvmaze_id=None):
    """
    Resolve episode search metadata using IMDb series identity first:
    TVMaze is the IMDb-linked episode index when available; TMDB is fallback.
    The incoming season/episode values are the IMDb/Stremio episode coordinates.
    """
    tvmaze_ep = await _tvmaze_episode(tvmaze_id, season, episode) if tvmaze_id else None
    data = await tmdb_get(f"/tv/{tmdb_id}/season/{season}/episode/{episode}") if tmdb_id else None
    show = await tmdb_get(f"/tv/{tmdb_id}") if tmdb_id else {}
    show = show or {}

    if not data and not tvmaze_ep:
        return None

    # Prefer TVMaze's IMDb-linked show/episode naming to avoid relying solely
    # on TMDB season ordering for older and documentary series.
    tvmaze_name = (tvmaze_ep or {}).get("name") or ""
    tmdb_name = (data or {}).get("name") or ""
    runtimes = show.get("episode_run_time") or []
    return {
        "kind": "series",
        "tmdb_id": tmdb_id,
        "title": (show.get("name") or (tvmaze_ep or {}).get("show", {}).get("name") or ""),
        "original_title": (show.get("original_name") or show.get("name") or
                           (tvmaze_ep or {}).get("show", {}).get("name") or ""),
        "episode_title": tvmaze_name or tmdb_name,
        "season": int(season),
        "episode": int(episode),
        "overview": ((tvmaze_ep or {}).get("summary") or (data or {}).get("overview") or ""),
        "year": (((tvmaze_ep or {}).get("airdate") or (data or {}).get("air_date") or "")[:4]),
        "duration": ((tvmaze_ep or {}).get("runtime") or (data or {}).get("runtime") or
                     (runtimes[0] if runtimes else None))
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
    return await resolve_external_id(f"tvdb:{tvdb_id}", "series")
