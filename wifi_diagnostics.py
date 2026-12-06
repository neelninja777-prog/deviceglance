"""Read-only Wi-Fi details and non-invasive connection checks."""

from __future__ import annotations

import platform
import re
import socket
import time

import Debug as diagnostics


UNAVAILABLE = "Unavailable"


def _set_if_present(details: dict[str, str], key: str, value: str) -> None:
    value = value.strip()
    if value:
        details[key] = value


def _is_section_end(line: str, base_indent: int) -> bool:
    stripped = line.strip()
    indent = len(line) - len(line.lstrip())
    return bool(stripped) and indent <= base_indent and stripped.endswith(":")


def _parse_mac_profiler(output: str, interface: str) -> dict[str, str]:
    fields = {
        "Card Type": "Wi-Fi adapter",
        "MAC Address": "Wi-Fi adapter MAC",
        "Supported PHY Modes": "Wi-Fi supported modes",
        "PHY Mode": "Wi-Fi mode",
        "Channel": "Wi-Fi channel",
        "Country Code": "Wi-Fi country code",
        "Network Type": "Wi-Fi network type",
        "Security": "Wi-Fi security",
        "Signal / Noise": "Wi-Fi signal / noise",
        "Transmit Rate": "Wi-Fi link rate",
        "MCS Index": "Wi-Fi MCS index",
        "Status": "Wi-Fi connection status",
    }
    values: dict[str, str] = {}
    lines = output.splitlines()

    start = next(
        (
            index
            for index, line in enumerate(lines)
            if re.match(rf"^\s*{re.escape(interface)}:\s*$", line)
        ),
        None,
    )
    if start is not None:
        base_indent = len(lines[start]) - len(lines[start].lstrip())
        for line in lines[start + 1 :]:
            if _is_section_end(line, base_indent):
                break
            match = re.match(r"^\s*([^:]+):\s*(.*?)\s*$", line)
            if match and match.group(1) in fields:
                values[fields[match.group(1)]] = match.group(2)

    marker = next(
        (
            index
            for index, line in enumerate(lines)
            if "Current Network Information:" in line
        ),
        None,
    )
    if marker is not None:
        base_indent = len(lines[marker]) - len(lines[marker].lstrip())
        network_name_seen = False
        for line in lines[marker + 1 :]:
            if _is_section_end(line, base_indent):
                break
            match = re.match(r"^\s*([^:]+):\s*(.*?)\s*$", line)
            if match and not network_name_seen and not match.group(2):
                network_name_seen = True
                name = match.group(1).strip()
                values["Wi-Fi SSID"] = (
                    "Hidden by system privacy"
                    if name.lower() == "<redacted>"
                    else name
                )
                continue
            if match and match.group(1) in fields:
                values[fields[match.group(1)]] = match.group(2)
    return values


def _parse_windows_wlan(output: str) -> dict[str, str]:
    fields = {
        "Name": "Wi-Fi interface",
        "State": "Wi-Fi connection status",
        "SSID": "Wi-Fi SSID",
        "BSSID": "Wi-Fi BSSID",
        "Radio type": "Wi-Fi mode",
        "Channel": "Wi-Fi channel",
        "Signal": "Wi-Fi signal",
        "Receive rate (Mbps)": "Wi-Fi receive rate",
        "Transmit rate (Mbps)": "Wi-Fi transmit rate",
        "Authentication": "Wi-Fi security",
        "Cipher": "Wi-Fi cipher",
    }
    values: dict[str, str] = {}
    for line in output.splitlines():
        match = re.match(r"^\s*([^:]+?)\s*:\s*(.*?)\s*$", line)
        if match and match.group(1) in fields:
            _set_if_present(values, fields[match.group(1)], match.group(2))
    return values


def _default_gateway(system: str, interface: str) -> str:
    if system == "Darwin":
        output, _ = diagnostics.command(["route", "-n", "get", "default"])
        match = re.search(r"^\s*gateway:\s*(\S+)", output or "", re.MULTILINE)
        return match.group(1) if match else UNAVAILABLE

    if system == "Linux":
        output, _ = diagnostics.command(
            ["ip", "-4", "route", "show", "default", "dev", interface]
        )
        match = re.search(r"\bvia\s+(\S+)", output or "")
        return match.group(1) if match else UNAVAILABLE

    if system == "Windows":
        alias = interface.replace("'", "''")
        script = (
            f"$config = Get-NetIPConfiguration -InterfaceAlias '{alias}' "
            "-ErrorAction SilentlyContinue; "
            "if ($config.IPv4DefaultGateway) { "
            "$config.IPv4DefaultGateway.NextHop }"
        )
        output, _ = diagnostics.command(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script]
        )
        return output.splitlines()[0] if output else UNAVAILABLE

    return UNAVAILABLE


def _dns_servers(system: str, interface: str) -> str:
    if system == "Darwin":
        output, _ = diagnostics.command(["networksetup", "-getdnsservers", "Wi-Fi"])
        if output and "There aren't any DNS Servers" not in output:
            return ", ".join(output.splitlines())
        return "Automatic (router or DHCP)"

    if system == "Linux":
        try:
            with open("/etc/resolv.conf", encoding="ascii") as resolver_file:
                servers = re.findall(
                    r"^\s*nameserver\s+(\S+)",
                    resolver_file.read(),
                    re.MULTILINE,
                )
        except OSError:
            return UNAVAILABLE
        return ", ".join(servers) if servers else "Automatic (router or DHCP)"

    if system == "Windows":
        alias = interface.replace("'", "''")
        script = (
            f"Get-DnsClientServerAddress -InterfaceAlias '{alias}' "
            "-AddressFamily IPv4 -ErrorAction SilentlyContinue "
            "| ForEach-Object { $_.ServerAddresses }"
        )
        output, _ = diagnostics.command(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script]
        )
        return ", ".join(output.splitlines()) if output else UNAVAILABLE

    return UNAVAILABLE


def collect_wifi_details(include_radio_details: bool = True) -> dict[str, str]:
    system = platform.system()
    wifi = {
        "Wi-Fi interface": UNAVAILABLE,
        "Wi-Fi IPv4": UNAVAILABLE,
        "Wi-Fi SSID": UNAVAILABLE,
        "Wi-Fi BSSID": UNAVAILABLE,
        "Wi-Fi adapter": UNAVAILABLE,
        "Wi-Fi adapter MAC": UNAVAILABLE,
        "Wi-Fi supported modes": UNAVAILABLE,
        "Wi-Fi mode": UNAVAILABLE,
        "Wi-Fi connection status": UNAVAILABLE,
        "Wi-Fi channel": UNAVAILABLE,
        "Wi-Fi frequency": UNAVAILABLE,
        "Wi-Fi country code": UNAVAILABLE,
        "Wi-Fi network type": UNAVAILABLE,
        "Wi-Fi security": UNAVAILABLE,
        "Wi-Fi cipher": UNAVAILABLE,
        "Wi-Fi signal": UNAVAILABLE,
        "Wi-Fi signal / noise": UNAVAILABLE,
        "Wi-Fi link rate": UNAVAILABLE,
        "Wi-Fi receive rate": UNAVAILABLE,
        "Wi-Fi transmit rate": UNAVAILABLE,
        "Wi-Fi transmit power": UNAVAILABLE,
        "Wi-Fi MCS index": UNAVAILABLE,
        "Wi-Fi gateway": UNAVAILABLE,
        "Wi-Fi DNS servers": UNAVAILABLE,
    }
    for line in diagnostics.wifi_info():
        match = re.match(r"^\s*([^:]+):\s*(.*?)\s*$", line)
        if not match:
            continue
        if match.group(1) == "Wi-Fi interface":
            wifi["Wi-Fi interface"] = match.group(2) or UNAVAILABLE
        elif match.group(1) == "Wi-Fi IPv4":
            wifi["Wi-Fi IPv4"] = match.group(2) or UNAVAILABLE

    interface = wifi["Wi-Fi interface"]
    if system == "Darwin" and interface != UNAVAILABLE:
        network, _ = diagnostics.command(
            ["networksetup", "-getairportnetwork", interface]
        )
        if network:
            ssid = re.sub(r"^Current Wi-Fi Network:\s*", "", network)
            if "not associated" not in ssid.lower():
                _set_if_present(wifi, "Wi-Fi SSID", ssid)
        if include_radio_details:
            profiler, _ = diagnostics.command(
                ["system_profiler", "SPAirPortDataType", "-detailLevel", "basic"],
                timeout=10,
            )
            if profiler:
                wifi.update(_parse_mac_profiler(profiler, interface))
        else:
            for key in (
                "Wi-Fi BSSID",
                "Wi-Fi adapter",
                "Wi-Fi adapter MAC",
                "Wi-Fi supported modes",
                "Wi-Fi mode",
                "Wi-Fi connection status",
                "Wi-Fi channel",
                "Wi-Fi frequency",
                "Wi-Fi country code",
                "Wi-Fi network type",
                "Wi-Fi security",
                "Wi-Fi cipher",
                "Wi-Fi signal",
                "Wi-Fi signal / noise",
                "Wi-Fi link rate",
                "Wi-Fi receive rate",
                "Wi-Fi transmit rate",
                "Wi-Fi transmit power",
                "Wi-Fi MCS index",
            ):
                wifi[key] = "Open Wi-Fi diagnostics to load"

    elif system == "Linux" and interface != UNAVAILABLE:
        link, _ = diagnostics.command(["iw", "dev", interface, "link"])
        if link:
            if "not connected" not in link.lower():
                wifi["Wi-Fi connection status"] = "Connected"
            patterns = {
                "SSID": "Wi-Fi SSID",
                "freq": "Wi-Fi frequency",
                "signal": "Wi-Fi signal",
                "tx bitrate": "Wi-Fi transmit rate",
            }
            for line in link.splitlines():
                match = re.match(r"^\s*([^:]+):\s*(.*?)\s*$", line)
                if match and match.group(1) in patterns:
                    _set_if_present(wifi, patterns[match.group(1)], match.group(2))
                bssid = re.search(r"\bconnected to\s+([0-9a-f:]{17})", line, re.I)
                if bssid:
                    wifi["Wi-Fi BSSID"] = bssid.group(1)
        adapter, _ = diagnostics.command(["iw", "dev", interface, "info"])
        if adapter:
            for line in adapter.splitlines():
                match = re.match(r"^\s*(addr|type|txpower)\s+(.+?)\s*$", line)
                if match:
                    key = {
                        "addr": "Wi-Fi adapter MAC",
                        "type": "Wi-Fi mode",
                        "txpower": "Wi-Fi transmit power",
                    }[match.group(1)]
                    wifi[key] = match.group(2)
        connection, _ = diagnostics.command(
            ["nmcli", "-g", "GENERAL.CONNECTION", "device", "show", interface]
        )
        if connection:
            security, _ = diagnostics.command(
                [
                    "nmcli",
                    "-g",
                    "802-11-wireless-security.key-mgmt",
                    "connection",
                    "show",
                    connection,
                ]
            )
            if security:
                wifi["Wi-Fi security"] = security.splitlines()[0]
        wifi["Wi-Fi mode"] = "Infrastructure (managed)"

    elif system == "Windows":
        output, _ = diagnostics.command(
            ["netsh", "wlan", "show", "interfaces"], timeout=8
        )
        if output:
            wifi.update(_parse_windows_wlan(output))

    if interface != UNAVAILABLE:
        wifi["Wi-Fi gateway"] = _default_gateway(system, interface)
        wifi["Wi-Fi DNS servers"] = _dns_servers(system, interface)
    return wifi


def run_wifi_diagnostics(details: dict[str, str]) -> dict[str, object]:
    interface = details.get("Wi-Fi interface", UNAVAILABLE)
    ssid = details.get("Wi-Fi SSID", UNAVAILABLE)
    address = details.get("Wi-Fi IPv4", UNAVAILABLE)
    gateway = details.get("Wi-Fi gateway", UNAVAILABLE)
    checks: list[dict[str, str]] = []
    fixes: list[str] = []

    def add_check(name: str, passed: bool, detail: str, recommendation: str) -> None:
        status = "PASS" if passed else "CHECK"
        checks.append({"name": name, "status": status, "detail": detail})
        if not passed and recommendation not in fixes:
            fixes.append(recommendation)

    adapter_ok = interface != UNAVAILABLE and not interface.lower().startswith("unavailable")
    add_check(
        "Wi-Fi adapter",
        adapter_ok,
        interface if adapter_ok else "No wireless interface was detected.",
        "Enable the Wi-Fi adapter in system settings, or check that the device has a wireless adapter.",
    )
    connected = adapter_ok and ssid != UNAVAILABLE and "not connected" not in ssid.lower()
    add_check(
        "Network association",
        connected,
        f"Connected to {ssid}" if connected else "No current Wi-Fi network was detected.",
        "Choose the intended Wi-Fi network and confirm the router is powered on.",
    )
    valid_address = bool(
        re.match(r"^(?!169\.254\.)(?:\d{1,3}\.){3}\d{1,3}$", address)
    )
    add_check(
        "Local IP address",
        valid_address,
        address if valid_address else "No usable Wi-Fi IPv4 address was detected.",
        "Reconnect to Wi-Fi or renew the DHCP lease; a 169.254 address usually means the router did not assign one.",
    )

    gateway_ok = gateway != UNAVAILABLE
    gateway_detail = "Default gateway is unavailable."
    if gateway_ok:
        started = time.monotonic()
        system = platform.system()
        if system == "Windows":
            ping_args = ["ping", "-n", "1", "-w", "1800", gateway]
        elif system == "Darwin":
            ping_args = ["ping", "-c", "1", "-W", "2000", gateway]
        else:
            ping_args = ["ping", "-c", "1", "-W", "2", gateway]
        output, error = diagnostics.command(ping_args, timeout=3)
        gateway_ok = output is not None
        elapsed_ms = (time.monotonic() - started) * 1000
        gateway_detail = (
            f"Gateway {gateway} replied in {elapsed_ms:.0f} ms."
            if gateway_ok
            else f"Gateway {gateway} did not reply ({error or 'timeout'})."
        )
    add_check(
        "Router / gateway",
        gateway_ok,
        gateway_detail,
        "Move closer to the access point, reconnect, and restart the router if other devices are also affected.",
    )

    started = time.monotonic()
    try:
        socket.getaddrinfo("example.com", 443, type=socket.SOCK_STREAM)
        dns_ok = True
        dns_detail = (
            f"DNS resolved example.com in {(time.monotonic() - started) * 1000:.0f} ms."
        )
    except (OSError, socket.gaierror) as exc:
        dns_ok = False
        dns_detail = f"DNS lookup failed: {exc}"
    add_check(
        "DNS resolution",
        dns_ok,
        dns_detail,
        "Set DNS to automatic, reconnect, or check the router's DNS settings.",
    )

    started = time.monotonic()
    try:
        with socket.create_connection(("1.1.1.1", 443), timeout=3):
            internet_ok = True
        internet_detail = (
            "An internet endpoint accepted a TCP connection on port 443 "
            f"in {(time.monotonic() - started) * 1000:.0f} ms."
        )
    except OSError as exc:
        internet_ok = False
        internet_detail = f"Internet connection test failed: {exc}"
    add_check(
        "Internet reachability",
        internet_ok,
        internet_detail,
        "Check for a captive portal, VPN/firewall restrictions, router WAN status, or an ISP outage.",
    )

    check_status = {check["name"]: check["status"] for check in checks}
    if all(status == "PASS" for status in check_status.values()):
        fixes.append(
            "All checks passed. If the connection is still slow, try a less congested channel or move closer to the router."
        )
        fixes.append(
            "The router, DNS, and one internet endpoint responded. If only one website or app fails, check that service's status page and test another device before changing router settings."
        )
    else:
        if check_status.get("Router / gateway") != "PASS":
            fixes.append(
                "The device could not confirm a reply from the router. Check Wi-Fi signal and router power; if possible, compare with another device or try Ethernet."
            )
        if (
            check_status.get("DNS resolution") != "PASS"
            and check_status.get("Internet reachability") == "PASS"
        ):
            fixes.append(
                "The internet endpoint responded but DNS lookup failed. Restore DNS to Automatic on this device; if several devices fail DNS, inspect the router's DNS/WAN status or ask the ISP about its DNS service."
            )
        elif (
            check_status.get("DNS resolution") == "PASS"
            and check_status.get("Internet reachability") != "PASS"
        ):
            fixes.append(
                "DNS responded but the internet endpoint did not. Check the modem/router Internet or Online light, WAN cable, captive-portal sign-in, and any VPN/firewall; if all devices are affected, check the ISP outage/service status."
            )
        fixes.append(
            "For a safe modem/router power-cycle, unplug power (not the reset pin), wait 30 seconds, reconnect, and allow several minutes for Online/Internet lights to stabilize. If an Online light stays off/red or every device remains offline, contact the ISP with the test results."
        )

    return {"checks": checks, "recommendations": list(dict.fromkeys(fixes))}
