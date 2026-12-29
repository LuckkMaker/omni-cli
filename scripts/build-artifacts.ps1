<#
.SYNOPSIS
    构建 OMNI 平台的发布制品（CLI 安装器 + backend bundles）。

.DESCRIPTION
    这是应用仓库消费的唯一制品的生产入口。依赖本仓库 vendor/omni-backend 子模块：

      dist/release/OMNI-CLI-<version>-x64-setup.exe
      dist/release/bundles/omni-<service>-backend-<version>-win-x64.zip
      dist/release/omni-offline-backend-<version>-win-x64.zst
      dist/release/omni-artifacts.json
      dist/release/SHA256SUMS.txt

    应用仓库不再编译 backend/CLI，只在构建时读取 omni-artifacts.json，校验并暂存
    自己需要的 CLI 安装器和 service bundle。制品不会提交。

    四个服务齐全时默认还会调用 build-offline-backend.py 生成/刷新
    omni-offline-backend-<version>-win-x64.zst：各 bundle 的
    version/protocol/sha256 与现有最新离线包一致时复用旧文件（仅 CLI 版本变化不触发）；
    backend bundle 有变化时自动递增离线包 patch 版本并生成新文件。部分 -Services
    构建不自动生成，沿用已有最新 zst。

.PARAMETER OutputDir
    输出目录，默认 <repo>\dist\release。

.PARAMETER Services
    要构建的 backend 服务，默认 link,bus,esp,motor。

.PARAMETER Python
    运行 backend/CLI build.py 的解释器；默认仓库 .venv，其次 python。

.PARAMETER SkipCli
    不重建 CLI 安装器，使用 OutputDir 中已有安装器。

.PARAMETER SkipBundles
    不重建 backend bundles，沿用 OutputDir/bundles 中已有制品。

.PARAMETER BumpVersion
    构建前显式升级 CLI 版本：none（默认）/ patch / minor / major。
    只修改 omni_cli/__init__.py 的 __version__；发布说明仍需同步
    docs/changelog.md、README.md 当前版本段与 skills/omni-cli/SKILL.md。

.PARAMETER SkipOfflineBackend
    不自动生成/刷新 offline-backend 离线包；清单沿用已有最新 zst（如有）。

.PARAMETER NsisPath
    透传给 make-installer.ps1 的 makensis.exe。

.EXAMPLE
    .\scripts\build-artifacts.ps1
    .\scripts\build-artifacts.ps1 -Services link,bus
    .\scripts\build-artifacts.ps1 -SkipCli -OutputDir .\dist\release
    .\scripts\build-artifacts.ps1 -BumpVersion minor
#>
param(
    [string]$OutputDir = "",
    [ValidateSet("link", "bus", "esp", "motor")]
    [string[]]$Services = @("link", "bus", "esp", "motor"),
    [string]$Python = "",
    [switch]$SkipCli,
    [switch]$SkipBundles,
    [ValidateSet("none", "patch", "minor", "major")]
    [string]$BumpVersion = "none",
    [switch]$SkipOfflineBackend,
    [string]$NsisPath = ""
)

$ErrorActionPreference = "Stop"

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RepoRoot = Split-Path -Parent $ScriptDir
if (-not $OutputDir) { $OutputDir = Join-Path $RepoRoot "dist\release" }
$OutputDir = [System.IO.Path]::GetFullPath($OutputDir)
$BundleOutDir = Join-Path $OutputDir "bundles"
$BackendSubmodule = Join-Path $RepoRoot "vendor\omni-backend"

function Find-Python {
    if ($Python) {
        if (-not (Test-Path -LiteralPath $Python)) { throw "找不到 Python：$Python" }
        return (Resolve-Path -LiteralPath $Python).Path
    }
    $venv = Join-Path $RepoRoot ".venv\Scripts\python.exe"
    if (Test-Path -LiteralPath $venv) { return $venv }
    $cmd = Get-Command python -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    throw "找不到 Python；请创建 .venv 或用 -Python 指定。"
}

function Get-Sha256([string]$Path) {
    return (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant()
}

function Read-BackendManifest([string]$ManifestPath, [string]$ExpectedService) {
    if (-not (Test-Path -LiteralPath $ManifestPath)) {
        throw "找不到 backend manifest：$ManifestPath"
    }
    $values = @{}
    $inBackend = $false
    foreach ($raw in (Get-Content -LiteralPath $ManifestPath -Encoding UTF8)) {
        $line = $raw.Trim()
        if (-not $line -or $line.StartsWith(";") -or $line.StartsWith("#")) { continue }
        if ($line -match '^\[(.+)\]$') {
            $inBackend = ($Matches[1].Trim() -eq "backend")
            continue
        }
        if (-not $inBackend) { continue }
        $eq = $line.IndexOf("=")
        if ($eq -gt 0) {
            $values[$line.Substring(0, $eq).Trim()] = $line.Substring($eq + 1).Trim()
        }
    }
    if ($values["service"] -ne $ExpectedService) {
        throw "backend manifest service 不匹配：期望 $ExpectedService，实际 '$($values['service'])'（$ManifestPath）"
    }
    if (-not $values["version"] -or -not $values["sha256"] -or -not $values["protocol"] -or -not $values["artifact"]) {
        throw "backend manifest 缺少 version/sha256/protocol/artifact：$ManifestPath"
    }
    return $values
}

function Get-CliVersion {
    $init = Join-Path $RepoRoot "omni_cli\__init__.py"
    $text = Get-Content -LiteralPath $init -Raw -Encoding UTF8
    if ($text -notmatch '__version__\s*=\s*"([^"]+)"') {
        throw "无法从 $init 解析 __version__"
    }
    return $Matches[1]
}

function Get-LatestOfflineBackendArchive {
    $candidates = @(Get-ChildItem -LiteralPath $OutputDir -Filter 'omni-offline-backend-*-win-x64.zst' -File -ErrorAction SilentlyContinue |
        Where-Object { $_.Name -match '^omni-offline-backend-\d+\.\d+\.\d+-win-x64\.zst$' })
    if ($candidates.Count -eq 0) { return $null }
    return ($candidates | Sort-Object {
        $versionText = $_.Name -replace '^omni-offline-backend-', '' -replace '-win-x64\.zst$', ''
        [version]$versionText
    } -Descending | Select-Object -First 1)
}

if (-not (Test-Path -LiteralPath (Join-Path $RepoRoot "scripts\build-exe.ps1"))) {
    throw "找不到 scripts\build-exe.ps1"
}
if (-not $SkipCli -and (-not (Test-Path -LiteralPath (Join-Path $RepoRoot "scripts\make-installer.ps1")))) {
    throw "找不到 scripts\make-installer.ps1"
}

if ($BumpVersion -ne "none") {
    $bumpScript = Join-Path $ScriptDir "bump-version.ps1"
    if (-not (Test-Path -LiteralPath $bumpScript)) { throw "找不到 scripts\bump-version.ps1" }
    $newVersion = & $bumpScript -Part $BumpVersion
    if (-not $newVersion) { throw "版本号升级失败" }
    Write-Host "[artifacts] CLI 版本已升级到 $newVersion；请同步 docs/changelog.md、README.md 当前版本段与 skills/omni-cli/SKILL.md" -ForegroundColor Yellow
}

$cliVersion = Get-CliVersion
New-Item -ItemType Directory -Path $OutputDir -Force | Out-Null
New-Item -ItemType Directory -Path $BundleOutDir -Force | Out-Null
$py = Find-Python

if (-not $SkipCli) {
    Write-Host "--- 构建 OMNI CLI exe ---" -ForegroundColor Yellow
    & (Join-Path $RepoRoot "scripts\build-exe.ps1") -Python $py -OutputDir $OutputDir
    if ($LASTEXITCODE -ne 0) { throw "OMNI CLI exe 构建失败" }
}
$cliSetupName = "OMNI-CLI-$cliVersion-x64-setup.exe"
$cliSetupPath = Join-Path $OutputDir $cliSetupName

$existingByService = @{}
$manifestPath = Join-Path $OutputDir "omni-artifacts.json"
if ($SkipBundles -and (Test-Path -LiteralPath $manifestPath)) {
    $old = Get-Content -LiteralPath $manifestPath -Raw -Encoding UTF8 | ConvertFrom-Json
    foreach ($entry in @($old.bundles)) {
        if ($entry.service) { $existingByService[[string]$entry.service] = $entry }
    }
}

$bundleResults = @()
$appNames = @{
    link = "omni-link-backend"
    bus = "omni-bus-backend"
    esp = "omni-esp-backend"
    motor = "omni-motor-backend"
}
if ($SkipBundles) {
    $seenServices = @{}
    foreach ($service in ($existingByService.Keys | Sort-Object)) {
        $oldEntry = $existingByService[$service]
        $oldPath = Join-Path $BundleOutDir ([string]$oldEntry.file)
        if (-not (Test-Path -LiteralPath $oldPath)) {
            throw "缺少已有 bundle：$oldPath"
        }
        if ((Get-Sha256 $oldPath) -ne [string]$oldEntry.sha256) {
            throw "已有 bundle SHA-256 与清单不一致：$oldPath"
        }
        $bundleResults += $oldEntry
        $seenServices[$service] = $true
    }
    # 并行/分服务构建后旧 manifest 可能只记录了最后一个服务；从构建输出补齐。
    foreach ($service in @("link", "bus", "esp", "motor")) {
        if ($seenServices.ContainsKey($service)) { continue }
        $appName = $appNames[$service]
        $builtManifest = Join-Path $OutputDir ".build\$service\$appName\backend-manifest.ini"
        if (-not (Test-Path -LiteralPath $builtManifest)) { continue }
        $manifest = Read-BackendManifest $builtManifest $service
        $version = $manifest["version"]
        $zipName = "omni-$service-backend-$version-win-x64.zip"
        $zipPath = Join-Path $BundleOutDir $zipName
        if (-not (Test-Path -LiteralPath $zipPath)) { continue }
        $bundleResults += [pscustomobject][ordered]@{
            kind = "backend-bundle"
            service = $service
            version = $version
            protocol = [int]$manifest["protocol"]
            sha256 = Get-Sha256 $zipPath
            file = $zipName
            artifactSha256 = $manifest["sha256"]
            artifact = $manifest["artifact"]
        }
    }
    if ($bundleResults.Count -eq 0) {
        throw "没有可复用的 bundle；先去掉 -SkipBundles 构建"
    }
} else {
    if (-not (Test-Path -LiteralPath (Join-Path $BackendSubmodule "common\backend_manifest.py"))) {
        Write-Host "ERROR: 未初始化 vendor/omni-backend 子模块。" -ForegroundColor Red
        Write-Host "  请执行: git submodule update --init --recursive" -ForegroundColor Yellow
        exit 1
    }
    foreach ($service in $Services) {
        $serviceScript = Join-Path $BackendSubmodule "$service\build.py"
        if (-not (Test-Path -LiteralPath $serviceScript)) { throw "找不到 backend 构建脚本：$serviceScript" }
        $buildOut = Join-Path $OutputDir ".build\$service"
        Write-Host "--- 构建 backend bundle: $service ---" -ForegroundColor Yellow
        & $py -B $serviceScript --out $buildOut
        if ($LASTEXITCODE -ne 0) { throw "$service backend 构建失败" }
        $appName = $appNames[$service]
        $bundleDir = Join-Path $buildOut $appName
        $manifest = Read-BackendManifest (Join-Path $bundleDir "backend-manifest.ini") $service
        $version = $manifest["version"]
        $zipName = "omni-$service-backend-$version-win-x64.zip"
        $zipPath = Join-Path $BundleOutDir $zipName
        if (Test-Path -LiteralPath $zipPath) { Remove-Item -LiteralPath $zipPath -Force }
        # 顶层保留 bundle 目录名，CLI install 接受 zip 内唯一的 manifest 根。
        Compress-Archive -LiteralPath $bundleDir -DestinationPath $zipPath -CompressionLevel Optimal
        if (-not (Test-Path -LiteralPath $zipPath)) { throw "未生成 bundle zip：$zipPath" }
        $bundleResults += [pscustomobject][ordered]@{
            kind = "backend-bundle"
            service = $service
            version = $version
            protocol = [int]$manifest["protocol"]
            sha256 = Get-Sha256 $zipPath
            file = $zipName
            artifactSha256 = $manifest["sha256"]
            artifact = $manifest["artifact"]
        }
        Write-Host "[artifacts] $service@$version -> $zipName" -ForegroundColor Green
    }
}

if (-not $SkipCli) {
    # CLI 安装器内嵌四个 backend bundle（组件页可选安装）；用临时清单避免依赖尚未写出的最终 manifest。
    $installerManifest = Join-Path $OutputDir ".cli-installer-bundles.json"
    [ordered]@{ bundles = @($bundleResults) } | ConvertTo-Json -Depth 8 |
        Set-Content -LiteralPath $installerManifest -Encoding UTF8
    $installerArgs = @{
        Version = $cliVersion
        ExePath = (Join-Path $OutputDir "omni.exe")
        OutputDir = $OutputDir
        BackendManifest = $installerManifest
    }
    if ($NsisPath) { $installerArgs["NsisPath"] = $NsisPath }
    try {
        Write-Host "--- 构建 OMNI CLI 安装器（含 backend 组件）---" -ForegroundColor Yellow
        & (Join-Path $RepoRoot "scripts\make-installer.ps1") @installerArgs
        if ($LASTEXITCODE -ne 0) { throw "OMNI CLI 安装器构建失败" }
        $coreSetupName = "OMNI-CLI-$cliVersion-x64-core-setup.exe"
        $coreInstallerArgs = @{
            Version = $cliVersion
            ExePath = (Join-Path $OutputDir "omni.exe")
            OutputDir = $OutputDir
            OutputName = $coreSetupName
            NoBackends = $true
        }
        if ($NsisPath) { $coreInstallerArgs["NsisPath"] = $NsisPath }
        Write-Host "--- 构建 OMNI CLI 核心安装器（供应用安装器内嵌）---" -ForegroundColor Yellow
        & (Join-Path $RepoRoot "scripts\make-installer.ps1") @coreInstallerArgs
        if ($LASTEXITCODE -ne 0) { throw "OMNI CLI 核心安装器构建失败" }
    } finally {
        Remove-Item -LiteralPath $installerManifest -Force -ErrorAction SilentlyContinue
    }
}
if (-not (Test-Path -LiteralPath $cliSetupPath)) {
    throw "缺少 CLI 安装器：$cliSetupPath；先构建或去掉 -SkipCli"
}

$result = [ordered]@{
    schema = 1
    cliVersion = $cliVersion
    cliInstaller = [ordered]@{
        file = $cliSetupName
        sha256 = Get-Sha256 $cliSetupPath
    }
    cliCoreInstaller = $(if (Test-Path -LiteralPath (Join-Path $OutputDir "OMNI-CLI-$cliVersion-x64-core-setup.exe")) {
        [ordered]@{
            file = "OMNI-CLI-$cliVersion-x64-core-setup.exe"
            sha256 = Get-Sha256 (Join-Path $OutputDir "OMNI-CLI-$cliVersion-x64-core-setup.exe")
        }
    } else { $null })
    bundles = @($bundleResults)
}
# Optional offline build-toolchain archive (produced separately by
# scripts/build-toolchain-archive.py). Include the newest one if present.
$toolchainZips = @(Get-ChildItem -LiteralPath $OutputDir -Filter 'omni-offline-toolchain-*-win-x64.zst' -File -ErrorAction SilentlyContinue | Sort-Object Name -Descending)
if ($toolchainZips.Count -gt 0) {
    $tz = $toolchainZips[0]
    $tzVersion = ""
    if ($tz.Name -match '^omni-offline-toolchain-(.+)-win-x64\.zst$') { $tzVersion = $Matches[1] }
    $result.toolchainOffline = [ordered]@{
        kind = "offline-toolchain"
        version = $tzVersion
        file = $tz.Name
        sha256 = Get-Sha256 $tz.FullName
    }
}
$utf8NoBom = New-Object System.Text.UTF8Encoding($false)
$serviceSet = @($bundleResults | ForEach-Object { [string]$_.service } | Sort-Object -Unique)
$allServicesPresent = (($serviceSet -join ",") -eq "bus,esp,link,motor")
$offlineScript = Join-Path $ScriptDir "build-offline-backend.py"
if (-not $SkipOfflineBackend -and $allServicesPresent -and (Test-Path -LiteralPath $offlineScript)) {
    Write-Host "--- 生成/刷新 offline-backend 离线包（内容未变则复用，变更则递增 patch）---" -ForegroundColor Yellow
    $previewPath = Join-Path $OutputDir ".omni-artifacts.preview.json"
    try {
        [System.IO.File]::WriteAllText($previewPath, (($result | ConvertTo-Json -Depth 8) + "`n"), $utf8NoBom)
        & $py -B $offlineScript --out $OutputDir --artifacts-json $previewPath
        if ($LASTEXITCODE -ne 0) { throw "offline-backend 离线包构建失败" }
    } finally {
        if (Test-Path -LiteralPath $previewPath) { Remove-Item -LiteralPath $previewPath -Force }
    }
} elseif ($SkipOfflineBackend) {
    Write-Host "[artifacts] 跳过自动生成 offline-backend（-SkipOfflineBackend）；沿用已有最新 zst（如有）" -ForegroundColor DarkGray
} else {
    Write-Host "[artifacts] 当前清单仅含 $($serviceSet.Count)/4 个服务，跳过自动生成 offline-backend；沿用已有最新 zst（如有）" -ForegroundColor Yellow
}
$latestOffline = Get-LatestOfflineBackendArchive
if ($null -ne $latestOffline) {
    $bz = $latestOffline
    $bzVersion = ""
    if ($bz.Name -match '^omni-offline-backend-(.+)-win-x64\.zst$') { $bzVersion = $Matches[1] }
    $result.backendOffline = [ordered]@{
        kind = "offline-backend"
        version = $bzVersion
        file = $bz.Name
        sha256 = Get-Sha256 $bz.FullName
    }
}
[System.IO.File]::WriteAllText($manifestPath, (($result | ConvertTo-Json -Depth 8) + "`n"), $utf8NoBom)

$checksumLines = @()
$checksumLines += "$(Get-Sha256 $cliSetupPath)  $cliSetupName"
foreach ($entry in $bundleResults) {
    $checksumLines += "$((Get-Sha256 (Join-Path $BundleOutDir $entry.file)))  bundles/$($entry.file)"
}
if ($result.Contains("toolchainOffline")) {
    $checksumLines += "$($result.toolchainOffline.sha256)  $($result.toolchainOffline.file)"
}
if ($result.Contains("backendOffline")) {
    $checksumLines += "$($result.backendOffline.sha256)  $($result.backendOffline.file)"
}
$checksumLines += "$(Get-Sha256 $manifestPath)  omni-artifacts.json"
[System.IO.File]::WriteAllLines((Join-Path $OutputDir "SHA256SUMS.txt"), $checksumLines, $utf8NoBom)

Write-Host ""
Write-Host "[artifacts] CLI $cliVersion，$($bundleResults.Count) 个 bundles -> $OutputDir" -ForegroundColor Green
