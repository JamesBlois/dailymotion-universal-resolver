# Dailymotion Universal Resolver (MVP)

A Stremio stream-only addon. It has no catalogs and no metadata resource.
It receives a Stremio movie/series stream request, resolves IMDb/TVDB IDs
through TMDB, searches public Dailymotion video metadata, ranks candidates,
and attempts to resolve a public HLS URL.

## Important MVP limitations

- This is an initial scaffold, not a verified production extractor.
- Dailymotion search endpoint access, fields, quotas and availability can vary.
- The player metadata endpoint is not a stable public playback API. It can change,
  reject hosting IPs, apply geo/age/embed restrictions, or require updated headers.
- Search matching is heuristic. Never assume every returned match is the correct
  full movie/episode; review results and tune scoring before production use.
- The `TVDB_API_KEY` variable is reserved. TVDB v4 authentication is not yet
  implemented; TVDB IDs are resolved through TMDB's `/find` mapping.
- IMDb itself is not queried for full metadata; TMDB maps IMDb IDs and supplies
  titles, years and episode metadata.
- This addon does not implement P2P. Dailymotion streams are HTTP/HLS.
- Only resolve and play content you are authorized to access. Respect Dailymotion
  terms, copyright, geo restrictions and content availability.

## Local run

1. Create a TMDB API key.
2. Copy `.env.example` to `.env` and set `TMDB_API_KEY`.
3. Install and run:

   ```bash
   python -m venv .venv
   # Windows: .venv\\Scripts\\activate
   # macOS/Linux: source .venv/bin/activate
   pip install -r requirements.txt
   uvicorn app.main:app --host 0.0.0.0 --port 5000
   ```

4. Open `http://127.0.0.1:5000/manifest.json`.

## Deploy on Render

1. Push this folder to a GitHub repository.
2. In Render choose **New > Web Service**, connect the repository,
   select Docker runtime.
3. Add environment variable `TMDB_API_KEY`.
4. Deploy.
5. Install `https://YOUR-SERVICE.onrender.com/manifest.json` in Stremio.

## Stremio request examples

Movie:
`/stream/movie/tt0903747.json`

Series:
`/stream/series/tt0903747:1:3.json`

The series route expects the base series ID plus `:season:episode`.
The addon advertises `tt`, `tmdb:` and `tvdb:` prefixes, but ID mapping depends
on TMDB having the corresponding external-ID relationship.

## Debugging

- `/health` confirms the process is alive.
- `/manifest.json` confirms the addon manifest.
- Render logs print resolver exception class and message.
- An empty `streams` array can mean missing TMDB key, unsupported ID mapping,
  no sufficiently-scored Dailymotion result, or extraction restrictions.
