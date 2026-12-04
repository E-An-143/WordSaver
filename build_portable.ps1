$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot

uv sync --locked --group build
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

uv run --locked --group build python -m PyInstaller `
    --noconfirm --clean --onedir --windowed --name DocxWash `
    --paths . --collect-data docx --add-data 'app/static:app/static' `
    --collect-data webview --hidden-import webview.platforms.winforms `
    --hidden-import webview.platforms.edgechromium --hidden-import uvicorn.loops.asyncio `
    --hidden-import uvicorn.protocols.http.h11_impl --hidden-import uvicorn.lifespan.on `
    app/launcher.py
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "Portable directory: $PSScriptRoot\dist\DocxWash"
