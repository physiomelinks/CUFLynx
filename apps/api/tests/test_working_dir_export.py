"""Prepare a working dir for export: keep chosen runs, delete the rest, zip it (#399).

libcuflynx lists and prunes the runs (``working_dir_runs``, ``prune_working_dir``) and writes
the zip (``export_working_dir``); these tests stand in for it and check what the app asks.
"""

from __future__ import annotations

import os

import main
import pytest
import working_dir


def _run(id, within=None, locked=False, updated="2026-12-01T00:00:00"):
    return {"id": id, "kind": "workflow" if id.endswith("output") else "run", "label": id,
            "method": "CMA-ES", "status": "finished", "updated": updated, "bytes": 10,
            "within": within, "locked": locked, "reason": "needed" if locked else None}


@pytest.fixture
def ca(monkeypatch, tmp_path):
    """A working dir, and a libcuflynx that records what it is asked."""
    work = tmp_path / "study"
    work.mkdir()
    asked = {}
    listed = [_run("workflow/wf/output", updated="2026-12-03T00:00:00"),
              _run("workflow/wf/output/fit/param_id/CMA-ES_fit", within="workflow/wf/output"),
              _run("CMA-ES_old"),
              _run("CMA-ES_needed", locked=True)]

    def runs(directory, in_use):
        asked["in_use"] = in_use
        return listed

    def prune(directory, keep, in_use, dry_run):
        asked.setdefault("prune", []).append({"keep": keep, "dry_run": dry_run})
        return {"runs": ["CMA-ES_old"], "inputs": [], "bytes": 10}

    def export(directory, zip_path, leave_out):
        asked["zip"] = zip_path
        asked["leave_out"] = leave_out
        open(zip_path, "wb").close()
        return []

    fakes = {"working_dir_runs": runs, "prune_working_dir": prune, "export_working_dir": export}
    monkeypatch.setattr(working_dir, "_ca", lambda name: fakes[name])
    monkeypatch.setattr(main.workflow, "output_dir", None, raising=False)
    return work, asked


def test_the_plan_keeps_the_newest_run_with_its_steps_and_every_locked_run(client, ca):
    work, _ = ca
    resp = client.get("/api/working-dir/export-plan", params={"dir": str(work)})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["keep"] == ["workflow/wf/output", "workflow/wf/output/fit/param_id/CMA-ES_fit",
                            "CMA-ES_needed"]
    assert os.path.basename(body["zip_path"]).startswith("study_")
    assert os.path.dirname(body["zip_path"]) == str(work.parent)


def test_a_workflows_run_folder_is_in_use(client, ca, monkeypatch):
    work, asked = ca
    flow = str(work / "workflow" / "wf" / "calibration_workflow.json")
    monkeypatch.setattr(main.study_workflow, "list_workflows",
                        lambda directory: [{"path": flow, "name": "wf"}])
    client.get("/api/working-dir/export-plan", params={"dir": str(work)})
    assert asked["in_use"] == {
        main.study_workflow.run_dir(flow, "wf", str(work)): "workflow wf keeps its results here"}


def test_a_dry_run_only_asks(client, ca):
    work, asked = ca
    resp = client.post("/api/working-dir/prepare-export",
                       json={"dir": str(work), "keep": ["CMA-ES_needed"], "dry_run": True})
    assert resp.json()["deleted"]["runs"] == ["CMA-ES_old"]
    assert asked["prune"] == [{"keep": ["CMA-ES_needed"], "dry_run": True}]
    assert "zip" not in asked


def test_prepare_prunes_then_zips_beside_the_working_dir(client, ca):
    work, asked = ca
    resp = client.post("/api/working-dir/prepare-export",
                       json={"dir": str(work), "keep": ["workflow/wf/output"]})
    assert resp.status_code == 200, resp.text
    assert asked["prune"] == [{"keep": ["workflow/wf/output"], "dry_run": False}]
    assert resp.json()["zip"] == asked["zip"]
    assert os.path.dirname(asked["zip"]) == str(work.parent) and os.path.isfile(asked["zip"])
    assert asked["leave_out"] == "traces"


def test_the_zip_can_leave_out_every_result(client, ca):
    work, asked = ca
    client.post("/api/working-dir/prepare-export",
                json={"dir": str(work), "keep": [], "leave_out": "results"})
    assert asked["leave_out"] == "results"


def test_an_unknown_leave_out_is_refused_before_anything_is_deleted(client, ca):
    work, asked = ca
    resp = client.post("/api/working-dir/prepare-export",
                       json={"dir": str(work), "keep": [], "leave_out": "everything"})
    assert resp.status_code == 422
    assert "prune" not in asked


def test_a_zip_inside_the_working_dir_is_refused(client, ca):
    work, asked = ca
    resp = client.post("/api/working-dir/prepare-export",
                       json={"dir": str(work), "keep": [], "zip_path": str(work / "s.zip")})
    assert resp.status_code == 422
    assert "prune" not in asked


def test_nothing_is_deleted_while_a_run_is_going(client, ca, monkeypatch):
    work, asked = ca
    monkeypatch.setattr(main, "_busy_runs", lambda: ["calibration"])
    resp = client.post("/api/working-dir/prepare-export", json={"dir": str(work), "keep": []})
    assert resp.status_code == 409 and "calibration" in resp.json()["detail"]
    assert "prune" not in asked


def test_a_folder_that_is_not_there_is_refused(client, tmp_path):
    resp = client.get("/api/working-dir/export-plan", params={"dir": str(tmp_path / "gone")})
    assert resp.status_code == 422


def test_reveal_on_macos_selects_the_file(monkeypatch, tmp_path):
    import editor_launch

    spawned = []
    monkeypatch.setattr(editor_launch, "_spawn", lambda argv: spawned.append(argv) or (True, ""))
    assert editor_launch.reveal(tmp_path / "s.zip", platform="darwin")["opened"]
    assert spawned == [["open", "-R", str(tmp_path / "s.zip")]]
