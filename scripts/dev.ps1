# Start GENIX Backend (and Frontend if Node.js is available)
$ErrorActionPreference = "Stop"

if (-not (Test-Path ".venv\Scripts\python.exe")) {
    Write-Error "Virtual environment .venv not found. Run: python -m venv .venv; .\.venv\Scripts\pip.exe install -r backend\requirements.txt; .\.venv\Scripts\pip.exe install -e .\backend"
}

Write-Host "Starting GENIX FastAPI backend on http://localhost:8000 ..."
Start-Process -FilePath ".\.venv\Scripts\python.exe" -ArgumentList "-m", "genix", "serve", "--host", "0.0.0.0", "--port", "8000" -NoNewWindow

if (Get-Command npm -ErrorAction SilentlyContinue) {
    Write-Host "Starting GENIX Next.js frontend on http://localhost:3000 ..."
    Push-Location frontend
    npm run dev
    Pop-Location
} else {
    Write-Host "Node.js/npm not found in PATH. Backend API docs available at http://localhost:8000/docs"
}
