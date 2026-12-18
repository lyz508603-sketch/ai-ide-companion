param(
    [switch]$Standalone,
    [string]$Skin = ""
)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$RepoRoot = (Resolve-Path "$PSScriptRoot\..").Path

function Find-Pythonw {
    $pluginCfg = Join-Path $env:USERPROFILE ".gemini\config\plugins\ai-ide-companion\companion_paths.json"
    if (Test-Path $pluginCfg) {
        try {
            $meta = Get-Content -Raw -Encoding UTF8 $pluginCfg | ConvertFrom-Json
            if ($meta.pythonw -and (Test-Path $meta.pythonw)) { return $meta.pythonw }
            if ($meta.python -and (Test-Path $meta.python)) { return $meta.python }
        } catch {}
    }
    foreach ($name in @("pythonw.exe", "python.exe")) {
        $rt = Join-Path $RepoRoot "runtime\python\$name"
        if (Test-Path $rt) { return $rt }
        $cmd = Get-Command $name -ErrorAction SilentlyContinue
        if ($cmd) { return $cmd.Source }
        foreach ($p in @(
            "$env:LOCALAPPDATA\Programs\Python\Python313\$name",
            "$env:LOCALAPPDATA\Programs\Python\Python312\$name",
            "$env:LOCALAPPDATA\Programs\Python\Python311\$name",
            "$env:LOCALAPPDATA\Programs\Python\Python310\$name",
            "C:\ProgramData\Miniconda3\$name",
            "C:\ProgramData\Anaconda3\$name",
            "$env:USERPROFILE\miniconda3\$name",
            "$env:USERPROFILE\anaconda3\$name"
        )) {
            if (Test-Path $p) { return $p }
        }
    }
    return $null
}

$Pyw = Find-Pythonw
if (-not $Pyw) {
    Write-Host "[错误] 未找到 Python 环境，请先双击运行「一键安装.bat」完成安装。" -ForegroundColor Red
    Read-Host "按回车键退出"
    exit 1
}

if ($Standalone) {
    $Script = Join-Path $RepoRoot "engine\main.py"
    $ArgsList = @("`"$Script`"", "--standalone")
    if ($Skin) { $ArgsList += @("--skin", $Skin) }
} else {
    $Script = Join-Path $RepoRoot "adapters\antigravity\brain_bridge.py"
    $ArgsList = @("`"$Script`"")
    if ($Skin) { $ArgsList += @("--skin", $Skin) }
}

Start-Process -FilePath $Pyw -ArgumentList ($ArgsList -join " ") -WorkingDirectory $RepoRoot
