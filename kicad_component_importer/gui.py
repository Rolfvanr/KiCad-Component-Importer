"""Tkinter window for picking downloads and importing them."""
from __future__ import annotations

import queue
import sys
import threading
import tkinter as tk
import zipfile
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from .importer import Importer, Package, PackageError, open_folder, scan_package, valid_library_name
from .kicad_env import find_config_dir, find_kicad_cli
from .settings import Settings
from .theme import THEME_MODES, Theme, draw_dot, make_icon, set_dark_titlebar
from .watcher import FolderWatcher

# status key -> (palette colour of the dot, hollow ring?)
STATUS_DOTS = {"ready": ("muted", True), "busy": ("accent", False), "done": ("success", False),
               "warn": ("warning", False), "error": ("error", False)}


def _short(items: list[str], limit: int = 2) -> str:
    if not items:
        return "—"
    text = ", ".join(items[:limit])
    return text + (f"  +{len(items) - limit}" if len(items) > limit else "")


def _ellipsize(text: str, limit: int) -> str:
    return text if len(text) <= limit else "…" + text[-(limit - 1):]


class SettingsDialog(tk.Toplevel):
    def __init__(self, app: "App"):
        super().__init__(app)
        self.app = app
        self.theme = app.theme
        self.settings = app.settings
        self.saved = False
        self.title("Settings")
        self.transient(app)
        self.resizable(True, False)
        self.theme.register(self, "toplevel")
        px = self.theme.px

        self.vars = {
            "library_name": tk.StringVar(value=self.settings.library_name),
            "library_dir": tk.StringVar(value=self.settings.library_dir),
            "kicad_config_dir": tk.StringVar(value=self.settings.kicad_config_dir),
            "kicad_cli": tk.StringVar(value=self.settings.kicad_cli),
            "theme": tk.StringVar(value=self.settings.theme.title()),
        }

        f = ttk.Frame(self, padding=(px(24), px(18), px(24), px(20)))
        f.pack(fill="both", expand=True)
        f.columnconfigure(1, weight=1)
        self.row = 0

        self._section(f, "Library", first=True)
        self._field(f, "Name", "library_name",
                    hint="Shown in KiCad as  <name>:<part>,  e.g. ImportedParts:2N7002P")
        self._field(f, "Folder", "library_dir", browse=self._browse_lib_dir,
                    hint="Holds <name>.kicad_sym, <name>.pretty and <name>.3dshapes")
        ttk.Button(f, text="Use an existing library…", command=self._pick_existing).grid(
            row=self.row, column=1, sticky="w", padx=(px(12), 0), pady=(px(2), 0))
        self.row += 1

        self._section(f, "KiCad")
        self._field(f, "Config folder", "kicad_config_dir", browse=self._browse_cfg,
                    hint=f"Empty = detect automatically  ·  {find_config_dir() or 'not found'}")
        self._field(f, "kicad-cli", "kicad_cli", browse=self._browse_cli,
                    hint=f"Empty = detect automatically  ·  {find_kicad_cli() or 'not found'}")

        self._section(f, "Appearance")
        ttk.Label(f, text="Theme").grid(row=self.row, column=0, sticky="w")
        ttk.Combobox(f, textvariable=self.vars["theme"], state="readonly", width=12,
                     values=[m.title() for m in THEME_MODES]).grid(
            row=self.row, column=1, sticky="w", padx=(px(12), 0))
        self.row += 1

        buttons = ttk.Frame(f)
        buttons.grid(row=self.row, column=0, columnspan=3, sticky="e", pady=(px(24), 0))
        ttk.Button(buttons, text="Save", style="Accent.TButton", command=self._save).pack(side="right")
        ttk.Button(buttons, text="Cancel", command=self.destroy).pack(side="right", padx=px(8))

        self.bind("<Escape>", lambda e: self.destroy())
        self.bind("<Return>", lambda e: self._save())
        set_dark_titlebar(self, self.theme.dark)
        self.update_idletasks()
        x = app.winfo_rootx() + (app.winfo_width() - self.winfo_reqwidth()) // 2
        y = app.winfo_rooty() + px(60)
        self.geometry(f"+{max(x, 0)}+{max(y, 0)}")
        self.grab_set()
        self.focus_set()

    def _section(self, parent, title, first=False):
        px = self.theme.px
        ttk.Label(parent, text=title, style="Section.TLabel").grid(
            row=self.row, column=0, columnspan=3, sticky="w", pady=(0 if first else px(20), px(8)))
        self.row += 1

    def _field(self, parent, label, key, browse=None, hint=None):
        px = self.theme.px
        ttk.Label(parent, text=label).grid(row=self.row, column=0, sticky="w", pady=px(3))
        ttk.Entry(parent, textvariable=self.vars[key], width=58).grid(
            row=self.row, column=1, sticky="ew", padx=(px(12), 0))
        if browse:
            ttk.Button(parent, text="Browse…", command=browse).grid(row=self.row, column=2, padx=(px(8), 0))
        self.row += 1
        if hint:
            ttk.Label(parent, text=hint, style="Hint.TLabel").grid(
                row=self.row, column=1, columnspan=2, sticky="w", padx=(px(12), 0), pady=(0, px(6)))
            self.row += 1

    def _browse_lib_dir(self):
        d = filedialog.askdirectory(parent=self, initialdir=self.vars["library_dir"].get() or None)
        if d:
            self.vars["library_dir"].set(str(Path(d)))

    def _pick_existing(self):
        p = filedialog.askopenfilename(parent=self, title="Select an existing symbol library",
                                       filetypes=[("KiCad symbol library", "*.kicad_sym")])
        if p:
            p = Path(p)
            self.vars["library_name"].set(p.stem)
            self.vars["library_dir"].set(str(p.parent))

    def _browse_cfg(self):
        d = filedialog.askdirectory(parent=self, title="KiCad config folder (contains sym-lib-table)")
        if d:
            self.vars["kicad_config_dir"].set(str(Path(d)))

    def _browse_cli(self):
        p = filedialog.askopenfilename(parent=self, title="Locate kicad-cli")
        if p:
            self.vars["kicad_cli"].set(str(Path(p)))

    def _save(self):
        name = self.vars["library_name"].get().strip()
        if not valid_library_name(name):
            messagebox.showerror("Settings", "Library name may contain letters, digits, spaces and _ - . +",
                                 parent=self)
            return
        if not self.vars["library_dir"].get().strip():
            messagebox.showerror("Settings", "Choose a library folder.", parent=self)
            return
        for key, var in self.vars.items():
            value = var.get().strip()
            setattr(self.settings, key, value.lower() if key == "theme" else value)
        self.settings.save()
        self.saved = True
        self.destroy()


class App(tk.Tk):
    def __init__(self, initial_paths: list[str]):
        super().__init__()
        self.withdraw()  # build first, then show, so the window doesn't flash unstyled
        self.title("KiCad Component Importer")
        self.settings = Settings.load()
        self.ui_scale = max(1.0, float(self.tk.call("tk", "scaling")) / (96 / 72))
        self.theme = Theme(self, self.settings.theme, self.ui_scale)
        self.packages: dict[str, Package] = {}
        self.status_kind: dict[str, str] = {}
        self.events: queue.Queue = queue.Queue()
        self.busy = False
        self.hover_iid = ""
        self.details_open = False
        self.watcher: FolderWatcher | None = None
        self.auto_queue: list[str] = []   # rows found by the watcher, waiting to be imported
        self._auto_run = False

        dot = self.theme.px(10)
        self.dots = {k: tk.PhotoImage(master=self, width=dot, height=dot) for k in STATUS_DOTS}
        self.icon = make_icon(self, self.theme.p["accent"])
        self.iconphoto(True, self.icon)

        self._build()
        self._apply_theme_extras()
        self._refresh_target()
        self._refresh_empty()

        s = self.ui_scale
        self.geometry(f"{int(1080 * s)}x{int(700 * s)}")
        self.minsize(int(820 * s), int(520 * s))
        self.deiconify()
        set_dark_titlebar(self, self.theme.dark)
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        for p in initial_paths:
            self._add_path(p)
        self._refresh_watch()
        if self.settings.watch_enabled:  # resume watching; only files downloaded from now on count
            self.watch_var.set(True)
            self._start_watch(announce=False)
        self.after(100, self._poll)

    def _on_close(self):
        self._stop_watch()
        self.destroy()

    # ---------------------------------------------------------------- layout

    def _build(self):
        px = self.theme.px
        outer = ttk.Frame(self, padding=(px(24), px(20), px(24), px(18)))
        outer.pack(fill="both", expand=True)

        # header: title on the left, target library card on the right
        header = ttk.Frame(outer)
        header.pack(side="top", fill="x")
        titles = ttk.Frame(header)
        titles.pack(side="left", anchor="w")
        ttk.Label(titles, text="Component Importer", style="Title.TLabel").pack(anchor="w")
        ttk.Label(titles, text="Add SamacSys, SnapEDA or Ultra Librarian downloads to your KiCad library",
                  style="Muted.TLabel").pack(anchor="w", pady=(px(2), 0))

        lib_card = self.theme.card(header)
        lib_card.pack(side="right", anchor="e")
        inner = ttk.Frame(lib_card, style="Card.TFrame", padding=(px(16), px(10)))
        inner.pack(fill="both")
        info = ttk.Frame(inner, style="Card.TFrame")
        info.pack(side="left")
        ttk.Label(info, text="TARGET LIBRARY", style="Caption.TLabel").pack(anchor="w")
        self.target_label = ttk.Label(info, style="CardBold.TLabel")
        self.target_label.pack(anchor="w")
        self.target_path = ttk.Label(info, style="CardMuted.TLabel")
        self.target_path.pack(anchor="w")
        actions = ttk.Frame(inner, style="Card.TFrame")
        actions.pack(side="left", padx=(px(20), 0))
        ttk.Button(actions, text="Open folder",
                   command=lambda: open_folder(self.settings.target().directory)).pack(side="left")
        ttk.Button(actions, text="Settings", command=self._open_settings).pack(side="left", padx=(px(8), 0))

        # auto-import: watch a folder (normally Downloads) while the app is open
        watch_card = self.theme.card(outer)
        watch_card.pack(side="top", fill="x", pady=(px(20), 0))
        w = ttk.Frame(watch_card, style="Card.TFrame", padding=(px(16), px(10)))
        w.pack(fill="x")
        self.watch_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(w, text="Auto-import new downloads", style="Switch.TCheckbutton",
                        variable=self.watch_var, command=self._toggle_watch).pack(side="left")
        ttk.Button(w, text="Change folder", command=self._change_watch_dir).pack(side="right")
        self.watch_dot = ttk.Label(w, style="Card.TLabel")
        self.watch_dot.pack(side="left", padx=(px(18), px(8)))
        self.watch_status = ttk.Label(w, style="CardMuted.TLabel")
        self.watch_status.pack(side="left", fill="x", expand=True)

        # toolbar
        bar = ttk.Frame(outer)
        bar.pack(side="top", fill="x", pady=(px(16), px(10)))
        ttk.Button(bar, text="+  Add zip files", command=self._ask_zips).pack(side="left")
        ttk.Button(bar, text="+  Add folder", command=self._ask_folder).pack(side="left", padx=(px(8), 0))
        self.count_label = ttk.Label(bar, style="Muted.TLabel")
        self.count_label.pack(side="left", padx=(px(16), 0))
        ttk.Button(bar, text="Clear all", style="Ghost.TButton", command=self._clear).pack(side="right")
        ttk.Button(bar, text="Remove selected", style="Ghost.TButton",
                   command=self._remove_selected).pack(side="right", padx=(0, px(4)))

        # footer (packed before the list so it never gets squeezed out)
        footer = ttk.Frame(outer)
        footer.pack(side="bottom", fill="x", pady=(px(16), 0))
        self.overwrite_var = tk.BooleanVar(value=self.settings.overwrite)
        ttk.Checkbutton(footer, text="Replace parts that already exist in the library",
                        variable=self.overwrite_var).pack(side="left")
        self.import_btn = ttk.Button(footer, text="Import into KiCad", style="Big.Accent.TButton",
                                     command=self._start_import)
        self.import_btn.pack(side="right")
        self.progress = ttk.Progressbar(footer, style="Accent.Horizontal.TProgressbar", length=px(180))
        self.toast = ttk.Label(footer, style="Muted.TLabel")
        self.toast.pack(side="right", padx=(0, px(16)))

        # details (log) area above the footer
        self.details = ttk.Frame(outer)
        self.details.pack(side="bottom", fill="x")
        row = ttk.Frame(self.details)
        row.pack(side="top", fill="x", pady=(px(8), 0))
        self.details_btn = ttk.Button(row, style="Ghost.TButton", command=self._toggle_details)
        self.details_btn.pack(side="left")
        self.env_label = ttk.Label(row, style="Hint.TLabel")
        self.env_label.pack(side="right")
        self.log_card = self.theme.card(self.details)
        self.log_box = tk.Text(self.log_card, height=9, wrap="word", relief="flat", borderwidth=0,
                               padx=px(12), pady=px(10), font=self.theme.font_mono, state="disabled",
                               highlightthickness=0)
        self.theme.register(self.log_box, "text")
        log_sb = ttk.Scrollbar(self.log_card, orient="vertical", command=self.log_box.yview,
                               style="Thin.Vertical.TScrollbar")
        self.log_box.configure(yscrollcommand=log_sb.set)
        self.log_box.pack(side="left", fill="both", expand=True)
        log_sb.pack(side="right", fill="y", padx=(0, px(3)), pady=px(3))
        self._set_details(False)

        # package list
        list_card = self.theme.card(outer)
        list_card.pack(side="top", fill="both", expand=True)
        cols = ("part", "symbols", "footprints", "models", "status")
        self.tree = ttk.Treeview(list_card, columns=cols, show="tree headings", selectmode="extended")
        self.tree.column("#0", width=px(30), minwidth=px(30), stretch=False)
        self.tree.heading("#0", text="")
        for col, title, width in (("part", "DOWNLOAD", 190), ("symbols", "SYMBOL", 190),
                                  ("footprints", "FOOTPRINT", 210), ("models", "3D MODEL", 190),
                                  ("status", "STATUS", 220)):
            self.tree.heading(col, text=title, anchor="w")
            self.tree.column(col, width=px(width), minwidth=px(80), anchor="w")
        sb = ttk.Scrollbar(list_card, orient="vertical", command=self.tree.yview,
                           style="Thin.Vertical.TScrollbar")
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True, padx=(px(6), 0), pady=(px(4), px(6)))
        sb.pack(side="right", fill="y", padx=(0, px(3)), pady=px(6))
        self.tree.bind("<Delete>", lambda e: self._remove_selected())
        self.tree.bind("<Motion>", self._on_hover)
        self.tree.bind("<Leave>", lambda e: self._set_hover(""))

        self.empty = ttk.Frame(list_card, style="Card.TFrame")
        ttk.Label(self.empty, text="No downloads yet", style="EmptyTitle.TLabel").pack()
        ttk.Label(self.empty, style="Empty.TLabel", justify="center",
                  text="Add a component zip or folder from SamacSys, SnapEDA or Ultra Librarian.\n"
                       "You can also drag files onto the app icon.").pack(pady=(self.theme.px(6), self.theme.px(14)))
        ttk.Button(self.empty, text="+  Add zip files", style="Accent.TButton",
                   command=self._ask_zips).pack()

    def _apply_theme_extras(self):
        """Colours that live outside ttk styles: status dots, row tags, log tags."""
        p = self.theme.p
        for key, (color, ring) in STATUS_DOTS.items():
            draw_dot(self.dots[key], self.theme.px(10), p[color], p["card"], ring)
        self.tree.tag_configure("hover", background=p["hover"])
        self.tree.tag_configure("error", foreground=p["error"])
        self.tree.tag_configure("muted", foreground=p["muted"])
        self.log_box.tag_configure("error", foreground=p["error"])
        self.log_box.tag_configure("note", foreground=p["warning"])
        self.log_box.tag_configure("ok", foreground=p["success"])
        self.log_box.tag_configure("head", foreground=p["accent"])
        self.log_box.tag_configure("dim", foreground=p["muted"])

    # ---------------------------------------------------------------- small helpers

    def _log(self, text: str):
        tag = ("error" if text.startswith("ERROR") or text.startswith("Cannot") else
               "note" if text.startswith(("note:", "WARNING", "KiCad is running")) else
               "head" if text.startswith(("---", "New download")) else
               "ok" if text.startswith("Done") else
               "dim" if text.startswith(("Symbol library saved", "Registered", "Watching", "Stopped watching",
                                         "Ignored")) else "")
        self.log_box.configure(state="normal")
        self.log_box.insert("end", text + "\n", tag)
        self.log_box.see("end")
        self.log_box.configure(state="disabled")

    def _set_details(self, open_: bool):
        self.details_open = open_
        self.details_btn.configure(text=("▾  Hide details" if open_ else "▸  Show details"))
        if open_:
            self.log_card.pack(side="top", fill="x", pady=(self.theme.px(6), 0))
        else:
            self.log_card.pack_forget()

    def _toggle_details(self):
        self._set_details(not self.details_open)

    def _show_toast(self, text: str, kind: str = "muted"):
        style = {"success": "Success.TLabel", "warning": "Warning.TLabel",
                 "error": "Error.TLabel"}.get(kind, "Muted.TLabel")
        self.toast.configure(text=text, style=style)

    def _refresh_target(self):
        t = self.settings.target()
        self.target_label.configure(text=t.name)
        self.target_path.configure(text=_ellipsize(str(t.directory), 52))
        cli = self.settings.resolved_cli()
        cfg = self.settings.resolved_config_dir()
        self.env_label.configure(
            text=f"kicad-cli {'✓' if cli else '✕ not found'}    ·    "
                 f"KiCad config {_ellipsize(str(cfg), 40) if cfg else '✕ not found'}")

    def _refresh_empty(self):
        n = len(self.packages)
        if n:
            self.empty.place_forget()
            ready = sum(1 for k in self.status_kind.values() if k == "ready")
            self.count_label.configure(
                text=f"{n} download{'s' if n != 1 else ''}" + (f"  ·  {ready} ready" if ready else ""))
        else:
            self.empty.place(relx=0.5, rely=0.5, anchor="center")
            self.count_label.configure(text="")

    def _set_status(self, iid: str, kind: str, text: str):
        if not self.tree.exists(iid):
            return
        self.status_kind[iid] = kind
        self.tree.item(iid, image=self.dots[kind])
        self.tree.set(iid, "status", text)
        self._apply_tags(iid)

    def _apply_tags(self, iid: str):
        tags = []
        if self.status_kind.get(iid) == "error":
            tags.append("error")
        if iid == self.hover_iid:
            tags.append("hover")
        self.tree.item(iid, tags=tags)

    def _on_hover(self, event):
        self._set_hover(self.tree.identify_row(event.y))

    def _set_hover(self, iid: str):
        if iid == self.hover_iid:
            return
        old, self.hover_iid = self.hover_iid, iid
        for i in (old, iid):
            if i and self.tree.exists(i):
                self._apply_tags(i)

    # ---------------------------------------------------------------- settings / adding

    def _open_settings(self):
        old_theme = self.settings.theme
        dlg = SettingsDialog(self)
        self.wait_window(dlg)
        if dlg.saved:
            if self.settings.theme != old_theme:
                self.theme.apply(self.settings.theme)
                self._apply_theme_extras()
                set_dark_titlebar(self, self.theme.dark)
            self._refresh_target()
            self._show_toast(f"Target library: {self.settings.library_name}")

    def _ask_zips(self):
        paths = filedialog.askopenfilenames(
            title="Select downloaded component zip files", initialdir=self.settings.last_dir or None,
            filetypes=[("Zip files", "*.zip"), ("All files", "*.*")])
        if paths:
            self._remember_dir(Path(paths[0]).parent)
            for p in paths:
                self._add_path(p)

    def _ask_folder(self):
        d = filedialog.askdirectory(title="Select an extracted component folder",
                                    initialdir=self.settings.last_dir or None)
        if d:
            self._remember_dir(Path(d).parent)
            self._add_path(d)

    def _remember_dir(self, d: Path):
        self.settings.last_dir = str(d)
        self.settings.save()

    def _add_path(self, path: str):
        path = str(Path(path))
        if any(str(p.source) == path for p in self.packages.values()):
            return
        try:
            pkg = scan_package(path)
        except (PackageError, OSError, ValueError) as exc:
            self._log(f"Cannot use {path}: {exc}")
            self._show_toast(f"Could not read {Path(path).name}", "error")
            return
        iid = self._insert_package(pkg)
        if pkg.importable:
            self._set_status(iid, "ready", "Ready to import")
        else:
            self._set_status(iid, "error", "No KiCad files found")
        self._refresh_empty()
        self._show_toast("")

    def _insert_package(self, pkg: Package) -> str:
        iid = self.tree.insert("", "end", values=(
            pkg.name, _short(pkg.symbol_names), _short(pkg.footprint_names), _short(pkg.model_names), ""))
        self.packages[iid] = pkg
        return iid

    def _delete_row(self, iid: str):
        if self.tree.exists(iid):
            self.tree.delete(iid)
        self.packages.pop(iid, None)
        self.status_kind.pop(iid, None)
        if iid in self.auto_queue:
            self.auto_queue.remove(iid)

    def _remove_selected(self):
        if self.busy:
            return
        for iid in self.tree.selection():
            self._delete_row(iid)
        self._refresh_empty()

    def _clear(self):
        if self.busy:
            return
        for iid in list(self.packages):
            self._delete_row(iid)
        self._refresh_empty()
        self._show_toast("")

    # ---------------------------------------------------------------- auto-import (folder watcher)

    def _refresh_watch(self):
        folder = Path(self.settings.watch_dir)
        if self.watcher:
            self.watch_dot.configure(image=self.dots["done"])
            self.watch_status.configure(
                text=f"Watching {_ellipsize(str(folder), 42)}  ·  new component zips are imported")
        else:
            self.watch_dot.configure(image=self.dots["ready"])
            self.watch_status.configure(
                text=f"Off  ·  imports component zips from {_ellipsize(folder.name or str(folder), 24)} "
                     "while this window is open")

    def _toggle_watch(self):
        self.settings.watch_enabled = self.watch_var.get()
        self.settings.save()
        if self.settings.watch_enabled:
            self._start_watch()
        else:
            self._stop_watch()
            self._log("Stopped watching for new downloads")
            self._show_toast("Auto-import is off")

    def _start_watch(self, announce: bool = True):
        self._stop_watch()
        folder = Path(self.settings.watch_dir)
        watcher = FolderWatcher(folder, self._on_download)
        try:
            watcher.start()
        except OSError as exc:
            self.watch_var.set(False)
            self.settings.watch_enabled = False
            self.settings.save()
            self._log(f"ERROR: cannot watch {folder}: {exc}")
            self._show_toast("The folder to watch was not found; choose another with Change folder", "error")
            self._refresh_watch()
            return
        self.watcher = watcher
        self._log(f"Watching {folder} for new downloads")
        if announce:
            self._show_toast(f"Auto-import is on  ·  watching {folder.name or folder}", "success")
        self._refresh_watch()

    def _stop_watch(self):
        if self.watcher:
            self.watcher.stop()
            self.watcher = None
        self._refresh_watch()

    def _change_watch_dir(self):
        d = filedialog.askdirectory(parent=self, title="Folder to watch for new downloads",
                                    initialdir=self.settings.watch_dir or None)
        if not d:
            return
        self.settings.watch_dir = str(Path(d))
        self.settings.save()
        if self.watcher:
            self._start_watch()
        else:
            self._refresh_watch()

    def _on_download(self, path: Path):
        """Runs on the watcher thread: read the new zip and hand it to the UI thread."""
        try:
            self.events.put(("auto", scan_package(path)))
        except (PackageError, OSError, ValueError, zipfile.BadZipFile) as exc:
            self.events.put(("log", f"Ignored new download {path.name}: {exc}"))

    def _handle_new_download(self, pkg: Package):
        if not pkg.importable:
            self._log(f"Ignored new download {pkg.source.name} (no KiCad files inside)")
            return
        for iid, old in list(self.packages.items()):  # re-downloaded file: replace its old row
            if old.source == pkg.source:
                self._delete_row(iid)
        iid = self._insert_package(pkg)
        self._set_status(iid, "busy", "New download  ·  queued")
        self.tree.see(iid)
        self.auto_queue.append(iid)
        self._log(f"New download: {pkg.source.name}")
        self._refresh_empty()
        self._run_auto_queue()

    def _run_auto_queue(self):
        if self.busy or not self.auto_queue:
            return
        todo = [(iid, self.packages[iid]) for iid in self.auto_queue if iid in self.packages]
        self.auto_queue.clear()
        if todo:
            self._run_import(todo, interactive=False)

    # ---------------------------------------------------------------- import

    def _start_import(self):
        if self.busy:
            return
        todo = [(iid, pkg) for iid, pkg in self.packages.items()
                if pkg.importable and self.status_kind.get(iid) not in ("done", "warn")]
        if not todo:
            self._show_toast("Add a component download first", "warning")
            return
        queued = {iid for iid, _ in todo}
        self.auto_queue = [iid for iid in self.auto_queue if iid not in queued]
        self._run_import(todo, interactive=True)

    def _run_import(self, todo: list[tuple[str, Package]], interactive: bool):
        """Start importing; interactive=False (auto-import) never opens dialogs."""
        self.settings.overwrite = self.overwrite_var.get()
        self.settings.save()

        def refuse(message: str, status: str):
            self._log(f"ERROR: {message}")
            self._set_details(True)
            self._show_toast("Auto-import failed — see details", "error")
            for iid, _ in todo:
                self._set_status(iid, "error", status)

        cli = self.settings.resolved_cli()
        if cli is None:
            if not interactive:
                refuse("kicad-cli (part of KiCad) was not found, so the download was not imported.",
                       "Not imported: kicad-cli not found")
                return
            if not messagebox.askyesno(
                    "kicad-cli not found",
                    "kicad-cli (part of KiCad) was not found, so files cannot be converted to the current "
                    "KiCad format. Import them unconverted anyway?", parent=self):
                return
        importer = Importer(self.settings.target(), cli, self.settings.resolved_config_dir(),
                            overwrite=self.settings.overwrite,
                            log=lambda msg: self.events.put(("log", msg)))
        problems = importer.problems()
        if problems:
            if interactive:
                messagebox.showerror("Cannot import", "\n\n".join(problems), parent=self)
            else:
                refuse("\n".join(problems), "Not imported (see details)")
            return

        self._auto_run = not interactive
        self.busy = True
        self.import_btn.configure(state="disabled", text="Importing…")
        self.progress.configure(maximum=len(todo) + 1, value=0)
        self.progress.pack(side="right", padx=(0, self.theme.px(16)), after=self.import_btn)
        self._show_toast(f"Importing 1 of {len(todo)}…")
        self._progress_total = len(todo)
        self._progress_done = 0
        for iid, _ in todo:
            self._set_status(iid, "busy", "Waiting…")
        self._set_status(todo[0][0], "busy", "Importing…")
        self._todo_order = [iid for iid, _ in todo]
        threading.Thread(target=self._worker, args=(importer, todo), daemon=True).start()

    def _worker(self, importer: Importer, todo):
        try:
            results = importer.import_packages([pkg for _, pkg in todo])
            self.events.put(("done", list(zip([iid for iid, _ in todo], results))))
        except Exception as exc:  # report anything unexpected instead of dying silently
            self.events.put(("failed", str(exc)))

    def _poll(self):
        try:
            while True:
                kind, payload = self.events.get_nowait()
                if kind == "log":
                    self._log(payload)
                    if payload.startswith("--- ") and self.busy:
                        self._advance_progress()
                elif kind == "auto":
                    self._handle_new_download(payload)
                elif kind == "done":
                    self._finish(payload)
                elif kind == "failed":
                    self._log(f"ERROR: {payload}")
                    self._set_details(True)
                    self._show_toast("Import failed — see details", "error")
                    for iid in getattr(self, "_todo_order", []):
                        self._set_status(iid, "error", "Not imported")
                    self._end_busy()
        except queue.Empty:
            pass
        self.after(100, self._poll)

    def _advance_progress(self):
        """Called when the importer starts the next package."""
        i = self._progress_done
        if i < len(self._todo_order):
            if i > 0:
                self._set_status(self._todo_order[i - 1], "busy", "Processed, saving…")
            self._set_status(self._todo_order[i], "busy", "Importing…")
        self._progress_done += 1
        self.progress.configure(value=self._progress_done - 1)
        n = min(self._progress_done, self._progress_total)
        self._show_toast(f"Importing {n} of {self._progress_total}…")

    def _finish(self, pairs):
        ok = notes = failed = 0
        for iid, result in pairs:
            if result.error:
                failed += 1
                self._set_status(iid, "error", "Error: " + result.error.splitlines()[0])
            elif result.warnings:
                ok += 1
                notes += len(result.warnings)
                n = len(result.warnings)
                self._set_status(iid, "warn", f"Imported  ·  {n} note{'s' if n != 1 else ''}")
            else:
                ok += 1
                self._set_status(iid, "done", "Imported")
        lib = self.settings.library_name
        self._log(f"Done: {ok} of {len(pairs)} imported into '{lib}'.\n")
        if failed:
            self._set_details(True)
            self._show_toast(f"{ok} imported, {failed} failed — see details", "error")
        else:
            extra = f"  ·  {notes} note{'s' if notes != 1 else ''} in details" if notes else ""
            if self._auto_run and ok == 1:
                what = f"Auto-imported {pairs[0][1].package.name} into {lib}"
            else:
                what = f"{'Auto-imported' if self._auto_run else 'Added'} {ok} part{'s' if ok != 1 else ''} " \
                       f"{'into' if self._auto_run else 'to'} {lib}"
            self._show_toast(f"✓  {what}{extra}", "success")
        self._end_busy()

    def _end_busy(self):
        self.busy = False
        self.progress.pack_forget()
        self.import_btn.configure(state="normal", text="Import into KiCad")
        self._refresh_empty()
        if self.auto_queue:  # downloads that arrived while we were busy
            self.after(300, self._run_auto_queue)


def main(paths: list[str] | None = None):
    if sys.platform == "win32":
        try:  # sharp text on high-DPI screens
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except (AttributeError, OSError):
            pass
    App(paths or []).mainloop()
