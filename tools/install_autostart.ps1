param(
    [string]$Pythonw = ""
)

$RepoRoot = (Resolve-Path "$PSScriptRoot\..").Path
$WatchdogScript = Join-Path $RepoRoot "engine\antigravity_watchdog.py"

function Resolve-Pythonw([string]$Explicit) {
    if ($Explicit -and (Test-Path $Explicit)) { return $Explicit }
    $runtime = Join-Path $RepoRoot "runtime\python\pythonw.exe"
    if (Test-Path $runtime) { return $runtime }
    $cmd = Get-Command pythonw -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    $py = Get-Command python -ErrorAction SilentlyContinue
    if ($py) { return $py.Source }
    return $null
}

$PythonwExe = Resolve-Pythonw $Pythonw
if (-not $PythonwExe) {
    throw "Python not found. Install Python 3.10+ (Add to PATH) or pass -Pythonw <path>."
}
$Pythonw = $PythonwExe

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
