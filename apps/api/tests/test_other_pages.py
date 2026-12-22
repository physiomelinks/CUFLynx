"""Which web pages may use the local API: CUFLynx's own, and others only to hand over a study."""

from __future__ import annotations

import main
import pytest
from fastapi.testclient import TestClient

PHLYNX = {"origin": "https://www.phlynx.com"}
OTHERS = [PHLYNX, {"origin": "https://other.example"}, {"origin": "null"},
          {"origin": "http://localhost:3000"},
          # a page's image, script tag or no-cors GET has no Origin
          {"sec-fetch-site": "cross-site"}, {"sec-fetch-site": "same-site"}]
OWN = [{}, {"origin": "http://localhost"}, {"origin": "http://localhost:5173"},
       {"sec-fetch-site": "same-origin"}, {"sec-fetch-site": "none"},
       {"origin": "http://localhost:5173", "sec-fetch-site": "same-site"}]


@pytest.mark.parametrize("headers", OTHERS)
def test_another_page_cannot_accept_the_study_it_delivered(client, headers):
    client.post("/api/inbox/reject")
    assert client.post("/api/inbox", content=b"not checked here", headers=headers).status_code != 403
    for route in ("/api/inbox/accept", "/api/inbox/reject", "/api/config"):
        assert client.post(route, headers=headers).status_code == 403


@pytest.mark.parametrize("headers", OTHERS)
def test_another_page_finds_cuflynx_and_reads_nothing_else(client, headers, tmp_path):
    assert client.get("/api/health", headers=headers).json()["app"] == "CUFLynx"
    for route in ("/api/inbox", "/api/config", f"/api/fs/list?path={tmp_path}"):
        assert client.get(route, headers=headers).status_code == 403


def test_every_other_api_route_refuses_another_page(client):
    routes = [(method, route.path) for route in main.app.routes
              for method in getattr(route, "methods", None) or ()
              if route.path.startswith("/api/") and (method, route.path) not in main.OTHER_PAGES_MAY
              and PHLYNX["origin"] not in main.ORIGIN_MAY.get((method, route.path), ())]
    assert len(routes) > 100
    allowed = [r for r in routes if client.request(*r, headers=PHLYNX).status_code != 403]
    assert allowed == []


@pytest.mark.parametrize("headers", OWN)
def test_cuflynx_own_page_and_scripts_are_not_refused(client, headers):
    assert client.get("/api/config", headers=headers).status_code == 200
    assert client.post("/api/inbox/reject", headers=headers).status_code == 200


def test_a_preflight_is_granted_only_for_a_delivery(client):
    ask = {**PHLYNX, "access-control-request-method": "POST"}
    assert client.options("/api/inbox", headers=ask).status_code == 200
    assert client.options("/api/inbox/accept", headers=ask).status_code == 403


@pytest.mark.parametrize("host,status", [
    ("localhost:8787", 200), ("127.0.0.1:8787", 200), ("other.example:8787", 400)])
def test_the_server_answers_only_to_this_computers_names(host, status):
    """A site pointing its own name at 127.0.0.1 is same-origin with what it reaches."""
    own = TestClient(main.app, base_url=f"http://{host}")
    assert own.get("/api/config", headers={"origin": f"http://{host}"}).status_code == status
