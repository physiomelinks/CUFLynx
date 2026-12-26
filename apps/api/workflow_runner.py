"""Calibration workflow runner -- spawned as a subprocess by the API.

Runs circulatory_autogen's ``run_calibration_workflow`` on a calibration_workflow.json.
Every step is CA's own param_id run, and CA writes the run directory: each step's
results, the workflow as run, and the merged parameter set. This script only
forwards CA's progress events to stdout, one small line each, which the manager
turns into per-step state for the tabs.

Usage:  python -u workflow_runner.py <config.json>

config.json:
{
  "workflow": "...calibration_workflow.json", "output_dir": "...",
  "module_library_dirs": ["..."], "from_step": null, "only": null, "run_steps": null,
  "write_calibrated": false
}

A ``figure`` config (``{script, function, inputs, run_dir, out_dir}``) draws one figure from
the run instead, as a figure step would, and prints the files it wrote after ``FIGURE_MARKER``:
the Draw figures form's Plot.

A panel's run of one study-workflow step (``study_workflow``) hands this runner its own
config with ``workflow_output_dir`` (the workflow's run directory; ``output_dir`` is then the
working dir) and ``markers``: the done and fail markers that panel's manager reads, printed
beside this runner's own.
"""

from __future__ import annotations

import inspect
import json
import os
import sys
import traceback
from pathlib import Path

from ca_imports import ca_from, ensure_ca_path

os.environ.setdefault("MPLBACKEND", "Agg")

DONE_MARKER = "__WORKFLOW_DONE__"
#: the files a figure preview drew, as JSON after the marker
FIGURE_MARKER = "__WORKFLOW_FIGURE__"
FAIL_MARKER = "__WORKFLOW_FAILED__"
EVENT_MARKER = "__WORKFLOW_EVENT__"

# Under mpiexec every rank shares the stdout pipe, and a line longer than
# PIPE_BUF can interleave with another rank's output; CA only reports progress
# on rank 0, and this keeps each line well under the limit.
_MAX_EVENT_CHARS = 2000


def event_line(event: dict) -> str:
    """One ``__WORKFLOW_EVENT__{json}`` line, truncated to stay small."""
    event = dict(event)
    if isinstance(event.get("error"), str) and len(event["error"]) > 800:
        event["error"] = event["error"][:800] + " ..."
    text = json.dumps(event, default=str)
    if len(text) > _MAX_EVENT_CHARS:
        event = {k: event[k] for k in ("event", "step", "index", "total", "error") if k in event}
        text = json.dumps(event, default=str)
    return EVENT_MARKER + text


def unset_parameters(exc: BaseException) -> dict | None:
    """``{"step_id", "names"}`` of CA's ``UnsetParametersError``: a step whose model has
    parameters nothing gives a value, named as the target's parameters file names them
    (``C/x``). None for any other error."""
    names, step_id = getattr(exc, "names", None), getattr(exc, "step_id", None)
    if type(exc).__name__ != "UnsetParametersError" or not step_id or not isinstance(names, list):
        return None
    return {"step_id": step_id, "names": [str(n) for n in names]}


def error_reason(exc: BaseException, workflow_path: str | None,
                 step_id: str | None = None) -> str:
    """The message for a CA failure: ``str(exc)``, but for a JSON parse error in a step's
    obs_data or params_for_id (CA reads them with a bare ``json.load``) it names the file, as
    the workflow names it, and the step: the file whose text is the one that failed. Given
    ``step_id`` (the step being opened or run, or ``step/part``), that step's files and
    its parts' are looked at first, as two steps' broken files can have the same text; then
    the others', as the target's model reads a step's obs_data."""
    if not isinstance(exc, json.JSONDecodeError) or not workflow_path:
        return str(exc)
    try:
        raw = json.loads(Path(workflow_path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return str(exc)
    owners = []
    for step in raw.get("steps") or []:
        owners.append((str(step.get("id")), step))
        owners += [(f"{step.get('id')}/{part.get('id')}", part)
                   for part in step.get("parts") or [] if isinstance(part, dict)]
    if step_id:
        owners.sort(key=lambda o: step_id not in (o[0], o[0].partition("/")[0]))
    folder = os.path.dirname(workflow_path)
    for name, owner in owners:
        for role in ("obs_data", "params_for_id"):
            named = owner.get(role)
            if not isinstance(named, str) or not named:
                continue
            try:
                text = Path(folder, named).read_text(encoding="utf-8-sig")
            except (OSError, ValueError):
                continue
            if text == exc.doc.lstrip("\ufeff"):
                return f'step "{name}": its {role} {named} is not valid JSON: {exc}'
    return str(exc)


def _named_failure(event: dict, config: dict) -> dict:
    """A ``step_failed`` event with its error as :func:`error_reason` gives it. CA emits it
    while handling the step's exception, with ``str(exc)`` as the error, so the exception
    is the one being handled. The event names its step, so the error does not; the step is
    kept on the exception for the runner's fail line."""
    exc = sys.exc_info()[1]
    if event.get("event") != "step_failed" or exc is None or event.get("error") != str(exc):
        return event
    exc.failed_step = event.get("step")
    reason = error_reason(exc, config.get("workflow"), exc.failed_step)
    return {**event, "error": reason.removeprefix(f'step "{event.get("step")}": ')}


def _rank() -> int:
    """This process's MPI rank, by CA's function: it leaves MPI unstarted in a one-core run,
    where a network card MPI cannot use would abort a run whose results are saved."""
    return ca_from("utilities.mpi_utils", "rank")()


def _target_overlap(config: dict) -> str | None:
    """CA's message when two steps that do not take from each other give the target one
    parameter (its plan's ``target_overlap``, CA #685), else None (also for a CA without it)."""
    try:
        plan_workflow = ca_from("calibration_workflow", "plan_workflow")
    except ImportError:  # a libcuflynx without it reports no overlap
        return None
    plan = plan_workflow(config["workflow"],
                         module_library_dirs=config.get("module_library_dirs") or [])
    return (plan or {}).get("target_overlap") if isinstance(plan, dict) else None


def preview_figure(figure: dict) -> list[str]:
    """Draw ``figure`` (``{script, function, inputs: {name: {kind, step}}, run_dir, out_dir}``)
    from the workflow run in ``run_dir``, by CA's loaders and call, as a figure step draws it;
    the files written."""
    ensure_ca_path()
    load_function, load_inputs, call_figure = ca_from(
        "calibration_workflow.figures", "load_function", "load_inputs", "call_figure")
    function = load_function(figure["script"], figure["function"])
    return call_figure(function, load_inputs(figure["run_dir"], figure["inputs"]),
                       figure["out_dir"])


def run(config: dict) -> dict:
    ensure_ca_path()
    run_workflow = ca_from("calibration_workflow", "run_calibration_workflow")
    # CA writes the merged values beside the target (<prefix>_calibrated_parameters.json)
    # after a complete run; only when asked, as that is outside the run directory.
    extra = {"write_calibrated": True} if config.get("write_calibrated") else {}
    overlap = _target_overlap(config) if extra else None
    if overlap:
        # two steps give the target one parameter, neither taking from the other: CA runs a
        # step of it but will not write the merged values until a combine step joins them
        print(f"The calibrated parameters are not written beside the target: {overlap}",
              flush=True)
        extra = {}
    common = dict(output_dir=config.get("workflow_output_dir") or config["output_dir"],
                  module_library_dirs=config.get("module_library_dirs") or [],
                  progress=lambda event: print(event_line(_named_failure(event, config)),
                                               flush=True))
    # The app draws the fits itself, so CA saves no figure for a calibration step (a study of
    # many runs held thousands). An older libcuflynx has no such option.
    if "trace_plots" in inspect.signature(run_workflow).parameters:
        common["trace_plots"] = False
    steps = config.get("run_steps")
    if steps:
        # a changed step, then each step that takes from it: each alone, in this order, so
        # each finds what it takes from current and the workflow's other steps do not run
        result = None
        for i, step in enumerate(steps):
            result = run_workflow(config["workflow"], only=step, **common,
                                  **(extra if i == len(steps) - 1 else {}))
        return result
    return run_workflow(
        config["workflow"],
        from_step=config.get("from_step") or None,
        only=config.get("only") or None,
        # Run what's left: the steps not run, or whose inputs changed since
        **({"stale_only": True} if config.get("stale_only") else {}),
        **common,
        **extra,
    )


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(f"{FAIL_MARKER} usage: workflow_runner.py <config.json>", flush=True)
        return 2
    config = json.loads(Path(argv[1]).read_text())
    markers = config.get("markers") or {}
    try:
        if config.get("figure"):
            print(FIGURE_MARKER + json.dumps(preview_figure(config["figure"])), flush=True)
        else:
            run(config)
    except Exception as exc:  # surface to the captured stdout for the UI
        unset = unset_parameters(exc)
        if unset and _rank() == 0:
            # the step and its parameters, so the GUI can open the step's protocol on them
            print(event_line({"event": "unset_parameters", "step": unset["step_id"],
                              "names": unset["names"]}), flush=True)
        for marker in (markers.get("fail"), FAIL_MARKER):
            if marker:
                reason = error_reason(exc, config.get("workflow"),
                                      getattr(exc, "failed_step", None))
                print(f"{marker} {reason}", flush=True)
        traceback.print_exc()
        _abort_mpi()
        return 1
    if _rank() == 0:
        for marker in (markers.get("done"), DONE_MARKER):
            if marker:
                print(marker, flush=True)
    return 0


def _abort_mpi() -> None:
    """Abort all MPI ranks so a failure on one rank doesn't hang the others."""
    try:
        from mpi4py import MPI

        if MPI.COMM_WORLD.Get_size() > 1:
            MPI.COMM_WORLD.Abort(1)
    except Exception:
        pass


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
