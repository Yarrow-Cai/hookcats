"""
hookcats_cli.py — hookcats 手动控制与诊断入口

OpenPet-first, builtin optional. 手动 CLI 需要可观测失败；hook 路径由
hookcats_bridge.py 负责保持非阻塞。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any


DEFAULT_BASE_URLS = {
    "openpet": "http://127.0.0.1:17321",
    "builtin": "http://127.0.0.1:17322",
}
VALID_EVENTS = {"thinking", "tool-running", "reviewing", "success", "failure", "attention", "idle"}
REQUEST_TIMEOUT = 3


def configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except Exception:
            pass


configure_stdio()

ROOT_DIR = Path(__file__).parent.resolve()
BRIDGE_SCRIPT = ROOT_DIR / "hookcats_bridge.py"
CLAUDE_SETTINGS = Path.home() / ".claude" / "settings.json"
CODEX_HOOKS = Path.home() / ".codex" / "hooks.json"
CODEX_CONFIG = Path.home() / ".codex" / "config.toml"


@dataclass(frozen=True)
class RuntimeConfig:
    runtime: str
    base_url: str
    source: str


class RuntimeRequestError(Exception):
    def __init__(self, message: str, status_code: int | None = None, body: str = ""):
        super().__init__(message)
        self.status_code = status_code
        self.body = body


class RuntimeClient:
    def __init__(self, base_url: str):
        self.base_url = base_url.rstrip("/")

    def get_json(self, path: str) -> dict[str, Any]:
        return self._request_json("GET", path)

    def post_json(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        return self._request_json("POST", path, payload)

    def status(self) -> dict[str, Any]:
        return self.get_json("/api/status")

    def event(self, event_type: str, message: str = "", ttl_ms: int = 4000) -> dict[str, Any]:
        return self.post_json("/api/event", {
            "type": event_type,
            "message": message,
            "ttlMs": ttl_ms,
        })

    def say(self, text: str, ttl_ms: int = 4000) -> dict[str, Any]:
        return self.post_json("/api/say", {
            "text": text,
            "ttlMs": ttl_ms,
        })

    def _request_json(self, method: str, path: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        data = None
        headers = {"Accept": "application/json"}
        if payload is not None:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"

        req = urllib.request.Request(
            f"{self.base_url}{path}",
            data=data,
            headers=headers,
            method=method,
        )

        try:
            with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT) as resp:
                body = resp.read().decode("utf-8", errors="replace")
                if not body.strip():
                    return {"ok": True, "statusCode": resp.status}
                try:
                    return json.loads(body)
                except json.JSONDecodeError:
                    return {"ok": True, "statusCode": resp.status, "body": body}
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", errors="replace")
            raise RuntimeRequestError(f"HTTP {e.code} {e.reason}", e.code, body) from e
        except Exception as e:
            raise RuntimeRequestError(str(e)) from e


def infer_runtime(base_url: str) -> str:
    normalized = base_url.rstrip("/")
    for runtime, default_url in DEFAULT_BASE_URLS.items():
        if normalized == default_url:
            return runtime
    return "custom"


def normalize_base_url(base_url: str) -> str:
    return base_url.rstrip("/")


def resolve_runtime_config(args) -> RuntimeConfig:
    runtime_arg = getattr(args, "runtime", None)
    base_url_arg = getattr(args, "base_url", None)

    if base_url_arg:
        base_url = normalize_base_url(base_url_arg)
        return RuntimeConfig(runtime_arg or infer_runtime(base_url), base_url, "args.base_url")

    if runtime_arg:
        return RuntimeConfig(runtime_arg, DEFAULT_BASE_URLS[runtime_arg], "args.runtime")

    env_base_url = os.environ.get("HOOKCATS_BASE_URL")
    if env_base_url:
        base_url = normalize_base_url(env_base_url)
        env_runtime = os.environ.get("HOOKCATS_RUNTIME")
        runtime = env_runtime if env_runtime in DEFAULT_BASE_URLS else infer_runtime(base_url)
        return RuntimeConfig(runtime, base_url, "env.HOOKCATS_BASE_URL")

    env_runtime = os.environ.get("HOOKCATS_RUNTIME")
    if env_runtime in DEFAULT_BASE_URLS:
        return RuntimeConfig(env_runtime, DEFAULT_BASE_URLS[env_runtime], "env.HOOKCATS_RUNTIME")

    legacy_base_url = os.environ.get("OPENPET_URL")
    if legacy_base_url:
        base_url = normalize_base_url(legacy_base_url)
        return RuntimeConfig(infer_runtime(base_url), base_url, "env.OPENPET_URL")

    return RuntimeConfig("openpet", DEFAULT_BASE_URLS["openpet"], "default")


def load_json_file(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    return data if isinstance(data, dict) else {}


def is_hookcats_entry(entry: Any) -> bool:
    if not isinstance(entry, dict):
        return False
    for hook in entry.get("hooks", []):
        if not isinstance(hook, dict):
            continue
        command = hook.get("command", "")
        if "hookcats_bridge.py" in command:
            return True
    return False


def count_hookcats_hooks(config: dict[str, Any]) -> int:
    hooks = config.get("hooks", {})
    if not isinstance(hooks, dict):
        return 0
    count = 0
    for entries in hooks.values():
        if not isinstance(entries, list):
            continue
        count += sum(1 for entry in entries if is_hookcats_entry(entry))
    return count


def inspect_config(path: Path) -> dict[str, Any]:
    result: dict[str, Any] = {
        "path": str(path),
        "exists": path.exists(),
        "hookcatsHooks": 0,
    }
    if not path.exists():
        return result
    try:
        config = load_json_file(path)
        result["hookcatsHooks"] = count_hookcats_hooks(config)
    except Exception as e:
        result["error"] = str(e)
    return result


def build_doctor_report(config: RuntimeConfig) -> dict[str, Any]:
    client = RuntimeClient(config.base_url)
    report: dict[str, Any] = {
        "runtime": config.runtime,
        "baseUrl": config.base_url,
        "source": config.source,
        "runtimeReachable": False,
        "status": None,
        "bridgeScriptPath": str(BRIDGE_SCRIPT),
        "bridgeScriptExists": BRIDGE_SCRIPT.exists(),
        "claude": inspect_config(CLAUDE_SETTINGS),
        "codex": inspect_config(CODEX_HOOKS),
    }

    report["codex"]["configPath"] = str(CODEX_CONFIG)
    report["codex"]["configExists"] = CODEX_CONFIG.exists()
    report["codex"]["codexHooksFeatureHint"] = "check ~/.codex/config.toml"

    try:
        report["status"] = client.status()
        report["runtimeReachable"] = True
    except RuntimeRequestError as e:
        report["runtimeError"] = str(e)
        if e.status_code is not None:
            report["runtimeStatusCode"] = e.status_code
        if e.body:
            report["runtimeErrorBody"] = e.body

    return report


def print_json(data: Any) -> None:
    print(json.dumps(data, indent=2, ensure_ascii=False))


def print_doctor_text(report: dict[str, Any]) -> None:
    print("hookcats doctor")
    print(f"  runtime: {report['runtime']} ({report['source']})")
    print(f"  base URL: {report['baseUrl']}")
    if report["runtimeReachable"]:
        print("  [OK] runtime 可达")
    else:
        print(f"  [ERR] runtime 不可达: {report.get('runtimeError', 'unknown')}")
    print(f"  bridge: {'[OK]' if report['bridgeScriptExists'] else '[ERR]'} {report['bridgeScriptPath']}")

    claude = report["claude"]
    print(f"  Claude settings: {'[OK]' if claude['exists'] else '-'} {claude['path']} ({claude.get('hookcatsHooks', 0)} hookcats hooks)")
    if claude.get("error"):
        print(f"    [ERR] {claude['error']}")

    codex = report["codex"]
    print(f"  Codex hooks: {'[OK]' if codex['exists'] else '-'} {codex['path']} ({codex.get('hookcatsHooks', 0)} hookcats hooks)")
    if codex.get("error"):
        print(f"    [ERR] {codex['error']}")
    print(f"  Codex config: {'[OK]' if codex['configExists'] else '-'} {codex['configPath']}")


def cmd_doctor(args) -> int:
    config = resolve_runtime_config(args)
    report = build_doctor_report(config)
    if args.json:
        print_json(report)
    else:
        print_doctor_text(report)
    return 0


def cmd_status(args) -> int:
    config = resolve_runtime_config(args)
    client = RuntimeClient(config.base_url)
    try:
        status = client.status()
    except RuntimeRequestError as e:
        print(f"runtime 不可达 ({config.base_url}): {e}", file=sys.stderr)
        return 1
    if args.json:
        print_json(status)
    else:
        print(f"runtime: {config.runtime} {config.base_url}")
        print_json(status)
    return 0


def cmd_event(args) -> int:
    config = resolve_runtime_config(args)
    if args.event_type == "idle" and config.runtime == "openpet":
        message = "OpenPet /api/event 不支持 idle；请等待 OpenPet 自动回 idle，或使用 --runtime builtin。"
        if args.json:
            print_json({"ok": False, "error": message, "runtime": config.runtime, "baseUrl": config.base_url})
        else:
            print(message, file=sys.stderr)
        return 1

    client = RuntimeClient(config.base_url)
    try:
        result = client.event(args.event_type, args.message, args.ttl_ms)
    except RuntimeRequestError as e:
        print(f"发送事件失败 ({config.base_url}): {e}", file=sys.stderr)
        if e.body:
            print(e.body, file=sys.stderr)
        return 1
    if args.json:
        print_json(result)
    else:
        print(f"[OK] event {args.event_type} -> {config.base_url}")
    return 0


def cmd_say(args) -> int:
    config = resolve_runtime_config(args)
    client = RuntimeClient(config.base_url)
    try:
        result = client.say(args.text, args.ttl_ms)
    except RuntimeRequestError as e:
        print(f"发送 say 失败 ({config.base_url}): {e}", file=sys.stderr)
        if e.body:
            print(e.body, file=sys.stderr)
        return 1
    if args.json:
        print_json(result)
    else:
        print(f"[OK] say -> {config.base_url}")
    return 0


def print_install_report(report: dict[str, Any]) -> None:
    action = report.get("action", "install")
    dry_run = report.get("dryRun", False)
    print(f"hookcats {action}{' dry-run' if dry_run else ''}")
    print(f"  runtime: {report.get('runtime', 'N/A')}")
    if report.get("baseUrl"):
        print(f"  base URL: {report['baseUrl']}")
    for item in report.get("targets", []):
        print(f"  [{item['target']}] {item['path']}")
        print(f"    exists: {item['exists']}")
        print(f"    remove old hookcats entries: {item.get('removed', 0)}")
        if action == "install":
            print(f"    add hookcats entries: {item.get('added', 0)}")
            sample = item.get("sampleCommand")
            if sample:
                print(f"    sample: {sample}")
        print(f"    written: {item.get('written', False)}")
    if dry_run:
        print("  未写入任何文件。")


def cmd_install(args) -> int:
    config = resolve_runtime_config(args)
    try:
        import install as installer
        base_url = config.base_url if config.source in {"args.base_url", "env.HOOKCATS_BASE_URL", "env.OPENPET_URL"} else None
        runtime = config.runtime if config.runtime in DEFAULT_BASE_URLS else "openpet"
        report = installer.install_hooks(
            target=args.target,
            runtime=runtime,
            base_url=base_url,
            dry_run=args.dry_run,
        )
    except Exception as e:
        print(f"安装失败: {e}", file=sys.stderr)
        return 1

    if args.json:
        print_json(report)
    else:
        print_install_report(report)
    return 0


def cmd_uninstall(args) -> int:
    try:
        import install as installer
        report = installer.uninstall_hooks(target=args.target, dry_run=args.dry_run)
    except Exception as e:
        print(f"卸载失败: {e}", file=sys.stderr)
        return 1

    if args.json:
        print_json(report)
    else:
        print_install_report(report)
    return 0


def add_common_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--runtime", choices=sorted(DEFAULT_BASE_URLS), help="运行时: openpet 或 builtin")
    parser.add_argument("--base-url", help="运行时 HTTP 地址，优先级高于 --runtime")
    parser.add_argument("--json", action="store_true", help="输出 JSON")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="hookcats CLI: OpenPet-first, builtin optional")
    subparsers = parser.add_subparsers(dest="command", required=True)

    doctor = subparsers.add_parser("doctor", help="检查 runtime 和 hook 配置")
    add_common_options(doctor)
    doctor.set_defaults(func=cmd_doctor)

    status = subparsers.add_parser("status", help="读取 runtime 状态")
    add_common_options(status)
    status.set_defaults(func=cmd_status)

    say = subparsers.add_parser("say", help="显示文字气泡，不改变动作状态")
    say.add_argument("text", help="气泡文字")
    say.add_argument("--ttl-ms", type=int, default=4000, help="气泡显示时间，单位 ms")
    add_common_options(say)
    say.set_defaults(func=cmd_say)

    event = subparsers.add_parser("event", help="发送宠物状态事件")
    event.add_argument("event_type", choices=sorted(VALID_EVENTS), help="事件类型")
    event.add_argument("--message", default="", help="事件气泡文字")
    event.add_argument("--ttl-ms", type=int, default=4000, help="气泡显示时间，单位 ms")
    add_common_options(event)
    event.set_defaults(func=cmd_event)

    install_cmd = subparsers.add_parser("install", help="安装 Claude/Codex hook")
    install_cmd.add_argument("--target", choices=["all", "claude", "codex"], default="all", help="安装目标")
    install_cmd.add_argument("--dry-run", action="store_true", help="只预览，不写文件")
    add_common_options(install_cmd)
    install_cmd.set_defaults(func=cmd_install)

    uninstall_cmd = subparsers.add_parser("uninstall", help="卸载 hookcats hook")
    uninstall_cmd.add_argument("--target", choices=["all", "claude", "codex"], default="all", help="卸载目标")
    uninstall_cmd.add_argument("--dry-run", action="store_true", help="只预览，不写文件")
    add_common_options(uninstall_cmd)
    uninstall_cmd.set_defaults(func=cmd_uninstall)

    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
