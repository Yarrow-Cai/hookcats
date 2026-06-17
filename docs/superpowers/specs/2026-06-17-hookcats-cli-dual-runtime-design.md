# hookcats CLI 双运行时打磨设计

## 背景

hookcats 当前同时包含 OpenPet 桥接逻辑和自带 tkinter daemon，但 README、ARCHITECTURE、安装器和 bridge 的默认端口表达不一致，导致用户难以判断当前应该启动什么、连接哪里、hook 是否安装成功。用户反馈它不如 `/openpet-cli` 好用，主要痛点是定位混乱、安装体验不可观测、缺少说话能力、动效效果弱，以及 `thinking` 等进行中状态不能持续循环动作。

## 目标

1. 将 hookcats 明确打磨为 OpenPet-first、builtin optional 的双模式 hook/CLI 工具。
2. 新增统一入口 `hookcats_cli.py`，提供可诊断、可 dry-run、可手动测试的核心命令。
3. 默认对齐 OpenPet 本地运行时 `http://127.0.0.1:17321`，保留自带 daemon `http://127.0.0.1:17322` 作为显式可选模式。
4. 让 `thinking`、`tool-running`、`reviewing`、`attention` 等进行中状态持续保持动作循环，直到下一个状态或兜底超时。
5. 保持 hook 自动路径安全：任何宠物相关失败都不能阻塞 Claude Code 或 Codex CLI。

## 非目标

1. 首轮不实现 `action`、`import-local`、`import-website`。
2. 首轮不全面重构为 Python package，也不强制删除现有 `install.py`。
3. 首轮不替代 OpenPet 的素材导入能力。
4. 首轮不改变 OpenPet runtime 的内部实现。

## 架构

新增 `hookcats_cli.py` 作为人工操作入口，现有 `hookcats_bridge.py` 继续作为 hook 专用入口，`install.py` 保留兼容。

```text
手动调试:
python hookcats_cli.py event thinking --message "思考中"
        ↓
RuntimeClient
        ↓
POST /api/event
        ↓
OpenPet 或 builtin daemon

hook 自动触发:
Claude Code / Codex CLI hook
        ↓
hookcats_bridge.py
        ↓
RuntimeClient 或兼容 HTTP 发送逻辑
        ↓
POST /api/event
        ↓
OpenPet 或 builtin daemon
```

### 文件职责

| 文件 | 职责 |
|---|---|
| `hookcats_cli.py` | 新 CLI 入口，负责 `doctor/status/say/event/install/uninstall`。 |
| `hookcats_bridge.py` | hook 专用入口，负责读取 hook payload、映射事件、发送 runtime 请求。 |
| `install.py` | 保留老入口兼容；后续 README 推荐使用 `hookcats_cli.py install`。 |
| `hookcats.py` | builtin daemon，可选运行时，默认端口 `17322`。 |
| `README.md` | 统一说明双模式、默认 OpenPet、CLI 使用和故障排查。 |
| `ARCHITECTURE.md` | 更新为双模式架构，不再只描述自包含 daemon。 |

## CLI 命令面

首轮实现核心闭环：

```bash
python hookcats_cli.py doctor --json
python hookcats_cli.py status --json
python hookcats_cli.py say "Thinking..." --ttl-ms 4000
python hookcats_cli.py event thinking --message "思考中"
python hookcats_cli.py event success --message "完成"
python hookcats_cli.py install --dry-run
python hookcats_cli.py install
python hookcats_cli.py uninstall --dry-run
python hookcats_cli.py uninstall
```

### 命令职责

| 命令 | 行为 |
|---|---|
| `doctor` | 检查 runtime 是否可达、base URL、bridge 路径、Claude/Codex hook 配置状态。 |
| `status` | 请求 runtime `/api/status`，输出当前运行状态。 |
| `say` | 显示气泡或文字提示，不改变当前动作状态。 |
| `event` | 发送宠物状态事件，便于手动测试 hook 效果。 |
| `install` | 安装 Claude Code / Codex CLI hook，支持 `--dry-run` 和目标选择。 |
| `uninstall` | 移除 hookcats 写入的 hook，支持 `--dry-run`。 |

### 通用选项

```bash
--runtime openpet|builtin
--base-url http://127.0.0.1:<port>
--json
```

`install` 额外支持：

```bash
--target all|claude|codex
--dry-run
```

## Runtime 选择规则

优先级从高到低：

1. 命令行 `--base-url`
2. 命令行 `--runtime`
3. 环境变量 `HOOKCATS_BASE_URL`
4. 环境变量 `HOOKCATS_RUNTIME`
5. 兼容旧环境变量 `OPENPET_URL`
6. 默认 OpenPet：`http://127.0.0.1:17321`

默认映射：

| runtime | base URL |
|---|---|
| `openpet` | `http://127.0.0.1:17321` |
| `builtin` | `http://127.0.0.1:17322` |

`OPENPET_URL` 仅作为兼容输入，文档推荐使用 `HOOKCATS_BASE_URL`。

## 事件契约

`event` 首轮接受：

```text
thinking
tool-running
reviewing
success
failure
attention
idle
```

前六个状态对齐 `/openpet-cli` 的常用 event contract，`idle` 用于 builtin/custom runtime 手动恢复空闲。OpenPet 当前不接受 `idle` 作为 `/api/event` 类型。

## 状态持续策略

状态分为进行中状态和终态。

### 进行中状态

```text
thinking
tool-running
reviewing
attention
```

这些状态应持续保持动作循环，直到满足任一条件：

1. 收到新的状态事件。
2. 收到 `success`、`failure` 或 `idle`。
3. 超过兜底超时，建议 10 分钟，避免异常卡死。

### 终态

```text
success
failure
```

终态短暂展示后自动回到 `idle`：

| 状态 | 建议展示时间 |
|---|---:|
| `success` | 2500 ms |
| `failure` | 3000 ms |

### say

`say` 只改变文字或气泡，不改变当前动作状态。例如，宠物处于 `thinking` 时执行：

```bash
python hookcats_cli.py say "继续思考..."
```

宠物仍保持 `thinking` 动作，仅更新气泡文字。

如果 runtime 不支持独立 say endpoint，首轮采取兼容降级：

- OpenPet：优先使用其现有 say 或等价接口。
- builtin：新增 `/api/say`，只更新气泡；保留 `/api/event` 用于状态切换。

## 安装体验

`install` 默认安装到 Claude Code 和 Codex CLI：

- `~/.claude/settings.json`
- `~/.codex/hooks.json`

示例：

```bash
python hookcats_cli.py install --dry-run
python hookcats_cli.py install --target claude
python hookcats_cli.py install --target codex
python hookcats_cli.py install --runtime openpet
python hookcats_cli.py install --runtime builtin
python hookcats_cli.py install --base-url http://127.0.0.1:17322
```

写入 hook command 时携带 runtime 信息，避免依赖用户当前 shell 环境。例如：

```bash
python hookcats_bridge.py --tool claude-code --event user_prompt --runtime openpet
```

或：

```bash
python hookcats_bridge.py --tool claude-code --event user_prompt --base-url http://127.0.0.1:17322
```

`install --dry-run` 展示将写入的配置和命令，不修改文件。`uninstall --dry-run` 展示将移除的 hookcats 条目，不修改文件。

## 错误处理

### hook 路径

`hookcats_bridge.py` 必须保持非阻塞：

- 参数错误返回 `0`。
- JSON payload 异常返回空 payload 并继续。
- runtime 不可达返回 `0`。
- 未知事件返回 `0`。
- 网络错误返回 `0`。

允许向 stderr 写入简短诊断，但不能让 Claude Code 或 Codex CLI 因宠物失败而失败。

### CLI 路径

`hookcats_cli.py` 必须可观测：

- `doctor` 输出检查清单或 JSON。
- `status` 在 runtime 不可达时返回非 0。
- `event` 和 `say` 发送失败时返回非 0。
- `install --dry-run` 和 `uninstall --dry-run` 不落盘。

## doctor 输出

`doctor --json` 输出结构示例：

```json
{
  "runtime": "openpet",
  "baseUrl": "http://127.0.0.1:17321",
  "runtimeReachable": true,
  "status": {
    "status": "running"
  },
  "bridgeScriptExists": true,
  "claude": {
    "settingsPath": ".../.claude/settings.json",
    "exists": true,
    "hookcatsHooks": 10
  },
  "codex": {
    "hooksPath": ".../.codex/hooks.json",
    "exists": true,
    "hookcatsHooks": 6,
    "codexHooksFeatureHint": "check ~/.codex/config.toml"
  }
}
```

普通输出使用人类可读检查清单。

## 文档更新

README 重写为：

1. 一句话说明：OpenPet-first, builtin optional。
2. 快速开始：`doctor` -> `install --dry-run` -> `install`。
3. 手动测试：`event thinking`、`say`、`event success`。
4. 双模式说明：`--runtime openpet|builtin`。
5. hook 自动映射表。
6. 故障排查：runtime 不可达、hook 未安装、端口不对。

ARCHITECTURE 更新为双模式架构，明确 OpenPet runtime 和 builtin daemon 的边界。

## 验证计划

首轮实现完成后验证：

```bash
python hookcats_cli.py --help
python hookcats_cli.py doctor --json
python hookcats_cli.py status --json
python hookcats_cli.py event thinking --message "思考中"
python hookcats_cli.py say "继续思考..."
python hookcats_cli.py event success --message "完成"
python hookcats_cli.py install --dry-run
python hookcats_cli.py uninstall --dry-run
```

builtin 验证：

```bash
python hookcats.py --pet pets/nia
python hookcats_cli.py doctor --runtime builtin --json
python hookcats_cli.py event thinking --runtime builtin --message "思考中"
python hookcats_cli.py say "继续思考..." --runtime builtin
```

## 验收标准

1. 用户可以通过 `doctor` 判断 runtime 和 hook 安装状态。
2. 用户可以通过 `event thinking` 看到持续思考动作，通过 `event success` 回到终态再自动 idle。
3. 用户可以通过 `say` 只改变文字提示，不打断当前动作。
4. `install --dry-run` 能展示将写入的 hook 配置。
5. 默认 OpenPet 模式不再和 builtin daemon 文档混淆。
6. hook 自动路径在 runtime 不可达时不影响 Claude Code 或 Codex CLI。
