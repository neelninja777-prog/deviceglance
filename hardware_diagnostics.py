"""Read-only health screening for system metrics exposed by the operating system."""

from __future__ import annotations

import json
import math
import platform
import re
from pathlib import Path

import Debug as diagnostics


def _read_linux_sensors(sys_root: Path = Path("/sys")) -> tuple[list[str], list[str]]:
    temperatures: list[str] = []
    fans: list[str] = []
    hwmon_root = sys_root / "class" / "hwmon"

    for device in sorted(hwmon_root.glob("hwmon*")):
        try:
            device_name = (device / "name").read_text(encoding="ascii").strip()
        except OSError:
            device_name = device.name
        for path in sorted(device.glob("temp*_input")):
            try:
                raw = float(path.read_text(encoding="ascii").strip())
            except (OSError, ValueError):
                continue
            celsius = raw / 1000
            if not -50 <= celsius <= 200:
                continue
            label_path = path.with_name(path.name.removesuffix("_input") + "_label")
            try:
                label = label_path.read_text(encoding="ascii").strip()
            except OSError:
                label = path.stem.removesuffix("_input")
            temperatures.append(f"{device_name} {label}: {celsius:.1f} °C")
        for path in sorted(device.glob("fan*_input")):
            try:
                rpm = int(path.read_text(encoding="ascii").strip())
            except (OSError, ValueError):
                continue
            if rpm >= 0:
                fans.append(
                    f"{device_name} {path.stem.removesuffix('_input')}: {rpm} RPM"
                )

    if not temperatures:
        for zone in sorted((sys_root / "class" / "thermal").glob("thermal_zone*")):
            try:
                raw = float((zone / "temp").read_text(encoding="ascii").strip())
                celsius = raw / 1000
                if not -50 <= celsius <= 200:
                    continue
                try:
                    label = (zone / "type").read_text(encoding="ascii").strip()
                except OSError:
                    label = zone.name
                temperatures.append(f"{label}: {celsius:.1f} °C")
            except (OSError, ValueError):
                continue

    return temperatures[:12], fans[:12]


def _linux_battery_health(sys_root: Path = Path("/sys")) -> str:
    supply_root = sys_root / "class" / "power_supply"
    for battery in sorted(supply_root.glob("BAT*")):
        for full_name, design_name in (
            ("energy_full", "energy_full_design"),
            ("charge_full", "charge_full_design"),
        ):
            try:
                full = int((battery / full_name).read_text(encoding="ascii").strip())
                design = int((battery / design_name).read_text(encoding="ascii").strip())
            except (OSError, ValueError):
                continue
            if design > 0 and full >= 0:
                percentage = min(100.0, max(0.0, full * 100 / design))
                return (
                    f"Reported full-charge capacity is {percentage:.0f}% of design "
                    "capacity; this is an estimate, not a battery fault diagnosis."
                )
    return "Battery capacity health is not exposed by the available Linux power-supply data."


def _linux_smart_health() -> str:
    devices, error = diagnostics.command(["smartctl", "--scan"], timeout=8)
    if devices is None:
        if error and "not installed" in error:
            return "SMART data unavailable: smartctl is not installed."
        return f"SMART scan unavailable: {error or 'no device list returned'}."

    results: list[str] = []
    for line in devices.splitlines():
        device = line.split(maxsplit=1)[0] if line.split() else ""
        if not device.startswith("/dev/"):
            continue
        output, device_error = diagnostics.command(
            ["smartctl", "-H", device],
            timeout=10,
        )
        if output is None:
            results.append(f"{device}: unavailable ({device_error or 'no result'})")
            continue
        health = re.search(
            r"^(?:SMART overall-health self-assessment test result|"
            r"SMART Health Status):\s*(.+?)\s*$",
            output,
            re.MULTILINE | re.IGNORECASE,
        )
        results.append(
            f"{device}: {health.group(1)}"
            if health
            else f"{device}: drive did not report a health summary"
        )
        if len(results) >= 6:
            break
    return "; ".join(results) if results else "No SMART-capable devices were reported."


def _linux_drive_inventory() -> str:
    output, error = diagnostics.command(
        ["lsblk", "--json", "--nodeps", "--output", "NAME,MODEL,SIZE,TYPE"],
        timeout=8,
    )
    if output is None:
        return f"Drive inventory unavailable ({error or 'no output'})."
    try:
        entries = json.loads(output).get("blockdevices", [])
    except (json.JSONDecodeError, AttributeError):
        return "Drive inventory returned data in an unrecognized format."
    drives = [
        " ".join(
            value
            for value in (entry.get("name"), entry.get("model"), entry.get("size"))
            if isinstance(value, str) and value.strip()
        )
        for entry in entries
        if isinstance(entry, dict) and entry.get("type") == "disk"
    ]
    return "; ".join(drives) if drives else "No physical drives were reported by lsblk."


def _mac_extended_details() -> dict[str, str]:
    details: dict[str, str] = {}
    power, error = diagnostics.command(
        ["system_profiler", "SPPowerDataType"],
        timeout=15,
    )
    if power:
        fields = (
            ("Cycle Count", "Battery cycle count"),
            ("Condition", "Battery condition"),
            ("Maximum Capacity", "Battery maximum capacity"),
        )
        for source, target in fields:
            match = re.search(
                rf"^\s*{re.escape(source)}:\s*(.+?)\s*$",
                power,
                re.MULTILINE,
            )
            if match:
                details[target] = match.group(1)
    elif error:
        details["Battery health"] = f"Unavailable ({error})"
    if not any(
        key in details
        for key in ("Battery cycle count", "Battery condition", "Battery maximum capacity")
    ):
        details["Battery health"] = (
            "Cycle count and condition were not reported by system_profiler."
        )

    disk, disk_error = diagnostics.command(["diskutil", "info", "/"])
    if disk:
        match = re.search(r"^\s*SMART Status:\s*(.+?)\s*$", disk, re.MULTILINE)
        details["System drive SMART status"] = (
            match.group(1) if match else "Not reported by diskutil for this volume."
        )
    elif disk_error:
        details["System drive SMART status"] = f"Unavailable ({disk_error})"

    details.setdefault(
        "Temperature and fan sensors",
        "Not exposed by the standard macOS diagnostic interfaces used by this scan.",
    )
    return details


def _windows_extended_details() -> dict[str, str]:
    script = (
        "$cpu = Get-CimInstance Win32_Processor -ErrorAction SilentlyContinue | "
        "Select-Object -First 1; "
        "if ($cpu) { 'Processor: {0}; {1} cores; {2} logical processors' -f "
        "$cpu.Name, $cpu.NumberOfCores, $cpu.NumberOfLogicalProcessors }; "
        "$board = Get-CimInstance Win32_BaseBoard -ErrorAction SilentlyContinue | "
        "Select-Object -First 1; "
        "if ($board) { 'Baseboard: {0} {1}' -f $board.Manufacturer, $board.Product }; "
        "Get-CimInstance Win32_PhysicalMemory -ErrorAction SilentlyContinue | "
        "ForEach-Object { 'Memory module: {0}; {1} GB; {2} MHz' -f "
        "$_.Manufacturer, [math]::Round($_.Capacity / 1GB, 2), "
        "$_.ConfiguredClockSpeed }; "
        "Get-PhysicalDisk -ErrorAction SilentlyContinue | ForEach-Object { "
        "'Drive: {0}; {1}; health {2}; {3}' -f $_.FriendlyName, $_.MediaType, "
        "$_.HealthStatus, $_.OperationalStatus }; "
        "$batteryDesign = @(Get-CimInstance -Namespace root/wmi -ClassName "
        "BatteryStaticData -ErrorAction SilentlyContinue); "
        "$batteryFull = @(Get-CimInstance -Namespace root/wmi -ClassName "
        "BatteryFullChargedCapacity -ErrorAction SilentlyContinue); "
        "$batteryFound = $false; "
        "foreach ($battery in $batteryFull) { $design = $batteryDesign | "
        "Where-Object { $_.InstanceName -eq $battery.InstanceName } | "
        "Select-Object -First 1; if ($design -and $design.DesignedCapacity -gt 0) { "
        "'Battery maximum capacity estimate: {0}% of design capacity' -f "
        "[math]::Round($battery.FullChargedCapacity / $design.DesignedCapacity * 100); "
        "$batteryFound = $true } }; "
        "if (-not $batteryFound) { "
        "'Battery capacity estimate: Not reported by Windows battery providers.' }; "
        "Get-CimInstance -Namespace root/wmi -ClassName "
        "MSAcpi_ThermalZoneTemperature -ErrorAction SilentlyContinue | "
        "ForEach-Object { 'Thermal zone: {0}; {1} C' -f $_.InstanceName, "
        "[math]::Round($_.CurrentTemperature / 10 - 273.15, 1) }"
    )
    output, error = diagnostics.command(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
        timeout=15,
    )
    if output is None:
        return {"Extended terminal scan": f"Unavailable ({error or 'no output'})"}
    details = {
        f"System inventory {index}": line
        for index, line in enumerate(output.splitlines(), start=1)
        if line.strip()
    }
    return details or {
        "Extended terminal scan": (
            "Windows returned no additional hardware data; some providers or "
            "sensors may not be available on this device."
        )
    }


def collect_extended_hardware_details() -> dict[str, str]:
    """Run opt-in, read-only OS probes without requesting elevated privileges."""
    system = platform.system()
    if system == "Darwin":
        return _mac_extended_details()
    if system == "Windows":
        return _windows_extended_details()
    if system == "Linux":
        temperatures, fans = _read_linux_sensors()
        return {
            "Temperature sensors": (
                "; ".join(temperatures) if temperatures
                else "No temperature sensors were exposed through sysfs."
            ),
            "Fan sensors": (
                "; ".join(fans) if fans
                else "No fan readings were exposed through sysfs."
            ),
            "Battery capacity estimate": _linux_battery_health(),
            "Drive SMART health": _linux_smart_health(),
            "Physical drives": _linux_drive_inventory(),
        }
    return {
        "Extended terminal scan": (
            f"No read-only hardware probe is configured for {system or 'this OS'}."
        )
    }


def _bytes_from_text(value: str) -> float | None:
    match = re.search(r"([\d,]+(?:\.\d+)?)\s*(B|KB|MB|GB|TB)\b", value, re.IGNORECASE)
    if not match:
        return None
    amount = float(match.group(1).replace(",", ""))
    units = ("B", "KB", "MB", "GB", "TB")
    return amount * (1024 ** units.index(match.group(2).upper()))


def _cpu_percent(value: str) -> float | None:
    total = re.search(r"([\d.]+)%\s*total", value, re.IGNORECASE)
    if total:
        result = float(total.group(1))
    else:
        usage = re.search(
            r"([\d.]+)%\s*user,\s*([\d.]+)%\s*(?:system|sys)\b",
            value,
            re.IGNORECASE,
        )
        if not usage:
            return None
        result = float(usage.group(1)) + float(usage.group(2))
    return min(100.0, max(0.0, result)) if math.isfinite(result) else None


def evaluate_hardware_health(report: dict[str, str]) -> dict[str, object]:
    checks: list[dict[str, str]] = []
    recommendations: list[str] = []
    measured = 0

    def add_check(
        name: str,
        status: str,
        detail: str,
        recommendation: str = "",
    ) -> None:
        nonlocal measured
        if status != "UNAVAILABLE":
            measured += 1
        check = {"name": name, "status": status, "detail": detail}
        if recommendation:
            check["recommendation"] = recommendation
        checks.append(check)
        if status == "ATTENTION" and recommendation not in recommendations:
            recommendations.append(recommendation)

    total_memory = _bytes_from_text(report.get("RAM total", ""))
    used_memory = _bytes_from_text(report.get("RAM used", ""))
    if total_memory and used_memory is not None and total_memory > 0:
        memory_percent = min(100.0, max(0.0, used_memory * 100 / total_memory))
        if memory_percent >= 95:
            add_check(
                "Memory use",
                "ATTENTION",
                f"{memory_percent:.0f}% of reported physical memory was in use.",
                "Close memory-heavy apps or restart if pressure persists; this reading alone does not indicate faulty RAM.",
            )
        elif memory_percent >= 90:
            add_check(
                "Memory use",
                "ATTENTION",
                f"{memory_percent:.0f}% of reported physical memory was in use.",
                "Review memory-heavy apps and refresh the report; a high reading can be temporary and does not diagnose faulty RAM.",
            )
        else:
            add_check("Memory use", "OK", f"{memory_percent:.0f}% of reported physical memory was in use.")
    else:
        add_check("Memory use", "UNAVAILABLE", "The operating system did not provide usable total and used memory values.")

    cpu_percent = _cpu_percent(report.get("CPU activity", ""))
    if cpu_percent is None:
        add_check("CPU activity", "UNAVAILABLE", "A usable system-wide CPU reading was not provided.")
    elif cpu_percent >= 90:
        add_check(
            "CPU activity",
            "ATTENTION",
            f"{cpu_percent:.0f}% activity in a brief sample; this may be a temporary workload spike.",
            "If high CPU activity persists after refreshing, review CPU-heavy apps and allow background updates to finish.",
        )
    else:
        add_check("CPU activity", "OK", f"{cpu_percent:.0f}% activity in a brief sample.")

    free_storage = _bytes_from_text(report.get("System drive free", ""))
    total_storage = _bytes_from_text(report.get("System drive total", ""))
    if free_storage is not None and total_storage and total_storage > 0:
        free_percent = min(100.0, max(0.0, free_storage * 100 / total_storage))
        if free_percent <= 5:
            add_check(
                "System drive space",
                "ATTENTION",
                f"{free_percent:.1f}% of the reported system drive is free.",
                "Back up important files, then remove or move files you recognize; avoid deleting system files.",
            )
        elif free_percent <= 10:
            add_check(
                "System drive space",
                "ATTENTION",
                f"{free_percent:.1f}% of the reported system drive is free.",
                "Review storage settings and move or remove files you recognize; keep a backup before cleanup.",
            )
        else:
            add_check("System drive space", "OK", f"{free_percent:.1f}% of the reported system drive is free.")
    else:
        add_check("System drive space", "UNAVAILABLE", "The operating system did not provide usable system-drive capacity values.")

    battery = report.get("Battery", "")
    battery_match = re.search(r"(\d+(?:\.\d+)?)%", battery)
    if battery_match:
        battery_percent = min(100.0, max(0.0, float(battery_match.group(1))))
        state = battery.lower()
        charging = "discharging" not in state and (
            "charging" in state or "charged" in state
        )
        if battery_percent <= 10 and not charging:
            add_check(
                "Battery charge",
                "ATTENTION",
                f"{battery_percent:.0f}% charge; this is charge level, not battery health.",
                "Connect the device to power. A low charge reading does not measure battery wear or indicate a battery fault.",
            )
        elif battery_percent <= 20 and not charging:
            add_check(
                "Battery charge",
                "ATTENTION",
                f"{battery_percent:.0f}% charge; this is charge level, not battery health.",
                "Connect the device to power soon. Battery health and capacity are not measured by this check.",
            )
        else:
            add_check("Battery charge", "OK", f"{battery_percent:.0f}% charge; battery condition is not measured.")
    else:
        add_check("Battery charge", "UNAVAILABLE", "No battery charge reading was provided; a desktop may not have a battery.")

    attention_count = sum(check["status"] == "ATTENTION" for check in checks)
    if attention_count:
        status = "ATTENTION"
        summary = (
            f"{attention_count} attention signal(s) found in available readings. "
            "These are screening results, not proof of hardware failure."
        )
    elif measured:
        status = "NO WARNING SIGNALS"
        summary = f"No warning signals found across {measured} available readings."
    else:
        status = "LIMITED DATA"
        summary = "This operating system did not provide enough readings for a health screening."

    return {
        "status": status,
        "summary": summary,
        "checks": checks,
        "recommendations": recommendations,
        "scope": (
            "Read-only screening of CPU activity, RAM use, system-drive space, and battery charge. "
            "It cannot reliably test temperatures, fans, disk SMART/health, or battery wear."
        ),
    }
