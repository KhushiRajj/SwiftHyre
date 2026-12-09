[CmdletBinding()]
param(
    [string]$Profile = $env:AWS_PROFILE
)

$ErrorActionPreference = 'Stop'

function Find-AwsCli {
    $cmd = Get-Command aws -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    $candidates = @(
        (Join-Path $env:LOCALAPPDATA 'Programs\Amazon\AWSCLIV2\aws.exe'),
        'C:\Program Files\Amazon\AWSCLIV2\aws.exe'
    )
    foreach ($candidate in $candidates) {
        if ($candidate -and (Test-Path $candidate)) { return $candidate }
    }
    return $null
}

$awsExe = Find-AwsCli
if (-not $awsExe) {
    Write-Host '[SwiftHyre] AWS CLI v2 not found. Installing via official AWS installer...'
    Invoke-Expression (Invoke-RestMethod 'https://awscli.amazonaws.com/v2/install.ps1')

    $userAwsDir = Join-Path $env:LOCALAPPDATA 'Programs\Amazon\AWSCLIV2'
    if ((Test-Path $userAwsDir) -and ($env:Path -notlike "*$userAwsDir*")) {
        $env:Path = "$userAwsDir;$env:Path"
    }
    $awsExe = Find-AwsCli
    if (-not $awsExe) {
        throw 'AWS CLI was installed, but aws.exe was not found. Open a new terminal and re-run this script.'
    }
}

Write-Host "[SwiftHyre] Using AWS CLI: $awsExe"
& $awsExe --version

if (-not $Profile) {
    $profiles = @(& $awsExe configure list-profiles 2>$null | Where-Object { $_ -and $_.Trim() })
    if ($profiles -contains 'khushiraj') {
        $Profile = 'khushiraj'
    } elseif ($profiles.Count -eq 1) {
        $Profile = $profiles[0].Trim()
    }
}

$profileArgs = @()
if ($Profile) {
    $profileArgs = @('--profile', $Profile)
    Write-Host "[SwiftHyre] Checking AWS caller identity for profile '$Profile'..."
} else {
    Write-Host '[SwiftHyre] Checking AWS caller identity...'
}

$identity = & $awsExe sts get-caller-identity @profileArgs --output json 2>$null
if ($LASTEXITCODE -eq 0 -and $identity) {
    Write-Host '[SwiftHyre] AWS CLI is authenticated:'
    Write-Host $identity
    exit 0
}

$suggestedProfile = if ($Profile) { $Profile } else { 'khushiraj' }
Write-Host ''
Write-Host '[SwiftHyre] AWS CLI is installed, but credentials are not active.'
Write-Host 'Run the following in your terminal, then re-run this script:'
Write-Host "  aws login --region ap-southeast-2 --profile $suggestedProfile"
exit 2
