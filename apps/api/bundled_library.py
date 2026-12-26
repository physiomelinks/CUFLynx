"""The module library libcuflynx pins (a physiome-modules release), shipped with the app.

libcuflynx looks modules up in the release it pins after the folders the user gives, and
downloads that release into the user's cache on first use. The packaged app carries the
release's archive (``packaging/cuflynx.spec``) and :func:`install` puts it in that cache, so
the first use needs no network. The archive is shipped packed: unpacked, its paths are too
long for a Windows folder that is itself some way down.
"""

from __future__ import annotations

import hashlib
import urllib.request
from pathlib import Path

from ca_imports import ca_import
from runtime_paths import resource_path

#: The folder of the bundle the archive is in.
FOLDER = "module_library"


def _downloads():
    return ca_import("utilities.library_download")


def _archive_name(release: dict) -> str:
    return release["url"].rsplit("/", 1)[-1]


def build_archive(folder: Path) -> Path:
    """The pinned release's archive in ``folder``, downloaded unless it is there already.
    Raises when its bytes are not the pinned ones, so no build ships another library."""
    release = _downloads().pinned_release()
    if release is None:
        raise RuntimeError("libcuflynx pins no physiome-modules release to ship")
    archive = folder / _archive_name(release)
    if not archive.is_file() or _sha256(archive) != release["sha256"]:
        folder.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(release["url"], timeout=60) as response:
            archive.write_bytes(response.read())
    if _sha256(archive) != release["sha256"]:
        raise RuntimeError(f"{release['url']} does not match the sha256 libcuflynx pins")
    return archive


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def install() -> bool:
    """Put the shipped archive in libcuflynx's cache; True when the library is there after.
    False when the app ships another release than this libcuflynx pins (a circulatory_autogen
    folder chosen in Settings), which libcuflynx then downloads itself."""
    downloads = _downloads()
    release = downloads.pinned_release()
    if release is None:
        return False
    if downloads.is_downloaded(release):
        return True
    archive = resource_path(FOLDER, _archive_name(release))
    if not archive.is_file():
        return False
    downloads.fetch({"url": archive.resolve().as_uri(), "sha256": release["sha256"]})
    return True


def status() -> dict | None:
    """The library Settings shows: its release ``tag``, whether it is ``downloaded`` and the
    ``path`` of its modules. None when this libcuflynx pins none, or cannot say."""
    try:
        downloads = _downloads()
        release = downloads.pinned_release()
        if release is None:
            return None
        found = downloads.library_status(release)
    except Exception:  # noqa: BLE001 - Settings opens whatever libcuflynx is chosen
        return None
    return {"tag": release["tag"], "downloaded": found["downloaded"], "path": found["path"]}
