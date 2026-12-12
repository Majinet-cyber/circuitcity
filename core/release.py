"""Emajinet's release identity: one version and one build per running process.

- The version and release notes come from the tracked record ``releases.json``
  (first entry = running release). Prepare a release with
  ``python manage.py release patch|minor|major`` (docs/RELEASES.md).
- The build is the deployed commit (``RENDER_GIT_COMMIT`` on Render, then
  ``GIT_SHA`` / ``GIT_COMMIT``, then ``git rev-parse``), shortened to 7
  characters. Without git it is a hash of the record, never a timestamp, so
  every process serving the same code reports the same build.
- Both are read once when the process starts. An open page keeps the pair it
  was rendered with; only a new deploy (new process) changes them.

This module has no Django imports so ``cc/settings.py`` can use it.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
RECORD = BASE_DIR / "releases.json"
SEMVER = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")
MAX_NOTES = 3
FALLBACK_VERSION = "1.1.0"  # last version deployed before the release record existed


@dataclass(frozen=True)
class Release:
    version: str
    date: str = ""
    notes: tuple[str, ...] = field(default_factory=tuple)


def parse_version(v: str) -> tuple[int, int, int]:
    m = SEMVER.match((v or "").strip())
    if not m:
        raise ValueError(f"not a version number (X.Y.Z): {v!r}")
    return tuple(int(x) for x in m.groups())  # type: ignore[return-value]


def record_path() -> Path:
    # Tests and the two-build demo point this at a copy; production uses the tracked file.
    return Path(os.environ.get("EMAJINET_RELEASE_FILE") or RECORD)


def read_record(path: Path | None = None) -> dict:
    path = path or record_path()
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict) or not isinstance(data.get("releases"), list) or not data["releases"]:
        raise ValueError(f"{path}: needs a non-empty 'releases' list")
    return data


def releases(path: Path | None = None) -> list[Release]:
    out = []
    for r in read_record(path)["releases"]:
        notes = tuple(str(n).strip() for n in (r.get("notes") or []) if str(n).strip())[:MAX_NOTES]
        out.append(Release(str(r["version"]).strip(), str(r.get("date") or "").strip(), notes))
    return out


def validate(rels: list[Release]) -> list[str]:
    """Problems with a release list (empty = fine). Newest first, strictly decreasing."""
    problems = []
    seen = set()
    prev = None
    for r in rels:
        try:
            v = parse_version(r.version)
        except ValueError as exc:
            problems.append(str(exc))
            continue
        if r.version in seen:
            problems.append(f"{r.version} is listed twice")
        seen.add(r.version)
        if prev is not None and v >= prev:
            problems.append(f"{r.version} must be lower than the release above it")
        prev = v
        if r.date and not re.match(r"^\d{4}-\d{2}-\d{2}$", r.date):
            problems.append(f"{r.version}: date must be YYYY-MM-DD")
    return problems


@lru_cache(maxsize=1)
def current() -> Release:
    try:
        rels = releases()
        if not validate(rels):
            return rels[0]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return Release(FALLBACK_VERSION)


def version() -> str:
    return current().version


def _git_head() -> str:
    try:
        out = subprocess.run(["git", "rev-parse", "--short=7", "HEAD"], capture_output=True, text=True,
                             timeout=2, cwd=str(BASE_DIR))
        if out.returncode == 0:
            return out.stdout.strip()
    except Exception:
        pass
    return ""


@lru_cache(maxsize=1)
def build_id() -> str:
    for key in ("RENDER_GIT_COMMIT", "GIT_SHA", "GIT_COMMIT"):
        value = os.environ.get(key, "").strip()
        if value:
            return value[:7]
    head = _git_head()
    if head:
        return head
    try:
        digest = hashlib.sha1(record_path().read_bytes()).hexdigest()[:7]
    except OSError:
        digest = hashlib.sha1(version().encode()).hexdigest()[:7]
    return f"dev{digest}"[:10]


def env_override_problem() -> str:
    """A stale APP_VERSION environment variable that disagrees with the record."""
    env = os.environ.get("APP_VERSION", "").strip()
    if env and env != version():
        return (f"APP_VERSION={env} is set in the environment but the release record says {version()}. "
                "The record wins; remove the variable.")
    return ""


def public_payload() -> dict:
    """What /api/version/ may say about the release: nothing tenant- or secret-related."""
    r = current()
    return {"version": r.version, "build": build_id(), "release_date": r.date, "notes": list(r.notes)}
