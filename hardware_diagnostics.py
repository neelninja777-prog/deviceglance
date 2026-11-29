"""Read-only health screening for system metrics exposed by the operating system."""

from __future__ import annotations

import math
import re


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
