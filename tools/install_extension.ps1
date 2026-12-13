<#
.SYNOPSIS
    将独立反重力适配器扩展 (ai-ide-companion.antigravity-adapter) 安装到本机扩展目录（不修改任何现有插件）。
#>

param(
    [string]$TargetDir = "$env:USERPROFILE\.antigravity\extensions\ai-ide-companion.antigravity-adapter-0.1.0"
)

$SourceDir = (Resolve-Path "$PSScriptRoot\..\adapters\antigravity").Path

Write-Host "[AI-IDE-Companion] 源扩展目录: $SourceDir"
Write-Host "[AI-IDE-Companion] 目标安装目录: $TargetDir"

$ParentDir = Split-Path -Parent $TargetDir
if (-not (Test-Path $ParentDir)) {
    New-Item -ItemType Directory -Force -Path $ParentDir | Out-Null
}

if (Test-Path $TargetDir) {
    Remove-Item -Recurse -Force $TargetDir
}

Copy-Item -Recurse -Force $SourceDir $TargetDir
Write-Host "[AI-IDE-Companion] 安装完成！请重启 Antigravity IDE，插件将自动激活并拉起桌宠。"
