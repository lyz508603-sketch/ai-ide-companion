param()

$RepoRoot = (Resolve-Path "$PSScriptRoot\..").Path
$WatchdogScript = Join-Path $RepoRoot "engine\antigravity_watchdog.py"

$Pythonw = "C:\ProgramData\Miniconda3\pythonw.exe"
if (-not (Test-Path $Pythonw)) {
    $cmd = Get-Command pythonw -ErrorAction SilentlyContinue
    if ($cmd) { $Pythonw = $cmd.Source } else { $Pythonw = "pythonw.exe" }
}

$StartupDir = [Environment]::GetFolderPath("Startup")
$VbsPath = Join-Path $StartupDir "AI-IDE-Companion-Watchdog.vbs"

$VbsContent = @"
Set WshShell = CreateObject("WScript.Shell")
WshShell.CurrentDirectory = "$RepoRoot"
WshShell.Run """$Pythonw"" ""$WatchdogScript""", 0, False
"@

[System.IO.File]::WriteAllText($VbsPath, $VbsContent, [System.Text.UTF8Encoding]::new($false))

Write-Host "[AI-IDE-Companion] Windows startup watchdog installed."
Write-Host "  Startup VBS: $VbsPath"
Write-Host "  Watchdog:    $WatchdogScript"
