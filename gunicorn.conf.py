"""
Gunicorn settings, loaded automatically from the project root.

Why threaded workers: production runs one small instance. With the default
"sync" worker each process handles exactly one request at a time, so a single
slow client (for example a phone on mobile data downloading the 78 MB landing
video) blocks every other request until it finishes. Render's proxy then
answers 502 Bad Gateway to everyone else, including people signing up
(6 x 502 on 2026-12-06 08:30-08:35 UTC while the video streamed).

"gthread" gives each process a pool of threads: a slow download occupies one
thread and the others keep serving pages. Command-line flags (such as
--workers=$WEB_CONCURRENCY in the Render start command) still take precedence.
"""
import os


def _int_env(name: str, default: int, minimum: int = 1) -> int:
    try:
        return max(minimum, int(os.environ.get(name, "") or default))
    except ValueError:
        return default


worker_class = "gthread"
workers = _int_env("WEB_CONCURRENCY", 2)
# Each thread may hold one database connection (CONN_MAX_AGE), so keep
# workers x threads well under the Postgres connection limit.
threads = _int_env("GUNICORN_THREADS", 8, minimum=2)
timeout = _int_env("GUNICORN_TIMEOUT", 120)
graceful_timeout = 30
keepalive = 5
