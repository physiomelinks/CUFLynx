"""A picture of one recording as the current config would extract it.

The dialog's Preview: the recording's sweeps (up to the group's sweep limit),
after the data modifiers and the command median filter, with the detected
stimulus window shaded and each feature's measurement range marked in absolute
seconds -- the same seconds the range inputs take. It runs the build's own
per-sweep steps (:func:`build.prepare_sweep`), so what it shows is what will be
measured.
"""
from __future__ import annotations

import base64
import io

from . import config as config_mod
from . import figures
from .binding import ModelBinding
from .build import (
    Outcome, _group_for, _reader_opts, _sweep_indices, prepare_sweep, resolve_channels,
)
from .errors import ObsExtractError
from .modifiers import check_references, load_modifiers
from .readers import open_recording
from .windows import fractions_to_seconds, resolve_range


class _Prepared:
    """A recording whose ``sweep`` returns the prepared signals, for figures."""

    def __init__(self, recording, sweeps):
        self.channels = recording.channels
        self._sweeps = sweeps

    def sweep(self, index):
        return self._sweeps[index]


def preview(config: dict, case_name: str) -> dict:
    """``{"png", "window", "ranges", "sweeps", "notes"}`` for one dataset.

    ``png`` is base64 (None without matplotlib). ``window`` is the first drawn
    sweep's stimulus window ``{t_start, t_stop, detected}``; ``ranges`` lists each
    feature's ``{operation, start_s, end_s}`` on that window (features measured
    over the operation's own defaults are left out).
    """
    dataset = next((d for d in config.get("datasets") or []
                    if d.get("case_name") == case_name), None)
    if dataset is None:
        raise ObsExtractError(f"no dataset named {case_name!r} in the config")
    group = _group_for(config, dataset) or config_mod.default_subprotocol()
    stimulus = group.get("input") or "current"
    recording = open_recording(dataset.get("path"), **_reader_opts(config, dataset))
    try:
        command_name, _ = resolve_channels(
            group, recording, ModelBinding.from_dict(config.get("model_binding")))
    except ObsExtractError as exc:
        raise ObsExtractError(f"{case_name}: {exc}") from exc
    roles = {c.name: c.role for c in recording.channels}
    modifiers = load_modifiers(config.get("data_modifiers"))
    check_references(modifiers, roles)
    prep = config_mod.preprocess_settings(config)

    outcome = Outcome()
    indices = _sweep_indices(dataset, config, recording, outcome)
    sweeps, notes, window = {}, [s["reason"] for s in outcome.skipped], None
    for i in indices:
        t, signals = recording.sweep(i)
        signals, w, mod_notes, _ = prepare_sweep(
            t, signals, roles, modifiers, group, prep, stimulus, command_name)
        sweeps[i] = (t, signals)
        notes.extend(n for n in mod_notes if n not in notes)
        window = window or w
    if window is None:
        raise ObsExtractError(f"{case_name} has no sweeps to preview")

    ranges = []
    for feature in config_mod.features_for(config, dataset):
        fracs = resolve_range(window, feature.get("range"),
                              feature.get("operation_kwargs") or {})
        if fracs is not None:
            start, end = fractions_to_seconds(window, *fracs)
            ranges.append({"operation": feature.get("operation"),
                           "start_s": start, "end_s": end})

    tw = group.get("plot_time_window") or {}
    fig = figures.sweep_figure(
        _Prepared(recording, sweeps), indices, title=case_name, window=window,
        ranges=[(r["start_s"], r["end_s"]) for r in ranges],
        time_window=(tw.get("time_start"), tw.get("time_end")))
    png = None
    if fig is not None:
        buf = io.BytesIO()
        fig.savefig(buf, format="png", dpi=figures.DPI * 2, bbox_inches="tight")
        png = base64.b64encode(buf.getvalue()).decode("ascii")
    return {
        "png": png,
        "window": {"t_start": window.t_start, "t_stop": window.t_stop,
                   "detected": bool(window.detected)},
        "ranges": ranges, "sweeps": indices, "notes": notes,
    }
