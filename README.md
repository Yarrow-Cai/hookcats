# hookcats 🐱

> Windows 桌面 AI 宠物 Hook 插件 —— **hook** 驱动 **cats**（宠物）

Claude Code / Codex CLI 工作时，桌面宠物自动跟随状态变化：思考、执行工具、完成、出错、需要关注。

**hookcats 本身不渲染宠物**，它只是一个 hook 桥接插件——把 AI agent 的生命周期事件翻译成 [OpenPet](https://github.com/X-T-E-R/OpenPet) 的 HTTP API 调用。

## 架构

```
Claude Code / Codex CLI
    │  hook 事件
    ▼
~/.claude/settings.json  /  ~/.codex/hooks.json
    │  调用 bridge
    ▼
hookcats_bridge.py       ← 这个项目
    │  POST /api/event
    ▼
OpenPet (127.0.0.1:17321)
    │  桌面宠物动画
    ▼
桌 面 宠 物 🐱
```

## 特性

- **静默模式** — OpenPet 没跑时自动跳过，不阻塞 agent，不报错
- **30 秒冷却** — 首次连接失败后 30 秒内不再重试，节约 CPU
- **安全 merge** — 安装 hook 不覆盖用户已有的 hook 配置，自动备份
- **双平台支持** — Claude Code（10 事件）+ Codex CLI（6 事件）

## 快速开始

```bash
# 1. 启动 OpenPet（桌面宠物运行时）
# 2. 安装 hook
cd hookcats
python install.py

# 3. 打开 Claude Code / Codex CLI 开始工作
# 宠物会自动跟着变化！
```

### 状态映射

| Agent 事件 | 宠物表现 |
|-----------|---------|
| UserPromptSubmit | 🤔 thinking |
| PreToolUse | 🔧 tool-running |
| PostToolUse / Stop | ✅ success |
| PostToolUseFailure | ❌ failure |
| PermissionRequest / AskUser | ⚠ attention |

### 卸载

```bash
python install.py --uninstall
```

## 致谢

本项目融合了两个优秀开源项目的设计思路：

- **[BinaryFroggy/Hopet](https://github.com/BinaryFroggy/Hopet)** — macOS AI 桌面宠物，提供了完整的 **hook 注册机制**（`~/.claude/settings.json` + `~/.codex/hooks.json` 的 JSON merge 策略）和 **10+6 事件映射方案**。hookcats 的 `install.py` 核心逻辑直接参考了 Hopet 的 `HookInstaller.swift` 和 `HookScriptTemplates.swift`。

- **[X-T-E-R/OpenPet](https://github.com/X-T-E-R/OpenPet)** — 跨平台（Windows/macOS/Linux）桌面宠物运行时，提供了透明置顶窗口渲染和 **HTTP API**（`POST /api/event`）控制接口。hookcats 的 `hookcats_bridge.py` 将 hook 事件翻译为 OpenPet 的 companion event 格式。

hookcats 站在两个项目的肩膀上：取 Hopet 的 hook 安装智慧，接 OpenPet 的 Windows 渲染能力，做成一个轻量的桥接插件。感谢两位作者的开源贡献！🙏

## 文件

| 文件 | 说明 |
|------|------|
| `install.py` | 一键安装/卸载 hook 到 Claude Code / Codex CLI |
| `hookcats_bridge.py` | Hook 桥接脚本（hook 调用 → OpenPet HTTP API） |
| `hookcats.py` | 宠物 daemon（独立模式，可选，含 spritesheet 加载） |
| `pets/nia/` | 示例宠物素材（从 OpenPet 转换，需自行准备） |

## License

MIT
