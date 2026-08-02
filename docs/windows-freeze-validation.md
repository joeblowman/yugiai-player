# Windows Frozen EXE Validation Checklist

Use this checklist immediately after producing the one-folder Windows frozen artifact.

Scope for this checklist:
- Validate direct launch behavior from `dist/windows-frozen/yugiai-player/yugiai-player.exe`.
- Validate logging and runtime output contract.
- Do not include ProjectIgnis staging or packaging flow checks.

## Run metadata

- Date:
- Validator:
- Branch/commit:
- Python/PyInstaller versions used for build:
- Artifact path: `dist/windows-frozen/yugiai-player/`

## Preconditions

- [ ] Artifact directory exists: `dist/windows-frozen/yugiai-player/`
- [ ] Executable exists: `dist/windows-frozen/yugiai-player/yugiai-player.exe`
- [ ] Host binary copied next to executable for direct launch smoke:
  - `dist/windows-frozen/yugiai-player/ygopro.exe`

## Smoke checks (direct EXE launch only)

Run all commands from repo root on Windows PowerShell.

1. Clean previous runtime outputs.

```powershell
Remove-Item -Recurse -Force "$env:LOCALAPPDATA\yugiai-player" -ErrorAction SilentlyContinue
```

- [ ] Command succeeded (or path did not exist).

2. Launch frozen executable directly.

```powershell
& .\dist\windows-frozen\yugiai-player\yugiai-player.exe
```

- [ ] Process starts without Windows crash dialog.
- [ ] Process reaches expected CLI runtime behavior (exits cleanly, waits for input, or continues as expected by current build intent).

3. Verify log file was created by the wrapper.

```powershell
Test-Path "$env:LOCALAPPDATA\yugiai-player\logs\yugiai-player.log"
```

- [ ] Returns `True`.

4. Verify the log file is writable and non-empty.

```powershell
Get-Item "$env:LOCALAPPDATA\yugiai-player\logs\yugiai-player.log" | Select-Object Length
```

- [ ] Length is greater than `0`.

5. Verify wrapper/runtime markers in log output.

```powershell
Get-Content "$env:LOCALAPPDATA\yugiai-player\logs\yugiai-player.log" -Tail 80
```

- [ ] Log tail shows startup activity from frozen entrypoint and delegated CLI startup path.
- [ ] No immediate fatal traceback at startup.

6. Verify direct host-binary resolution behavior.

```powershell
Select-String -Path "$env:LOCALAPPDATA\yugiai-player\logs\yugiai-player.log" -Pattern "ygopro.exe|YUGIAI_EDOPRO_BINARY|edopro"
```

- [ ] Output indicates host binary resolution from the executable directory path.
- [ ] No "binary not found" startup failure when `ygopro.exe` is present beside the EXE.

## Manual failure-injection checks

Run these checks against a disposable copy so the supported source artifact remains intact.

```powershell
Copy-Item -Recurse -Force .\dist\windows-frozen\yugiai-player .\dist\windows-frozen\yugiai-player-fi
```

- [ ] Disposable copy created: `dist/windows-frozen/yugiai-player-fi/`

1. Invalid EXE path (launcher/config typo simulation).

```powershell
& .\dist\windows-frozen\yugiai-player-fi\does-not-exist.exe
```

- [ ] PowerShell reports the executable path does not exist.

2. Removed support file (packaging corruption simulation).

```powershell
$fi = ".\dist\windows-frozen\yugiai-player-fi"
$support = Get-ChildItem $fi -File | Where-Object { $_.Name -ne "yugiai-player.exe" -and $_.Name -notlike "ygopro*" } | Select-Object -First 1
Rename-Item $support.FullName "$($support.Name).bak"
& "$fi\yugiai-player.exe"
Rename-Item "$($support.FullName).bak" $support.Name
```

- [ ] Process fails to start cleanly (non-zero exit, startup error, or immediate crash dialog).
- [ ] Failure is observable and reproducible while the support file is missing.

3. Bad deck path (invalid launcher Deck/DeckFile value).

```powershell
& .\dist\windows-frozen\yugiai-player-fi\yugiai-player.exe "DeckFile=C:\not-real\missing.ydk"
Get-Content "$env:LOCALAPPDATA\yugiai-player\logs\yugiai-player.log" -Tail 80
```

- [ ] Launch exits non-zero.
- [ ] Log includes `invalid deck path provided by launcher`.

4. Self-host binary discovery failure (missing bundled ygopro binary).

```powershell
$fi = ".\dist\windows-frozen\yugiai-player-fi"
Remove-Item "$fi\ygopro.exe" -ErrorAction SilentlyContinue
Remove-Item "$fi\ygopro" -ErrorAction SilentlyContinue
Remove-Item "$fi\ProjectIgnis\ygopro.exe" -ErrorAction SilentlyContinue
Remove-Item "$fi\ProjectIgnis\ygopro" -ErrorAction SilentlyContinue
& "$fi\yugiai-player.exe" "Host=self"
Get-Content "$env:LOCALAPPDATA\yugiai-player\logs\yugiai-player.log" -Tail 80
```

- [ ] Launch exits non-zero.
- [ ] Log includes `missing bundled host binary for self-host startup`.

## Concurrency validation (two independent launches)

Use these steps to verify two frozen-wrapper processes can launch concurrently without runtime-path cross-contamination.

1. Prepare two disposable copies.

```powershell
Copy-Item -Recurse -Force .\dist\windows-frozen\yugiai-player .\dist\windows-frozen\yugiai-player-conc-a
Copy-Item -Recurse -Force .\dist\windows-frozen\yugiai-player .\dist\windows-frozen\yugiai-player-conc-b
```

- [ ] Both copies exist.

2. Launch both copies concurrently in separate PowerShell jobs with isolated output roots.

```powershell
$outA = Join-Path $env:TEMP "yugiai-player-conc-a"
$outB = Join-Path $env:TEMP "yugiai-player-conc-b"

$jobA = Start-Job -ScriptBlock {
  param($output)
  $env:LOCALAPPDATA = $output
  & .\dist\windows-frozen\yugiai-player-conc-a\yugiai-player.exe "Host=127.0.0.1" "Port=7911"
} -ArgumentList $outA

$jobB = Start-Job -ScriptBlock {
  param($output)
  $env:LOCALAPPDATA = $output
  & .\dist\windows-frozen\yugiai-player-conc-b\yugiai-player.exe "Host=127.0.0.1" "Port=7911"
} -ArgumentList $outB

Wait-Job $jobA, $jobB | Out-Null
Receive-Job $jobA, $jobB
```

- [ ] Both processes start (no immediate Windows crash dialog).
- [ ] Neither launch blocks or prevents the other from starting.

3. Verify isolated logs and runtime markers for each launch.

```powershell
$logA = Join-Path $outA "yugiai-player\logs\yugiai-player.log"
$logB = Join-Path $outB "yugiai-player\logs\yugiai-player.log"

Test-Path $logA
Test-Path $logB
Get-Content $logA -Tail 40
Get-Content $logB -Tail 40
```

- [ ] Both log files exist and are non-empty.
- [ ] Each log shows normal frozen-wrapper startup markers.
- [ ] No cross-path contamination (each process writes only to its own output root).

## Result

- [ ] PASS: all checklist items completed.
- [ ] FAIL: one or more checklist items failed.

## Notes / evidence

- Attach key log excerpts:
- Deviations from expected behavior:
- Follow-up issue/task IDs: