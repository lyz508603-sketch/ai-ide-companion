# AI IDE Companion — 反重力桌面宠物（第一步）

轻量、开源、模块化的 AI IDE 三合一桌面伴侣底座（采用「透明底层引擎 + 插槽换皮 + 多适配器」架构）。

> 当前版本为 **Step 1：反重力桌面宠物（Antigravity Pet）**，专注跑通桌宠引擎、本地 JSON 总线、反重力独立扩展、计划/任务监听与插槽换皮体系。

## 目录结构

```text
ai-ide-companion/
├── core/                         # 唯一解析层：transcript.jsonl → 归一化事件流（不依赖 Qt / 桌宠 / 皮肤）
│   └── transcript.py
├── engine/                       # 透明底层引擎 (Python + PyQt6 + 零依赖 HTTP/WS Hub)
├── adapters/
│   └── antigravity/              # 独立反重力 IDE 扩展：只负责找 Python、起进程、发心跳
├── slots/
│   └── pet/                      # 桌宠换皮插槽目录（默认极简占位 + 自定义皮肤包）
├── tests/                        # 真实 transcript 回放测试 + 桥映射测试 + JS 运行时测试
├── protocol/
│   └── schema.json               # 标准 JSON 总线协议（预留多宠/双子星扩展位）
└── tools/
    ├── demo_simulator.py         # 一键模拟调试工具（测试 5 种状态、气泡、心跳退出）
    └── slim_assets.py            # 资产瘦身：骨骼部件裁到实际不透明区域并回写 box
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
cd d:\antigravity\ai-ide-companion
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
