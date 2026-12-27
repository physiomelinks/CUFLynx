"""When each finished workflow step's run was asked for.

CA's ``step_result.json`` says when a step ``started``, seconds after the run was asked for
(the runner starts and prepares first). A study input saved in between was saved after the run
was asked for, so it opens on reopening (``load_outputs._saved_last``). CUFLynx keeps the time
it asked in ``<run dir>/cuflynx_run_requests.json``, ``{step: {"asked", "started"}}``. It
writes a step's entry only when that step finishes, so a step that failed, was cancelled or did
not run keeps its earlier entry. An entry counts only while its ``started`` is the step result's.
"""

from __future__ import annotations

import datetime
import json
import os

FILE = "cuflynx_run_requests.json"


def at(timestamp: float) -> str:
    """``timestamp`` as a local ISO time, the form CA writes its step times in."""
    return datetime.datetime.fromtimestamp(timestamp).isoformat()


def now() -> str:
    """The local time now, as :func:`at` gives it."""
    return datetime.datetime.now().isoformat()


def _read(run_dir: str) -> dict:
    try:
        with open(os.path.join(run_dir, FILE), encoding="utf-8") as handle:
            found = json.load(handle)
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def record(run_dir: str, step: str, asked: str, started: str | None) -> None:
    """Note that ``step``'s run in ``run_dir``, which CA says ``started``, was asked for at
    ``asked``. Not written when CA has written no start time for the step, nor when the
    file cannot be written: the step's ``started`` then stands in (:func:`asked`)."""
    if not started:
        return
    entries = _read(run_dir)
    entries[step] = {"asked": asked, "started": started}
    path = os.path.join(run_dir, FILE)
    try:
        with open(f"{path}.part", "w", encoding="utf-8") as handle:
            json.dump(entries, handle, indent=1)
        os.replace(f"{path}.part", path)
    except OSError:
        pass


def asked(run_dir: str | None, result: dict) -> str | None:
    """When the run that wrote the step result ``result`` was asked for: the recorded time,
    else CA's ``started`` (a run made before the record or by another program); None
    when the step has not finished."""
    if not result or result.get("status") != "done":
        return None
    started = result.get("started")
    entry = _read(run_dir).get(str(result.get("step"))) if run_dir else None
    if isinstance(entry, dict) and entry.get("started") == started and entry.get("asked"):
        return str(entry["asked"])
    return started
