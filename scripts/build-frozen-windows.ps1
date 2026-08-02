[CmdletBinding()]
param(
    [string]$Python,
    [string]$EnvironmentPath,
    [string]$DistPath,
    [string]$WorkPath,
    [switch]$RecreateEnvironment,
    [switch]$SkipDependencyInstall,
    [switch]$ValidateOnly,
    [switch]$ValidateDistOnly
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

function Resolve-NormalizedPath {
    param([Parameter(Mandatory = $true)][string]$Path)

    return [System.IO.Path]::GetFullPath($Path)
}

function Assert-FileExists {
    param(
        [Parameter(Mandatory = $true)][string]$Path,
        [Parameter(Mandatory = $true)][string]$Description
    )

    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) {
        throw "$Description not found at '$Path'."
    }
}

function Assert-DirectoryExists {
    param(
        [Parameter(Mandatory = $true)][string]$Path,
        [Parameter(Mandatory = $true)][string]$Description
    )

    if (-not (Test-Path -LiteralPath $Path -PathType Container)) {
        throw "$Description not found at '$Path'."
    }
}

function Assert-NonEmptyFile {
    param(
        [Parameter(Mandatory = $true)][string]$Path,
        [Parameter(Mandatory = $true)][string]$Description
    )

    Assert-FileExists -Path $Path -Description $Description
    $fileInfo = Get-Item -LiteralPath $Path
    if ($fileInfo.Length -le 0) {
        throw "$Description at '$Path' is empty."
    }
}

function Assert-WindowsPortableExecutable {
    param(
        [Parameter(Mandatory = $true)][string]$Path,
        [Parameter(Mandatory = $true)][string]$Description
    )

    Assert-NonEmptyFile -Path $Path -Description $Description

    $stream = [System.IO.File]::OpenRead($Path)
    try {
        if ($stream.Length -lt 2) {
            throw "$Description at '$Path' is too small to be a valid Windows executable."
        }

        $first = $stream.ReadByte()
        $second = $stream.ReadByte()
        if ($first -ne 0x4D -or $second -ne 0x5A) {
            throw "$Description at '$Path' is not a Windows PE executable (missing MZ header)."
        }
    }
    finally {
        $stream.Dispose()
    }
}

function Assert-OneFolderBundleLayout {
    param(
        [Parameter(Mandatory = $true)][string]$BundlePath,
        [Parameter(Mandatory = $true)][string]$BundleExecutable
    )

    Assert-DirectoryExists -Path $BundlePath -Description 'Frozen bundle directory'
    Assert-WindowsPortableExecutable -Path $BundleExecutable -Description 'Frozen executable'

    $topLevelEntries = @(Get-ChildItem -LiteralPath $BundlePath -Force)
    $supportSiblings = @($topLevelEntries | Where-Object { $_.FullName -ne $BundleExecutable })
    if ($supportSiblings.Count -eq 0) {
        throw "Frozen bundle at '$BundlePath' is missing PyInstaller support artifacts next to yugiai-player.exe."
    }

    $supportFiles = @(Get-ChildItem -LiteralPath $BundlePath -Recurse -File -Force | Where-Object { $_.FullName -ne $BundleExecutable })
    if ($supportFiles.Count -eq 0) {
        throw "Frozen bundle at '$BundlePath' contains no PyInstaller support files beyond yugiai-player.exe."
    }

    $emptySupportFiles = @($supportFiles | Where-Object { $_.Length -le 0 } | Sort-Object -Property FullName)
    if ($emptySupportFiles.Count -gt 0) {
        $preview = ($emptySupportFiles | Select-Object -First 5 -ExpandProperty FullName) -join ', '
        throw "Frozen bundle at '$BundlePath' contains empty PyInstaller support files: $preview"
    }
}

function Assert-CommandExists {
    param([Parameter(Mandatory = $true)][string]$Name)

    if (-not (Get-Command -Name $Name -ErrorAction SilentlyContinue)) {
        throw "Required command '$Name' was not found in PATH."
    }
}

function Invoke-ExternalCommand {
    param(
        [Parameter(Mandatory = $true)][string]$Executable,
        [string[]]$Arguments = @(),
        [string]$FailureMessage = "Command failed: $Executable"
    )

    & $Executable @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "$FailureMessage (exit code $LASTEXITCODE)."
    }
}

function Resolve-PythonCommand {
    param([string]$RequestedPython)

    if ($RequestedPython) {
        return @{ Executable = $RequestedPython; Arguments = @() }
    }

    $candidates = @(
        @{ Executable = 'py'; Arguments = @('-3.11') },
        @{ Executable = 'py'; Arguments = @('-3') },
        @{ Executable = 'python'; Arguments = @() },
        @{ Executable = 'python3'; Arguments = @() }
    )

    foreach ($candidate in $candidates) {
        if (-not (Get-Command -Name $candidate.Executable -ErrorAction SilentlyContinue)) {
            continue
        }

        & $candidate.Executable @($candidate.Arguments + @('-c', 'import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)'))
        if ($LASTEXITCODE -eq 0) {
            return $candidate
        }
    }

    throw 'Python 3.11+ is required. Install it and ensure either py, python, or python3 is available in PATH, or pass -Python explicitly.'
}

function Get-VenvPythonPath {
    param([Parameter(Mandatory = $true)][string]$VirtualEnvironmentPath)

    $windowsPython = Join-Path $VirtualEnvironmentPath 'Scripts/python.exe'
    if (Test-Path -LiteralPath $windowsPython -PathType Leaf) {
        return $windowsPython
    }

    $posixPython = Join-Path $VirtualEnvironmentPath 'bin/python'
    if (Test-Path -LiteralPath $posixPython -PathType Leaf) {
        return $posixPython
    }

    throw "Virtual environment Python executable not found under '$VirtualEnvironmentPath'."
}

$repoRoot = Resolve-NormalizedPath (Join-Path $PSScriptRoot '..')
$specPath = Resolve-NormalizedPath (Join-Path $repoRoot 'packaging/windows/yugiai-player.spec')
$entrypointPath = Resolve-NormalizedPath (Join-Path $repoRoot 'src/cli/frozen_main.py')
$pyprojectPath = Resolve-NormalizedPath (Join-Path $repoRoot 'pyproject.toml')

if (-not $EnvironmentPath) {
    $EnvironmentPath = Join-Path $repoRoot 'build/windows-freeze/venv'
}
if (-not $DistPath) {
    $DistPath = Join-Path $repoRoot 'dist/windows-frozen'
}
if (-not $WorkPath) {
    $WorkPath = Join-Path $repoRoot 'build/windows-freeze/pyinstaller'
}

$EnvironmentPath = Resolve-NormalizedPath $EnvironmentPath
$DistPath = Resolve-NormalizedPath $DistPath
$WorkPath = Resolve-NormalizedPath $WorkPath
$bundlePath = Join-Path $DistPath 'yugiai-player'
$bundleExecutable = Join-Path $bundlePath 'yugiai-player.exe'

Assert-FileExists -Path $pyprojectPath -Description 'Project metadata file'
Assert-FileExists -Path $specPath -Description 'PyInstaller spec file'
Assert-FileExists -Path $entrypointPath -Description 'Frozen entrypoint'

$pythonCommand = Resolve-PythonCommand -RequestedPython $Python
Assert-CommandExists -Name $pythonCommand.Executable

& $pythonCommand.Executable @($pythonCommand.Arguments + @('-m', 'venv', '--help')) *> $null
if ($LASTEXITCODE -ne 0) {
    throw "Python at '$($pythonCommand.Executable)' does not provide the venv module required for frozen builds."
}

Write-Host "Repo root: $repoRoot"
Write-Host "Packaging environment: $EnvironmentPath"
Write-Host "Dist output: $DistPath"
Write-Host "PyInstaller work path: $WorkPath"
Write-Host "Spec file: $specPath"

if ($ValidateDistOnly) {
    Assert-OneFolderBundleLayout -BundlePath $bundlePath -BundleExecutable $bundleExecutable
    Write-Host "Frozen one-folder bundle validation succeeded at '$bundlePath'."
    exit 0
}

if ($ValidateOnly) {
    Write-Host 'Validation completed successfully.'
    exit 0
}

if ($RecreateEnvironment -and (Test-Path -LiteralPath $EnvironmentPath)) {
    Remove-Item -LiteralPath $EnvironmentPath -Recurse -Force
}

if (-not (Test-Path -LiteralPath $EnvironmentPath)) {
    New-Item -ItemType Directory -Path (Split-Path -Parent $EnvironmentPath) -Force | Out-Null
    Invoke-ExternalCommand -Executable $pythonCommand.Executable -Arguments ($pythonCommand.Arguments + @('-m', 'venv', $EnvironmentPath)) -FailureMessage 'Failed to create packaging virtual environment'
}

$venvPython = Get-VenvPythonPath -VirtualEnvironmentPath $EnvironmentPath

if (-not $SkipDependencyInstall) {
    Push-Location $repoRoot
    try {
        Invoke-ExternalCommand -Executable $venvPython -Arguments @('-m', 'pip', 'install', '--upgrade', 'pip') -FailureMessage 'Failed to upgrade pip in packaging virtual environment'
        Invoke-ExternalCommand -Executable $venvPython -Arguments @('-m', 'pip', 'install', '-e', '.[freeze]') -FailureMessage 'Failed to install yugiai-player freeze dependencies into packaging virtual environment'
    }
    finally {
        Pop-Location
    }
}

Invoke-ExternalCommand -Executable $venvPython -Arguments @('-c', 'import PyInstaller') -FailureMessage 'PyInstaller is not available in the packaging virtual environment; rerun without -SkipDependencyInstall or install the freeze extra'

if (Test-Path -LiteralPath $bundlePath) {
    Remove-Item -LiteralPath $bundlePath -Recurse -Force
}

if (Test-Path -LiteralPath $WorkPath) {
    Remove-Item -LiteralPath $WorkPath -Recurse -Force
}

New-Item -ItemType Directory -Path $DistPath -Force | Out-Null
New-Item -ItemType Directory -Path (Split-Path -Parent $WorkPath) -Force | Out-Null

Push-Location $repoRoot
try {
    Invoke-ExternalCommand -Executable $venvPython -Arguments @(
        '-m',
        'PyInstaller',
        '--noconfirm',
        '--clean',
        '--distpath',
        $DistPath,
        '--workpath',
        $WorkPath,
        $specPath
    ) -FailureMessage 'PyInstaller build failed'
}
finally {
    Pop-Location
}

Assert-OneFolderBundleLayout -BundlePath $bundlePath -BundleExecutable $bundleExecutable

Write-Host "Frozen bundle created at '$bundlePath'."
Write-Host "Executable: $bundleExecutable"