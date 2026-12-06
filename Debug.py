#!/usr/bin/env python3
"""Print a read-only snapshot of hardware and system performance."""

from __future__ import annotations

import ctypes
import os
import platform
import re
import shutil
import subprocess
import time
from functools import lru_cache


def command(args: list[str], timeout: int = 5) -> tuple[str | None, str | None]:
    try:
        result = subprocess.run(
            args,
            capture_output=True,
            text=True,
            check=False,
            timeout=timeout,
        )
    except FileNotFoundError:
        return None, f"{args[0]} is not installed"
    except subprocess.TimeoutExpired:
        return None, f"{args[0]} timed out"
    except OSError as exc:
        return None, str(exc)

    if result.returncode != 0:
        detail = result.stderr.strip() or f"exit status {result.returncode}"
        return None, detail
    return result.stdout.strip(), None


def sysctl_value(name: str) -> str | None:
    value, _ = command(["sysctl", "-n", name])
    return value


def format_bytes(size: int) -> str:
    amount = float(size)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if amount < 1024 or unit == "TB":
            return f"{amount:.1f} {unit}"
        amount /= 1024
    return f"{amount:.1f} TB"


def mac_memory_stats() -> list[str]:
    total_raw = sysctl_value("hw.memsize")
    vm_output, error = command(["vm_stat"])
    if total_raw is None or vm_output is None:
        return [f"  RAM: unavailable ({error or 'system memory data unavailable'})"]

    page_match = re.search(r"page size of (\d+) bytes", vm_output)
    if page_match is None:
        return ["  RAM: unavailable (could not read vm_stat page size)"]

    page_size = int(page_match.group(1))
    pages: dict[str, int] = {}
    for line in vm_output.splitlines():
        match = re.match(r"([^:]+):\s*([\d,]+)", line)
        if match:
            pages[match.group(1).strip().lower()] = int(match.group(2).replace(",", ""))

    total = int(total_raw)
    free = pages.get("pages free", 0) * page_size
    inactive = pages.get("pages inactive", 0) * page_size
    speculative = pages.get("pages speculative", 0) * page_size
    available = min(total, free + inactive + speculative)
    used = total - available

    return [
        f"  Total: {format_bytes(total)}",
        f"  Used:  {format_bytes(used)}",
        f"  Available (free + inactive + speculative): {format_bytes(available)}",
    ]


def linux_memory_stats() -> list[str]:
    try:
        with open("/proc/meminfo", encoding="ascii") as memory_file:
            values = {
                match.group(1): int(match.group(2)) * 1024
                for line in memory_file
                if (match := re.match(r"(\w+):\s+(\d+)\s+kB", line))
            }
    except OSError as exc:
        return [f"  RAM: unavailable ({exc})"]

    total = values.get("MemTotal", 0)
    if not total:
        return ["  RAM: unavailable (could not read /proc/meminfo)"]
    available = min(total, values.get("MemAvailable", values.get("MemFree", 0)))
    return [
        f"  Total: {format_bytes(total)}",
        f"  Used:  {format_bytes(total - available)}",
        f"  Available: {format_bytes(available)}",
    ]


def windows_memory_stats() -> list[str]:
    class MemoryStatus(ctypes.Structure):
        _fields_ = [
            ("dwLength", ctypes.c_ulong),
            ("dwMemoryLoad", ctypes.c_ulong),
            ("ullTotalPhys", ctypes.c_ulonglong),
            ("ullAvailPhys", ctypes.c_ulonglong),
            ("ullTotalPageFile", ctypes.c_ulonglong),
            ("ullAvailPageFile", ctypes.c_ulonglong),
            ("ullTotalVirtual", ctypes.c_ulonglong),
            ("ullAvailVirtual", ctypes.c_ulonglong),
            ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
        ]

    status = MemoryStatus()
    status.dwLength = ctypes.sizeof(status)
    get_memory_status = ctypes.windll.kernel32.GlobalMemoryStatusEx
    get_memory_status.argtypes = [ctypes.POINTER(MemoryStatus)]
    get_memory_status.restype = ctypes.c_int
    if not get_memory_status(ctypes.byref(status)):
        return ["  RAM: unavailable (Windows memory query failed)"]

    total = int(status.ullTotalPhys)
    available = int(status.ullAvailPhys)
    return [
        f"  Total: {format_bytes(total)}",
        f"  Used:  {format_bytes(total - available)}",
        f"  Available: {format_bytes(available)}",
    ]


def memory_stats() -> list[str]:
    system = platform.system()
    if system == "Darwin":
        return mac_memory_stats()
    if system == "Linux":
        return linux_memory_stats()
    if system == "Windows":
        return windows_memory_stats()

    try:
        page_size = os.sysconf("SC_PAGE_SIZE")
        total_pages = os.sysconf("SC_PHYS_PAGES")
        available_pages = os.sysconf("SC_AVPHYS_PAGES")
    except (AttributeError, OSError, ValueError):
        return [f"  RAM: unavailable on {system}"]

    total = page_size * total_pages
    available = min(total, page_size * available_pages)
    return [
        f"  Total: {format_bytes(total)}",
        f"  Used:  {format_bytes(total - available)}",
        f"  Available: {format_bytes(available)}",
    ]


def mac_wifi_info() -> list[str]:
    ports, error = command(["networksetup", "-listallhardwareports"])
    if ports is None:
        return [f"  Wi-Fi: unavailable ({error})"]

    blocks = re.split(r"\n(?=Hardware Port:)", ports)
    for block in blocks:
        if re.search(r"^Hardware Port:\s*Wi-Fi\s*$", block, re.MULTILINE):
            device_match = re.search(r"^Device:\s*(\S+)", block, re.MULTILINE)
            if device_match is None:
                return ["  Wi-Fi interface: unavailable"]

            interface = device_match.group(1)
            address, address_error = command(["ipconfig", "getifaddr", interface])
            if address is None:
                return [
                    f"  Wi-Fi interface: {interface}",
                    f"  Wi-Fi IPv4: unavailable ({address_error or 'not connected'})",
                ]
            return [f"  Wi-Fi interface: {interface}", f"  Wi-Fi IPv4: {address}"]

    return ["  Wi-Fi interface: not found"]


def linux_wifi_info() -> list[str]:
    interfaces: list[str] = []
    wireless, _ = command(["iw", "dev"])
    if wireless:
        interfaces = re.findall(r"^\s*Interface\s+(\S+)", wireless, re.MULTILINE)

    if not interfaces:
        try:
            interfaces = [
                name
                for name in os.listdir("/sys/class/net")
                if os.path.isdir(f"/sys/class/net/{name}/wireless")
            ]
        except OSError as exc:
            return [f"  Wi-Fi: unavailable ({exc})"]

    for interface in interfaces:
        addresses, error = command(["ip", "-4", "-o", "addr", "show", "dev", interface])
        address_match = re.search(r"\binet\s+(\d+(?:\.\d+){3})/", addresses or "")
        if address_match:
            return [f"  Wi-Fi interface: {interface}", f"  Wi-Fi IPv4: {address_match.group(1)}"]
        if error:
            return [f"  Wi-Fi interface: {interface}", f"  Wi-Fi IPv4: unavailable ({error})"]
        return [f"  Wi-Fi interface: {interface}", "  Wi-Fi IPv4: unavailable (not connected)"]

    return ["  Wi-Fi interface: not found"]


def windows_wifi_info() -> list[str]:
    script = (
        "$ErrorActionPreference='SilentlyContinue'; "
        "[System.Net.NetworkInformation.NetworkInterface]::GetAllNetworkInterfaces() "
        "| Where-Object { $_.NetworkInterfaceType -eq "
        "[System.Net.NetworkInformation.NetworkInterfaceType]::Wireless80211 } "
        "| ForEach-Object { $ip = $_.GetIPProperties().UnicastAddresses "
        "| Where-Object { $_.Address.AddressFamily -eq "
        "[System.Net.Sockets.AddressFamily]::InterNetwork } | Select-Object -First 1; "
        "if ($ip) { '{0}|{1}' -f $_.Name, $ip.Address } }"
    )
    output, error = command(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script]
    )
    if output is None:
        return [f"  Wi-Fi: unavailable ({error})"]
    if not output:
        return ["  Wi-Fi IPv4: unavailable (wireless interface not found or not connected)"]

    name, address = output.splitlines()[0].split("|", 1)
    return [f"  Wi-Fi interface: {name}", f"  Wi-Fi IPv4: {address}"]


def wifi_info() -> list[str]:
    system = platform.system()
    if system == "Darwin":
        return mac_wifi_info()
    if system == "Linux":
        return linux_wifi_info()
    if system == "Windows":
        return windows_wifi_info()
    return [f"  Wi-Fi: unavailable on {system}"]


def mac_cpu_usage() -> str:
    output, error = command(["top", "-l", "2", "-n", "0", "-s", "1", "-stats", "cpu"], timeout=8)
    if output is None:
        return f"unavailable ({error})"

    matches = re.findall(
        r"CPU usage:\s*([\d.]+)%\s*user,\s*([\d.]+)%\s*sys,\s*([\d.]+)%\s*idle",
        output,
        re.IGNORECASE,
    )
    if not matches:
        return "unavailable (could not parse top output)"

    user, system, idle = matches[-1]
    return f"{user}% user, {system}% system, {idle}% idle"


def linux_cpu_times() -> tuple[int, int, int] | None:
    try:
        with open("/proc/stat", encoding="ascii") as stats_file:
            cpu_line = stats_file.readline().split()
    except OSError:
        return None

    if len(cpu_line) < 5 or cpu_line[0] != "cpu":
        return None
    values = [int(value) for value in cpu_line[1:]]
    user = values[0] + (values[1] if len(values) > 1 else 0)
    system = values[2] + sum(values[5:8])
    idle = values[3] + (values[4] if len(values) > 4 else 0)
    return user, system, idle


def linux_cpu_usage() -> str:
    first = linux_cpu_times()
    if first is None:
        return "unavailable (could not read /proc/stat)"
    time.sleep(0.5)
    second = linux_cpu_times()
    if second is None:
        return "unavailable (could not read /proc/stat)"

    user_delta, system_delta, idle_delta = (
        after - before for before, after in zip(first, second)
    )
    total = user_delta + system_delta + idle_delta
    if total <= 0:
        return "unavailable (no CPU time elapsed)"
    user_percent = user_delta * 100 / total
    system_percent = system_delta * 100 / total
    idle_percent = idle_delta * 100 / total
    return f"{user_percent:.2f}% user, {system_percent:.2f}% system, {idle_percent:.2f}% idle"


def windows_cpu_usage() -> str:
    class FileTime(ctypes.Structure):
        _fields_ = [("low", ctypes.c_ulong), ("high", ctypes.c_ulong)]

    kernel32 = ctypes.windll.kernel32
    get_system_times = kernel32.GetSystemTimes
    get_system_times.argtypes = [
        ctypes.POINTER(FileTime),
        ctypes.POINTER(FileTime),
        ctypes.POINTER(FileTime),
    ]
    get_system_times.restype = ctypes.c_int

    def snapshot() -> tuple[int, int, int] | None:
        idle, kernel, user = FileTime(), FileTime(), FileTime()
        if not get_system_times(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
            return None

        def as_integer(value: FileTime) -> int:
            return value.low + (value.high << 32)

        return as_integer(idle), as_integer(kernel), as_integer(user)

    first = snapshot()
    if first is None:
        return "unavailable (Windows CPU query failed)"
    time.sleep(0.5)
    second = snapshot()
    if second is None:
        return "unavailable (Windows CPU query failed)"

    idle_delta, kernel_delta, user_delta = (
        after - before for before, after in zip(first, second)
    )
    total = kernel_delta + user_delta
    if total <= 0:
        return "unavailable (no CPU time elapsed)"
    system_delta = max(0, kernel_delta - idle_delta)
    return (
        f"{(total - idle_delta) * 100 / total:.2f}% total "
        f"(user {user_delta * 100 / total:.2f}%, "
        f"system {system_delta * 100 / total:.2f}%)"
    )


def cpu_usage() -> str:
    system = platform.system()
    if system == "Darwin":
        return mac_cpu_usage()
    if system == "Linux":
        return linux_cpu_usage()
    if system == "Windows":
        return windows_cpu_usage()
    return f"unavailable on {system}"


def storage_stats() -> list[str]:
    try:
        usage = shutil.disk_usage(os.path.abspath(os.sep))
    except OSError as exc:
        return [f"  System drive: unavailable ({exc})"]
    return [
        f"  System drive total: {format_bytes(usage.total)}",
        f"  System drive used: {format_bytes(usage.used)}",
        f"  System drive free: {format_bytes(usage.free)}",
    ]


def battery_stats() -> list[str]:
    system = platform.system()
    if system == "Darwin":
        output, error = command(["pmset", "-g", "batt"])
        if output is None:
            return [f"  Battery: unavailable ({error})"]
        match = re.search(r"(\d+)%;\s*([^;\n]+)", output)
        if match:
            return [f"  Battery: {match.group(1)}% ({match.group(2).strip()})"]
        return ["  Battery: not detected"]

    if system == "Linux":
        try:
            devices = os.listdir("/sys/class/power_supply")
        except OSError:
            return ["  Battery: not detected"]
        for device in devices:
            base = f"/sys/class/power_supply/{device}"
            try:
                with open(f"{base}/type", encoding="ascii") as type_file:
                    if type_file.read().strip() != "Battery":
                        continue
                with open(f"{base}/capacity", encoding="ascii") as capacity_file:
                    capacity = capacity_file.read().strip()
                try:
                    with open(f"{base}/status", encoding="ascii") as status_file:
                        status = status_file.read().strip()
                except OSError:
                    status = "status unavailable"
                return [f"  Battery: {capacity}% ({status})"]
            except OSError:
                continue
        return ["  Battery: not detected"]

    if system == "Windows":
        script = (
            "$battery = Get-CimInstance Win32_Battery | Select-Object -First 1; "
            "if ($battery) { '{0}|{1}' -f $battery.EstimatedChargeRemaining, "
            "$battery.BatteryStatus }"
        )
        output, error = command(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script]
        )
        if output is None:
            return [f"  Battery: unavailable ({error})"]
        if not output:
            return ["  Battery: not detected"]
        charge, status_code = output.splitlines()[0].split("|", 1)
        statuses = {
            "2": "unknown",
            "3": "fully charged",
            "4": "low",
            "5": "critical",
            "6": "charging",
            "7": "charging",
            "8": "charging",
            "9": "charging",
            "11": "partially charged",
        }
        return [f"  Battery: {charge}% ({statuses.get(status_code, 'status unavailable')})"]

    return [f"  Battery: unavailable on {system}"]


def format_uptime(seconds: float) -> str:
    total_minutes = int(seconds // 60)
    days, remainder = divmod(total_minutes, 24 * 60)
    hours, minutes = divmod(remainder, 60)
    return f"{days} days, {hours} hours, {minutes} minutes"


def uptime() -> str:
    system = platform.system()
    if system == "Linux":
        try:
            with open("/proc/uptime", encoding="ascii") as uptime_file:
                seconds = float(uptime_file.read().split()[0])
        except (OSError, ValueError, IndexError):
            return "unavailable"
        return format_uptime(seconds)

    if system == "Darwin":
        boot_time, _ = command(["sysctl", "-n", "kern.boottime"])
        match = re.search(r"sec\s*=\s*(\d+)", boot_time or "")
        if match:
            return format_uptime(time.time() - int(match.group(1)))
        return "unavailable"

    if system == "Windows":
        try:
            get_tick_count = ctypes.windll.kernel32.GetTickCount64
            get_tick_count.restype = ctypes.c_ulonglong
            milliseconds = get_tick_count()
        except AttributeError:
            return "unavailable"
        return format_uptime(milliseconds / 1000)

    return "unavailable"


def process_count() -> str:
    if platform.system() == "Windows":
        script = "(Get-Process | Measure-Object).Count"
        output, error = command(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script]
        )
        if output is None:
            return f"unavailable ({error})"
        return output or "unavailable"

    output, error = command(["ps", "-A", "-o", "pid="])
    if output is None:
        return f"unavailable ({error})"
    return str(len(output.splitlines()))


@lru_cache(maxsize=1)
def device_model() -> str:
    system = platform.system()
    if system == "Darwin":
        output, error = command(["system_profiler", "SPHardwareDataType"])
        if output:
            match = re.search(r"^\s*Model Name:\s*(.+?)\s*$", output, re.MULTILINE)
            if match:
                return match.group(1)
        model_identifier = sysctl_value("hw.model")
        if model_identifier:
            return model_identifier
        return f"unavailable ({error or 'system model name unavailable'})"
    if system == "Windows":
        model, _ = command(
            [
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                "(Get-CimInstance Win32_ComputerSystem).Model",
            ]
        )
        return model or "unavailable"

    for path in (
        "/sys/firmware/devicetree/base/model",
        "/sys/devices/virtual/dmi/id/product_name",
    ):
        try:
            with open(path, encoding="utf-8", errors="replace") as model_file:
                model = model_file.read().strip("\x00\n ")
            if model:
                return model
        except OSError:
            continue
    return "unavailable"


def _parse_macos_display_output(output: str) -> tuple[str, str]:
    resolution_match = re.search(
        r"^\s*Resolution:\s*(\d+)\s*x\s*(\d+)", output, re.MULTILINE
    )
    display_type_match = re.search(
        r"^\s*Display Type:\s*(.+?)\s*$", output, re.MULTILINE
    )
    resolution = (
        f"{resolution_match.group(1)} × {resolution_match.group(2)} px"
        if resolution_match
        else "Not reported by OS"
    )
    display_type = (
        display_type_match.group(1) if display_type_match else "Not reported by OS"
    )
    return resolution, display_type


def _parse_macos_displays(output: str) -> list[dict[str, str]]:
    displays: list[dict[str, str]] = []
    current: dict[str, str] | None = None
    for line in output.splitlines():
        name_match = re.match(r"^ {8}([^:\n]+):\s*$", line)
        if name_match:
            if current is not None and (
                "Resolution" in current or "Display Type" in current
            ):
                displays.append(current)
            current = {"Name": name_match.group(1).strip()}
            continue
        if current is None:
            continue
        for label in ("Resolution", "Display Type", "Main Display", "Chipset Model"):
            match = re.match(rf"^\s+{re.escape(label)}:\s*(.+?)\s*$", line)
            if match:
                current[label] = match.group(1)
                break
    if current is not None and (
        "Resolution" in current or "Display Type" in current
    ):
        displays.append(current)
    return displays


def _parse_macos_graphics_adapters(output: str) -> list[str]:
    adapters: list[str] = []
    current_adapter: str | None = None
    for line in output.splitlines():
        name_match = re.match(r"^ {4}([^:\n]+):\s*$", line)
        if name_match:
            current_adapter = name_match.group(1).strip()
            continue
        chipset_match = re.match(r"^ {6}Chipset Model:\s*(.+?)\s*$", line)
        if chipset_match and current_adapter:
            adapter = chipset_match.group(1)
            if adapter not in adapters:
                adapters.append(adapter)
    return adapters


def _parse_windows_display_output(output: str) -> tuple[list[dict[str, str]], str, list[str]]:
    displays: list[dict[str, str]] = []
    adapters: list[str] = []
    refresh_rate = "Not reported by OS"
    for line in output.splitlines():
        parts = line.split("|")
        if parts[0] == "D" and len(parts) == 5:
            _, name, width, height, primary = parts
            if width.isdigit() and height.isdigit() and int(width) and int(height):
                displays.append({
                    "Name": name,
                    "Resolution": f"{width} × {height} px",
                    "Main Display": "Yes" if primary.lower() == "true" else "No",
                })
        elif parts[0] == "G" and len(parts) == 2 and parts[1]:
            adapters.append(parts[1])
        elif parts[0] == "R" and len(parts) == 2:
            try:
                rate = float(parts[1])
            except ValueError:
                continue
            if rate > 0:
                refresh_rate = f"{rate:g} Hz"
    return displays, refresh_rate, adapters


def _parse_xrandr_displays(output: str) -> tuple[list[dict[str, str]], str]:
    displays: list[dict[str, str]] = []
    current: dict[str, str] | None = None
    refresh_rate = "Not reported by OS"
    for line in output.splitlines():
        connected = re.match(
            r"^(\S+)\s+connected(?:\s+(primary))?(?:\s+(\d+)x(\d+)"
            r"\+[-\d]+\+[-\d]+)?",
            line,
        )
        if connected:
            current = {"Name": connected.group(1)}
            if connected.group(2):
                current["Main Display"] = "Yes"
            if connected.group(3) and connected.group(4):
                current["Resolution"] = (
                    f"{connected.group(3)} × {connected.group(4)} px"
                )
            displays.append(current)
            continue
        if current is None:
            continue
        mode = re.match(r"^\s+\d+x\d+\s+([\d.]+)\*+", line)
        if mode and refresh_rate == "Not reported by OS":
            refresh_rate = f"{float(mode.group(1)):g} Hz"
    return displays, refresh_rate


def _parse_lspci_graphics(output: str) -> list[str]:
    adapters: list[str] = []
    for line in output.splitlines():
        match = re.match(
            r'^\S+\s+"(?:VGA compatible controller|3D controller|Display controller)"'
            r'(?:\s+\[[^]]+\])?:\s+"([^"]+)"(?:\s+"([^"]+)")?',
            line,
        )
        if match:
            name = " ".join(part for part in match.groups() if part)
            if name not in adapters:
                adapters.append(name)
    return adapters


def _mac_display_refresh_rate() -> str:
    try:
        core_graphics = ctypes.CDLL(
            "/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics"
        )
        core_graphics.CGMainDisplayID.restype = ctypes.c_uint32
        core_graphics.CGDisplayCopyDisplayMode.argtypes = [ctypes.c_uint32]
        core_graphics.CGDisplayCopyDisplayMode.restype = ctypes.c_void_p
        core_graphics.CGDisplayModeGetRefreshRate.argtypes = [ctypes.c_void_p]
        core_graphics.CGDisplayModeGetRefreshRate.restype = ctypes.c_double
        core_graphics.CGDisplayModeRelease.argtypes = [ctypes.c_void_p]

        display_id = core_graphics.CGMainDisplayID()
        mode = core_graphics.CGDisplayCopyDisplayMode(display_id)
        if not mode:
            return "Not reported by OS"
        try:
            rate = core_graphics.CGDisplayModeGetRefreshRate(mode)
        finally:
            core_graphics.CGDisplayModeRelease(mode)
    except (AttributeError, OSError) as exc:
        return f"Unavailable ({exc})"
    return f"{rate:g} Hz" if rate > 0 else "Not reported by OS"


def display_details() -> dict[str, str]:
    details = {
        "Display count": "Not reported by OS",
        "Connected displays": "Not reported by OS",
        "Graphics adapters": "Not reported by OS",
        "Native pixel resolution": "Not reported by OS",
        "Display refresh rate": "Not reported by OS",
        "Display frame period (ms)": "Not reported by OS",
        "Screen type": "Not reported by OS",
        "Peak brightness (nits)": "Not reported by OS",
        "Pixel response time (ms)": "Not reported by OS",
    }
    system = platform.system()
    if system == "Darwin":
        output, error = command(["system_profiler", "SPDisplaysDataType"])
        if output:
            displays = _parse_macos_displays(output)
            if displays:
                details["Display count"] = str(len(displays))
                details["Connected displays"] = "; ".join(
                    f"{display['Name']} ({display.get('Resolution', 'resolution unavailable')})"
                    for display in displays
                )
                primary = next(
                    (display for display in displays if display.get("Main Display") == "Yes"),
                    displays[0],
                )
                details["Native pixel resolution"] = primary.get(
                    "Resolution", "Not reported by OS"
                )
                details["Screen type"] = primary.get(
                    "Display Type", "Not reported by OS"
                )
            else:
                details["Native pixel resolution"], details["Screen type"] = (
                    _parse_macos_display_output(output)
                )
                details["Display count"] = "Not reported by OS"
                details["Connected displays"] = details["Native pixel resolution"]
            adapters = _parse_macos_graphics_adapters(output)
            if adapters:
                details["Graphics adapters"] = "; ".join(adapters)
        else:
            details["Native pixel resolution"] = f"Unavailable ({error})"
            details["Screen type"] = f"Unavailable ({error})"
            details["Connected displays"] = f"Unavailable ({error})"
        details["Display refresh rate"] = _mac_display_refresh_rate()
    elif system == "Windows":
        script = (
            "Add-Type -AssemblyName System.Windows.Forms; "
            "[System.Windows.Forms.Screen]::AllScreens | ForEach-Object { "
            "'D|{0}|{1}|{2}|{3}' -f $_.DeviceName, $_.Bounds.Width, "
            "$_.Bounds.Height, $_.Primary }; "
            "Get-CimInstance Win32_VideoController | ForEach-Object { "
            "if ($_.Name) { 'G|{0}' -f $_.Name }; "
            "if ($_.CurrentRefreshRate -gt 0) { 'R|{0}' -f $_.CurrentRefreshRate } }"
        )
        output, error = command(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script]
        )
        if output:
            displays, refresh_rate, adapters = _parse_windows_display_output(output)
            if displays:
                details["Display count"] = str(len(displays))
                details["Connected displays"] = "; ".join(
                    f"{display['Name']} ({display['Resolution']})"
                    for display in displays
                )
                primary = next(
                    (display for display in displays if display.get("Main Display") == "Yes"),
                    displays[0],
                )
                details["Native pixel resolution"] = primary["Resolution"]
            details["Display refresh rate"] = refresh_rate
            if adapters:
                details["Graphics adapters"] = "; ".join(dict.fromkeys(adapters))
        elif error:
            details["Native pixel resolution"] = f"Unavailable ({error})"
            details["Connected displays"] = f"Unavailable ({error})"
            details["Display refresh rate"] = f"Unavailable ({error})"
    elif system == "Linux":
        output, error = command(["xrandr", "--current"])
        if output:
            displays, refresh_rate = _parse_xrandr_displays(output)
            if displays:
                details["Display count"] = str(len(displays))
                details["Connected displays"] = "; ".join(
                    f"{display['Name']} ({display.get('Resolution', 'resolution unavailable')})"
                    for display in displays
                )
                primary = next(
                    (display for display in displays if display.get("Main Display") == "Yes"),
                    displays[0],
                )
                details["Native pixel resolution"] = primary.get(
                    "Resolution", "Not reported by OS"
                )
            details["Display refresh rate"] = refresh_rate
        elif error:
            details["Native pixel resolution"] = f"Unavailable ({error})"
            details["Connected displays"] = f"Unavailable ({error})"
            details["Display refresh rate"] = f"Unavailable ({error})"
        adapters, adapter_error = command(["lspci", "-mm"])
        if adapters:
            graphics = _parse_lspci_graphics(adapters)
            if graphics:
                details["Graphics adapters"] = "; ".join(graphics)
        elif adapter_error and "not installed" not in adapter_error:
            details["Graphics adapters"] = f"Unavailable ({adapter_error})"
    refresh_match = re.fullmatch(r"([\d.]+)\s*Hz", details["Display refresh rate"])
    if refresh_match:
        rate = float(refresh_match.group(1))
        if rate > 0:
            details["Display frame period (ms)"] = f"{1000 / rate:.2f} ms"
    return details


def physical_core_count() -> str:
    system = platform.system()
    if system == "Darwin":
        return sysctl_value("hw.physicalcpu") or "unavailable"
    if system == "Windows":
        script = (
            "(Get-CimInstance Win32_Processor | Measure-Object -Property NumberOfCores "
            "-Sum).Sum"
        )
        output, _ = command(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script]
        )
        return output or "unavailable"
    if system == "Linux":
        try:
            with open("/proc/cpuinfo", encoding="ascii", errors="replace") as cpu_file:
                entries = re.split(r"\n\n+", cpu_file.read())
            cores = {
                (re.search(r"^physical id\s*:\s*(\d+)", entry, re.MULTILINE).group(1),
                 re.search(r"^core id\s*:\s*(\d+)", entry, re.MULTILINE).group(1))
                for entry in entries
                if re.search(r"^physical id\s*:\s*(\d+)", entry, re.MULTILINE)
                and re.search(r"^core id\s*:\s*(\d+)", entry, re.MULTILINE)
            }
            if cores:
                return str(len(cores))
        except OSError:
            pass
    return "unavailable"


def processor_name() -> str:
    system = platform.system()
    if system == "Darwin":
        return sysctl_value("machdep.cpu.brand_string") or "unavailable"
    if system == "Windows":
        script = (
            "Get-CimInstance Win32_Processor | Select-Object -First 1 "
            "-ExpandProperty Name"
        )
        output, _ = command(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script]
        )
        return output or platform.processor() or "unavailable"

    try:
        with open("/proc/cpuinfo", encoding="utf-8", errors="replace") as cpu_file:
            for line in cpu_file:
                if re.match(r"^(model name|Hardware|Processor)\s*:", line):
                    return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor() or "unavailable"


def main() -> None:
    logical_cores = os.cpu_count() or "unavailable"
    try:
        load = ", ".join(f"{value:.2f}" for value in os.getloadavg())
    except (AttributeError, OSError):
        load = "unavailable on this OS"

    print("System snapshot")
    print("=" * 26)
    print("Hardware")
    print(f"  Device model: {device_model()}")
    print(f"  Processor: {processor_name()}")
    print(f"  Architecture: {platform.machine()}")
    print(f"  CPU cores: {physical_core_count()} physical, {logical_cores} logical")
    print("Display")
    for label, value in display_details().items():
        print(f"  {label}: {value}")
    print(f"  Operating system: {platform.platform()}")
    print("\nMemory")
    print("\n".join(memory_stats()))
    print("\nStorage")
    print("\n".join(storage_stats()))
    print("\nPerformance")
    print(f"  CPU usage: {cpu_usage()}")
    print(f"  System load averages (1, 5, 15 min): {load}")
    print(f"  Running processes: {process_count()}")
    print(f"  Uptime: {uptime()}")
    print("\nPower")
    print("\n".join(battery_stats()))
    print("\nNetwork")
    print("\n".join(wifi_info()))


if __name__ == "__main__":
    main()