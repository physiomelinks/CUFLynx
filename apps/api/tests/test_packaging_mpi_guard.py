"""A build must not be made against an MPI that cannot survive being frozen.

Issue #330: a locally built macOS app aborted on its first simulation with

    The MPI_Comm_dup() function was called before MPI_INIT was invoked
    Local abort before MPI_INIT completed

while the *downloaded* build of the same version worked. That message is
OpenMPI's, and the asymmetry is the diagnosis. CI installs ``.[analysis]``, which
brings the pip ``mpich`` wheel -- a single shared library. OpenMPI instead loads
its MCA components as plugins from ``<prefix>/lib/openmpi/*.so``, which
PyInstaller does not collect, so inside the bundle ``MPI_Init`` never completes
and the next MPI call aborts.

The trap is that the same OpenMPI works perfectly when running from source, so
nothing tells the developer until a user runs the binary. ``scripts/package.py``
now refuses that build; this pins the refusal, including that it stays quiet for
the environments where a build is legitimate.
"""

from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path

import pytest

PACKAGE_SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "package.py"

OPENMPI_BANNER = (
    "Open MPI v4.1.5, package: Open MPI brew@Ventura Distribution, "
    "ident: 4.1.5, repo rev: v4.1.5, Feb 23, 2023"
)
MPICH_BANNER = "MPICH Version:\t4.1.2\nMPICH Release date:\tMon Jun 5 2023\n"


@pytest.fixture
def packager():
    """`scripts/package.py`, loaded by path -- `scripts/` is not a package."""
    spec = importlib.util.spec_from_file_location("cuflynx_packager", PACKAGE_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    yield module
    sys.modules.pop(spec.name, None)


def _with_mpi(monkeypatch, banner: str | None, importable: bool = True):
    """Install a fake `mpi4py` reporting `banner` from Get_library_version()."""
    if not importable:
        monkeypatch.setitem(sys.modules, "mpi4py", None)  # import raises
        return
    mpi = types.SimpleNamespace(Get_library_version=lambda: banner)
    module = types.ModuleType("mpi4py")
    module.MPI = mpi
    module.rc = types.SimpleNamespace(initialize=True, finalize=True)
    monkeypatch.setitem(sys.modules, "mpi4py", module)
    monkeypatch.setitem(sys.modules, "mpi4py.MPI", mpi)


def test_an_open_mpi_build_is_refused(packager, monkeypatch, capsys):
    """The regression guard for #330 -- this build would ship broken."""
    _with_mpi(monkeypatch, OPENMPI_BANNER)

    with pytest.raises(SystemExit) as exc:
        packager.check_mpi_is_freezable()

    message = str(exc.value)
    # It must name the fix, not merely the fault: the whole point is that the
    # developer cannot see this failure any other way.
    assert "pip install mpich" in message
    assert "#330" in message


def test_an_mpich_build_is_allowed(packager, monkeypatch, capsys):
    """The environment the released binaries are actually built in."""
    _with_mpi(monkeypatch, MPICH_BANNER)

    packager.check_mpi_is_freezable()  # must not raise

    assert "MPICH" in capsys.readouterr().out


def test_no_mpi4py_is_not_a_build_failure(packager, monkeypatch, capsys):
    """A single-core bundle is a legitimate thing to build; MPI is optional."""
    _with_mpi(monkeypatch, None, importable=False)

    packager.check_mpi_is_freezable()  # must not raise

    assert "single-core" in capsys.readouterr().out


def test_an_unreadable_mpi_version_warns_rather_than_blocking(packager, monkeypatch, capsys):
    """Refusing to build because a probe misbehaved would be worse than the bug."""
    def _boom():
        raise RuntimeError("no MPI runtime")

    module = types.ModuleType("mpi4py")
    module.MPI = types.SimpleNamespace(Get_library_version=_boom)
    monkeypatch.setitem(sys.modules, "mpi4py", module)

    packager.check_mpi_is_freezable()  # must not raise

    assert "could not identify" in capsys.readouterr().out


def test_the_check_reads_the_library_without_starting_mpi(packager, monkeypatch):
    """The check names the MPI library and nothing more: it tells mpi4py not to initialise
    MPI, so the build process has no MPI to finalize at exit (#330's "MPI_Finalize failed
    ... OFI poll failed" printed at the end of a macOS build)."""
    _with_mpi(monkeypatch, MPICH_BANNER)
    packager.check_mpi_is_freezable()
    rc = sys.modules["mpi4py"].rc
    assert rc.initialize is False and rc.finalize is False


def test_with_the_real_mpi4py_the_build_process_never_initialises_mpi():
    """The same, with the mpi4py installed here, in a process of its own (MPI must not start
    in the test process)."""
    import subprocess

    pytest.importorskip("mpi4py")
    probe = (
        "import importlib.util, sys\n"
        f"spec = importlib.util.spec_from_file_location('p', {str(PACKAGE_SCRIPT)!r})\n"
        "m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)\n"
        "m.check_mpi_is_freezable()\n"
        "from mpi4py import MPI\n"
        "print('initialized', MPI.Is_initialized())\n"
    )
    out = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True,
                         timeout=120)
    if "linked against Open MPI" in out.stderr:
        pytest.skip("this environment's mpi4py is Open MPI, which the guard refuses by design")
    assert out.returncode == 0, out.stderr
    assert "MPI: " in out.stdout
    assert "initialized False" in out.stdout, out.stdout
