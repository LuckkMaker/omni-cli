<#
.SYNOPSIS
    显式升级 CLI 语义版本号（只改 omni_cli/__init__.py）。

.DESCRIPTION
    版本号的唯一来源是 omni_cli/__init__.py 的 __version__。本脚本按
    patch / minor / major 递增，供 build.ps1 / build-artifacts.ps1 的
    -BumpVersion 参数调用；不自动修改 README、changelog、skill 等发布文案。

    成功时向 stdout 输出新版本号（供调用方捕获），提示信息走 host。

.PARAMETER Part
    patch / minor / major。

.PARAMETER DryRun
    只计算结果并输出，不写文件。
#>
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet("patch", "minor", "major")]
    [string]$Part,
    [switch]$DryRun
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$InitFile = Join-Path $RepoRoot "omni_cli\__init__.py"
if (-not (Test-Path -LiteralPath $InitFile)) { throw "找不到 $InitFile" }

$text = [System.IO.File]::ReadAllText($InitFile)
$pattern = '__version__\s*=\s*"(\d+)\.(\d+)\.(\d+)"'
$match = [regex]::Match($text, $pattern)
if (-not $match.Success) { throw "无法从 $InitFile 解析 __version__" }
$oldVersion = "$($match.Groups[1].Value).$($match.Groups[2].Value).$($match.Groups[3].Value)"
$major = [int]$match.Groups[1].Value
$minor = [int]$match.Groups[2].Value
$patch = [int]$match.Groups[3].Value
switch ($Part) {
    "major" { $major += 1; $minor = 0; $patch = 0 }
    "minor" { $minor += 1; $patch = 0 }
    "patch" { $patch += 1 }
}
$newVersion = "$major.$minor.$patch"
if (-not $DryRun) {
    $newText = $text.Substring(0, $match.Index) + "__version__ = `"$newVersion`"" +
        $text.Substring($match.Index + $match.Length)
    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    [System.IO.File]::WriteAllText($InitFile, $newText, $utf8NoBom)
    Write-Host "[bump] omni_cli __version__: $oldVersion -> $newVersion" -ForegroundColor Yellow
}
Write-Output $newVersion
