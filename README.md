<div align="center">

  <!-- Logo Banner or Transparent Icon -->
  <a href="https://github.com/physiomelinks/CUFLynx">
    <img 
        src="apps/web/public/logo_transparent.png" 
        alt="CUFLynx Logo" 
        width="180" 
        style="filter: drop-shadow(0px 0px 8px rgba(255, 255, 255, 0.49));"
    >
    </a>

  <!-- Main Title (Using styled <p> to prevent the bottom border/line) -->
  <p align="center">
    <strong style="font-size: 2.25em;">CUFLynx</strong>
  </p>

  <!-- Badges directly below title without any separating line -->
  <p align="center">
    <a href="https://github.com/physiomelinks/CUFLynx/releases/latest">
      <img src="https://img.shields.io/github/v/release/physiomelinks/CUFLynx?label=download&style=flat-square" alt="Latest Release">
    </a>
    <a href="https://github.com/physiomelinks/CUFLynx/blob/main/LICENSE">
      <img src="https://img.shields.io/badge/license-Apache--2.0-green?style=flat-square" alt="License">
    </a>
  </p>

</div>

# CUFLynx
A GUI to make it fast, flexible, reproducible, easy and educational to train an emulator, 
run sensitivity analysis, perform calibration and uncertainty quantification, and
manually explore how parameters affect your (CellML) model outputs.

The backend (libcuflynx) is located at [Circulatory Autogen](https://github.com/physiomelinks/circulatory_autogen):

## Download the desktop app

| OS | Download |
|----|----------|
| **Linux** (x86-64, glibc 2.35+ / Ubuntu 22.04+) | [**CUFLynx-linux-x86_64.tar.gz**](https://github.com/physiomelinks/CUFLynx/releases/latest/download/CUFLynx-linux-x86_64.tar.gz) |
| **Linux** — same, plus emulators and pyMC | [**CUFLynx-linux-x86_64-full.tar.gz**](https://github.com/physiomelinks/CUFLynx/releases/latest/download/CUFLynx-linux-x86_64-full.tar.gz) |
| **macOS** — Apple silicon (any M-series; macOS 11+) | [**CUFLynx-macos-arm64.zip**](https://github.com/physiomelinks/CUFLynx/releases/latest/download/CUFLynx-macos-arm64.zip) |
| **macOS** — Intel (macOS 11+) | [**CUFLynx-macos-x86_64.zip**](https://github.com/physiomelinks/CUFLynx/releases/latest/download/CUFLynx-macos-x86_64.zip) |
| **Windows** (x86-64) | [**CUFLynx-windows-x86_64.zip**](https://github.com/physiomelinks/CUFLynx/releases/latest/download/CUFLynx-windows-x86_64.zip) |

Each download is the app as a folder (on macOS, `CUFLynx.app`): unpack it once, then
start CUFLynx from inside it. It opens in a second or two.

Not sure which Mac? **Apple menu -> About This Mac**: "Apple M…" is Apple silicon,
"Intel…" is Intel. Every M-series chip runs the same `arm64` build.

Take the plain Linux build unless you want the **Surrogate** tab or **pyMC** sampling:
those need torch, which is why they are a separate download (about 490 MB rather than 250 MB). 
The two are otherwise identical, and there is no full build for macOS or
Windows yet. To run with full emulator functionality on mac or windows 
see [Using your own Python](#using-your-own-python).

The app is self-contained, it bundles Python and everything `circulatory_autogen/libcuflynx`
needs, so simulation **and** analysis run without any Python setup.

### Run it

<details open>
<summary><b>macOS</b></summary>

Double-click the zip in Finder (it unpacks to `CUFLynx.app`) and move `CUFLynx.app` to
**Applications** if you like. Or take the disk image instead (`CUFLynx-macos-arm64.dmg`,
`CUFLynx-macos-x86_64.dmg` on the release page): open it and drag `CUFLynx.app` onto
**Applications**. Either way, clear the quarantine flag once:

```bash
xattr -dr com.apple.quarantine ~/Downloads/CUFLynx.app   # or /Applications/CUFLynx.app
```

and double-click `CUFLynx.app`. The app is not notarised yet, so macOS blocks it until the
flag is cleared (or right-click -> **Open** -> **Open**).

</details>

<details>
<summary><b>Linux</b></summary>

```bash
cd ~/Downloads
tar xzf CUFLynx-linux-x86_64.tar.gz     # or CUFLynx-linux-x86_64-full.tar.gz
./CUFLynx/CUFLynx
```

Keep the `CUFLynx` folder together: the executable runs from the files beside it.

</details>

<details>
<summary><b>Windows</b></summary>

Right-click `CUFLynx-windows-x86_64.zip` -> **Extract All**, open the extracted
`CUFLynx` folder and double-click `CUFLynx.exe` (running it from inside the zip does not
work). If SmartScreen warns, choose **More info** -> **Run anyway**.

Antivirus may flag it as a threat. This is a **false positive**, a known quirk of
PyInstaller packaging, not malware. Restore it and allow it, or download again.
(Code signing would stop this for good; it isn't in place yet.)

</details>

**No setup needed.** The app ships with its own Python and its own copy of
**libCUFLynx** (the circulatory_autogen engine), so simulation, calibration,
sensitivity and UQ all run out of the box.


### Open a study from a web page

A page can link straight to a COMBINE archive with
`cuflynx://open?url=<percent-encoded https:, http: or file: URL of a .omex>` (the
module library's HTML report does). The first time the downloaded app runs it
registers itself for these links, for your user only.

A study on your own machine -- with its sensitivity analyses, emulator and runs,
which an archive does not carry -- opens with
`cuflynx://open?study=<percent-encoded file: URL>`, naming its
`*_cuflynx_study.json` (or `cuflynx_study.json`) or the directory holding it. It
opens that directory as the working dir, as dropping the manifest does. Only
`file:` URLs on this computer are accepted. From a terminal:
`xdg-open 'cuflynx://open?study=file%3A%2F%2F%2Fhome%2Fme%2Fstudy%2Fcuflynx_study.json'`.

Registration:

- **Linux**: `~/.local/share/applications/cuflynx-url-handler.desktop`, made the
  `x-scheme-handler/cuflynx` default with `xdg-mime`.
- **Windows**: `HKEY_CURRENT_USER\Software\Classes\cuflynx`.
- **macOS**: a small helper app, `~/Applications/CUFLynx Link Handler.app`, that
  passes each link to the CUFLynx executable.

Move the executable and the next launch registers the new location. Clicking a
link opens it in the CUFLynx already running, or starts one; CUFLynx downloads
the archive (or reads the study manifest) and asks before loading it, naming where
it came from. Run
`CUFLynx --register-url-scheme` to register by hand (from source:
`python apps/desktop/app.py --register-url-scheme`), and set
`CUFLYNX_NO_URL_SCHEME=1` to stop the automatic registration. A CUFLynx started
from a temporary or cache folder is not registered automatically.

For the tutorial click 'Tutorial at the top right of the CUFLynx page.
For more info, see **[Using CUFLynx](tutorials/docs/misc.md)** — solver backends, Myokit `.mmt`
models, and replotting a run outside the app — and **[The working dir](tutorials/docs/working_dir.md)**:
the one folder that holds a study's inputs and outputs, and how to zip it and send it.

## Using your own Python

The app runs everything in its own bundled Python by default, and that is the
recommended way to use it. You only need your own interpreter to use a package
the bundle does not carry, a patched libCUFLynx, a specific numpy, or
to run on a machine where you already maintain the environment.

Pick it under **Settings -> Python interpreter**. That one choice governs both
tiers: live simulation (the sliders) and the analysis runs (calibration,
sensitivity, UQ). So whatever you pick has to be able to import the engine.

Install into that interpreter:

```bash
pip install "libcuflynx[mpi]"      # the engine, plus multi-rank support
```

That single package brings everything the runners need: numpy, scipy, pandas,
myokit, libcellml, SALib, emcee, nevergrad, statsmodels and the rest. The `[mpi]`
extra adds mpi4py and schwimmbad, needed only if you set **Cores > 1** — it
requires an MPI toolchain (`libopenmpi-dev` or `mpich`) already present, which is
why it is optional. Two more, only if you use those features:

```bash
pip install "libcuflynx[uq]"          # the pyMC sampler (+66 MB)
pip install "libcuflynx[emulation]"   # surrogate models — pulls torch (+2.7 GB)
```

Most of that 2.7 GB is CUDA: torch's default wheel requires the NVIDIA runtime
whether or not you have an NVIDIA GPU. If you do not, ask for the CPU build first
and the same install costs about 200 MB:

```bash
pip install torch --index-url https://download.pytorch.org/whl/cpu
pip install "libcuflynx[emulation]"
```

None of that applies if you take the **`CUFLynx-linux-x86_64-full`** download listed
above: it has both built in, so the Surrogate tab and pyMC sampling work with no
interpreter to pick and nothing to install. It is about 490 MB rather than 250 MB,
which is why it is a separate file rather than the default. Everything else is
identical to `CUFLynx-linux-x86_64`; there is no full build for macOS or Windows.

`pip install -e .` is **not** the equivalent: that installs *this* repo
(`cuflynx-api`, the server), which is not what the runners need and does not pull
libCUFLynx in. Use it only if you are developing CUFLynx itself, in which case see
below. To develop the engine rather than the app, `pip install -e .` in a
`circulatory_autogen` checkout and point **Settings -> CA dir** at it.

### On an HPC node, or anywhere `/tmp` is unwritable

libCUFLynx caches flattened CellML in the system temp directory, which is `/tmp`
by default. Where that is unwritable, too small, or purged mid-job, set `TMPDIR`
before launching and everything follows it — no `sudo`, no code change:

```bash
export TMPDIR="$SCRATCH/tmp"   # or any directory you can write to
mkdir -p "$TMPDIR"
```

Prefer node-local scratch over a shared filesystem when you have it: the cache is
rewritten per run, and every rank of an MPI job writes the same file.

## For Developers: Install from source

One-time setup (installs the backend + frontend and builds the UI). Works on
Linux, macOS and Windows — needs **Python** and **Node.js 22 or newer**.

```bash
python scripts/install.py
```

## For Developers: Run

```bash
python scripts/run.py
```

This opens the app at **http://localhost:8000**.

Calibration / sensitivity / UQ runs use the Python interpreter you pick in the
top bar — point it at your `circulatory_autogen` virtual environment.

→ **[Developing CUFLynx](tutorials/docs/dev.md)** — hot reload, tests, and
building the desktop executable.
