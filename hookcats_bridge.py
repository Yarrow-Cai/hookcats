"""
hookcats_bridge.py — Hook → hookcats 桥接脚本

由 Claude Code / Codex CLI 的生命周期 hook 调用。
解析 hookcats-bridge 兼容参数，映射到 hookcats HTTP API 事件。
"""

import sys
import json
import argparse
import urllib.request
import os
import time
import ctypes

# ── 配置 ──────────────────────────────────────────────
# Runtime 未运行时静默跳过，不阻塞 agent

DEFAULT_BASE_URLS = {
    "openpet": "http://127.0.0.1:17321",
    "builtin": "http://127.0.0.1:17322",
}
def configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except Exception:
            pass


configure_stdio()

_UNREACHABLE_SINCE_BY_BASE = {}
_UNREACHABLE_COOLDOWN = 30.0  # 不可达后 30 秒内不再尝试

# ── 状态映射：hookcats-bridge event → hookcats companion event ──
EVENT_MAP = {
    "session_start": None,         # 会话开始，不触发宠物状态
    "session_end": None,           # 会话结束，让气泡自然消失
    "user_prompt": "thinking",     # 用户提交 prompt → 思考中
    "pre_tool_use": "tool-running",# 工具调用 → 执行工具
    "post_tool_use": "success",    # 工具成功 → 完成
    "ask_user": "attention",       # Agent 问用户 → 需要关注
    "ask_user_resolved": None,     # 问答已解决 → 恢复（不发事件）
    "permission_ask": "attention", # 权限请求 → 需要关注
    "stop": "success",             # 回复完成 → 成功
    "error": "failure",            # 出错 → 失败
}

# ── 辅助 ──────────────────────────────────────────────

def read_stdin_bytes() -> bytes:
    """非阻塞读取 stdin，避免手动运行 bridge 时卡住。"""
    try:
        if sys.stdin.isatty():
            return b""
    except Exception:
        return b""

    if os.name == "nt":
        try:
            handle = ctypes.windll.kernel32.GetStdHandle(-10)  # STD_INPUT_HANDLE
            if handle in (0, -1):
                return b""
            file_type = ctypes.windll.kernel32.GetFileType(handle)
            if file_type == 0x0002:  # FILE_TYPE_CHAR
                return b""
            if file_type == 0x0003:  # FILE_TYPE_PIPE
                available = ctypes.c_ulong(0)
                ok = ctypes.windll.kernel32.PeekNamedPipe(
                    handle, None, 0, None, ctypes.byref(available), None
                )
                if not ok or available.value == 0:
                    return b""
                return os.read(sys.stdin.fileno(), available.value)
        except Exception:
            return b""

    try:
        return sys.stdin.buffer.read()
    except Exception:
        return b""


def safe_read_stdin() -> dict:
    """安全读取 stdin JSON（hook 通过 stdin 传入 payload）。"""
    try:
        text = read_stdin_bytes().decode("utf-8").strip()
        if text:
            return json.loads(text)
    except Exception:
        pass
    return {}


def resolve_base_url(args) -> str:
    """按 CLI、环境变量和默认值解析 runtime base URL。"""
    if args.base_url:
        return args.base_url.rstrip("/")

    if args.runtime:
        return DEFAULT_BASE_URLS[args.runtime]

    env_base_url = os.environ.get("HOOKCATS_BASE_URL")
    if env_base_url:
        return env_base_url.rstrip("/")

    env_runtime = os.environ.get("HOOKCATS_RUNTIME")
    if env_runtime in DEFAULT_BASE_URLS:
        return DEFAULT_BASE_URLS[env_runtime]

    legacy_base_url = os.environ.get("OPENPET_URL")
    if legacy_base_url:
        return legacy_base_url.rstrip("/")

    return DEFAULT_BASE_URLS["openpet"]


def parse_filter(expr: str) -> tuple[str, str] | None:
    """解析 key=value 过滤表达式，格式错误时返回 None。"""
    if not expr:
        return None
    if "=" not in expr:
        sys.stderr.write(f"hookcats_bridge: invalid filter expression: {expr}\n")
        return None
    key, val = expr.split("=", 1)
    if not key:
        sys.stderr.write(f"hookcats_bridge: invalid filter key: {expr}\n")
        return None
    return key, val


def post_event(base_url: str, event_type: str, message: str = "", ttl_ms: int = 4000):
    """向 Runtime HTTP API 发送伴侣事件。Runtime 未运行时静默跳过。"""
    now = time.time()
    unreachable_since = _UNREACHABLE_SINCE_BY_BASE.get(base_url, 0.0)
    if unreachable_since > 0:
        if now - unreachable_since < _UNREACHABLE_COOLDOWN:
            return False
        _UNREACHABLE_SINCE_BY_BASE.pop(base_url, None)

    payload = json.dumps({
        "type": event_type,
        "message": message,
        "ttlMs": ttl_ms,
    }).encode("utf-8")

    try:
        req = urllib.request.Request(
            f"{base_url}/api/event",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        urllib.request.urlopen(req, timeout=1)
        return True
    except Exception:
        _UNREACHABLE_SINCE_BY_BASE[base_url] = time.time()
        return False


def build_message(stdin_data: dict, args) -> str:
    """从 hook stdin payload 构建人类可读的消息文本。"""
    parts = []

    tool_name = stdin_data.get("tool_name") or stdin_data.get("toolName", "")
    if tool_name:
        parts.append(f"[{tool_name}]")

    prompt = stdin_data.get("prompt") or stdin_data.get("prompt_text", "")
    if prompt:
        # 截断用户 prompt
        short = prompt[:80].replace("\n", " ")
        if len(prompt) > 80:
            short += "…"
        parts.append(short)

    # fallback: 用事件名
    if not parts:
        label = {
            "session_start": "新会话开始",
            "session_end": "会话结束",
            "user_prompt": "收到新消息",
            "pre_tool_use": f"执行工具: {tool_name or '...'}",
            "post_tool_use": f"{tool_name or '工具'} 完成",
            "permission_ask": f"需要授权: {tool_name or '...'}",
            "ask_user": "AI 有问题要问",
            "stop": "回复完成 ✓",
            "error": "出错了 ✗",
        }.get(args.event, args.event)
        parts.append(label)

    return " · ".join(p for p in parts if p)


# ── 主入口 ────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="hookcats-bridge: Hook → hookcats")
    parser.add_argument("--tool", required=True, choices=["claude-code", "codex"],
                        help="AI 工具名称")
    parser.add_argument("--event", required=True,
                        help="事件名 (session_start, user_prompt, pre_tool_use, ...)")
    parser.add_argument("--runtime", choices=sorted(DEFAULT_BASE_URLS), default="",
                        help="运行时: openpet 或 builtin")
    parser.add_argument("--base-url", default="",
                        help="运行时 HTTP 地址，优先级高于 --runtime")
    parser.add_argument("--require", default="",
                        help="要求匹配的字段 (key=value)")
    parser.add_argument("--exclude", default="",
                        help="要求不匹配的字段 (key=value)")

    try:
        args = parser.parse_args()
    except SystemExit as e:
        # argparse exits on --help or bad args; log and return success
        sys.stderr.write(f"hookcats_bridge: argparse exit code={e.code}\n")
        return 0

    base_url = resolve_base_url(args)

    # 读取 stdin payload
    stdin_data = safe_read_stdin()

    # 处理 --require / --exclude 过滤
    required = parse_filter(args.require)
    if args.require and required is None:
        return 0
    if required:
        key, val = required
        actual = str(stdin_data.get(key, ""))
        if actual != val:
            return 0  # 不匹配，静默退出

    excluded = parse_filter(args.exclude)
    if args.exclude and excluded is None:
        return 0
    if excluded:
        key, val = excluded
        actual = str(stdin_data.get(key, ""))
        if actual == val:
            return 0  # 匹配了排除项，静默退出

    # Codex stop hook 防递归
    is_codex_stop = (args.tool == "codex" and args.event == "stop")
    if is_codex_stop:
        if stdin_data.get("stop_hook_active"):
            return 0  # 递归调用，静默退出
        # Codex session_id 常为空，尝试从 transcript_path 提取
        session_id = stdin_data.get("session_id", "")
        if not session_id:
            transcript_path = stdin_data.get("transcript_path", "")
            if transcript_path:
                import re
                match = re.search(r"rollout-[^-]+-([a-f0-9-]+)\.jsonl", transcript_path)
                if match:
                    session_id = f"codex-{match.group(1)}"

    # 映射事件
    event_type = EVENT_MAP.get(args.event)
    if event_type is None:
        return 0  # 该事件不需要发送给宠物

    # 构建消息
    message = build_message(stdin_data, args)

    # 发送
    post_event(base_url, event_type, message)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        sys.stderr.write(f"hookcats_bridge: unhandled {type(e).__name__}: {e}\n")
        sys.exit(0)
