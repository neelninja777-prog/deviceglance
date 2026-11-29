import json
import unittest
from contextlib import nullcontext, redirect_stderr
from io import StringIO
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from unittest.mock import Mock, patch

import Debug
import DeviceGlance
import hardware_diagnostics
import wifi_diagnostics


class DeviceGlanceHelperTests(unittest.TestCase):
    def test_native_cross_platform_compatibility_surface_is_wired(self) -> None:
        android = Path("android/app/src/main/java/com/deviceglance/app/MainActivity.java")
        ios = Path("ios/DeviceGlance/Sources/DeviceGlanceApp.swift")
        web = Path("app.js")
        html = Path("index.html")

        android_source = android.read_text(encoding="utf-8")
        ios_source = ios.read_text(encoding="utf-8")
        web_source = web.read_text(encoding="utf-8")
        html_source = html.read_text(encoding="utf-8")

        for method in (
            "getUptime",
            "getRunningProcessCount",
            "getSystemStorage",
            "getWifiPrivateIPAddress",
            "getUsedDeviceMemory",
            "getAvailableDeviceMemory",
            "getWifiInterfaceName",
            "getWifiGatewayAddress",
            "getWifiDnsServers",
            "getWifiLinkSpeed",
            "getWifiFrequency",
            "getWifiSignalStrength",
        ):
            self.assertIn(method, android_source)
        for method in (
            "getUptime",
            "getRunningProcessCount",
            "getSystemStorage",
            "getWifiPrivateIPAddress",
        ):
            self.assertIn(method, ios_source)
        self.assertIn("showNativeRuntime", web_source)
        self.assertIn("uptime-value", html_source)
        self.assertIn("processes-value", html_source)
        self.assertIn("system-storage-value", html_source)
        self.assertIn("getUsedDeviceMemory", web_source)
        self.assertIn("getAvailableDeviceMemory", web_source)
        self.assertIn("memory-used-value", html_source)
        self.assertIn("memory-available-value", html_source)
    def test_main_rejects_deprecated_macos_tk_before_creating_window(self) -> None:
        error = StringIO()
        with (
            patch("DeviceGlance.platform.system", return_value="Darwin"),
            patch("DeviceGlance.tk.TclVersion", 8.5),
            patch("DeviceGlance.tk.TkVersion", 8.5),
            patch("DeviceGlance.tk.Tk") as create_window,
            redirect_stderr(error),
        ):
            with self.assertRaises(SystemExit) as raised:
                DeviceGlance.main()

        self.assertEqual(raised.exception.code, 1)
        self.assertIn("requires Tcl/Tk 8.6 or newer", error.getvalue())
        create_window.assert_not_called()

    def test_device_model_uses_the_macos_product_name(self) -> None:
        Debug.device_model.cache_clear()
        self.addCleanup(Debug.device_model.cache_clear)
        with (
            patch("Debug.platform.system", return_value="Darwin"),
            patch(
                "Debug.command",
                return_value=(
                    "Hardware Overview:\n      Model Name: MacBook Neo\n      Model Identifier: Mac17,5",
                    None,
                ),
            ),
        ):
            self.assertEqual(Debug.device_model(), "MacBook Neo")

    def test_macos_display_parser_returns_native_pixels_and_panel_type(self) -> None:
        output = """Graphics/Displays:
    Displays:
        Color LCD:
          Display Type: Built-in Liquid Retina Display
          Resolution: 2408 x 1506 Retina
          Main Display: Yes
"""
        self.assertEqual(
            Debug._parse_macos_display_output(output),
            ("2408 × 1506 px", "Built-in Liquid Retina Display"),
        )

    def test_parse_lines_handles_indented_labels_and_colons_in_values(self) -> None:
        self.assertEqual(
            DeviceGlance.parse_lines(["  Wi-Fi interface: en0", "Address: fe80::1"]),
            {"Wi-Fi interface": "en0", "Address": "fe80::1"},
        )

    def test_bytes_from_text_converts_display_units(self) -> None:
        self.assertEqual(DeviceGlance.bytes_from_text("1.5 GB"), 1.5 * 1024**3)
        self.assertEqual(DeviceGlance.bytes_from_text("512 MB"), 512 * 1024**2)
        self.assertIsNone(DeviceGlance.bytes_from_text("Unavailable"))

    def test_cpu_percent_parses_supported_platform_formats(self) -> None:
        self.assertAlmostEqual(
            DeviceGlance.cpu_percent("12.0% user, 8.0% system, 80.0% idle"),
            20.0,
        )
        self.assertAlmostEqual(
            DeviceGlance.cpu_percent("32.5% total (user 20%, system 12.5%)"),
            32.5,
        )
        self.assertIsNone(DeviceGlance.cpu_percent("unavailable"))

    def test_feedback_mailto_encodes_recipient_and_message(self) -> None:
        uri = DeviceGlance.feedback_mailto(
            "owner+reviews@example.com",
            "Feature request",
            "5 / 5",
            "Please add signal history & export.",
        )
        parsed = urlsplit(uri)

        self.assertEqual(parsed.scheme, "mailto")
        self.assertEqual(parsed.path, "owner+reviews@example.com")
        self.assertEqual(
            parse_qs(parsed.query),
            {
                "subject": ["DeviceGlance Feature request"],
                "body": [
                    "Type: Feature request\nRating: 5 / 5\n\n"
                    "Please add signal history & export."
                ],
            },
        )

    @patch("DeviceGlance.diagnostics.device_model", return_value="Test Model")
    @patch("DeviceGlance.diagnostics.display_details", return_value={
        "Native pixel resolution": "1920 × 1080 px",
        "Display refresh rate": "60 Hz",
        "Display frame period (ms)": "16.67 ms",
        "Screen type": "Test LCD",
        "Peak brightness (nits)": "Not reported by OS",
        "Pixel response time (ms)": "Not reported by OS",
    })
    @patch("DeviceGlance.diagnostics.processor_name", return_value="Test CPU")
    @patch("DeviceGlance.diagnostics.physical_core_count", return_value="4")
    @patch("DeviceGlance.diagnostics.cpu_usage", return_value="10% user, 5% system, 85% idle")
    @patch("DeviceGlance.diagnostics.memory_stats", return_value=[
        "  Total: 8.0 GB",
        "  Used:  5.0 GB",
        "  Available (free + inactive + speculative): 3.0 GB",
    ])
    @patch("DeviceGlance.diagnostics.storage_stats", return_value=[
        "  System drive total: 100.0 GB",
        "  System drive used: 40.0 GB",
        "  System drive free: 60.0 GB",
    ])
    @patch("DeviceGlance.wifi_diagnostics.collect_wifi_details", return_value={
        "Wi-Fi interface": "en0",
        "Wi-Fi IPv4": "192.0.2.10",
        "Wi-Fi SSID": "Test Network",
        "Wi-Fi gateway": "192.0.2.1",
    })
    @patch("DeviceGlance.diagnostics.battery_stats", return_value=["  Battery: 75% (charging)"])
    @patch("DeviceGlance.diagnostics.process_count", return_value="42")
    @patch("DeviceGlance.diagnostics.uptime", return_value="1 days, 2 hours, 3 minutes")
    def test_collect_report_combines_system_collector_values(
        self,
        _uptime: object,
        _process_count: object,
        _battery_stats: object,
        _wifi_details: object,
        _storage_stats: object,
        _memory_stats: object,
        _cpu_usage: object,
        _physical_core_count: object,
        _processor_name: object,
        _display_details: object,
        _device_model: object,
    ) -> None:
        report = DeviceGlance.collect_report("1920 × 1080 px")

        self.assertEqual(report["Device model"], "Test Model")
        self.assertEqual(report["Display refresh rate"], "60 Hz")
        self.assertEqual(report["Display frame period (ms)"], "16.67 ms")
        self.assertEqual(report["Processor"], "Test CPU")
        self.assertEqual(report["RAM total"], "8.0 GB")
        self.assertEqual(report["RAM available"], "3.0 GB")
        self.assertEqual(report["System drive free"], "60.0 GB")
        self.assertEqual(report["Wi-Fi interface"], "en0")
        self.assertEqual(report["Wi-Fi IPv4"], "192.0.2.10")
        self.assertEqual(report["Wi-Fi SSID"], "Test Network")
        self.assertEqual(report["Battery"], "75% (charging)")
        self.assertEqual(report["Running processes"], "42")
        self.assertEqual(report["Screen resolution"], "1920 × 1080 px")
        health = json.loads(report["Hardware health assessment"])
        self.assertIn(health["status"], {"NO WARNING SIGNALS", "ATTENTION"})


class HardwareDiagnosticsTests(unittest.TestCase):
    def test_reports_low_storage_memory_and_battery_with_safe_fixes(self) -> None:
        assessment = hardware_diagnostics.evaluate_hardware_health(
            {
                "CPU activity": "20% user, 10% system, 70% idle",
                "RAM total": "8.0 GB",
                "RAM used": "7.6 GB",
                "System drive total": "100.0 GB",
                "System drive free": "4.0 GB",
                "Battery": "8% (discharging)",
            }
        )

        self.assertEqual(assessment["status"], "ATTENTION")
        self.assertEqual(
            [item["name"] for item in assessment["checks"] if item["status"] == "ATTENTION"],
            ["Memory use", "System drive space", "Battery charge"],
        )
        self.assertTrue(
            all(
                item.get("recommendation")
                for item in assessment["checks"]
                if item["status"] == "ATTENTION"
            )
        )
        self.assertTrue(
            any("faulty RAM" in item for item in assessment["recommendations"])
        )
        self.assertTrue(
            any(
                "avoid deleting system files" in item
                for item in assessment["recommendations"]
            )
        )
        self.assertTrue(
            any(
                "battery wear" in item.lower()
                for item in assessment["recommendations"]
            )
        )

    def test_reports_no_warning_for_normal_system_readings(self) -> None:
        assessment = hardware_diagnostics.evaluate_hardware_health(
            {
                "CPU activity": "10% total (user 6%, system 4%)",
                "RAM total": "16.0 GB",
                "RAM used": "8.0 GB",
                "System drive total": "500.0 GB",
                "System drive free": "200.0 GB",
                "Battery": "80% (charging)",
            }
        )

        self.assertEqual(assessment["status"], "NO WARNING SIGNALS")
        self.assertEqual(assessment["recommendations"], [])

    def test_marks_unavailable_metrics_as_limited_instead_of_faults(self) -> None:
        assessment = hardware_diagnostics.evaluate_hardware_health({})

        self.assertEqual(assessment["status"], "LIMITED DATA")
        self.assertTrue(all(item["status"] == "UNAVAILABLE" for item in assessment["checks"]))


class WifiDiagnosticsTests(unittest.TestCase):
    @patch("wifi_diagnostics.platform.system", return_value="Darwin")
    @patch(
        "wifi_diagnostics.diagnostics.wifi_info",
        return_value=["Wi-Fi interface: en0", "Wi-Fi IPv4: 192.0.2.10"],
    )
    @patch(
        "wifi_diagnostics.diagnostics.command",
        return_value=("Current Wi-Fi Network: Example", None),
    )
    def test_fast_macos_wifi_collection_skips_radio_profiler(
        self, command: Mock, wifi_info: Mock, system: Mock
    ) -> None:
        details = wifi_diagnostics.collect_wifi_details(include_radio_details=False)

        wifi_info.assert_called_once_with()
        system.assert_called_once_with()
        self.assertEqual(details["Wi-Fi SSID"], "Example")
        self.assertEqual(
            details["Wi-Fi channel"],
            "Open Wi-Fi diagnostics to load",
        )
        self.assertFalse(
            any(
                call.args[0][0] == "system_profiler"
                for call in command.call_args_list
            )
        )

    def test_mac_parser_reads_current_radio_and_adapter_details(self) -> None:
        output = """Wi-Fi:
  Interfaces:
    en0:
      Card Type: Wi-Fi
      MAC Address: 00:11:22:33:44:55
      Supported PHY Modes: 802.11 a/b/g/n/ac/ax
      Status: Connected
      Current Network Information:
        Example:
          PHY Mode: 802.11ax
          Channel: 52 (5GHz, 160MHz)
          Security: WPA2 Personal
          Signal / Noise: -36 dBm / -92 dBm
          Transmit Rate: 286
    awdl0:
      Current Network Information:
        Other:
          Security: Unavailable
"""
        details = wifi_diagnostics._parse_mac_profiler(output, "en0")

        self.assertEqual(details["Wi-Fi adapter"], "Wi-Fi")
        self.assertEqual(details["Wi-Fi adapter MAC"], "00:11:22:33:44:55")
        self.assertEqual(details["Wi-Fi connection status"], "Connected")
        self.assertEqual(details["Wi-Fi SSID"], "Example")
        self.assertEqual(details["Wi-Fi mode"], "802.11ax")
        self.assertEqual(details["Wi-Fi channel"], "52 (5GHz, 160MHz)")
        self.assertEqual(details["Wi-Fi security"], "WPA2 Personal")
        self.assertEqual(details["Wi-Fi link rate"], "286")

    def test_windows_parser_extracts_radio_and_security_settings(self) -> None:
        output = """    Name                   : Wi-Fi
    SSID                   : Example
    BSSID                  : 00:11:22:33:44:55
    Radio type             : 802.11ax
    Channel                : 52
    Signal                 : 92%
    Receive rate (Mbps)    : 1200
    Transmit rate (Mbps)   : 960
    Authentication         : WPA3-Personal
    Cipher                 : CCMP
"""
        details = wifi_diagnostics._parse_windows_wlan(output)

        self.assertEqual(details["Wi-Fi interface"], "Wi-Fi")
        self.assertEqual(details["Wi-Fi SSID"], "Example")
        self.assertEqual(details["Wi-Fi signal"], "92%")
        self.assertEqual(details["Wi-Fi security"], "WPA3-Personal")
        self.assertEqual(details["Wi-Fi cipher"], "CCMP")

    @patch("wifi_diagnostics.socket.create_connection")
    @patch("wifi_diagnostics.socket.getaddrinfo")
    @patch("wifi_diagnostics.diagnostics.command", return_value=("reply", None))
    @patch("wifi_diagnostics.platform.system", return_value="Darwin")
    def test_diagnostics_pass_when_connection_checks_succeed(
        self,
        _system: object,
        _command: object,
        _dns: object,
        connection: object,
    ) -> None:
        connection.return_value = nullcontext()
        result = wifi_diagnostics.run_wifi_diagnostics({
            "Wi-Fi interface": "en0",
            "Wi-Fi SSID": "Example",
            "Wi-Fi IPv4": "192.0.2.10",
            "Wi-Fi gateway": "192.0.2.1",
        })

        self.assertTrue(all(check["status"] == "PASS" for check in result["checks"]))
        self.assertTrue(result["recommendations"][0].startswith("All checks passed"))

    @patch("wifi_diagnostics.socket.create_connection", side_effect=OSError("blocked"))
    @patch("wifi_diagnostics.socket.getaddrinfo", side_effect=OSError("no resolver"))
    @patch("wifi_diagnostics.diagnostics.command", return_value=(None, "timeout"))
    @patch("wifi_diagnostics.platform.system", return_value="Darwin")
    def test_failed_checks_return_targeted_recommendations(
        self,
        _system: object,
        _command: object,
        _dns: object,
        _connection: object,
    ) -> None:
        result = wifi_diagnostics.run_wifi_diagnostics({
            "Wi-Fi interface": "en0",
            "Wi-Fi SSID": "Unavailable",
            "Wi-Fi IPv4": "169.254.1.2",
            "Wi-Fi gateway": "192.0.2.1",
        })

        self.assertEqual(result["checks"][1]["status"], "CHECK")
        self.assertEqual(result["checks"][2]["status"], "CHECK")
        self.assertTrue(any("DHCP lease" in item for item in result["recommendations"]))
        self.assertTrue(any("DNS" in item for item in result["recommendations"]))


if __name__ == "__main__":
    unittest.main()
