[CmdletBinding()]
param(
    [string]$HostIp = '',
    [string]$KeyPath = '',
    [string]$SshUser = 'ubuntu',
    [string]$Domain = '',
    [string]$FrontendUrl = '',
    [switch]$SkipRemoteBuild
)

$ErrorActionPreference = 'Stop'

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$repoRoot = (Resolve-Path (Join-Path $scriptDir '..\..')).Path
$statePath = Join-Path $scriptDir 'state.json'
$envProdPath = Join-Path $repoRoot '.env.prod'
$localEnvPath = Join-Path $repoRoot '.env'

$state = @{}
if (Test-Path $statePath) {
    $parsed = Get-Content -Raw $statePath | ConvertFrom-Json
    foreach ($prop in $parsed.PSObject.Properties) {
        $state[$prop.Name] = $prop.Value
    }
}

if (-not $HostIp) { $HostIp = $state['PublicIp'] }
if (-not $KeyPath) { $KeyPath = $state['KeyPath'] }

if (-not $HostIp) { throw 'HostIp is required (run .\deploy\aws\provision-lightsail.ps1 first or pass -HostIp).' }
if (-not $KeyPath -or -not (Test-Path $KeyPath)) { throw 'SSH KeyPath is required (run .\deploy\aws\provision-lightsail.ps1 first or pass -KeyPath).' }

function New-RandomHex([int]$ByteCount = 32) {
    $bytes = New-Object byte[] $ByteCount
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try {
        $rng.GetBytes($bytes)
    } finally {
        $rng.Dispose()
    }
    return ([System.BitConverter]::ToString($bytes) -replace '-', '').ToLowerInvariant()
}

function Read-DotEnv([string]$Path) {
    $map = @{}
    if (-not (Test-Path $Path)) { return $map }
    foreach ($line in Get-Content $Path) {
        $trimmed = $line.Trim()
        if (-not $trimmed -or $trimmed.StartsWith('#')) { continue }
        $idx = $trimmed.IndexOf('=')
        if ($idx -le 0) { continue }
        $k = $trimmed.Substring(0, $idx).Trim()
        $v = $trimmed.Substring($idx + 1).Trim()
        $map[$k] = $v
    }
    return $map
}

$siteAddress = if ($Domain) { $Domain } else { "$HostIp.sslip.io" }
$backendUrl = "https://$siteAddress"
$frontendUrl = if ($FrontendUrl) { $FrontendUrl.TrimEnd('/') } else { $backendUrl }

if (-not (Test-Path $envProdPath)) {
    Write-Host "[1/4] Generating .env.prod for $frontendUrl ..."
    $localVars = Read-DotEnv $localEnvPath
    $secretKey = New-RandomHex 32
    $pgPass = New-RandomHex 16

    function Pick-Var([string]$Name, [string]$Default = '') {
        if ($localVars.ContainsKey($Name) -and $localVars[$Name]) { return $localVars[$Name] }
        return $Default
    }

    $s3Bucket = if ($state['S3Bucket']) { $state['S3Bucket'] } else { Pick-Var 'S3_BUCKET' }
    $s3Region = if ($state['Region']) { $state['Region'] } else { Pick-Var 'S3_REGION' 'ap-southeast-2' }
    $s3Endpoint = if ($state['S3EndpointUrl']) { $state['S3EndpointUrl'] } else { Pick-Var 'S3_ENDPOINT_URL' "https://s3.$s3Region.amazonaws.com" }
    $s3Key = if ($state['S3AccessKeyId']) { $state['S3AccessKeyId'] } else { Pick-Var 'S3_ACCESS_KEY_ID' }
    $s3Secret = if ($state['S3SecretAccessKey']) { $state['S3SecretAccessKey'] } else { Pick-Var 'S3_SECRET_ACCESS_KEY' }

    $envLines = @(
        'SWIFTHYRE_ENV=production',
        "SECRET_KEY=$secretKey",
        "SITE_ADDRESS=$siteAddress",
        "FRONTEND_BASE_URL=$frontendUrl",
        'POSTGRES_DB=swifthire',
        'POSTGRES_USER=swifthire',
        "POSTGRES_PASSWORD=$pgPass",
        "DATABASE_URL=postgresql://swifthire:${pgPass}@postgres:5432/swifthire",
        "S3_BUCKET=$s3Bucket",
        "S3_REGION=$s3Region",
        "S3_ENDPOINT_URL=$s3Endpoint",
        "S3_ACCESS_KEY_ID=$s3Key",
        "S3_SECRET_ACCESS_KEY=$s3Secret",
        'EMAIL_TEST_MODE=false',
        "BREVO_API_KEY=$(Pick-Var 'BREVO_API_KEY')",
        "BREVO_FROM_EMAIL=$(Pick-Var 'BREVO_FROM_EMAIL')",
        "SMTP_HOST=$(Pick-Var 'SMTP_HOST')",
        "SMTP_PORT=$(Pick-Var 'SMTP_PORT' '587')",
        "SMTP_USERNAME=$(Pick-Var 'SMTP_USERNAME')",
        "SMTP_PASSWORD=$(Pick-Var 'SMTP_PASSWORD')",
        "SMTP_FROM_EMAIL=$(Pick-Var 'SMTP_FROM_EMAIL')",
        "SMTP_USE_TLS=$(Pick-Var 'SMTP_USE_TLS' 'true')",
        "SMTP_USE_SSL=$(Pick-Var 'SMTP_USE_SSL' 'false')",
        "GROQ_API_KEY=$(Pick-Var 'GROQ_API_KEY')",
        "SWIFTHYRE_MODEL_ENDPOINT=$(Pick-Var 'SWIFTHYRE_MODEL_ENDPOINT' 'https://api.groq.com/openai/v1/chat/completions')",
        "SWIFTHYRE_MODEL_NAME=$(Pick-Var 'SWIFTHYRE_MODEL_NAME' 'openai/gpt-oss-120b')",
        "GEMINI_API_KEY=$(Pick-Var 'GEMINI_API_KEY')",
        "GEMINI_LIVE_MODEL=$(Pick-Var 'GEMINI_LIVE_MODEL' 'models/gemini-3.8-live')",
        "ONLINECOMPILER_API_KEY=$(Pick-Var 'ONLINECOMPILER_API_KEY')",
        "PLAYLOGIX_MODE=$(Pick-Var 'PLAYLOGIX_MODE' 'mock')",
        "PLAYLOGIX_BASE_URL=$(Pick-Var 'PLAYLOGIX_BASE_URL')",
        "PLAYLOGIX_API_KEY=$(Pick-Var 'PLAYLOGIX_API_KEY')",
        "PLAYLOGIX_FORMAT=$(Pick-Var 'PLAYLOGIX_FORMAT' 'json')",
        "PLAYLOGIX_WEBHOOK_SECRET=$(Pick-Var 'PLAYLOGIX_WEBHOOK_SECRET')",
        "PLAYLOGIX_CALLBACK_URL=$(Pick-Var 'PLAYLOGIX_CALLBACK_URL')"
    )
    Set-Content -Path $envProdPath -Value ($envLines -join "`n") -Encoding Ascii
    Write-Host '      Created .env.prod (review API keys inside .env.prod before going live).'
} else {
    Write-Host '[1/4] Using existing .env.prod.'
    if ($FrontendUrl) {
        $existingLines = Get-Content $envProdPath
        $updatedLines = @()
        $foundFrontend = $false
        foreach ($line in $existingLines) {
            if ($line -match '^FRONTEND_BASE_URL=') {
                $updatedLines += "FRONTEND_BASE_URL=$frontendUrl"
                $foundFrontend = $true
            } else {
                $updatedLines += $line
            }
        }
        if (-not $foundFrontend) { $updatedLines += "FRONTEND_BASE_URL=$frontendUrl" }
        Set-Content -Path $envProdPath -Value ($updatedLines -join "`n") -Encoding Ascii
        Write-Host "      Updated FRONTEND_BASE_URL to $frontendUrl."
    }
}

$tempKeyPath = Join-Path $env:TEMP ("swifthire-ssh-" + [guid]::NewGuid().ToString('N') + '.pem')
Set-Content -Path $tempKeyPath -Value (Get-Content -Raw $KeyPath) -NoNewline -Encoding Ascii
& icacls $tempKeyPath /reset | Out-Null
& icacls $tempKeyPath /inheritance:r /grant:r "$($env:USERNAME):R" | Out-Null
$sshOpts = @('-i', $tempKeyPath, '-o', 'StrictHostKeyChecking=accept-new', '-o', 'ServerAliveInterval=30')
$target = "$SshUser@$HostIp"

try {
Write-Host '[2/4] Waiting for Docker on remote VM...'
$dockerReady = $false
$prevErrPref = $ErrorActionPreference
$ErrorActionPreference = 'Continue'
try {
    for ($i = 0; $i -lt 30; $i++) {
        & ssh @sshOpts $target 'docker compose version >/dev/null 2>&1 && test -d /opt/swifthire' 2>$null
        if ($LASTEXITCODE -eq 0) {
            $dockerReady = $true
            break
        }
        Start-Sleep -Seconds 5
    }
} finally {
    $ErrorActionPreference = $prevErrPref
}
if (-not $dockerReady) {
    throw 'Remote VM is not ready (SSH or Docker setup still pending). Wait a minute and retry.'
}

Write-Host '[3/4] Packaging and uploading SwiftHyre bundle...'
$bundlePath = Join-Path $env:TEMP 'swifthire-deploy.tar.gz'
if (Test-Path $bundlePath) { Remove-Item $bundlePath -Force }

Push-Location $repoRoot
try {
    & tar -czf $bundlePath `
        --exclude='.git' `
        --exclude='.venv' `
        --exclude='backend/.venv' `
        --exclude='backend/instance' `
        --exclude='frontend/node_modules' `
        --exclude='frontend/dist' `
        --exclude='.pytest_cache' `
        --exclude='__pycache__' `
        --exclude='deploy/aws/.keys' `
        --exclude='deploy/aws/state.json' `
        --exclude='.env' `
        --exclude='.env.*' `
        compose.prod.yaml backend frontend deploy
    if ($LASTEXITCODE -ne 0) { throw 'Failed to create deployment archive.' }
} finally {
    Pop-Location
}

& scp @sshOpts $bundlePath "${target}:/tmp/swifthire-deploy.tar.gz"
if ($LASTEXITCODE -ne 0) { throw 'Failed to upload deployment archive.' }
& scp @sshOpts $envProdPath "${target}:/opt/swifthire/.env.prod"
if ($LASTEXITCODE -ne 0) { throw 'Failed to upload .env.prod.' }
Remove-Item $bundlePath -ErrorAction SilentlyContinue

Write-Host '[4/4] Starting containers on remote VM...'
$buildFlag = if ($SkipRemoteBuild) { '' } else { '--build' }
$remoteCmd = "cd /opt/swifthire && sudo rm -rf backend frontend deploy compose.prod.yaml && sudo tar --no-same-permissions --no-same-owner -xzf /tmp/swifthire-deploy.tar.gz && sudo chmod -R u+rwX /opt/swifthire && sudo chown -R ubuntu:ubuntu /opt/swifthire && rm -f /tmp/swifthire-deploy.tar.gz && sudo docker compose --env-file .env.prod -f compose.prod.yaml up -d $buildFlag --remove-orphans"
& ssh @sshOpts $target $remoteCmd
if ($LASTEXITCODE -ne 0) { throw 'Remote docker compose up failed.' }

$healthUrl = "$backendUrl/api/health"
Write-Host "      Verifying $healthUrl ..."
for ($i = 0; $i -lt 24; $i++) {
    try {
        $resp = Invoke-RestMethod -Uri $healthUrl -TimeoutSec 5
        if ($resp.status -eq 'ok') {
            Write-Host "[SwiftHyre] Backend live and healthy at $backendUrl"
            Write-Host "[SwiftHyre] Configured FRONTEND_BASE_URL: $frontendUrl"
            exit 0
        }
    } catch {
        Start-Sleep -Seconds 5
    }
}

Write-Host "[SwiftHyre] Deployment started, but HTTPS health check ($healthUrl) did not respond in 2 minutes. Check logs with:"
Write-Host "  ssh -i `"$KeyPath`" $target `"cd /opt/swifthire && docker compose -f compose.prod.yaml logs --tail=100`""
} finally {
    Remove-Item $tempKeyPath -Force -ErrorAction SilentlyContinue
}
