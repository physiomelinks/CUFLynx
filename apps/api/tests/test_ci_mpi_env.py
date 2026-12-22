"""The MPI environment CI runs under, which only a bad runner would otherwise find.

Every job in `integration.yml` launches `mpiexec`, and the Azure VMs GitHub hands
out are not uniform: some present a MANA NIC with verbs support. UCX probes it,
cannot open it, and takes `MPI_Init` down with it before a single test runs:

    ib_iface.c:1316 UCX ERROR mana_0: iface ... failed to create UD QP ...
        failed: Operation not supported
    Abort(941770127): Fatal error in internal_Init_thread ... MPIDI_UCX_init_local

Because it depends on which VM the job lands on, it presents as an intermittent
red build unrelated to whatever was pushed -- which is the worst kind to diagnose
twice. UCX's `tcp` transport has its own form, "invalid bandwidth 0.00", when a network
card reports speed 0, so the setting names shared memory only. These tests keep
`UCX_TLS` set for the whole of both workflows, so a new MPI job cannot be added outside
its reach.

Deliberately in the unit tier: it is a fact about a text file, and it needs to run
everywhere, including the machines that have no MPI at all.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

WORKFLOWS = Path(__file__).resolve().parents[3] / ".github" / "workflows"

#: Shared memory: all that ranks on one VM need, and no network device is opened.
EXPECTED_UCX_TLS = "self,sm"


def _workflow(path: Path) -> dict:
    return yaml.safe_load(path.read_text()) or {}


MPI_WORKFLOWS = pytest.mark.parametrize("workflow", ["integration.yml", "release.yml"])


@MPI_WORKFLOWS
def test_every_workflow_that_starts_mpi_keeps_ucx_off_the_fabric(workflow):
    doc = _workflow(WORKFLOWS / workflow)
    assert (doc.get("env") or {}).get("UCX_TLS") == EXPECTED_UCX_TLS, (
        f"{workflow} must set UCX_TLS at the workflow level: without it a runner whose VM "
        "exposes an RDMA device aborts MPI_Init, and the failure looks like whatever was "
        "pushed rather than like the runner it is."
    )


@MPI_WORKFLOWS
def test_no_job_or_step_sets_its_own(workflow):
    """A narrower setting is the version of this fix that rots: release.yml had it on the
    build step only, and its analysis e2e, which runs MPI, failed without it."""
    doc = _workflow(WORKFLOWS / workflow)
    for name, job in (doc.get("jobs") or {}).items():
        for scope in (job, *(job.get("steps") or [])):
            assert "UCX_TLS" not in (scope.get("env") or {}), (
                f"{workflow}: job {name!r} sets UCX_TLS itself; the workflow-level setting "
                "is what covers jobs nobody has written yet"
            )


def test_no_workflow_uses_another_value():
    """Covers the workflows that set it on one step, such as mac-extended.yml."""
    for path in WORKFLOWS.glob("*.yml"):
        for value in re.findall(r"^\s*UCX_TLS:\s*(.+?)\s*$", path.read_text(), re.M):
            assert value.strip("\"'") == EXPECTED_UCX_TLS, f"{path.name}: UCX_TLS is {value}"
