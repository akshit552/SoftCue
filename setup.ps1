$ErrorActionPreference = "Stop"
Set-Location -LiteralPath $PSScriptRoot

$venvPython = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $venvPython)) {
    Write-Host "Creating the SoftCue Python environment..."
    $pyCmd = $null
    if (Get-Command py -ErrorAction SilentlyContinue) {
        foreach ($ver in @("-3.14", "-3.13")) {
            & py $ver --version *> $null
            if ($LASTEXITCODE -eq 0) {
                $pyCmd = @("py", $ver)
                break
            }
        }
    }
    if (-not $pyCmd) {
        $pyCmd = @("python")
    }

    if ($pyCmd.Count -eq 2) {
        & $pyCmd[0] $pyCmd[1] -m venv .venv --system-site-packages
    } else {
        & $pyCmd[0] -m venv .venv --system-site-packages
    }
    if ($LASTEXITCODE -ne 0) {
        throw "Could not create the Python environment."
    }
}

Write-Host "Checking pip..."
& $venvPython -m ensurepip --upgrade
if ($LASTEXITCODE -ne 0) {
    throw "Could not initialize pip in the SoftCue environment."
}

Write-Host "Updating pip..."
& $venvPython -m pip install --upgrade pip
if ($LASTEXITCODE -ne 0) {
    throw "Could not update pip."
}

Write-Host "Checking CUDA-enabled PyTorch..."
& $venvPython -c "import torch, torchvision; assert torch.cuda.is_available()"
if ($LASTEXITCODE -ne 0) {
    Write-Host "CUDA PyTorch was not found; installing CUDA PyTorch now..."
    & $venvPython -m pip install `
        torch torchvision `
        --index-url https://download.pytorch.org/whl/cu126
    if ($LASTEXITCODE -ne 0) {
        throw "Could not install CUDA-enabled PyTorch."
    }
}

Write-Host "Installing SoftCue..."
& $venvPython -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) {
    throw "Could not install SoftCue dependencies."
}
& $venvPython -m pip install -e .
if ($LASTEXITCODE -ne 0) {
    throw "Could not install the SoftCue package."
}

Write-Host "Downloading the local vision models..."
& $venvPython -m softcue.model_setup
if ($LASTEXITCODE -ne 0) {
    throw "Could not download one or more local models."
}

Write-Host ""
Write-Host "Setup complete. Start the app with .\run.ps1"
