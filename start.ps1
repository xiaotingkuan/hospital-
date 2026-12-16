$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    & docker info --format '{{.ServerVersion}}'
    if ($LASTEXITCODE) { throw 'Docker Engine is not available.' }
    & "$PSScriptRoot/prepare.ps1"
    & docker compose up --build -d
    if ($LASTEXITCODE) { throw 'Docker Compose startup failed.' }

    $ready = $false
    for ($attempt = 0; $attempt -lt 60; $attempt++) {
        try {
            $result = Invoke-RestMethod 'http://127.0.0.1:28000/health' -TimeoutSec 3
            if ($result.status -eq 'ok') {
                $ready = $true
                break
            }
        } catch {
            Start-Sleep -Seconds 2
        }
    }
    if (!$ready) {
        & docker compose logs --tail 40
        throw 'API, Proxy, or a data source did not become ready.'
    }
    & docker compose exec -T api flask --app app seed-demo
    if ($LASTEXITCODE) { throw 'The demo accounts could not be seeded.' }
    Write-Output 'Hospital API ready at http://127.0.0.1:28000'
} finally {
    Pop-Location
}
