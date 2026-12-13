# 参与贡献

欢迎提 issue、改皮肤、加适配器。这个项目不大，规则尽量简单：

## 先跑起来

```bash
python -m pip install -r requirements.txt      # PyQt6
python engine/main.py --standalone --skin zipzippipe-gemini
```

只改解析/协议这类不碰界面的东西时，不需要 Qt：

```bash
python -m unittest discover -s tests
node --test tests/js/test_runtime.mjs
```

## 提交前

- 两个测试命令都要绿。解析相关的改动，请**额外用真实日志回放一遍**（`tests/fixtures/` 里的真实记录 + 你手上的一份会话）。
- 改完界面相关代码，真的启动一次进程，看 `http://127.0.0.1:18765/health` 是否正常、猫是否出现。单测覆盖不到启动路径。
- 不要引入硬编码的个人绝对路径（`C:\Users\xxx\...`）。Python 路径走 `engine/config.py` 的探测链，脚本里用相对路径。
- 新增依赖请写进 `requirements.txt` 或 `pyproject.toml`，并说明为什么不能用标准库。

## 代码放哪儿

| 想做的事 | 改哪里 |
| --- | --- |
| 修某种日志记录的解析 | `core/transcript.py`（**唯一**解析层） |
| 让猫对新事件有反应 | `adapters/<agent>/brain_bridge.py` 的事件映射 + `engine/pet_paint.py` 的状态表现 |
| 加一种 agent 支持 | 新建 `adapters/<名字>/`，读日志 → 发事件到 18765，参考 `docs/architecture.md` |
| 改窗口交互、菜单 | `engine/pet_window.py`；菜单单独在 `engine/pet_menu.py` |
| 加皮肤 | 只加目录，不改代码，见 `docs/architecture.md` |

## 提交信息

用 `feat:` / `fix:` / `docs:` / `refactor:` / `test:` / `chore:` 开头，一句话说清「改了什么、为什么」。一个提交只做一件事。

## 许可

提交代码即表示同意以 MIT 释出；提交美术素材请确认你有权以 CC BY-NC-SA 4.0 释出（见 `LICENSE-ASSETS.md`）。
