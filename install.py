"""
install.py — 安装 hookcats hook 桥接到 Claude Code / Codex CLI

将 hookcats_bridge.py 注册为 Claude Code / Codex CLI 的生命周期 hook，
安全 merge 到用户现有的 settings.json / hooks.json，不覆盖已有配置。
"""

import json
import os
import sys
import shutil
import subprocess
from pathlib import Path

# ── 路径配置 ──────────────────────────────────────────
HOME = Path.home()
HOPET_WIN_DIR = Path(__file__).parent.resolve()
BRIDGE_SCRIPT = HOPET_WIN_DIR / "hookcats_bridge.py"
PYTHON = sys.executable  # 当前 Python 解释器

CLAUDE_SETTINGS = HOME / ".claude" / "settings.json"
CODEX_HOOKS = HOME / ".codex" / "hooks.json"
CODEX_CONFIG = HOME / ".codex" / "config.toml"

HOPET_MARKER = "hookcats"  # 用于标记我们写入的条目

OPENPET_URL = "http://127.0.0.1:17321"


def build_emit_cmd(tool: str, event: str, extra: str = "") -> str:
    """构建 hook 调用的命令字符串。tool = claude-code | codex。"""
    parts = [
        f'"{PYTHON}"',
        f'"{BRIDGE_SCRIPT}"',
        f"--tool {tool}",
        f"--event {event}",
    ]
    if extra:
        parts.append(extra)
    return " ".join(parts)


# ── Hook 模板 ─────────────────────────────────────────

def claude_hooks() -> dict:
    """生成 Claude Code 的 10 个 hook 注册项。"""
    T = "claude-code"
    def entry(cmd):
        return {"hooks": [{"type": "command", "command": cmd, "timeout": 30}]}

    return {
        "SessionStart":      [entry(build_emit_cmd(T, "session_start"))],
        "SessionEnd":        [entry(build_emit_cmd(T, "session_end"))],
        "UserPromptSubmit":  [entry(build_emit_cmd(T, "user_prompt"))],
        "PreToolUse": [
            entry(build_emit_cmd(T, "ask_user",       "--require tool_name=AskUserQuestion")),
            entry(build_emit_cmd(T, "pre_tool_use",   "--exclude tool_name=AskUserQuestion")),
        ],
        "PostToolUse": [
            entry(build_emit_cmd(T, "ask_user_resolved", "--require tool_name=AskUserQuestion")),
            entry(build_emit_cmd(T, "post_tool_use",   "--exclude tool_name=AskUserQuestion")),
        ],
        "PostToolUseFailure": [entry(build_emit_cmd(T, "error"))],
        "PermissionRequest":  [entry(build_emit_cmd(T, "permission_ask"))],
        "Stop":               [entry(build_emit_cmd(T, "stop"))],
        "StopFailure":        [entry(build_emit_cmd(T, "error"))],
    }


def codex_hooks() -> dict:
    """生成 Codex CLI 的 6 个 hook 注册项。"""
    T = "codex"
    def entry(cmd, timeout=30):
        return {"hooks": [{"type": "command", "command": cmd, "timeout": timeout}]}

    return {
        "SessionStart":     [entry(build_emit_cmd(T, "session_start"))],
        "UserPromptSubmit": [entry(build_emit_cmd(T, "user_prompt"))],
        "PreToolUse":       [entry(build_emit_cmd(T, "pre_tool_use"))],
        "PostToolUse":      [entry(build_emit_cmd(T, "post_tool_use"))],
        "PermissionRequest":[entry(build_emit_cmd(T, "permission_ask"), timeout=590)],
        "Stop":             [entry(build_emit_cmd(T, "stop"))],
    }


# ── JSON merge 工具 ───────────────────────────────────

def is_hopet_entry(entry: dict) -> bool:
    """判断一个 hook 条目是否由 hookcats 写入。"""
    if isinstance(entry, dict):
        hooks_list = entry.get("hooks", [])
        for h in hooks_list:
            cmd = h.get("command", "")
            if HOPET_MARKER in cmd or "hookcats_bridge.py" in cmd:
                return True
    return False


def merge_hooks(filepath: Path, new_hooks: dict) -> bool:
    """安全 merge hook 到 JSON 文件，保留非 hopet 条目。"""
    filepath.parent.mkdir(parents=True, exist_ok=True)

    if filepath.exists():
        with open(filepath, "r", encoding="utf-8") as f:
            config = json.load(f)
    else:
        config = {}

    existing = config.get("hooks", {})
    if not isinstance(existing, dict):
        existing = {}

    for key, hopet_items in new_hooks.items():
        current = existing.get(key, [])
        if not isinstance(current, list):
            current = []
        # 移除旧 hookcats 条目
        current = [e for e in current if not is_hopet_entry(e)]
        current.extend(hopet_items)
        existing[key] = current

    config["hooks"] = existing

    # 备份
    if filepath.exists():
        backup = filepath.with_suffix(filepath.suffix + ".hopet-backup")
        shutil.copy2(filepath, backup)

    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(config, f, indent=2, ensure_ascii=False)

    return True


def remove_hooks(filepath: Path) -> bool:
    """从 JSON 文件移除 hookcats 条目。"""
    if not filepath.exists():
        return True

    with open(filepath, "r", encoding="utf-8") as f:
        config = json.load(f)

    existing = config.get("hooks", {})
    if not isinstance(existing, dict):
        return True

    cleaned = {}
    for key, entries in existing.items():
        if not isinstance(entries, list):
            continue
        filtered = [e for e in entries if not is_hopet_entry(e)]
        if filtered:
            cleaned[key] = filtered

    if cleaned:
        config["hooks"] = cleaned
    elif "hooks" in config:
        del config["hooks"]

    # 备份
    backup = filepath.with_suffix(filepath.suffix + ".hopet-backup")
    shutil.copy2(filepath, backup)

    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(config, f, indent=2, ensure_ascii=False)

    return True


# ── Codex features 检查 ────────────────────────────────

def ensure_codex_hooks_enabled():
    """确保 Codex CLI 启用了 codex_hooks feature。"""
    if not CODEX_CONFIG.exists():
        print("  ⚠ ~/.codex/config.toml 不存在，跳过 feature 检查")
        return

    with open(CODEX_CONFIG, "r", encoding="utf-8") as f:
        content = f.read()

    if "codex_hooks = true" in content:
        print("  ✓ codex_hooks 已启用")
        return

    print("  ⚠ 需要在 ~/.codex/config.toml 中启用 codex_hooks：")
    print("    [features]")
    print("    codex_hooks = true")
    print()


# ── OpenPet 连通性检查 ─────────────────────────────────

def check_openpet():
    """检查 OpenPet 是否在运行。"""
    try:
        import urllib.request
        req = urllib.request.Request(f"{OPENPET_URL}/api/status")
        resp = urllib.request.urlopen(req, timeout=3)
        data = json.loads(resp.read().decode())
        pet_id = data.get("currentPetId", "?")
        print(f"  ✓ OpenPet 运行中 (pet: {pet_id})")
        return True
    except Exception:
        print(f"  ✗ OpenPet 未运行 ({OPENPET_URL})")
        print(f"    请先启动 OpenPet 再安装")
        return False


# ── 安装入口 ──────────────────────────────────────────

def install():
    """安装 hook 到 Claude Code 和 Codex CLI。"""
    print("╔══════════════════════════════════════════╗")
    print("║   hookcats  Hook Installer              ║")
    print("║   Hook → OpenPet 桥接                    ║")
    print("╚══════════════════════════════════════════╝")
    print()

    # 1. 检查桥接脚本
    print("[1/4] 检查桥接脚本...")
    if not BRIDGE_SCRIPT.exists():
        print(f"  ✗ 找不到 {BRIDGE_SCRIPT}")
        return 1
    print(f"  ✓ {BRIDGE_SCRIPT}")
    print(f"     Python: {PYTHON}")
    print()

    # 2. 检查 OpenPet
    print("[2/4] 检查 OpenPet...")
    if not check_openpet():
        print("  (可以稍后启动 OpenPet，hook 安装不受影响)")
    print()

    # 3. 安装 Claude Code hook
    print("[3/4] 安装 Claude Code hook...")
    try:
        merge_hooks(CLAUDE_SETTINGS, claude_hooks())
        print(f"  ✓ 已写入 {CLAUDE_SETTINGS}")
        print(f"    注册 10 个 hook 事件")
    except Exception as e:
        print(f"  ✗ 失败: {e}")
    print()

    # 4. 安装 Codex CLI hook
    print("[4/4] 安装 Codex CLI hook...")
    ensure_codex_hooks_enabled()
    try:
        merge_hooks(CODEX_HOOKS, codex_hooks())
        print(f"  ✓ 已写入 {CODEX_HOOKS}")
        print(f"    注册 6 个 hook 事件")
    except Exception as e:
        print(f"  ✗ 失败: {e}")
    print()

    print("═══ 安装完成 ═══")
    print()
    print("  下一步：")
    print("  1. 确保 OpenPet 在运行")
    print("  2. 打开 Claude Code / Codex CLI 开始工作")
    print("  3. 宠物会随着你的 agent 状态自动变化！")
    print()
    print("  测试：")
    print(f'  python "{BRIDGE_SCRIPT}" --tool claude-code --event thinking')
    print()
    return 0


def uninstall():
    """卸载 hook。"""
    print("卸载 hookcats hook...")

    for path in [CLAUDE_SETTINGS, CODEX_HOOKS]:
        try:
            remove_hooks(path)
            print(f"  ✓ 已从 {path} 移除")
        except Exception as e:
            print(f"  ✗ {path}: {e}")

    print("卸载完成")
    return 0


if __name__ == "__main__":
    if "--uninstall" in sys.argv:
        sys.exit(uninstall())
    else:
        sys.exit(install())
