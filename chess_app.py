# language: Python 3.11, file: chess_app.py, target: Windows 11, tkinter control panel for chess_bot
# NEON control panel: keeps Yandex Browser on the main profile attached via CDP :9222,
# runs the Stockfish bot on demand, and can auto-play a whole series of games ("БЕЗ ОСТАНОВКИ").

import asyncio
import ctypes
import json
import math
import os
import queue
import subprocess
import threading
import time
import tkinter as tk
import urllib.request
from argparse import Namespace
from pathlib import Path

import chess_bot

APP_DIR = Path(__file__).resolve().parent
STOCKFISH = APP_DIR / "stockfish.exe"
SETTINGS_PATH = APP_DIR / "settings.json"
MAIN_LINK = APP_DIR / "yd_main"
CDP_PORT = 9222
CHESS_URL = "https://www.chess.com/play/computer"


def _user_data_candidates() -> list[Path]:
    local = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
    roaming = Path(os.environ.get("APPDATA") or (Path.home() / "AppData" / "Roaming"))
    return [
        local / "Yandex" / "YandexBrowser" / "User Data",
        roaming / "Yandex" / "YandexBrowser" / "User Data",
    ]


def find_user_data() -> Path | None:
    for p in _user_data_candidates():
        if p.is_dir():
            return p
    return None


def find_browser() -> Path | None:
    """Ищет browser.exe Яндекса в реестре и стандартных папках установки."""
    pf = Path(os.environ.get("PROGRAMFILES") or r"C:\Program Files")
    pf86 = Path(os.environ.get("PROGRAMFILES(X86)") or r"C:\Program Files (x86)")
    local = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
    base = Path("Yandex") / "YandexBrowser" / "Application" / "browser.exe"
    candidates: list[Path] = []
    try:
        import winreg
        for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                with winreg.OpenKey(hive, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\browser.exe") as key:
                    val, _ = winreg.QueryValueEx(key, "")
                    if val:
                        candidates.append(Path(str(val).strip().strip('"')))
            except OSError:
                pass
    except Exception:
        pass
    candidates += [local / base, pf / base, pf86 / base]
    for p in candidates:
        if p.is_file():
            return p
    return None

# ---------- neon palette ----------
BG = "#05050d"
CARD = "#0f0f20"
EDGE = "#25254a"
CHIP = "#090916"
FG = "#f5f5ff"
MUTED = "#8d8dbb"
DIM = "#55557c"
PINK = "#ff2e88"
CYAN = "#22e6ff"
LIME = "#b6ff3b"
VIOLET = "#9b6bff"
AMBER = "#ffb020"
RED = "#ff3b6b"
GREEN = LIME

FONT = "Bahnschrift"
FONT_MONO = "Consolas"


# ---------- color / drawing helpers ----------
def _hex_to_rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _rgb_to_hex(rgb) -> str:
    return "#%02x%02x%02x" % tuple(max(0, min(255, int(round(c)))) for c in rgb)


def blend(c1: str, c2: str, t: float) -> str:
    a, b = _hex_to_rgb(c1), _hex_to_rgb(c2)
    t = max(0.0, min(1.0, t))
    return _rgb_to_hex(tuple(a[i] + (b[i] - a[i]) * t for i in range(3)))


def draw_pill(canvas: tk.Canvas, x0: float, y0: float, x1: float, y1: float, fill: str, tags=()) -> list[int]:
    h = y1 - y0
    if h <= 0 or x1 <= x0:
        return []
    if x1 - x0 <= h + 1:
        return [canvas.create_oval(x0, y0, x1, y1, fill=fill, outline="", tags=tags)]
    r = h / 2.0
    return [
        canvas.create_oval(x0, y0, x0 + h, y1, fill=fill, outline="", tags=tags),
        canvas.create_oval(x1 - h, y0, x1, y1, fill=fill, outline="", tags=tags),
        canvas.create_rectangle(x0 + r, y0, x1 - r, y1, fill=fill, outline="", tags=tags),
    ]


def draw_pill_gradient(canvas: tk.Canvas, x0: float, y0: float, x1: float, y1: float,
                       c_left: str, c_right: str, tags=()) -> list[int]:
    h = int(round(y1 - y0))
    x0i, x1i = int(round(x0)), int(round(x1))
    y0i, y1i = int(round(y0)), int(round(y1))
    if h <= 0 or x1i <= x0i:
        return []
    if x1i - x0i <= h + 1:
        return [canvas.create_oval(x0i, y0i, x1i, y1i, fill=blend(c_left, c_right, 0.5), outline="", tags=tags)]
    ids = [
        canvas.create_oval(x0i, y0i, x0i + h, y1i, fill=c_left, outline="", tags=tags),
        canvas.create_oval(x1i - h, y0i, x1i, y1i, fill=c_right, outline="", tags=tags),
    ]
    xs, xe = int(x0i + h / 2.0), int(x1i - h / 2.0)
    n = max(1, xe - xs)
    for i in range(n + 1):
        col = blend(c_left, c_right, i / n)
        ids.append(canvas.create_line(xs + i, y0i, xs + i, y1i, fill=col, tags=tags))
    return ids


def draw_gradient_bar(canvas: tk.Canvas, x0: float, y0: float, x1: float, y1: float, colors: list[str], tags=()) -> None:
    n = max(1, int(round(x1 - x0)))
    stops = len(colors) - 1
    for i in range(n):
        t = i / max(1, n - 1) * stops
        idx = min(stops - 1, int(t))
        col = blend(colors[idx], colors[idx + 1], t - idx)
        canvas.create_line(x0 + i, y0, x0 + i, y1, fill=col, tags=tags)


# ---------- widgets ----------
class PillButton(tk.Canvas):
    """Большая неоновая кнопка-пилюля с градиентом, свечением и hover-эффектом."""

    START_GRADIENT = ("#c9ff2e", "#2ee6c5")
    START_HOVER = ("#e6ff8c", "#79f9e1")
    STOP_RING = PINK
    STOP_RING_HOVER = "#ff8cbc"
    STOP_FILL = "#1a0b19"
    STOP_FILL_HOVER = PINK

    def __init__(self, parent, text: str, kind: str = "start", command=None,
                 height: int = 64, width: int = 200, font=(FONT, 18, "bold")):
        super().__init__(parent, height=height, width=width, bg=BG, highlightthickness=0, bd=0,
                         cursor="hand2", takefocus=0)
        self.text = text
        self.kind = kind
        self.command = command
        self.font = font
        self._enabled = True
        self._hover = False
        self._phase = 0.0
        self._glow: list[int] = []
        self.bind("<Configure>", lambda e: self._draw())
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.after(70, self._tick)

    def set_enabled(self, on: bool) -> None:
        if self._enabled == on:
            return
        self._enabled = on
        self.configure(cursor="hand2" if on else "arrow")
        self._draw()

    def _on_enter(self, _e=None):
        if self._enabled:
            self._hover = True
            self._draw()

    def _on_leave(self, _e=None):
        self._hover = False
        self._draw()

    def _on_release(self, e):
        if not self._enabled:
            return
        if 0 <= e.x <= self.winfo_width() and 0 <= e.y <= self.winfo_height() and self.command:
            self.command()

    def _draw(self):
        self.delete("all")
        w = max(40, self.winfo_width())
        h = max(30, self.winfo_height())
        self._glow = []
        if self.kind == "start":
            if not self._enabled:
                draw_pill(self, 4, 5, w - 4, h - 5, "#15152b")
                self.create_text(w / 2, h / 2, text=self.text, font=self.font, fill="#4b4b6e")
            else:
                self._glow = draw_pill(self, 2, 3, w - 2, h - 3, blend(BG, LIME, 0.32))
                g = self.START_HOVER if self._hover else self.START_GRADIENT
                draw_pill_gradient(self, 6, 7, w - 6, h - 7, g[0], g[1])
                self.create_text(w / 2, h / 2 - 1, text=self.text, font=self.font, fill="#03140b")
        else:
            if not self._enabled:
                draw_pill(self, 4, 5, w - 4, h - 5, "#232340")
                draw_pill(self, 6, 7, w - 6, h - 7, "#12121f")
                self.create_text(w / 2, h / 2, text=self.text, font=self.font, fill="#4a4a6a")
            elif self._hover:
                draw_pill(self, 4, 5, w - 4, h - 5, "#ffa6cc")
                draw_pill(self, 6, 7, w - 6, h - 7, self.STOP_FILL_HOVER)
                self.create_text(w / 2, h / 2, text=self.text, font=self.font, fill="#ffffff")
            else:
                draw_pill(self, 4, 5, w - 4, h - 5, self.STOP_RING)
                draw_pill(self, 6, 7, w - 6, h - 7, self.STOP_FILL)
                self.create_text(w / 2, h / 2, text=self.text, font=self.font, fill="#ff86b8")

    def _tick(self):
        self._phase += 0.13
        if self.kind == "start" and self._enabled and self._glow:
            k = 0.5 + 0.5 * math.sin(self._phase)
            col = blend(BG, LIME, 0.16 + 0.34 * k)
            try:
                for i in self._glow:
                    self.itemconfigure(i, fill=col)
            except tk.TclError:
                return
        try:
            self.after(70, self._tick)
        except tk.TclError:
            pass


class ToggleSwitch(tk.Canvas):
    """Тумблер БЕЗ ОСТАНОВКИ: неоновая пилюля с бегунком."""

    def __init__(self, parent, value: bool = False, command=None, bg: str = CARD, width: int = 66, height: int = 34):
        super().__init__(parent, width=width, height=height, bg=bg, highlightthickness=0, bd=0, cursor="hand2")
        self.value = bool(value)
        self.command = command
        self._pos = 1.0 if self.value else 0.0
        self.bind("<Button-1>", lambda e: self._toggle())
        self.bind("<Configure>", lambda e: self._draw())
        self.after(30, self._draw)

    def _toggle(self):
        self.value = not self.value
        self._animate()
        if self.command:
            self.command(self.value)

    def _animate(self):
        target = 1.0 if self.value else 0.0
        step = 0.18
        if abs(self._pos - target) <= step:
            self._pos = target
        else:
            self._pos += step if target > self._pos else -step
        self._draw()
        if self._pos != target:
            self.after(14, self._animate)

    def _draw(self):
        self.delete("all")
        w = max(66, self.winfo_width())
        h = max(34, self.winfo_height())
        if self.value:
            draw_pill_gradient(self, 1, 3, w - 1, h - 3, LIME, CYAN)
        else:
            draw_pill(self, 1, 3, w - 1, h - 3, "#1e1e3d")
        d = h - 12
        pad = 6
        x = pad + (w - 2 * pad - d) * self._pos
        self.create_oval(x, 6, x + d, 6 + d, fill="#ffffff" if self.value else "#7777a8", outline="")


class Stepper(tk.Frame):
    """Поле со значениями: [−] [число] [+], можно печатать вручную."""

    BTN_BG = "#1c1c3f"
    BTN_BG_HOVER = "#30306a"

    def __init__(self, parent, var: tk.StringVar, lo: float, hi: float, step: float,
                 width: int = 3, bg: str = CARD):
        super().__init__(parent, bg=bg)
        self.var = var
        self.lo = lo
        self.hi = hi
        self.step = step
        self._enabled = True
        self.btn_minus = self._mk_btn("−", lambda: self._nudge(-1))
        self.entry = tk.Entry(
            self, textvariable=var, width=width, bg=CHIP, fg=CYAN, insertbackground=CYAN,
            justify="center", relief="flat", highlightthickness=1, highlightbackground=EDGE,
            highlightcolor=CYAN, font=(FONT, 15, "bold"), disabledbackground=CHIP,
            disabledforeground=DIM, selectbackground=VIOLET, selectforeground="#ffffff", bd=0,
        )
        self.entry.pack(side="left", ipady=4, padx=4)
        self.btn_plus = self._mk_btn("+", lambda: self._nudge(1))
        self.entry.bind("<Return>", lambda e: self._normalize())
        self.entry.bind("<FocusOut>", lambda e: self._normalize())

    def _mk_btn(self, text: str, cmd):
        b = tk.Label(self, text=text, bg=self.BTN_BG, fg=FG, font=(FONT, 14, "bold"), width=2,
                     cursor="hand2", bd=0, padx=0, pady=3, takefocus=0)
        b.pack(side="left")
        b.bind("<Button-1>", lambda e: self._enabled and cmd())
        b.bind("<Enter>", lambda e: self._enabled and b.configure(bg=self.BTN_BG_HOVER))
        b.bind("<Leave>", lambda e: b.configure(bg=self.BTN_BG if self._enabled else "#12122a"))
        return b

    def _fmt(self, v: float) -> str:
        if float(self.step).is_integer():
            return str(int(round(v)))
        return f"{v:.1f}"

    def _normalize(self):
        try:
            v = float(self.var.get().replace(",", "."))
        except ValueError:
            return
        self.var.set(self._fmt(max(self.lo, min(self.hi, v))))

    def _nudge(self, sign: int):
        try:
            v = float(self.var.get().replace(",", "."))
        except ValueError:
            v = self.lo
        v = max(self.lo, min(self.hi, v + sign * self.step))
        self.var.set(self._fmt(v))

    def set_enabled(self, on: bool):
        self._enabled = on
        self.entry.configure(state="normal" if on else "disabled")
        for b in (self.btn_minus, self.btn_plus):
            b.configure(fg=FG if on else DIM, bg=self.BTN_BG if on else "#12122a",
                        cursor="hand2" if on else "arrow")


class NeonProgress(tk.Canvas):
    """Неоновая полоса прогресса серии."""

    def __init__(self, parent, bg: str = CARD):
        super().__init__(parent, height=12, bg=bg, highlightthickness=0, bd=0)
        self._done = 0
        self._limit = 1
        self._visible = False
        self._phase = 0.0
        self.bind("<Configure>", lambda e: self._draw())
        self.after(45, self._tick)

    def set(self, done: int, limit: int) -> None:
        self._done = max(0, int(done))
        self._limit = max(0, int(limit))
        self._visible = True
        self._draw()

    def idle(self) -> None:
        self._visible = False
        self._draw()

    def _tick(self):
        if self._visible and self._limit == 0:
            self._phase = (self._phase + 0.02) % 1.0
            self._draw()
        try:
            self.after(45, self._tick)
        except tk.TclError:
            pass

    def _draw(self):
        self.delete("all")
        w = max(40, self.winfo_width())
        h = max(12, self.winfo_height())
        y0, y1 = 1, h - 1
        draw_pill(self, 0, y0, w, y1, "#1a1a3a")
        if not self._visible:
            return
        bh = y1 - y0
        if self._limit > 0:
            ratio = min(1.0, self._done / self._limit)
            if ratio <= 0:
                return
            fw = max(bh, w * ratio)
            draw_pill_gradient(self, 0, y0, min(w, fw), y1, LIME, CYAN)
        else:
            seg = max(bh, w * 0.32)
            sx = -seg + self._phase * (w + seg)
            a, b = max(0.0, sx), min(float(w), sx + seg)
            if b - a > bh * 0.6:
                draw_pill_gradient(self, a, y0, b, y1, LIME, CYAN)


class HintEntry(tk.Entry):
    """Поле ввода с подсказкой-плейсхолдером, не попадающей в StringVar."""

    def __init__(self, parent, var: tk.StringVar, hint: str, **kw):
        self._var = var
        self._hint = hint
        self._hint_var = tk.StringVar(value=hint)
        self._normal_fg = kw.get("fg", FG)
        self._showing_hint = not bool(var.get())
        opts = dict(kw)
        if self._showing_hint:
            opts["fg"] = DIM
        super().__init__(parent, textvariable=self._hint_var if self._showing_hint else var, **opts)
        self.bind("<FocusIn>", self._focus_in, add="+")
        self.bind("<FocusOut>", self._focus_out, add="+")

    def _focus_in(self, _e=None):
        if self._showing_hint:
            self.configure(textvariable=self._var, fg=self._normal_fg)
            self._showing_hint = False

    def _focus_out(self, _e=None):
        if not self._var.get().strip():
            self._var.set("")
            self._hint_var.set(self._hint)
            self.configure(textvariable=self._hint_var, fg=DIM)
            self._showing_hint = True


class HeroHeader(tk.Canvas):
    """Шапка с градиентом, неоновыми лучами и светящимся заголовком."""

    def __init__(self, parent):
        super().__init__(parent, height=126, bg=BG, highlightthickness=0, bd=0)
        self.bind("<Configure>", lambda e: self._redraw())

    def _redraw(self):
        self.delete("all")
        w = max(360, self.winfo_width())
        h = max(90, self.winfo_height())
        for y in range(h):
            t = y / max(1, h - 1)
            self.create_line(0, y, w, y, fill=blend("#1d0b42", "#06060f", min(1.0, t * 1.12)))
        self.create_polygon(w * 0.60, 0, w * 0.71, 0, w * 0.50, h, w * 0.39, h,
                            fill=blend("#31146b", PINK, 0.24), outline="")
        self.create_polygon(w * 0.775, 0, w * 0.82, 0, w * 0.61, h, w * 0.565, h,
                            fill=blend("#10245a", CYAN, 0.26), outline="")
        self.create_line(w * 0.60, 0, w * 0.39, h, fill="#ff4ba2", width=1)
        self.create_line(w * 0.775, 0, w * 0.565, h, fill="#3ee9ff", width=1)
        self.create_text(w - 84, h / 2 + 8, text="♞", font=("Segoe UI Symbol", 74, "bold"), fill="#3c1c80")
        self.create_text(w - 26, h - 22, text="♟", font=("Segoe UI Symbol", 26, "bold"), fill="#1f4f74")
        tx, ty = 26, 46
        for dx, dy, col in ((5, 5, "#5b1650"), (4, -4, "#0e3f6b"), (2, 2, "#a3216f")):
            self.create_text(tx + dx, ty + dy, text="CHESS BOT", anchor="w",
                             font=(FONT, 35, "bold"), fill=col)
        title = self.create_text(tx, ty, text="CHESS BOT", anchor="w", font=(FONT, 35, "bold"), fill="#ffffff")
        tb = self.bbox(title) or (tx, ty - 24, tx + 250, ty + 24)
        ax, ay = tb[2] + 12, tb[3] - 2
        self.create_text(ax + 2, ay + 2, text="by btwN1", anchor="sw", font=(FONT, 13, "bold"), fill="#5b1650")
        self.create_text(ax, ay, text="by btwN1", anchor="sw", font=(FONT, 13, "bold"), fill="#ff6fb8")
        self.create_text(tx + 3, 88, text="NEON ENGINE  ·  chess.com  ·  Stockfish 19", anchor="w",
                         font=(FONT, 11), fill="#b8b5ff")
        bx0, by0, bx1, by1 = w - 132, 18, w - 58, 40
        draw_pill(self, bx0, by0, bx1, by1, "#2c1163")
        self.create_text((bx0 + bx1) / 2, (by0 + by1) / 2 - 1, text="v2.0",
                         font=(FONT, 10, "bold"), fill="#d9ccff")
        draw_gradient_bar(self, 0, h - 3, w, h, [VIOLET, PINK, CYAN, LIME])


def load_settings() -> dict:
    try:
        data = json.loads(SETTINGS_PATH.read_text(encoding="utf-8-sig"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_settings(data: dict) -> None:
    try:
        SETTINGS_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


def cdp_up() -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{CDP_PORT}/json/version", timeout=1.0) as r:
            return r.status == 200
    except Exception:
        return False


def browser_pids() -> list[str]:
    try:
        out = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq browser.exe", "/NH"],
            capture_output=True, text=True, timeout=10,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except Exception:
        return []
    pids = []
    for line in out.stdout.splitlines():
        parts = line.split()
        if len(parts) > 1 and parts[0].lower() == "browser.exe":
            pids.append(parts[1])
    return pids


def ensure_link(emit) -> bool:
    if MAIN_LINK.exists():
        return True
    if os.path.lexists(MAIN_LINK):
        # битый junction от старого профиля — убираем ссылку, не трогая данные
        subprocess.run(
            ["cmd", "/c", "rmdir", str(MAIN_LINK)],
            capture_output=True, text=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    user_data = find_user_data()
    if not user_data:
        emit("не нашёл профиль Яндекса — запусти Яндекс Браузер один раз и закрой")
        return False
    subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(MAIN_LINK), str(user_data)],
        capture_output=True, text=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    return MAIN_LINK.exists()


def ensure_browser(emit) -> bool:
    if cdp_up():
        return True
    exe = find_browser()
    if not exe:
        emit("не найден Яндекс Браузер — установи его с https://browser.yandex.ru/")
        return False
    if not ensure_link(emit):
        return False
    if browser_pids():
        emit("перезапускаю Яндекс с отладочным портом (вкладки восстановятся)…")
        subprocess.run(
            ["taskkill", "/IM", "browser.exe"], capture_output=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        for _ in range(60):
            if not browser_pids():
                break
            time.sleep(0.25)
        if browser_pids():
            subprocess.run(
                ["taskkill", "/IM", "browser.exe", "/F"], capture_output=True,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            time.sleep(0.5)
    subprocess.Popen(
        [str(exe), f"--user-data-dir={MAIN_LINK}", f"--remote-debugging-port={CDP_PORT}",
         "--restore-last-session", CHESS_URL],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP,
    )
    for _ in range(80):
        if cdp_up():
            return True
        time.sleep(0.25)
    return False


class ChessApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.q: queue.Queue = queue.Queue()
        self.stop_event: threading.Event | None = None
        self.worker: threading.Thread | None = None
        self.engine: chess_bot.Stockfish | None = None
        self.pending_start = False
        self._settings = load_settings()
        self.auto_next = bool(self._settings.get("auto_next", False))
        self._phase = 0.0
        self._status_color = AMBER

        self._build_ui()
        self._apply_settings()
        self._set_buttons(running=False)
        self._set_status("запуск…", AMBER)
        self.root.after(80, self._poll)
        self.root.after(60, self._pulse)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        threading.Thread(target=self._setup, daemon=True).start()

    # ---------- UI ----------
    def _s(self, key: str, default) -> str:
        v = self._settings.get(key, default)
        if v is None or v == "":
            return str(default)
        return str(v)

    @staticmethod
    def _paint_bar(canvas: tk.Canvas, colors: list[str]) -> None:
        canvas.delete("all")
        w = max(10, canvas.winfo_width())
        h = max(2, canvas.winfo_height())
        draw_gradient_bar(canvas, 0, 0, w, h, colors)

    def _build_ui(self) -> None:
        root = self.root
        s = self._settings
        root.title("CHESS BOT · NEON")
        root.geometry("800x850")
        root.minsize(720, 790)
        root.configure(bg=BG)

        HeroHeader(root).pack(fill="x")

        wrap = tk.Frame(root, bg=BG)
        wrap.pack(fill="both", expand=True, padx=18, pady=(12, 14))

        # ---- status card ----
        status_card = tk.Frame(wrap, bg=CARD, highlightbackground=EDGE, highlightthickness=1)
        status_card.pack(fill="x", pady=(0, 10))
        srow = tk.Frame(status_card, bg=CARD)
        srow.pack(fill="x", padx=14, pady=(10, 6))
        self.dot = tk.Canvas(srow, width=22, height=22, bg=CARD, highlightthickness=0)
        self.dot.pack(side="left")
        self.dot_halo = self.dot.create_oval(2, 2, 20, 20, fill=blend(CARD, AMBER, 0.25), outline="")
        self.dot_id = self.dot.create_oval(6, 6, 16, 16, fill=AMBER, outline="")
        self.status = tk.Label(srow, text="", bg=CARD, fg=FG, font=(FONT, 13, "bold"))
        self.status.pack(side="left", padx=(8, 0))
        self.counter = tk.Label(srow, text="СЕРИЯ ВЫКЛ", bg=CARD, fg=CYAN, font=(FONT, 11, "bold"))
        self.counter.pack(side="right")
        self.progress = NeonProgress(status_card, bg=CARD)
        self.progress.pack(fill="x", padx=14, pady=(0, 10))

        # ---- settings card ----
        set_card = tk.Frame(wrap, bg=CARD, highlightbackground=EDGE, highlightthickness=1)
        set_card.pack(fill="x", pady=(0, 10))
        topbar = tk.Canvas(set_card, height=3, bg=CARD, highlightthickness=0, bd=0)
        topbar.pack(fill="x")
        topbar.bind("<Configure>", lambda e, c=topbar: self._paint_bar(c, [VIOLET, PINK, CYAN]))
        inner = tk.Frame(set_card, bg=CARD)
        inner.pack(fill="x", padx=14, pady=(10, 10))
        tk.Label(inner, text="Н А С Т Р О Й К И", bg=CARD, fg=MUTED, font=(FONT, 9, "bold")).grid(
            row=0, column=0, columnspan=4, sticky="w", pady=(0, 6))
        self.skill_var = tk.StringVar(value=self._s("skill", "15"))
        self.weak_var = tk.StringVar(value=self._s("weak", "5"))
        self.dmin_var = tk.StringVar(value=self._s("dmin", "1.2"))
        self.dmax_var = tk.StringVar(value=self._s("dmax", "5.5"))
        fields = [
            ("SKILL 0–20", self.skill_var, 0, 20, 1, 2, ""),
            ("НЕТОЧНОСТЕЙ", self.weak_var, 0, 20, 1, 2, "%"),
            ("ЗАДЕРЖКА ОТ", self.dmin_var, 0, 30, 0.2, 2, "с"),
            ("ДО", self.dmax_var, 0, 30, 0.2, 2, "с"),
        ]
        for col, (label, var, lo, hi, step, width, suffix) in enumerate(fields):
            cell = tk.Frame(inner, bg=CARD)
            cell.grid(row=1, column=col, padx=(0 if col == 0 else 14, 0), sticky="w")
            tk.Label(cell, text=label, bg=CARD, fg=MUTED, font=(FONT, 9, "bold")).pack(anchor="w")
            row = tk.Frame(cell, bg=CARD)
            row.pack(anchor="w", pady=(4, 0))
            st = Stepper(row, var, lo, hi, step, width=width, bg=CARD)
            st.pack(side="left")
            if suffix:
                tk.Label(row, text=suffix, bg=CARD, fg=MUTED, font=(FONT, 10, "bold")).pack(side="left", padx=(4, 0))
        nrow = tk.Frame(inner, bg=CARD)
        nrow.grid(row=2, column=0, columnspan=4, sticky="ew", pady=(10, 0))
        tk.Label(nrow, text="НИК НА CHESS.COM", bg=CARD, fg=MUTED, font=(FONT, 9, "bold")).pack(side="left")
        self.user_var = tk.StringVar(value=str(s.get("username", "") or ""))
        HintEntry(
            nrow, self.user_var, "необязательно", bg=CHIP, fg=FG, insertbackground=CYAN, relief="flat",
            font=(FONT, 11), width=22, highlightthickness=1, highlightbackground=EDGE,
            highlightcolor=CYAN, selectbackground=VIOLET, selectforeground="#ffffff", bd=0,
        ).pack(side="right", ipady=3)

        # ---- series card ----
        ser_card = tk.Frame(wrap, bg=CARD, highlightbackground=EDGE, highlightthickness=1)
        ser_card.pack(fill="x", pady=(0, 12))
        sbar = tk.Canvas(ser_card, height=3, bg=CARD, highlightthickness=0, bd=0)
        sbar.pack(fill="x")
        sbar.bind("<Configure>", lambda e, c=sbar: self._paint_bar(c, [LIME, CYAN, VIOLET]))
        sinner = tk.Frame(ser_card, bg=CARD)
        sinner.pack(fill="x", padx=14, pady=10)
        left = tk.Frame(sinner, bg=CARD)
        left.pack(side="left", fill="x", expand=True)
        trow = tk.Frame(left, bg=CARD)
        trow.pack(anchor="w")
        self.toggle = ToggleSwitch(trow, value=bool(s.get("auto_next", False)), command=self._on_toggle, bg=CARD)
        self.toggle.pack(side="left")
        self.toggle_label = tk.Label(trow, text="БЕЗ ОСТАНОВКИ", bg=CARD, fg=FG, font=(FONT, 15, "bold"),
                                     cursor="hand2")
        self.toggle_label.pack(side="left", padx=(10, 0))
        self.toggle_label.bind("<Button-1>", lambda e: self.toggle._toggle())
        self.series_hint = tk.Label(left, text="", bg=CARD, fg=MUTED, font=(FONT, 9), anchor="w", justify="left")
        self.series_hint.pack(anchor="w", pady=(4, 0))
        right = tk.Frame(sinner, bg=CARD)
        right.pack(side="right")
        tk.Label(right, text="ПАРТИЙ", bg=CARD, fg=MUTED, font=(FONT, 9, "bold")).pack(anchor="e")
        grow = tk.Frame(right, bg=CARD)
        grow.pack(anchor="e", pady=(4, 0))
        self.games_var = tk.StringVar(value=self._s("games", "10"))
        self.games_step = Stepper(grow, self.games_var, 0, 99, 1, width=2, bg=CARD)
        self.games_step.pack(side="left")
        tk.Label(grow, text="0 = ∞", bg=CARD, fg=DIM, font=(FONT, 9, "bold")).pack(side="left", padx=(6, 0))

        # ---- big buttons ----
        btns = tk.Frame(wrap, bg=BG)
        btns.pack(fill="x", pady=(0, 12))
        self.btn_start = PillButton(btns, "СТАРТ", kind="start", command=self.start, height=64)
        self.btn_start.pack(side="left", fill="x", expand=True)
        self.btn_stop = PillButton(btns, "СТОП", kind="stop", command=self.stop, height=64, width=210)
        self.btn_stop.pack(side="right", fill="y", padx=(12, 0))

        # ---- log console ----
        log_card = tk.Frame(wrap, bg=CARD, highlightbackground=EDGE, highlightthickness=1)
        log_card.pack(fill="both", expand=True)
        lhead = tk.Frame(log_card, bg=CARD)
        lhead.pack(fill="x", padx=12, pady=(8, 4))
        tk.Label(lhead, text="Л О Г", bg=CARD, fg=MUTED, font=(FONT, 9, "bold")).pack(side="left")
        tk.Label(lhead, text="live", bg=CARD, fg=CYAN, font=(FONT, 9, "bold")).pack(side="right")
        lbody = tk.Frame(log_card, bg=CARD)
        lbody.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        self.log_box = tk.Text(
            lbody, bg="#070712", fg="#d9daf5", insertbackground=FG, relief="flat", bd=0,
            font=(FONT_MONO, 10), wrap="word", state="disabled", padx=10, pady=8,
            highlightthickness=0, selectbackground=VIOLET, selectforeground="#ffffff",
        )
        self.log_box.tag_configure("time", foreground="#55558a")
        self.log_box.tag_configure("txt", foreground="#d9daf5")
        self.log_box.tag_configure("move", foreground="#67e8f9")
        self.log_box.tag_configure("series", foreground=LIME)
        self.log_box.tag_configure("review", foreground="#c79bff")
        self.log_box.tag_configure("err", foreground="#ff6b9d")
        self.log_box.pack(side="left", fill="both", expand=True)

    def _log(self, msg: str) -> None:
        low = msg.lower()
        if any(w in low for w in ("ошибка", "сбой", "не смог", "упал", "не удалось", "не нашёл", "не найден",
                                  "не отвечает", "не поднял", "сдаюсь")):
            tag = "err"
        elif "серия" in low:
            tag = "series"
        elif "разбор" in low:
            tag = "review"
        elif msg.startswith("ход ") or low.startswith("режим без остановки"):
            tag = "move"
        else:
            tag = "txt"
        self.log_box.configure(state="normal")
        self.log_box.insert("end", time.strftime("%H:%M:%S") + "  ", ("time",))
        self.log_box.insert("end", msg + "\n", (tag,))
        self.log_box.see("end")
        self.log_box.configure(state="disabled")

    def _set_status(self, text: str, color: str) -> None:
        self.status.configure(text=text)
        self._status_color = color
        try:
            self.dot.itemconfigure(self.dot_halo, fill=blend(CARD, color, 0.22))
            self.dot.itemconfigure(self.dot_id, fill=color)
        except tk.TclError:
            pass

    def _pulse(self) -> None:
        self._phase = (self._phase + 0.16) % (2 * math.pi)
        k = 0.55 + 0.45 * math.sin(self._phase)
        try:
            self.dot.itemconfigure(self.dot_id, fill=blend(CARD, self._status_color, k))
        except tk.TclError:
            pass
        self.root.after(60, self._pulse)

    def _set_counter(self, done: int, limit: int | None) -> None:
        if limit is None:
            self.counter.configure(text="СЕРИЯ ВЫКЛ", fg=MUTED)
        elif limit == 0:
            self.counter.configure(text=f"СЕРИЯ {done} / ∞", fg=CYAN)
        else:
            self.counter.configure(text=f"СЕРИЯ {done} / {limit}", fg=CYAN)

    def _set_buttons(self, running: bool) -> None:
        self.btn_start.set_enabled(not running)
        self.btn_stop.set_enabled(running)

    def _emit(self, msg: str) -> None:
        self.q.put(("log", msg))

    def _on_event(self, kind: str, data: dict) -> None:
        self.q.put((kind, data))

    def _on_toggle(self, value: bool) -> None:
        self.auto_next = bool(value)
        self._apply_settings()
        self._save_all()

    def _apply_settings(self) -> None:
        self.games_step.set_enabled(self.auto_next)
        if self.auto_next:
            self.series_hint.configure(text="сам стартует следующую партию и остановится после N  (0 = без остановки)")
        else:
            self.series_hint.configure(text="одна партия: после конца бот ждёт, пока сам начнёшь следующую")
        self._set_counter(0, self._games_limit_raw() if self.auto_next else None)

    def _games_limit_raw(self) -> int:
        try:
            return max(0, int(float(self.games_var.get().replace(",", "."))))
        except ValueError:
            return 0

    def _save_all(self) -> None:
        save_settings({
            "username": self.user_var.get().strip(),
            "skill": self.skill_var.get().strip(),
            "weak": self.weak_var.get().strip(),
            "dmin": self.dmin_var.get().strip(),
            "dmax": self.dmax_var.get().strip(),
            "auto_next": bool(self.auto_next),
            "games": self.games_var.get().strip(),
        })

    # ---------- backend ----------
    def _setup(self) -> None:
        if not STOCKFISH.exists():
            self._emit("не найден stockfish.exe — запусти start_chess_bot.bat или setup.bat, он скачает движок")
            self.q.put(("status", ("нет движка", RED)))
            return
        self._emit("запуск Stockfish…")
        try:
            self.engine = chess_bot.Stockfish(str(STOCKFISH), skill=15)
            self._emit("Stockfish готов")
        except Exception as e:
            self._emit(f"ошибка Stockfish: {type(e).__name__}: {e}")
            self.q.put(("status", ("нет движка", RED)))
            return
        self._emit("проверяю Яндекс Браузер…")
        if ensure_browser(self._emit):
            self._emit(f"Яндекс подключён (CDP :{CDP_PORT}) — можно жать СТАРТ")
            self.q.put(("status", ("готов · жми СТАРТ", GREEN)))
        else:
            self._emit("Яндекс не поднялся — нажми СТАРТ, попробую ещё раз")
            self.q.put(("status", ("нет браузера", RED)))

    def _run_bot(self, cfg: Namespace, stop: threading.Event) -> None:
        """Супервизор: сам переживает падения движка/связи и переподключается, пока не нажат СТОП."""
        attempt = 0
        while not stop.is_set():
            try:
                if not cdp_up():
                    self._emit("Яндекс не отвечает — поднимаю…")
                    if not ensure_browser(self._emit):
                        raise RuntimeError("не удалось поднять Яндекс")
                reason = asyncio.run(chess_bot.play(cfg, self.engine, stop=stop, emit=self._emit))
                if reason == "series_done":
                    self.q.put(("done", "серия завершена"))
                    return
                if reason == "stopped" or stop.is_set():
                    self.q.put(("done", "остановлен"))
                    return
                # вкладка закрыта / доска пропала: переподключаемся сами, без STOP+START
                attempt = 0
                self._emit("переподключаюсь к вкладке с шахматами…")
                self.q.put(("status", ("переподключение…", AMBER)))
                if stop.wait(1.5):
                    break
            except Exception as e:
                if stop.is_set():
                    self.q.put(("done", "остановлен"))
                    return
                attempt += 1
                self._emit(f"сбой подключения: {type(e).__name__}: {e} — переподключаюсь…")
                self.q.put(("status", ("переподключение…", AMBER)))
                try:
                    if self.engine is not None and not self.engine.alive():
                        self.engine.restart()
                except Exception:
                    pass
                if stop.wait(min(6.0, 1.5 * attempt)):
                    break
        self.q.put(("done", "остановлен"))

    def start(self) -> None:
        if self.worker and self.worker.is_alive():
            self.pending_start = True
            if self.stop_event:
                self.stop_event.set()
            self._log("перезапуск…")
            return
        if self.engine is None:
            self._log("движок ещё не готов, секунду…")
            return
        try:
            skill = int(float(self.skill_var.get().replace(",", ".")))
            weak_pct = float(self.weak_var.get().replace(",", "."))
            dmin = float(self.dmin_var.get().replace(",", "."))
            dmax = float(self.dmax_var.get().replace(",", "."))
            games = int(float(self.games_var.get().replace(",", ".")))
        except ValueError:
            self._log("ошибка: проверь числа в настройках")
            self._set_status("проверь настройки", RED)
            return
        cfg = Namespace(
            cdp=f"http://127.0.0.1:{CDP_PORT}",
            profile="",
            url=CHESS_URL,
            skill=max(0, min(20, skill)),
            movetime=300,
            weak=max(0.0, min(1.0, weak_pct / 100.0)),
            max_loss=40,
            min_delay=max(0.0, min(30.0, dmin)),
            max_delay=max(0.0, min(30.0, dmax)),
            username=self.user_var.get().strip(),
            auto_next=bool(self.auto_next),
            games_limit=max(0, min(999, games)) if self.auto_next else 0,
            on_event=self._on_event,
        )
        if cfg.max_delay < cfg.min_delay:
            cfg.min_delay, cfg.max_delay = cfg.max_delay, cfg.min_delay
        try:
            self.engine.set_skill(cfg.skill)
        except Exception as e:
            self._log(f"ошибка движка: {e}")
            return
        self._save_all()
        self.stop_event = threading.Event()
        self._set_status("подключение…", AMBER)
        self._set_buttons(running=True)
        if cfg.auto_next:
            self._set_counter(0, cfg.games_limit)
            self.progress.set(0, cfg.games_limit)
        else:
            self._set_counter(0, None)
            self.progress.idle()
        self.worker = threading.Thread(target=self._run_bot, args=(cfg, self.stop_event), daemon=True)
        self.worker.start()

    def stop(self) -> None:
        self.pending_start = False
        if self.stop_event:
            self.stop_event.set()
        if self.worker and self.worker.is_alive():
            self._set_status("останавливаю…", AMBER)
        else:
            self._set_status("остановлен", MUTED)

    # ---------- event pump ----------
    def _poll(self) -> None:
        while True:
            try:
                kind, payload = self.q.get_nowait()
            except queue.Empty:
                break
            if kind == "log":
                self._log(payload)
                low = payload.lower()
                alive = bool(self.worker and self.worker.is_alive())
                if "подключено к браузеру" in low:
                    if self.auto_next:
                        self._set_status("на связи · серия запущена", CYAN)
                    else:
                        self._set_status("на связи · жду твой ход", GREEN)
                elif payload.startswith("ход "):
                    self._set_status(f"играет · {payload}", GREEN)
                elif "stockfish готов" in low or "подключён (cdp" in low:
                    if not alive:
                        self._set_status("готов · жми СТАРТ", GREEN)
                elif low.startswith("разбор: итог"):
                    self._set_status("разбор готов", GREEN)
                elif low.startswith("разбор:"):
                    self._set_status("разбор партии…", AMBER)
                elif "серия завершена" in low:
                    self._set_status(payload, LIME)
                elif low.startswith("серия:"):
                    self._set_status(payload[:56], CYAN)
                elif "переподключ" in low:
                    self._set_status("переподключение…", AMBER)
                elif low.startswith("сбой") or low.startswith("ошибка") or "не смог" in low:
                    self._set_status(payload[:56], RED)
                elif low.startswith("остановлен"):
                    self._set_status("остановлен", MUTED)
                elif "жду следующую партию" in low or "уже висит оконченная" in low:
                    self._set_status("ждёт следующую партию", AMBER)
            elif kind == "status":
                text, color = payload
                if not (self.worker and self.worker.is_alive()):
                    self._set_status(text, color)
            elif kind == "series":
                done = int(payload.get("done", 0))
                lim = int(payload.get("limit", 0))
                self._set_counter(done, lim)
                self.progress.set(done, lim)
            elif kind == "series_done":
                done = int(payload.get("done", 0))
                lim = int(payload.get("limit", 0))
                self._set_counter(done, lim)
                self.progress.set(done, lim)
                if lim:
                    self._set_status(f"серия завершена · {done} из {lim}", LIME)
                else:
                    self._set_status(f"серия завершена · {done}", LIME)
            elif kind == "done":
                if payload == "остановлен":
                    self._set_status("остановлен", MUTED)
                    self.progress.idle()
                elif payload == "серия завершена":
                    pass  # статус уже выставлен событием series_done / логом
                else:
                    self._set_status("ошибка", RED)
                self._set_buttons(running=False)
                if self.pending_start:
                    self.pending_start = False
                    self.start()
        self.root.after(80, self._poll)

    def _on_close(self) -> None:
        self.pending_start = False
        if self.stop_event:
            self.stop_event.set()
        if self.engine:
            try:
                if self.engine.proc is not None:
                    self.engine.proc.kill()
            except Exception:
                pass
        self.root.destroy()


def _dark_titlebar(root: tk.Tk) -> None:
    """Win10/11: тёмный системный заголовок окна в цвет панели (DWM)."""
    try:
        root.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
        one = ctypes.c_int(1)
        for attr in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE (новые/старые сборки)
            if ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(one), ctypes.sizeof(one)) == 0:
                break
        r, g, b = _hex_to_rgb("#0c0c1e")
        caption = ctypes.c_int((b << 16) | (g << 8) | r)
        text_col = ctypes.c_int((255 << 16) | (255 << 8) | 255)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(caption), ctypes.sizeof(caption))
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 36, ctypes.byref(text_col), ctypes.sizeof(text_col))
    except Exception:
        pass


def main() -> None:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    root = tk.Tk()
    ChessApp(root)
    _dark_titlebar(root)
    root.mainloop()


if __name__ == "__main__":
    main()
