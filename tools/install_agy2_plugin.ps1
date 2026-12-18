param(
    [string]$Python = "",
    [string]$Pythonw = "",
    [string]$DefaultSkin = "zipzippipe-gemini",
    [string]$LockSkin = "",
    [switch]$SkipAutostart
)

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path "$PSScriptRoot\..").Path
$SrcPlugin = Join-Path $RepoRoot "adapters\antigravity-plugin"
$DstPlugin = Join-Path $env:USERPROFILE ".gemini\config\plugins\ai-ide-companion"

function Resolve-PythonCandidate([string]$Explicit, [string]$Name) {
    if ($Explicit -and (Test-Path $Explicit)) { return $Explicit }
    $runtime = Join-Path $RepoRoot "runtime\python\$Name"
    if (Test-Path $runtime) { return $runtime }
    $cmd = Get-Command $Name -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    foreach ($fallback in @(
        "C:\ProgramData\Miniconda3\$Name",
        "C:\ProgramData\Anaconda3\$Name",
        "$env:LOCALAPPDATA\Programs\Python\Python313\$Name",
        "$env:LOCALAPPDATA\Programs\Python\Python312\$Name",
        "$env:LOCALAPPDATA\Programs\Python\Python311\$Name"
    )) {
        if (Test-Path $fallback) { return $fallback }
    }
    return $null
}

$PythonExe = Resolve-PythonCandidate $Python "python.exe"
$PythonwExe = Resolve-PythonCandidate $Pythonw "pythonw.exe"
if (-not $PythonwExe) { $PythonwExe = $PythonExe }
if (-not $PythonExe) {
    throw "Python not found. Install Python 3.10+ (Add to PATH) or pass -Python <path>."
}

if (Test-Path $DstPlugin) {
    Remove-Item -Recurse -Force $DstPlugin
}
New-Item -ItemType Directory -Force -Path $DstPlugin | Out-Null
Copy-Item -Recurse -Force "$SrcPlugin\*" $DstPlugin

$AssetsDir = Join-Path $DstPlugin "assets"
New-Item -ItemType Directory -Force -Path $AssetsDir | Out-Null
$LogoSrc = Join-Path $RepoRoot "slots\pet\zipzippipe-gemini\idle.png"
$RootPng = Get-ChildItem -Path $RepoRoot -Filter "*.png" -File -ErrorAction SilentlyContinue | Select-Object -First 1
if ($RootPng) {
    $LogoSrc = $RootPng.FullName
}
if (Test-Path $LogoSrc) {
    Copy-Item -Force $LogoSrc (Join-Path $AssetsDir "logo.png")
}

$PathsJson = @{
    repo_root    = $RepoRoot
    python       = $PythonExe
    pythonw      = $PythonwExe
    default_skin = $DefaultSkin
    locked_skin  = $LockSkin
} | ConvertTo-Json -Depth 3
[System.IO.File]::WriteAllText((Join-Path $DstPlugin "companion_paths.json"), $PathsJson, [System.Text.UTF8Encoding]::new($false))

# 若未锁定形象，自动写入支持自由换形象与自定义导入的插件元信息、规则与 Skill 手册
if (-not $LockSkin) {
    $PluginJson = @{
        name             = "ai-ide-companion"
        displayName      = "Antigravity 桌面宠物伴侣（可换形象版）"
        version          = "0.4.0"
        description      = "与 Antigravity 全栈联动的桌面宠物伴侣：支持 2.5D 骨骼猫娘、Live2D 模型与一键导入自定义 PNG/GIF 形象，通过全套生命周期 Hooks 实时同步思考、工具执行、提问、完成与报错，并实时播报任务进度与 5 小时滚动额度。"
        logo             = "assets/logo.png"
        suggestedPrompts = @(
            "让桌面上的桌宠立即播报一次当前额度与任务进度",
            "把桌面上的桌宠切换到 live2d-mao（魔法少女 Mao）形象",
            "让桌面上的桌宠表演一个傲娇哈气表情包动作",
            "查看桌宠在线状态和当前所有可用形象"
        )
    } | ConvertTo-Json -Depth 4
    [System.IO.File]::WriteAllText((Join-Path $DstPlugin "plugin.json"), $PluginJson, [System.Text.UTF8Encoding]::new($false))

    $RulesMd = @"
# Antigravity 桌面宠物伴侣联动规则

你与用户桌面上运行的 **AI IDE 桌面宠物伴侣**（支持多形象自由切换与自定义图片/GIF/Live2D 导入）是绑定在一起的原生桌面分身：

1. **自动生命周期联动（无需手工刷状态）**：
   - 插件已通过 ``SessionStart``、``PreInvocation``、``PreToolUse``、``PostToolUse``、``Stop`` 全套生命周期 Hooks 和本地 ``brain_bridge.py`` 自动把你的思考、工具调用、提问、任务进度、完成、报错与 5h 额度实时同步给桌宠。
   - 因此日常对话中**不要**在每一步额外调用终端命令向桌宠推送常规状态，保持零额外延迟。

2. **主动交互与形象切换**：
   - 当用户明确要你与桌宠互动（例如：让桌宠说句话、切换形象、播报额度、弹出任务清单、表演表情包动作、查看在线状态或热重启桌宠）时，先读取 ``pet`` skill，再通过本地总线 ``http://127.0.0.1:18765`` 执行。
   - 可通过 ``GET /health`` 查看当前 ``available_skins``，通过 ``POST /event`` 发送 ``{"type": "set_skin", "skin": "<skin_id>"}`` 帮用户即时切换形象。
   - 在完成特别耗时的长任务或需要跨窗口提醒用户的关键节点时，可按需通过总线发一条简短气泡。
"@
    [System.IO.File]::WriteAllText((Join-Path $DstPlugin "rules\AGENTS.md"), $RulesMd, [System.Text.UTF8Encoding]::new($false))

    $SkillMd = @"
---
name: pet
description: 控制与 Antigravity 深度绑定的桌面宠物伴侣（查看在线状态与可用形象、切换皮肤形象、推送星空气泡、立即播报额度/进度、表演表情包动作或原地热重启）。
---

# Antigravity 桌面宠物伴侣控制手册（可换形象版）

桌宠是与 Antigravity 原生绑定的专属桌面分身，支持内置 2.5D 猫娘、Live2D 模型与自定义图片/GIF 形象自由切换，本地通信总线位于 ``http://127.0.0.1:18765``：

## 常用本地总线接口
- **健康检查、当前快照与可用形象列表**：``GET http://127.0.0.1:18765/health``（返回 ``pet.skin`` 与 ``pet.available_skins``）
- **推送事件**：``POST http://127.0.0.1:18765/event``（JSON，``Content-Type: application/json``）
  - **切换桌宠形象**：
    ``````json
    {"type": "set_skin", "skin": "live2d-mao"}
    ``````
    内置形象 ID：``zipzippipe-gemini``（Q 版 Gemini 猫娘 2.5D 骨骼）、``live2d-mao``（魔法少女 Mao Live2D）、``default``（极简占位小精灵），以及用户自行导入的任意皮肤 ID。
  - **发气泡提醒**：
    ``````json
    {"type": "bubble", "status": "idle", "title": "反重力提示", "message": "这里写你想让桌宠说的话", "sticker": "sparkle", "notify": true}
    ``````
  - **表演表情包动作**：
    ``````json
    {"type": "meme", "meme_id": "hiss"}
    ``````
    常用 ``meme_id``：``hiss``（傲娇哈气）、``love``（星星眼贴贴）、``shy``（害羞躲闪）、``wink``（俏皮眨眼）、``milktea``（摸鱼喝奶茶）、``proud``（得意叉腰）、``cheer``（完工撒花）、``stare``（无语盯）、``question``（问号思考）、``crash``（宕机燃尽）、``sleepy``（摸鱼打盹）、``peek``（躲猫猫偷看）、``dizzy``（晕头转向）、``beg``（可怜求投喂）。
  - **立即播报当前额度卡片**：
    ``````json
    {"type": "announce_quota"}
    ``````
  - **弹出当前任务步骤清单**：
    ``````json
    {"type": "show_steps"}
    ``````
  - **原地热重启桌宠**：
    ``````json
    {"type": "reload"}
    ``````

## 桌面快捷手势与换形象方式
- **单击 1 次**：弹出当前任务步骤清单
- **双击 2 次**：弹出当前额度与 5h/今日 Token 消耗卡片
- **连戳 3 次**：触发分部位彩蛋表情包（摸头贴贴 / 戳脸害羞 / 戳身子哈气）
- **点击星空气泡**：一键切回 Antigravity 窗口
- **鼠标滚轮**：随时缩放桌宠大小（``0.6x ~ 1.8x``，自动记忆）
- **右键 → 🎨 切换桌宠形象**：一键切换内置形象，或点击「➕ 导入图片/GIF 作为新形象...」直接导入任意透明图片/动图，或打开自定义目录直接扔进 Live2D 模型文件夹。
"@
    [System.IO.File]::WriteAllText((Join-Path $DstPlugin "skills\pet\SKILL.md"), $SkillMd, [System.Text.UTF8Encoding]::new($false))
}

$HookScript = Join-Path $DstPlugin "scripts\agy_hook.py"
$HookCmd = "`"$PythonExe`" `"$HookScript`""
$HooksObj = [ordered]@{
    "ai-ide-companion-lifecycle" = [ordered]@{
        "SessionStart" = @(
            [ordered]@{
                type    = "command"
                command = $HookCmd
                timeout = 5
            }
        )
        "PreInvocation" = @(
            [ordered]@{
                type    = "command"
                command = $HookCmd
                timeout = 3
            }
        )
        "PreToolUse" = @(
            [ordered]@{
                matcher = "*"
                hooks   = @(
                    [ordered]@{
                        type    = "command"
                        command = $HookCmd
                        timeout = 3
                    }
                )
            }
        )
        "PostToolUse" = @(
            [ordered]@{
                matcher = "*"
                hooks   = @(
                    [ordered]@{
                        type    = "command"
                        command = $HookCmd
                        timeout = 3
                    }
                )
            }
        )
        "Stop" = @(
            [ordered]@{
                type    = "command"
                command = $HookCmd
                timeout = 3
            }
        )
    }
} | ConvertTo-Json -Depth 8
[System.IO.File]::WriteAllText((Join-Path $DstPlugin "hooks.json"), $HooksObj, [System.Text.UTF8Encoding]::new($false))

if (-not $SkipAutostart) {
    $AutostartInstaller = Join-Path $PSScriptRoot "install_autostart.ps1"
    if (Test-Path $AutostartInstaller) {
        try {
            & $AutostartInstaller -Pythonw $PythonwExe
        } catch {
            Write-Warning "[AI-IDE-Companion] Autostart setup skipped: $_"
        }
    }
}

Write-Host "[AI-IDE-Companion] Antigravity 2.0 plugin installed."
Write-Host "  PluginDir:   $DstPlugin"
Write-Host "  HookScript:  $HookScript"
Write-Host "  DefaultSkin: $DefaultSkin"
if ($LockSkin) {
    Write-Host "  LockedSkin:  $LockSkin"
} else {
    Write-Host "  SkinMode:    Free-Switch Enabled (Right-click pet to change or import custom skins)"
}
