[CmdletBinding()]
param(
    [string]$Profile = $env:AWS_PROFILE,
    [string]$Region = 'ap-southeast-2',
    [string]$InstanceName = 'swifthire-prod',
    [string]$BundleId = 'micro_3_2',
    [string]$KeyPairName = 'swifthire-lightsail-key',
    [string]$StaticIpName = 'swifthire-prod-ip',
    [string]$S3Bucket = '',
    [string]$IamUserName = 'swifthire-s3'
)

$ErrorActionPreference = 'Stop'

function Get-AwsExe {
    $cmd = Get-Command aws -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    $candidates = @(
        (Join-Path $env:LOCALAPPDATA 'Programs\Amazon\AWSCLIV2\aws.exe'),
        'C:\Program Files\Amazon\AWSCLIV2\aws.exe'
    )
    foreach ($candidate in $candidates) {
        if ($candidate -and (Test-Path $candidate)) { return $candidate }
    }
    throw 'AWS CLI v2 is not installed. Run .\deploy\aws\setup-aws-cli.ps1 first.'
}

$aws = Get-AwsExe

function Invoke-AwsQuiet {
    param([string[]]$AwsArgs)
    $prev = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $out = & $aws @AwsArgs 2>$null
        return [pscustomobject]@{
            ExitCode = $LASTEXITCODE
            Output   = ($out -join "`n")
        }
    } finally {
        $ErrorActionPreference = $prev
    }
}
$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$keysDir = Join-Path $scriptDir '.keys'
$statePath = Join-Path $scriptDir 'state.json'
New-Item -ItemType Directory -Force -Path $keysDir | Out-Null

$state = @{}
if (Test-Path $statePath) {
    $raw = Get-Content -Raw $statePath
    if ($raw.Trim()) {
        $parsed = $raw | ConvertFrom-Json
        foreach ($prop in $parsed.PSObject.Properties) {
            $state[$prop.Name] = $prop.Value
        }
    }
}

if (-not $Profile -and $state.ContainsKey('Profile') -and $state['Profile']) {
    $Profile = $state['Profile']
}
if (-not $Profile) {
    $profiles = @(& $aws configure list-profiles 2>$null | Where-Object { $_ -and $_.Trim() })
    if ($profiles -contains 'khushiraj') {
        $Profile = 'khushiraj'
    } elseif ($profiles.Count -eq 1) {
        $Profile = $profiles[0].Trim()
    }
}
$profileArgs = if ($Profile) { @('--profile', $Profile) } else { @() }

Write-Host "[1/6] Verifying AWS credentials (profile: $(if ($Profile) { $Profile } else { 'default' }))..."
$callerJson = & $aws sts get-caller-identity @profileArgs --output json
if ($LASTEXITCODE -ne 0) {
    $p = if ($Profile) { $Profile } else { 'khushiraj' }
    throw "AWS CLI is not authenticated. Run `"aws login --region $Region --profile $p`" first."
}
$caller = $callerJson | ConvertFrom-Json
$accountId = $caller.Account
Write-Host "      Account: $accountId | Region: $Region"

if (-not $S3Bucket) {
    if ($state.ContainsKey('S3Bucket') -and $state['S3Bucket']) {
        $S3Bucket = $state['S3Bucket']
    } else {
        $S3Bucket = "swifthire-uploads-$accountId-$Region"
    }
}

Write-Host "[2/6] Ensuring private S3 bucket '$S3Bucket'..."
$bucketCheck = Invoke-AwsQuiet (@('s3api', 'head-bucket', '--bucket', $S3Bucket, '--region', $Region) + $profileArgs)
if ($bucketCheck.ExitCode -ne 0) {
    if ($Region -eq 'us-east-1') {
        & $aws s3api create-bucket --bucket $S3Bucket --region $Region @profileArgs | Out-Null
    } else {
        & $aws s3api create-bucket --bucket $S3Bucket --region $Region --create-bucket-configuration "LocationConstraint=$Region" @profileArgs | Out-Null
    }
    if ($LASTEXITCODE -ne 0) { throw "Failed to create S3 bucket $S3Bucket." }
}

& $aws s3api put-public-access-block --bucket $S3Bucket --region $Region --public-access-block-configuration 'BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true' @profileArgs | Out-Null
$sseTemp = Join-Path $env:TEMP 'swifthire-s3-sse.json'
Set-Content -Path $sseTemp -Value '{"Rules":[{"ApplyServerSideEncryptionByDefault":{"SSEAlgorithm":"AES256"}}]}' -Encoding Ascii
& $aws s3api put-bucket-encryption --bucket $S3Bucket --region $Region --server-side-encryption-configuration "file://$sseTemp" @profileArgs | Out-Null
Remove-Item $sseTemp -ErrorAction SilentlyContinue
if ($LASTEXITCODE -ne 0) { throw "Failed to configure encryption on S3 bucket $S3Bucket." }

Write-Host "[3/6] Ensuring least-privilege IAM user '$IamUserName' for S3..."
$iamCheck = Invoke-AwsQuiet (@('iam', 'get-user', '--user-name', $IamUserName) + $profileArgs)
if ($iamCheck.ExitCode -ne 0) {
    & $aws iam create-user --user-name $IamUserName @profileArgs | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "Failed to create IAM user $IamUserName." }
}

$policyDoc = @"
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": ["s3:ListBucket"],
      "Resource": ["arn:aws:s3:::$S3Bucket"]
    },
    {
      "Effect": "Allow",
      "Action": ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"],
      "Resource": ["arn:aws:s3:::$S3Bucket/*"]
    }
  ]
}
"@
$policyTemp = Join-Path $env:TEMP 'swifthire-s3-policy.json'
Set-Content -Path $policyTemp -Value $policyDoc -Encoding Ascii
& $aws iam put-user-policy --user-name $IamUserName --policy-name "SwiftHyreS3BucketAccess" --policy-document "file://$policyTemp" @profileArgs | Out-Null
Remove-Item $policyTemp -ErrorAction SilentlyContinue

if (-not $state.ContainsKey('S3AccessKeyId') -or -not $state['S3AccessKeyId'] -or -not $state.ContainsKey('S3SecretAccessKey')) {
    $keyResp = & $aws iam create-access-key --user-name $IamUserName @profileArgs --output json
    if ($LASTEXITCODE -ne 0) {
        throw "Could not create IAM access key for $IamUserName (if 2 keys already exist, delete an unused key in IAM or set S3 keys in state.json)."
    }
    $ak = ($keyResp | ConvertFrom-Json).AccessKey
    $state['S3AccessKeyId'] = $ak.AccessKeyId
    $state['S3SecretAccessKey'] = $ak.SecretAccessKey
}

Write-Host "[4/6] Ensuring Lightsail SSH key pair '$KeyPairName'..."
$keyPath = Join-Path $keysDir "$KeyPairName.pem"
$kpCheck = Invoke-AwsQuiet (@('lightsail', 'get-key-pair', '--key-pair-name', $KeyPairName, '--region', $Region) + $profileArgs)
if ($kpCheck.ExitCode -ne 0) {
    $kpJson = & $aws lightsail create-key-pair --key-pair-name $KeyPairName --region $Region @profileArgs --output json
    if ($LASTEXITCODE -ne 0) { throw "Failed to create Lightsail key pair $KeyPairName." }
    $kp = $kpJson | ConvertFrom-Json
    Set-Content -Path $keyPath -Value $kp.privateKeyBase64 -Encoding Ascii
    & icacls $keyPath /reset | Out-Null
    & icacls $keyPath /inheritance:r /grant:r "$($env:USERNAME):R" | Out-Null
} elseif (-not (Test-Path $keyPath)) {
    throw "Lightsail key pair '$KeyPairName' exists in AWS, but $keyPath is missing locally. Pass a new -KeyPairName or restore the .pem file."
}

Write-Host "[5/6] Ensuring Lightsail Ubuntu 24.04 instance '$InstanceName' ($BundleId)..."
$instCheck = Invoke-AwsQuiet (@('lightsail', 'get-instance', '--instance-name', $InstanceName, '--region', $Region) + $profileArgs)
if ($instCheck.ExitCode -ne 0) {
    $az = "${Region}a"
    $userData = @'
#!/bin/sh
set -eux
export DEBIAN_FRONTEND=noninteractive

# Add 1 GiB swap so 1 GiB RAM VMs never OOM during Docker builds
if [ ! -f /swapfile ]; then
  fallocate -l 1G /swapfile
  chmod 600 /swapfile
  mkswap /swapfile
  swapon /swapfile
  echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

apt-get update -y
apt-get install -y ca-certificates curl gnupg tar
install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
chmod a+r /etc/apt/keyrings/docker.asc
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo "$VERSION_CODENAME") stable" > /etc/apt/sources.list.d/docker.list
apt-get update -y
apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
systemctl enable --now docker
usermod -aG docker ubuntu
mkdir -p /opt/swifthire
chown -R ubuntu:ubuntu /opt/swifthire
'@
    $userDataPath = Join-Path $env:TEMP 'swifthire-userdata.sh'
    Set-Content -Path $userDataPath -Value ($userData -replace "`r`n", "`n") -Encoding Ascii
    & $aws lightsail create-instances `
        --instance-names $InstanceName `
        --availability-zone $az `
        --blueprint-id ubuntu_24_04 `
        --bundle-id $BundleId `
        --key-pair-name $KeyPairName `
        --user-data "file://$userDataPath" `
        --region $Region @profileArgs | Out-Null
    $rc = $LASTEXITCODE
    Remove-Item $userDataPath -ErrorAction SilentlyContinue
    if ($rc -ne 0) { throw "Failed to create Lightsail instance $InstanceName." }
}

Write-Host '      Waiting for instance to reach running state...'
for ($i = 0; $i -lt 40; $i++) {
    $inst = (& $aws lightsail get-instance --instance-name $InstanceName --region $Region @profileArgs --output json | ConvertFrom-Json).instance
    if ($inst.state.name -eq 'running') { break }
    Start-Sleep -Seconds 5
}

Write-Host '      Opening firewall ports 22, 80, 443...'
$portsTemp = Join-Path $env:TEMP 'swifthire-lightsail-ports.json'
Set-Content -Path $portsTemp -Value '[{"fromPort":22,"toPort":22,"protocol":"tcp"},{"fromPort":80,"toPort":80,"protocol":"tcp"},{"fromPort":443,"toPort":443,"protocol":"tcp"}]' -Encoding Ascii
& $aws lightsail put-instance-public-ports `
    --instance-name $InstanceName `
    --region $Region `
    --port-infos "file://$portsTemp" @profileArgs | Out-Null
$portsRc = $LASTEXITCODE
Remove-Item $portsTemp -ErrorAction SilentlyContinue
if ($portsRc -ne 0) { throw "Failed to open firewall ports on Lightsail instance $InstanceName." }

Write-Host "[6/6] Ensuring static IP '$StaticIpName'..."
$ipObj = $null
$ipCheck = Invoke-AwsQuiet (@('lightsail', 'get-static-ip', '--static-ip-name', $StaticIpName, '--region', $Region, '--output', 'json') + $profileArgs)
if ($ipCheck.ExitCode -eq 0 -and $ipCheck.Output) {
    $ipObj = ($ipCheck.Output | ConvertFrom-Json).staticIp
} else {
    & $aws lightsail allocate-static-ip --static-ip-name $StaticIpName --region $Region @profileArgs | Out-Null
    $ipObj = (& $aws lightsail get-static-ip --static-ip-name $StaticIpName --region $Region @profileArgs --output json | ConvertFrom-Json).staticIp
}
if (-not $ipObj.isAttached -or $ipObj.attachedTo -ne $InstanceName) {
    & $aws lightsail attach-static-ip --static-ip-name $StaticIpName --instance-name $InstanceName --region $Region @profileArgs | Out-Null
}
$publicIp = $ipObj.ipAddress

$state['Profile'] = $Profile
$state['Region'] = $Region
$state['InstanceName'] = $InstanceName
$state['BundleId'] = $BundleId
$state['StaticIpName'] = $StaticIpName
$state['PublicIp'] = $publicIp
$state['KeyPath'] = $keyPath
$state['S3Bucket'] = $S3Bucket
$state['S3EndpointUrl'] = "https://s3.$Region.amazonaws.com"
$state['IamUserName'] = $IamUserName

$state | ConvertTo-Json -Depth 4 | Set-Content -Path $statePath -Encoding UTF8

Write-Host ''
Write-Host '[SwiftHyre] AWS provisioning complete!'
Write-Host "  Public IP : $publicIp"
Write-Host "  S3 Bucket : $S3Bucket ($Region)"
Write-Host "  SSH Key   : $keyPath"
Write-Host '  Next step : .\deploy\aws\deploy-remote.ps1'
