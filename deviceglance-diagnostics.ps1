$ErrorActionPreference = "Stop"

$scriptRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$pythonLauncher = Get-Command py -ErrorAction SilentlyContinue

if ($null -ne $pythonLauncher) {
    & $pythonLauncher.Source -3 "$scriptRoot\Debug.py"
} else {
    $python = Get-Command python -ErrorAction SilentlyContinue
    if ($null -eq $python) {
        throw "Python 3 was not found. Install Python 3 and try again."
    }
    & $python.Source "$scriptRoot\Debug.py"
}

if ($LASTEXITCODE -ne 0) {
    exit $LASTEXITCODE
}
