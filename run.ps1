$ErrorActionPreference = "Stop"
Set-Location -LiteralPath $PSScriptRoot
$env:GLOG_minloglevel = "2"
$env:TF_CPP_MIN_LOG_LEVEL = "3"
$env:ABSL_MIN_LOG_LEVEL = "2"
$env:HF_HUB_DISABLE_PROGRESS_BARS = "1"
$env:TRANSFORMERS_NO_ADVISORY_WARNINGS = "1"

$venvPython = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $venvPython)) {
    throw "SoftCue is not set up yet. Run .\setup.ps1 first."
}

& $venvPython -m softcue
