param()

$StartupDir = [Environment]::GetFolderPath("Startup")
$VbsPath = Join-Path $StartupDir "AI-IDE-Companion-Watchdog.vbs"

if (Test-Path $VbsPath) {
    Remove-Item -Force $VbsPath
    Write-Host "[AI-IDE-Companion] Removed startup watchdog: $VbsPath"
} else {
    Write-Host "[AI-IDE-Companion] Startup watchdog not installed."
}
