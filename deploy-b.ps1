param([string]$EnrollmentPath = (Join-Path $PSScriptRoot 'b-enrollment.json'))

$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$enrollment = Get-Content -LiteralPath $EnrollmentPath -Raw | ConvertFrom-Json
if (!$enrollment.campus2_password -or !$enrollment.campus4_password) { throw 'Missing database credentials.' }
$tailscale = Get-Command tailscale -ErrorAction SilentlyContinue
if (!$tailscale) {
    winget install --id Tailscale.Tailscale -e --accept-package-agreements --accept-source-agreements
    if ($LASTEXITCODE) { throw 'Tailscale installation failed.' }
    $tailscale = Get-Item 'C:\Program Files\Tailscale\tailscale.exe' -ErrorAction Stop
}
$command = if ($tailscale.Source) { $tailscale.Source } else { $tailscale.FullName }
$status = (& $command status --json | Out-String) | ConvertFrom-Json
if ($status.BackendState -ne 'Running') {
    if (!$enrollment.auth_key) { throw 'Missing one-time Tailscale enrollment key.' }
    & $command up --hostname=hospital-b "--auth-key=$($enrollment.auth_key)"
    if ($LASTEXITCODE) { throw 'Tailscale enrollment failed.' }
}
$status = (& $command status --json | Out-String) | ConvertFrom-Json
if ($status.Self.HostName -ne 'hospital-b' -or $status.Self.Tags -notcontains 'tag:hospital-b') {
    throw 'This device must be enrolled as hospital-b with tag:hospital-b.'
}
$address = (& $command ip -4 | Select-Object -First 1).Trim()
if (!$address) { throw 'Tailscale has no IPv4 address.' }
$envPath = Join-Path $PSScriptRoot '.env.remote-b'
$settings = @{}
if (Test-Path -LiteralPath $envPath) {
    foreach ($line in Get-Content -LiteralPath $envPath) {
        if ($line -match '^([^=]+)=(.*)$') { $settings[$Matches[1]] = $Matches[2] }
    }
}
foreach ($campus in 2,4) {
    $key = "CAMPUS${campus}_APP_PASSWORD"
    $password = if ($campus -eq 2) { $enrollment.campus2_password } else { $enrollment.campus4_password }
    if ($password -notmatch '^[a-f0-9]{48}$') { throw "Invalid password format for campus $campus" }
    if ($settings.ContainsKey($key) -and $settings[$key] -cne $password) { throw "Existing campus $campus password differs." }
    $settings[$key] = $password
    $rootKey = "CAMPUS${campus}_ROOT_PASSWORD"
    if (!$settings[$rootKey]) {
        $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
        try {
            $bytes = New-Object byte[] 24
            $rng.GetBytes($bytes)
            $settings[$rootKey] = [BitConverter]::ToString($bytes).Replace('-', '').ToLowerInvariant()
        } finally { $rng.Dispose() }
    }
}
$settings['DB_BIND_IP'] = $address
$settings['CAMPUS2_DB_PORT'] = '23362'
$settings['CAMPUS4_DB_PORT'] = '23364'
[IO.File]::WriteAllLines($envPath, [string[]]($settings.GetEnumerator() | ForEach-Object { "$($_.Key)=$($_.Value)" }), [Text.UTF8Encoding]::new($false))
docker compose --env-file $envPath -f remote-b.compose.yaml up -d --wait
if ($LASTEXITCODE) { throw 'Database deployment failed.' }
docker compose --env-file $envPath -f remote-b.compose.yaml ps
