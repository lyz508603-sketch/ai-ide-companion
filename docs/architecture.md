# 架构

一句话：**把「AI 正在干什么」从各家 agent 的私有日志里读出来，归一化成事件，再让任意桌面宠物订阅它。**

```
Antigravity / 其他 agent
        │  写日志
        ▼
~/.gemini/antigravity/brain/<conv>/.system_generated/logs/transcript.jsonl
        │
        ▼  core/transcript.py（唯一解析层，纯标准库，不认识桌宠）
   Event(kind, data)  ──►  turn.start / step / waiting_input / turn.done / turn.abnormal / system.alert / tokens
        │
        ▼  adapters/<agent>/  （适配层：把事件翻译成宠物动作，并负责配额/心跳/生命周期）
   HTTP 127.0.0.1:18765  /event  /health
        │
        ▼  engine/hub.py（桥接总线）
   engine/main.py ─► pet_window.py（Qt 窗口：渲染 / 拖拽 / 右键菜单）
                          │
                          └─► engine/pet_paint.py  绘制
                              engine/pet_menu.py   菜单
                              engine/rigged_pet.py 2.5D 骨骼皮肤
                              engine/live2d_canvas.py Live2D 皮肤
```

## 分层与依赖方向

依赖只能从上往下，反过来就是 bug：

| 层 | 位置 | 可以依赖 | 不可以依赖 |
| --- | --- | --- | --- |
| 解析层 | `core/transcript.py` | 只依赖标准库 | 桌宠、Hub、皮肤、Qt |
| 适配层 | `adapters/**` | `core/`、`engine/config.py`、标准库 | 直接操作 Qt 界面 |
| 总线 | `engine/hub.py` | 标准库 | 解析层之外的任何 agent 细节 |
| 界面 | `engine/pet_window.py` 等 | `engine/*`、`engine/config.py` | 具体某个 agent 的日志格式 |

**为什么要这份约束**：解析规则最容易漂移。以前同一套 `update_steps` / `ask_question` 解析在 Python 和 JS 里各写一遍，改一处必须记得改另一处，两份迟早不一致——事实上就是这样坏掉的（见下面「踩过的坑」）。现在只有 `core/transcript.py` 一份，JS 侧只负责**启动和心跳**。

## 事件协议

`core/transcript.py` 输出 `Event(kind, data)`，共七种：

| kind | 触发时机 | 典型字段 |
| --- | --- | --- |
| `turn.start` | 用户发消息 / agent 继续行动 | `source`（`user` / `continuation`） |
| `step` | 计划进度、阶段文字或最终回复变化 | `phase`、`progress`、`checklist`、`summary` |
| `waiting_input` | agent 向你提问 / 请求确认计划 | `question` 或 `summary` |
| `turn.done` | 一轮结束（状态为 DONE） | `summary` |
| `turn.abnormal` | 一轮以 CANCELED / 异常状态收尾 | `message`、`canceled` |
| `system.alert` | 系统级坏消息（子任务被停、服务重启） | `message`、`interrupted` |
| `tokens` | 出现新的 token 计数 | `input`、`output`、`cache_read`、`hit_rate` |

适配层再决定「哪种事件让猫说什么气泡、做什么动作」。**换一个桌宠皮肤不需要碰解析层，换一个 agent 不需要碰界面层。**

## 配置

所有路径和默认值集中在 `engine/config.py`，解析顺序（后者覆盖前者）：

1. 代码里的默认值
2. `<用户配置目录>/config.json`（Windows 是 `%APPDATA%\ai-ide-companion\config.json`）
3. 环境变量 `AI_IDE_COMPANION_HOST` / `AI_IDE_COMPANION_PORT` / `AI_IDE_COMPANION_SKIN`
4. 命令行参数 `--host` / `--port` / `--skin`

其他可调项：`brain_dir`、`quota_snapshot_file`、`skins_dir`、`heartbeat_timeout`、`quota_report_interval_min`、`budget_5h_tokens`。用户偏好（气泡开关、缩放、配额提醒间隔、预算）写在 `<用户配置目录>/prefs.json`，旧版的 `engine/.companion_prefs.json` 会被一次性迁移。

## 怎么加一个新 agent 适配器

1. 在 `adapters/<名字>/` 写一个适配器：读该 agent 的日志/接口，转换成事件，然后 `POST http://127.0.0.1:18765/event`。
2. 事件格式见 `protocol/schema.json`：`register`、`pet_state`、`bubble`、`heartbeat`、`reload`、`unregister`。
3. 心跳必须发：Hub 超过 `heartbeat_timeout`（默认 15 秒）收不到心跳就认为适配器已死，会自动退出，不留后台进程。
4. agent 有自己的日志格式就照 `adapters/antigravity/brain_bridge.py` 的样子：解析逻辑放进 `core/`，适配器只做翻译与生命周期。

## 怎么加一个皮肤

1. 建目录 `slots/pet/<皮肤名>/`，写 `skin.json`：`id`、`name`、`license`、`statuses`（每个状态对应图，可选 `height_px`）、可选 `rigged`（2.5D 骨骼）或 Live2D 配置。
2. 静态皮肤放一张（或每状态一张）透明底 PNG；2.5D 皮肤放 `rig/` 下的部件图与 `rig.json`（`canvas_size` + 各部件 `box`）。
3. 直接放进去就能在右键菜单里选到，`--skin <皮肤名>` 也能指定，不需要改代码。

## 测试

```
python -m unittest discover -s tests          # 解析层、映射、配置、皮肤布局
node --test tests/js/test_runtime.mjs         # Python 探测与桥启动器
```

`tests/fixtures/antigravity_transcript.jsonl` 是从真实会话里裁出来的记录（已去敏、截断、重编号）。**所有解析逻辑都必须用真实记录回放验证过**——只用自己拼的 fixture 会漏掉真实数据里的怪形态（见下）。

## 踩过的坑（留作教训）

- **真实 transcript 的工具参数是双重编码**：`args.steps` 是「JSON 字符串里再套 JSON」，旧实现只判断 `isinstance(list)`，于是进度清单和提问功能在真实数据上从未生效过。现在有 `decode_jsonish()` 逐层剥壳，并用真实记录做回归。
- **失败要吵**：`PLANNER_RESPONSE.status` 为 CANCELED 或非 DONE、以及系统消息里的「子任务被停 / 服务重启」，旧实现全都不看，猫咪在报错时依然在打呼噜。现在这两种情况都会变成 error 气泡。
- **单测过 ≠ 能跑**：`poll_once` 里引用了重构时丢掉的 `init_status`，单测和回放都不经过那条分支，一启动就 `NameError`。所以每轮改完都要真的启一次进程看 `/health`。
