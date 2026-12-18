param(
    [switch]$RemoveUserData
)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

Write-Host ""
Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "       Antigravity 桌面宠物伴侣 — 一键卸载工具" -ForegroundColor Cyan
Write-Host "============================================================" -ForegroundColor Cyan

$UnAutostart = Join-Path $PSScriptRoot "uninstall_autostart.ps1"
if (Test-Path $UnAutostart) {
    & $UnAutostart
}

$PluginDir = Join-Path $env:USERPROFILE ".gemini\config\plugins\ai-ide-companion"
if (Test-Path $PluginDir) {
    Remove-Item -Recurse -Force $PluginDir
    Write-Host "[已移除] Antigravity 插件目录：$PluginDir" -ForegroundColor Green
} else {
    Write-Host "[跳过] 未发现已安装的插件目录。" -ForegroundColor Gray
}

$UserDir = Join-Path $env:APPDATA "ai-ide-companion"
if ($RemoveUserData -and (Test-Path $UserDir)) {
    Remove-Item -Recurse -Force $UserDir
    Write-Host "[已移除] 用户偏好与自定义形象目录：$UserDir" -ForegroundColor Yellow
} elseif (Test-Path $UserDir) {
    Write-Host "[已保留] 自定义形象与偏好目录：$UserDir（如需彻底删除请手动清理）" -ForegroundColor Cyan
}

Write-Host ""
Write-Host "卸载完成！重启 Antigravity 后生效。" -ForegroundColor Green
