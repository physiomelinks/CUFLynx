# Packaging notes

## A folder build, not one file (T-0315)

The app ships as a PyInstaller **onedir** build: `dist/CUFLynx/` holds the `CUFLynx`
executable and an `_internal/` folder with everything it runs on (`sys._MEIPASS`), and on
macOS `BUNDLE` wraps that as `dist/CUFLynx.app`. `scripts/package.py --archive NAME`
writes the download: `NAME.tar.gz` on Linux (keeps the executable bit and symlinks),
`NAME.zip` on Windows, and on macOS a zip of the .app made by `ditto`.

Why not **onefile**: a onefile executable unpacks itself into a temp folder on every
launch, 12-21 s of a 13.6 s start for the full Linux bundle (2.1 GB unpacked), with
CUFLynx itself ready about 1 s later. It also unpacks once per MPI rank, into the system
temp unless moved. A folder build has neither cost: it starts in about a second, and so
does each rank.

**Slimmed** at the same time: `cuflynx.spec`'s `_collect` leaves out packages' own
`tests` modules and data, and the jax stack (`_JAX_STACK`: jax, jaxlib, tensorstore and
friends, ~420 MB unpacked) is excluded. autoemulate requires `harmonic`, which requires
jax, but only `autoemulate.calibration.evidence` imports harmonic and nothing the app runs
reaches it; the full asset's analysis e2e trains an emulator to keep that true.

## Manual check: the webview, on a real Mac

CI cannot cover this. The packaged app runs inside pywebview, whose macOS backend
applies rules no browser-based runner models — that is how #340 and #114 both
shipped green. Run this against the built macOS asset before a release, launching
it as a **packaged app** (not `--browser`, which is a real browser and will pass
regardless):

1. Load `resources/3compartment.omex`, press **Edit**, choose values, **Send**.
2. Click **Open in PhLynx** → a tab opens in the *system* browser with the study
   loaded. (Nothing happening is #340 returning: something has gone back to
   scripting the navigation.)
3. Click **Download the archive** → a save panel appears and writes the `.omex`.
   This also re-verifies the calibrated-model download (#114), which shares the
   `ALLOW_DOWNLOADS` setting.
4. **Near the limit:** send a study whose base64 approaches `PHLYNX_URL_LIMIT`
   (1,500,000 chars) and confirm the opened tab really carries the whole
   fragment. The packaged path hands the href to `webbrowser.open` → osascript →
   LaunchServices, whose URL ceiling is separate from that limit and undocumented.
   **Record the size that works** — if it is below the limit, lower the limit.

## Manual check: `cuflynx://` links, per OS

CI cannot click a link. Against each built asset, launched once from where it
will live (registration records that path):

1. Launch it once and close it. The console says `Registered cuflynx:// links: ...`
   (Linux: a `.desktop` under `~/.local/share/applications`; Windows: a key under
   `HKEY_CURRENT_USER\Software\Classes\cuflynx`; macOS:
   `~/Applications/CUFLynx Link Handler.app`).
2. With the app **closed**, open in a browser a page holding
   `<a href="cuflynx://open?url=https%3A%2F%2Fgithub.com%2Fphysiomelinks%2FCUFLynx%2Fraw%2Fmain%2Fresources%2F3compartment.omex">open</a>`
   and click it. The app starts and the "A study was sent to CUFLynx" dialog names
   `https://github.com`. **Load study** loads it.
3. With the app **running**, click it again: the same dialog appears in the open
   window and no second window starts.
4. A link to a 404 shows `the server answered 404` in the import panel.
5. A study link: run a study that writes a `*_cuflynx_study.json` (any
   sensitivity analysis or emulator run from circulatory_autogen does), then click
   `<a href="cuflynx://open?study=file%3A%2F%2F%2F<percent-encoded path to the manifest>">open</a>`
   (Windows: `file:///C:/...`). The same dialog names the manifest's path and lists
   its declared parts; **Load study** sets the working dir to its folder and
   the outputs load (Sobol indices, emulator). A link to the directory works too.
6. `cuflynx://open?study=https%3A%2F%2Fexample.org%2Fs.json` shows `a study link
   must name a study on this computer` in the import panel.

On macOS, if nothing happens, `lsregister -dump | grep -i cuflynx` shows whether
the applet is registered, and running `open 'cuflynx://open?url=...'` from a
terminal takes the browser out of the picture.

## Windows antivirus false positives

The Windows executable is a PyInstaller build, and Windows Defender
(and some third-party AV) periodically flag it as a trojan. This is a **false
positive** inherent to PyInstaller, not a real detection. Root causes, in order
of impact:

1. **Unsigned binary.** An executable from an unknown publisher gets no trust
   from Defender/SmartScreen. This is the biggest factor.
2. **Stock PyInstaller bootloader.** The bootloader shipped in the PyInstaller
   wheel is a fixed binary whose bytes are in AV signature databases — malware
   built with PyInstaller shares it, so the signature matches ours too.
3. **Bare metadata.** An exe with no CompanyName/ProductName/version resource
   looks more like a dropper.
4. Self-extraction to a temp dir + spawning is a behavioural heuristic trigger. The
   folder build (T-0315) no longer does this.

### What we do about it (free mitigations, in this repo)

- **UPX is disabled** (`upx=False` in `cuflynx.spec`) — packing makes FPs worse.
- **Version resource embedded** (`version_info.txt` → `EXE(version=...)`), so the
  binary carries CompanyName/ProductName/version like real software instead of
  being a bare metadata-less exe. Verified embedded in the built artifact.

These reduce, but do not guarantee elimination of, the detections — especially
across third-party AV vendors and on each new release (a new unsigned binary has
a new hash and no reputation).

### Bootloader-rebuild: attempted, does not work in CI (deferred)

The higher-impact free lever is rebuilding the PyInstaller bootloader from source
(the stock bootloader's bytes are the main signature match). This was tried in
`release.yml` and **removed because it did not fire on the Windows runner**:

- PyInstaller's *sdist* ships a prebuilt Windows bootloader
  (`PyInstaller/bootloader/Windows-64bit-intel/run.exe`), and the build reuses it.
- `hatch_build.py` only compiles when no prebuilt exists *or*
  `PYINSTALLER_COMPILE_BOOTLOADER=1` is set. Setting that env var forced a real
  recompile **locally** (verified: 25 source files compiled), but in CI on Windows
  it still didn't — the wheel build finished in ~0.07 s with zero compiler output,
  for a reason not yet diagnosed (no Windows box to reproduce on).

To make this work, a follow-up should compile the bootloader explicitly and
visibly (clone the source, set up the MSVC env, run `python waf all`, then
install), and validate on a real Windows machine that (a) the bootloader binary
actually changed and (b) Defender's verdict improved. Tracked separately.

### If a release is still flagged

Submit a false-positive report to Microsoft (free, Defender-only, takes hours to
days):

1. Go to <https://www.microsoft.com/en-us/wdsi/filesubmission>.
2. Sign in, choose **Software developer**, submit the flagged
   `CUFLynx.exe` (in `CUFLynx-windows-x86_64.zip`), and mark it as an expected
   false positive.
3. Once Microsoft reclassifies the hash, Defender stops flagging **that build**.
   A new release has a new hash and may need re-submitting until the binary is
   signed.

### The durable fix: code signing

The only reliable, cross-vendor, cross-release fix is **Authenticode signing**.
Best current value is **Azure Trusted Signing** (~$10/month, cloud-based, no
hardware token, CI-friendly, Microsoft-trusted). Requires identity verification.
Once a cert is available, add a `signtool sign` step to the Windows build after
`Build executable`. Not yet set up — tracked separately.

## macOS

Not notarized (`codesign_identity=None`). A downloaded build is Gatekeeper-
quarantined; users right-click → Open or `xattr -d com.apple.quarantine`. See the
main README. Deployment target is pinned via `MACOSX_DEPLOYMENT_TARGET=11.0` in
`release.yml`.

## MPI: it must be MPICH, not OpenMPI

The bundle brings its own MPI — the pip `mpich` wheel, via the `[analysis]`
extra — and that is not interchangeable with a system OpenMPI. MPICH is a single
shared library. **OpenMPI loads its MCA components as separate plugins** from
`<prefix>/lib/openmpi/*.so`, and PyInstaller does not collect them, so inside the
bundle `MPI_Init` never completes and the first simulation dies with

```
*** The MPI_Comm_dup() function was called before MPI_INIT was invoked.
*** Local abort before MPI_INIT completed
```

The trap is that the same OpenMPI works perfectly when running from source, so a
developer sees nothing wrong until the built app is run — which is exactly how
#330 was reported: a local build failed while the downloaded one worked, on the
same version. `scripts/package.py`'s `check_mpi_is_freezable()` now refuses that
build, and `scripts/install.py` points at the wheel rather than at Homebrew.

Verify inside a build with `MPI.Get_library_version()`; it must say MPICH.
