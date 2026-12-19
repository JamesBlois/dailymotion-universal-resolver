import os

APP_NAME = "Dailymotion Universal Resolver"
BASE_URL = os.getenv("BASE_URL", "").rstrip("/")
TMDB_API_KEY = os.getenv("TMDB_API_KEY", "")
TVDB_API_KEY = os.getenv("TVDB_API_KEY", "")
DM_API_KEY = os.getenv("DM_API_KEY", "")
CACHE_TTL = int(os.getenv("CACHE_TTL", "1800"))
SEARCH_LIMIT = int(os.getenv("SEARCH_LIMIT", "20"))
MAX_STREAMS = int(os.getenv("MAX_STREAMS", "5"))
