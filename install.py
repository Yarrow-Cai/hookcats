"""
install.py — 安装 hookcats hook 桥接到 Claude Code / Codex CLI

将 hookcats_bridge.py 注册为 Claude Code / Codex CLI 的生命周期 hook，
安全 merge 到用户现有的 settings.json / hooks.json，不覆盖已有配置。
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path
from typing import Any, Callable

# ── 路径配置 ──────────────────────────────────────────
HOME = Path.home()
HOOKCATS_DIR = Path(__file__).parent.resolve()
BRIDGE_SCRIPT = HOOKCATS_DIR / "hookcats_bridge.py"
PYTHON = sys.executable

CLAUDE_SETTINGS = HOME / ".claude" / "settings.json"
CODEX_HOOKS = HOME / ".codex" / "hooks.json"
CODEX_CONFIG = HOME / ".codex" / "config.toml"

DEFAULT_BASE_URLS = {
    "openpet": "http://127.0.0.1:17321",
    "builtin": "http://127.0.0.1:17322",
}
OPENPET_URL = DEFAULT_BASE_URLS["openpet"]


def configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except Exception:
            pass


configure_stdio()

TARGETS = {
    "claude": ("Claude Code", CLAUDE_SETTINGS),
    "codex": ("Codex CLI", CODEX_HOOKS),
}


# ── Hook 命令构建 ─────────────────────────────────────

def build_emit_cmd(
    tool: str,
    event: str,
    extra: str = "",
    runtime: str = "openpet",
    base_url: str | None = None,
) -> str:
    """构建 hook 调用的命令字符串。tool = claude-code | codex。"""
    parts = [
        f'"{PYTHON}"',
        f'"{BRIDGE_SCRIPT}"',
        f"--tool {tool}",
        f"--event {event}",
    ]
    if base_url:
        parts.append(f'--base-url "{base_url.rstrip("/")}"')
    else:
        parts.append(f"--runtime {runtime}")
    if extra:
        parts.append(extra)
    return " ".join(parts)


# ── Hook 模板 ─────────────────────────────────────────

def claude_hooks(runtime: str = "openpet", base_url: str | None = None) -> dict[str, list[dict[str, Any]]]:
    """生成 Claude Code 的 hook 注册项。"""
    tool = "claude-code"

    def entry(cmd: str) -> dict[str, Any]:
        return {"hooks": [{"type": "command", "command": cmd, "timeout": 30}]}

    return {
        "SessionStart": [entry(build_emit_cmd(tool, "session_start", runtime=runtime, base_url=base_url))],
        "SessionEnd": [entry(build_emit_cmd(tool, "session_end", runtime=runtime, base_url=base_url))],
        "UserPromptSubmit": [entry(build_emit_cmd(tool, "user_prompt", runtime=runtime, base_url=base_url))],
        "PreToolUse": [
            entry(build_emit_cmd(tool, "ask_user", "--require tool_name=AskUserQuestion", runtime, base_url)),
            entry(build_emit_cmd(tool, "pre_tool_use", "--exclude tool_name=AskUserQuestion", runtime, base_url)),
        ],
        "PostToolUse": [
            entry(build_emit_cmd(tool, "ask_user_resolved", "--require tool_name=AskUserQuestion", runtime, base_url)),
            entry(build_emit_cmd(tool, "post_tool_use", "--exclude tool_name=AskUserQuestion", runtime, base_url)),
        ],
        "PostToolUseFailure": [entry(build_emit_cmd(tool, "error", runtime=runtime, base_url=base_url))],
        "PermissionRequest": [entry(build_emit_cmd(tool, "permission_ask", runtime=runtime, base_url=base_url))],
        "Stop": [entry(build_emit_cmd(tool, "stop", runtime=runtime, base_url=base_url))],
        "StopFailure": [entry(build_emit_cmd(tool, "error", runtime=runtime, base_url=base_url))],
    }


def codex_hooks(runtime: str = "openpet", base_url: str | None = None) -> dict[str, list[dict[str, Any]]]:
    """生成 Codex CLI 的 hook 注册项。"""
    tool = "codex"

    def entry(cmd: str, timeout: int = 30) -> dict[str, Any]:
        return {"hooks": [{"type": "command", "command": cmd, "timeout": timeout}]}

    return {
        "SessionStart": [entry(build_emit_cmd(tool, "session_start", runtime=runtime, base_url=base_url))],
        "UserPromptSubmit": [entry(build_emit_cmd(tool, "user_prompt", runtime=runtime, base_url=base_url))],
        "PreToolUse": [entry(build_emit_cmd(tool, "pre_tool_use", runtime=runtime, base_url=base_url))],
        "PostToolUse": [entry(build_emit_cmd(tool, "post_tool_use", runtime=runtime, base_url=base_url))],
        "PermissionRequest": [entry(build_emit_cmd(tool, "permission_ask", runtime=runtime, base_url=base_url), timeout=590)],
        "Stop": [entry(build_emit_cmd(tool, "stop", runtime=runtime, base_url=base_url))],
    }


# ── JSON merge 工具 ───────────────────────────────────

def is_hookcats_entry(entry: Any) -> bool:
    """判断一个 hook 条目是否由 hookcats 写入。"""
    if not isinstance(entry, dict):
        return False
    hooks_list = entry.get("hooks", [])
    if not isinstance(hooks_list, list):
        return False
    for hook in hooks_list:
        if not isinstance(hook, dict):
            continue
        command = hook.get("command", "")
        if "hookcats_bridge.py" in command:
            return True
    return False


def count_entries(hooks: dict[str, Any]) -> int:
    """统计 hook entry 数量。"""
    total = 0
    for entries in hooks.values():
        if isinstance(entries, list):
            total += len(entries)
    return total


def first_command(hooks: dict[str, Any]) -> str:
    """返回第一个 hook command，用于 dry-run 预览。"""
    for entries in hooks.values():
        if not isinstance(entries, list):
            continue
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            for hook in entry.get("hooks", []):
                if isinstance(hook, dict) and hook.get("command"):
                    return str(hook["command"])
    return ""


def load_json_config(filepath: Path) -> dict[str, Any]:
    """读取 JSON 配置，不存在时返回空配置。"""
    if not filepath.exists():
        return {}
    with open(filepath, "r", encoding="utf-8") as f:
        config = json.load(f)
    return config if isinstance(config, dict) else {}


def remove_hookcats_from_config(config: dict[str, Any]) -> tuple[dict[str, Any], int]:
    """移除配置中的 hookcats bridge 条目，返回新配置和移除数量。"""
    new_config = dict(config)
    existing = new_config.get("hooks", {})
    if not isinstance(existing, dict):
        return new_config, 0

    cleaned: dict[str, Any] = {}
    removed = 0
    for key, entries in existing.items():
        if not isinstance(entries, list):
            cleaned[key] = entries
            continue
        filtered = [entry for entry in entries if not is_hookcats_entry(entry)]
        removed += len(entries) - len(filtered)
        if filtered:
            cleaned[key] = filtered

    if cleaned:
        new_config["hooks"] = cleaned
    else:
        new_config.pop("hooks", None)
    return new_config, removed


def build_merged_config(config: dict[str, Any], new_hooks: dict[str, list[dict[str, Any]]]) -> tuple[dict[str, Any], int]:
    """生成 merge 后配置，保留非 hookcats hook。"""
    merged, removed = remove_hookcats_from_config(config)
    existing = merged.get("hooks", {})
    if not isinstance(existing, dict):
        existing = {}

    for key, items in new_hooks.items():
        current = existing.get(key, [])
        if not isinstance(current, list):
            current = []
        current.extend(items)
        existing[key] = current

    merged["hooks"] = existing
    return merged, removed


def write_json_config(filepath: Path, config: dict[str, Any]) -> None:
    """写入 JSON 配置，写入前备份已有文件。"""
    filepath.parent.mkdir(parents=True, exist_ok=True)
    if filepath.exists():
        backup = filepath.with_suffix(filepath.suffix + ".hopet-backup")
        shutil.copy2(filepath, backup)
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(config, f, indent=2, ensure_ascii=False)


def merge_hooks(filepath: Path, new_hooks: dict[str, list[dict[str, Any]]]) -> bool:
    """安全 merge hook 到 JSON 文件，保留非 hookcats 条目。"""
    config = load_json_config(filepath)
    merged, _ = build_merged_config(config, new_hooks)
    write_json_config(filepath, merged)
    return True


def remove_hooks(filepath: Path) -> bool:
    """从 JSON 文件移除 hookcats 条目。"""
    if not filepath.exists():
        return True
    config = load_json_config(filepath)
    cleaned, _ = remove_hookcats_from_config(config)
    write_json_config(filepath, cleaned)
    return True


# ── 安装规划与执行 ────────────────────────────────────

def selected_targets(target: str) -> list[str]:
    if target == "all":
        return ["claude", "codex"]
    if target not in TARGETS:
        raise ValueError(f"未知 target: {target}")
    return [target]


def hooks_for_target(target: str, runtime: str, base_url: str | None) -> dict[str, list[dict[str, Any]]]:
    if target == "claude":
        return claude_hooks(runtime, base_url)
    if target == "codex":
        return codex_hooks(runtime, base_url)
    raise ValueError(f"未知 target: {target}")


def install_hooks(
    target: str = "all",
    runtime: str = "openpet",
    base_url: str | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """安装 hookcats hook，dry-run 时只返回预览报告。"""
    runtime = runtime if runtime in DEFAULT_BASE_URLS else "openpet"
    normalized_base_url = base_url.rstrip("/") if base_url else None
    report: dict[str, Any] = {
        "action": "install",
        "dryRun": dry_run,
        "runtime": runtime,
        "baseUrl": normalized_base_url,
        "targets": [],
    }

    for target_name in selected_targets(target):
        display_name, filepath = TARGETS[target_name]
        new_hooks = hooks_for_target(target_name, runtime, normalized_base_url)
        config = load_json_config(filepath)
        merged, removed = build_merged_config(config, new_hooks)
        item = {
            "target": target_name,
            "name": display_name,
            "path": str(filepath),
            "exists": filepath.exists(),
            "removed": removed,
            "added": count_entries(new_hooks),
            "sampleCommand": first_command(new_hooks),
            "written": False,
        }
        if not dry_run:
            write_json_config(filepath, merged)
            item["written"] = True
        report["targets"].append(item)

    return report


def uninstall_hooks(target: str = "all", dry_run: bool = False) -> dict[str, Any]:
    """卸载 hookcats hook，dry-run 时只返回预览报告。"""
    report: dict[str, Any] = {
        "action": "uninstall",
        "dryRun": dry_run,
        "runtime": "N/A",
        "targets": [],
    }

    for target_name in selected_targets(target):
        display_name, filepath = TARGETS[target_name]
        config = load_json_config(filepath)
        cleaned, removed = remove_hookcats_from_config(config)
        item = {
            "target": target_name,
            "name": display_name,
            "path": str(filepath),
            "exists": filepath.exists(),
            "removed": removed,
            "written": False,
        }
        if not dry_run and filepath.exists():
            write_json_config(filepath, cleaned)
            item["written"] = True
        report["targets"].append(item)

    return report


# ── Codex features 检查 ────────────────────────────────

def ensure_codex_hooks_enabled() -> None:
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

def check_openpet(base_url: str = OPENPET_URL) -> bool:
    """检查 OpenPet 是否在运行。"""
    try:
        import urllib.request
        req = urllib.request.Request(f"{base_url.rstrip('/')}/api/status")
        resp = urllib.request.urlopen(req, timeout=3)
        data = json.loads(resp.read().decode())
        pet_id = data.get("currentPetId") or data.get("name") or "?"
        print(f"  ✓ Runtime 运行中 (pet: {pet_id})")
        return True
    except Exception:
        print(f"  ✗ Runtime 未运行 ({base_url})")
        print("    可以稍后启动 runtime，hook 安装不受影响")
        return False


# ── 兼容入口 ──────────────────────────────────────────

def print_install_summary(report: dict[str, Any]) -> None:
    """打印安装/卸载摘要。"""
    for item in report.get("targets", []):
        print(f"  ✓ {item['name']}: {item['path']}")
        if report.get("action") == "install":
            print(f"    新增 {item.get('added', 0)} 个 hook entry，移除旧条目 {item.get('removed', 0)} 个")
        else:
            print(f"    移除 hookcats 条目 {item.get('removed', 0)} 个")


def install() -> int:
    """安装 hook 到 Claude Code 和 Codex CLI。"""
    print("╔══════════════════════════════════════════╗")
    print("║   hookcats  Hook Installer              ║")
    print("║   Hook → OpenPet/builtin 桥接            ║")
    print("╚══════════════════════════════════════════╝")
    print()

    print("[1/4] 检查桥接脚本...")
    if not BRIDGE_SCRIPT.exists():
        print(f"  ✗ 找不到 {BRIDGE_SCRIPT}")
        return 1
    print(f"  ✓ {BRIDGE_SCRIPT}")
    print(f"     Python: {PYTHON}")
    print()

    print("[2/4] 检查默认 OpenPet runtime...")
    check_openpet()
    print()

    print("[3/4] 安装 Claude Code hook...")
    try:
        report = install_hooks(target="claude", runtime="openpet")
        print_install_summary(report)
    except Exception as e:
        print(f"  ✗ 失败: {e}")
    print()

    print("[4/4] 安装 Codex CLI hook...")
    ensure_codex_hooks_enabled()
    try:
        report = install_hooks(target="codex", runtime="openpet")
        print_install_summary(report)
    except Exception as e:
        print(f"  ✗ 失败: {e}")
    print()

    print("═══ 安装完成 ═══")
    print()
    print("  下一步：")
    print("  1. 确保 OpenPet 在运行，或启动 builtin runtime")
    print("  2. 打开 Claude Code / Codex CLI 开始工作")
    print("  3. 宠物会随着 agent 状态自动变化")
    print()
    print("  测试：")
    print(f'  python "{HOOKCATS_DIR / "hookcats_cli.py"}" doctor --json')
    print(f'  python "{HOOKCATS_DIR / "hookcats_cli.py"}" event thinking --message "思考中"')
    print()
    return 0


def uninstall() -> int:
    """卸载 hook。"""
    print("卸载 hookcats hook...")
    try:
        report = uninstall_hooks(target="all")
        print_install_summary(report)
    except Exception as e:
        print(f"  ✗ 失败: {e}")
        return 1
    print("卸载完成")
    return 0


if __name__ == "__main__":
    if "--uninstall" in sys.argv:
        sys.exit(uninstall())
    sys.exit(install())
