"""scripts/release_notes.py writes the release page's body from CHANGELOG.md.

`.github/workflows/release.yml` runs it on a tag, so a mistake shows only on the release page.
"""

import importlib.util
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]
WORKFLOW = ROOT / ".github" / "workflows" / "release.yml"

CHANGELOG = """# Changelog

## Unreleased

- Not yet released.

## 1.2.0 (2027-01-05)

Requires libcuflynx 1.0.

### Fixes
- A fix.

## 1.1.0 (2026-12-30)

- Older.
"""


def _load():
    spec = importlib.util.spec_from_file_location("release_notes", ROOT / "scripts" / "release_notes.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_body_is_the_download_notes_then_the_tags_section():
    notes = _load().release_notes("v1.2.0", CHANGELOG, "Download it.\n")
    assert notes == ("Download it.\n\n## What's new in 1.2.0\n\n"
                     "Requires libcuflynx 1.0.\n\n### Fixes\n- A fix.\n")


def test_a_version_is_not_matched_by_a_longer_one():
    changelog = CHANGELOG.replace("## 1.2.0 (2027-01-05)", "## 1.2.01 (2027-01-05)")
    with pytest.raises(ValueError, match="no '## 1.2.0' section"):
        _load().changelog_section("1.2.0", changelog)


def test_a_tag_with_no_section_fails_the_script(capsys, monkeypatch, tmp_path):
    module = _load()
    (tmp_path / "CHANGELOG.md").write_text(CHANGELOG)
    monkeypatch.setattr(module, "CHANGELOG", tmp_path / "CHANGELOG.md")
    assert module.main(["v9.9.9"]) == 1
    assert "no '## 9.9.9' section" in capsys.readouterr().err


def test_newest_is_the_first_released_section(capsys, monkeypatch, tmp_path):
    module = _load()
    assert module.newest_version(CHANGELOG) == "1.2.0"
    (tmp_path / "CHANGELOG.md").write_text(CHANGELOG)
    monkeypatch.setattr(module, "CHANGELOG", tmp_path / "CHANGELOG.md")
    assert module.main(["--newest"]) == 0
    assert "## What's new in 1.2.0\n\nRequires libcuflynx 1.0." in capsys.readouterr().out


def test_the_released_version_has_its_section_and_the_download_table():
    notes = _load().release_notes("v0.8.0", (ROOT / "CHANGELOG.md").read_text(encoding="utf-8"),
                                  (ROOT / "packaging" / "release-body.md").read_text(encoding="utf-8"))
    assert "| `CUFLynx-windows-x86_64.zip` | Windows |" in notes
    assert "## What's new in 0.8.0\n\nRequires libcuflynx 0.9.3" in notes
    assert "## 0.7" not in notes


def test_the_release_job_publishes_the_notes_job_body():
    jobs = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]
    assert any("scripts/release_notes.py" in step.get("run", "") for step in jobs["notes"]["steps"])
    assert "notes" in jobs["release"]["needs"] and jobs["build"]["needs"] == "notes"
    publishes = [s for s in jobs["release"]["steps"] if "action-gh-release" in s.get("uses", "")]
    assert len(publishes) == 2  # the publish and its one retry
    assert all(s["with"]["body_path"] == "release-body.md" and "body" not in s["with"]
               for s in publishes)


def test_a_run_that_is_not_a_tag_runs_every_job_but_release():
    """A skipped job skips every job that needs it, so only `release` may be tag-only:
    otherwise a workflow_dispatch rehearsal skips the analysis e2e without a failure."""
    jobs = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]
    chain, todo = set(), ["analysis-e2e"]
    while todo:
        name = todo.pop()
        chain.add(name)
        needs = jobs[name].get("needs", [])
        todo += [needs] if isinstance(needs, str) else needs
    assert {"notes", "build", "analysis-e2e"} <= chain
    assert [n for n in chain if "if" in jobs[n]] == []
    assert "refs/tags/" in jobs["release"]["if"]
    notes_run = next(s["run"] for s in jobs["notes"]["steps"] if "release_notes.py" in s.get("run", ""))
    assert "--newest" in notes_run
