#!/usr/bin/env python3
"""
Print the RELEASE_NOTES.md section for a version (default: app.__version__).

Used by the publish workflow to fill in the GitHub release it creates when a
merge to main bumps the version:

    python scripts/release_notes.py            # current version
    python scripts/release_notes.py 0.8.0      # a given version

Each release is a section that starts with a "# Cauldron v<version>" heading.
Exits with status 1 if the version has no section.
"""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import __version__  # noqa: E402

_HEADING = re.compile(r"^# Cauldron v(\S+)\s*$")


def notes_for(version: str, text: str) -> str | None:
    """The body of the section headed "# Cauldron v<version>", without the heading."""

    version = version.lstrip("v")
    lines: list[str] | None = None

    for line in text.splitlines():
        match = _HEADING.match(line)
        if match:
            if lines is not None:
                break
            if match.group(1) == version:
                lines = []
            continue
        if lines is not None:
            lines.append(line)

    if lines is None:
        return None
    return "\n".join(lines).strip() + "\n"


def main() -> int:
    version = sys.argv[1] if len(sys.argv) > 1 else __version__
    notes = notes_for(version, (ROOT / "RELEASE_NOTES.md").read_text(encoding="utf-8"))

    if notes is None:
        print(f"RELEASE_NOTES.md has no '# Cauldron v{version}' section.", file=sys.stderr)
        return 1

    sys.stdout.write(notes)
    return 0


if __name__ == "__main__":
    sys.exit(main())
