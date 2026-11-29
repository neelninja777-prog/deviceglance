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
import subprocess
import sys
import threading
import tkinter as tk
import webbrowser
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, ttk
from urllib.parse import quote, urlencode

import Debug as diagnostics
import hardware_diagnostics
import wifi_diagnostics


COLORS = {
    "background": "#0b1110",
    "sidebar": "#0e1512",
    "panel": "#121b17",
    "panel_alt": "#17221c",
    "border": "#25342c",
    "text": "#edf3eb",
    "muted": "#9ba99e",
    "dim": "#718176",
    "accent": "#c6f36b",
    "accent_text": "#17200e",
    "danger": "#ff9c86",
}
REFRESH_MS = 10_000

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
are held locally while the app runs. The web app may cache its application
files on your device for offline use.

3. Wi-Fi diagnostics
Wi-Fi details can include SSID, BSSID, adapter MAC address, private IP address,
gateway, DNS servers, signal, channel, and security mode. Optional tests make
one ping to your router, one DNS query for example.com through your configured
resolver, and one TCP connection attempt to 1.1.1.1:443. Your network operator,
DNS resolver, or the endpoint may observe connection metadata. The tests do
not send passwords or Wi-Fi credentials.

4. Exports and feedback
Exported JSON reports are saved by your device and may contain identifying or
private network details. Review a report before sharing it. The feedback
feature opens an email draft addressed to the recipient you enter. DeviceGlance
does not receive or store the draft; if you send it, your email provider and
recipient process it under their own policies.

5. Hosting and retention
When you use a hosted version, its hosting provider and network services may
process standard connection metadata, such as your IP address, request time,
and requested page, under their own policies. DeviceGlance does not control
that processing. Clear browser site data to remove the cached web app; delete
exported files or sent email using your device or email provider.

6. Your choices
You can decline optional Wi-Fi tests, avoid exporting or sending reports, and
close the app at any time. DeviceGlance does not request camera, microphone,
contacts, or location access.

7. Optional web searches
If you choose to search online for device-specific support, the device model and
the names of any attention signals are included in a search sent to Google.
DeviceGlance does not run that search automatically or send live readings."""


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


def feedback_mailto(recipient: str, category: str, rating: str, message: str) -> str:
    subject = f"DeviceGlance {category}"
    body = f"Type: {category}\nRating: {rating}\n\n{message}"
    return f"mailto:{quote(recipient, safe='@+')}?{urlencode({'subject': subject, 'body': body})}"


def collect_report(
    screen_resolution: str, include_radio_details: bool = True
) -> dict[str, str]:
    memory = parse_lines(diagnostics.memory_stats())
    storage = parse_lines(diagnostics.storage_stats())
    wifi = wifi_diagnostics.collect_wifi_details(
        include_radio_details=include_radio_details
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
        "Python runtime": platform.python_version(),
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
        "Battery": battery,
        **wifi,
        "Last updated": datetime.now().astimezone().isoformat(timespec="seconds"),
    }
    report["Hardware health assessment"] = json.dumps(
        hardware_diagnostics.evaluate_hardware_health(report),
        ensure_ascii=False,
    )
    return report


class DeviceGlanceApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("DeviceGlance")
        self.root.geometry("1120x760")
        self.root.minsize(860, 620)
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

        self.report: dict[str, str] = {}
        self.value_widgets: dict[str, list[tk.Label]] = {}
        self.device_identity_widgets: tuple[tk.Label, tk.Label] | None = None
        self.summary_widgets: dict[str, tuple[tk.Label, tk.Label, ttk.Progressbar]] = {}
        self.refresh_queue: queue.Queue[tuple[str, object]] = queue.Queue()
        self.wifi_details_queue: queue.Queue[tuple[str, object]] = queue.Queue()
        self.wifi_check_queue: queue.Queue[tuple[str, object]] = queue.Queue()
        self.wifi_detail_widgets: dict[str, tk.Label] = {}
        self.feedback_category = tk.StringVar(value="Review")
        self.feedback_rating = tk.StringVar(value="Not rated")
        self.refreshing = False
        self.wifi_details_loading = False
        self.wifi_details_loaded = False
        self.wifi_checking = False
        self.refresh_timer: str | None = None
        self.current_page = "Overview"
        self.status = tk.StringVar(value="Starting local system check…")

        self._build_layout()
        self._show_page("Overview")
        self._refresh()

    def _build_layout(self) -> None:
        self.root.columnconfigure(1, weight=1)
        self.root.rowconfigure(0, weight=1)

        self.sidebar = tk.Frame(self.root, bg=COLORS["sidebar"], width=220)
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
        logo.create_rectangle(4, 4, 32, 28, outline=COLORS["accent"], width=2)
        logo.create_line(1, 33, 35, 33, fill=COLORS["accent"], width=2)
        logo.create_line(
            10,
            16,
            13,
            13,
            18,
            11,
            23,
            13,
            26,
            16,
            23,
            19,
            18,
            21,
            13,
            19,
            10,
            16,
            smooth=True,
            fill=COLORS["accent"],
            width=2,
        )
        logo.create_oval(16, 14, 20, 18, fill=COLORS["accent"], outline="")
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
            ("Overview", "   Overview"),
            ("Hardware health", "   Hardware health"),
            ("Hardware", "   Hardware"),
            ("Performance", "   Performance"),
            ("Network", "   Network"),
            ("Wi-Fi diagnostics", "       Wi-Fi diagnostics"),
            ("Review & feedback", "   Review & feedback"),
            ("Terms & privacy", "   Terms & privacy"),
        )
        for page, label in nav_pages:
            button = tk.Button(
                self.sidebar,
                text=label,
                anchor="w",
                padx=8,
                pady=10,
                bd=0,
                relief="flat",
                cursor="hand2",
                font=("Arial", 10),
                command=lambda selected=page: self._show_page(selected),
            )
            button.pack(fill="x", padx=12, pady=2)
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
        self.refresh_button = tk.Button(
            actions,
            text="Refresh",
            command=self._refresh,
            bg=COLORS["accent"],
            fg=COLORS["accent_text"],
            activebackground="#d8ff8d",
            activeforeground=COLORS["accent_text"],
            bd=0,
            padx=17,
            pady=9,
            cursor="hand2",
            font=("Arial", 9, "bold"),
        )
        self.refresh_button.pack(side="left", padx=(0, 8))
        tk.Button(
            actions,
            text="Export report",
            command=self._export_report,
            bg=COLORS["panel_alt"],
            fg=COLORS["text"],
            activebackground=COLORS["border"],
            activeforeground=COLORS["text"],
            bd=0,
            padx=15,
            pady=9,
            cursor="hand2",
            font=("Arial", 9),
        ).pack(side="left")

        self.page_host = tk.Frame(self.main, bg=COLORS["background"])
        self.page_host.grid(row=1, column=0, sticky="nsew", padx=32, pady=(0, 10))
        self.page_host.columnconfigure(0, weight=1)
        self.page_host.rowconfigure(0, weight=1)
        self.pages: dict[str, tk.Frame] = {}

        self._build_overview()
        self._build_hardware_health()
        self._build_hardware()
        self._build_performance()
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

    def _new_page(self, name: str) -> tk.Frame:
        page = tk.Frame(self.page_host, bg=COLORS["background"])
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
        hardware.grid(row=3, column=0, sticky="nsew", padx=(0, 7), pady=(0, 8))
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
        network.grid(row=3, column=1, sticky="nsew", padx=(7, 0), pady=(0, 8))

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
                ("Native pixel resolution", "Native pixel resolution"),
                ("Refresh rate", "Display refresh rate"),
                ("Frame period", "Display frame period (ms)"),
                ("Screen type", "Screen type"),
                ("Peak brightness", "Peak brightness (nits)"),
                ("Pixel response time", "Pixel response time (ms)"),
            ],
        ).grid(row=1, column=0, columnspan=2, sticky="ew", pady=(0, 12))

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
        tk.Button(
            panel,
            text="Search the web for model-specific support",
            command=self._search_hardware_help,
            bg=COLORS["panel_alt"],
            fg=COLORS["text"],
            activebackground=COLORS["border"],
            activeforeground=COLORS["text"],
            bd=0,
            padx=14,
            pady=8,
            cursor="hand2",
            font=("Arial", 9),
        ).pack(anchor="w", padx=17, pady=(0, 14))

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
        tk.Button(
            copy_panel,
            text="Copy IP",
            command=self._copy_ip,
            bg=COLORS["panel_alt"],
            fg=COLORS["text"],
            activebackground=COLORS["border"],
            activeforeground=COLORS["text"],
            bd=0,
            padx=14,
            pady=7,
            cursor="hand2",
            font=("Arial", 9),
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
        self.wifi_check_button = tk.Button(
            checks_panel,
            text="Run Wi-Fi tests",
            command=self._run_wifi_tests,
            bg=COLORS["accent"],
            fg=COLORS["accent_text"],
            activebackground="#d8ff8d",
            activeforeground=COLORS["accent_text"],
            bd=0,
            padx=14,
            pady=8,
            cursor="hand2",
            font=("Arial", 9, "bold"),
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
        tk.Button(
            checks_panel,
            text="Open Wi-Fi settings",
            command=self._open_wifi_settings,
            bg=COLORS["panel_alt"],
            fg=COLORS["text"],
            activebackground=COLORS["border"],
            activeforeground=COLORS["text"],
            bd=0,
            padx=12,
            pady=7,
            cursor="hand2",
            font=("Arial", 8),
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
            text="Feedback recipient email",
            bg=COLORS["panel"],
            fg=COLORS["muted"],
            font=("Arial", 9),
            anchor="w",
        ).pack(fill="x", padx=18, pady=(0, 5))
        self.feedback_recipient = tk.Entry(
            panel,
            bg=COLORS["panel_alt"],
            fg=COLORS["text"],
            insertbackground=COLORS["text"],
            relief="flat",
            font=("Arial", 10),
        )
        self.feedback_recipient.pack(fill="x", padx=18, pady=(0, 13), ipady=7)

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

        tk.Button(
            panel,
            text="Open email draft",
            command=self._send_feedback,
            bg=COLORS["accent"],
            fg=COLORS["accent_text"],
            activebackground="#d8ff8d",
            activeforeground=COLORS["accent_text"],
            bd=0,
            padx=15,
            pady=9,
            cursor="hand2",
            font=("Arial", 9, "bold"),
        ).pack(anchor="w", padx=18, pady=(0, 10))
        tk.Label(
            panel,
            text="Feedback stays on this device until you choose to send it. The app opens your email client with a draft; it has no hosted inbox configured.",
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
        self.pages[name].tkraise()
        subtitles = {
            "Overview": "Live hardware and system health",
            "Hardware health": "Available health signals and safe next steps",
            "Hardware": "Processor, memory, storage, and device identity",
            "Performance": "System-wide activity and resource use",
            "Network": "Local Wi-Fi details and connection status",
            "Wi-Fi diagnostics": "Advanced radio details, safe tests, and recommended fixes",
            "Review & feedback": "Share a review using your configured feedback inbox",
            "Terms & privacy": "How DeviceGlance works and handles your information",
        }
        self.page_title.configure(text=name)
        self.page_subtitle.configure(text=subtitles[name])
        for page, button in self.nav_buttons.items():
            active = page == name
            button.configure(
                bg=COLORS["panel_alt"] if active else COLORS["sidebar"],
                fg=COLORS["accent"] if active else COLORS["muted"],
                activebackground=COLORS["panel_alt"],
                activeforeground=COLORS["accent"],
            )
        if name == "Wi-Fi diagnostics" and self.report:
            self._load_wifi_details()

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
        recipient = self.feedback_recipient.get().strip()
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", recipient):
            self.status.set("Enter a valid feedback inbox email address.")
            return

        message = self.feedback_message.get("1.0", "end-1c").strip()
        if not message:
            self.status.set("Write a message before opening the email draft.")
            return
        if len(message) > 5000:
            self.status.set("Feedback must be 5,000 characters or fewer.")
            return

        category = self.feedback_category.get()
        rating = self.feedback_rating.get()
        mailto = feedback_mailto(recipient, category, rating, message)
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

    def _refresh(self) -> None:
        if self.refreshing:
            return
        if self.refresh_timer is not None:
            self.root.after_cancel(self.refresh_timer)
            self.refresh_timer = None

        self.refreshing = True
        self.wifi_details_loaded = False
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
            self.refresh_timer = self.root.after(REFRESH_MS, self._refresh)
            return

        self.report = payload  # type: ignore[assignment]
        self._render_report()
        self.status.set(f"Updated locally at {datetime.now().astimezone().strftime('%H:%M:%S')}")
        self.refresh_timer = self.root.after(REFRESH_MS, self._refresh)
        if self.current_page == "Wi-Fi diagnostics":
            self._load_wifi_details()

    def _load_wifi_details(self) -> None:
        if self.wifi_details_loading or self.wifi_details_loaded:
            return

        self.wifi_details_loading = True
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
        if kind == "error":
            self.status.set(f"Advanced Wi-Fi details failed: {payload}")
            return
        if not isinstance(payload, dict):
            self.status.set("Advanced Wi-Fi details returned invalid data.")
            return

        self.report.update(payload)
        self.wifi_details_loaded = True
        self._render_report()
        self.status.set("Advanced Wi-Fi details loaded locally.")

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
