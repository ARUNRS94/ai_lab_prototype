"""Session Store: conversation history + shared state between agents.

Uses Redis when REDIS_URL is set (the production choice), otherwise an in-memory
store with the same interface so the demo runs anywhere.
"""
from __future__ import annotations

import json
import threading
import time


class MemorySessionStore:
    backend = "memory"

    def __init__(self):
        self._history: dict[str, list[dict]] = {}
        self._state: dict[str, dict[str, str]] = {}
        self._lock = threading.Lock()

    def append(self, session_id: str, role: str, content: str, **meta) -> None:
        with self._lock:
            self._history.setdefault(session_id, []).append(
                {"role": role, "content": content, "ts": time.time(), **meta})

    def history(self, session_id: str, last: int = 20) -> list[dict]:
        with self._lock:
            return list(self._history.get(session_id, []))[-last:]

    def put_state(self, session_id: str, key: str, value: dict) -> None:
        with self._lock:
            self._state.setdefault(session_id, {})[key] = json.dumps(value, default=str)

    def get_state(self, session_id: str, key: str) -> dict | None:
        with self._lock:
            raw = self._state.get(session_id, {}).get(key)
        return json.loads(raw) if raw else None

    def ping(self) -> bool:
        return True


class RedisSessionStore:
    backend = "redis"

    def __init__(self, url: str, ttl_seconds: int = 86400):
        import redis  # imported only when configured
        self.r = redis.Redis.from_url(url, decode_responses=True)
        self.ttl = ttl_seconds

    def append(self, session_id: str, role: str, content: str, **meta) -> None:
        key = f"ailab:hist:{session_id}"
        self.r.rpush(key, json.dumps({"role": role, "content": content, "ts": time.time(), **meta}, default=str))
        self.r.expire(key, self.ttl)

    def history(self, session_id: str, last: int = 20) -> list[dict]:
        return [json.loads(x) for x in self.r.lrange(f"ailab:hist:{session_id}", -last, -1)]

    def put_state(self, session_id: str, key: str, value: dict) -> None:
        h = f"ailab:state:{session_id}"
        self.r.hset(h, key, json.dumps(value, default=str))
        self.r.expire(h, self.ttl)

    def get_state(self, session_id: str, key: str) -> dict | None:
        raw = self.r.hget(f"ailab:state:{session_id}", key)
        return json.loads(raw) if raw else None

    def ping(self) -> bool:
        return bool(self.r.ping())


def make_session_store(redis_url: str | None):
    if redis_url:
        store = RedisSessionStore(redis_url)
        store.ping()  # fail fast if Redis is configured but unreachable
        return store
    return MemorySessionStore()
