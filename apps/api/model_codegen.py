"""On-demand CellML -> Python code generation for the non-cellml backends.

``generated_model_format`` (CA ``model_type``) ``python`` and ``casadi_python``
need a generated ``.py`` module, not the raw CellML — ``get_simulation_helper``
rejects a non-``.py`` ``model_path`` for those solvers. We generate it lazily the
first time a run needs it (per the chosen format) using CA's ``PythonGenerator``
and cache the result, so leaving the format at ``cellml`` costs nothing.

``casadi_python`` needs the CasADi-compatible transform (ternaries/division
rewritten for symbolic execution), so python and casadi_python get distinct
generated modules.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

import model_derivations
import user_funcs
from ca_imports import ca_from
from engine import _ensure_ca_on_path

# Generated modules live next to the uploads, each in a folder named for the model + format, so
# the two python backends don't clobber each other and each has its Python derivation files.
GEN_DIR = Path(tempfile.gettempdir()) / "cuflynx_generated"

# (abspath(cellml), casadi_compat) -> generated .py path.
_cache: dict[tuple[str, bool], str] = {}


def reset_cache() -> None:
    """Forget generated-model paths (call when the CA directory changes)."""
    _cache.clear()


def generate_python_model(cellml_path: str, *, casadi_compat: bool, module_name: str) -> str:
    """Generate ``<module_name>.py`` from a CellML file and return its path.

    Cached by ``(cellml_path, casadi_compat)``; a cached path whose file still
    exists is returned without regenerating.
    """
    key = (str(Path(cellml_path).resolve()), bool(casadi_compat))
    cached = _cache.get(key)
    if cached and Path(cached).is_file():
        return cached

    _ensure_ca_on_path()
    PythonGenerator = ca_from("generators.PythonGenerator", "PythonGenerator")

    folder = GEN_DIR / module_name
    folder.mkdir(parents=True, exist_ok=True)
    gen = PythonGenerator(
        str(cellml_path),
        output_dir=str(folder),
        module_name=module_name,
        casadi_compat=bool(casadi_compat),
    )
    py_path = gen.generate()
    model_derivations.copy(cellml_path, py_path)
    _cache[key] = py_path
    return py_path


def resolve_model_path(
    cellml_path: str,
    model_type: str,
    *,
    model_id: str | None = None,
    output_dir: str | None = None,
) -> str:
    """Path to feed CA for this format: the CellML for ``cellml``, the user's
    own module for ``external_python``, else the generated ``.py`` (generating +
    caching on first use).

    ``output_dir`` is the study's working dir (``config_outputs_dir``).
    It only matters for ``external_python``, and there it decides *which copy of
    the user's module is the model* — see below. Every caller passes it, because
    two tiers disagreeing about which file is the model would be worse than
    either choice on its own.
    """
    if model_type in (None, "", "cellml"):
        return str(cellml_path)
    # An external_python model *is* a file the user wrote: there is nothing to
    # generate from, and nothing that could generate it. Two copies of it exist —
    # the upload under the (TTL-pruned) temp directory, and the study's own copy
    # at <working dir>/inputs/funcs/user_model.py, which travels with the export and is
    # what "Edit source" opens. The study copy wins wherever there is one, so the
    # file the user edits is the file that runs; the upload is the fallback for a
    # session with no working dir configured yet.
    if model_type == "external_python":
        if output_dir:
            study_copy = user_funcs.model_source_path(".py", str(output_dir))
            if study_copy.is_file():
                return str(study_copy)
        return str(cellml_path)
    casadi = model_type == "casadi_python"
    stem = model_id or Path(cellml_path).stem
    module_name = f"gen_{stem}_{'casadi' if casadi else 'py'}"
    return generate_python_model(cellml_path, casadi_compat=casadi, module_name=module_name)
