"""One click on a review page opens its model in CUFLynx and PhLynx, after a yes in CUFLynx."""

from __future__ import annotations

import io
import json
import threading
import time
import zipfile

import main
import pytest
import review_relay

LOOP = {"origin": "https://finbarargus.github.io"}
PHLYNX = {"origin": "https://phlynx.com"}
CELLML = b'<model xmlns="http://www.cellml.org/cellml/2.0#" name="m"/>'


class Clock:
    now = 100.0

    def __call__(self):
        return self.now


@pytest.fixture
def clock(monkeypatch):
    clock = Clock()
    monkeypatch.setattr(review_relay, "relay", review_relay.ReviewRelay(clock))
    return clock


@pytest.fixture
def study(tmp_path):
    folder = tmp_path / "study"
    (folder / "workflow").mkdir(parents=True)
    workflow = folder / "workflow" / "calibration_workflow.json"
    workflow.write_text(json.dumps({"workflow_name": "wf", "steps": []}))
    (folder / "inputs" / "funcs").mkdir(parents=True)
    (folder / "inputs" / "funcs" / "operation_funcs_user.py").write_text("")
    archive = tmp_path / "model.omex"
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        zf.writestr("m.cellml", CELLML)
    archive.write_bytes(buffer.getvalue())
    return {"title": "AXON CAP fit", "working_dir": str(folder), "workflow": str(workflow),
            "phlynx": str(archive)}


@pytest.fixture
def ask(client, clock):
    def ask(body):
        answer = client.post("/api/review", json=body, headers=LOOP)
        assert answer.status_code == 200, answer.text
        return answer.json()["id"]
    return ask


def states(client, review_id):
    got = client.get("/api/review", params={"id": review_id}, headers=LOOP).json()
    return got["cuflynx"]["state"], got["phlynx"]["state"]


def pending(client, **params):
    return client.get("/api/review/pending", params=params).json()["pending"]


def released(client):
    return client.get("/api/review/phlynx", headers=PHLYNX).json()["pending"]


def report(client, review_id, state, detail="", **params):
    return client.post("/api/review/phlynx/state", headers=PHLYNX, content=detail,
                       params={"id": review_id, "state": state, **params}).status_code


def test_a_yes_in_cuflynx_opens_the_study_and_releases_the_model(client, ask, study):
    assert client.get("/api/health", headers=LOOP).json()["review"] == 1
    review = ask(study)
    assert states(client, review) == ("no-window", "no-window")

    asked = pending(client)
    assert released(client) is None  # not before the yes
    assert client.get("/api/review/phlynx/archive", params={"id": review},
                      headers=PHLYNX).status_code == 409
    assert states(client, review) == ("waiting", "waiting")
    assert asked == {"id": review, "origin": LOOP["origin"], **study,
                     "python": ["inputs/funcs/operation_funcs_user.py"]}
    pending(client, showing=review)
    assert states(client, review) == ("asking", "waiting")

    opened = client.post("/api/review/accept", params={"id": review}).json()
    assert (opened["working_dir"], opened["workflow"]) == (study["working_dir"], study["workflow"])
    assert pending(client) is None
    offer = released(client)
    assert (offer["id"], offer["filename"]) == (review, "model.omex")
    archive = client.get("/api/review/phlynx/archive", params={"id": review}, headers=PHLYNX)
    assert len(archive.content) == offer["bytes"]
    assert zipfile.ZipFile(io.BytesIO(archive.content)).namelist() == ["m.cellml"]
    assert report(client, review, "loading") == 200
    assert states(client, review) == ("loading", "loading")
    assert report(client, review, "loaded") == 200
    client.post("/api/review/state", params={"id": review, "state": "failed"}, content="no model")
    got = client.get("/api/review", params={"id": review}, headers=LOOP).json()
    assert got["cuflynx"] == {"state": "failed", "detail": "no model"}
    assert got["phlynx"]["state"] == "loaded"
    assert released(client) is None


def test_a_no_in_cuflynx_refuses_both(client, ask, study):
    review = ask(study)
    client.post("/api/review/refuse", params={"id": review})
    assert states(client, review) == ("refused", "refused")
    assert released(client) is None
    assert client.post("/api/review/accept", params={"id": review}).status_code == 409


def test_a_model_for_phlynx_alone_is_asked_about_in_cuflynx(client, ask, study):
    review = ask({"title": "t", "phlynx": study["phlynx"]})
    released(client)
    got = client.get("/api/review", params={"id": review}, headers=LOOP).json()
    assert got["cuflynx"]["state"] == "not-asked"
    assert "no CUFLynx window" in got["phlynx"]["detail"]
    assert pending(client)["id"] == review
    client.post("/api/review/accept", params={"id": review})
    assert released(client)["id"] == review


def test_a_later_click_replaces_what_is_not_taken_yet(client, ask, study):
    first = ask(study)
    second = ask(study)
    assert states(client, first) == ("replaced", "replaced")
    assert client.post("/api/review/accept", params={"id": first}).status_code == 409
    client.post("/api/review/accept", params={"id": second})
    third = ask({"title": "t", "working_dir": study["working_dir"]})
    assert states(client, second) == ("loading", "replaced")  # CUFLynx had taken it
    assert report(client, second, "loading") == 409
    assert pending(client)["id"] == third


@pytest.mark.parametrize("names", [("a", "b"), (None, None)])
def test_one_of_two_phlynx_windows_gets_the_model(client, ask, study, names):
    review = ask(study)
    client.post("/api/review/accept", params={"id": review})
    first, second = ({"window": n} if n else {} for n in names)
    assert report(client, review, "asking", **first) == 200
    assert report(client, review, "asking", **second) == 409
    if names[0]:
        assert report(client, review, "loading", **second) == 409
    assert report(client, review, "loading", **first) == 200
    assert report(client, review, "loading", **second) == 409
    assert report(client, review, "loaded", **first) == 200


def test_a_window_that_stopped_polling_is_not_open(client, ask, study, clock):
    review = ask(study)
    pending(client)
    clock.now += review_relay.WINDOW_SECONDS
    assert states(client, review)[0] == "waiting"
    clock.now += 0.1
    assert states(client, review)[0] == "no-window"


def test_a_held_poll_is_answered_when_the_model_is_released(client, ask, study):
    review = ask(study)
    threading.Timer(0.6, lambda: review_relay.relay.accept(review)).start()
    start = time.monotonic()
    got = client.get("/api/review/phlynx", params={"wait": 20}, headers=PHLYNX).json()["pending"]
    assert got["id"] == review
    assert 0.4 < time.monotonic() - start < 10


@pytest.mark.parametrize("change, said", [
    ({"title": " "}, "title"),
    ({"working_dir": "relative"}, "absolute"),
    ({"working_dir": "/no/such/folder"}, "not a folder"),
    ({"workflow": "/etc/hostname"}, "not a workflow of"),
    ({"working_dir": None}, "needs the working_dir"),
    ({"working_dir": None, "workflow": None, "phlynx": None}, "neither"),
    ({"phlynx": "/no/such.omex"}, "not a file"),
    ({"phlynx": __file__}, "not an archive"),
])
def test_what_cannot_be_opened_is_refused_and_says_why(client, clock, study, change, said):
    answer = client.post("/api/review", json={**study, **change}, headers=LOOP)
    assert answer.status_code == 422
    assert said in answer.json()["detail"]
    assert answer.headers["access-control-allow-origin"] == LOOP["origin"]
    assert pending(client) is None


def test_each_page_has_only_its_own_routes(client, clock):
    for (method, path), origins in main.ORIGIN_MAY.items():
        for origin in {*main.ALLOWED_ORIGINS, "https://other.example"} - {*main.DEV_ORIGINS}:
            answer = client.request(method, path, headers={"origin": origin})
            assert (answer.status_code != 403) == (origin in origins), (method, path, origin)
            readable = answer.headers.get("access-control-allow-origin") == origin
            assert readable == (origin in main.ALLOWED_ORIGINS)
    for path in ("/api/review/accept", "/api/review/refuse", "/api/review/state"):
        for page in (LOOP, PHLYNX):
            assert client.post(path, params={"id": "x"}, headers=page).status_code == 403
    assert client.get("/api/review", params={"id": "x"}, headers=LOOP).status_code == 404


def test_the_json_post_passes_its_preflight(client):
    ask = {"access-control-request-method": "POST", "access-control-request-headers": "content-type",
           "access-control-request-private-network": "true"}
    answer = client.options("/api/review", headers={**LOOP, **ask})
    assert answer.status_code == 200
    assert answer.headers["access-control-allow-origin"] == LOOP["origin"]
    assert answer.headers["access-control-allow-private-network"] == "true"
    assert client.options("/api/review", headers={**PHLYNX, **ask}).status_code == 403
