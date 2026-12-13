# AI IDE Companion — 反重力桌面宠物（第一步）

轻量、开源、模块化的 AI IDE 三合一桌面伴侣底座（采用「透明底层引擎 + 插槽换皮 + 多适配器」架构）。

> 当前版本为 **Step 1：反重力桌面宠物（Antigravity Pet）**，专注跑通桌宠引擎、本地 JSON 总线、反重力独立扩展、计划/任务监听与插槽换皮体系。

## 目录结构

```text
ai-ide-companion/
├── core/                         # 唯一解析层：transcript.jsonl → 归一化事件流（不依赖 Qt / 桌宠 / 皮肤）
│   └── transcript.py
├── engine/                       # 透明底层引擎 (Python + PyQt6 + 零依赖 HTTP Hub)
│   ├── config.py                 #   唯一配置与路径入口（默认值 / config.json / 环境变量 / 命令行）
│   ├── hub_server.py             #   本地 JSON 总线（127.0.0.1:18765）
│   ├── main.py                   #   进程入口：解析参数、起 Hub、开窗口
│   ├── pet_window.py             #   窗口：渲染循环、拖拽、右键菜单入口
│   ├── pet_paint.py              #   绘制：状态特效、脚底状态条、占位猫
│   ├── pet_menu.py               #   右键菜单
│   ├── rigged_pet.py             #   2.5D 骨骼皮肤渲染
│   ├── live2d_canvas.py          #   Live2D 皮肤渲染
│   ├── slot_loader.py            #   皮肤加载与校验
│   ├── bubble_widget.py          #   气泡
│   └── rig_layout.py             #   裁剪部件的画布→目标矩形换算
├── adapters/
│   ├── antigravity/              # 独立反重力 IDE 扩展：只负责找 Python、起进程、发心跳
│   └── antigravity-plugin/       # 反重力 2.0 插件包（会话开始自动拉起）
├── slots/
│   └── pet/                      # 桌宠换皮插槽目录（每个子目录一个皮肤）
├── tests/                        # 真实 transcript 回放测试 + 桥映射测试 + 配置测试 + JS 运行时测试
├── docs/
│   └── architecture.md           # 分层、协议、扩展方式（加适配器 / 加皮肤）
├── protocol/
│   └── schema.json               # 标准 JSON 总线协议（预留多宠/双子星扩展位）
└── tools/
    ├── demo_simulator.py         # 一键模拟调试工具（测试 5 种状态、气泡、心跳退出）
    ├── slim_assets.py            # 资产瘦身：骨骼部件裁到实际不透明区域并回写 box
    └── install_*.ps1             # 安装脚本：扩展、2.0 插件、开机自启
```

## 架构：一份解析，多方订阅

```text
~/.gemini/antigravity/brain/<会话>/.../transcript.jsonl
        │
        ▼  core/transcript.py  (parse_record → 归一化事件)
   turn.start / step / waiting_input / turn.done / turn.abnormal / system.alert / tokens
        │
        ▼  adapters/antigravity/brain_bridge.py  (事件 → Hub 协议，唯一在线消费者)
   127.0.0.1:18765 /event  ──▶  engine/hub_server.py ──▶  桌宠 UI
```

- **解析只写一遍**：`core/transcript.py` 不认识 Qt、不认识桌宠、不认识皮肤；它只把记录变成语义事件。
  历史上的 `plan_watcher.js` 把同一套解析又写了一遍（且因为参数双重编码，进度/提问其实长期解析不到），已删除。
- **JS 只剩启动器**：`extension.js` / `python_runtime.js` / `bridge_launcher.js` 负责「找到 Python、拉起进程、发心跳、看门狗」，
  不再解析任何 transcript 内容。
- **失败可见**：`PLANNER_RESPONSE.status` 不是 DONE、以及会打断你的 `SYSTEM_MESSAGE`，都会以 error 状态如实弹到桌面。

## 自动化测试

```powershell
# Python：解析层 + 桥映射（用真实 transcript 当 fixture）
python -m unittest discover -s tests

# JS：Python 运行时定位 + 桥启动（需要 node，任何 18+ 版本都行）
node --test tests/js/test_runtime.mjs
```

`tests/fixtures/antigravity_transcript.jsonl` 是从真实会话里裁的 9 条记录，覆盖：用户指令、取消回合、
带 `update_steps` / `update_focus` / `ask_question` 的计划回合、两条真的会打断人的系统消息、失败回收。

## 换一台机器怎么跑

扩展按下面的顺序找 Python，找到就用，找不到就明确报错并给出三条解法（不再硬编码 `C:\ProgramData\Miniconda3`）：

1. 扩展设置 `aiIdeCompanion.pythonPath`
2. 环境变量 `AI_IDE_COMPANION_PYTHON`
3. 仓库自带便携运行时 `runtime/python/pythonw.exe`（把 embeddable Python 丢进去即可免装）
4. `PATH` 上的 `pythonw` / `python` / `python3`
5. 常见安装位置（Miniconda / Anaconda / 官网 Python / `%LOCALAPPDATA%\Programs\Python`）

## 配置

所有默认值集中在 `engine/config.py`，优先级从低到高：代码默认值 → `config.json` → 环境变量 → 命令行参数。

- 用户配置：`%APPDATA%\ai-ide-companion\config.json`（Windows）
- 用户偏好（气泡开关、缩放、配额提醒间隔、5h 预算）：`%APPDATA%\ai-ide-companion\prefs.json`，旧版 `engine/.companion_prefs.json` 会自动迁移
- 环境变量：`AI_IDE_COMPANION_HOST`、`AI_IDE_COMPANION_PORT`、`AI_IDE_COMPANION_SKIN`、`AI_IDE_COMPANION_PYTHON`

`config.json` 支持这些键：`host`、`port`、`skin`、`brain_dir`、`quota_snapshot_file`、`skins_dir`、`heartbeat_timeout`、`quota_report_interval_min`、`budget_5h_tokens`。

## 资产瘦身

骨骼部件原本每张都是整画布 654×977 的 RGBA PNG（各约 900KB），其中尾巴只占 143×190、呆毛只占 125×110。
`python tools/slim_assets.py --apply` 会把它们裁到实际不透明区域（外扩 6px），并把「原来在画布的哪个位置」
写进 `rig.json` 的 `parts.<name>.box`，渲染端按 box 画回原位：

- 骨骼部件 4.48MB → 1.08MB
- `slots/pet/zipzippipe-gemini` 全部 PNG 7.23MB → 3.75MB（省 48.1%）
- 离屏渲染逐像素对比：冻结动画后裁剪前后差异 6 个像素 / 270400（0.002%），肉眼不可见

## 快速开始


### 1. 安装引擎依赖（仅需 PyQt6）

```powershell
cd <你的仓库目录>
pip install -r requirements.txt
```

### 2. 独立启动桌宠并运行一键演示

```powershell
# 方式 A：直接启动桌宠（带右键调试菜单，可手动切换 5 种状态与测试气泡）
python engine/main.py --standalone

# 方式 B：联动模拟调试器（完整模拟反重力连接、干活、计划完成、额度告急、心跳超时自动退出）
python tools/demo_simulator.py
```

### 3. 安装反重力 IDE 扩展（随开随关）

将 `adapters/antigravity` 链接或复制到你的 Antigravity IDE / VS Code 本地扩展目录（例如 `%USERPROFILE%\.antigravity\extensions\ai-ide-companion.antigravity-adapter-0.1.0`），重启 Antigravity IDE 即可自动拉起桌宠，关闭或闪退后桌宠会在心跳超时后自动退出。

也可以用脚本一次装好（扩展 + 2.0 插件 + 开机自启）：

```powershell
powershell -ExecutionPolicy Bypass -File tools\install_extension.ps1
powershell -ExecutionPolicy Bypass -File tools\install_agy2_plugin.ps1
```

## 文档

- [docs/architecture.md](docs/architecture.md)：分层与依赖方向、事件协议、怎么加 agent 适配器、怎么加皮肤、测试方法、踩过的坑
- [CONTRIBUTING.md](CONTRIBUTING.md)：跑测试、代码放哪儿、提交约定

## 许可

代码 MIT（见 [LICENSE](LICENSE)）；`slots/pet/` 下的皮肤与美术素材是 CC BY-NC-SA 4.0（见 [LICENSE-ASSETS.md](LICENSE-ASSETS.md)，每个皮肤 `skin.json` 的 `license` 字段为权威声明）。

本项目是个人作品，与 Google / Antigravity 官方无关。
