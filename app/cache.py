import time
_cache = {}

def get(key):
    item = _cache.get(key)
    if not item:
        return None
    expires, value = item
    if expires < time.time():
        _cache.pop(key, None)
        return None
    return value

def set_(key, value, ttl=1800):
    _cache[key] = (time.time() + ttl, value)
