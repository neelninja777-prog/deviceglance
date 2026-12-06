"""Read-only checks of the operating system's built-in firewall status."""

from __future__ import annotations

import platform

import Debug as diagnostics


def _mac_firewall_status() -> str:
    output, error = diagnostics.command(
        ["/usr/libexec/ApplicationFirewall/socketfilterfw", "--getglobalstate"]
    )
    if output:
        normalized = output.lower()
        if "enabled" in normalized or "state = 1" in normalized:
            return "Enabled (macOS firewall)"
        if "disabled" in normalized or "state = 0" in normalized:
            return "Disabled (macOS firewall)"
    return f"Unavailable ({error or 'macOS did not report firewall status'})"


def _windows_firewall_status() -> str:
    command = (
        "Get-NetFirewallProfile | ForEach-Object { "
        "Write-Output ($_.Name + '|' + $_.Enabled) }"
    )
    output, error = diagnostics.command(
        [
            "powershell",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            command,
        ],
        timeout=8,
    )
    if not output:
        return f"Unavailable ({error or 'Windows did not report firewall status'})"

    profiles: dict[str, bool] = {}
    for line in output.splitlines():
        name, separator, enabled = line.partition("|")
        if separator and name.strip().lower() in {"domain", "private", "public"}:
            profiles[name.strip()] = enabled.strip().lower() in {"true", "1"}
    if len(profiles) != 3:
        return "Unavailable (Windows returned incomplete firewall profile data)"
    if all(profiles.values()):
        return "Enabled (all Windows profiles)"
    if not any(profiles.values()):
        return "Disabled (all Windows profiles)"
    return "Mixed (some Windows profiles are disabled)"


def _linux_firewall_status() -> str:
    output, error = diagnostics.command(["ufw", "status"])
    ufw_state = None
    if output:
        for line in output.splitlines():
            if line.lower().startswith("status:"):
                ufw_state = (
                    "Enabled (UFW)"
                    if line.partition(":")[2].strip().lower() == "active"
                    else "Disabled (UFW; other firewalls not checked)"
                )
                if ufw_state.startswith("Enabled"):
                    return ufw_state

    output, firewalld_error = diagnostics.command(["firewall-cmd", "--state"])
    if output and output.strip().lower() == "running":
        return "Enabled (firewalld)"
    if output and output.strip().lower() in {"not running", "not-running"}:
        return "Disabled (firewalld)"
    if ufw_state:
        return ufw_state
    return (
        "Unavailable (no supported firewall status utility reported a state; "
        f"{error or firewalld_error or 'status unknown'})"
    )


def collect_firewall_status() -> str:
    system = platform.system()
    if system == "Darwin":
        return _mac_firewall_status()
    if system == "Windows":
        return _windows_firewall_status()
    if system == "Linux":
        return _linux_firewall_status()
    return "Unavailable (unsupported operating system)"
