"""Write the body of a release page: the download notes, then the version's CHANGELOG section.

``release.yml`` publishes a tag with this body, so the page says what changed in that
version without being edited by hand after the release:

    python scripts/release_notes.py 0.8.0 > release-body.md
    python scripts/release_notes.py --newest > release-body.md   # the newest released section

``--newest`` is what a run that is not a tag (a ``workflow_dispatch`` rehearsal) uses, so the
notes job runs on every run and the jobs after it are tested too.

The download notes are ``packaging/release-body.md``. A version with no ``## <version>``
section in ``CHANGELOG.md`` is an error: a release page that says nothing about what
changed is a mistake to catch, not to publish.
"""
from __future__ import annotations

import argparse
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
CHANGELOG = ROOT / "CHANGELOG.md"
DOWNLOAD_NOTES = ROOT / "packaging" / "release-body.md"


def changelog_section(version: str, changelog: str) -> str:
    """The text under ``## <version>`` (with or without a date after it), up to the next ``## ``."""
    version = version.removeprefix("v")
    heading = re.compile(rf"^## {re.escape(version)}(\s|$)")
    lines = changelog.splitlines()
    for i, line in enumerate(lines):
        if heading.match(line):
            rest = lines[i + 1:]
            end = next((j for j, l in enumerate(rest) if l.startswith("## ")), len(rest))
            return "\n".join(rest[:end]).strip()
    raise ValueError(f"CHANGELOG.md has no '## {version}' section")


def newest_version(changelog: str) -> str:
    """The version of the first ``## `` heading that is not ``## Unreleased``."""
    for line in changelog.splitlines():
        if line.startswith("## ") and not line.startswith("## Unreleased"):
            return line[3:].split()[0]
    raise ValueError("CHANGELOG.md has no released section")


def release_notes(version: str, changelog: str, download_notes: str) -> str:
    version = version.removeprefix("v")
    section = changelog_section(version, changelog)
    return f"{download_notes.strip()}\n\n## What's new in {version}\n\n{section}\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    which = parser.add_mutually_exclusive_group(required=True)
    which.add_argument("version", nargs="?", help="the tag, e.g. v0.8.0 or 0.8.0")
    which.add_argument("--newest", action="store_true", help="the newest released section")
    args = parser.parse_args(argv)
    try:
        changelog = CHANGELOG.read_text(encoding="utf-8")
        version = newest_version(changelog) if args.newest else args.version
        notes = release_notes(version, changelog, DOWNLOAD_NOTES.read_text(encoding="utf-8"))
    except ValueError as e:
        print(f"release_notes: {e}", file=sys.stderr)
        return 1
    sys.stdout.write(notes)
    return 0


if __name__ == "__main__":
    sys.exit(main())
