"""
hookcats_bridge.py — Hook → hookcats 桥接脚本

由 Claude Code / Codex CLI 的生命周期 hook 调用。
解析 hookcats-bridge 兼容参数，映射到 hookcats HTTP API 事件。
"""

import sys
import json
import argparse
import urllib.request
import urllib.error
import os
import time

# ── 配置 ──────────────────────────────────────────────
# OpenPet 未运行时静默跳过，不阻塞 agent

OPENPET_BASE = os.environ.get("OPENPET_URL", "http://127.0.0.1:17321")
_OPENPET_UNREACHABLE_SINCE = 0.0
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

def safe_read_stdin() -> dict:
    """安全读取 stdin JSON（hook 通过 stdin 传入 payload）。"""
    try:
        text = sys.stdin.buffer.read().decode("utf-8").strip()
        if text:
            return json.loads(text)
    except Exception:
        pass
    return {}


def post_event(event_type: str, message: str = "", ttl_ms: int = 4000):
    """向 OpenPet HTTP API 发送伴侣事件。OpenPet 未运行时静默跳过。"""
    global _OPENPET_UNREACHABLE_SINCE
    if _OPENPET_UNREACHABLE_SINCE > 0:
        if time.time() - _OPENPET_UNREACHABLE_SINCE < _UNREACHABLE_COOLDOWN:
            return False
        _OPENPET_UNREACHABLE_SINCE = 0.0

    payload = json.dumps({
        "type": event_type,
        "message": message,
        "ttlMs": ttl_ms,
    }).encode("utf-8")

    try:
        req = urllib.request.Request(
            f"{OPENPET_BASE}/api/event",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        urllib.request.urlopen(req, timeout=1)
        return True
    except Exception:
        _OPENPET_UNREACHABLE_SINCE = time.time()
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
    parser = argparse.ArgumentParser(description="hopet-bridge: Hook → hookcats")
    parser.add_argument("--tool", required=True, choices=["claude-code", "codex"],
                        help="AI 工具名称")
    parser.add_argument("--event", required=True,
                        help="事件名 (session_start, user_prompt, pre_tool_use, ...)")
    parser.add_argument("--require", default="",
                        help="要求匹配的字段 (key=value)")
    parser.add_argument("--exclude", default="",
                        help="要求不匹配的字段 (key=value)")

    args = parser.parse_args()

    # 读取 stdin payload
    stdin_data = safe_read_stdin()

    # 处理 --require / --exclude 过滤
    if args.require:
        key, val = args.require.split("=", 1)
        actual = str(stdin_data.get(key, ""))
        if actual != val:
            return 0  # 不匹配，静默退出

    if args.exclude:
        key, val = args.exclude.split("=", 1)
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
            tp = stdin_data.get("transcript_path", "")
            if tp:
                import re
                m = re.search(r"rollout-[^-]+-([a-f0-9-]+)\.jsonl", tp)
                if m:
                    session_id = f"codex-{m.group(1)}"

    # 映射事件
    event_type = EVENT_MAP.get(args.event)
    if event_type is None:
        return 0  # 该事件不需要发送给宠物

    # 构建消息
    message = build_message(stdin_data, args)

    # 发送
    post_event(event_type, message)
    return 0


if __name__ == "__main__":
    sys.exit(main())
