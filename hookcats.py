"""
hookcats.py — Windows 桌面 AI 宠物

支持 Codex 宠物 spritesheet 或内置像素猫回退。
Hook 事件 → HTTP 本地接口 → 桌面宠物动画。

启动: python hookcats.py [--pet pets/nia]
"""

import tkinter as tk
import http.server
import json
import threading
import queue
import time
import sys
import os
import io

def configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except Exception:
            pass


configure_stdio()

PORT = 17322
FPS = 10
BUBBLE_TTL = 4000
TERMINAL_STATE_TTL = {"success": 2500, "failure": 3000}
ONGOING_STATES = {"thinking", "tool-running", "reviewing", "attention"}
ONGOING_STATE_TTL = 10 * 60 * 1000

# ── Spritesheet 宠物加载 ───────────────────────────────

def load_pet(pet_dir: str | None) -> dict | None:
    """从目录加载 pet.json + spritesheet，切帧。返回 None 表示加载失败。"""
    if not pet_dir or not os.path.isdir(pet_dir):
        return None
    try:
        from PIL import Image
        pet_json_path = os.path.join(pet_dir, "pet.json")
        with open(pet_json_path, "r", encoding="utf-8") as f:
            meta = json.load(f)
        spritesheet_path = os.path.join(pet_dir, meta.get("spritesheetPath", "spritesheet.png"))
        if not os.path.exists(spritesheet_path):
            # Try .webp
            alt = spritesheet_path.replace(".png", ".webp")
            if os.path.exists(alt):
                spritesheet_path = alt
            else:
                return None

        img = Image.open(spritesheet_path).convert("RGBA")

        # Grid info
        grid = meta.get("grid", {})
        cols = grid.get("columns", 8)
        rows = grid.get("rows", 9)
        cw = grid.get("cellWidth", img.width // cols)
        ch = grid.get("cellHeight", img.height // rows)

        # Scale
        scale = meta.get("scale", 0.75)
        display_cw = int(cw * scale)
        display_ch = int(ch * scale)

        # Slice all frames
        frames = []
        for row in range(rows):
            row_frames = []
            for col in range(cols):
                x, y = col * cw, row * ch
                cell = img.crop((x, y, x + cw, y + ch))
                if scale != 1.0:
                    cell = cell.resize((display_cw, display_ch), Image.LANCZOS)
                # Convert to tkinter PhotoImage
                bio = io.BytesIO()
                cell.save(bio, format="PNG")
                row_frames.append(bio.getvalue())
            frames.append(row_frames)

        # State mapping
        state_rows = {}
        for state_name, info in meta.get("states", {}).items():
            state_rows[state_name] = {
                "row": info["row"],
                "frames": min(info.get("frames", cols), cols),
            }

        print(f"Loaded pet '{meta.get('displayName', meta.get('id', '?'))}': "
              f"{cols}x{rows} grid, {cw}x{ch} cells -> {display_cw}x{display_ch} display")

        return {
            "name": meta.get("displayName", meta.get("id", "pet")),
            "cell_w": display_cw,
            "cell_h": display_ch,
            "frames": frames,
            "state_rows": state_rows,
            "cols": cols,
        }
    except Exception as e:
        print(f"Failed to load pet: {e}")
        return None


# ── 内置像素猫（回退）──────────────────────────────────

PIXEL_IDLE = [
    [0,0,1,1,1,1,0,0, 0,1,2,2,2,2,1,0, 0,1,2,2,2,2,1,0, 0,1,2,3,3,2,1,0,
     0,1,2,4,4,2,1,0, 0,1,2,2,2,2,1,0, 0,0,1,2,2,1,0,0, 0,0,1,2,2,1,0,0],
    [0,0,1,1,1,1,0,0, 0,1,2,2,2,2,1,0, 0,1,2,2,2,2,1,0, 0,1,2,3,3,2,1,0,
     0,1,2,0,0,2,1,0, 0,1,2,2,2,2,1,0, 0,0,1,2,2,1,0,0, 0,0,1,2,2,1,0,0],
    [0,0,0,1,1,0,0,0, 0,0,1,2,2,2,0,0, 0,1,2,2,2,2,1,0, 0,1,2,3,3,2,1,0,
     0,1,2,4,4,2,1,0, 0,1,2,2,2,2,1,0, 0,0,1,2,2,1,0,0, 0,0,1,2,2,1,0,0],
    [0,0,1,1,1,1,0,0, 0,1,2,2,2,2,1,0, 0,1,2,2,2,2,1,0, 0,1,2,3,3,2,1,0,
     0,1,2,4,4,2,1,0, 0,1,2,2,2,2,1,0, 0,0,1,2,2,1,0,0, 0,0,1,2,2,1,0,0],
]

PIXEL_THINKING = [
    [0,0,0,1,1,0,0,0, 0,0,1,2,2,2,1,0, 0,1,2,2,2,2,2,1, 0,1,2,3,3,2,1,0,
     0,1,2,4,4,2,1,0, 0,1,2,2,2,2,1,0, 0,0,1,2,2,1,0,0, 0,0,1,2,2,1,0,0],
    [0,0,0,1,1,0,0,0, 0,0,1,2,2,2,1,0, 0,1,2,2,2,2,2,1, 0,1,2,3,3,2,1,0,
     0,1,2,0,4,2,1,0, 0,1,2,2,2,2,1,0, 0,0,1,2,2,1,0,0, 0,0,1,2,2,1,0,0],
    [0,0,0,1,1,0,0,0, 0,0,1,2,2,2,1,0, 0,1,2,2,2,2,2,1, 0,1,2,3,3,2,1,0,
     0,1,2,0,4,2,1,0, 0,1,2,2,2,2,1,0, 0,0,1,2,2,1,0,0, 0,0,1,2,2,1,0,0],
    [0,0,0,1,1,0,0,0, 0,0,1,2,2,2,1,0, 0,1,2,2,2,2,2,1, 0,1,2,3,3,2,1,0,
     0,1,2,4,0,2,1,0, 0,1,2,2,2,2,1,0, 0,0,1,2,2,1,0,0, 0,0,1,2,2,1,0,0],
]

PIXEL_TOOL = [
    [0,0,0,0,0,1,1,0, 0,0,0,0,1,2,2,1, 0,0,0,1,2,2,2,0, 0,1,1,2,3,2,1,0,
     0,1,2,2,4,2,1,0, 0,1,2,2,2,2,1,0, 0,0,1,2,2,1,0,0, 0,0,1,2,2,1,0,0],
    [0,0,0,0,1,1,0,0, 0,0,0,1,2,2,1,0, 0,0,1,2,2,2,1,0, 0,1,2,2,3,2,1,0,
     0,1,2,2,4,2,1,0, 0,1,2,2,2,2,1,0, 0,0,1,2,2,1,0,0, 0,0,1,2,2,1,0,0],
    [0,0,0,0,1,1,0,0, 0,0,0,1,2,2,1,0, 0,0,1,2,2,2,1,0, 0,1,2,2,3,2,1,0,
     0,1,2,2,4,2,1,0, 0,1,2,2,2,2,1,0, 0,0,1,2,2,1,0,0, 0,0,1,2,2,1,0,0],
    [0,0,0,0,0,1,1,0, 0,0,0,0,1,2,2,1, 0,0,0,1,2,2,2,0, 0,1,1,2,3,2,1,0,
     0,1,2,2,4,2,1,0, 0,1,2,2,2,2,1,0, 0,0,1,2,2,1,0,0, 0,0,1,2,2,1,0,0],
]

PIXEL_SUCCESS = [
    [0,0,1,1,1,1,0,0, 0,1,2,2,2,2,1,0, 0,1,2,2,2,2,1,0, 0,1,2,3,3,2,1,0,
     0,1,2,0,0,2,1,0, 0,1,2,2,3,2,1,0, 0,1,5,2,2,5,1,0, 0,0,1,2,2,1,0,0],
    [0,0,1,1,1,1,0,0, 0,1,2,2,2,2,1,0, 0,1,2,2,2,2,1,0, 0,1,2,3,3,2,1,0,
     0,1,0,4,4,0,1,0, 0,1,2,2,3,2,1,0, 0,1,5,2,2,5,1,0, 0,0,1,2,2,1,0,0],
    [0,0,1,1,1,1,0,0, 0,1,2,2,2,2,1,0, 0,1,2,2,2,2,1,0, 0,1,2,3,3,2,1,0,
     0,1,2,0,0,2,1,0, 0,1,2,2,3,2,1,0, 0,1,5,2,2,5,1,0, 0,0,1,2,2,1,0,0],
    [0,0,1,1,1,1,0,0, 0,1,2,2,2,2,1,0, 0,1,2,2,2,2,1,0, 0,1,2,3,3,2,1,0,
     0,1,2,0,0,2,1,0, 0,1,2,2,3,2,1,0, 0,0,1,2,2,1,0,0, 0,0,1,2,2,1,0,0],
]

PIXEL_FAILURE = [
    [0,0,1,1,1,1,0,0, 0,1,2,2,2,2,1,0, 0,1,2,2,2,2,1,0, 0,1,2,4,4,2,1,0,
     0,1,2,2,2,2,1,0, 0,1,2,0,0,2,1,0, 0,0,1,2,2,1,0,0, 0,0,0,1,1,0,0,0],
    [0,0,1,1,1,1,0,0, 0,1,2,2,2,2,1,0, 0,1,2,2,2,2,1,0, 0,1,2,4,4,2,1,0,
     0,1,2,2,2,2,1,0, 0,1,0,2,2,0,1,0, 0,0,1,2,2,1,0,0, 0,0,0,1,1,0,0,0],
    [0,0,1,1,1,1,0,0, 0,1,2,2,2,2,1,0, 0,1,2,2,2,2,1,0, 0,1,2,4,4,2,1,0,
     0,1,2,2,2,2,1,0, 0,1,0,2,2,0,1,0, 0,0,1,2,2,1,0,0, 0,0,0,1,1,0,0,0],
    [0,0,1,1,1,1,0,0, 0,1,2,2,2,2,1,0, 0,1,2,2,2,2,1,0, 0,1,0,4,4,0,1,0,
     0,1,2,2,2,2,1,0, 0,1,0,2,2,0,1,0, 0,0,1,2,2,1,0,0, 0,0,0,1,1,0,0,0],
]

PIXEL_ATTENTION = [
    [0,0,1,1,1,1,0,0, 0,1,2,2,2,2,1,0, 5,1,2,2,2,2,1,0, 0,1,2,3,3,2,1,0,
     0,1,2,4,4,2,1,0, 0,1,2,2,2,2,1,0, 0,0,1,2,2,1,0,0, 0,0,1,2,2,1,0,0],
    [0,0,1,1,1,1,0,0, 5,1,2,2,2,2,1,0, 0,1,2,2,2,2,1,0, 0,1,2,3,3,2,1,0,
     0,1,2,4,4,2,1,0, 0,1,2,2,2,2,1,0, 0,0,1,2,2,1,0,0, 0,0,1,2,2,1,0,0],
    [0,0,1,1,1,1,0,0, 0,1,2,2,2,2,1,0, 5,1,2,2,2,2,1,0, 0,1,2,3,3,2,1,0,
     0,1,2,4,4,2,1,0, 0,1,2,2,2,2,1,0, 0,0,1,2,2,1,0,0, 0,0,1,2,2,1,0,0],
    [0,0,1,1,1,1,0,0, 5,1,2,2,2,2,1,0, 0,1,2,2,2,2,1,0, 0,1,2,3,3,2,1,0,
     0,1,2,4,4,2,1,0, 0,1,2,2,2,2,1,0, 0,0,1,2,2,1,0,0, 0,0,1,2,2,1,0,0],
]

PIXEL_COLORS = {
    0: "", 1: "#1a1a2e", 2: "#e8a87c", 3: "#f5d5b8", 4: "#2d2d2d", 5: "#ff6b6b", 6: "#fff",
}

PIXELS = {
    "idle": PIXEL_IDLE, "thinking": PIXEL_THINKING, "tool-running": PIXEL_TOOL,
    "reviewing": PIXEL_THINKING,
    "success": PIXEL_SUCCESS, "failure": PIXEL_FAILURE, "attention": PIXEL_ATTENTION,
}

ANIM_FRAMES_PIXEL = 4
PIXEL_GRID = 8
PIXEL_SIZE = 20


# ── 事件队列 ──────────────────────────────────────────
event_queue = queue.Queue()
status_lock = threading.Lock()
runtime_status = {
    "status": "running",
    "name": "hookcats",
    "runtime": "builtin",
    "port": PORT,
    "currentState": "idle",
}


def update_runtime_state(state: str) -> None:
    """更新 HTTP status 快照。"""
    with status_lock:
        runtime_status["currentState"] = state


def get_runtime_status() -> dict:
    """读取 HTTP status 快照。"""
    with status_lock:
        return dict(runtime_status)


class PetWindow:
    def __init__(self, pet_data: dict | None = None):
        self.root = tk.Tk()
        self.root.title("hookcats")
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.root.attributes("-transparentcolor", "#010101")
        self.root.configure(bg="#010101")

        self.pet = pet_data  # None = use pixel fallback

        if pet_data:
            win_w = pet_data["cell_w"]
            win_h = pet_data["cell_h"] + 40
        else:
            win_w = PIXEL_GRID * PIXEL_SIZE
            win_h = PIXEL_GRID * PIXEL_SIZE + 40

        self.win_w = win_w
        self.win_h = win_h

        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        self.root.geometry(f"{win_w}x{win_h}+{sw - win_w - 50}+{sh - win_h - 100}")

        self.canvas = tk.Canvas(
            self.root, width=win_w, height=win_h,
            bg="#010101", highlightthickness=0
        )
        self.canvas.pack()

        self.current_state = "idle"
        self.current_frame = 0
        self.state_since = time.time()
        self.pet_items = []
        self.bubble_text = None
        self.bubble_bg = None
        self._bubble_token = 0
        self._spritesheet_tk_cache = {}

        self._drag_x = 0
        self._drag_y = 0
        self.canvas.bind("<Button-1>", self._on_drag_start)
        self.canvas.bind("<B1-Motion>", self._on_drag_move)
        self.canvas.bind("<Button-3>", self._on_right_click)

        self._animate()
        self._poll_events()

    def _on_drag_start(self, event):
        self._drag_x = event.x
        self._drag_y = event.y

    def _on_drag_move(self, event):
        x = self.root.winfo_x() + event.x - self._drag_x
        y = self.root.winfo_y() + event.y - self._drag_y
        self.root.geometry(f"+{x}+{y}")

    def _on_right_click(self, event):
        menu = tk.Menu(self.root, tearoff=0)
        menu.add_command(label="退出 hookcats", command=self.root.destroy)
        menu.tk_popup(event.x_root, event.y_root)

    def render_state(self, state: str) -> str:
        if self.pet:
            if state in self.pet["state_rows"]:
                return state
            if state == "reviewing" and "thinking" in self.pet["state_rows"]:
                return "thinking"
            return "idle"
        if state in PIXELS:
            return state
        return "idle"

    def set_state(self, state: str, message: str = "", ttl_ms: int = BUBBLE_TTL):
        if state == "idle":
            self._hide_bubble()
        self.current_state = state
        self.current_frame = 0
        self.state_since = time.time()
        update_runtime_state(state)
        self._draw_frame()
        if message:
            self._show_bubble(message, ttl_ms)

    def _show_bubble(self, text: str, ttl_ms: int = BUBBLE_TTL):
        if self.bubble_text:
            self.canvas.delete(self.bubble_text)
            self.canvas.delete(self.bubble_bg)
        if not text.strip():
            return
        if len(text) > 40:
            text = text[:38] + "…"
        bw = min(len(text) * 10 + 20, self.win_w)
        bh = 24
        self.bubble_bg = self.canvas.create_rectangle(
            0, 0, bw, bh, fill="#2d2d2d", outline="#555", width=1
        )
        self.bubble_text = self.canvas.create_text(
            bw // 2, bh // 2, text=text, fill="#eee", font=("Consolas", 9), anchor="center"
        )
        self._bubble_token += 1
        token = self._bubble_token
        self.root.after(ttl_ms, lambda: self._hide_bubble(token))

    def _hide_bubble(self, token: int | None = None):
        if token is not None and token != self._bubble_token:
            return
        if self.bubble_text:
            self.canvas.delete(self.bubble_text)
            self.bubble_text = None
        if self.bubble_bg:
            self.canvas.delete(self.bubble_bg)
            self.bubble_bg = None

    def _draw_frame(self):
        for item in self.pet_items:
            self.canvas.delete(item)
        self.pet_items.clear()

        if self.pet:
            self._draw_spritesheet_frame()
        else:
            self._draw_pixel_frame()

    def _draw_spritesheet_frame(self):
        pet = self.pet
        state_info = pet["state_rows"].get(self.render_state(self.current_state))
        if not state_info:
            return
        row = state_info["row"]
        n_frames = state_info["frames"]
        col = self.current_frame % n_frames

        frame_bytes = pet["frames"][row][col]
        cache_key = f"{row}_{col}"
        if cache_key not in self._spritesheet_tk_cache:
            self._spritesheet_tk_cache[cache_key] = tk.PhotoImage(data=frame_bytes)
        photo = self._spritesheet_tk_cache[cache_key]

        ox = (self.win_w - pet["cell_w"]) // 2
        oy = 36
        item = self.canvas.create_image(ox, oy, image=photo, anchor="nw")
        self.pet_items.append(item)

    def _draw_pixel_frame(self):
        pixels = PIXELS[self.render_state(self.current_state)][self.current_frame % ANIM_FRAMES_PIXEL]
        ox = (self.win_w - PIXEL_GRID * PIXEL_SIZE) // 2
        oy = 36
        for row in range(PIXEL_GRID):
            for col in range(PIXEL_GRID):
                ci = pixels[row * PIXEL_GRID + col]
                if ci == 0:
                    continue
                color = PIXEL_COLORS[ci]
                x1 = ox + col * PIXEL_SIZE
                y1 = oy + row * PIXEL_SIZE
                item = self.canvas.create_rectangle(
                    x1, y1, x1 + PIXEL_SIZE, y1 + PIXEL_SIZE,
                    fill=color, outline="", width=0,
                )
                self.pet_items.append(item)

    def _animate(self):
        self._draw_frame()
        render_state = self.render_state(self.current_state)
        if self.pet:
            state_info = self.pet["state_rows"].get(render_state, {})
            n_frames = state_info.get("frames", 8)
        else:
            n_frames = ANIM_FRAMES_PIXEL
        self.current_frame = (self.current_frame + 1) % n_frames

        elapsed = (time.time() - self.state_since) * 1000
        if self.current_state in TERMINAL_STATE_TTL:
            if elapsed >= TERMINAL_STATE_TTL[self.current_state]:
                self.current_state = "idle"
                self.current_frame = 0
                update_runtime_state("idle")
                self._hide_bubble()
        elif self.current_state in ONGOING_STATES:
            if elapsed >= ONGOING_STATE_TTL:
                self.current_state = "idle"
                self.current_frame = 0
                update_runtime_state("idle")
                self._hide_bubble()

        self.root.after(1000 // FPS, self._animate)

    def _poll_events(self):
        try:
            while True:
                event = event_queue.get_nowait()
                kind = event.get("kind", "event")
                msg = event.get("message") or event.get("text") or ""
                ttl_ms = int(event.get("ttlMs", BUBBLE_TTL))
                if kind == "say":
                    self._show_bubble(msg, ttl_ms)
                    continue
                state = event.get("type", "idle")
                self.set_state(state, msg, ttl_ms)
        except queue.Empty:
            pass
        self.root.after(50, self._poll_events)


# ── HTTP 服务器 ────────────────────────────────────────

class PetHandler(http.server.BaseHTTPRequestHandler):
    def read_json_body(self) -> dict:
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length).decode("utf-8")
        data = json.loads(body) if body.strip() else {}
        return data if isinstance(data, dict) else {}

    def send_json(self, status_code: int, payload: dict):
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(payload, ensure_ascii=False).encode("utf-8"))

    def do_POST(self):
        if self.path == "/api/event":
            try:
                event_queue.put(self.read_json_body())
                self.send_json(200, {"ok": True})
            except Exception as e:
                self.send_json(400, {"ok": False, "error": str(e)})
        elif self.path == "/api/say":
            try:
                data = self.read_json_body()
                event_queue.put({
                    "kind": "say",
                    "message": data.get("message") or data.get("text") or "",
                    "ttlMs": data.get("ttlMs", BUBBLE_TTL),
                })
                self.send_json(200, {"ok": True})
            except Exception as e:
                self.send_json(400, {"ok": False, "error": str(e)})
        else:
            self.send_json(404, {"ok": False, "error": "not found"})

    def do_GET(self):
        if self.path == "/api/status":
            self.send_json(200, get_runtime_status())
        else:
            self.send_json(404, {"ok": False, "error": "not found"})

    def log_message(self, format, *args):
        pass


def start_server():
    http.server.HTTPServer(("127.0.0.1", PORT), PetHandler).serve_forever()


# ── 主入口 ────────────────────────────────────────────

def main():
    pet_dir = None
    args = sys.argv[1:]
    if "--pet" in args:
        idx = args.index("--pet")
        if idx + 1 < len(args):
            pet_dir = args[idx + 1]

    print(f"hookcats 启动中... (127.0.0.1:{PORT})")
    print("   右键宠物 → 退出")

    pet_data = load_pet(pet_dir)
    if pet_data:
        print(f"   宠物: {pet_data['name']} ({pet_data['cell_w']}x{pet_data['cell_h']})")
    else:
        if pet_dir:
            print(f"   加载 {pet_dir} 失败，使用像素猫回退")
        print("   宠物: 像素橘猫 (fallback)")
    print()

    threading.Thread(target=start_server, daemon=True).start()
    PetWindow(pet_data).root.mainloop()


if __name__ == "__main__":
    main()
