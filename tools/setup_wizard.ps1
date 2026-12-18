param(
    [string]$Python = "",
    [string]$DefaultSkin = "",
    [switch]$Silent,
    [switch]$SkipPip,
    [switch]$SkipAutostart
)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$RepoRoot = (Resolve-Path "$PSScriptRoot\..").Path

Write-Host ""
Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "   Antigravity 桌面宠物伴侣 v0.4.0（可换形象版）一键安装向导" -ForegroundColor Cyan
Write-Host "============================================================" -ForegroundColor Cyan
Write-Host ""

function Find-Python([string]$Explicit, [string]$ExeName) {
    if ($Explicit -and (Test-Path $Explicit)) { return $Explicit }
    $localRt = Join-Path $RepoRoot "runtime\python\$ExeName"
    if (Test-Path $localRt) { return $localRt }
    $cmd = Get-Command $ExeName -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    if ($ExeName -eq "python.exe") {
        $pyLauncher = Get-Command "py.exe" -ErrorAction SilentlyContinue
        if ($pyLauncher) {
            try {
                $found = (& $pyLauncher.Source -3 -c "import sys; print(sys.executable)" 2>$null).Trim()
                if ($found -and (Test-Path $found)) { return $found }
            } catch {}
        }
    }
    foreach ($p in @(
        "$env:LOCALAPPDATA\Programs\Python\Python313\$ExeName",
        "$env:LOCALAPPDATA\Programs\Python\Python312\$ExeName",
        "$env:LOCALAPPDATA\Programs\Python\Python311\$ExeName",
        "$env:LOCALAPPDATA\Programs\Python\Python310\$ExeName",
        "C:\ProgramData\Miniconda3\$ExeName",
        "C:\ProgramData\Anaconda3\$ExeName",
        "$env:USERPROFILE\miniconda3\$ExeName",
        "$env:USERPROFILE\anaconda3\$ExeName"
    )) {
        if (Test-Path $p) { return $p }
    }
    return $null
}

Write-Host "[1/5] 检测 Python 运行环境..." -ForegroundColor Yellow
$PythonExe = Find-Python $Python "python.exe"
if (-not $PythonExe) {
    Write-Host "[错误] 未检测到 Python 3.10+ 环境！" -ForegroundColor Red
    Write-Host "  请先前往 https://www.python.org/downloads/ 下载安装 Python 3.10 或更高版本，" -ForegroundColor White
    Write-Host "  安装时请务必勾选底部的 [Add Python to PATH]，然后再重新双击「一键安装.bat」。" -ForegroundColor White
    exit 1
}
$PyDir = Split-Path -Parent $PythonExe
$PythonwExe = Join-Path $PyDir "pythonw.exe"
if (-not (Test-Path $PythonwExe)) { $PythonwExe = $PythonExe }
$PyVer = (& $PythonExe --version 2>&1)
Write-Host "  已定位 Python：$PythonExe ($PyVer)" -ForegroundColor Green

Write-Host ""
Write-Host "[2/5] 安装桌面宠物运行依赖（PyQt6 / Pillow / Live2D 可选）..." -ForegroundColor Yellow
if (-not $SkipPip) {
    $CoreCheck = & $PythonExe -c "import PyQt6, PIL; print('OK')" 2>$null
    if ($CoreCheck -ne "OK") {
        Write-Host "  正在安装核心依赖 PyQt6 与 Pillow..." -ForegroundColor Gray
        & $PythonExe -m pip install --upgrade "PyQt6>=6.6.0" "Pillow>=10.0.0"
        if ($LASTEXITCODE -ne 0) {
            Write-Host "  默认源较慢，正在切换清华镜像源重试..." -ForegroundColor Yellow
            & $PythonExe -m pip install -i https://pypi.tuna.tsinghua.edu.cn/simple "PyQt6>=6.6.0" "Pillow>=10.0.0"
            if ($LASTEXITCODE -ne 0) {
                throw "核心依赖 PyQt6/Pillow 安装失败，请检查网络连接后重试。"
            }
        }
    } else {
        Write-Host "  核心依赖 PyQt6 与 Pillow 已就绪。" -ForegroundColor Green
    }

    $L2dCheck = & $PythonExe -c "import live2d, OpenGL; print('OK')" 2>$null
    if ($L2dCheck -ne "OK") {
        Write-Host "  正在安装 Live2D 渲染可选依赖（live2d-py / PyOpenGL）..." -ForegroundColor Gray
        & $PythonExe -m pip install "live2d-py>=0.7.0" "PyOpenGL>=3.1.7" 2>$null
        if ($LASTEXITCODE -ne 0) {
            & $PythonExe -m pip install -i https://pypi.tuna.tsinghua.edu.cn/simple "live2d-py>=0.7.0" "PyOpenGL>=3.1.7" 2>$null
        }
        if ($LASTEXITCODE -ne 0) {
            Write-Host "  [提示] Live2D 可选依赖未安装成功，不影响 2.5D 猫娘与自定义 PNG/GIF 形象正常使用。" -ForegroundColor DarkYellow
        } else {
            Write-Host "  Live2D 渲染依赖已安装完成。" -ForegroundColor Green
        }
    } else {
        Write-Host "  Live2D 渲染依赖已就绪。" -ForegroundColor Green
    }
} else {
    Write-Host "  已跳过 pip 依赖安装。" -ForegroundColor Gray
}

Write-Host ""
Write-Host "[3/5] 选择初始默认形象（安装后可随时右键切换或导入自己的图片/GIF/Live2D）..." -ForegroundColor Yellow
$ChosenSkin = $DefaultSkin
if (-not $ChosenSkin) {
    if ($Silent) {
        $ChosenSkin = "zipzippipe-gemini"
    } else {
        Write-Host "  [1] Q版 Gemini 猫娘（2.5D 分层骨骼 + 10态动图 + 20套表情包）[默认推荐]"
        Write-Host "  [2] 魔法少女 Mao（Live2D 原生骨骼模型）"
        Write-Host "  [3] 极简占位小精灵（零素材极简矢量）"
        $ans = Read-Host "请输入编号 (直接回车默认选 1)"
        switch ($ans.Trim()) {
            "2" { $ChosenSkin = "live2d-mao" }
            "3" { $ChosenSkin = "default" }
            default { $ChosenSkin = "zipzippipe-gemini" }
        }
    }
}
Write-Host "  已选默认形象：$ChosenSkin（自由换肤已开启）" -ForegroundColor Green

# 写入初始偏好与创建用户自定义皮肤目录
$UserDir = Join-Path $env:APPDATA "ai-ide-companion"
$UserSkinsDir = Join-Path $UserDir "skins"
New-Item -ItemType Directory -Force -Path $UserSkinsDir | Out-Null
$PrefsFile = Join-Path $UserDir "prefs.json"
$PrefsObj = @{}
if (Test-Path $PrefsFile) {
    try {
        $raw = Get-Content -Raw -Encoding UTF8 $PrefsFile | ConvertFrom-Json
        foreach ($prop in $raw.PSObject.Properties) {
            $PrefsObj[$prop.Name] = $prop.Value
        }
    } catch {}
}
$PrefsObj["skin"] = $ChosenSkin
[System.IO.File]::WriteAllText($PrefsFile, ($PrefsObj | ConvertTo-Json -Depth 4), [System.Text.UTF8Encoding]::new($false))

Write-Host ""
Write-Host "[4/5] 注册 Antigravity 2.0 生命周期插件..." -ForegroundColor Yellow
$EnableAutostart = -not $SkipAutostart
if (-not $Silent -and -not $SkipAutostart) {
    $autoAns = Read-Host "是否开启「随 Antigravity 启动自动拉起、关闭自动退出」开机守卫？(Y/n，默认 Y)"
    if ($autoAns.Trim().ToLower() -eq "n") {
        $EnableAutostart = $false
    }
}

$InstallScript = Join-Path $PSScriptRoot "install_agy2_plugin.ps1"
if ($EnableAutostart) {
    & $InstallScript -Python $PythonExe -Pythonw $PythonwExe -DefaultSkin $ChosenSkin
} else {
    & $InstallScript -Python $PythonExe -Pythonw $PythonwExe -DefaultSkin $ChosenSkin -SkipAutostart
}

Write-Host ""
Write-Host "[5/5] 安装完成！" -ForegroundColor Green
Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "  • 重启或打开 Antigravity 即可自动召唤桌宠，关闭自动退出。" -ForegroundColor White
Write-Host "  • 右键桌宠 → 🎨 切换桌宠形象：可随时切换内置形象，或一键导入 PNG/GIF。" -ForegroundColor White
Write-Host "  • 自定义形象目录：$UserSkinsDir" -ForegroundColor White
Write-Host "    （把任意透明 PNG/GIF 或 Live2D 模型文件夹扔进去，右键刷新即可！）" -ForegroundColor Gray
Write-Host "============================================================" -ForegroundColor Cyan

if (-not $Silent) {
    Write-Host ""
    $launch = Read-Host "是否现在启动桌宠独立预览体验一下？(Y/n，默认 Y)"
    if ($launch.Trim().ToLower() -ne "n") {
        $MainPy = Join-Path $RepoRoot "engine\main.py"
        Start-Process -FilePath $PythonwExe -ArgumentList "`"$MainPy`" --standalone --skin $ChosenSkin" -WorkingDirectory $RepoRoot
        Write-Host "  桌宠已召唤到屏幕右下角，快去戳戳她吧~" -ForegroundColor Green
    }
}
