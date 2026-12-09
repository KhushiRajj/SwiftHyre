[CmdletBinding()]
param(
    [string]$ProjectName = 'swifthyre',
    [string]$Branch = 'main',
    [string]$BackendOrigin = '',
    [switch]$SkipBuild
)

$ErrorActionPreference = 'Stop'

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$repoRoot = (Resolve-Path (Join-Path $scriptDir '..\..')).Path
$frontendDir = Join-Path $repoRoot 'frontend'
$awsStatePath = Join-Path $repoRoot 'deploy\aws\state.json'

if (-not $BackendOrigin -and (Test-Path $awsStatePath)) {
    $raw = Get-Content -Raw $awsStatePath
    if ($raw.Trim()) {
        $awsState = $raw | ConvertFrom-Json
        if ($awsState.PublicIp) {
            $BackendOrigin = "https://$($awsState.PublicIp).sslip.io"
        }
    }
}

Push-Location $frontendDir
try {
    if (-not $SkipBuild) {
        if (-not (Test-Path (Join-Path $frontendDir 'node_modules'))) {
            Write-Host '[SwiftHyre] Installing frontend dependencies...'
            & npm ci
            if ($LASTEXITCODE -ne 0) { throw 'npm ci failed.' }
        }
        Write-Host '[SwiftHyre] Building frontend static bundle...'
        & npm run build
        if ($LASTEXITCODE -ne 0) { throw 'Frontend build failed.' }
    }

    Write-Host '[SwiftHyre] Checking Cloudflare Wrangler authentication...'
    & npx --yes wrangler whoami | Out-Null
    if ($LASTEXITCODE -ne 0) {
        Write-Host '[SwiftHyre] Not logged in to Cloudflare. Opening Wrangler browser login...'
        & npx --yes wrangler login
        if ($LASTEXITCODE -ne 0) { throw 'Wrangler login failed.' }
    }

    Write-Host "[SwiftHyre] Ensuring Cloudflare Pages project '$ProjectName' exists..."
    $prevErrPref = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        & npx --yes wrangler pages project create $ProjectName --production-branch $Branch 2>$null | Out-Null
    } finally {
        $ErrorActionPreference = $prevErrPref
    }

    if ($BackendOrigin) {
        $normalizedOrigin = $BackendOrigin.Trim().TrimEnd('/')
        Write-Host "[SwiftHyre] Setting BACKEND_ORIGIN secret to $normalizedOrigin ..."
        $normalizedOrigin | & npx --yes wrangler pages secret put BACKEND_ORIGIN --project-name $ProjectName
        if ($LASTEXITCODE -ne 0) { throw 'Failed to set BACKEND_ORIGIN secret on Cloudflare Pages.' }
    } else {
        Write-Host '[SwiftHyre] Warning: BACKEND_ORIGIN was not provided and deploy/aws/state.json has no PublicIp yet.'
        Write-Host "            Set it later via: npx wrangler pages secret put BACKEND_ORIGIN --project-name $ProjectName"
    }

    Write-Host "[SwiftHyre] Staging dist + functions outside OneDrive for Wrangler..."
    $stageDir = Join-Path $env:TEMP "swifthire-cf-pages-$ProjectName"
    if (Test-Path $stageDir) { Remove-Item $stageDir -Recurse -Force }
    New-Item -ItemType Directory -Force -Path $stageDir | Out-Null
    Copy-Item -Path (Join-Path $frontendDir 'wrangler.toml') -Destination (Join-Path $stageDir 'wrangler.toml') -Force
    Copy-Item -Path (Join-Path $frontendDir 'dist') -Destination (Join-Path $stageDir 'dist') -Recurse -Force
    $functionsDir = Join-Path $frontendDir 'functions'
    if (Test-Path $functionsDir) {
        Copy-Item -Path $functionsDir -Destination (Join-Path $stageDir 'functions') -Recurse -Force
    }

    Write-Host "[SwiftHyre] Deploying frontend/dist + functions/api proxy to Cloudflare Pages ('$ProjectName')..."
    Push-Location $stageDir
    try {
        & npx --yes wrangler pages deploy dist --project-name $ProjectName --branch $Branch --commit-dirty=true
        if ($LASTEXITCODE -ne 0) { throw 'Cloudflare Pages deploy failed.' }
    } finally {
        Pop-Location
        Remove-Item $stageDir -Recurse -Force -ErrorAction SilentlyContinue
    }
} finally {
    Pop-Location
}
