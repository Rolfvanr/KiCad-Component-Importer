"""Flat light/dark styling for Tk/ttk, plus small generated images (status dots, app icon)."""
from __future__ import annotations

import sys
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk

LIGHT = {
    "bg": "#f4f5f7", "card": "#ffffff", "border": "#e2e4e9", "text": "#16181d", "muted": "#6b7280",
    "accent": "#2f6fed", "accent_hover": "#255fd6", "accent_press": "#1f50b8", "accent_fg": "#ffffff",
    "select": "#e6eefe", "hover": "#f5f7fa", "button": "#ffffff", "button_border": "#cfd4dc", "button_hover": "#f0f2f5",
    "button_press": "#e6e9ee", "log_bg": "#fafbfc", "disabled": "#a3a8b3",
    "success": "#16a34a", "warning": "#d97706", "error": "#dc2626",
}
DARK = {
    "bg": "#1c1d21", "card": "#26282d", "border": "#363940", "text": "#e8e9ec", "muted": "#9399a3",
    "accent": "#4d8bff", "accent_hover": "#679cff", "accent_press": "#3d77e6", "accent_fg": "#ffffff",
    "select": "#2d3a52", "hover": "#2c2e34", "button": "#30333a", "button_border": "#30333a", "button_hover": "#393c44",
    "button_press": "#2a2d33", "log_bg": "#212327", "disabled": "#5f646d",
    "success": "#4ade80", "warning": "#fbbf24", "error": "#f87171",
}
THEME_MODES = ("system", "light", "dark")


def system_prefers_dark() -> bool:
    if sys.platform != "win32":
        return False
    try:
        import winreg
        key = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
            return winreg.QueryValueEx(k, "AppsUseLightTheme")[0] == 0
    except OSError:
        return False


def set_dark_titlebar(window: tk.Misc, dark: bool) -> None:
    """Windows 10/11: match the native title bar to the theme."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        window.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(window.winfo_id())
        value = ctypes.c_int(1 if dark else 0)
        for attribute in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE (new, old builds)
            if ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attribute, ctypes.byref(value), 4) == 0:
                break
    except (AttributeError, OSError):
        pass


def _rgb(color: str) -> tuple[int, int, int]:
    return int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16)


def _blend(fg: str, bg: str, amount: float) -> str:
    f, b = _rgb(fg), _rgb(bg)
    return "#%02x%02x%02x" % tuple(round(b[i] + (f[i] - b[i]) * amount) for i in range(3))


def draw_dot(image: tk.PhotoImage, size: int, color: str, bg: str, ring: bool = False) -> None:
    """Anti-aliased filled circle (or ring) drawn into an existing PhotoImage."""
    ss = 4
    center, outer = size / 2, size / 2 - 0.5
    inner = outer - max(1.5, size / 6) if ring else -1
    rows = []
    for y in range(size):
        row = []
        for x in range(size):
            hits = 0
            for sy in range(ss):
                for sx in range(ss):
                    d2 = (x + (sx + 0.5) / ss - center) ** 2 + (y + (sy + 0.5) / ss - center) ** 2
                    hits += inner * inner < d2 <= outer * outer if inner > 0 else d2 <= outer * outer
            row.append(_blend(color, bg, hits / (ss * ss)))
        rows.append("{" + " ".join(row) + "}")
    image.put(" ".join(rows))


def _segment_distance(px, py, ax, ay, bx, by):
    dx, dy = bx - ax, by - ay
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    return ((px - ax - t * dx) ** 2 + (py - ay - t * dy) ** 2) ** 0.5


def draw_checkbox(image: tk.PhotoImage, size: int, bg: str, fill: str, border: str,
                  mark: str | None) -> None:
    """Anti-aliased rounded checkbox, optionally with a check mark."""
    ss = 4
    radius, stroke = size * 0.24, max(1.0, size / 14)
    pts = [(0.26 * size, 0.52 * size), (0.43 * size, 0.69 * size), (0.75 * size, 0.33 * size)]
    half_mark = size * 0.065

    def inside(x, y, inset):
        r = max(radius - inset, 0.5)
        lo, hi = inset + r, size - inset - r
        cx, cy = min(max(x, lo), hi), min(max(y, lo), hi)
        return (x - cx) ** 2 + (y - cy) ** 2 <= r * r

    rows = []
    for y in range(size):
        row = []
        for x in range(size):
            acc = [0, 0, 0]
            for sy in range(ss):
                for sx in range(ss):
                    fx, fy = x + (sx + 0.5) / ss, y + (sy + 0.5) / ss
                    if not inside(fx, fy, 0.5):
                        c = bg
                    elif not inside(fx, fy, 0.5 + stroke):
                        c = border
                    elif mark and min(_segment_distance(fx, fy, *pts[0], *pts[1]),
                                      _segment_distance(fx, fy, *pts[1], *pts[2])) <= half_mark:
                        c = mark
                    else:
                        c = fill
                    r, g, b = _rgb(c)
                    acc[0] += r
                    acc[1] += g
                    acc[2] += b
            n = ss * ss
            row.append("#%02x%02x%02x" % (round(acc[0] / n), round(acc[1] / n), round(acc[2] / n)))
        rows.append("{" + " ".join(row) + "}")
    image.put(" ".join(rows))


def draw_switch(image: tk.PhotoImage, height: int, bg: str, track: str, knob: str, on: bool) -> None:
    """Anti-aliased pill-shaped toggle switch (width = 2 x height)."""
    ss = 4
    width = height * 2
    r = height / 2
    knob_r = r - max(2.0, height * 0.14)
    knob_cx = width - r if on else r
    rows = []
    for y in range(height):
        row = []
        for x in range(width):
            acc = [0, 0, 0]
            for sy in range(ss):
                for sx in range(ss):
                    fx, fy = x + (sx + 0.5) / ss, y + (sy + 0.5) / ss
                    cx = min(max(fx, r), width - r)
                    if (fx - knob_cx) ** 2 + (fy - r) ** 2 <= knob_r ** 2:
                        c = knob
                    elif (fx - cx) ** 2 + (fy - r) ** 2 <= (r - 0.25) ** 2:
                        c = track
                    else:
                        c = bg
                    rr, gg, bb = _rgb(c)
                    acc[0] += rr
                    acc[1] += gg
                    acc[2] += bb
            n = ss * ss
            row.append("#%02x%02x%02x" % (round(acc[0] / n), round(acc[1] / n), round(acc[2] / n)))
        rows.append("{" + " ".join(row) + "}")
    image.put(" ".join(rows))


def make_icon(root: tk.Misc, accent: str, size: int = 64) -> tk.PhotoImage:
    """App icon: an IC package on a rounded accent square."""
    img = tk.PhotoImage(master=root, width=size, height=size)
    s = size / 64
    radius = 14 * s

    def in_rounded(x, y, x0, y0, x1, y1, r):
        cx, cy = min(max(x, x0 + r), x1 - r), min(max(y, y0 + r), y1 - r)
        return (x - cx) ** 2 + (y - cy) ** 2 <= r * r

    pins = [(x0 * s, y * s, x1 * s, (y + 5) * s) for y in (21, 30, 39) for x0, x1 in ((12, 20), (44, 52))]
    for y in range(size):
        for x in range(size):
            px, py = x + 0.5, y + 0.5
            if not in_rounded(px, py, 0, 0, size, size, radius):
                img.transparency_set(x, y, True)
                continue
            color = accent
            if in_rounded(px, py, 20 * s, 14 * s, 44 * s, 50 * s, 3 * s) or \
                    any(a <= px <= c and b <= py <= d for a, b, c, d in pins):
                color = "#ffffff"
            if (px - 26 * s) ** 2 + (py - 20 * s) ** 2 <= (2.2 * s) ** 2:
                color = accent  # pin-1 marker
            img.put(color, (x, y))
    return img


class Theme:
    def __init__(self, root: tk.Tk, mode: str, scale: float):
        self.root = root
        self.scale = scale
        self.style = ttk.Style(root)
        self.style.theme_use("clam")
        self._registered: list[tuple[tk.Widget, str]] = []
        self._init_fonts()
        self.apply(mode)

    # ---------------------------------------------------------------- fonts

    def _family(self, *names: str) -> str:
        available = set(tkfont.families(self.root))
        return next((n for n in names if n in available), tkfont.nametofont("TkDefaultFont").actual("family"))

    def _init_fonts(self):
        ui = self._family("Segoe UI Variable Text", "Segoe UI", "SF Pro Text", "Helvetica Neue",
                          "Cantarell", "DejaVu Sans")
        display = self._family("Segoe UI Variable Display", "Segoe UI", ui)
        mono = self._family("Cascadia Mono", "Consolas", "Menlo", "DejaVu Sans Mono")
        for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont", "TkCaptionFont"):
            tkfont.nametofont(name).configure(family=ui, size=10)
        r = self.root
        self.font_title = tkfont.Font(r, family=display, size=18, weight="bold")
        self.font_bold = tkfont.Font(r, family=ui, size=10, weight="bold")
        self.font_section = tkfont.Font(r, family=ui, size=11, weight="bold")
        self.font_small = tkfont.Font(r, family=ui, size=9)
        self.font_caption = tkfont.Font(r, family=ui, size=8, weight="bold")
        self.font_heading = tkfont.Font(r, family=ui, size=9, weight="bold")
        self.font_mono = tkfont.Font(r, family=mono, size=9)
        self.font_empty = tkfont.Font(r, family=display, size=13, weight="bold")

    # ---------------------------------------------------------------- helpers

    @property
    def dark(self) -> bool:
        return self.p is DARK

    def px(self, value: float) -> int:
        return int(round(value * self.scale))

    def card(self, parent: tk.Misc, **kw) -> tk.Frame:
        """A white (or dark grey) panel with a 1px border."""
        frame = tk.Frame(parent, highlightthickness=1, borderwidth=0, **kw)
        self.register(frame, "card")
        return frame

    def register(self, widget: tk.Widget, kind: str) -> None:
        self._registered.append((widget, kind))
        self._color_widget(widget, kind)

    def _color_widget(self, widget: tk.Widget, kind: str) -> None:
        p = self.p
        if kind == "card":
            widget.configure(bg=p["card"], highlightbackground=p["border"], highlightcolor=p["border"])
        elif kind == "text":
            widget.configure(bg=p["log_bg"], fg=p["text"], insertbackground=p["text"],
                             selectbackground=p["select"], selectforeground=p["text"])
        elif kind == "toplevel":
            widget.configure(bg=p["bg"])

    # ---------------------------------------------------------------- styles

    def apply(self, mode: str) -> None:
        self.mode = mode
        dark = mode == "dark" or (mode == "system" and system_prefers_dark())
        p = self.p = DARK if dark else LIGHT
        st, px = self.style, self.px

        self.root.configure(bg=p["bg"])
        st.configure(".", background=p["bg"], foreground=p["text"], bordercolor=p["border"],
                     lightcolor=p["bg"], darkcolor=p["bg"], troughcolor=p["border"],
                     focuscolor=p["accent"], selectbackground=p["select"], selectforeground=p["text"],
                     insertcolor=p["text"], font="TkDefaultFont")

        # frames and labels
        st.configure("TFrame", background=p["bg"])
        st.configure("Card.TFrame", background=p["card"])
        st.configure("TLabel", background=p["bg"], foreground=p["text"])
        st.configure("Muted.TLabel", foreground=p["muted"])
        st.configure("Title.TLabel", font=self.font_title)
        st.configure("Section.TLabel", font=self.font_section)
        st.configure("Hint.TLabel", foreground=p["muted"], font=self.font_small)
        for kind in ("success", "warning", "error"):
            st.configure(f"{kind.title()}.TLabel", foreground=p[kind], font=self.font_bold)
        st.configure("Card.TLabel", background=p["card"])
        st.configure("CardBold.TLabel", background=p["card"], font=self.font_bold)
        st.configure("CardMuted.TLabel", background=p["card"], foreground=p["muted"], font=self.font_small)
        st.configure("Caption.TLabel", background=p["card"], foreground=p["muted"], font=self.font_caption)
        st.configure("EmptyTitle.TLabel", background=p["card"], font=self.font_empty)
        st.configure("Empty.TLabel", background=p["card"], foreground=p["muted"])

        # buttons: secondary (default), accent, ghost
        st.configure("TButton", background=p["button"], foreground=p["text"], bordercolor=p["button_border"],
                     lightcolor=p["button"], darkcolor=p["button"], focuscolor=p["button"],
                     relief="solid", borderwidth=1, padding=(px(14), px(6)), anchor="center")
        st.map("TButton",
               background=[("disabled", p["button"]), ("pressed", p["button_press"]),
                           ("active", p["button_hover"])],
               lightcolor=[("pressed", p["button_press"]), ("active", p["button_hover"])],
               darkcolor=[("pressed", p["button_press"]), ("active", p["button_hover"])],
               foreground=[("disabled", p["disabled"])],
               focuscolor=[("active", p["button_hover"])])
        st.configure("Accent.TButton", background=p["accent"], foreground=p["accent_fg"],
                     bordercolor=p["accent"], lightcolor=p["accent"], darkcolor=p["accent"],
                     focuscolor=p["accent"], font=self.font_bold)
        st.map("Accent.TButton",
               background=[("disabled", p["border"]), ("pressed", p["accent_press"]),
                           ("active", p["accent_hover"])],
               bordercolor=[("disabled", p["border"]), ("pressed", p["accent_press"]),
                            ("active", p["accent_hover"])],
               lightcolor=[("disabled", p["border"]), ("pressed", p["accent_press"]),
                           ("active", p["accent_hover"])],
               darkcolor=[("disabled", p["border"]), ("pressed", p["accent_press"]),
                          ("active", p["accent_hover"])],
               foreground=[("disabled", p["disabled"])],
               focuscolor=[("pressed", p["accent_press"]), ("active", p["accent_hover"])])
        st.configure("Big.Accent.TButton", padding=(px(22), px(9)))
        st.configure("Ghost.TButton", background=p["bg"], foreground=p["muted"], bordercolor=p["bg"],
                     lightcolor=p["bg"], darkcolor=p["bg"], focuscolor=p["bg"], padding=(px(10), px(6)))
        st.map("Ghost.TButton",
               background=[("pressed", p["button_press"]), ("active", p["button_hover"])],
               bordercolor=[("pressed", p["button_press"]), ("active", p["button_hover"])],
               lightcolor=[("pressed", p["button_press"]), ("active", p["button_hover"])],
               darkcolor=[("pressed", p["button_press"]), ("active", p["button_hover"])],
               foreground=[("disabled", p["disabled"]), ("active", p["text"])],
               focuscolor=[("pressed", p["button_press"]), ("active", p["button_hover"])])

        # checkbox: drawn images instead of clam's small indicator
        box = px(18)
        if not hasattr(self, "_check_imgs"):
            self._check_imgs = {k: tk.PhotoImage(master=self.root, width=box, height=box)
                                for k in ("off", "off_hover", "on", "on_hover")}
            i = self._check_imgs
            st.element_create("Modern.Checkbutton.indicator", "image", i["off"],
                              ("selected", "active", i["on_hover"]), ("selected", i["on"]),
                              ("active", i["off_hover"]), width=box + px(10), sticky="w")
        i = self._check_imgs
        draw_checkbox(i["off"], box, p["bg"], p["card"], p["muted"], None)
        draw_checkbox(i["off_hover"], box, p["bg"], p["hover"], p["text"], None)
        draw_checkbox(i["on"], box, p["bg"], p["accent"], p["accent"], p["accent_fg"])
        draw_checkbox(i["on_hover"], box, p["bg"], p["accent_hover"], p["accent_hover"], p["accent_fg"])
        st.layout("TCheckbutton", [("Checkbutton.padding", {"sticky": "nswe", "children": [
            ("Modern.Checkbutton.indicator", {"side": "left", "sticky": ""}),
            ("Checkbutton.label", {"side": "left", "sticky": "nswe"})]})])
        st.configure("TCheckbutton", background=p["bg"], foreground=p["text"], padding=px(2))
        st.map("TCheckbutton", background=[("active", p["bg"])])

        # toggle switch (a Checkbutton with pill images), used on cards
        sh = px(20)
        if not hasattr(self, "_switch_imgs"):
            self._switch_imgs = {k: tk.PhotoImage(master=self.root, width=sh * 2, height=sh)
                                 for k in ("off", "off_hover", "on", "on_hover")}
            i = self._switch_imgs
            st.element_create("Switch.indicator", "image", i["off"],
                              ("selected", "active", i["on_hover"]), ("selected", i["on"]),
                              ("active", i["off_hover"]), width=sh * 2 + px(12), sticky="w")
        i = self._switch_imgs
        knob_off = "#ffffff" if not self.dark else p["text"]
        off_track, off_hover = ("#4a4e57", "#5f646d") if self.dark else ("#c9ced7", "#b5bbc6")
        draw_switch(i["off"], sh, p["card"], off_track, knob_off, False)
        draw_switch(i["off_hover"], sh, p["card"], off_hover, knob_off, False)
        draw_switch(i["on"], sh, p["card"], p["accent"], "#ffffff", True)
        draw_switch(i["on_hover"], sh, p["card"], p["accent_hover"], "#ffffff", True)
        st.layout("Switch.TCheckbutton", [("Checkbutton.padding", {"sticky": "nswe", "children": [
            ("Switch.indicator", {"side": "left", "sticky": ""}),
            ("Checkbutton.label", {"side": "left", "sticky": "nswe"})]})])
        st.configure("Switch.TCheckbutton", background=p["card"], foreground=p["text"],
                     font=self.font_bold, padding=px(2))
        st.map("Switch.TCheckbutton", background=[("active", p["card"])])

        # entry / combobox
        field = dict(fieldbackground=p["card"], foreground=p["text"], bordercolor=p["border"],
                     lightcolor=p["card"], darkcolor=p["card"], insertcolor=p["text"],
                     selectbackground=p["select"], selectforeground=p["text"], padding=px(6))
        st.configure("TEntry", **field)
        st.map("TEntry", bordercolor=[("focus", p["accent"])], lightcolor=[("focus", p["accent"])])
        st.configure("TCombobox", background=p["card"], arrowcolor=p["muted"], arrowsize=px(14), **field)
        st.map("TCombobox", fieldbackground=[("readonly", p["card"])],
               background=[("active", p["card"])], arrowcolor=[("active", p["text"])],
               bordercolor=[("focus", p["accent"])],
               selectbackground=[("readonly", p["card"])], selectforeground=[("readonly", p["text"])])
        self.root.option_add("*TCombobox*Listbox.background", p["card"])
        self.root.option_add("*TCombobox*Listbox.foreground", p["text"])
        self.root.option_add("*TCombobox*Listbox.selectBackground", p["select"])
        self.root.option_add("*TCombobox*Listbox.selectForeground", p["text"])
        self.root.option_add("*TCombobox*Listbox.borderWidth", 0)

        # list
        line = tkfont.nametofont("TkDefaultFont").metrics("linespace")
        st.layout("Treeview", [("Treeview.treearea", {"sticky": "nswe"})])
        st.layout("Treeview.Item", [("Treeitem.padding", {"sticky": "nswe", "children": [
            ("Treeitem.image", {"side": "left", "sticky": ""}),
            ("Treeitem.text", {"side": "left", "sticky": ""})]})])
        st.configure("Treeview", background=p["card"], fieldbackground=p["card"], foreground=p["text"],
                     bordercolor=p["card"], lightcolor=p["card"], darkcolor=p["card"], borderwidth=0,
                     rowheight=int(line * 2.1), indent=0)
        st.configure("Treeview.Item", padding=(px(10), 0, 0, 0))
        st.map("Treeview", background=[("selected", p["select"])], foreground=[("selected", p["text"])])
        st.configure("Treeview.Heading", background=p["card"], foreground=p["muted"], relief="flat",
                     bordercolor=p["card"], lightcolor=p["card"], darkcolor=p["card"],
                     font=self.font_heading, padding=(0, px(8)))
        st.map("Treeview.Heading", background=[("active", p["card"])])

        # thin scrollbar without arrows
        for orient in ("Vertical", "Horizontal"):
            st.layout(f"Thin.{orient}.TScrollbar", [(f"{orient}.Scrollbar.trough", {
                "sticky": "ns" if orient == "Vertical" else "ew",
                "children": [(f"{orient}.Scrollbar.thumb", {"expand": "1", "sticky": "nswe"})]})])
            st.configure(f"Thin.{orient}.TScrollbar", troughcolor=p["card"], background=p["border"],
                         bordercolor=p["card"], lightcolor=p["border"], darkcolor=p["border"],
                         arrowsize=px(8), gripcount=0)
            st.map(f"Thin.{orient}.TScrollbar", background=[("active", p["muted"])],
                   lightcolor=[("active", p["muted"])], darkcolor=[("active", p["muted"])])

        st.configure("Accent.Horizontal.TProgressbar", background=p["accent"], troughcolor=p["border"],
                     bordercolor=p["border"], lightcolor=p["accent"], darkcolor=p["accent"],
                     thickness=px(6))

        for widget, kind in list(self._registered):
            try:
                self._color_widget(widget, kind)
            except tk.TclError:  # widget was destroyed
                self._registered.remove((widget, kind))
