param(
    [string]$Version = "0.4.0",
    [string]$OutputDir = ""
)

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path "$PSScriptRoot\..").Path
$DistDir = if ($OutputDir) { $OutputDir } else { Join-Path $RepoRoot "dist" }
New-Item -ItemType Directory -Force -Path $DistDir | Out-Null

$PkgRootName = "Antigravity-Pet-Companion-v$Version"
$StageShareParent = Join-Path $DistDir "_stage_share"
$StageShare = Join-Path $StageShareParent $PkgRootName
$StageOpenParent = Join-Path $DistDir "_stage_open"
$StageOpen = Join-Path $StageOpenParent "ai-ide-companion-opensource"

Remove-Item -Recurse -Force $StageShareParent, $StageOpenParent -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force -Path $StageShare, $StageOpen | Out-Null

$CoreItems = @(
    "core",
    "engine",
    "adapters",
    "protocol",
    "tools",
    "requirements.txt",
    "pyproject.toml",
    "README.md",
    "LICENSE",
    "LICENSE-ASSETS.md",
    "一键安装.bat",
    "一键卸载.bat",
    "启动桌宠(连接Antigravity).bat",
    "独立预览(无需Antigravity).bat"
)

foreach ($item in $CoreItems) {
    $src = Join-Path $RepoRoot $item
    if (Test-Path $src) {
        Copy-Item -Recurse -Force $src (Join-Path $StageShare $item)
        Copy-Item -Recurse -Force $src (Join-Path $StageOpen $item)
    }
}

# 1. 纯净开源版只保留 default 占位皮肤与指引
$OpenSlotsPet = Join-Path $StageOpen "slots\pet"
New-Item -ItemType Directory -Force -Path $OpenSlotsPet | Out-Null
foreach ($sub in @("default", "如何添加自定义形象.txt")) {
    $p = Join-Path $RepoRoot "slots\pet\$sub"
    if (Test-Path $p) {
        Copy-Item -Recurse -Force $p (Join-Path $OpenSlotsPet $sub)
    }
}

# 2. 完整可换形象分发版：包含全部 3 套内置形象（2.5D 猫娘 + Live2D Mao + 极简小精灵）
$FullSlots = Join-Path $RepoRoot "slots"
if (Test-Path $FullSlots) {
    Copy-Item -Recurse -Force $FullSlots (Join-Path $StageShare "slots")
}

# 写入简明快速上手说明
$QuickStart = @"
============================================================
   Antigravity 桌面宠物伴侣 v$Version（可换形象分发版）
============================================================

【一、30 秒快速安装】
1. 确保电脑已安装 Python 3.10+（安装时勾选 Add Python to PATH）与 Antigravity。
2. 将本压缩包解压到固定文件夹（建议英文路径，如 D:\Antigravity-Pet）。
3. 双击运行「一键安装.bat」，按提示回车即可自动安装依赖并注册 Antigravity 插件！

【二、如何更换形象】
• 内置 3 套形象开箱即用：
  1) Q版 Gemini 猫娘（zipzippipe-gemini）：2.5D 分层骨骼 + 10 态动图 + 20 套动态表情包
  2) 魔法少女 Mao（live2d-mao）：原生 Live2D 骨骼模型（眨眼 + 鼠标跟随 + 动作表情）
  3) 极简小精灵（default）：零素材极简矢量萌宠
• 右键桌宠 → 🎨 切换桌宠形象：
  - 点击任意形象实时切换（自动记忆）；
  - 点击「➕ 导入图片 / GIF 作为新形象...」选任意透明 PNG/GIF，3 秒变身专属桌宠；
  - 点击「📂 打开自定义形象目录」，把任意 Live2D 模型文件夹扔进去即可零配置加载！
• 也可以直接在 Antigravity 对话中说：“把桌宠切换到 live2d-mao”。

【三、桌面快捷手势】
• 单击 1 次：弹出当前任务步骤清单
• 双击 2 次：弹出 5 小时滚动额度与今日 Token 用量卡片
• 连戳 3 次：触发分部位彩蛋动作（摸头贴贴 / 戳脸害羞 / 戳身子哈气）
• 点击气泡：一键切回 Antigravity 窗口
• 鼠标滚轮：缩放桌宠大小（0.6x ~ 1.8x，自动记忆）

【四、不需要 Antigravity 先体验？】
直接双击「独立预览(无需Antigravity).bat」即可在桌面预览、换装和玩表情包！

【五、卸载】
双击「一键卸载.bat」即可自动移除插件与开机守卫（默认保留你的自定义形象目录）。
"@
[System.IO.File]::WriteAllText((Join-Path $StageShare "快速上手说明.txt"), $QuickStart, [System.Text.UTF8Encoding]::new($false))

# 清理个人缓存与多余大参考图，瘦身安装包体积
foreach ($st in @($StageShare, $StageOpen)) {
    Get-ChildItem -Path $st -Recurse -Directory -Filter "__pycache__" -ErrorAction SilentlyContinue | Remove-Item -Recurse -Force
    Get-ChildItem -Path $st -Recurse -File -Filter ".companion_prefs.json" -ErrorAction SilentlyContinue | Remove-Item -Force
    Get-ChildItem -Path $st -Recurse -File -Filter "reference_chibi*.png" -ErrorAction SilentlyContinue | Remove-Item -Force
}

$ZipShare = Join-Path $DistDir "Antigravity-桌宠伴侣-v$Version-可换形象版.zip"
$ZipOpen = Join-Path $DistDir "ai-ide-companion-v$Version-opensource.zip"
Remove-Item -Force $ZipShare, $ZipOpen -ErrorAction SilentlyContinue

Compress-Archive -Path $StageShare -DestinationPath $ZipShare -CompressionLevel Optimal
Compress-Archive -Path $StageOpen -DestinationPath $ZipOpen -CompressionLevel Optimal
Remove-Item -Recurse -Force $StageShareParent, $StageOpenParent -ErrorAction SilentlyContinue

Write-Host "PACKAGE_DONE:"
Get-Item $ZipShare, $ZipOpen | Select-Object Name, @{N="SizeMB";E={[math]::Round($_.Length/1MB, 2)}}, FullName | Format-Table -AutoSize
