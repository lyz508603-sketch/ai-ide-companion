param(
    [string]$DefaultSkin = "zipzippipe-gemini",
    [string]$Python = "",
    [string]$Pythonw = ""
)

$RepoRoot = (Resolve-Path "$PSScriptRoot\..").Path
$SrcPlugin = Join-Path $RepoRoot "adapters\antigravity-plugin"
$DstPlugin = Join-Path $env:USERPROFILE ".gemini\config\plugins\ai-ide-companion"

function Resolve-PythonCandidate([string]$Explicit, [string]$Name) {
    if ($Explicit -and (Test-Path $Explicit)) { return $Explicit }
    $runtime = Join-Path $RepoRoot "runtime\python\$Name"
    if (Test-Path $runtime) { return $runtime }
    $cmd = Get-Command $Name -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    return $null
}

$PythonExe = Resolve-PythonCandidate $Python "python.exe"
$PythonwExe = Resolve-PythonCandidate $Pythonw "pythonw.exe"
if (-not $PythonwExe) { $PythonwExe = $PythonExe }
if (-not $PythonExe) {
    throw "没找到 Python。装一个 Python 3.10+ 并勾选 Add to PATH，或用 -Python <路径> 指定。"
}

if (Test-Path $DstPlugin) {
    Remove-Item -Recurse -Force $DstPlugin
}
New-Item -ItemType Directory -Force -Path $DstPlugin | Out-Null
Copy-Item -Recurse -Force "$SrcPlugin\*" $DstPlugin

$AssetsDir = Join-Path $DstPlugin "assets"
New-Item -ItemType Directory -Force -Path $AssetsDir | Out-Null
$LogoSrc = Join-Path $RepoRoot "猫猫基准图.png"
if (Test-Path $LogoSrc) {
    Copy-Item -Force $LogoSrc (Join-Path $AssetsDir "logo.png")
}

$PathsJson = @{
    repo_root    = $RepoRoot
    python       = $PythonExe
    pythonw      = $PythonwExe
    default_skin = $DefaultSkin
} | ConvertTo-Json -Depth 3
[System.IO.File]::WriteAllText((Join-Path $DstPlugin "companion_paths.json"), $PathsJson, [System.Text.UTF8Encoding]::new($false))

$StartScript = Join-Path $DstPlugin "scripts\session_start.py"
$HooksObj = @{
    "ai-ide-companion-autostart" = @{
        "SessionStart" = @(
            @{
                type    = "command"
                command = "`"$PythonExe`" `"$StartScript`""
                timeout = 5
            }
        )
    }
} | ConvertTo-Json -Depth 6
[System.IO.File]::WriteAllText((Join-Path $DstPlugin "hooks.json"), $HooksObj, [System.Text.UTF8Encoding]::new($false))

$AutostartInstaller = Join-Path $PSScriptRoot "install_autostart.ps1"
if (Test-Path $AutostartInstaller) {
    & $AutostartInstaller
}

Write-Host "[AI-IDE-Companion] Antigravity 2.0 plugin installed."
Write-Host "  PluginDir:   $DstPlugin"
Write-Host "  StartScript: $StartScript"
Write-Host "  DefaultSkin: $DefaultSkin"
