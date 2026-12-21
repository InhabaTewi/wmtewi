param(
    [int]$Samples = 61,
    [int]$IntervalSeconds = 30,
    [string]$OutputPath = "WMTEWI-R12-C-22-GPU-SOAK.json",
    [switch]$SelfTest
)

$ErrorActionPreference = "Stop"

function ConvertTo-NullableInteger {
    param(
        [AllowNull()][string]$Value,
        [Parameter(Mandatory = $true)][string]$Field
    )

    if ($null -eq $Value -or $Value.Trim() -match "^(N/A|NA|Not Supported)$") {
        return $null
    }

    $parsed = 0
    if (-not [int]::TryParse($Value.Trim(), [ref]$parsed)) {
        throw "Invalid integer reported for $Field"
    }
    return $parsed
}

function ConvertFrom-GpuCsvLine {
    param(
        [Parameter(Mandatory = $true)][string]$Line,
        [Parameter(Mandatory = $true)][int]$Sample,
        [Parameter(Mandatory = $true)][string]$TimestampUtc,
        [Parameter(Mandatory = $true)][double]$ElapsedSeconds
    )

    $row = ConvertFrom-Csv -InputObject $Line -Header @(
        "gpu_index", "gpu_name", "memory_total_mib", "memory_used_mib",
        "memory_free_mib", "utilization_percent", "temperature_c"
    )
    if ($null -eq $row -or [string]::IsNullOrWhiteSpace($row.gpu_name)) {
        throw "nvidia-smi returned an empty GPU row at sample $Sample"
    }

    return [pscustomobject]@{
        sample = $Sample
        timestamp_utc = $TimestampUtc
        elapsed_seconds = $ElapsedSeconds
        gpu_index = ConvertTo-NullableInteger $row.gpu_index "gpu_index"
        gpu_name = [string]$row.gpu_name.Trim()
        memory_total_mib = ConvertTo-NullableInteger $row.memory_total_mib "memory_total_mib"
        memory_used_mib = ConvertTo-NullableInteger $row.memory_used_mib "memory_used_mib"
        memory_free_mib = ConvertTo-NullableInteger $row.memory_free_mib "memory_free_mib"
        utilization_percent = ConvertTo-NullableInteger $row.utilization_percent "utilization_percent"
        temperature_c = ConvertTo-NullableInteger $row.temperature_c "temperature_c"
    }
}

function New-TelemetryDocument {
    param(
        [Parameter(Mandatory = $true)][System.Collections.Generic.List[object]]$Records,
        [Parameter(Mandatory = $true)][string]$StartedAtUtc,
        [Parameter(Mandatory = $true)][int]$Interval,
        [Parameter(Mandatory = $true)][double]$DurationSeconds
    )

    $recordArray = $Records.ToArray()
    return [pscustomobject]@{
        schema_version = 1
        status = "PASS"
        source = "nvidia-smi"
        started_at_utc = $StartedAtUtc
        ended_at_utc = [DateTime]::UtcNow.ToString("o")
        sample_count = $recordArray.Count
        interval_seconds = $Interval
        duration_seconds = $DurationSeconds
        samples = $recordArray
    }
}

function Write-JournalRecord {
    param(
        [Parameter(Mandatory = $true)][System.IO.StreamWriter]$Writer,
        [Parameter(Mandatory = $true)][System.IO.FileStream]$Stream,
        [Parameter(Mandatory = $true)][object]$Record
    )

    $line = ConvertTo-Json -InputObject $Record -Depth 4 -Compress
    $Writer.WriteLine($line)
    $Writer.Flush()
    $Stream.Flush($true)
}

function Invoke-SelfTest {
    $records = New-Object "System.Collections.Generic.List[object]"
    $sampleTime = [DateTime]::UtcNow.ToString("o")
    $syntheticLine = "0, NVIDIA GeForce RTX 5090, 32768, 21000, 11768, N/A, 33"
    for ($index = 1; $index -le 61; $index++) {
        $records.Add((ConvertFrom-GpuCsvLine $syntheticLine $index $sampleTime ([double]($index - 1) * 30)))
    }

    $legacyFailureType = $null
    try {
        $legacyArray = @($records)
    }
    catch {
        $legacyFailureType = $_.Exception.GetType().FullName
    }

    $document = New-TelemetryDocument $records $sampleTime 30 1800
    $json = ConvertTo-Json -InputObject $document -Depth 6
    $roundTrip = ConvertFrom-Json -InputObject $json
    if ($roundTrip.sample_count -ne 61 -or @($roundTrip.samples).Count -ne 61) {
        throw "JSON round-trip changed the sample count"
    }
    if ($roundTrip.samples[0].utilization_percent -ne $null) {
        throw "N/A telemetry was not preserved as null"
    }

    $journalPath = Join-Path ([System.IO.Path]::GetTempPath()) ("wmtewi-r12c22-" + [Guid]::NewGuid().ToString("N") + ".jsonl")
    $stream = [System.IO.File]::Open(
        $journalPath,
        [System.IO.FileMode]::CreateNew,
        [System.IO.FileAccess]::Write,
        [System.IO.FileShare]::Read
    )
    $writer = New-Object System.IO.StreamWriter($stream, (New-Object System.Text.UTF8Encoding($false)))
    try {
        Write-JournalRecord $writer $stream $records[0]
        $journalRows = @(Get-Content -LiteralPath $journalPath -Encoding UTF8)
        if ($journalRows.Count -ne 1 -or (ConvertFrom-Json -InputObject $journalRows[0]).sample -ne 1) {
            throw "Incremental journal was not readable before finalization"
        }
    }
    finally {
        $writer.Dispose()
        $stream.Dispose()
        Remove-Item -LiteralPath $journalPath -Force
    }

    [pscustomobject]@{
        status = "PASS"
        source_samples = 61
        serialized_samples = @($roundTrip.samples).Count
        safe_conversion = "List.ToArray()"
        legacy_array_expression_exception = $legacyFailureType
        journal_rows_read_before_finalization = 1
        nvidia_smi_was_not_called = $true
    } | ConvertTo-Json -Compress
}

if ($SelfTest) {
    Invoke-SelfTest
    exit 0
}

if ($Samples -lt 2 -or $IntervalSeconds -lt 1 -or $IntervalSeconds -gt 300) {
    throw "Use at least two samples and an interval from 1 to 300 seconds"
}

$OutputPath = [System.IO.Path]::GetFullPath($OutputPath)
$journalPath = "$OutputPath.jsonl"
$temporaryPath = "$OutputPath.tmp"
foreach ($path in @($OutputPath, $journalPath, $temporaryPath)) {
    if (Test-Path -LiteralPath $path) {
        throw "Refusing to overwrite existing telemetry file: $path"
    }
}

$records = New-Object "System.Collections.Generic.List[object]"
$stream = [System.IO.File]::Open(
    $journalPath,
    [System.IO.FileMode]::CreateNew,
    [System.IO.FileAccess]::Write,
    [System.IO.FileShare]::Read
)
$writer = New-Object System.IO.StreamWriter($stream, (New-Object System.Text.UTF8Encoding($false)))
$startedAtUtc = [DateTime]::UtcNow.ToString("o")
$clock = [System.Diagnostics.Stopwatch]::StartNew()
$sampleCommand = @(
    "--query-gpu=index,name,memory.total,memory.used,memory.free,utilization.gpu,temperature.gpu",
    "--format=csv,noheader,nounits"
)

try {
    for ($index = 1; $index -le $Samples; $index++) {
        $timestampUtc = [DateTime]::UtcNow.ToString("o")
        $elapsedSeconds = $clock.Elapsed.TotalSeconds
        $lines = @(& nvidia-smi @sampleCommand)
        if ($LASTEXITCODE -ne 0) {
            throw "nvidia-smi failed at sample $index with exit code $LASTEXITCODE"
        }
        if ($lines.Count -eq 0) {
            throw "nvidia-smi returned no rows at sample $index"
        }

        $gpuRecords = New-Object "System.Collections.Generic.List[object]"
        foreach ($line in $lines) {
            if (-not [string]::IsNullOrWhiteSpace([string]$line)) {
                $gpuRecords.Add((ConvertFrom-GpuCsvLine ([string]$line) $index $timestampUtc $elapsedSeconds))
            }
        }
        if ($gpuRecords.Count -eq 0) {
            throw "nvidia-smi returned no valid GPU rows at sample $index"
        }

        $sampleRecord = [pscustomobject]@{
            sample = $index
            timestamp_utc = $timestampUtc
            elapsed_seconds = $elapsedSeconds
            gpus = $gpuRecords.ToArray()
        }
        Write-JournalRecord $writer $stream $sampleRecord
        $records.Add($sampleRecord)

        if ($index -lt $Samples) {
            $targetSeconds = $index * $IntervalSeconds
            $remainingMilliseconds = [int][Math]::Max(0, ($targetSeconds - $clock.Elapsed.TotalSeconds) * 1000)
            if ($remainingMilliseconds -gt 0) {
                Start-Sleep -Milliseconds $remainingMilliseconds
            }
        }
    }
}
finally {
    $writer.Dispose()
    $stream.Dispose()
}

$durationSeconds = $clock.Elapsed.TotalSeconds
$document = New-TelemetryDocument $records $startedAtUtc $IntervalSeconds $durationSeconds
$json = ConvertTo-Json -InputObject $document -Depth 8
[System.IO.File]::WriteAllText($temporaryPath, $json, (New-Object System.Text.UTF8Encoding($false)))
[System.IO.File]::Move($temporaryPath, $OutputPath)

$outputHash = (Get-FileHash -LiteralPath $OutputPath -Algorithm SHA256).Hash
$journalHash = (Get-FileHash -LiteralPath $journalPath -Algorithm SHA256).Hash
[pscustomobject]@{
    status = "PASS"
    output = $OutputPath
    output_sha256 = $outputHash
    journal = $journalPath
    journal_sha256 = $journalHash
    sample_count = $records.Count
    interval_seconds = $IntervalSeconds
    duration_seconds = $durationSeconds
    started_at_utc = $startedAtUtc
    ended_at_utc = [DateTime]::UtcNow.ToString("o")
} | ConvertTo-Json -Compress
