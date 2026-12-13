"""LiteDroid: Lightweight Android emulator launcher, sideloader, and multi-window controller."""

from __future__ import annotations

import ctypes
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from tools import (
    DEFAULT_AVD_NAME,
    ToolPaths,
    apply_landscape_lock,
    apply_performance_and_debloat,
    discover_tools,
    get_running_emulator_serial,
    install_package_file,
    is_boot_completed,
    launch_app_in_emulator,
    launch_scrcpy,
    list_packages,
    run_cmd,
    start_emulator,
    stop_emulator,
)


BG = "#0f141b"
PANEL = "#171f29"
CARD = "#1f2937"
BORDER = "#2b3748"
FG = "#edf2f7"
MUTED = "#9aa7b6"
ACCENT = "#3b82f6"
GREEN = "#22c55e"
RED = "#ef4444"


def _enable_dpi_awareness() -> None:
    """Enable sharp high-DPI rendering on Windows 10/11."""
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass


class LiteDroidApp(tk.Tk):
    """Main desktop GUI for managing the tuned LiteDroid AVD and sideloaded apps."""

    def __init__(self, initial_apks: list[Path] | None = None) -> None:
        super().__init__()
        self.title("LiteDroid — Lightweight Android Launcher")
        self.geometry("980x680")
        self.minsize(840, 560)
        self.configure(bg=BG)

        self.tools: ToolPaths = discover_tools()
        self.serial: str | None = None
        self.ready: bool = False
        self.initial_apks = initial_apks or []

        self.avd_var = tk.StringVar(value=DEFAULT_AVD_NAME)
        self.headless_var = tk.BooleanVar(value=True)
        self.cold_boot_var = tk.BooleanVar(value=False)
        self.force_landscape_var = tk.BooleanVar(value=True)
        self.audio_var = tk.BooleanVar(value=True)
        self.gamepad_var = tk.BooleanVar(value=True)
        self.ram_var = tk.StringVar(value="8192")
        self.cores_var = tk.StringVar(value="8")
        self.res_var = tk.StringVar(value="1920x1080/320")
        self.fps_var = tk.StringVar(value="60")
        self.show_sys_var = tk.BooleanVar(value=False)
        self.search_var = tk.StringVar()
        self.status_var = tk.StringVar(value="Checking emulator status...")

        self._all_packages: list[str] = []
        self._build_style()
        self._build_ui()
        self._log_tool_summary()
        self._schedule_poll()

    def _build_style(self) -> None:
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure("TFrame", background=BG)
        style.configure("Panel.TFrame", background=PANEL)
        style.configure("TLabel", background=BG, foreground=FG, font=("Segoe UI", 10))
        style.configure("Panel.TLabel", background=PANEL, foreground=FG, font=("Segoe UI", 10, "bold"))
        style.configure("Title.TLabel", background=BG, foreground=FG, font=("Segoe UI", 15, "bold"))
        style.configure("Muted.TLabel", background=PANEL, foreground=MUTED, font=("Segoe UI", 9))
        style.configure("TCheckbutton", background=PANEL, foreground=FG, font=("Segoe UI", 9))
        style.map("TCheckbutton", background=[("active", PANEL)])

    def _btn(self, parent: tk.Widget, text: str, command, color: str = CARD) -> tk.Button:
        return tk.Button(
            parent,
            text=text,
            command=command,
            bg=color,
            fg=FG,
            activebackground=ACCENT,
            activeforeground="#ffffff",
            relief="flat",
            bd=0,
            padx=12,
            pady=6,
            cursor="hand2",
            font=("Segoe UI", 9, "bold"),
        )

    def _build_ui(self) -> None:
        header = tk.Frame(self, bg=BG, padx=16, pady=12)
        header.pack(fill="x")
        ttk.Label(header, text="LiteDroid", style="Title.TLabel").pack(side="left")
        self.status_badge = tk.Label(
            header,
            textvariable=self.status_var,
            bg=CARD,
            fg=MUTED,
            padx=12,
            pady=5,
            font=("Segoe UI", 9, "bold"),
        )
        self.status_badge.pack(side="right")

        # Launch & Hardware Bar
        ctrl = tk.Frame(self, bg=PANEL, padx=14, pady=10, highlightbackground=BORDER, highlightthickness=1)
        ctrl.pack(fill="x", padx=16, pady=(0, 10))

        row1 = tk.Frame(ctrl, bg=PANEL)
        row1.pack(fill="x", pady=(0, 8))
        self._btn(row1, "Start Emulator", self.on_start, ACCENT).pack(side="left", padx=(0, 8))
        self._btn(row1, "Stop Emulator", self.on_stop, RED).pack(side="left", padx=(0, 8))
        self._btn(row1, "Mirror Screen (scrcpy)", self.on_mirror_main).pack(side="left", padx=(0, 8))
        self._btn(row1, "Apply Optimizations & De-bloat", self.on_optimize).pack(side="right")

        row2 = tk.Frame(ctrl, bg=PANEL)
        row2.pack(fill="x", pady=(0, 6))
        ttk.Checkbutton(
            row2,
            text="Smooth Headless + scrcpy (Clean Audio)",
            variable=self.headless_var,
        ).pack(side="left", padx=(0, 14))
        ttk.Checkbutton(
            row2,
            text="Force Horizontal (Landscape)",
            variable=self.force_landscape_var,
            command=self.on_toggle_landscape,
        ).pack(side="left", padx=(0, 14))
        ttk.Checkbutton(row2, text="Audio", variable=self.audio_var).pack(side="left", padx=(0, 14))
        ttk.Checkbutton(row2, text="Gamepad UHID", variable=self.gamepad_var).pack(side="left", padx=(0, 14))
        ttk.Checkbutton(row2, text="Cold Boot", variable=self.cold_boot_var).pack(side="left")

        row3 = tk.Frame(ctrl, bg=PANEL)
        row3.pack(fill="x")
        ttk.Label(row3, text="RAM (MB):", style="Muted.TLabel").pack(side="left", padx=(0, 4))
        ttk.Combobox(row3, textvariable=self.ram_var, values=["4096", "6144", "8192", "12288"], width=6, state="readonly").pack(side="left", padx=(0, 12))
        ttk.Label(row3, text="Cores:", style="Muted.TLabel").pack(side="left", padx=(0, 4))
        ttk.Combobox(row3, textvariable=self.cores_var, values=["4", "6", "8", "10"], width=4, state="readonly").pack(side="left", padx=(0, 12))
        ttk.Label(row3, text="Window Res:", style="Muted.TLabel").pack(side="left", padx=(0, 4))
        ttk.Combobox(
            row3,
            textvariable=self.res_var,
            values=["1920x1080/320", "1600x900/280", "1280x720/240", "900x1600/320", ""],
            width=15,
        ).pack(side="left", padx=(0, 12))
        ttk.Label(row3, text="FPS:", style="Muted.TLabel").pack(side="left", padx=(0, 4))
        ttk.Combobox(row3, textvariable=self.fps_var, values=["60", "90", "120"], width=4, state="readonly").pack(side="left")

        # Main split: Apps list on left, Sideload + Log on right
        body = tk.Frame(self, bg=BG, padx=16)
        body.pack(fill="both", expand=True, pady=(0, 14))

        left = tk.Frame(body, bg=PANEL, padx=12, pady=10, highlightbackground=BORDER, highlightthickness=1)
        left.pack(side="left", fill="both", expand=True, padx=(0, 10))

        app_top = tk.Frame(left, bg=PANEL)
        app_top.pack(fill="x", pady=(0, 8))
        ttk.Label(app_top, text="Installed Apps", style="Panel.TLabel").pack(side="left")
        ttk.Checkbutton(app_top, text="Show system", variable=self.show_sys_var, command=self.refresh_packages).pack(
            side="right"
        )
        self._btn(app_top, "Refresh", self.refresh_packages).pack(side="right", padx=(0, 8))

        search_entry = tk.Entry(left, textvariable=self.search_var, bg=CARD, fg=FG, insertbackground=FG, relief="flat")
        search_entry.pack(fill="x", ipady=6, pady=(0, 8))
        self.search_var.trace_add("write", lambda *_: self._filter_packages())

        self.pkg_list = tk.Listbox(
            left,
            bg=CARD,
            fg=FG,
            selectbackground=ACCENT,
            selectforeground="#ffffff",
            relief="flat",
            font=("Consolas", 10),
        )
        self.pkg_list.pack(fill="both", expand=True, pady=(0, 8))

        app_btns = tk.Frame(left, bg=PANEL)
        app_btns.pack(fill="x")
        self._btn(app_btns, "Launch", self.on_launch_app, ACCENT).pack(side="left", padx=(0, 6))
        self._btn(app_btns, "New Desktop Window (scrcpy)", self.on_launch_window, GREEN).pack(side="left", padx=(0, 6))
        self._btn(app_btns, "Force Stop", self.on_force_stop).pack(side="left", padx=(0, 6))
        self._btn(app_btns, "Uninstall", self.on_uninstall, RED).pack(side="right")

        right = tk.Frame(body, bg=PANEL, padx=12, pady=10, width=340, highlightbackground=BORDER, highlightthickness=1)
        right.pack(side="right", fill="both")
        right.pack_propagate(False)

        ttk.Label(right, text="Sideload APK / XAPK / APKM", style="Panel.TLabel").pack(anchor="w", pady=(0, 6))
        self._btn(right, "Browse & Install Package...", self.on_sideload, ACCENT).pack(fill="x", pady=(0, 12))

        ttk.Label(right, text="Activity Log", style="Panel.TLabel").pack(anchor="w", pady=(0, 6))
        self.log_text = tk.Text(
            right,
            bg=CARD,
            fg=FG,
            relief="flat",
            wrap="word",
            font=("Consolas", 9),
            state="disabled",
        )
        self.log_text.pack(fill="both", expand=True)

    def _log(self, msg: str) -> None:
        def append() -> None:
            self.log_text.configure(state="normal")
            self.log_text.insert("end", msg + "\n")
            self.log_text.see("end")
            self.log_text.configure(state="disabled")

        self.after(0, append)

    def _log_tool_summary(self) -> None:
        self._log(f"SDK: {self.tools.sdk_root}")
        self._log(f"Emulator: {self.tools.emulator or 'MISSING'}")
        self._log(f"ADB: {self.tools.adb or 'MISSING'}")
        self._log(f"scrcpy: {self.tools.scrcpy or 'MISSING'}")

    def _schedule_poll(self) -> None:
        threading.Thread(target=self._poll_loop, daemon=True).start()

    def _poll_loop(self) -> None:
        try:
            self._poll_once()
        finally:
            self.after(2500, self._schedule_poll)

    def _poll_once(self) -> None:
        if not self.tools.adb:
            self.after(0, lambda: self.status_var.set("ADB missing"))
            return
        serial = get_running_emulator_serial(self.tools.adb)
        if not serial:
            was_ready = self.ready
            self.serial = None
            self.ready = False
            self.after(0, lambda: self._set_status("Offline", MUTED))
            if was_ready:
                self.after(0, lambda: self.pkg_list.delete(0, "end"))
            return

        ready = is_boot_completed(self.tools.adb, serial)
        newly_ready = ready and not self.ready
        self.serial = serial
        self.ready = ready
        if ready:
            self.after(0, lambda s=serial: self._set_status(f"Ready ({s})", GREEN))
            if newly_ready:
                self.after(0, self.refresh_packages)
                if self.force_landscape_var.get():
                    threading.Thread(
                        target=lambda s=serial: apply_landscape_lock(self.tools.adb, s, True),
                        daemon=True,
                    ).start()
                if self.initial_apks:
                    apks = list(self.initial_apks)
                    self.initial_apks.clear()
                    self.after(500, lambda: self._install_files(apks))
        else:
            self.after(0, lambda s=serial: self._set_status(f"Booting ({s})", ACCENT))

    def _set_status(self, text: str, fg: str) -> None:
        self.status_var.set(text)
        self.status_badge.configure(fg=fg)

    def _require_ready(self) -> str | None:
        if not self.tools.adb or not self.serial or not self.ready:
            messagebox.showwarning("Emulator Not Ready", "Start the emulator and wait until status is Ready.")
            return None
        return self.serial

    def on_start(self) -> None:
        if self.serial:
            self._log(f"Emulator already running: {self.serial}")
            return
        try:
            start_emulator(
                self.tools,
                avd_name=self.avd_var.get(),
                headless=self.headless_var.get(),
                cold_boot=self.cold_boot_var.get(),
                memory_mb=int(self.ram_var.get()),
                cores=int(self.cores_var.get()),
            )
            mode = "headless + scrcpy" if self.headless_var.get() else "windowed"
            self._log(f"Starting {self.avd_var.get()} ({mode}, {self.cores_var.get()} cores, {self.ram_var.get()} MB)...")
            if self.headless_var.get():
                threading.Thread(target=self._attach_scrcpy_when_ready, daemon=True).start()
        except Exception as exc:
            messagebox.showerror("Launch Failed", str(exc))

    def _attach_scrcpy_when_ready(self) -> None:
        for _ in range(90):
            if self.ready and self.serial:
                self.after(0, self.on_mirror_main)
                return
            time.sleep(0.5)

    def on_stop(self) -> None:
        if not self.tools.adb or not self.serial:
            return
        serial = self.serial
        threading.Thread(target=lambda: stop_emulator(self.tools.adb, serial), daemon=True).start()
        self._log(f"Stopping {serial}...")

    def on_mirror_main(self) -> None:
        serial = self._require_ready()
        if not serial:
            return
        try:
            launch_scrcpy(
                self.tools,
                serial,
                max_fps=int(self.fps_var.get()),
                gamepad_uhid=self.gamepad_var.get(),
                new_display=False,
                force_horizontal=self.force_landscape_var.get(),
                forward_audio=self.audio_var.get(),
            )
            self._log("Opened scrcpy mirror (20 Mbps Direct3D, raw PCM audio).")
        except Exception as exc:
            messagebox.showerror("scrcpy Error", str(exc))

    def on_toggle_landscape(self) -> None:
        if not self.tools.adb or not self.serial or not self.ready:
            return
        serial = self.serial
        enabled = self.force_landscape_var.get()

        def worker() -> None:
            errs = apply_landscape_lock(self.tools.adb, serial, enabled=enabled)
            if errs:
                self._log(f"Orientation warning: {errs[0]}")
            else:
                self._log(f"Force Horizontal: {'ON (all apps locked landscape)' if enabled else 'OFF'}")

        threading.Thread(target=worker, daemon=True).start()

    def on_optimize(self) -> None:
        serial = self._require_ready()
        if not serial or not self.tools.adb:
            return
        force_horiz = self.force_landscape_var.get()

        def worker() -> None:
            self._log("Applying smoothness, freeform, landscape lock, and de-bloat settings...")
            settings_count, disabled_count = apply_performance_and_debloat(
                self.tools.adb, serial, self._log, force_horizontal=force_horiz
            )
            self._log(f"Done: applied {settings_count} settings, disabled {disabled_count} bloat packages.")

        threading.Thread(target=worker, daemon=True).start()

    def refresh_packages(self) -> None:
        if not self.tools.adb or not self.serial or not self.ready:
            return
        serial = self.serial
        include_sys = self.show_sys_var.get()

        def worker() -> None:
            pkgs = list_packages(self.tools.adb, serial, include_system=include_sys)
            self._all_packages = pkgs
            self.after(0, self._filter_packages)

        threading.Thread(target=worker, daemon=True).start()

    def _filter_packages(self) -> None:
        query = self.search_var.get().strip().lower()
        self.pkg_list.delete(0, "end")
        for pkg in self._all_packages:
            if not query or query in pkg.lower():
                self.pkg_list.insert("end", pkg)

    def _selected_package(self) -> str | None:
        sel = self.pkg_list.curselection()
        if not sel:
            messagebox.showinfo("Select App", "Select a package from the list first.")
            return None
        return str(self.pkg_list.get(sel[0]))

    def on_launch_app(self) -> None:
        serial = self._require_ready()
        pkg = self._selected_package()
        if not serial or not pkg or not self.tools.adb:
            return
        threading.Thread(
            target=lambda: self._log(f"Launch {pkg}: {launch_app_in_emulator(self.tools.adb, serial, pkg)[1]}"),
            daemon=True,
        ).start()

    def on_launch_window(self) -> None:
        serial = self._require_ready()
        pkg = self._selected_package()
        if not serial or not pkg:
            return
        try:
            launch_scrcpy(
                self.tools,
                serial,
                package=pkg,
                resolution=self.res_var.get().strip(),
                max_fps=int(self.fps_var.get()),
                gamepad_uhid=self.gamepad_var.get(),
                new_display=True,
                force_horizontal=self.force_landscape_var.get(),
                forward_audio=self.audio_var.get(),
            )
            self._log(f"Opened {pkg} in a dedicated horizontal desktop window.")
        except Exception as exc:
            messagebox.showerror("scrcpy Error", str(exc))

    def on_force_stop(self) -> None:
        serial = self._require_ready()
        pkg = self._selected_package()
        if not serial or not pkg or not self.tools.adb:
            return
        threading.Thread(
            target=lambda: (
                run_cmd([str(self.tools.adb), "-s", serial, "shell", "am", "force-stop", pkg]),
                self._log(f"Force-stopped {pkg}"),
            ),
            daemon=True,
        ).start()

    def on_uninstall(self) -> None:
        serial = self._require_ready()
        pkg = self._selected_package()
        if not serial or not pkg or not self.tools.adb:
            return
        if not messagebox.askyesno("Uninstall", f"Uninstall {pkg}?"):
            return

        def worker() -> None:
            rc, out = run_cmd([str(self.tools.adb), "-s", serial, "uninstall", pkg], timeout=60)
            self._log(f"Uninstall {pkg}: {'OK' if rc == 0 else out}")
            self.after(0, self.refresh_packages)

        threading.Thread(target=worker, daemon=True).start()

    def on_sideload(self) -> None:
        serial = self._require_ready()
        if not serial:
            return
        paths = filedialog.askopenfilenames(
            title="Select APK / APKM / XAPK",
            filetypes=[("Android Packages", "*.apk *.apkm *.xapk *.apks *.zip"), ("All files", "*.*")],
        )
        if paths:
            self._install_files([Path(p) for p in paths])

    def _install_files(self, files: list[Path]) -> None:
        if not self.tools.adb or not self.serial:
            return
        serial = self.serial

        def worker() -> None:
            for f in files:
                self._log(f"Installing {f.name}...")
                ok, out = install_package_file(self.tools.adb, serial, f, self._log)
                self._log(f"{f.name}: {'Installed' if ok else out}")
            self.after(0, self.refresh_packages)

        threading.Thread(target=worker, daemon=True).start()


if __name__ == "__main__":
    _enable_dpi_awareness()
    cli_apks = [Path(arg) for arg in sys.argv[1:] if Path(arg).is_file()]
    app = LiteDroidApp(initial_apks=cli_apks)
    app.mainloop()
