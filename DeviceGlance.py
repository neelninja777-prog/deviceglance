#!/usr/bin/env python3
"""DeviceGlance desktop system monitor."""

from __future__ import annotations

import json
import os
import platform
import queue
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import threading
import tkinter as tk
import webbrowser
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from urllib.parse import quote, urlencode

import Debug as diagnostics
import hardware_diagnostics
import local_ai
import security_diagnostics
import snapshot_store
import storage_cleaner
import wifi_diagnostics


COLORS = {
    "background": "#080d18",
    "sidebar": "#0b1220",
    "panel": "#111a2b",
    "panel_alt": "#17243a",
    "border": "#283852",
    "text": "#edf3ff",
    "muted": "#a1afc5",
    "dim": "#73829a",
    "accent": "#72ddf5",
    "accent_text": "#08131d",
    "danger": "#ff9c86",
}
REFRESH_MS = 10_000
FEEDBACK_EMAIL = "neelninja777@gmail.com"

LEGAL_TERMS = """TERMS & CONDITIONS
Effective date: November 29, 2026

1. Using DeviceGlance
DeviceGlance is an informational device and network diagnostics tool. By using
it, you agree to these terms. Do not use it if you do not agree.

2. Authorized use and network checks
Use DeviceGlance only on devices and networks you own or are authorized to
inspect. Optional Wi-Fi tests perform a router ping, a DNS lookup for
example.com, and one TCP connection attempt to 1.1.1.1 on port 443. Network
operators may see those requests. The app does not change network settings or
send Wi-Fi credentials.

3. Accuracy and availability
Readings depend on the operating system, browser, hardware, and permissions.
Some values may be estimates, unavailable, delayed, or inaccurate. The app is
not a substitute for manufacturer support, professional advice, or emergency
monitoring.

4. Reports and feedback
You are responsible for reviewing and protecting any report you export or
share. Feedback opens a draft in your email app; it is sent only if you choose
to send it.

5. Disclaimer
DeviceGlance is provided "as is" to the extent permitted by applicable law.
Nothing in these terms limits rights that cannot legally be excluded.

6. Changes
These terms may be updated with a revised effective date."""

LEGAL_PRIVACY = """PRIVACY POLICY
Effective date: November 29, 2026

1. Information processed on your device
The desktop app reads system values such as device name, hardware, CPU, memory,
storage, battery, uptime, processes, display, and Wi-Fi details. The web app
uses browser-provided information such as browser and operating-system labels,
language, time zone, screen dimensions, approximate memory, storage estimates,
online status, and battery information when available. Android may provide the
device model and display mode through its local app bridge.

2. No app telemetry
DeviceGlance has no account system, advertising, analytics, or telemetry
service. It does not intentionally upload collected device readings. Readings
are held locally while the app runs. Desktop snapshots are written to a local
SQLite database only when you select Save snapshot; they remain until you
delete them from Saved snapshots. The web app may cache its application files
on your device for offline use.

3. Wi-Fi diagnostics
Wi-Fi details can include SSID, BSSID, adapter MAC address, private IP address,
gateway, DNS servers, signal, channel, and security mode. Optional tests make
one ping to your router, one DNS query for example.com through your configured
resolver, and one TCP connection attempt to 1.1.1.1:443. Your network operator,
DNS resolver, or the endpoint may observe connection metadata. The tests do
not send passwords or Wi-Fi credentials.

4. Exports and feedback
Exported JSON reports are saved by your device and may contain identifying or
private network details. Review a report before sharing it. Feedback opens an
email draft addressed to neelninja777@gmail.com. DeviceGlance does not receive
or store the draft; if you send it, your email provider and recipient process
it under their own policies.

5. Hosting and retention
When you use a hosted version, its hosting provider and network services may
process standard connection metadata, such as your IP address, request time,
and requested page, under their own policies. DeviceGlance does not control
that processing. Clear browser site data to remove the cached web app; delete
saved database records, exported files, or sent email using your device or
email provider.

6. Your choices
You can decline optional Wi-Fi tests, avoid exporting or sending reports, and
close the app at any time. DeviceGlance does not request camera, microphone,
contacts, or location access.

7. Optional web searches
If you choose to search online for device-specific support, the device model and
the names of any attention signals are included in a search sent to Google.
DeviceGlance does not run that search automatically or send live readings."""

LEGAL_PRIVACY += """

8. Firewall status
The desktop app reads the status of the operating system's built-in firewall
using documented, read-only system tools. It does not change firewall settings,
inspect private app data, or guarantee protection from attacks."""

LEGAL_PRIVACY += """

9. Optional local AI
If you select Ask local AI, DeviceGlance sends your question and the current
report to an Ollama service on 127.0.0.1. DeviceGlance does not send this
request to a cloud AI provider or save it as scan history. The local model
runtime may have its own behavior and privacy policy."""


def parse_lines(lines: list[str]) -> dict[str, str]:
    result: dict[str, str] = {}
    for line in lines:
        clean = line.strip()
        if ":" in clean:
            label, value = clean.split(":", 1)
            result[label.strip()] = value.strip()
    return result


def bytes_from_text(value: str) -> float | None:
    match = re.search(r"([\d.]+)\s*(B|KB|MB|GB|TB)", value, re.IGNORECASE)
    if not match:
        return None
    amount = float(match.group(1))
    unit = match.group(2).upper()
    units = ("B", "KB", "MB", "GB", "TB")
    return amount * (1024 ** units.index(unit))


def cpu_percent(value: str) -> float | None:
    windows_total = re.search(r"([\d.]+)%\s*total", value, re.IGNORECASE)
    if windows_total:
        return min(100.0, max(0.0, float(windows_total.group(1))))

    usage = re.search(
        r"([\d.]+)%\s*user,\s*([\d.]+)%\s*(?:system|sys),\s*([\d.]+)%\s*idle",
        value,
        re.IGNORECASE,
    )
    if usage:
        return min(100.0, max(0.0, float(usage.group(1)) + float(usage.group(2))))
    return None


def feedback_mailto(category: str, rating: str, message: str) -> str:
    subject = f"DeviceGlance {category}"
    body = f"Type: {category}\nRating: {rating}\n\n{message}"
    return f"mailto:{quote(FEEDBACK_EMAIL, safe='@+')}?{urlencode({'subject': subject, 'body': body})}"


def collect_report(
    screen_resolution: str,
    include_radio_details: bool = True,
    include_wifi: bool = True,
) -> dict[str, str]:
    memory = parse_lines(diagnostics.memory_stats())
    storage = parse_lines(diagnostics.storage_stats())
    wifi = (
        wifi_diagnostics.collect_wifi_details(
            include_radio_details=include_radio_details
        )
        if include_wifi
        else {}
    )
    battery_lines = diagnostics.battery_stats()

    try:
        load_average = ", ".join(f"{value:.2f}" for value in os.getloadavg())
    except (AttributeError, OSError):
        load_average = "Unavailable on this OS"

    battery = (
        battery_lines[0].strip().removeprefix("Battery:").strip()
        if battery_lines
        else "Unavailable"
    )
    report = {
        "Device model": diagnostics.device_model(),
        "Processor": diagnostics.processor_name(),
        "Architecture": platform.machine() or "Unavailable",
        "Physical cores": diagnostics.physical_core_count(),
        "Logical cores": str(os.cpu_count() or "Unavailable"),
        "Operating system": platform.platform(),
        "OS family": platform.system(),
        "OS release": platform.release() or "Unavailable",
        "OS version/build": platform.version() or "Unavailable",
        "Kernel architecture": platform.machine() or "Unavailable",
        "Python runtime": platform.python_version(),
        "Python implementation": platform.python_implementation(),
        "Application mode": (
            "Packaged desktop app" if getattr(sys, "frozen", False) else "Python source"
        ),
        "Application executable": Path(sys.executable).name or "Unavailable",
        "Desktop session": (
            "Wayland" if os.environ.get("WAYLAND_DISPLAY")
            else "X11" if os.environ.get("DISPLAY")
            else "Windows desktop" if platform.system() == "Windows"
            else "macOS desktop" if platform.system() == "Darwin"
            else "Not reported"
        ),
        "Hostname": socket.gethostname(),
        "Screen resolution": screen_resolution,
        **diagnostics.display_details(),
        "RAM total": memory.get("Total", "Unavailable"),
        "RAM used": memory.get("Used", "Unavailable"),
        "RAM available": memory.get(
            "Available",
            memory.get("Available (free + inactive + speculative)", "Unavailable"),
        ),
        "CPU activity": diagnostics.cpu_usage(),
        "System drive total": storage.get("System drive total", "Unavailable"),
        "System drive used": storage.get("System drive used", "Unavailable"),
        "System drive free": storage.get("System drive free", "Unavailable"),
        "System load averages (1, 5, 15 min)": load_average,
        "Running processes": diagnostics.process_count(),
        "System uptime": diagnostics.uptime(),
        "Firewall status": security_diagnostics.collect_firewall_status(),
        "Battery": battery,
        **wifi,
        "Last updated": datetime.now().astimezone().isoformat(timespec="seconds"),
    }
    ram_used = bytes_from_text(report["RAM used"])
    ram_total = bytes_from_text(report["RAM total"])
    report["RAM use percentage"] = (
        f"{100 * ram_used / ram_total:.1f}%"
        if ram_used is not None and ram_total
        else "Unavailable"
    )
    report["Hardware health assessment"] = json.dumps(
        hardware_diagnostics.evaluate_hardware_health(report),
        ensure_ascii=False,
    )
    return report


class DeviceGlanceApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("DeviceGlance")
        self.root.geometry("1200x800")
        self.root.minsize(900, 640)
        self.root.configure(bg=COLORS["background"])

        self.style = ttk.Style(root)
        self.style.theme_use("clam")
        self.style.configure(
            "Device.Horizontal.TProgressbar",
            troughcolor=COLORS["border"],
            background=COLORS["accent"],
            bordercolor=COLORS["border"],
            lightcolor=COLORS["accent"],
            darkcolor=COLORS["accent"],
            thickness=5,
        )
        self.style.configure(
            "Treeview",
            background=COLORS["panel_alt"],
            fieldbackground=COLORS["panel_alt"],
            foreground=COLORS["text"],
            bordercolor=COLORS["border"],
            lightcolor=COLORS["border"],
            darkcolor=COLORS["border"],
            rowheight=30,
            font=("Arial", 9),
        )
        self.style.map(
            "Treeview",
            background=[("selected", COLORS["accent"])],
            foreground=[("selected", COLORS["accent_text"])],
        )
        self.style.configure(
            "Treeview.Heading",
            background=COLORS["sidebar"],
            foreground=COLORS["muted"],
            bordercolor=COLORS["border"],
            relief="flat",
            font=("Arial", 8, "bold"),
        )
        self.style.map(
            "Treeview.Heading",
            background=[("active", COLORS["panel_alt"])],
            foreground=[("active", COLORS["accent"])],
        )
        self.style.configure(
            "TCombobox",
            fieldbackground=COLORS["panel_alt"],
            background=COLORS["panel_alt"],
            foreground=COLORS["text"],
            arrowcolor=COLORS["accent"],
            bordercolor=COLORS["border"],
            lightcolor=COLORS["border"],
            darkcolor=COLORS["border"],
            padding=6,
        )
        self.style.map(
            "TCombobox",
            fieldbackground=[("readonly", COLORS["panel_alt"])],
            foreground=[("readonly", COLORS["text"])],
            selectbackground=[("readonly", COLORS["panel_alt"])],
            selectforeground=[("readonly", COLORS["text"])],
        )

        self.report: dict[str, str] = {}
        self.value_widgets: dict[str, list[tk.Label]] = {}
        self.device_identity_widgets: tuple[tk.Label, tk.Label] | None = None
        self.summary_widgets: dict[str, tuple[tk.Label, tk.Label, ttk.Progressbar]] = {}
        self.overview_health_status: tk.Label | None = None
        self.overview_health_detail: tk.Label | None = None
        self.refresh_queue: queue.Queue[tuple[str, object]] = queue.Queue()
        self.wifi_details_queue: queue.Queue[tuple[str, object]] = queue.Queue()
        self.wifi_check_queue: queue.Queue[tuple[str, object]] = queue.Queue()
        self.storage_queue: queue.Queue[tuple[str, object]] = queue.Queue()
        self.hardware_probe_queue: queue.Queue[tuple[str, object]] = queue.Queue()
        self.local_ai_queue: queue.Queue[tuple[str, object]] = queue.Queue()
        self.wifi_details_button: tk.Button | None = None
        self.wifi_advanced_details: dict[str, str] = {}
        self.wifi_detail_widgets: dict[str, tk.Label] = {}
        self.storage_list: ttk.Treeview | None = None
        self.storage_status: tk.Label | None = None
        self.saved_snapshots_tree: ttk.Treeview | None = None
        self.saved_snapshot_detail: tk.Text | None = None
        self.saved_snapshots_status: tk.Label | None = None
        self.cache_folders: list[storage_cleaner.CacheFolder] = []
        self.feedback_category = tk.StringVar(value="Review")
        self.feedback_rating = tk.StringVar(value="Not rated")
        self.refreshing = False
        self.wifi_details_loading = False
        self.wifi_details_loaded = False
        self.wifi_checking = False
        self.storage_working = False
        self.hardware_probe_running = False
        self.local_ai_running = False
        self.local_ai_model_name = local_ai.MODEL_NAME
        self.hardware_probe_button: tk.Button | None = None
        self.hardware_probe_output: tk.Label | None = None
        self.local_ai_button: tk.Button | None = None
        self.local_ai_import_button: tk.Button | None = None
        self.local_ai_model_label: tk.Label | None = None
        self.local_ai_question: tk.Text | None = None
        self.local_ai_answer: tk.Text | None = None
        self.local_ai_status: tk.Label | None = None
        self.refresh_timer: str | None = None
        self.current_page = "Overview"
        self.status = tk.StringVar(value="Starting local system check…")

        self._build_layout()
        self._show_page("Overview")
        self._refresh()

    def _build_layout(self) -> None:
        self.root.columnconfigure(1, weight=1)
        self.root.rowconfigure(0, weight=1)

        self.sidebar = tk.Frame(self.root, bg=COLORS["sidebar"], width=204)
        self.sidebar.grid(row=0, column=0, sticky="ns")
        self.sidebar.grid_propagate(False)

        brand = tk.Frame(self.sidebar, bg=COLORS["sidebar"])
        brand.pack(fill="x", padx=22, pady=(27, 35))
        logo = tk.Canvas(
            brand,
            width=36,
            height=36,
            bg=COLORS["sidebar"],
            highlightthickness=0,
        )
        logo.create_oval(
            3,
            3,
            33,
            33,
            fill=COLORS["panel_alt"],
            outline=COLORS["border"],
            width=1,
        )
        logo.create_line(
            7, 19, 12, 19, 16, 12, 20, 25, 24, 17, 29, 17,
            smooth=True,
            fill=COLORS["accent"],
            width=2,
            capstyle=tk.ROUND,
            joinstyle=tk.ROUND,
        )
        logo.create_oval(26, 14, 30, 18, fill=COLORS["accent"], outline="")
        logo.pack(side="left", padx=(0, 10))
        name = tk.Frame(brand, bg=COLORS["sidebar"])
        name.pack(side="left")
        tk.Label(
            name,
            text="DEVICEGLANCE",
            bg=COLORS["sidebar"],
            fg=COLORS["text"],
            font=("Arial", 12, "bold"),
        ).pack(anchor="w")
        tk.Label(
            name,
            text="SYSTEM MONITOR",
            bg=COLORS["sidebar"],
            fg=COLORS["dim"],
            font=("Arial", 8),
        ).pack(anchor="w", pady=(3, 0))

        tk.Label(
            self.sidebar,
            text="WORKSPACE",
            bg=COLORS["sidebar"],
            fg=COLORS["dim"],
            font=("Arial", 8, "bold"),
            anchor="w",
        ).pack(fill="x", padx=23, pady=(0, 8))

        self.nav_buttons: dict[str, tk.Button] = {}
        nav_pages = (
            ("Overview", "Overview"),
            ("Hardware health", "Health checks"),
            ("Hardware", "Hardware"),
            ("Software & system", "Software & system"),
            ("Performance", "Performance"),
            ("Storage cleaner", "Storage cleaner"),
            ("Saved snapshots", "Saved snapshots"),
            ("AI assistant", "Local AI assistant"),
            ("Network", "Network"),
            ("Wi-Fi diagnostics", "Wi-Fi diagnostics"),
            ("Review & feedback", "Feedback"),
            ("Terms & privacy", "Terms & privacy"),
        )
        for page, label in nav_pages:
            button = self._button(
                self.sidebar,
                text=label,
                command=lambda selected=page: self._show_page(selected),
                variant="nav",
                anchor="w",
                padx=8,
                pady=10,
            )
            button.pack(fill="x", padx=12, pady=3)
            self.nav_buttons[page] = button

        privacy = tk.Frame(self.sidebar, bg=COLORS["sidebar"])
        privacy.pack(side="bottom", fill="x", padx=22, pady=20)
        tk.Label(
            privacy,
            text="●  READINGS STAY LOCAL",
            bg=COLORS["sidebar"],
            fg=COLORS["accent"],
            font=("Arial", 8, "bold"),
        ).pack(anchor="w")
        tk.Label(
            privacy,
            text="System readings stay on this device.",
            bg=COLORS["sidebar"],
            fg=COLORS["dim"],
            font=("Arial", 8),
            wraplength=175,
            justify="left",
        ).pack(anchor="w", pady=(7, 0))

        self.main = tk.Frame(self.root, bg=COLORS["background"])
        self.main.grid(row=0, column=1, sticky="nsew")
        self.main.columnconfigure(0, weight=1)
        self.main.rowconfigure(1, weight=1)

        topbar = tk.Frame(self.main, bg=COLORS["background"])
        topbar.grid(row=0, column=0, sticky="ew", padx=32, pady=(25, 16))
        topbar.columnconfigure(0, weight=1)
        self.page_title = tk.Label(
            topbar,
            text="Overview",
            bg=COLORS["background"],
            fg=COLORS["text"],
            font=("Arial", 23, "bold"),
        )
        self.page_title.grid(row=0, column=0, sticky="w")
        self.page_subtitle = tk.Label(
            topbar,
            text="Live hardware and system health",
            bg=COLORS["background"],
            fg=COLORS["muted"],
            font=("Arial", 10),
        )
        self.page_subtitle.grid(row=1, column=0, sticky="w", pady=(5, 0))

        actions = tk.Frame(topbar, bg=COLORS["background"])
        actions.grid(row=0, column=1, rowspan=2, sticky="e")
        self.refresh_button = self._button(
            actions,
            text="Refresh",
            command=self._refresh,
            variant="primary",
        )
        self.refresh_button.pack(side="left", padx=(0, 8))
        self._button(
            actions,
            text="Save snapshot",
            command=self._save_snapshot,
        ).pack(side="left", padx=(0, 8))
        self._button(
            actions,
            text="Export report",
            command=self._export_report,
        ).pack(side="left")

        self.page_host = tk.Frame(self.main, bg=COLORS["background"])
        self.page_host.grid(row=1, column=0, sticky="nsew", padx=32, pady=(0, 10))
        self.page_host.columnconfigure(0, weight=1)
        self.page_host.rowconfigure(0, weight=1)
        self.page_canvas = tk.Canvas(
            self.page_host,
            bg=COLORS["background"],
            highlightthickness=0,
            borderwidth=0,
        )
        self.page_canvas.grid(row=0, column=0, sticky="nsew")
        page_scrollbar = ttk.Scrollbar(
            self.page_host,
            orient="vertical",
            command=self.page_canvas.yview,
        )
        page_scrollbar.grid(row=0, column=1, sticky="ns")
        self.page_canvas.configure(yscrollcommand=page_scrollbar.set)
        self.page_container = tk.Frame(self.page_canvas, bg=COLORS["background"])
        self.page_container.columnconfigure(0, weight=1)
        self.page_container.rowconfigure(0, weight=1)
        self.page_canvas_window = self.page_canvas.create_window(
            (0, 0),
            window=self.page_container,
            anchor="nw",
        )
        self.page_container.bind(
            "<Configure>",
            lambda _event: self.page_canvas.configure(
                scrollregion=self.page_canvas.bbox("all")
            ),
        )
        self.page_canvas.bind(
            "<Configure>",
            lambda event: self.page_canvas.itemconfigure(
                self.page_canvas_window,
                width=event.width,
            ),
        )
        self.pages: dict[str, tk.Frame] = {}

        self._build_overview()
        self._build_saved_snapshots()
        self._build_local_ai_assistant()
        self._build_hardware_health()
        self._build_hardware()
        self._build_software()
        self._build_performance()
        self._build_storage_cleaner()
        self._build_network()
        self._build_wifi_diagnostics()
        self._build_feedback()
        self._build_legal()

        footer = tk.Frame(self.main, bg=COLORS["background"])
        footer.grid(row=2, column=0, sticky="ew", padx=32, pady=(0, 15))
        tk.Label(
            footer,
            textvariable=self.status,
            bg=COLORS["background"],
            fg=COLORS["dim"],
            font=("Arial", 8),
            anchor="w",
        ).pack(side="left", fill="x", expand=True)
        tk.Label(
            footer,
            text="© 2026 DEVICEGLANCE  ·  AUTO-REFRESH  ·  10 SEC",
            bg=COLORS["background"],
            fg=COLORS["dim"],
            font=("Arial", 8),
        ).pack(side="right")

    def _button(
        self,
        parent: tk.Widget,
        *,
        text: str,
        command: Callable[[], None],
        variant: str = "secondary",
        anchor: str = "center",
        padx: int = 14,
        pady: int = 8,
    ) -> tk.Button:
        is_primary = variant == "primary"
        is_nav = variant == "nav"
        base_color = (
            COLORS["accent"]
            if is_primary
            else COLORS["sidebar"]
            if is_nav
            else COLORS["panel_alt"]
        )
        foreground = (
            COLORS["accent_text"]
            if is_primary
            else COLORS["muted"]
            if is_nav
            else COLORS["text"]
        )
        hover_color = (
            "#a8ecff"
            if is_primary
            else COLORS["panel_alt"]
            if is_nav
            else COLORS["border"]
        )
        button = tk.Button(
            parent,
            text=text,
            command=command,
            bg=base_color,
            fg=foreground,
            activebackground=hover_color,
            activeforeground=foreground,
            disabledforeground=COLORS["dim"],
            bd=0,
            relief="flat",
            overrelief="flat",
            highlightthickness=1,
            highlightbackground=COLORS["accent"] if is_primary else COLORS["border"],
            highlightcolor=COLORS["accent"],
            cursor="hand2",
            font=("Arial", 9, "bold"),
            anchor=anchor,
            padx=padx,
            pady=pady,
            takefocus=True,
        )

        def on_enter(_event: object) -> None:
            if button["state"] != "disabled":
                button.configure(
                    bg=hover_color,
                    highlightbackground=COLORS["accent"],
                )

        def on_leave(_event: object) -> None:
            selected = is_nav and self.nav_buttons.get(self.current_page) is button
            button.configure(
                bg=COLORS["panel_alt"] if selected else base_color,
                fg=COLORS["accent"] if selected else foreground,
                highlightbackground=(
                    COLORS["accent"] if is_primary or selected else COLORS["border"]
                ),
            )

        button.bind("<Enter>", on_enter)
        button.bind("<Leave>", on_leave)
        button.bind(
            "<FocusIn>",
            lambda _event: button.configure(highlightbackground=COLORS["accent"]),
        )
        button.bind("<FocusOut>", on_leave)
        return button

    def _new_page(self, name: str) -> tk.Frame:
        page = tk.Frame(self.page_container, bg=COLORS["background"])
        page.grid(row=0, column=0, sticky="nsew")
        self.pages[name] = page
        return page

    def _panel(self, parent: tk.Widget, title: str) -> tk.Frame:
        panel = tk.Frame(
            parent,
            bg=COLORS["panel"],
            highlightbackground=COLORS["border"],
            highlightthickness=1,
        )
        tk.Label(
            panel,
            text=title.upper(),
            bg=COLORS["panel"],
            fg=COLORS["muted"],
            font=("Arial", 8, "bold"),
            anchor="w",
        ).pack(fill="x", padx=17, pady=(15, 8))
        return panel

    def _detail_panel(
        self,
        parent: tk.Widget,
        title: str,
        fields: list[tuple[str, str]],
    ) -> tk.Frame:
        panel = self._panel(parent, title)
        for index, (label, key) in enumerate(fields):
            row = tk.Frame(panel, bg=COLORS["panel"])
            row.pack(fill="x", padx=17, pady=(5, 7 if index == len(fields) - 1 else 2))
            tk.Label(
                row,
                text=label,
                bg=COLORS["panel"],
                fg=COLORS["dim"],
                font=("Arial", 9),
                anchor="w",
            ).pack(side="left")
            value = tk.Label(
                row,
                text="Collecting…",
                bg=COLORS["panel"],
                fg=COLORS["text"],
                font=("Arial", 9, "bold"),
                anchor="e",
                justify="right",
                wraplength=310,
            )
            value.pack(side="right", fill="x", expand=True, padx=(12, 0))
            self.value_widgets.setdefault(key, []).append(value)
        return panel

    def _metric_card(self, parent: tk.Widget, title: str, key: str, detail: str) -> tk.Frame:
        card = tk.Frame(
            parent,
            bg=COLORS["panel"],
            highlightbackground=COLORS["border"],
            highlightthickness=1,
        )
        tk.Label(
            card,
            text=title.upper(),
            bg=COLORS["panel"],
            fg=COLORS["muted"],
            font=("Arial", 8, "bold"),
            anchor="w",
        ).pack(fill="x", padx=17, pady=(15, 8))
        value = tk.Label(
            card,
            text="—",
            bg=COLORS["panel"],
            fg=COLORS["text"],
            font=("Arial", 23, "bold"),
            anchor="w",
        )
        value.pack(fill="x", padx=17)
        caption = tk.Label(
            card,
            text=detail,
            bg=COLORS["panel"],
            fg=COLORS["dim"],
            font=("Arial", 9),
            anchor="w",
        )
        caption.pack(fill="x", padx=17, pady=(3, 12))
        progress = ttk.Progressbar(
            card,
            style="Device.Horizontal.TProgressbar",
            maximum=100,
            mode="determinate",
        )
        progress.pack(fill="x", padx=17, pady=(0, 15))
        self.summary_widgets[key] = (value, caption, progress)
        return card

    def _build_overview(self) -> None:
        page = self._new_page("Overview")
        for column in range(2):
            page.columnconfigure(column, weight=1, uniform="overview")

        identity = tk.Frame(
            page,
            bg=COLORS["panel"],
            highlightbackground=COLORS["border"],
            highlightthickness=1,
        )
        identity.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 12))
        identity.columnconfigure(1, weight=1)
        illustration = tk.Canvas(
            identity,
            width=88,
            height=64,
            bg=COLORS["panel"],
            highlightthickness=0,
        )
        illustration.grid(row=0, column=0, rowspan=2, padx=(16, 12), pady=8)
        illustration.create_rectangle(
            19, 5, 69, 43, fill=COLORS["panel_alt"], outline=COLORS["accent"], width=2
        )
        illustration.create_line(
            25, 27, 33, 27, 39, 16, 47, 35, 54, 22, 63, 22,
            fill=COLORS["accent"],
            width=2,
            smooth=True,
        )
        illustration.create_polygon(
            14, 49, 74, 49, 68, 54, 20, 54, fill=COLORS["accent"], outline=COLORS["accent"]
        )
        tk.Label(
            identity,
            text="DEVICE DETECTED",
            bg=COLORS["panel"],
            fg=COLORS["muted"],
            font=("Arial", 8, "bold"),
            anchor="w",
        ).grid(row=0, column=1, sticky="sw", pady=(10, 2))
        model = tk.Label(
            identity,
            text="Detecting device…",
            bg=COLORS["panel"],
            fg=COLORS["text"],
            font=("Arial", 17, "bold"),
            anchor="w",
            wraplength=560,
        )
        model.grid(row=1, column=1, sticky="new", pady=(0, 2))
        device_name = tk.Label(
            identity,
            text="",
            bg=COLORS["panel"],
            fg=COLORS["dim"],
            font=("Arial", 9),
            anchor="w",
        )
        device_name.grid(row=2, column=1, sticky="nw", pady=(0, 10))
        self.device_identity_widgets = (model, device_name)

        self._metric_card(page, "Processor load", "CPU activity", "System-wide user + system time").grid(
            row=1, column=0, sticky="ew", padx=(0, 7), pady=(0, 12)
        )
        self._metric_card(page, "Memory in use", "RAM used", "Used / installed physical memory").grid(
            row=1, column=1, sticky="ew", padx=(7, 0), pady=(0, 12)
        )
        self._metric_card(page, "System drive", "System drive used", "Used space on the system volume").grid(
            row=2, column=0, sticky="ew", padx=(0, 7), pady=(0, 12)
        )
        self._metric_card(page, "Battery", "Battery", "Charge level and current state").grid(
            row=2, column=1, sticky="ew", padx=(7, 0), pady=(0, 12)
        )

        hardware = self._detail_panel(
            page,
            "This device",
            [
                ("Device model", "Device model"),
                ("Processor", "Processor"),
                ("Architecture", "Architecture"),
                ("Cores", "Core summary"),
                ("Operating system", "Operating system"),
                ("Device name", "Hostname"),
            ],
        )
        hardware.grid(row=4, column=0, sticky="nsew", padx=(0, 7), pady=(0, 8))
        network = self._detail_panel(
            page,
            "Network & activity",
            [
                ("Wi-Fi interface", "Wi-Fi interface"),
                ("Wi-Fi IPv4", "Wi-Fi IPv4"),
                ("System uptime", "System uptime"),
                ("Running processes", "Running processes"),
                ("Load averages", "System load averages (1, 5, 15 min)"),
            ],
        )
        network.grid(row=4, column=1, sticky="nsew", padx=(7, 0), pady=(0, 8))

        health = tk.Frame(
            page,
            bg=COLORS["panel"],
            highlightbackground=COLORS["border"],
            highlightthickness=1,
        )
        health.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(2, 12))
        health.columnconfigure(0, weight=1)
        tk.Label(
            health,
            text="DEVICE HEALTH",
            bg=COLORS["panel"],
            fg=COLORS["muted"],
            font=("Arial", 8, "bold"),
            anchor="w",
        ).grid(row=0, column=0, sticky="w", padx=17, pady=(13, 3))
        self.overview_health_status = tk.Label(
            health,
            text="Waiting for system readings…",
            bg=COLORS["panel"],
            fg=COLORS["text"],
            font=("Arial", 12, "bold"),
            anchor="w",
        )
        self.overview_health_status.grid(
            row=1, column=0, sticky="w", padx=17, pady=(0, 2)
        )
        self.overview_health_detail = tk.Label(
            health,
            text="Checks available CPU, memory, storage, and battery signals.",
            bg=COLORS["panel"],
            fg=COLORS["dim"],
            font=("Arial", 9),
            anchor="w",
            wraplength=620,
        )
        self.overview_health_detail.grid(
            row=2, column=0, sticky="w", padx=17, pady=(0, 13)
        )
        self._button(
            health,
            text="Review checks",
            command=lambda: self._show_page("Hardware health"),
            variant="primary",
        ).grid(row=1, column=1, rowspan=2, padx=16, pady=12)

    def _build_saved_snapshots(self) -> None:
        page = self._new_page("Saved snapshots")
        page.columnconfigure(0, weight=1)
        page.rowconfigure(0, weight=1)
        panel = self._panel(page, "Saved snapshots · local SQLite database")
        panel.grid(row=0, column=0, sticky="nsew")
        tk.Label(
            panel,
            text=(
                "Only reports you explicitly save are stored. Select a row to view "
                "its readings; delete saved records here. Nothing is uploaded."
            ),
            bg=COLORS["panel"],
            fg=COLORS["muted"],
            font=("Arial", 9),
            justify="left",
            anchor="w",
            wraplength=800,
        ).pack(fill="x", padx=17, pady=(0, 6))
        tk.Label(
            panel,
            text=f"Database: {snapshot_store.database_path()}",
            bg=COLORS["panel"],
            fg=COLORS["dim"],
            font=("Arial", 8),
            justify="left",
            anchor="w",
            wraplength=800,
        ).pack(fill="x", padx=17, pady=(0, 8))

        list_frame = tk.Frame(panel, bg=COLORS["panel"])
        list_frame.pack(fill="both", expand=True, padx=17, pady=(0, 10))
        list_frame.rowconfigure(0, weight=1)
        list_frame.columnconfigure(0, weight=1)
        self.saved_snapshots_tree = ttk.Treeview(
            list_frame,
            columns=("saved_at", "device_model"),
            show="headings",
            selectmode="browse",
            height=7,
        )
        self.saved_snapshots_tree.heading("saved_at", text="Saved at")
        self.saved_snapshots_tree.heading("device_model", text="Device")
        self.saved_snapshots_tree.column("saved_at", width=210, anchor="w")
        self.saved_snapshots_tree.column("device_model", width=430, anchor="w")
        self.saved_snapshots_tree.bind(
            "<<TreeviewSelect>>",
            lambda _event: self._show_selected_snapshot(),
        )
        snapshot_scrollbar = ttk.Scrollbar(
            list_frame,
            orient="vertical",
            command=self.saved_snapshots_tree.yview,
        )
        self.saved_snapshots_tree.configure(yscrollcommand=snapshot_scrollbar.set)
        self.saved_snapshots_tree.grid(row=0, column=0, sticky="nsew")
        snapshot_scrollbar.grid(row=0, column=1, sticky="ns")

        self.saved_snapshot_detail = tk.Text(
            panel,
            height=8,
            wrap="word",
            bg=COLORS["panel_alt"],
            fg=COLORS["text"],
            insertbackground=COLORS["text"],
            relief="flat",
            font=("Arial", 9),
            state="disabled",
        )
        self.saved_snapshot_detail.pack(fill="both", expand=True, padx=17, pady=(0, 8))
        self.saved_snapshots_status = tk.Label(
            panel,
            text="No saved snapshots loaded.",
            bg=COLORS["panel"],
            fg=COLORS["dim"],
            font=("Arial", 8),
            justify="left",
            anchor="w",
            wraplength=800,
        )
        self.saved_snapshots_status.pack(fill="x", padx=17, pady=(0, 8))
        actions = tk.Frame(panel, bg=COLORS["panel"])
        actions.pack(fill="x", padx=17, pady=(0, 14))
        self._button(
            actions,
            text="Refresh list",
            command=self._refresh_saved_snapshots,
        ).pack(side="left", padx=(0, 8))
        self._button(
            actions,
            text="Delete selected…",
            command=self._delete_selected_snapshot,
            variant="primary",
        ).pack(side="left")

    def _build_local_ai_assistant(self) -> None:
        page = self._new_page("AI assistant")
        page.columnconfigure(0, weight=1)
        page.rowconfigure(0, weight=1)
        panel = self._panel(page, "Local AI assistant")
        panel.grid(row=0, column=0, sticky="nsew")
        tk.Label(
            panel,
            text=(
                "Uses Ollama on this device. The default llama3.2 model or a GGUF "
                "model you import stays in Ollama's local model store. Questions "
                "and the current report go only to 127.0.0.1; no cloud AI or saved "
                "prompt history is used. Model import can use substantial disk, "
                "memory, and CPU. Verify generated advice before acting."
            ),
            bg=COLORS["panel"],
            fg=COLORS["muted"],
            font=("Arial", 9),
            justify="left",
            anchor="w",
            wraplength=800,
        ).pack(fill="x", padx=17, pady=(0, 10))
        model_row = tk.Frame(panel, bg=COLORS["panel"])
        model_row.pack(fill="x", padx=17, pady=(0, 10))
        tk.Label(
            model_row,
            text="Active local model:",
            bg=COLORS["panel"],
            fg=COLORS["muted"],
            font=("Arial", 9),
        ).pack(side="left")
        self.local_ai_model_label = tk.Label(
            model_row,
            text=self.local_ai_model_name,
            bg=COLORS["panel"],
            fg=COLORS["text"],
            font=("Arial", 9, "bold"),
            anchor="w",
        )
        self.local_ai_model_label.pack(side="left", padx=(6, 14))
        self.local_ai_import_button = self._button(
            model_row,
            text="Import GGUF model…",
            command=self._import_local_gguf,
            variant="secondary",
        )
        self.local_ai_import_button.pack(side="left")
        tk.Label(
            panel,
            text="Ask about this device report",
            bg=COLORS["panel"],
            fg=COLORS["text"],
            font=("Arial", 10, "bold"),
            anchor="w",
        ).pack(fill="x", padx=17, pady=(0, 5))
        self.local_ai_question = tk.Text(
            panel,
            height=4,
            wrap="word",
            bg=COLORS["panel_alt"],
            fg=COLORS["text"],
            insertbackground=COLORS["text"],
            relief="flat",
            font=("Arial", 10),
        )
        self.local_ai_question.pack(fill="x", padx=17, pady=(0, 9))
        self.local_ai_button = self._button(
            panel,
            text="Ask local AI",
            command=self._ask_local_ai,
            variant="primary",
        )
        self.local_ai_button.pack(anchor="w", padx=17, pady=(0, 8))
        self.local_ai_status = tk.Label(
            panel,
            text="Not asked",
            bg=COLORS["panel"],
            fg=COLORS["dim"],
            font=("Arial", 8),
            anchor="w",
            justify="left",
            wraplength=800,
        )
        self.local_ai_status.pack(fill="x", padx=17, pady=(0, 8))
        self.local_ai_answer = tk.Text(
            panel,
            height=14,
            wrap="word",
            bg=COLORS["panel_alt"],
            fg=COLORS["text"],
            insertbackground=COLORS["text"],
            relief="flat",
            font=("Arial", 9),
            state="disabled",
        )
        self.local_ai_answer.pack(fill="both", expand=True, padx=17, pady=(0, 14))

    def _build_hardware(self) -> None:
        page = self._new_page("Hardware")
        for column in range(2):
            page.columnconfigure(column, weight=1, uniform="hardware")
        self._detail_panel(
            page,
            "Processor & device",
            [
                ("Device model", "Device model"),
                ("Processor", "Processor"),
                ("Architecture", "Architecture"),
                ("Physical cores", "Physical cores"),
                ("Logical cores", "Logical cores"),
                ("Hostname", "Hostname"),
                ("Screen resolution", "Screen resolution"),
            ],
        ).grid(row=0, column=0, sticky="nsew", padx=(0, 7), pady=(0, 12))
        self._detail_panel(
            page,
            "Memory & storage",
            [
                ("Installed RAM", "RAM total"),
                ("RAM in use", "RAM used"),
                ("RAM available", "RAM available"),
                ("System drive total", "System drive total"),
                ("System drive used", "System drive used"),
                ("System drive free", "System drive free"),
            ],
        ).grid(row=0, column=1, sticky="nsew", padx=(7, 0), pady=(0, 12))
        self._detail_panel(
            page,
            "Display",
            [
                ("Connected display count", "Display count"),
                ("Connected displays", "Connected displays"),
                ("Graphics adapters", "Graphics adapters"),
                ("Native pixel resolution", "Native pixel resolution"),
                ("Refresh rate", "Display refresh rate"),
                ("Frame period", "Display frame period (ms)"),
                ("Screen type", "Screen type"),
                ("Peak brightness", "Peak brightness (nits)"),
                ("Pixel response time", "Pixel response time (ms)"),
            ],
        ).grid(row=1, column=0, columnspan=2, sticky="ew", pady=(0, 12))

    def _build_software(self) -> None:
        page = self._new_page("Software & system")
        for column in range(2):
            page.columnconfigure(column, weight=1, uniform="software")
        self._detail_panel(
            page,
            "Operating system",
            [
                ("Operating system", "Operating system"),
                ("OS family", "OS family"),
                ("Release", "OS release"),
                ("Version / build", "OS version/build"),
                ("Kernel architecture", "Kernel architecture"),
                ("Desktop session", "Desktop session"),
            ],
        ).grid(row=0, column=0, sticky="nsew", padx=(0, 7), pady=(0, 12))
        self._detail_panel(
            page,
            "Application runtime",
            [
                ("Application mode", "Application mode"),
                ("Executable", "Application executable"),
                ("Python implementation", "Python implementation"),
                ("Python version", "Python runtime"),
                ("Device hostname", "Hostname"),
                ("Last system scan", "Last updated"),
            ],
        ).grid(row=0, column=1, sticky="nsew", padx=(7, 0), pady=(0, 12))
        self._detail_panel(
            page,
            "System activity",
            [
                ("Running processes", "Running processes"),
                ("System uptime", "System uptime"),
                ("System load averages (1, 5, 15 min)", "System load averages (1, 5, 15 min)"),
                ("CPU activity", "CPU activity"),
                ("Memory use", "RAM use percentage"),
                ("System drive used", "System drive used"),
                ("Built-in firewall", "Firewall status"),
            ],
        ).grid(row=1, column=0, columnspan=2, sticky="ew", pady=(0, 12))
        tk.Label(
            page,
            text=(
                "Firewall status is read-only. DeviceGlance does not change firewall "
                "rules, inspect private app data, or guarantee protection; keep your "
                "operating system and security software up to date."
            ),
            bg=COLORS["background"],
            fg=COLORS["dim"],
            font=("Arial", 8),
            justify="left",
            anchor="w",
            wraplength=800,
        ).grid(row=2, column=0, columnspan=2, sticky="ew", pady=(0, 12))

    def _build_storage_cleaner(self) -> None:
        page = self._new_page("Storage cleaner")
        page.columnconfigure(0, weight=1)
        page.rowconfigure(0, weight=1)
        panel = self._panel(page, "Review user cache usage")
        panel.grid(row=0, column=0, sticky="nsew")
        tk.Label(
            panel,
            text=(
                "Shows the largest user-level application cache folders found on this device. "
                "Select folders to clear; DeviceGlance never removes documents, downloads, "
                "or general system files."
            ),
            bg=COLORS["panel"],
            fg=COLORS["muted"],
            font=("Arial", 9),
            justify="left",
            anchor="w",
            wraplength=800,
        ).pack(fill="x", padx=17, pady=(0, 12))

        list_frame = tk.Frame(panel, bg=COLORS["panel"])
        list_frame.pack(fill="both", expand=True, padx=17, pady=(0, 10))
        list_frame.rowconfigure(0, weight=1)
        list_frame.columnconfigure(0, weight=1)
        self.storage_list = ttk.Treeview(
            list_frame,
            columns=("size", "location"),
            show="tree headings",
            selectmode="extended",
            height=12,
        )
        self.storage_list.heading("#0", text="Cache folder")
        self.storage_list.heading("size", text="Space used")
        self.storage_list.heading("location", text="Cache area")
        self.storage_list.column("#0", width=230, anchor="w")
        self.storage_list.column("size", width=110, anchor="e")
        self.storage_list.column("location", width=430, anchor="w")
        storage_scrollbar = ttk.Scrollbar(
            list_frame,
            orient="vertical",
            command=self.storage_list.yview,
        )
        self.storage_list.configure(yscrollcommand=storage_scrollbar.set)
        self.storage_list.grid(row=0, column=0, sticky="nsew")
        storage_scrollbar.grid(row=0, column=1, sticky="ns")

        self.storage_status = tk.Label(
            panel,
            text="Scan to find user cache folders and see what's using space.",
            bg=COLORS["panel"],
            fg=COLORS["dim"],
            font=("Arial", 9),
            justify="left",
            anchor="w",
            wraplength=800,
        )
        self.storage_status.pack(fill="x", padx=17, pady=(0, 12))

        actions = tk.Frame(panel, bg=COLORS["panel"])
        actions.pack(fill="x", padx=17, pady=(0, 14))
        self._button(
            actions,
            text="Scan caches",
            command=self._scan_cache_folders,
        ).pack(side="left", padx=(0, 8))
        self._button(
            actions,
            text="Clear selected",
            command=lambda: self._clear_cache_folders(all_folders=False),
        ).pack(side="left", padx=(0, 8))
        self._button(
            actions,
            text="Clear all listed caches…",
            command=lambda: self._clear_cache_folders(all_folders=True),
            variant="primary",
        ).pack(side="left")

    def _build_hardware_health(self) -> None:
        page = self._new_page("Hardware health")
        page.columnconfigure(0, weight=1)
        panel = self._panel(page, "Read-only device health screening")
        panel.grid(row=0, column=0, sticky="new")
        self.hardware_health_status = tk.Label(
            panel,
            text="Waiting for system readings…",
            bg=COLORS["panel"],
            fg=COLORS["text"],
            font=("Arial", 15, "bold"),
            anchor="w",
        )
        self.hardware_health_status.pack(fill="x", padx=17, pady=(0, 8))
        self.hardware_health_findings = tk.Label(
            panel,
            text="",
            bg=COLORS["panel"],
            fg=COLORS["muted"],
            font=("Arial", 9),
            justify="left",
            anchor="w",
            wraplength=790,
        )
        self.hardware_health_findings.pack(fill="x", padx=17, pady=(0, 10))
        self.hardware_health_scope = tk.Label(
            panel,
            text="This check uses only system readings that are available on this device.",
            bg=COLORS["panel"],
            fg=COLORS["dim"],
            font=("Arial", 8),
            justify="left",
            anchor="w",
            wraplength=790,
        )
        self.hardware_health_scope.pack(fill="x", padx=17, pady=(0, 12))
        tk.Label(
            panel,
            text=(
                "Optional terminal probes use read-only OS interfaces and never "
                "request administrator access. Results depend on available sensors "
                "and system providers."
            ),
            bg=COLORS["panel"],
            fg=COLORS["dim"],
            font=("Arial", 8),
            justify="left",
            anchor="w",
            wraplength=790,
        ).pack(fill="x", padx=17, pady=(0, 8))
        self.hardware_probe_button = self._button(
            panel,
            text="Run deeper read-only hardware scan",
            command=self._run_extended_hardware_scan,
        )
        self.hardware_probe_button.pack(anchor="w", padx=17, pady=(0, 8))
        self.hardware_probe_output = tk.Label(
            panel,
            text="Additional terminal probes have not been run.",
            bg=COLORS["panel"],
            fg=COLORS["muted"],
            font=("Arial", 9),
            justify="left",
            anchor="w",
            wraplength=790,
        )
        self.hardware_probe_output.pack(fill="x", padx=17, pady=(0, 12))
        self._button(
            panel,
            text="Search the web for model-specific support",
            command=self._search_hardware_help,
        ).pack(anchor="w", padx=17, pady=(0, 14))

    def _run_extended_hardware_scan(self) -> None:
        if self.hardware_probe_running:
            return
        if not messagebox.askyesno(
            "Allow extended hardware scan?",
            (
                "DeviceGlance will query additional hardware and sensor details "
                "using read-only operating-system tools. It will not read personal "
                "files, change settings, transmit data, or request administrator access. "
                "Some protected readings may still be unavailable.\n\nContinue?"
            ),
            parent=self.root,
        ):
            return

        self.hardware_probe_running = True
        if self.hardware_probe_button:
            self.hardware_probe_button.configure(
                state="disabled",
                text="Scanning available sensors…",
            )
        if self.hardware_probe_output:
            self.hardware_probe_output.configure(
                text="Running read-only OS and terminal probes; no administrator access is requested."
            )

        def worker() -> None:
            try:
                details = hardware_diagnostics.collect_extended_hardware_details()
            except (OSError, RuntimeError, TypeError, ValueError) as exc:
                self.hardware_probe_queue.put(("error", str(exc)))
                return
            self.hardware_probe_queue.put(("details", details))

        threading.Thread(target=worker, daemon=True).start()
        self.root.after(120, self._poll_extended_hardware_scan)

    def _poll_extended_hardware_scan(self) -> None:
        try:
            kind, payload = self.hardware_probe_queue.get_nowait()
        except queue.Empty:
            self.root.after(120, self._poll_extended_hardware_scan)
            return

        self.hardware_probe_running = False
        if self.hardware_probe_button:
            self.hardware_probe_button.configure(
                state="normal",
                text="Run deeper read-only hardware scan",
            )
        if not self.hardware_probe_output:
            return
        if kind == "error":
            self.hardware_probe_output.configure(
                text=f"Read-only hardware scan failed: {payload}"
            )
            self.status.set("Extended hardware scan failed.")
            return
        if not isinstance(payload, dict) or not all(
            isinstance(key, str) and isinstance(value, str)
            for key, value in payload.items()
        ):
            self.hardware_probe_output.configure(
                text="The extended scan returned invalid data."
            )
            self.status.set("Extended hardware scan returned invalid data.")
            return

        self.hardware_probe_output.configure(
            text="\n".join(f"{key}: {value}" for key, value in payload.items())
            or "No additional hardware details were reported."
        )
        self.status.set("Extended hardware scan completed locally.")

    def _build_performance(self) -> None:
        page = self._new_page("Performance")
        for column in range(2):
            page.columnconfigure(column, weight=1, uniform="performance")
        self._detail_panel(
            page,
            "Live performance",
            [
                ("CPU activity", "CPU activity"),
                ("Memory in use", "RAM used"),
                ("Memory use", "RAM use percentage"),
                ("Installed RAM", "RAM total"),
                ("Available RAM", "RAM available"),
                ("System load averages (1, 5, 15 min)", "System load averages (1, 5, 15 min)"),
            ],
        ).grid(row=0, column=0, sticky="nsew", padx=(0, 7), pady=(0, 12))
        self._detail_panel(
            page,
            "System status",
            [
                ("Running processes", "Running processes"),
                ("System uptime", "System uptime"),
                ("Python runtime", "Python runtime"),
                ("Last updated", "Last updated"),
            ],
        ).grid(row=0, column=1, sticky="nsew", padx=(7, 0), pady=(0, 12))

    def _build_network(self) -> None:
        page = self._new_page("Network")
        for column in range(2):
            page.columnconfigure(column, weight=1, uniform="network")
        self._detail_panel(
            page,
            "Wi-Fi connection",
            [
                ("Interface", "Wi-Fi interface"),
                ("Private IPv4 address", "Wi-Fi IPv4"),
                ("Hostname", "Hostname"),
            ],
        ).grid(row=0, column=0, sticky="nsew", padx=(0, 7), pady=(0, 12))
        self._detail_panel(
            page,
            "Device status",
            [
                ("Battery", "Battery"),
                ("System uptime", "System uptime"),
                ("Operating system", "Operating system"),
                ("Last updated", "Last updated"),
            ],
        ).grid(row=0, column=1, sticky="nsew", padx=(7, 0), pady=(0, 12))

        copy_panel = self._panel(page, "Quick action")
        tk.Label(
            copy_panel,
            text="Copy the private Wi-Fi IPv4 address for troubleshooting.",
            bg=COLORS["panel"],
            fg=COLORS["muted"],
            font=("Arial", 9),
            anchor="w",
        ).pack(side="left", padx=17, pady=13)
        self._button(
            copy_panel,
            text="Copy IP",
            command=self._copy_ip,
        ).pack(side="right", padx=14, pady=9)
        copy_panel.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(4, 0))

    def _build_wifi_diagnostics(self) -> None:
        page = self._new_page("Wi-Fi diagnostics")
        page.columnconfigure(0, weight=1, uniform="wifi")
        page.columnconfigure(1, weight=1, uniform="wifi")
        page.rowconfigure(0, weight=1)

        details_panel = self._panel(page, "Advanced connection settings")
        wifi_fields = (
            ("Interface", "Wi-Fi interface"),
            ("Network name (SSID)", "Wi-Fi SSID"),
            ("Access point (BSSID)", "Wi-Fi BSSID"),
            ("Security", "Wi-Fi security"),
            ("Cipher", "Wi-Fi cipher"),
            ("Radio mode", "Wi-Fi mode"),
            ("Connection status", "Wi-Fi connection status"),
            ("Channel", "Wi-Fi channel"),
            ("Frequency", "Wi-Fi frequency"),
            ("Signal", "Wi-Fi signal"),
            ("Signal / noise", "Wi-Fi signal / noise"),
            ("Link rate", "Wi-Fi link rate"),
            ("Receive rate", "Wi-Fi receive rate"),
            ("Transmit rate", "Wi-Fi transmit rate"),
            ("Transmit power", "Wi-Fi transmit power"),
            ("Adapter", "Wi-Fi adapter"),
            ("Adapter MAC", "Wi-Fi adapter MAC"),
            ("Supported modes", "Wi-Fi supported modes"),
            ("Local IPv4", "Wi-Fi IPv4"),
            ("Default gateway", "Wi-Fi gateway"),
            ("DNS servers", "Wi-Fi DNS servers"),
        )
        for label, key in wifi_fields:
            row = tk.Frame(details_panel, bg=COLORS["panel"])
            row.pack(fill="x", padx=17, pady=3)
            tk.Label(
                row,
                text=label,
                bg=COLORS["panel"],
                fg=COLORS["dim"],
                font=("Arial", 8),
                anchor="w",
            ).pack(side="left")
            value = tk.Label(
                row,
                text="Collecting…",
                bg=COLORS["panel"],
                fg=COLORS["text"],
                font=("Arial", 8, "bold"),
                anchor="e",
                justify="right",
                wraplength=230,
            )
            value.pack(side="right", fill="x", expand=True, padx=(10, 0))
            self.wifi_detail_widgets[key] = value
        tk.Label(
            details_panel,
            text=(
                "Wi-Fi connection details update at startup or when you select "
                "Refresh. Periodic system scans skip Wi-Fi; radio details and "
                "diagnostic tests run only when requested."
            ),
            bg=COLORS["panel"],
            fg=COLORS["dim"],
            font=("Arial", 8),
            justify="left",
            anchor="w",
            wraplength=300,
        ).pack(fill="x", padx=17, pady=(8, 0))
        self.wifi_details_button = self._button(
            details_panel,
            text="Refresh Wi-Fi details",
            command=lambda: self._load_wifi_details(force=True),
        )
        self.wifi_details_button.pack(anchor="w", padx=17, pady=(10, 12))
        details_panel.grid(row=0, column=0, sticky="nsew", padx=(0, 7), pady=(0, 12))

        checks_panel = self._panel(page, "Connection tests")
        tk.Label(
            checks_panel,
            text="Checks the adapter, Wi-Fi association, local IP, router, DNS, and internet reachability. It makes one DNS lookup and a single connection attempt to 1.1.1.1:443; it sends no credentials or other data.",
            bg=COLORS["panel"],
            fg=COLORS["muted"],
            font=("Arial", 9),
            justify="left",
            wraplength=390,
        ).pack(fill="x", padx=17, pady=(0, 10))
        self.wifi_check_button = self._button(
            checks_panel,
            text="Run Wi-Fi tests",
            command=self._run_wifi_tests,
            variant="primary",
        )
        self.wifi_check_button.pack(anchor="w", padx=17, pady=(0, 10))
        self.wifi_check_output = tk.Label(
            checks_panel,
            text="Run the checks to see results.",
            bg=COLORS["panel"],
            fg=COLORS["text"],
            font=("Menlo", 8),
            justify="left",
            anchor="nw",
            wraplength=400,
        )
        self.wifi_check_output.pack(fill="both", expand=True, padx=17, pady=(0, 10))
        self._button(
            checks_panel,
            text="Open Wi-Fi settings",
            command=self._open_wifi_settings,
        ).pack(anchor="w", padx=17, pady=(0, 13))
        checks_panel.grid(row=0, column=1, sticky="nsew", padx=(7, 0), pady=(0, 12))

        recommendations_panel = self._panel(page, "Recommended fixes")
        self.wifi_recommendations = tk.Label(
            recommendations_panel,
            text="Run Wi-Fi tests for recommendations tailored to this connection.",
            bg=COLORS["panel"],
            fg=COLORS["muted"],
            font=("Arial", 9),
            justify="left",
            anchor="w",
            wraplength=870,
        )
        self.wifi_recommendations.pack(fill="x", padx=17, pady=(0, 14))
        recommendations_panel.grid(
            row=1, column=0, columnspan=2, sticky="ew", pady=(0, 0)
        )

    def _build_feedback(self) -> None:
        page = self._new_page("Review & feedback")
        page.columnconfigure(0, weight=1)
        panel = self._panel(page, "Send a review or feedback")
        panel.grid(row=0, column=0, sticky="new")

        tk.Label(
            panel,
            text="Send feedback to",
            bg=COLORS["panel"],
            fg=COLORS["muted"],
            font=("Arial", 9),
            anchor="w",
        ).pack(fill="x", padx=18, pady=(0, 5))
        tk.Label(
            panel,
            text=FEEDBACK_EMAIL,
            bg=COLORS["panel"],
            fg=COLORS["accent"],
            font=("Arial", 11, "bold"),
            anchor="w",
        ).pack(fill="x", padx=18, pady=(0, 13))

        form_row = tk.Frame(panel, bg=COLORS["panel"])
        form_row.pack(fill="x", padx=18, pady=(0, 13))
        tk.Label(
            form_row,
            text="Feedback type",
            bg=COLORS["panel"],
            fg=COLORS["muted"],
            font=("Arial", 9),
        ).pack(side="left")
        ttk.Combobox(
            form_row,
            textvariable=self.feedback_category,
            values=("Review", "Bug report", "Feature request", "General feedback"),
            state="readonly",
            width=22,
        ).pack(side="left", padx=(9, 22))
        tk.Label(
            form_row,
            text="Rating",
            bg=COLORS["panel"],
            fg=COLORS["muted"],
            font=("Arial", 9),
        ).pack(side="left")
        ttk.Combobox(
            form_row,
            textvariable=self.feedback_rating,
            values=("Not rated", "1 / 5", "2 / 5", "3 / 5", "4 / 5", "5 / 5"),
            state="readonly",
            width=12,
        ).pack(side="left", padx=(9, 0))

        tk.Label(
            panel,
            text="Message",
            bg=COLORS["panel"],
            fg=COLORS["muted"],
            font=("Arial", 9),
            anchor="w",
        ).pack(fill="x", padx=18, pady=(0, 5))
        self.feedback_message = tk.Text(
            panel,
            height=9,
            wrap="word",
            bg=COLORS["panel_alt"],
            fg=COLORS["text"],
            insertbackground=COLORS["text"],
            relief="flat",
            font=("Arial", 10),
        )
        self.feedback_message.pack(fill="both", expand=True, padx=18, pady=(0, 13))

        self._button(
            panel,
            text="Open email draft",
            command=self._send_feedback,
            variant="primary",
        ).pack(anchor="w", padx=18, pady=(0, 10))
        tk.Label(
            panel,
            text="Feedback stays on this device until you choose to send it. The app opens your email client with a draft addressed to neelninja777@gmail.com.",
            bg=COLORS["panel"],
            fg=COLORS["dim"],
            font=("Arial", 8),
            justify="left",
            wraplength=800,
        ).pack(fill="x", padx=18, pady=(0, 17))

    def _build_legal(self) -> None:
        page = self._new_page("Terms & privacy")
        page.columnconfigure(0, weight=1)
        page.rowconfigure(0, weight=1)
        panel = self._panel(page, "Terms & conditions and privacy policy")
        panel.grid(row=0, column=0, sticky="nsew")

        content_frame = tk.Frame(panel, bg=COLORS["panel"])
        content_frame.pack(fill="both", expand=True, padx=14, pady=(0, 14))
        content_frame.columnconfigure(0, weight=1)
        content_frame.rowconfigure(0, weight=1)
        content = tk.Text(
            content_frame,
            wrap="word",
            bg=COLORS["panel"],
            fg=COLORS["text"],
            insertbackground=COLORS["text"],
            relief="flat",
            font=("Arial", 9),
            padx=4,
            pady=4,
        )
        scrollbar = ttk.Scrollbar(
            content_frame,
            orient="vertical",
            command=content.yview,
        )
        content.configure(yscrollcommand=scrollbar.set)
        content.insert("1.0", f"{LEGAL_TERMS}\n\n{'-' * 72}\n\n{LEGAL_PRIVACY}")
        content.tag_configure(
            "heading",
            foreground=COLORS["accent"],
            font=("Arial", 12, "bold"),
        )
        for heading in ("TERMS & CONDITIONS", "PRIVACY POLICY"):
            start = content.search(heading, "1.0", stopindex="end")
            if start:
                content.tag_add("heading", start, f"{start}+{len(heading)}c")
        content.configure(state="disabled")
        content.grid(row=0, column=0, sticky="nsew")
        scrollbar.grid(row=0, column=1, sticky="ns")

    def _show_page(self, name: str) -> None:
        self.current_page = name
        for page_name, page in self.pages.items():
            if page_name == name:
                page.grid()
            else:
                page.grid_remove()
        self.pages[name].tkraise()
        self.page_canvas.yview_moveto(0)
        subtitles = {
            "Overview": "Live hardware and system health",
            "Hardware health": "Available health signals and safe next steps",
            "Hardware": "Processor, memory, storage, and device identity",
            "Software & system": "Operating system, runtime, configuration, and activity",
            "Performance": "System-wide activity and resource use",
            "Storage cleaner": "Review cache folders before removing them",
            "Saved snapshots": "Reports you chose to save in the local database",
            "AI assistant": "Optional current-report help from a local model",
            "Network": "Local Wi-Fi details and connection status",
            "Wi-Fi diagnostics": "Advanced radio details, safe tests, and recommended fixes",
            "Review & feedback": "Send feedback to neelninja777@gmail.com",
            "Terms & privacy": "How DeviceGlance works and handles your information",
        }
        self.page_title.configure(text=name)
        self.page_subtitle.configure(text=subtitles[name])
        if name == "Saved snapshots":
            self._refresh_saved_snapshots()
        for page, button in self.nav_buttons.items():
            active = page == name
            button.configure(
                bg=COLORS["panel_alt"] if active else COLORS["sidebar"],
                fg=COLORS["accent"] if active else COLORS["muted"],
                activebackground=COLORS["panel_alt"],
                activeforeground=COLORS["accent"],
            )
    def _open_wifi_settings(self) -> None:
        system = platform.system()
        if system == "Darwin":
            command = ["open", "x-apple.systempreferences:com.apple.wifi"]
        elif system == "Windows":
            command = ["explorer.exe", "ms-settings:network-wifi"]
        else:
            command = None
            for candidate in (
                "nm-connection-editor",
                "gnome-control-center",
                "systemsettings",
            ):
                if shutil.which(candidate):
                    command = (
                        [candidate, "wifi"]
                        if candidate == "gnome-control-center"
                        else [candidate]
                    )
                    break
            if command is None:
                self.status.set(
                    "Open Wi-Fi settings from your desktop's system settings."
                )
                return

        try:
            subprocess.Popen(
                command,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError as exc:
            self.status.set(f"Could not open Wi-Fi settings: {exc}")
            return
        self.status.set("Opened the operating system's Wi-Fi settings.")

    def _send_feedback(self) -> None:
        message = self.feedback_message.get("1.0", "end-1c").strip()
        if not message:
            self.status.set("Write a message before opening the email draft.")
            return
        if len(message) > 5000:
            self.status.set("Feedback must be 5,000 characters or fewer.")
            return

        category = self.feedback_category.get()
        rating = self.feedback_rating.get()
        mailto = feedback_mailto(category, rating, message)
        try:
            opened = webbrowser.open(mailto)
        except (OSError, webbrowser.Error) as exc:
            self.status.set(f"Could not open the email client: {exc}")
            return
        if not opened:
            self.status.set("Could not open an email client for the draft.")
            return
        self.status.set("Email draft opened; review it and send it from your email client.")

    def _run_wifi_tests(self) -> None:
        if self.wifi_checking:
            return
        if not self.report:
            self.status.set("Wait for the first system scan before running Wi-Fi tests.")
            return

        self.wifi_checking = True
        self.wifi_check_button.configure(state="disabled", text="Testing…")
        self.wifi_check_output.configure(text="Running local Wi-Fi checks…")
        self.wifi_recommendations.configure(text="Building recommendations…")
        report = dict(self.report)

        def worker() -> None:
            try:
                result = wifi_diagnostics.run_wifi_diagnostics(report)
            except (OSError, RuntimeError, TypeError, ValueError) as exc:
                self.wifi_check_queue.put(("error", str(exc)))
                return
            self.wifi_check_queue.put(("result", result))

        threading.Thread(target=worker, daemon=True).start()
        self.root.after(120, self._poll_wifi_tests)

    def _poll_wifi_tests(self) -> None:
        try:
            kind, payload = self.wifi_check_queue.get_nowait()
        except queue.Empty:
            self.root.after(120, self._poll_wifi_tests)
            return

        self.wifi_checking = False
        self.wifi_check_button.configure(state="normal", text="Run Wi-Fi tests")
        if kind == "error":
            self.wifi_check_output.configure(text=f"Wi-Fi checks failed: {payload}")
            self.wifi_recommendations.configure(text="Review the error above, then try again.")
            self.status.set("Wi-Fi diagnostic checks failed.")
            return
        if not isinstance(payload, dict):
            self.wifi_check_output.configure(text="Wi-Fi checks returned an invalid result.")
            self.wifi_recommendations.configure(text="Try running the checks again.")
            self.status.set("Wi-Fi diagnostic checks returned invalid data.")
            return

        checks = payload.get("checks")
        recommendations = payload.get("recommendations")
        if not isinstance(checks, list) or not isinstance(recommendations, list):
            self.wifi_check_output.configure(text="Wi-Fi checks returned an invalid result.")
            self.wifi_recommendations.configure(text="Try running the checks again.")
            self.status.set("Wi-Fi diagnostic checks returned invalid data.")
            return

        lines: list[str] = []
        for check in checks:
            if not isinstance(check, dict):
                continue
            status = check.get("status", "CHECK")
            name = check.get("name", "Wi-Fi test")
            detail = check.get("detail", "")
            lines.append(f"[{status}] {name}: {detail}")
        self.wifi_check_output.configure(text="\n".join(lines))
        self.wifi_recommendations.configure(
            text="\n".join(f"- {item}" for item in recommendations)
        )
        self.status.set("Wi-Fi diagnostic checks completed locally.")

    def _refresh(self, refresh_wifi: bool = True) -> None:
        if self.refreshing:
            return
        if self.refresh_timer is not None:
            self.root.after_cancel(self.refresh_timer)
            self.refresh_timer = None

        self.refreshing = True
        self.refresh_button.configure(state="disabled", text="Scanning…")
        self.status.set("Reading system metrics locally…")
        screen_resolution = (
            f"{self.root.winfo_screenwidth()} × {self.root.winfo_screenheight()} px"
        )

        def worker() -> None:
            try:
                report = collect_report(
                    screen_resolution,
                    include_radio_details=False,
                    include_wifi=refresh_wifi,
                )
            except (AttributeError, OSError, RuntimeError, TypeError, ValueError) as exc:
                self.refresh_queue.put(("error", str(exc)))
                return
            self.refresh_queue.put(("report", report))

        threading.Thread(target=worker, daemon=True).start()
        self.root.after(120, self._poll_refresh)

    def _poll_refresh(self) -> None:
        try:
            kind, payload = self.refresh_queue.get_nowait()
        except queue.Empty:
            self.root.after(120, self._poll_refresh)
            return

        self.refreshing = False
        self.refresh_button.configure(state="normal", text="Refresh")
        if kind == "error":
            self.status.set(f"Refresh failed: {payload}")
            self.refresh_timer = self.root.after(
                REFRESH_MS, lambda: self._refresh(refresh_wifi=False)
            )
            return

        if isinstance(payload, dict):
            for key, value in self.report.items():
                if key.startswith("Wi-Fi ") and key not in payload:
                    payload[key] = value
        self.report = payload  # type: ignore[assignment]
        for key, value in self.wifi_advanced_details.items():
            if self.report.get(key) == "Open Wi-Fi diagnostics to load":
                self.report[key] = value
        self._render_report()
        self.status.set(f"Updated locally at {datetime.now().astimezone().strftime('%H:%M:%S')}")
        self.refresh_timer = self.root.after(
            REFRESH_MS, lambda: self._refresh(refresh_wifi=False)
        )
    def _load_wifi_details(self, force: bool = False) -> None:
        if self.wifi_details_loading or (self.wifi_details_loaded and not force):
            return

        self.wifi_details_loading = True
        if self.wifi_details_button:
            self.wifi_details_button.configure(state="disabled", text="Loading details…")
        self.status.set("Loading advanced Wi-Fi radio details…")

        def worker() -> None:
            try:
                details = wifi_diagnostics.collect_wifi_details()
            except (OSError, RuntimeError, TypeError, ValueError) as exc:
                self.wifi_details_queue.put(("error", str(exc)))
                return
            self.wifi_details_queue.put(("details", details))

        threading.Thread(target=worker, daemon=True).start()
        self.root.after(120, self._poll_wifi_details)

    def _poll_wifi_details(self) -> None:
        try:
            kind, payload = self.wifi_details_queue.get_nowait()
        except queue.Empty:
            self.root.after(120, self._poll_wifi_details)
            return

        self.wifi_details_loading = False
        if self.wifi_details_button:
            self.wifi_details_button.configure(
                state="normal",
                text="Refresh Wi-Fi details" if self.wifi_details_loaded else "Load Wi-Fi details",
            )
        if kind == "error":
            self.status.set(f"Advanced Wi-Fi details failed: {payload}")
            return
        if not isinstance(payload, dict):
            self.status.set("Advanced Wi-Fi details returned invalid data.")
            return

        self.report.update(payload)
        self.wifi_advanced_details = {
            key: value
            for key, value in payload.items()
            if isinstance(key, str) and isinstance(value, str)
        }
        self.wifi_details_loaded = True
        if self.wifi_details_button:
            self.wifi_details_button.configure(text="Refresh Wi-Fi details")
        self._render_report()
        self.status.set("Advanced Wi-Fi details loaded locally.")

    def _scan_cache_folders(self) -> None:
        if self.storage_working:
            return
        self.storage_working = True
        self.storage_status.configure(text="Scanning known user cache folders…")

        def worker() -> None:
            try:
                folders = storage_cleaner.scan_cache_folders()
            except OSError as exc:
                self.storage_queue.put(("error", str(exc)))
                return
            self.storage_queue.put(("scan", folders))

        threading.Thread(target=worker, daemon=True).start()
        self.root.after(120, self._poll_storage)

    def _clear_cache_folders(self, *, all_folders: bool) -> None:
        if self.storage_working:
            return
        if all_folders:
            selected = list(self.cache_folders)
        else:
            selected = []
            if self.storage_list is not None:
                selected = [
                    self.cache_folders[int(item)]
                    for item in self.storage_list.selection()
                    if item.isdigit() and int(item) < len(self.cache_folders)
                ]
        if not selected:
            messagebox.showinfo(
                "No cache folders selected",
                "Scan first, then select one or more cache folders to clear.",
                parent=self.root,
            )
            return

        estimate = sum(folder.size_bytes for folder in selected)
        names = "\n".join(f"• {folder.name}" for folder in selected[:8])
        if len(selected) > 8:
            names += f"\n…and {len(selected) - 8} more"
        confirmed = messagebox.askyesno(
            "Confirm cache cleanup",
            (
                f"Remove the contents of {len(selected)} selected cache folder(s) "
                f"(about {storage_cleaner.format_size(estimate)})?\n\n"
                f"{names}\n\n"
                "This cannot be undone. Apps may recreate cache data."
            ),
            icon="warning",
            parent=self.root,
        )
        if not confirmed:
            return

        self.storage_working = True
        self.storage_status.configure(text="Clearing selected cache contents…")

        def worker() -> None:
            try:
                removed, errors = storage_cleaner.clear_cache_folders(selected)
                folders = storage_cleaner.scan_cache_folders()
            except OSError as exc:
                self.storage_queue.put(("error", str(exc)))
                return
            self.storage_queue.put(("cleared", (removed, errors, folders)))

        threading.Thread(target=worker, daemon=True).start()
        self.root.after(120, self._poll_storage)

    def _poll_storage(self) -> None:
        try:
            kind, payload = self.storage_queue.get_nowait()
        except queue.Empty:
            self.root.after(120, self._poll_storage)
            return

        self.storage_working = False
        if kind == "error":
            self.storage_status.configure(text=f"Storage operation failed: {payload}")
            self.status.set("Storage operation failed.")
            return
        if kind == "scan":
            self.cache_folders = payload  # type: ignore[assignment]
            self._render_cache_folders()
            total = sum(folder.size_bytes for folder in self.cache_folders)
            self.storage_status.configure(
                text=(
                    f"Found {len(self.cache_folders)} cache folder(s), "
                    f"using about {storage_cleaner.format_size(total)}."
                    if self.cache_folders
                    else "No non-empty folders were found in the recognized cache locations."
                )
            )
            return
        if kind == "cleared":
            removed, errors, folders = payload  # type: ignore[misc]
            self.cache_folders = folders
            self._render_cache_folders()
            status = f"Removed about {storage_cleaner.format_size(removed)} of cache data."
            if errors:
                status += f" {len(errors)} item(s) could not be removed."
                self.status.set("Cache cleanup finished with errors.")
                self.storage_status.configure(text=f"{status} First error: {errors[0]}")
            else:
                self.status.set("Cache cleanup completed.")
                self.storage_status.configure(text=status)

    def _render_cache_folders(self) -> None:
        if self.storage_list is None:
            return
        self.storage_list.delete(*self.storage_list.get_children())
        for index, folder in enumerate(self.cache_folders):
            self.storage_list.insert(
                "",
                "end",
                iid=str(index),
                text=folder.name,
                values=(
                    storage_cleaner.format_size(folder.size_bytes),
                    str(folder.path),
                ),
            )

    def _render_report(self) -> None:
        report = self.report
        if self.device_identity_widgets:
            model, device_name = self.device_identity_widgets
            model.configure(text=report.get("Device model", "Unavailable"))
            device_name.configure(text=f"Device name: {report.get('Hostname', 'Unavailable')}")
        for key, widgets in self.value_widgets.items():
            value = report.get(key, "Unavailable")
            if key == "Core summary":
                value = f"{report.get('Physical cores', '—')} physical / {report.get('Logical cores', '—')} logical"
            for widget in widgets:
                widget.configure(text=value)
        for key, widget in self.wifi_detail_widgets.items():
            widget.configure(text=report.get(key, "Unavailable"))
        self._render_hardware_health(report)

        cpu = report.get("CPU activity", "Unavailable")
        ram_used = report.get("RAM used", "Unavailable")
        ram_total = report.get("RAM total", "Unavailable")
        disk_used = report.get("System drive used", "Unavailable")
        disk_total = report.get("System drive total", "Unavailable")
        battery = report.get("Battery", "Unavailable")

        cpu_value = cpu_percent(cpu)
        cpu_label = f"{cpu_value:.1f}%" if cpu_value is not None else "Unavailable"
        self._update_metric("CPU activity", cpu_label, cpu, cpu_value or 0)
        ram_used_bytes = bytes_from_text(ram_used)
        ram_total_bytes = bytes_from_text(ram_total)
        ram_percent = (100 * ram_used_bytes / ram_total_bytes) if ram_used_bytes and ram_total_bytes else 0
        self._update_metric("RAM used", ram_used, f"{ram_used} of {ram_total}", ram_percent)

        disk_used_bytes = bytes_from_text(disk_used)
        disk_total_bytes = bytes_from_text(disk_total)
        disk_percent = (100 * disk_used_bytes / disk_total_bytes) if disk_used_bytes and disk_total_bytes else 0
        self._update_metric("System drive used", disk_used, f"{disk_used} of {disk_total}", disk_percent)

        battery_match = re.search(r"(\d+(?:\.\d+)?)%", battery)
        battery_percent = float(battery_match.group(1)) if battery_match else 0
        self._update_metric("Battery", battery, "Charge and power state", battery_percent)

    def _render_hardware_health(self, report: dict[str, str]) -> None:
        try:
            assessment = json.loads(report.get("Hardware health assessment", ""))
        except (json.JSONDecodeError, TypeError):
            assessment = None
        if not isinstance(assessment, dict):
            self.hardware_health_status.configure(
                text="Health screening unavailable",
                fg=COLORS["danger"],
            )
            self.hardware_health_findings.configure(
                text="The system readings could not be interpreted. Refresh the report and try again."
            )
            return

        status = assessment.get("status", "LIMITED DATA")
        color = (
            COLORS["danger"]
            if status == "ATTENTION"
            else COLORS["accent"]
            if status == "NO WARNING SIGNALS"
            else COLORS["muted"]
        )
        self.hardware_health_status.configure(
            text=assessment.get("summary", "Health screening completed."),
            fg=color,
        )
        if self.overview_health_status:
            self.overview_health_status.configure(
                text=assessment.get("summary", "Health screening completed."),
                fg=color,
            )
        lines: list[str] = []
        checks = assessment.get("checks")
        if isinstance(checks, list):
            for check in checks:
                if not isinstance(check, dict):
                    continue
                name = check.get("name", "System reading")
                check_status = check.get("status", "UNAVAILABLE")
                detail = check.get("detail", "")
                lines.append(f"[{check_status}] {name}: {detail}")
                recommendation = check.get("recommendation")
                if isinstance(recommendation, str) and recommendation:
                    lines.append(f"  Suggested next step: {recommendation}")
        self.hardware_health_findings.configure(
            text="\n".join(lines) or "No system health checks were available."
        )
        if self.overview_health_detail:
            attention_count = (
                sum(
                    isinstance(check, dict) and check.get("status") == "ATTENTION"
                    for check in checks
                )
                if isinstance(checks, list)
                else 0
            )
            health_detail = (
                f"{attention_count} item(s) need attention. Open health checks for safe next steps."
                if attention_count
                else "Available CPU, memory, storage, and battery readings are within screening limits."
                if status == "NO WARNING SIGNALS"
                else "Some system health readings are unavailable; this is not proof of a hardware issue."
            )
            self.overview_health_detail.configure(
                text=health_detail
            )
        scope = assessment.get("scope")
        if isinstance(scope, str):
            self.hardware_health_scope.configure(text=scope)

    def _search_hardware_help(self) -> None:
        assessment_text = self.report.get("Hardware health assessment", "")
        try:
            assessment = json.loads(assessment_text)
        except (json.JSONDecodeError, TypeError):
            assessment = {}
        checks = assessment.get("checks", []) if isinstance(assessment, dict) else []
        attention = [
            item.get("name", "")
            for item in checks
            if isinstance(item, dict) and item.get("status") == "ATTENTION"
        ]
        model = self.report.get("Device model", "")
        issue = ", ".join(attention) if attention else "hardware support and diagnostics"
        query = f"{model} official manufacturer support {issue}".strip()
        url = f"https://www.google.com/search?{urlencode({'q': query})}"
        try:
            opened = webbrowser.open(url)
        except (OSError, webbrowser.Error) as exc:
            self.status.set(f"Could not open web search: {exc}")
            return
        if not opened:
            self.status.set("Could not open a browser for the model-specific search.")
            return
        self.status.set("Search opened; the model and issue names were sent to Google.")

    def _update_metric(self, key: str, value: str, detail: str, percent: float) -> None:
        widget = self.summary_widgets.get(key)
        if widget:
            main, subtitle, progress = widget
            main.configure(text=value)
            subtitle.configure(text=detail)
            progress.configure(value=min(100, max(0, percent)))

    def _copy_ip(self) -> None:
        address = self.report.get("Wi-Fi IPv4", "")
        if not address or address.lower().startswith("unavailable"):
            self.status.set("No Wi-Fi IPv4 address is available to copy.")
            return
        self.root.clipboard_clear()
        self.root.clipboard_append(address)
        self.status.set("Wi-Fi IPv4 address copied to clipboard.")

    def _save_snapshot(self) -> None:
        if not self.report:
            self.status.set("Wait for the first system scan before saving a snapshot.")
            return
        try:
            snapshot_id = snapshot_store.save_snapshot(self.report)
        except (OSError, sqlite3.Error, ValueError) as exc:
            self.status.set(f"Could not save snapshot: {exc}")
            return
        self.status.set(
            f"Snapshot #{snapshot_id} saved to {snapshot_store.database_path()}."
        )
        self._refresh_saved_snapshots()

    def _refresh_saved_snapshots(self) -> None:
        tree = self.saved_snapshots_tree
        if tree is None:
            return
        for item in tree.get_children():
            tree.delete(item)
        if self.saved_snapshot_detail is not None:
            self.saved_snapshot_detail.configure(state="normal")
            self.saved_snapshot_detail.delete("1.0", "end")
            self.saved_snapshot_detail.configure(state="disabled")
        try:
            snapshots = snapshot_store.list_snapshots()
        except (OSError, sqlite3.Error) as exc:
            message = f"Could not load saved snapshots: {exc}"
            if self.saved_snapshots_status is not None:
                self.saved_snapshots_status.configure(text=message)
            self.status.set(message)
            return
        for snapshot in snapshots:
            tree.insert(
                "",
                "end",
                iid=str(snapshot.snapshot_id),
                values=(snapshot.saved_at, snapshot.device_model),
            )
        if self.saved_snapshots_status is not None:
            count = len(snapshots)
            self.saved_snapshots_status.configure(
                text=(
                    f"{count} saved snapshot(s). Select a row to inspect its readings."
                    if count
                    else "No saved snapshots yet. Use Save snapshot to store one."
                )
            )

    def _show_selected_snapshot(self) -> None:
        tree = self.saved_snapshots_tree
        detail = self.saved_snapshot_detail
        if tree is None or detail is None:
            return
        selected = tree.selection()
        if not selected:
            return
        try:
            snapshot_id = int(selected[0])
            report = snapshot_store.load_snapshot(snapshot_id)
        except (ValueError, OSError, sqlite3.Error) as exc:
            self.status.set(f"Could not load saved snapshot: {exc}")
            return
        detail.configure(state="normal")
        detail.delete("1.0", "end")
        if report is None:
            detail.insert("1.0", "This saved snapshot is no longer available.")
        else:
            detail.insert("1.0", json.dumps(report, indent=2, ensure_ascii=False))
        detail.configure(state="disabled")

    def _delete_selected_snapshot(self) -> None:
        tree = self.saved_snapshots_tree
        if tree is None or not tree.selection():
            self.status.set("Select a saved snapshot to delete.")
            return
        try:
            snapshot_id = int(tree.selection()[0])
        except ValueError as exc:
            self.status.set(f"Could not identify the selected snapshot: {exc}")
            return
        if not messagebox.askyesno(
            "Delete saved snapshot?",
            "This permanently removes the selected snapshot from the local database.",
            parent=self.root,
        ):
            return
        try:
            deleted = snapshot_store.delete_snapshot(snapshot_id)
        except (OSError, sqlite3.Error) as exc:
            self.status.set(f"Could not delete saved snapshot: {exc}")
            return
        if not deleted:
            self.status.set("The selected saved snapshot was not found.")
            return
        self.status.set(f"Snapshot #{snapshot_id} deleted from the local database.")
        self._refresh_saved_snapshots()

    def _ask_local_ai(self) -> None:
        if self.local_ai_running:
            return
        if not self.report:
            self.status.set("Wait for the first system scan before asking the local AI.")
            return
        if self.local_ai_question is None:
            self.status.set("The local AI question field is unavailable.")
            return
        question = self.local_ai_question.get("1.0", "end").strip()
        if not question:
            self.status.set("Enter a question about the current device report.")
            return
        if len(question) > 1200:
            self.status.set("The question must be 1,200 characters or fewer.")
            return

        self.local_ai_running = True
        if self.local_ai_button is not None:
            self.local_ai_button.configure(state="disabled", text="Thinking locally…")
        if self.local_ai_status is not None:
            self.local_ai_status.configure(
                text=f"Sending the current report to local model {self.local_ai_model_name}."
            )
        current_report = dict(self.report)
        model_name = self.local_ai_model_name

        def worker() -> None:
            try:
                answer = local_ai.answer_question(
                    current_report,
                    question,
                    model_name=model_name,
                )
            except (local_ai.LocalAIError, ValueError) as exc:
                self.local_ai_queue.put(("error", str(exc)))
                return
            self.local_ai_queue.put(("answer", answer))

        threading.Thread(target=worker, daemon=True).start()
        self.root.after(120, self._poll_local_ai)

    def _import_local_gguf(self) -> None:
        if self.local_ai_running:
            return
        model_path = filedialog.askopenfilename(
            parent=self.root,
            title="Import a local GGUF model into Ollama",
            filetypes=[("GGUF models", "*.gguf"), ("All files", "*.*")],
        )
        if not model_path:
            return
        try:
            model_size = Path(model_path).stat().st_size
        except OSError as exc:
            messagebox.showerror("GGUF import failed", f"Could not inspect the selected file: {exc}")
            return
        size_gib = model_size / (1024 ** 3)
        if not messagebox.askyesno(
            "Import local GGUF model",
            f"Import this {size_gib:.1f} GiB file into Ollama's local model store? "
            "This can use substantial disk, memory, and CPU. DeviceGlance will not "
            "upload the model file.",
            parent=self.root,
        ):
            return

        self.local_ai_running = True
        if self.local_ai_button is not None:
            self.local_ai_button.configure(state="disabled")
        if self.local_ai_import_button is not None:
            self.local_ai_import_button.configure(state="disabled", text="Importing…")
        if self.local_ai_status is not None:
            self.local_ai_status.configure(
                text="Importing through the local Ollama command. The model file is not uploaded."
            )

        def worker() -> None:
            try:
                model_name = local_ai.import_gguf_model(model_path)
            except (local_ai.LocalAIError, ValueError) as exc:
                self.local_ai_queue.put(("error", str(exc)))
                return
            self.local_ai_queue.put(("model_imported", model_name))

        threading.Thread(target=worker, daemon=True).start()
        self.root.after(120, self._poll_local_ai)

    def _poll_local_ai(self) -> None:
        try:
            kind, payload = self.local_ai_queue.get_nowait()
        except queue.Empty:
            self.root.after(120, self._poll_local_ai)
            return

        self.local_ai_running = False
        if self.local_ai_button is not None:
            self.local_ai_button.configure(state="normal", text="Ask local AI")
        if self.local_ai_import_button is not None:
            self.local_ai_import_button.configure(state="normal", text="Import GGUF model…")
        if kind == "model_imported" and isinstance(payload, str):
            self.local_ai_model_name = payload
            if self.local_ai_model_label is not None:
                self.local_ai_model_label.configure(text=payload)
            if self.local_ai_status is not None:
                self.local_ai_status.configure(text="GGUF imported into Ollama's local model store.")
            self.status.set("Local GGUF model import completed.")
            return
        if kind == "error":
            message = f"Local AI unavailable: {payload}"
            if self.local_ai_status is not None:
                self.local_ai_status.configure(text=message)
            self.status.set(message)
            return
        if not isinstance(payload, str):
            message = "The local model returned invalid answer data."
            if self.local_ai_status is not None:
                self.local_ai_status.configure(text=message)
            self.status.set(message)
            return
        if self.local_ai_answer is not None:
            self.local_ai_answer.configure(state="normal")
            self.local_ai_answer.delete("1.0", "end")
            self.local_ai_answer.insert("1.0", payload)
            self.local_ai_answer.configure(state="disabled")
        if self.local_ai_status is not None:
            self.local_ai_status.configure(text="Answer generated by the local model.")
        self.status.set("Local AI response completed.")

    def _export_report(self) -> None:
        if not self.report:
            self.status.set("Wait for the first system scan before exporting.")
            return
        default_name = f"deviceglance-report-{datetime.now():%Y-%m-%d-%H%M%S}.json"
        target = filedialog.asksaveasfilename(
            parent=self.root,
            title="Export DeviceGlance report",
            initialfile=default_name,
            defaultextension=".json",
            filetypes=(("JSON report", "*.json"), ("All files", "*")),
        )
        if not target:
            return
        try:
            Path(target).write_text(
                json.dumps(self.report, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
        except OSError as exc:
            self.status.set(f"Could not export report: {exc}")
            return
        self.status.set(f"Report exported to {target}")


def main() -> None:
    if platform.system() == "Darwin" and (tk.TclVersion < 8.6 or tk.TkVersion < 8.6):
        print(
            "DeviceGlance requires Tcl/Tk 8.6 or newer on macOS. "
            "Use a Python distribution with a current bundled Tcl/Tk runtime.",
            file=sys.stderr,
        )
        raise SystemExit(1)
    root = tk.Tk()
    DeviceGlanceApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
