"""Only fixed event names, route templates and non-secret counters enter logs."""

import hashlib
import logging
import os
import secrets
import time
from contextvars import ContextVar

import redis
from fastapi.responses import JSONResponse

trace = ContextVar("trace", default="-")
log = logging.getLogger("wallet")
level = os.getenv("WALLET_LOG_LEVEL", "INFO").upper()
log.setLevel(level if level in {"DEBUG", "INFO", "WARNING", "ERROR"} else "INFO")
if not log.handlers:
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log.addHandler(handler)


def event(name, *, rid=None, count=None, error=None, level=logging.INFO):
    tag = hashlib.sha256(rid.encode()).hexdigest()[:16] if rid else "-"
    log.log(
        level,
        "trace=%s event=%s flow=%s count=%s error=%s",
        trace.get(),
        name,
        tag,
        count if count is not None else "-",
        type(error).__name__ if error else "-",
    )


def install(api, role):
    log.info("service=%s event=start level=%s", role, logging.getLevelName(log.level))

    @api.middleware("http")
    async def observe(request, call_next):
        # Only accept the relay's generated ID on the internal mTLS listener.
        value = request.headers.get("x-wallet-trace", "") if role == "device" else ""
        token = trace.set(
            value
            if len(value) == 16 and all(c in "0123456789abcdef" for c in value)
            else secrets.token_hex(8)
        )
        start = time.monotonic()
        status = 500
        try:
            event("request.start", level=logging.DEBUG)
            response = await call_next(request)
            status = response.status_code
            return response
        except Exception as exc:
            # Never let exception messages or validation inputs reach access logs.
            safe = RuntimeError(type(exc).__name__)
            log.error(
                "trace=%s event=request.failed",
                trace.get(),
                exc_info=(RuntimeError, safe, None),
            )
            return JSONResponse(
                {"code": "unavailable"},
                status_code=500,
                headers={"Cache-Control": "no-store"},
            )
        finally:
            route = getattr(request.scope.get("route"), "path", None)
            if not route:
                route = next(
                    (r.path for r in api.routes if r.path == request.scope["path"]),
                    "unknown",
                )
            method = request.method if request.method in {"GET", "POST"} else "other"
            log.log(
                logging.ERROR
                if status >= 500
                else logging.WARNING
                if status >= 400
                else logging.INFO,
                "service=%s trace=%s method=%s route=%s status=%d elapsed_ms=%.1f",
                role,
                trace.get(),
                method,
                route,
                status,
                (time.monotonic() - start) * 1000,
            )
            trace.reset(token)


class Redis(redis.Redis):
    """Measure calls without inspecting key names, scripts or payloads."""

    def execute_command(self, *args, **kwargs):
        start = time.monotonic()
        op = (
            args[0]
            if args
            and args[0]
            in {
                "GET",
                "SET",
                "EVAL",
                "DEL",
                "INCRBY",
                "EXPIRE",
                "LINDEX",
                "BRPOPLPUSH",
                "LRANGE",
                "LPUSH",
                "TTL",
                "SCAN",
                "HGETALL",
            }
            else "OTHER"
        )
        try:
            return super().execute_command(*args, **kwargs)
        except redis.RedisError as exc:
            event("redis.failed", error=exc, level=logging.ERROR)
            raise
        finally:
            log.debug(
                "trace=%s redis=%s elapsed_ms=%.1f",
                trace.get(),
                op,
                (time.monotonic() - start) * 1000,
            )
