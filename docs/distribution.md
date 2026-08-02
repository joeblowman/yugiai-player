# Windows Distribution

This repository currently supports a Windows frozen build as a PyInstaller one-folder artifact. The frozen entrypoint is [src/cli/frozen_main.py](../src/cli/frozen_main.py), and the PyInstaller configuration is [packaging/windows/yugiai-player.spec](../packaging/windows/yugiai-player.spec).

## Build prerequisites

- Windows environment.
- Python 3.11 or newer.
- Project dependencies installed, including the freeze extras from [pyproject.toml](../pyproject.toml).

Recommended build setup:

```powershell
python -m pip install -e .[freeze]
```

## Build output

Build the supported Windows artifact with the repository build script:

```powershell
pwsh ./scripts/build-frozen-windows.ps1
```

The supported output is the one-folder directory at `dist/windows-frozen/yugiai-player/` under the repository root. The expected executable path inside that folder is `dist/windows-frozen/yugiai-player/yugiai-player.exe`.

If you invoke PyInstaller directly with the spec file, its raw defaults may differ. For repository packaging and staging work, treat `dist/windows-frozen/yugiai-player/` as the supported source artifact and preserve paths relative to `yugiai-player.exe`.

## Supported artifact shape

The supported first-pass artifact is a directory rooted at `dist/windows-frozen/yugiai-player/`.

Minimum layout:

```text
dist/
  windows-frozen/
    yugiai-player/
      yugiai-player.exe
      ...PyInstaller support files...
```

Runtime host binaries are expected to be staged relative to `yugiai-player.exe`. The frozen wrapper will look for the EDOPro binary in this order:

1. `dist/windows-frozen/yugiai-player/ygopro.exe`
2. `dist/windows-frozen/yugiai-player/ygopro`
3. `dist/windows-frozen/yugiai-player/ProjectIgnis/ygopro.exe`
4. `dist/windows-frozen/yugiai-player/ProjectIgnis/ygopro`
5. the same paths under PyInstaller's runtime extraction directory

## Runtime assumptions

The frozen entrypoint currently makes these Windows-oriented assumptions:

- It changes the process working directory to the directory containing `yugiai-player.exe`.
- It sets `YUGIAI_RUNTIME_DIR` to PyInstaller's runtime directory when `_MEIPASS` is present, otherwise to the executable directory.
- It writes runtime state to `%LOCALAPPDATA%\yugiai-player` when `LOCALAPPDATA` is available.
- It sets `YUGIAI_OUTPUT_DIR` to that output directory and `YUGIAI_LOG_FILE` to `%LOCALAPPDATA%\yugiai-player\logs\yugiai-player.log`.
- It redirects stdout and stderr to the log file before delegating to the main CLI.
- If `YUGIAI_EDOPRO_BINARY` is already set, the wrapper leaves it unchanged.

These assumptions are the current contract for later Windows packaging and staging tasks.