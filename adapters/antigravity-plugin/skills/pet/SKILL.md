---
name: pet
description: 控制与 Antigravity 深度绑定的桌面宠物伴侣（查看在线状态与可用形象、切换皮肤形象、推送星空气泡、立即播报额度/进度、表演表情包动作或原地热重启）。
---

# Antigravity 桌面宠物伴侣控制手册（可换形象版）

桌宠是与 Antigravity 原生绑定的专属桌面分身，支持内置 2.5D 猫娘、Live2D 模型与自定义图片/GIF 形象自由切换，本地通信总线位于 `http://127.0.0.1:18765`：

## 常用本地总线接口
- **健康检查、当前快照与可用形象列表**：`GET http://127.0.0.1:18765/health`（返回 `pet.skin` 与 `pet.available_skins`）
- **推送事件**：`POST http://127.0.0.1:18765/event`（JSON，`Content-Type: application/json`）
  - **切换桌宠形象**：
    ```json
    {"type": "set_skin", "skin": "live2d-mao"}
    ```
    内置形象 ID：`zipzippipe-gemini`（Q 版 Gemini 猫娘 2.5D 骨骼）、`live2d-mao`（魔法少女 Mao Live2D）、`default`（极简占位小精灵），以及用户自行导入的任意皮肤 ID。
  - **发气泡提醒**：
    ```json
    {"type": "bubble", "status": "idle", "title": "反重力提示", "message": "这里写你想让桌宠说的话", "sticker": "sparkle", "notify": true}
    ```
  - **表演表情包动作**：
    ```json
    {"type": "meme", "meme_id": "hiss"}
    ```
    常用 `meme_id`：`hiss`（傲娇哈气）、`love`（星星眼贴贴）、`shy`（害羞躲闪）、`wink`（俏皮眨眼）、`milktea`（摸鱼喝奶茶）、`proud`（得意叉腰）、`cheer`（完工撒花）、`stare`（无语盯）、`question`（问号思考）、`crash`（宕机燃尽）、`sleepy`（摸鱼打盹）、`peek`（躲猫猫偷看）、`dizzy`（晕头转向）、`beg`（可怜求投喂）。
  - **立即播报当前额度卡片**：
    ```json
    {"type": "announce_quota"}
    ```
  - **弹出当前任务步骤清单**：
    ```json
    {"type": "show_steps"}
    ```
  - **原地热重启桌宠**：
    ```json
    {"type": "reload"}
    ```

## 桌面快捷手势与换形象方式
- **单击 1 次**：弹出当前任务步骤清单
- **双击 2 次**：弹出当前额度与 5h/今日 Token 消耗卡片
- **连戳 3 次**：触发分部位彩蛋表情包（摸头贴贴 / 戳脸害羞 / 戳身子哈气）
- **点击星空气泡**：一键切回 Antigravity 窗口
- **鼠标滚轮**：随时缩放桌宠大小（`0.6x ~ 1.8x`，自动记忆）
- **右键 → 🎨 切换桌宠形象**：一键切换内置形象，或点击「➕ 导入图片/GIF 作为新形象...」直接导入任意透明图片/动图，或打开自定义目录直接扔进 Live2D 模型文件夹。
