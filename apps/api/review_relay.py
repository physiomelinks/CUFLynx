"""One click on a review page opens its model in CUFLynx and PhLynx: the server between them.

The loop app's page posts what to open (:meth:`ReviewRelay.request`). Every open CUFLynx page
polls for it (:meth:`pending`) and asks the user, always. **Load** (:meth:`accept`) hands CUFLynx's
page the study to open and releases the archive to PhLynx's page, which polls
:meth:`phlynx_pending`; **Discard** (:meth:`refuse`) refuses both. The review page reads how each
window got on (:meth:`status`).

Like :mod:`inbox`: nothing is opened on arrival, since the user's answer in CUFLynx is the
security control. Free of FastAPI imports.
"""

from __future__ import annotations

import os
import secrets
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path

import omex_import
import study_manifest
import study_workflow
from inbox import MAX_DELIVERY_BYTES

#: What ``/api/health`` reports as ``review``: the version of these messages.
PROTOCOL = 1

APPS = ("cuflynx", "phlynx")

#: A window counts as open for this long after its last poll. CUFLynx's page polls every 2 s.
WINDOW_SECONDS = 10.0

#: The longest a PhLynx poll is held open.
MAX_WAIT_SECONDS = 25.0

#: States an app's page reports. The others are the relay's own.
REPORTED = ("asking", "loading", "loaded", "refused", "failed")
#: States that a later request does not change: the app has taken the review, or is done with it.
SETTLED = ("not-asked", "loading", "loaded", "refused", "failed", "replaced")

#: Requests remembered, so that a page can still read how an earlier one ended.
KEPT = 20


class ReviewError(ValueError):
    """The request names something that is missing or not what it should be (HTTP 422)."""


class UnknownReview(LookupError):
    """No such request (HTTP 404)."""


class ReviewTaken(RuntimeError):
    """The request is no longer this window's to answer (HTTP 409)."""


@dataclass
class Review:
    id: str
    title: str
    origin: str
    working_dir: str | None = None
    workflow: str | None = None
    phlynx: str | None = None
    archive: bytes | None = None
    python: list[str] = field(default_factory=list)
    answered: bool = False
    #: The PhLynx window that took it, as that window names itself.
    window: str | None = None
    states: dict[str, str] = field(default_factory=dict)
    details: dict[str, str] = field(default_factory=dict)

    def summary(self) -> dict:
        """What CUFLynx's dialog shows."""
        return {"id": self.id, "title": self.title, "origin": self.origin,
                "working_dir": self.working_dir, "workflow": self.workflow,
                "phlynx": self.phlynx, "python": list(self.python)}


def _path(value, name: str) -> str | None:
    """An absolute path of the request, or None when it names none."""
    if value in (None, ""):
        return None
    if not isinstance(value, str) or not os.path.isabs(value):
        raise ReviewError(f"{name} must be an absolute path")
    return os.path.normpath(value)


def _read_archive(path: str) -> bytes:
    if not os.path.isfile(path):
        raise ReviewError(f"{path} is not a file")
    try:
        if os.path.getsize(path) > MAX_DELIVERY_BYTES:
            raise ReviewError(f"{path} is larger than {MAX_DELIVERY_BYTES // (1024 * 1024)} MB")
        data = Path(path).read_bytes()
        omex_import.unpack(data)
    except OSError as exc:
        raise ReviewError(f"could not read {path}: {exc.strerror or exc}") from exc
    except omex_import.OmexImportError as exc:
        raise ReviewError(f"{path} is not an archive PhLynx can open: {exc}") from exc
    return data


def python_files(working_dir: str, workflow: str | None) -> list[str]:
    """The Python the study carries, which CA runs: its stored inputs, and the funcs files its
    manifest and the workflow's steps name. Relative to the working dir where inside it, and
    spelled with ``/`` on every platform."""
    root = Path(working_dir)
    found = {str(p) for folder in ("inputs", "user_funcs") for p in (root / folder).rglob("*.py")}
    found |= {str(p) for p in study_manifest.user_funcs(working_dir).values() if p}
    if workflow:
        folder = os.path.dirname(workflow)
        for step in study_workflow.read_raw(workflow).get("steps") or []:
            found |= set(study_workflow.step_funcs(step, folder).values())
    return sorted({Path(os.path.relpath(p, root) if Path(p).is_relative_to(root) else p).as_posix()
                   for p in found})


class ReviewRelay:
    """The review waiting for the user, and how the recent ones went. One waits at a time: a
    new click replaces it. Locked, since each page's requests come on their own threads."""

    def __init__(self, clock=time.monotonic) -> None:
        self._lock = threading.RLock()
        self._clock = clock
        self._reviews: OrderedDict[str, Review] = OrderedDict()
        self._seen: dict[str, float] = {}

    # --- the review page ---------------------------------------------------

    def request(self, body, origin: str) -> str:
        """Check and hold a request; its id. Raises :class:`ReviewError`."""
        if not isinstance(body, dict):
            raise ReviewError("the body must be a JSON object")
        title = body.get("title")
        if not isinstance(title, str) or not title.strip():
            raise ReviewError("the request has no title")
        review = Review(secrets.token_urlsafe(12), title.strip()[:200], origin,
                        *(_path(body.get(key), key) for key in ("working_dir", "workflow", "phlynx")))
        if not (review.working_dir or review.phlynx):
            raise ReviewError("the request names neither a working_dir nor a phlynx archive")
        if review.working_dir and not os.path.isdir(review.working_dir):
            raise ReviewError(f"{review.working_dir} is not a folder")
        if review.workflow:
            if not review.working_dir:
                raise ReviewError("a workflow needs the working_dir it is opened in")
            if review.workflow not in {
                    w["path"] for w in study_workflow.list_workflows(review.working_dir)}:
                raise ReviewError(f"{review.workflow} is not a workflow of {review.working_dir}")
        if review.phlynx:
            review.archive = _read_archive(review.phlynx)
        if review.working_dir:
            review.python = python_files(review.working_dir, review.workflow)
        review.states = {"cuflynx": "waiting" if review.working_dir else "not-asked",
                         "phlynx": "waiting" if review.phlynx else "not-asked"}
        with self._lock:
            for old in self._reviews.values():
                self._end(old, "replaced", "a later click took its place")
            self._reviews[review.id] = review
            while len(self._reviews) > KEPT:
                self._reviews.popitem(last=False)
        return review.id

    def status(self, review_id: str) -> dict:
        with self._lock:
            review = self._get(review_id)
            out = {"id": review.id}
            for app in APPS:
                state, detail = review.states[app], review.details.get(app, "")
                if state == "waiting":
                    if app == "phlynx" and not review.answered:
                        detail = ("waiting for the answer in CUFLynx" if self._open("cuflynx")
                                  else "CUFLynx asks first, and no CUFLynx window is open")
                    if not self._open(app):
                        state = "no-window"
                out[app] = {"state": state, "detail": detail}
            return out

    # --- CUFLynx's page ----------------------------------------------------

    def pending(self, showing: str | None = None) -> dict | None:
        """The request to ask the user about. ``showing``: the one the page's dialog has open."""
        with self._lock:
            self._seen["cuflynx"] = self._clock()
            review = self._latest()
            if review is None or review.answered:
                return None
            if showing == review.id and review.states["cuflynx"] == "waiting":
                review.states["cuflynx"] = "asking"
            return review.summary()

    def accept(self, review_id: str) -> dict:
        """The user's yes: what CUFLynx opens. PhLynx may take the archive from here on."""
        with self._lock:
            review = self._unanswered(review_id)
            review.answered = True
            if review.working_dir:
                review.states["cuflynx"] = "loading"
            return review.summary()

    def refuse(self, review_id: str) -> None:
        with self._lock:
            review = self._unanswered(review_id)
            review.answered = True
            self._end(review, "refused", "refused in CUFLynx")

    def report_cuflynx(self, review_id: str, state: str, detail: str = "") -> None:
        """How opening the study went: ``loaded`` or ``failed``."""
        with self._lock:
            review = self._get(review_id)
            if review.states["cuflynx"] != "loading":
                raise ReviewTaken("CUFLynx is not opening this review")
            self._set(review, "cuflynx", state, detail)

    # --- PhLynx's page -----------------------------------------------------

    def phlynx_pending(self) -> dict | None:
        """The model released to PhLynx that no window has taken yet."""
        with self._lock:
            self._seen["phlynx"] = self._clock()
            review = self._latest()
            if review is None or not review.answered or review.states["phlynx"] != "waiting":
                return None
            return {"id": review.id, "title": review.title,
                    "filename": os.path.basename(review.phlynx), "bytes": len(review.archive)}

    def archive(self, review_id: str) -> tuple[str, bytes]:
        """The released archive's name and bytes."""
        with self._lock:
            review = self._get(review_id)
            if review.archive is None or not review.answered or review.states["phlynx"] not in (
                    "waiting", "asking", "loading"):
                raise ReviewTaken("this review has no model for PhLynx to load")
            return os.path.basename(review.phlynx), review.archive

    def report_phlynx(self, review_id: str, state: str, detail: str = "",
                      window: str | None = None) -> None:
        """What a PhLynx window does with the model. The first to report takes it; a report from
        another ``window`` is then refused, as is a second first report from an unnamed one."""
        with self._lock:
            review = self._get(review_id)
            now = review.states["phlynx"]
            self._seen["phlynx"] = self._clock()
            if not review.answered or now not in ("waiting", "asking", "loading"):
                raise ReviewTaken("this review is not waiting for PhLynx")
            if now == "waiting":
                review.window = window
            elif window != review.window or (state in ("asking", now)):
                raise ReviewTaken("another PhLynx window took this review")
            self._set(review, "phlynx", state, detail)

    # --- shared ------------------------------------------------------------

    def _set(self, review: Review, app: str, state: str, detail: str) -> None:
        review.states[app] = state
        review.details[app] = detail[:2000]
        if app == "phlynx" and state in SETTLED and state != "loading":
            review.archive = None

    def _end(self, review: Review, state: str, detail: str) -> None:
        """Give every app that has not taken the review the state ``state``."""
        for app in APPS:
            if review.states[app] not in SETTLED:
                self._set(review, app, state, detail)

    def _open(self, app: str) -> bool:
        return self._clock() - self._seen.get(app, float("-inf")) <= WINDOW_SECONDS

    def _latest(self) -> Review | None:
        return next(reversed(self._reviews.values()), None)

    def _get(self, review_id: str) -> Review:
        try:
            return self._reviews[review_id]
        except KeyError:
            raise UnknownReview("no such review request") from None

    def _unanswered(self, review_id: str) -> Review:
        review = self._get(review_id)
        if review.answered or review is not self._latest():
            raise ReviewTaken("this request was answered in another window, or replaced")
        return review


#: Process-wide, like :data:`inbox.inbox`.
relay = ReviewRelay()
