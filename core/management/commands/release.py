"""Prepare and check Emajinet releases.

    python manage.py release patch --note "Fixed receipt totals for laybys"
    python manage.py release minor --note "..." --note "..."      # new features
    python manage.py release major --note "..."                   # breaking changes
    python manage.py release check                                # before deploying
    python manage.py release show

`patch` is for fixes, `minor` for new features, `major` for breaking changes.
It writes the new version, today's date and up to three short notes to the
top of releases.json. Nothing else needs editing: templates, the version
endpoint and the update notice all read the record. See docs/RELEASES.md.
"""
from __future__ import annotations

import datetime
import json
import subprocess

from django.core.management.base import BaseCommand, CommandError

from core import release as R

# Paths that don't change what users run; a change only here needs no version bump.
NON_RUNTIME_PREFIXES = ("docs/", "tests/", "cypress/", "screenshots/", ".github/", "scripts/")
NON_RUNTIME_SUFFIXES = (".md",)


def bump(version: str, part: str) -> str:
    major, minor, patch = R.parse_version(version)
    if part == "major":
        return f"{major + 1}.0.0"
    if part == "minor":
        return f"{major}.{minor + 1}.0"
    return f"{major}.{minor}.{patch + 1}"


def _git(*args: str) -> str:
    out = subprocess.run(["git", *args], capture_output=True, text=True, timeout=10, cwd=str(R.BASE_DIR))
    if out.returncode != 0:
        raise RuntimeError(out.stderr.strip() or "git failed")
    return out.stdout.strip()


def unreleased_runtime_changes() -> list[str] | None:
    """Runtime files changed since the commit that last changed the release record.

    None when git isn't available. Uncommitted record edits count as a bump.
    """
    try:
        if _git("status", "--porcelain", "--", "releases.json"):
            return []
        last = _git("log", "-1", "--format=%H", "--", "releases.json")
        if not last:
            return None
        names = _git("diff", "--name-only", f"{last}..HEAD").splitlines()
    except Exception:
        return None
    return [n for n in names if n and not n.startswith(NON_RUNTIME_PREFIXES) and not n.endswith(NON_RUNTIME_SUFFIXES)]


class Command(BaseCommand):
    help = "Prepare a patch/minor/major release in releases.json, or check the record before deploying."

    def add_arguments(self, parser):
        parser.add_argument("action", choices=["patch", "minor", "major", "check", "show"])
        parser.add_argument("--note", action="append", default=[],
                            help=f"A short user-facing change (up to {R.MAX_NOTES}). Repeat for more.")
        parser.add_argument("--date", default="", help="Release date YYYY-MM-DD (default today).")
        parser.add_argument("--dry-run", action="store_true", help="Show what would be written.")

    def handle(self, *args, action, note, date, dry_run, **opts):
        path = R.record_path()
        try:
            data = R.read_record(path)
            rels = R.releases(path)
        except (OSError, ValueError) as exc:
            raise CommandError(f"Cannot read {path}: {exc}")

        if action == "show":
            for r in rels:
                self.stdout.write(f"v{r.version}  {r.date or '(date not recorded)'}")
                for n in r.notes:
                    self.stdout.write(f"   - {n}")
            return

        if action == "check":
            return self._check(rels)

        problems = R.validate(rels)
        if problems:
            raise CommandError("Fix releases.json first: " + "; ".join(problems))
        notes = [n.strip() for n in note if n.strip()]
        if not notes:
            raise CommandError("Add at least one --note describing the change for users.")
        if len(notes) > R.MAX_NOTES:
            raise CommandError(f"At most {R.MAX_NOTES} notes; keep them short and useful.")
        if any(len(n) > 120 for n in notes):
            raise CommandError("Keep each note under 120 characters.")
        date = date or datetime.date.today().isoformat()
        try:
            datetime.date.fromisoformat(date)
        except ValueError:
            raise CommandError("--date must be YYYY-MM-DD")

        new = bump(rels[0].version, action)
        if any(r.version == new for r in rels):
            raise CommandError(f"v{new} is already in the release history.")
        entry = {"version": new, "date": date, "notes": notes}
        if dry_run:
            self.stdout.write(json.dumps(entry, indent=2))
            return
        data["releases"].insert(0, entry)
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
        self.stdout.write(self.style.SUCCESS(f"Prepared Emajinet v{new} ({action}) in {path.name}."))
        self.stdout.write("Next: commit releases.json with the change, push for review, deploy with the owner's go-ahead,")
        self.stdout.write(f"then confirm https://www.emajinet.africa/api/version/ reports \"version\": \"{new}\". See docs/RELEASES.md.")

    def _check(self, rels):
        errors = R.validate(rels)
        warnings = []
        env = R.env_override_problem()
        if env:
            warnings.append(env)
        changed = unreleased_runtime_changes()
        if changed:
            warnings.append(f"Code changed since v{rels[0].version} without a version bump ({len(changed)} files, "
                            f"e.g. {', '.join(changed[:3])}). Users will see 'A new version of Emajinet is available.' without "
                            "a number. Run: python manage.py release patch --note \"...\"")
        elif changed is None:
            warnings.append("Could not compare with git; numbering not checked.")
        self.stdout.write(f"Release record: v{rels[0].version} ({rels[0].date or 'date not recorded'}), build {R.build_id()}")
        for w in warnings:
            self.stdout.write(self.style.WARNING(f"warning: {w}"))
        if errors:
            raise CommandError("; ".join(errors))
        if not warnings:
            self.stdout.write(self.style.SUCCESS("OK"))
