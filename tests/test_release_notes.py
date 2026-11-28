import importlib.util
from pathlib import Path

from app import __version__

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("release_notes", ROOT / "scripts" / "release_notes.py")
release_notes = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(release_notes)

SAMPLE = """# Cauldron v1.1.0

## Fixed

- Thing two.

# Cauldron v1.0.0

- Thing one.
"""


def test_extracts_only_that_section():
    assert release_notes.notes_for("1.1.0", SAMPLE) == "## Fixed\n\n- Thing two.\n"
    assert release_notes.notes_for("v1.0.0", SAMPLE) == "- Thing one.\n"


def test_missing_version():
    assert release_notes.notes_for("9.9.9", SAMPLE) is None
    assert release_notes.notes_for("1.1", SAMPLE) is None


def test_current_version_has_release_notes():
    # The publish workflow creates the GitHub release from this section when
    # the version bump reaches main, so a bump must come with its notes.
    text = (ROOT / "RELEASE_NOTES.md").read_text(encoding="utf-8")
    assert release_notes.notes_for(__version__, text), (
        f"Add a '# Cauldron v{__version__}' section to RELEASE_NOTES.md"
    )
