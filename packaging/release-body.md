Download the file for your OS and unpack it: the app is a folder (on macOS,
`CUFLynx.app`). Start CUFLynx from inside it; the README's "Run it" says how
on each OS. On macOS the `.dmg` is the same app: open it and drag
`CUFLynx.app` onto Applications.

| Download | For |
|---|---|
| `CUFLynx-linux-x86_64.tar.gz` | Linux |
| `CUFLynx-linux-x86_64-full.tar.gz` | Linux, **plus surrogate emulators and the pyMC UQ backend**. Larger, because those pull in torch. Take this one only if you want the Surrogate tab or pyMC sampling without installing your own Python. |
| `CUFLynx-macos-arm64.zip` | macOS, Apple silicon |
| `CUFLynx-macos-x86_64.zip` | macOS, Intel |
| `CUFLynx-macos-arm64.dmg` | macOS, Apple silicon, as a disk image |
| `CUFLynx-macos-x86_64.dmg` | macOS, Intel, as a disk image |
| `CUFLynx-windows-x86_64.zip` | Windows |

The modelling engine (`libcuflynx`) is bundled, so there is nothing to
install and no directory to set. **Settings -> CA dir** is still there
for developers who want to point the app at their own
`circulatory_autogen` checkout instead.

**Optional:** a C compiler — only the `CVODE_myokit` backend needs one
(Myokit compiles each model to a native extension at run time, which
can't be bundled away). Without it the app shows a warning and you use
the `python` (scipy `solve_ivp`) or `casadi_python` backends, which
need no compiler. Sundials/CVODE and the Python headers *are* bundled.
