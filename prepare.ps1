$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$envFile = Join-Path $root '.env'
$utf8 = [Text.UTF8Encoding]::new($false)

function New-Secret {
    $bytes = New-Object byte[] 24
    $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
    try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
    return [BitConverter]::ToString($bytes).Replace('-', '').ToLowerInvariant()
}

if (!(Test-Path -LiteralPath $envFile)) {
    $settings = foreach ($key in 'MYSQL_ROOT_PASSWORD', 'MYSQL_APP_PASSWORD', 'PROXY_PASSWORD', 'APP_SECRET', 'DEMO_PASSWORD') {
        "$key=$(New-Secret)"
    }
    [IO.File]::WriteAllLines($envFile, [string[]]$settings, $utf8)
}

$values = ConvertFrom-StringData (Get-Content -LiteralPath $envFile -Raw)
foreach ($key in 'MYSQL_ROOT_PASSWORD', 'MYSQL_APP_PASSWORD', 'PROXY_PASSWORD', 'APP_SECRET', 'DEMO_PASSWORD') {
    if ($values[$key] -cnotmatch '^[a-f0-9]{48}$') { throw "Invalid setting in .env: $key" }
}
$conf = Join-Path $root 'proxy/conf'
New-Item -ItemType Directory -Path $conf -Force | Out-Null
foreach ($name in 'global', 'database-hospital') {
    $contents = [IO.File]::ReadAllText((Join-Path $root "proxy/$name.yaml.in"))
    foreach ($key in 'PROXY_PASSWORD', 'MYSQL_APP_PASSWORD') {
        $contents = $contents.Replace("@$key@", $values[$key])
    }
    [IO.File]::WriteAllText((Join-Path $conf "$name.yaml"), $contents, $utf8)
}
