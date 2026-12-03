# First-run bootstrap for Windows x64. The caller runs this only if runtime is absent.
# The package is pinned to a release and verified before extraction or execution.
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$pythonDir = Join-Path $root 'python'
$runtime = Join-Path $pythonDir 'runtime'
$exe = Join-Path $runtime 'python.exe'
$url = 'https://github.com/astral-sh/python-build-standalone/releases/download/20261026/cpython-3.11.18%2B20261026-x86_64-pc-windows-msvc-install_only.tar.gz'
$expected = '75CB501DC11C7B55C6B447C58E4910BCE5B1F609F1017328B4F3A858DFAF5428'
$stage = $null
$lock = $null
try {
    $architecture = if ($env:PROCESSOR_ARCHITEW6432) { $env:PROCESSOR_ARCHITEW6432 } else { $env:PROCESSOR_ARCHITECTURE }
    if (-not [Environment]::Is64BitOperatingSystem -or $architecture -ne 'AMD64') {
        throw 'This bootstrap currently supports Windows x64 only, not ARM64.'
    }
    if (Test-Path -LiteralPath $exe -PathType Leaf) { exit 0 }
    if (Test-Path -LiteralPath $runtime) {
        throw "The runtime folder already exists but python.exe is missing: $runtime. It will not be overwritten. Inspect it before retrying."
    }
    $answer = [System.Windows.Forms.MessageBox]::Show(
        "Bundled Python is missing. Download Python 3.11.18 for Windows x64 (~49 MB) from the pinned python-build-standalone GitHub release?`n`nIt will be installed inside this application folder. Afterwards, the app will separately ask permission to install packages and download the XTTS model.",
        'XTTS Studio - first installation', 'YesNo', 'Question')
    if ($answer -ne [System.Windows.Forms.DialogResult]::Yes) { exit 1 }
    New-Item -ItemType Directory -Path $pythonDir -Force | Out-Null
    $lockPath = Join-Path $pythonDir '.runtime-bootstrap.lock'
    $lock = [IO.File]::Open($lockPath, [IO.FileMode]::OpenOrCreate, [IO.FileAccess]::ReadWrite, [IO.FileShare]::None)
    if (Test-Path -LiteralPath $runtime) { throw 'Runtime appeared during setup; restart the launcher.' }
    $stage = Join-Path $pythonDir ('.runtime-stage-' + [Guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $stage | Out-Null
    $archive = Join-Path $stage 'runtime.tar.gz'
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    Write-Host 'Downloading Python (~49 MB)...'
    Invoke-WebRequest -Uri $url -OutFile $archive -UseBasicParsing
    if ((Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash -ne $expected) {
        throw 'Python archive SHA-256 mismatch. Installation stopped.'
    }
    $tar = Join-Path $env:SystemRoot 'System32\tar.exe'
    if (-not (Test-Path -LiteralPath $tar -PathType Leaf)) { throw 'Windows tar.exe is missing.' }
    & $tar -xzf $archive -C $stage
    if ($LASTEXITCODE -ne 0) { throw "Extraction failed (tar exit $LASTEXITCODE)." }
    $candidate = Join-Path $stage 'python'
    $candidateExe = Join-Path $candidate 'python.exe'
    if (-not (Test-Path -LiteralPath $candidateExe -PathType Leaf)) { throw 'Archive has an unexpected layout.' }
    & $candidateExe -I -c "import sys, struct, tkinter, pip; assert sys.version_info[:2] == (3, 11) and struct.calcsize('P') == 8; r=tkinter.Tk(); r.withdraw(); r.update(); r.destroy()"
    if ($LASTEXITCODE -ne 0) { throw 'Python, pip or Tcl/Tk failed the first check.' }
    if (Test-Path -LiteralPath $runtime) { throw 'Runtime appeared during setup; refusing to overwrite it.' }
    Move-Item -LiteralPath $candidate -Destination $runtime
    & $exe -I -c "import sys, tkinter, pip; assert sys.version_info[:2] == (3, 11); r=tkinter.Tk(); r.withdraw(); r.update(); r.destroy()"
    if ($LASTEXITCODE -ne 0) { throw 'Python failed verification after installation. Inspect the runtime folder; it was not deleted.' }
    Write-Host 'Python installed and verified.'
    exit 0
} catch {
    Write-Error $_ -ErrorAction Continue
    [System.Windows.Forms.MessageBox]::Show("Python setup failed: $($_.Exception.Message)`n`nNo system Python was replaced. Check your connection, free space and application folder permissions.", 'XTTS Studio - setup error', 'OK', 'Error') | Out-Null
    exit 1
} finally {
    if ($stage -and (Test-Path -LiteralPath $stage)) { Remove-Item -LiteralPath $stage -Recurse -Force -ErrorAction SilentlyContinue }
    if ($lock) { $lock.Dispose() }
}
