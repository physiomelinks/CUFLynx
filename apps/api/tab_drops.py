"""Which workflow step's tab each obs_data or params_for_id dropped on it belongs to.

A file dropped on a step's tab is stored in the working dir's ``inputs/`` like any study input
(``working_dir.store``). CUFLynx records whose it is in ``<W>/inputs/cuflynx_tab_drops.json``:

* ``"tabs"``: ``{workflow file: {tab: {role: stored file}}}``, what each tab opens: the last file
  dropped on it, or none once the step's own file was dropped back. A tab is a step id, or
  ``step/part`` for a shared fit's part.
* ``"files"``: every stored file ever dropped on a tab. None of them is the study's own, so
  reopening the working dir never opens one as the study's (``load_outputs._study_input``).

Stored files are named relative to the working dir; in a working dir keeping one copy per input
a drop's name carries its content's hash (``main._drop_name``), as there one name is one file. A rename or deletion of a step carries to
its tabs (:func:`rename`, :func:`delete`). A file that is gone (pruned) opens nothing.
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path

FILE = "cuflynx_tab_drops.json"
#: Held over each read, change and write of the record: a view, a rename and an upload run
#: in different threads.
_lock = threading.RLock()


def _file(working_dir: str | os.PathLike) -> Path:
    return Path(working_dir) / "inputs" / FILE


def _key(workflow: str) -> str:
    return os.path.realpath(workflow)


def _read(working_dir: str | os.PathLike) -> dict:
    try:
        found = json.loads(_file(working_dir).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        found = {}
    found = found if isinstance(found, dict) else {}
    return {"tabs": dict(found.get("tabs") or {}), "files": list(found.get("files") or [])}


def _write(working_dir: str | os.PathLike, record: dict) -> None:
    path = _file(working_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(f"{FILE}.{os.getpid()}.{threading.get_ident()}.part")
    part.write_text(json.dumps(record, indent=1), encoding="utf-8")
    os.replace(part, path)


def _relative(working_dir: str | os.PathLike, path: str | os.PathLike) -> str:
    return os.path.relpath(os.path.realpath(path), os.path.realpath(working_dir))


def record(working_dir: str | os.PathLike, workflow: str, tab: str, role: str,
           stored: str | os.PathLike | None) -> None:
    """Note that ``stored`` was dropped on ``tab`` of ``workflow`` as its ``role``; None: the
    step's own file was dropped back, and the tab opens it again."""
    with _lock:
        found = _read(working_dir)
        roles = found["tabs"].setdefault(_key(workflow), {}).setdefault(tab, {})
        if stored is None:
            roles.pop(role, None)
        else:
            roles[role] = _relative(working_dir, stored)
            _add_file(found, roles[role])
        _write(working_dir, found)


def copied(working_dir: str | os.PathLike, stored: str | os.PathLike) -> None:
    """Note that ``stored`` is a copy of a drop a tab stored when it opened it (under the
    tab's name, which a rename changes), or a reopened study's copy of one (:func:`holds`):
    not the study's either."""
    with _lock:
        found = _read(working_dir)
        if _add_file(found, _relative(working_dir, stored)):
            _write(working_dir, found)


def holds(working_dir: str | os.PathLike, data: bytes) -> bool:
    """Whether ``data`` is the content of a file dropped on a tab: a reopened study that
    opened a tab's drop keeps a copy of it under the study's name, which is a drop's too."""
    for name in _read(working_dir)["files"]:
        try:
            if (Path(working_dir) / name).read_bytes() == data:
                return True
        except OSError:
            pass
    return False


def _add_file(found: dict, name: str) -> bool:
    if name in found["files"]:
        return False
    found["files"].append(name)
    return True


def opened(working_dir: str | os.PathLike, workflow: str, tab: str, role: str) -> Path | None:
    """The file ``tab`` of ``workflow`` opens as its ``role`` in this working dir, or None."""
    name = ((_read(working_dir)["tabs"].get(_key(workflow)) or {}).get(tab) or {}).get(role)
    path = Path(working_dir) / name if name else None
    return path if path and path.is_file() else None


def is_drop(working_dir: str | os.PathLike, path: str | os.PathLike) -> bool:
    """Whether ``path`` is a file dropped on a tab, which is never the study's own."""
    return _relative(working_dir, path) in _read(working_dir)["files"]


def _retab(working_dir: str | os.PathLike, workflow: str, step: str, new: str | None) -> None:
    with _lock:
        found = _read(working_dir)
        tabs = found["tabs"].get(_key(workflow))
        if not tabs:
            return
        for tab in [t for t in tabs if t == step or t.startswith(f"{step}/")]:
            roles = tabs.pop(tab)
            if new is not None:
                tabs[new + tab[len(step):]] = roles
        _write(working_dir, found)


def rename(working_dir: str | os.PathLike, workflow: str, old: str, new: str) -> None:
    """Step ``old`` of ``workflow`` is now ``new``: its tabs keep their drops."""
    _retab(working_dir, workflow, old, new)


def delete(working_dir: str | os.PathLike, workflow: str, step: str) -> None:
    """Step ``step`` of ``workflow`` is gone: a later step of that name opens none of its drops."""
    _retab(working_dir, workflow, step, None)
