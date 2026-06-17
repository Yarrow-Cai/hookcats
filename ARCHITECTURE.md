# hookcats Architecture

> OpenPet-first、builtin optional 的 Claude Code / Codex CLI 桌面宠物 hook/CLI 架构。

## 架构原则

- **OpenPet-first**：默认运行时是 OpenPet `127.0.0.1:17321`，桌宠效果和素材管理交给 OpenPet。
- **builtin optional**：项目自带 `hookcats.py` daemon 可作为本地轻量运行时，默认端口 `17322`。
- **hook path non-blocking**：hook 自动触发路径永远不因宠物失败阻塞 agent。
- **manual CLI observable**：手动 CLI 需要清楚报告 runtime、hook 和发送结果。

## 组件

```text
Claude Code / Codex CLI
    │ hook 事件
    ▼
hookcats_bridge.py              ← hook 专用入口，失败返回 0
    │ POST /api/event
    ▼
Runtime
    ├─ OpenPet 127.0.0.1:17321  ← 默认
    └─ builtin 127.0.0.1:17322  ← hookcats.py

hookcats_cli.py                 ← 手动入口
    ├─ doctor/status
    ├─ say/event
    └─ install/uninstall

install.py                      ← hook 配置 merge/remove 兼容入口
```

## 手动 CLI 数据流

```text
python hookcats_cli.py event thinking --message "思考中"
        │
        ▼
RuntimeClient
        │ POST /api/event
        ▼
OpenPet 或 builtin daemon
        │
        ▼
桌面宠物切换为 thinking
```

`say` 数据流：

```text
python hookcats_cli.py say "继续思考..."
        │
        ▼
POST /api/say
        │
        ▼
只更新气泡文字，不改变动作状态
```

## Hook 自动数据流

```text
1. Claude Code 触发 PreToolUse hook
2. Hook 机制调用 hookcats_bridge.py --tool claude-code --event pre_tool_use --runtime openpet
3. bridge 读取 stdin JSON payload，提取 tool_name
4. 映射 pre_tool_use -> tool-running
5. POST {"type":"tool-running","message":"执行: Bash"} 到 runtime
6. runtime 切换桌宠状态
```

bridge 必须捕获参数错误、JSON 错误和网络错误，并返回 `0`。

## Runtime 选择

优先级：

1. `--base-url`
2. `--runtime`
3. `HOOKCATS_BASE_URL`
4. `HOOKCATS_RUNTIME`
5. `OPENPET_URL`
6. 默认 OpenPet

| runtime | base URL |
|---|---|
| `openpet` | `http://127.0.0.1:17321` |
| `builtin` | `http://127.0.0.1:17322` |

`install` 写入 hook command 时会携带 `--runtime` 或 `--base-url`，避免依赖用户当前 shell 环境。

## HTTP API 子集

hookcats 使用以下 runtime HTTP API：

| 方法 | 路径 | 用途 |
|---|---|---|
| `GET` | `/api/status` | 诊断运行时状态。 |
| `POST` | `/api/event` | 切换宠物状态。 |
| `POST` | `/api/say` | 显示文字气泡，不改变动作状态。 |

`/api/event` payload：

```json
{"type":"thinking","message":"思考中","ttlMs":4000}
```

`/api/say` payload：

```json
{"text":"继续思考...","ttlMs":4000}
```

## 状态机

```text
UserPromptSubmit -> thinking
PreToolUse       -> tool-running
PostToolUse      -> success -> idle
Stop             -> success -> idle
PostToolUseFailure / StopFailure -> failure -> idle
PermissionRequest / AskUser      -> attention
```

状态分类：

| 分类 | 状态 | 行为 |
|---|---|---|
| 进行中 | `thinking`, `tool-running`, `reviewing`, `attention` | 持续动作循环，直到新状态、终态、`idle` 或 10 分钟兜底超时。 |
| 终态 | `success`, `failure` | 短暂展示后回 `idle`。 |
| 空闲 | `idle` | builtin/custom runtime 可显式恢复空闲；OpenPet `/api/event` 不支持该事件。 |

`say` 不参与状态机，只更新气泡文字。

## builtin daemon

`hookcats.py` 组成：

```text
hookcats.py
  ├─ HTTP server (127.0.0.1:17322)
  ├─ tkinter PetWindow
  │   ├─ spritesheet 渲染
  │   ├─ 像素猫 fallback
  │   ├─ 状态循环动画
  │   ├─ 气泡提示
  │   └─ 拖拽/右键退出
  └─ event_queue
```

HTTP server 线程不直接操作 tkinter；所有 UI 更新通过 `event_queue` 传回主线程。

builtin 支持：

- `POST /api/event`
- `POST /api/say`
- `GET /api/status`
- `reviewing` 无素材时 fallback 到 `thinking`
- `success` / `failure` 自动回 `idle`
- 进行中状态 10 分钟兜底回 `idle`

## 安装配置流

```text
python hookcats_cli.py install --dry-run
        │
        ▼
生成 Claude / Codex hook 配置预览，不写文件

python hookcats_cli.py install
        │
        ▼
读取 ~/.claude/settings.json 和 ~/.codex/hooks.json
        │
        ▼
移除旧 hookcats_bridge.py 条目
        │
        ▼
保留用户其他 hook
        │
        ▼
写入新的 hookcats hook，并备份旧配置
```

卸载时仅移除包含 `hookcats_bridge.py` 的 hookcats 条目，避免误删用户自定义 wrapper。

## 错误处理

| 路径 | 策略 |
|---|---|
| `hookcats_bridge.py` | 所有异常返回 `0`，最多写 stderr。 |
| `hookcats_cli.py status/event/say` | runtime 不可达时返回非 `0`。 |
| `hookcats_cli.py doctor` | 诊断命令返回 `0`，在报告中标明错误。 |
| `install --dry-run` | 不创建目录、不备份、不写 JSON。 |

## 文件职责

| 文件 | 职责 |
|---|---|
| `hookcats_cli.py` | 手动控制、诊断、安装和卸载入口。 |
| `hookcats_bridge.py` | Claude/Codex hook 专用桥接入口。 |
| `install.py` | hook 配置 merge/remove 逻辑和老入口兼容。 |
| `hookcats.py` | builtin runtime。 |
| `pets/nia/` | 示例 spritesheet 宠物配置。 |
