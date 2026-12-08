"""限流：每人每分钟 60 次。

默认使用进程内滑动窗口实现（单实例部署即可满足）；配置 COMMISSION_REDIS_URL 后
自动切换为 Redis 实现，多实例部署时共用同一计数。两种实现共享同一接口。
"""
from __future__ import annotations

import threading
import time
from collections import defaultdict, deque
from dataclasses import dataclass


class RateLimitExceeded(Exception):
    def __init__(self, limit: int, retry_after: int) -> None:
        super().__init__(f"试算请求超出限流：每分钟最多 {limit} 次")
        self.limit = limit
        self.retry_after = retry_after


@dataclass
class RateLimitResult:
    limit: int
    remaining: int
    reset_after: int


class InMemoryRateLimiter:
    """进程内滑动窗口限流器。"""

    def __init__(self, limit: int = 60, window_seconds: int = 60) -> None:
        self.limit = limit
        self.window_seconds = window_seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, key: str) -> RateLimitResult:
        now = time.monotonic()
        with self._lock:
            bucket = self._hits[key]
            while bucket and now - bucket[0] >= self.window_seconds:
                bucket.popleft()
            if len(bucket) >= self.limit:
                retry_after = max(1, int(self.window_seconds - (now - bucket[0])) + 1)
                raise RateLimitExceeded(self.limit, retry_after)
            bucket.append(now)
            remaining = max(0, self.limit - len(bucket))
            reset_after = max(1, int(self.window_seconds - (now - bucket[0])) + 1)
            return RateLimitResult(self.limit, remaining, reset_after)

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


class RedisRateLimiter:
    """Redis 滑动窗口实现（多实例部署时使用）。"""

    def __init__(self, redis_url: str, limit: int = 60, window_seconds: int = 60) -> None:
        import redis  # 延迟导入：未配置 Redis 时无需该依赖

        self._client = redis.Redis.from_url(redis_url, decode_responses=True)
        self.limit = limit
        self.window_seconds = window_seconds

    def check(self, key: str) -> RateLimitResult:
        now = time.time()
        bucket_key = f"commission:simulate:rl:{key}"
        pipe = self._client.pipeline()
        pipe.zremrangebyscore(bucket_key, 0, now - self.window_seconds)
        pipe.zcard(bucket_key)
        pipe.zadd(bucket_key, {f"{now}": now})
        pipe.expire(bucket_key, self.window_seconds)
        _, count, _, _ = pipe.execute()
        if int(count) >= self.limit:
            retry_after = max(1, int(self.window_seconds - (now % self.window_seconds)) + 1)
            raise RateLimitExceeded(self.limit, retry_after)
        return RateLimitResult(self.limit, max(0, self.limit - int(count) - 1), self.window_seconds)


def build_limiter(settings):
    """按部署模式构建限流器。

    多实例部署（COMMISSION_DEPLOYMENT_MODE=multi）必须走 Redis：各实例的进程内窗口
    互不可见，N 个实例等于把「每分钟 60 次」放大成 N x 60，构成可被利用的绕过。
    因此多实例下 Redis 不可用一律抛错拒绝启动，绝不静默退回进程内实现。
    单实例部署才允许进程内窗口；配置了 Redis 时仍优先用 Redis。
    """
    from .config import DEPLOY_MULTI, ConfigError

    limit = settings.rate_limit_per_minute
    window = settings.rate_limit_window_seconds

    if settings.redis_url:
        try:
            return RedisRateLimiter(settings.redis_url, limit, window)
        except Exception as exc:
            if settings.deployment_mode == DEPLOY_MULTI:
                raise ConfigError(
                    "多实例部署要求 Redis 限流后端可用，但连接 COMMISSION_REDIS_URL "
                    f"失败：{exc}"
                ) from exc
            print(f"[warn] Redis 限流后端不可用，单实例模式退回进程内窗口：{exc}")

    if settings.deployment_mode == DEPLOY_MULTI:
        raise ConfigError(
            "多实例部署必须配置 COMMISSION_REDIS_URL：进程内限流每实例各记一份，"
            "实际阈值被放大到 实例数 x 每分钟上限。"
        )

    return InMemoryRateLimiter(limit, window)