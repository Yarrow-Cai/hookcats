# hookcats 🐱

> OpenPet-first、builtin optional 的 Claude Code / Codex CLI 桌面宠物 hook/CLI 工具。

hookcats 把 AI agent 的生命周期事件翻译成桌面宠物状态：思考、执行工具、完成、出错、需要关注。默认控制 [OpenPet](https://github.com/X-T-E-R/OpenPet) 的本地 HTTP runtime，也可以使用项目自带的 tkinter builtin daemon。

## 运行模式

| 模式 | 默认地址 | 说明 |
|---|---|---|
| `openpet` | `http://127.0.0.1:17321` | 默认模式，效果和素材管理交给 OpenPet。 |
| `builtin` | `http://127.0.0.1:17322` | 可选模式，使用 `hookcats.py` 自带透明 tkinter 宠物窗口。 |

显式选择运行时：

```powershell
python hookcats_cli.py doctor --runtime openpet
python hookcats_cli.py doctor --runtime builtin
python hookcats_cli.py doctor --base-url http://127.0.0.1:17322
```

## 快速开始

### 1. 检查运行时

先启动 OpenPet，然后运行：

```powershell
python hookcats_cli.py doctor --json
```

如果想用 builtin daemon：

```powershell
python hookcats.py --pet pets/nia
python hookcats_cli.py doctor --runtime builtin --json
```

### 2. 预览安装

```powershell
python hookcats_cli.py install --dry-run
```

### 3. 安装 hook

```powershell
python hookcats_cli.py install
```

这会把 `hookcats_bridge.py` 注册到：

- `~/.claude/settings.json`
- `~/.codex/hooks.json`

不会覆盖用户已有 hook；hookcats 写入的旧条目会被替换。

### 4. 手动测试

```powershell
python hookcats_cli.py event thinking --message "思考中"
python hookcats_cli.py say "继续思考..."
python hookcats_cli.py event success --message "完成"
```

`say` 只更新气泡文字，不改变当前动作状态。

## CLI 命令

```powershell
python hookcats_cli.py --help
python hookcats_cli.py doctor --json
python hookcats_cli.py status --json
python hookcats_cli.py say "Thinking..." --ttl-ms 4000
python hookcats_cli.py event thinking --message "思考中"
python hookcats_cli.py install --dry-run
python hookcats_cli.py uninstall --dry-run
```

### install / uninstall

```powershell
python hookcats_cli.py install --target claude
python hookcats_cli.py install --target codex
python hookcats_cli.py install --runtime builtin
python hookcats_cli.py install --base-url http://127.0.0.1:17322
python hookcats_cli.py uninstall --target claude
```

`--dry-run` 只展示将写入或移除的内容，不修改文件。

## Hook 状态映射

| Agent 事件 | 宠物状态 |
|---|---|
| `UserPromptSubmit` | `thinking` |
| `PreToolUse` | `tool-running` |
| `PostToolUse` / `Stop` | `success` |
| `PostToolUseFailure` / `StopFailure` | `failure` |
| `PermissionRequest` / `AskUserQuestion` | `attention` |

## 状态持续策略

| 状态 | 行为 |
|---|---|
| `thinking` | 持续循环，直到收到终态、新状态或兜底超时。 |
| `tool-running` | 持续循环，直到收到终态、新状态或兜底超时。 |
| `reviewing` | 持续循环，builtin 无素材时复用 `thinking` 动画。 |
| `attention` | 持续循环，直到用户处理后收到新事件或兜底超时。 |
| `success` | 短暂展示后回到 `idle`。 |
| `failure` | 短暂展示后回到 `idle`。 |
| `idle` | builtin/custom runtime 可用；OpenPet 的 `/api/event` 不支持该事件，请等待 OpenPet 自动回 idle。 |

## 环境变量

优先级从高到低：

1. `--base-url`
2. `--runtime`
3. `HOOKCATS_BASE_URL`
4. `HOOKCATS_RUNTIME`
5. `OPENPET_URL`，兼容旧用法
6. 默认 `openpet`

示例：

```powershell
$env:HOOKCATS_RUNTIME = "builtin"
python hookcats_cli.py doctor
```

## builtin daemon

builtin 模式是一个轻量 tkinter 运行时：

```powershell
python hookcats.py --pet pets/nia
```

特性：

- HTTP server: `127.0.0.1:17322`
- `POST /api/event`
- `POST /api/say`
- `GET /api/status`
- spritesheet 宠物加载失败时回退到内置像素猫
- 左键拖拽，右键退出

## 故障排查

### runtime 不可达

```powershell
python hookcats_cli.py doctor --json
```

检查 `runtimeReachable`、`baseUrl` 和 `runtimeError`。

### 端口不对

OpenPet 默认是 `17321`，builtin 默认是 `17322`。如果 OpenPet 设置了自定义端口：

```powershell
python hookcats_cli.py doctor --base-url http://127.0.0.1:<port>
```

### hook 未安装

```powershell
python hookcats_cli.py doctor --json
python hookcats_cli.py install --dry-run
python hookcats_cli.py install
```

### Codex hooks 未启用

检查 `~/.codex/config.toml`：

```toml
[features]
codex_hooks = true
```

## 设计原则

- 手动 CLI：可观测，失败时返回非 0。
- hook bridge：非阻塞，宠物失败不能影响 Claude Code / Codex CLI。
- 默认 OpenPet：效果和素材管理优先交给 OpenPet。
- builtin optional：保留一个无需 OpenPet 的本地回退运行时。

## 致谢

本项目融合了两个优秀开源项目的设计思路：

- **[BinaryFroggy/Hopet](https://github.com/BinaryFroggy/Hopet)** — macOS AI 桌面宠物，提供了 hook 注册机制和事件映射方案参考。
- **[X-T-E-R/OpenPet](https://github.com/X-T-E-R/OpenPet)** — 跨平台桌面宠物运行时，提供透明置顶窗口渲染和 HTTP API 控制接口。

hookcats 取 Hopet 的 hook 安装思路，接 OpenPet 的 Windows 渲染能力，并保留 builtin daemon 作为轻量可选运行时。感谢两位作者的开源贡献！🙏

## License

MIT
