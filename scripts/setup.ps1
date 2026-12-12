# All tools, caches, dependencies and application data remain under this folder.
$ErrorActionPreference = 'Stop'
$taskRoot = [System.IO.Path]::GetFullPath((Split-Path -Parent $PSScriptRoot))
Set-Location -LiteralPath $taskRoot
$env:TEMP = Join-Path $taskRoot '.cache\temp'
$env:TMP = $env:TEMP
$env:UV_CACHE_DIR = Join-Path $taskRoot '.cache\uv'
$env:PIP_CACHE_DIR = Join-Path $taskRoot '.cache\pip'
$env:UV_PYTHON_INSTALL_DIR = Join-Path $taskRoot 'runtime'
$env:UV_PYTHON_BIN_DIR = Join-Path $taskRoot 'tools\python-bin'
$env:PYTHONPYCACHEPREFIX = Join-Path $taskRoot '.cache\pycache'
$env:PYTHONNOUSERSITE = '1'
foreach ($taskDir in @('downloads', 'tools', 'runtime', '.cache\temp', 'models', 'data', 'reports', 'logs')) {
    New-Item -ItemType Directory -Force -Path (Join-Path $taskRoot $taskDir) | Out-Null
}
$taskUv = Join-Path $taskRoot 'tools\uv\uv.exe'
if (-not (Test-Path -LiteralPath $taskUv)) {
    $taskArchive = Join-Path $taskRoot 'downloads\uv-windows.zip'
    if (-not (Test-Path -LiteralPath $taskArchive)) {
        $taskRelease = Invoke-RestMethod -Uri 'https://api.github.com/repos/astral-sh/uv/releases/tags/0.13.10'
        $taskAsset = $taskRelease.assets | Where-Object { $_.name -eq 'uv-x86_64-pc-windows-msvc.zip' }
        Invoke-WebRequest -Uri $taskAsset.browser_download_url -OutFile $taskArchive -UseBasicParsing
    }
    Expand-Archive -LiteralPath $taskArchive -DestinationPath (Join-Path $taskRoot 'tools\uv') -Force
}
$taskPython = Join-Path $taskRoot 'runtime\cpython-3.11.18-windows-x86_64-none\python.exe'
if (-not (Test-Path -LiteralPath $taskPython)) {
    & $taskUv python install '3.11.18'
    if ($LASTEXITCODE -ne 0) { throw 'Local Python installation failed.' }
}
$taskEnvironmentPython = Join-Path $taskRoot '.venv\Scripts\python.exe'
$taskEnvironmentValid = $false
if (Test-Path -LiteralPath $taskEnvironmentPython) {
    & $taskEnvironmentPython -c "import sys; print('Existing environment:', sys.version.split()[0])"
    $taskEnvironmentValid = ($LASTEXITCODE -eq 0)
}
if (-not $taskEnvironmentValid) {
    # uv may clear ONLY this verified project-local virtual environment.
    $taskEnvironment = [System.IO.Path]::GetFullPath((Join-Path $taskRoot '.venv'))
    if (-not $taskEnvironment.StartsWith($taskRoot + '\', [System.StringComparison]::OrdinalIgnoreCase)) {
        throw 'Virtual environment path is outside the project.'
    }
    & $taskUv venv $taskEnvironment --python $taskPython --seed --clear
    if ($LASTEXITCODE -ne 0) { throw 'Virtual environment creation failed.' }
}
$taskWheelhouse = Join-Path $taskRoot 'downloads\wheels'
if (Test-Path -LiteralPath (Join-Path $taskWheelhouse 'SHA256SUMS.txt')) {
    & $taskUv pip sync requirements.lock --python $taskEnvironmentPython --no-index --find-links $taskWheelhouse --require-hashes
} else {
    & $taskUv pip sync requirements.lock --python $taskEnvironmentPython --index 'https://download.pytorch.org/whl/cpu' --index-strategy unsafe-best-match --require-hashes
}
if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed.' }
& $taskEnvironmentPython scripts\prepare_assets.py
if ($LASTEXITCODE -ne 0) { throw 'Model preparation failed.' }
& $taskEnvironmentPython scripts\verify.py
if ($LASTEXITCODE -ne 0) { throw 'Verification failed.' }
Write-Host 'Ready. Start the application using Launch.cmd.'
