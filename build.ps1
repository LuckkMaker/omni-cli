<#
.SYNOPSIS
    OMNI CLI 一键构建脚本。

.DESCRIPTION
    默认一次构建全部产物：单文件 omni.exe、wheel + portable zip（发布包）、
    Windows 安装包（Setup.exe）。

    实际工作委托给子脚本，避免重复逻辑：
      scripts/build-exe.ps1        PyInstaller 单文件 exe
      scripts/cli-release.ps1      exe + wheel + zip + SHA256（可签名）
      scripts/make-installer.ps1   NSIS 安装包（可签名）

.PARAMETER Exe
    只构建单文件 exe，不生成发布包与安装包。

.PARAMETER NoRelease
    跳过发布包（wheel + portable zip），仍生成 exe 与安装包。

.PARAMETER NoInstaller
    跳过 Windows 安装包（NSIS Setup.exe）。

.PARAMETER Plan
    只打印将执行的命令，不实际构建（CI/自检用）。

.PARAMETER Clean
    打包前清理发布输出目录。

.PARAMETER SkipBuild
    跳过 PyInstaller，复用已有 dist/omni.exe。

.PARAMETER SkipWheel
    跳过 wheel 构建。

.PARAMETER NoZip
    只组装发布目录，不生成 portable zip。

.PARAMETER OutputDir
    输出目录（exe 默认 dist；发布包默认 dist/cli-release）。

.PARAMETER Python
    exe 模式：指定解释器。

.PARAMETER NsisPath
    安装包模式：makensis.exe 路径；不填则自动查找（PATH / electron-builder 缓存）。

.PARAMETER BumpVersion
    构建前显式升级 CLI 版本：patch / minor / major（默认不升级）。
    只修改 omni_cli/__init__.py 的 __version__；发布说明仍需同步
    docs/changelog.md、README.md 当前版本段与 skills/omni-cli/SKILL.md。

.PARAMETER SignTool / PfxPath / PfxPassword / CertSha1 / CertSubject / TimestampServer / RequireSigned
    发布/安装包模式：代码签名参数，原样透传。

.EXAMPLE
    .\build.ps1                  # 默认：exe + wheel + portable zip + Setup.exe
    .\build.ps1 -Exe             # 只构建 dist\omni.exe
    .\build.ps1 -NoInstaller     # exe + 发布包（未装 NSIS 时）
    .\build.ps1 -BumpVersion minor  # 先升 CLI 版本再构建
    .\build.ps1 -Plan
#>
param(
    [switch]$Exe,
    [switch]$NoRelease,
    [switch]$NoInstaller,
    [switch]$Plan,
    [switch]$Clean,
    [switch]$SkipBuild,
    [switch]$SkipWheel,
    [switch]$NoZip,
    [string]$OutputDir = "",
    [string]$Python = "",
    [string]$NsisPath = "",
    [ValidateSet("none", "patch", "minor", "major")]
    [string]$BumpVersion = "none",
    [string]$SignTool = "",
    [string]$PfxPath = "",
    [string]$PfxPassword = "",
    [string]$CertSha1 = "",
    [string]$CertSubject = "",
    [string]$TimestampServer = "",
    [switch]$RequireSigned
)

$ErrorActionPreference = "Stop"

$ScriptDir      = Split-Path -Parent $MyInvocation.MyCommand.Path
$ExeScript      = Join-Path $ScriptDir "scripts\build-exe.ps1"
$ReleaseScript  = Join-Path $ScriptDir "scripts\cli-release.ps1"
$InstallerScript = Join-Path $ScriptDir "scripts\make-installer.ps1"
$InitFile       = Join-Path $ScriptDir "omni_cli\__init__.py"

$buildRelease   = -not ($Exe -or $NoRelease)
$buildInstaller = -not ($Exe -or $NoInstaller)

$artifactDir = if ($OutputDir) { $OutputDir } else { Join-Path $ScriptDir "dist\release" }
$artifactManifest = Join-Path $artifactDir "omni-artifacts.json"

# 安装器需要 build-artifacts.ps1 产出的 backend 制品。缺少清单或文件时提前失败，
# 避免 build.ps1 静默生成只有 CLI 的“完整”安装包，并跳过 offline-backend zst。
if ($buildInstaller) {
    $backendProblem = $null
    $missingBackendServices = @()
    $presentBackendServices = @()
    if (-not (Test-Path -LiteralPath $artifactManifest)) {
        $backendProblem = "找不到 backend 制品清单：$artifactManifest"
    } else {
        try {
            $backendManifest = Get-Content -LiteralPath $artifactManifest -Raw -Encoding UTF8 | ConvertFrom-Json
        } catch {
            $backendProblem = "无法解析 backend 制品清单：$artifactManifest（$($_.Exception.Message)）"
        }
        if (-not $backendProblem) {
            $bundleEntries = @($backendManifest.bundles)
            if ($bundleEntries.Count -eq 0) {
                $backendProblem = "制品清单中没有 backend bundle：$artifactManifest"
            } else {
                $presentBackendServices = @($bundleEntries |
                    ForEach-Object { ([string]$_.service).ToLowerInvariant() } |
                    Where-Object { $_ } | Sort-Object -Unique)
                $missingBackendServices = @(@("link", "bus", "esp", "motor") |
                    Where-Object { $_ -notin $presentBackendServices })
                $bundleDir = Join-Path $artifactDir "bundles"
                foreach ($entry in $bundleEntries) {
                    $fileName = [string]$entry.file
                    if (-not $fileName) {
                        $backendProblem = "backend 制品清单中存在缺少 file 字段的条目：$artifactManifest"
                        break
                    }
                    $bundlePath = Join-Path $bundleDir $fileName
                    if (-not (Test-Path -LiteralPath $bundlePath)) {
                        $backendProblem = "清单引用的 backend bundle 不存在：$bundlePath"
                        break
                    }
                }
                if (-not $backendProblem -and $missingBackendServices.Count -gt 0) {
                    Write-Host "[build] 警告：制品清单仅含 $($presentBackendServices.Count)/4 个服务，缺少 $($missingBackendServices -join ', ')；本次不会生成全量 offline-backend zst。" -ForegroundColor Yellow
                }
            }
        }
    }
    if ($backendProblem) {
        if ($Plan) {
            Write-Host "[plan] 警告：$backendProblem；实际构建会在此提前退出。" -ForegroundColor Yellow
            Write-Host "[plan] 修复：git submodule update --init --recursive; .\scripts\build-artifacts.ps1" -ForegroundColor Yellow
        } else {
            Write-Host "ERROR: $backendProblem" -ForegroundColor Red
            Write-Host "build.ps1 只编排构建，不会生成 backend bundle 或 offline-backend zst。" -ForegroundColor Red
            Write-Host "请先运行：" -ForegroundColor Yellow
            Write-Host "  git submodule update --init --recursive"
            Write-Host "  .\scripts\build-artifacts.ps1"
            Write-Host "或加 -NoInstaller 只构建 CLI 发布包（不含安装器）。" -ForegroundColor Yellow
            exit 1
        }
    }
}

$previewVersion = $null
if ($BumpVersion -ne "none") {
    $bumpScript = Join-Path $ScriptDir "scripts\bump-version.ps1"
    if (-not (Test-Path -LiteralPath $bumpScript)) {
        Write-Host "ERROR: 找不到 scripts\bump-version.ps1" -ForegroundColor Red
        exit 1
    }
    if ($Plan) {
        $previewVersion = & $bumpScript -Part $BumpVersion -DryRun
        Write-Host "[plan] CLI 版本将按 $BumpVersion 升至 $previewVersion（实际构建时写入 omni_cli/__init__.py）" -ForegroundColor Yellow
    } else {
        $newVersion = & $bumpScript -Part $BumpVersion
        if (-not $newVersion) { Write-Host "ERROR: 版本升级失败" -ForegroundColor Red; exit 1 }
        Write-Host "[build] CLI 版本已升至 $newVersion；请同步 docs/changelog.md、README.md 当前版本段与 skills/omni-cli/SKILL.md" -ForegroundColor Yellow
    }
}

if ($Exe -and ($NoRelease -or $NoInstaller)) {
    Write-Host "ERROR: -Exe 不能与 -NoRelease / -NoInstaller 组合。" -ForegroundColor Red
    exit 2
}
foreach ($script in @($ExeScript, $ReleaseScript, $InstallerScript)) {
    if (-not (Test-Path -LiteralPath $script)) {
        Write-Host "ERROR: 找不到子脚本: $script" -ForegroundColor Red
        exit 1
    }
}

# 版本从包源码读取，避免为了打印版本启动解释器。
$version = $null
if (Test-Path -LiteralPath $InitFile) {
    $init = Get-Content -LiteralPath $InitFile -Raw -Encoding UTF8
    if ($init -match '__version__\s*=\s*"([^"]+)"') { $version = $Matches[1] }
}
if (-not $version) {
    Write-Host "ERROR: 无法从 omni_cli/__init__.py 读取版本。" -ForegroundColor Red
    exit 1
}
if ($previewVersion) { $version = $previewVersion }

function Format-Command([string]$script, [hashtable]$arguments) {
    $parts = @("powershell", "-ExecutionPolicy", "Bypass", "-File", "`"$script`"")
    foreach ($key in ($arguments.Keys | Sort-Object)) {
        $value = $arguments[$key]
        if ($value -is [switch] -or $value -is [bool]) {
            if ($value) { $parts += "-$key" }
        } else {
            $parts += "-$key `"$value`""
        }
    }
    return ($parts -join " ")
}

function Get-SignArguments {
    $sign = @{}
    if ($SignTool) { $sign["SignTool"] = $SignTool }
    if ($PfxPath) { $sign["PfxPath"] = $PfxPath }
    if ($PfxPassword) { $sign["PfxPassword"] = $PfxPassword }
    if ($CertSha1) { $sign["CertSha1"] = $CertSha1 }
    if ($CertSubject) { $sign["CertSubject"] = $CertSubject }
    if ($TimestampServer) { $sign["TimestampServer"] = $TimestampServer }
    if ($RequireSigned) { $sign["RequireSigned"] = $true }
    return $sign
}

function Get-InstallerArguments {
    $arguments = @{ Version = $version }
    # 发布模式下 cli-release.ps1 始终把 exe 放在 dist\release；-OutputDir 只改变
    # portable zip 与安装器的输出目录，因此这里显式指定安装器要打包的 exe。
    if ($buildRelease) { $arguments["ExePath"] = Join-Path $ScriptDir "dist\release\omni.exe" }
    if ($OutputDir) { $arguments["OutputDir"] = $OutputDir }
    if ($NsisPath) { $arguments["NsisPath"] = $NsisPath }
    foreach ($key in (Get-SignArguments).Keys) { $arguments[$key] = (Get-SignArguments)[$key] }
    return $arguments
}

Write-Host ""
Write-Host "==========================================" -ForegroundColor Cyan
Write-Host "  OMNI CLI Build (v$version)" -ForegroundColor Cyan
Write-Host "==========================================" -ForegroundColor Cyan

if ($Plan) {
    if ($buildRelease) {
        $releaseArgs = @{}
        if ($Clean) { $releaseArgs["Clean"] = $true }
        if ($SkipBuild) { $releaseArgs["SkipBuild"] = $true }
        if ($SkipWheel) { $releaseArgs["SkipWheel"] = $true }
        if ($NoZip) { $releaseArgs["NoZip"] = $true }
        if ($OutputDir) { $releaseArgs["OutputDir"] = $OutputDir }
        foreach ($key in (Get-SignArguments).Keys) { $releaseArgs[$key] = (Get-SignArguments)[$key] }
        Write-Host "[plan] $(Format-Command $ReleaseScript $releaseArgs)" -ForegroundColor Yellow
    } else {
        if ($SkipBuild) {
            Write-Host "[plan] 跳过 exe 构建（-SkipBuild），使用 dist\omni.exe" -ForegroundColor Yellow
        } else {
            $exeArgs = @{}
            if ($Python) { $exeArgs["Python"] = $Python }
            if ($OutputDir) { $exeArgs["OutputDir"] = $OutputDir }
            Write-Host "[plan] $(Format-Command $ExeScript $exeArgs)" -ForegroundColor Yellow
        }
    }
    if ($buildInstaller) {
        $installerArgs = Get-InstallerArguments
        $installerArgs["Plan"] = $true
        Write-Host "[plan] $(Format-Command $InstallerScript $installerArgs)" -ForegroundColor Yellow
    }
    exit 0
}

if ($buildRelease) {
    $releaseArgs = @{}
    if ($Clean) { $releaseArgs["Clean"] = $true }
    if ($SkipBuild) { $releaseArgs["SkipBuild"] = $true }
    if ($SkipWheel) { $releaseArgs["SkipWheel"] = $true }
    if ($NoZip) { $releaseArgs["NoZip"] = $true }
    if ($OutputDir) { $releaseArgs["OutputDir"] = $OutputDir }
    foreach ($key in (Get-SignArguments).Keys) { $releaseArgs[$key] = (Get-SignArguments)[$key] }

    Write-Host "--- 发布包：exe + wheel + portable zip ---" -ForegroundColor Yellow
    & $ReleaseScript @releaseArgs
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} else {
    if (-not $SkipBuild) {
        $exeArgs = @{}
        if ($Python) { $exeArgs["Python"] = $Python }
        if ($OutputDir) { $exeArgs["OutputDir"] = $OutputDir }
        Write-Host "--- exe 模式：PyInstaller 单文件 ---" -ForegroundColor Yellow
        & $ExeScript @exeArgs
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    } else {
        Write-Host "--- 跳过 exe 构建（-SkipBuild） ---" -ForegroundColor DarkGray
    }
}

if ($buildInstaller) {
    $installerArgs = Get-InstallerArguments
    Write-Host "--- 安装包：NSIS Setup.exe ---" -ForegroundColor Yellow
    & $InstallerScript @installerArgs
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

    $coreArgs = $installerArgs.Clone()
    $coreArgs["OutputName"] = "OMNI-CLI-$version-x64-core-setup.exe"
    $coreArgs["NoBackends"] = $true
    Write-Host "--- 安装包：NSIS 核心 Setup（供应用内嵌，无 backend）---" -ForegroundColor Yellow
    & $InstallerScript @coreArgs
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}

# Keep the app-facing artifact manifest in sync with the CLI setup just built.
# Applications verify omni-artifacts.json's cliInstaller.sha256, so a rebuild
# through this legacy entrypoint must refresh it automatically.
$artifactScript = Join-Path $ScriptDir "scripts\build-artifacts.ps1"
if ((Test-Path -LiteralPath $artifactManifest) -and (Test-Path -LiteralPath $artifactScript)) {
    Write-Host "--- 刷新 omni-artifacts.json / SHA256SUMS.txt ---" -ForegroundColor Yellow
    $refreshArgs = @{ SkipCli = $true; SkipBundles = $true }
    if ($OutputDir) { $refreshArgs["OutputDir"] = $OutputDir }
    & $artifactScript @refreshArgs
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}

# 汇总本次产物（只列出实际存在的文件）。
$defaultDist = Join-Path $ScriptDir "dist\release"
$exeDir = if ($buildRelease -or -not $OutputDir) { $defaultDist } else { $OutputDir }
$releaseDir = if ($OutputDir) { $OutputDir } else { Join-Path $defaultDist "portable" }
$setupDir = if ($OutputDir) { $OutputDir } else { $defaultDist }
$exeName = if ($IsWindows -or $env:OS -eq "Windows_NT") { "omni.exe" } else { "omni" }
$artifacts = @()
if ($buildRelease -or -not $SkipBuild) { $artifacts += Join-Path $exeDir $exeName }
if ($buildRelease) { $artifacts += Join-Path $releaseDir "omni-cli-$version-win64.zip" }
if ($buildInstaller) { $artifacts += Join-Path $setupDir "OMNI-CLI-$version-x64-setup.exe" }
if ($buildInstaller) { $artifacts += Join-Path $setupDir "OMNI-CLI-$version-x64-core-setup.exe" }
$artifacts += @(Get-ChildItem -LiteralPath $defaultDist -Filter "omni_cli-$version-*.whl" -File -ErrorAction SilentlyContinue |
                ForEach-Object { $_.FullName })

$existing = @($artifacts | Where-Object { Test-Path -LiteralPath $_ })
if ($existing.Count -gt 0) {
    Write-Host ""
    foreach ($path in $existing) {
        $sizeMB = [math]::Round((Get-Item -LiteralPath $path).Length / 1MB, 1)
        Write-Host "产物: $path ($sizeMB MB, v$version)" -ForegroundColor Green
    }
}
