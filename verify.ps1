$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    $json = Get-Content -Raw .\smoke.py | docker compose exec -T api python -
    if ($LASTEXITCODE) { throw 'API smoke test failed.' }

    $report = $json | ConvertFrom-Json
    $expected = @($report.appointments | Sort-Object campus_id)
    if ($report.result -ne 'passed' -or $expected.Count -ne 4 -or
        ($expected.campus_id -join ',') -ne '1,2,3,4' -or
        @($expected | Where-Object { $_.appointment_id -cnotmatch '^[a-f0-9]{32}$' }).Count) {
        throw 'The smoke test did not return four valid appointment IDs.'
    }

    $ids = ($expected | ForEach-Object { "'$($_.appointment_id)'" }) -join ','
    $query = @"
SELECT campus_id, appointment_id, status FROM appointment WHERE appointment_id IN ($ids);
SELECT GROUP_CONCAT(campus_id ORDER BY campus_id) FROM campus;
SELECT COUNT(*) FROM information_schema.tables WHERE table_schema=DATABASE() AND table_name='user_account';
"@
    $services = 'mysql-central', 'mysql-east', 'mysql-north', 'mysql-south'
    foreach ($row in $expected) {
        $service = $services[$row.campus_id - 1]
        $hasAccounts = [int]($row.campus_id -eq 1)
        $actual = $query | docker compose exec -T $service sh -c 'export MYSQL_PWD=$MYSQL_PASSWORD; exec mysql --batch --skip-column-names -u $MYSQL_USER $MYSQL_DATABASE'
        $ownAppointment = "$($row.campus_id)`t$($row.appointment_id)`t$($row.status)"
        if ($LASTEXITCODE -or ($actual -join '|') -cne "$ownAppointment|1,2,3,4|$hasAccounts") {
            throw "Physical layout verification failed for $service."
        }
        Write-Output "$service campus=$($row.campus_id) status=$($row.status) dictionary=1,2,3,4 account_table=$hasAccounts"
    }
    Write-Output 'V2 verification passed.'
} finally {
    Pop-Location
}
