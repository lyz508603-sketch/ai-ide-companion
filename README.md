# AI IDE Companion — 反重力桌面宠物（第一步）

轻量、开源、模块化的 AI IDE 三合一桌面伴侣底座（采用「透明底层引擎 + 插槽换皮 + 多适配器」架构）。

> 当前版本为 **Step 1：反重力桌面宠物（Antigravity Pet）**，专注跑通桌宠引擎、本地 JSON 总线、反重力独立扩展、计划/任务监听与插槽换皮体系。

## 目录结构

```text
ai-ide-companion/
├── engine/                       # 透明底层引擎 (Python + PyQt6 + 零依赖 HTTP/WS Hub)
├── adapters/
│   └── antigravity/              # 独立反重力 IDE 扩展 (activationEvents: ["*"])
├── slots/
│   └── pet/                      # 桌宠换皮插槽目录（默认极简占位 + 自定义皮肤包）
├── protocol/
│   └── schema.json               # 标准 JSON 总线协议（预留多宠/双子星扩展位）
└── tools/
    └── demo_simulator.py         # 一键模拟调试工具（测试 5 种状态、气泡、心跳退出）
```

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
