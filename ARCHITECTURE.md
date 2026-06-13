# hookcats Architecture

> 自包含 Windows 桌面 AI 宠物 — 不依赖 OpenPet，一个 Python 文件搞定。

## 组件

```
hookcats.py ──┬── HTTP server (127.0.0.1:17322)  ← 接收 hook 事件
              │
              ├── tkinter PetWindow            ← 透明桌面宠物窗口
              │     ├── 8x8 像素网格渲染
              │     ├── 6 种状态 × 4 帧动画
              │     ├── 气泡提示
              │     └── 拖拽移动
              │
              └── event_queue                  ← 线程间事件传递

hookcats_bridge.py  ← Hook CLI 桥接（由 Claude/Codex hook 调用）
    │
    └── POST http://127.0.0.1:17322/api/event

install.py  ← 安装/卸载 hook 到 Claude/Codex 配置文件
```

## 数据流

```
1. Claude Code 触发 PreToolUse hook
2. Hook 机制调用 hookcats_bridge.py --tool claude-code --event pre_tool_use
3. bridge 读取 stdin JSON payload，提取 tool_name
4. 映射 pre_tool_use → tool-running
5. POST {"type":"tool-running","message":"执行: Bash"} 到 daemon
6. daemon 将事件放入线程安全队列
7. 宠物窗口 poll 到事件，切换状态 + 显示气泡
8. 像素动画循环切换帧（8 FPS）
```

## 状态机

```
    UserPromptSubmit ──→ thinking ──→ (自动过渡)
    PreToolUse ──→ tool-running
    PostToolUse / Stop ──→ success ──(2s)──→ idle
    PostToolUseFailure ──→ failure ──(3s)──→ idle
    PermissionRequest / AskUser ──→ attention
    SessionStart / SessionEnd ──→ (不改变状态)
```

终态（success, failure）有自动回落计时器，过期后回到 idle。

## 像素宠物

每个状态有一套 4 帧 8×8 网格的像素数据，以颜色索引编码：

| 索引 | 颜色 | 用途 |
|------|------|------|
| 0 | 透明 | 背景 |
| 1 | #1a1a2e | 深灰蓝 — 轮廓/耳朵尖 |
| 2 | #e8a87c | 橘猫主体 |
| 3 | #f5d5b8 | 浅橘 — 肚皮/嘴 |
| 4 | #2d2d2d | 黑 — 眼睛/鼻子 |
| 5 | #ff6b6b | 红 — 腮红/举手 |
| 6 | #fff | 白 — 眼睛高光 |

每帧渲染为 tkinter Canvas 上的 20px×20px 矩形。

## 窗口特性

- `overrideredirect(True)` — 无边框
- `attributes("-topmost", True)` — 始终置顶
- `attributes("-transparentcolor", "#010101")` — 透明背景
- 左键拖拽移动，右键菜单退出
