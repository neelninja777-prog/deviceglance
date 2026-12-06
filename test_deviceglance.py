import json
import os
import queue
import tempfile
import unittest
from contextlib import nullcontext, redirect_stderr
from io import StringIO
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from unittest.mock import Mock, patch

import Debug
import DeviceGlance
import hardware_diagnostics
import local_ai
import security_diagnostics
import snapshot_store
import storage_cleaner
import wifi_diagnostics


class DeviceGlanceHelperTests(unittest.TestCase):
    def test_routine_refresh_preserves_loaded_advanced_wifi_details(self) -> None:
        app = DeviceGlance.DeviceGlanceApp.__new__(DeviceGlance.DeviceGlanceApp)
        app.refresh_queue = queue.Queue()
        app.refresh_queue.put((
            "report",
            {"CPU activity": "3.0%", "Wi-Fi channel": "Open Wi-Fi diagnostics to load"},
        ))
        app.refreshing = True
        app.refresh_button = Mock()
        app.status = Mock()
        app.root = Mock()
        app.root.after.return_value = "timer"
        app.current_page = "Wi-Fi diagnostics"
        app.report = {
            "Wi-Fi IPv4": "192.0.2.10",
            "Wi-Fi SSID": "Example network",
            "Wi-Fi channel": "52 (5GHz, 160MHz)",
        }
        app.wifi_details_loaded = True
        app.wifi_details_loading = False
        app.wifi_advanced_details = {"Wi-Fi channel": "52 (5GHz, 160MHz)"}
        app._render_report = Mock()
        app._load_wifi_details = Mock()
        app.refresh_timer = None

        app._poll_refresh()

        self.assertEqual(
            app.report["Wi-Fi channel"],
            "52 (5GHz, 160MHz)",
        )
        self.assertEqual(app.report["Wi-Fi IPv4"], "192.0.2.10")
        self.assertEqual(app.report["Wi-Fi SSID"], "Example network")
        self.assertTrue(app.wifi_details_loaded)
        app._load_wifi_details.assert_not_called()
        app._refresh = Mock()
        app.root.after.call_args.args[1]()
        app._refresh.assert_called_once_with(refresh_wifi=False)

    def test_collect_report_can_skip_wifi_collection(self) -> None:
        with (
            patch("DeviceGlance.wifi_diagnostics.collect_wifi_details") as collector,
            patch(
                "DeviceGlance.security_diagnostics.collect_firewall_status",
                return_value="Enabled",
            ),
        ):
            report = DeviceGlance.collect_report(
                "1920 × 1080 px",
                include_wifi=False,
            )

        collector.assert_not_called()
        self.assertNotIn("Wi-Fi interface", report)
        self.assertEqual(report["Firewall status"], "Enabled")

    def test_display_details_requeries_connected_monitors_on_each_scan(self) -> None:
        one_display = (
            "D|\\\\.\\DISPLAY1|1920|1080|True\nG|Adapter One\nR|60",
            None,
        )
        two_displays = (
            "D|\\\\.\\DISPLAY1|1920|1080|True\n"
            "D|\\\\.\\DISPLAY2|2560|1440|False\nG|Adapter One\nR|60",
            None,
        )
        with (
            patch("Debug.platform.system", return_value="Windows"),
            patch("Debug.command", side_effect=[one_display, two_displays]) as command,
        ):
            first = Debug.display_details()
            second = Debug.display_details()

        self.assertEqual(first["Display count"], "1")
        self.assertEqual(second["Display count"], "2")
        self.assertEqual(command.call_count, 2)

    def test_opening_wifi_page_does_not_load_radio_details(self) -> None:
        app = DeviceGlance.DeviceGlanceApp.__new__(DeviceGlance.DeviceGlanceApp)
        app.current_page = "Overview"
        app.pages = {"Wi-Fi diagnostics": Mock()}
        app.nav_buttons = {}
        app.page_canvas = Mock()
        app.page_title = Mock()
        app.page_subtitle = Mock()
        app._load_wifi_details = Mock()

        app._show_page("Wi-Fi diagnostics")

        app._load_wifi_details.assert_not_called()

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
            "getConnectedDisplayCount",
            "getConnectedDisplays",
            "getGraphicsAdapters",
        ):
            self.assertIn(method, android_source)
        for method in (
            "getUptime",
            "getRunningProcessCount",
            "getSystemStorage",
            "getWifiPrivateIPAddress",
            "getConnectedDisplayCount",
            "getConnectedDisplays",
            "getGraphicsAdapters",
        ):
            self.assertIn(method, ios_source)
        self.assertIn("showNativeRuntime", web_source)
        self.assertIn("uptime-value", html_source)
        self.assertIn("processes-value", html_source)
        self.assertIn("system-storage-value", html_source)
        self.assertIn("getUsedDeviceMemory", web_source)
        self.assertIn("getAvailableDeviceMemory", web_source)
        self.assertIn("getConnectedDisplayCount", web_source)
        self.assertIn("getConnectedDisplays", web_source)
        self.assertIn("memory-used-value", html_source)
        self.assertIn("memory-available-value", html_source)
        self.assertIn("connected-display-count-value", html_source)
        self.assertIn("connected-displays-value", html_source)
        self.assertIn("graphics-adapters-value", html_source)
        self.assertIn('textContent = `Install on ${platform}`', web_source)
        self.assertIn('showInstallGuide({ scroll: false })', web_source)
        for system in ("iOS", "Android", "macOS", "Windows", "Linux", "ChromeOS"):
            self.assertIn(f"{system}: [", web_source)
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

    def test_macos_display_report_detects_multiple_displays_and_gpu(self) -> None:
        profiler_output = """Graphics/Displays:

    Apple M-series:
      Chipset Model: Apple M-series
      Displays:
        Color LCD:
          Display Type: Built-in Liquid Retina Display
          Resolution: 2408 x 1506 Retina
          Main Display: Yes
        Studio Display:
          Display Type: LCD
          Resolution: 5120 x 2880
          Main Display: No
"""
        with (
            patch("Debug.platform.system", return_value="Darwin"),
            patch("Debug.command", return_value=(profiler_output, None)),
            patch("Debug._mac_display_refresh_rate", return_value="60 Hz"),
        ):
            details = Debug.display_details()

        self.assertEqual(details["Display count"], "2")
        self.assertIn("Studio Display (5120 x 2880)", details["Connected displays"])
        self.assertEqual(details["Graphics adapters"], "Apple M-series")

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
            "Feature request",
            "5 / 5",
            "Please add signal history & export.",
        )
        parsed = urlsplit(uri)

        self.assertEqual(parsed.scheme, "mailto")
        self.assertEqual(parsed.path, "neelninja777@gmail.com")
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
        with patch(
            "DeviceGlance.security_diagnostics.collect_firewall_status",
            return_value="Enabled",
        ):
            report = DeviceGlance.collect_report("1920 × 1080 px")

        self.assertEqual(report["Device model"], "Test Model")
        self.assertEqual(report["Display refresh rate"], "60 Hz")
        self.assertEqual(report["Display frame period (ms)"], "16.67 ms")
        self.assertEqual(report["Processor"], "Test CPU")
        self.assertEqual(report["RAM total"], "8.0 GB")
        self.assertEqual(report["RAM available"], "3.0 GB")
        self.assertEqual(report["RAM use percentage"], "62.5%")
        self.assertEqual(report["OS family"], DeviceGlance.platform.system())
        self.assertEqual(report["Python implementation"], DeviceGlance.platform.python_implementation())
        self.assertIn(report["Application mode"], {"Python source", "Packaged desktop app"})
        self.assertEqual(report["System drive free"], "60.0 GB")
        self.assertEqual(report["Wi-Fi interface"], "en0")
        self.assertEqual(report["Wi-Fi IPv4"], "192.0.2.10")
        self.assertEqual(report["Wi-Fi SSID"], "Test Network")
        self.assertEqual(report["Battery"], "75% (charging)")
        self.assertEqual(report["Firewall status"], "Enabled")
        self.assertEqual(report["Running processes"], "42")
        self.assertEqual(report["Screen resolution"], "1920 × 1080 px")
        health = json.loads(report["Hardware health assessment"])
        self.assertIn(health["status"], {"NO WARNING SIGNALS", "ATTENTION"})

    def test_windows_display_parser_keeps_all_connected_displays_and_adapters(self) -> None:
        displays, refresh, adapters = Debug._parse_windows_display_output(
            "D|\\\\.\\DISPLAY1|1920|1080|True\n"
            "D|\\\\.\\DISPLAY2|2560|1440|False\n"
            "G|Adapter One\nG|Adapter Two\nR|144"
        )

        self.assertEqual(len(displays), 2)
        self.assertEqual(displays[1]["Resolution"], "2560 × 1440 px")
        self.assertEqual(refresh, "144 Hz")
        self.assertEqual(adapters, ["Adapter One", "Adapter Two"])

    def test_xrandr_parser_keeps_all_connected_displays(self) -> None:
        displays, refresh = Debug._parse_xrandr_displays(
            "eDP-1 connected primary 1920x1080+0+0\n"
            "   1920x1080  60.00*+\n"
            "HDMI-1 connected 2560x1440+1920+0\n"
            "   2560x1440  59.95*"
        )

        self.assertEqual(len(displays), 2)
        self.assertEqual(displays[0]["Main Display"], "Yes")
        self.assertEqual(displays[1]["Resolution"], "2560 × 1440 px")
        self.assertEqual(refresh, "60 Hz")


class SnapshotStoreTests(unittest.TestCase):
    def test_saves_loads_lists_and_deletes_sqlite_snapshots(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            database = Path(temporary_directory) / "snapshots.sqlite3"
            report = {
                "Device model": "Test Laptop",
                "CPU activity": "12%",
                "Wi-Fi IPv4": "192.0.2.10",
            }

            snapshot_id = snapshot_store.save_snapshot(report, database)
            listed = snapshot_store.list_snapshots(database)
            loaded = snapshot_store.load_snapshot(snapshot_id, database)

            self.assertEqual(len(listed), 1)
            self.assertEqual(listed[0].snapshot_id, snapshot_id)
            self.assertEqual(listed[0].device_model, "Test Laptop")
            self.assertEqual(loaded, report)
            self.assertTrue(snapshot_store.delete_snapshot(snapshot_id, database))
            self.assertIsNone(snapshot_store.load_snapshot(snapshot_id, database))
            self.assertFalse(snapshot_store.delete_snapshot(snapshot_id, database))

    def test_rejects_empty_or_non_string_snapshot_data(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            database = Path(temporary_directory) / "snapshots.sqlite3"

            with self.assertRaises(ValueError):
                snapshot_store.save_snapshot({}, database)
            with self.assertRaises(ValueError):
                snapshot_store.save_snapshot({"RAM": 16}, database)  # type: ignore[dict-item]


class LocalAITests(unittest.TestCase):
    @patch("local_ai.http.client.HTTPConnection")
    def test_sends_current_report_to_loopback_only(self, connection_factory: Mock) -> None:
        connection = connection_factory.return_value
        connection.getresponse.return_value.status = 200
        connection.getresponse.return_value.read.return_value = (
            b'{"response":"Check the router status."}'
        )

        answer = local_ai.answer_question(
            {"Device model": "Test Laptop", "Wi-Fi IPv4": "192.0.2.10"},
            "Why is my connection slow?",
        )

        self.assertEqual(answer, "Check the router status.")
        connection_factory.assert_called_once_with("127.0.0.1", 11434, timeout=90)
        args, kwargs = connection.request.call_args
        request_payload = json.loads(kwargs["body"])
        self.assertEqual(args[:2], ("POST", "/api/generate"))
        self.assertEqual(request_payload["model"], "llama3.2")
        self.assertIn("192.0.2.10", request_payload["prompt"])
        self.assertIn("Why is my connection slow?", request_payload["prompt"])
        connection.close.assert_called_once()

    @patch("local_ai.http.client.HTTPConnection")
    def test_uses_the_selected_local_model(self, connection_factory: Mock) -> None:
        connection = connection_factory.return_value
        connection.getresponse.return_value.status = 200
        connection.getresponse.return_value.read.return_value = b'{"response":"Local answer."}'

        answer = local_ai.answer_question(
            {"Device model": "Test Laptop"},
            "Explain the RAM reading.",
            model_name="deviceglance-test-model",
        )

        self.assertEqual(answer, "Local answer.")
        request_payload = json.loads(connection.request.call_args.kwargs["body"])
        self.assertEqual(request_payload["model"], "deviceglance-test-model")
        connection_factory.assert_called_once_with("127.0.0.1", 11434, timeout=90)

    @patch("local_ai.http.client.HTTPConnection")
    def test_reports_unavailable_local_model_without_fallback(self, connection_factory: Mock) -> None:
        connection_factory.return_value.request.side_effect = OSError("refused")

        with self.assertRaisesRegex(local_ai.LocalAIError, "127.0.0.1:11434"):
            local_ai.answer_question({"Device model": "Test Laptop"}, "Explain the CPU reading.")

        connection_factory.return_value.close.assert_called_once()

    def test_rejects_empty_or_oversized_questions(self) -> None:
        with self.assertRaises(ValueError):
            local_ai.answer_question({"Device model": "Test"}, " ")
        with self.assertRaises(ValueError):
            local_ai.answer_question({"Device model": "Test"}, "x" * 1201)
        with self.assertRaises(ValueError):
            local_ai.answer_question(
                {"Device model": "Test"},
                "Explain the CPU reading.",
                model_name="bad model name",
            )

    @patch("local_ai.subprocess.run")
    @patch("local_ai.shutil.which", return_value="/usr/bin/ollama")
    def test_imports_user_gguf_through_local_ollama(
        self,
        _which: Mock,
        run: Mock,
    ) -> None:
        captured: dict[str, str] = {}

        def finish_import(command: list[str], **_options: object) -> Mock:
            modelfile = Path(command[command.index("-f") + 1])
            captured["content"] = modelfile.read_text(encoding="utf-8")
            return Mock(returncode=0, stdout="", stderr="")

        run.side_effect = finish_import
        with tempfile.TemporaryDirectory() as temporary_directory:
            model_path = Path(temporary_directory) / "custom model.gguf"
            model_path.write_bytes(b"GGUF")

            model_name = local_ai.import_gguf_model(model_path)

            command = run.call_args.args[0]
            options = run.call_args.kwargs
            self.assertEqual(command[:2], ["/usr/bin/ollama", "create"])
            self.assertRegex(model_name, r"^deviceglance-custom-model-[0-9a-f]{8}$")
            self.assertEqual(options["timeout"], 3600)
            self.assertFalse(options.get("shell", False))
            self.assertEqual(options["env"]["OLLAMA_HOST"], "127.0.0.1:11434")
            self.assertEqual(
                captured["content"],
                f'FROM "{model_path.resolve()}"\n',
            )

    @patch("local_ai.shutil.which", return_value=None)
    def test_requires_local_ollama_to_import_gguf(self, _which: Mock) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            model_path = Path(temporary_directory) / "model.gguf"
            model_path.write_bytes(b"GGUF")
            with self.assertRaisesRegex(local_ai.LocalAIError, "Ollama command-line tool"):
                local_ai.import_gguf_model(model_path)


class SecurityDiagnosticsTests(unittest.TestCase):
    @patch("security_diagnostics.platform.system", return_value="Darwin")
    @patch(
        "security_diagnostics.diagnostics.command",
        return_value=("Firewall is enabled (State = 1)", None),
    )
    def test_reads_macos_firewall_state_without_changing_it(
        self,
        command: Mock,
        _system: Mock,
    ) -> None:
        self.assertEqual(
            security_diagnostics.collect_firewall_status(),
            "Enabled (macOS firewall)",
        )
        command.assert_called_once_with(
            ["/usr/libexec/ApplicationFirewall/socketfilterfw", "--getglobalstate"]
        )

    @patch("security_diagnostics.platform.system", return_value="Windows")
    @patch(
        "security_diagnostics.diagnostics.command",
        return_value=(
            "Domain|True\nPrivate|True\nPublic|True",
            None,
        ),
    )
    def test_checks_all_windows_firewall_profiles(
        self,
        command: Mock,
        _system: Mock,
    ) -> None:
        self.assertEqual(
            security_diagnostics.collect_firewall_status(),
            "Enabled (all Windows profiles)",
        )
        self.assertEqual(command.call_args.kwargs["timeout"], 8)

    @patch("security_diagnostics.platform.system", return_value="Linux")
    @patch(
        "security_diagnostics.diagnostics.command",
        return_value=("Status: active", None),
    )
    def test_reads_linux_ufw_state(
        self,
        command: Mock,
        _system: Mock,
    ) -> None:
        self.assertEqual(
            security_diagnostics.collect_firewall_status(),
            "Enabled (UFW)",
        )
        command.assert_called_once_with(["ufw", "status"])


class HardwareDiagnosticsTests(unittest.TestCase):
    def test_bytes_parser_accepts_commas_in_large_values(self) -> None:
        self.assertEqual(
            hardware_diagnostics._bytes_from_text("1,024 MB"),
            1024 * 1024**2,
        )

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

    def test_linux_terminal_scan_reads_only_available_sensor_files(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            hwmon = Path(temporary_directory) / "class" / "hwmon" / "hwmon0"
            hwmon.mkdir(parents=True)
            (hwmon / "name").write_text("k10temp", encoding="ascii")
            (hwmon / "temp1_label").write_text("Tctl", encoding="ascii")
            (hwmon / "temp1_input").write_text("61500", encoding="ascii")
            (hwmon / "fan1_input").write_text("1200", encoding="ascii")

            temperatures, fans = hardware_diagnostics._read_linux_sensors(
                Path(temporary_directory)
            )

        self.assertEqual(temperatures, ["k10temp Tctl: 61.5 °C"])
        self.assertEqual(fans, ["k10temp fan1: 1200 RPM"])

    @patch("hardware_diagnostics.platform.system", return_value="Darwin")
    @patch(
        "hardware_diagnostics.diagnostics.command",
        side_effect=[
            (
                "Battery Information:\n  Cycle Count: 35\n  Condition: Normal\n"
                "  Maximum Capacity: 98%",
                None,
            ),
            ("SMART Status: Verified", None),
        ],
    )
    def test_macos_terminal_scan_reports_health_without_serial_numbers(
        self, _command: Mock, _system: Mock
    ) -> None:
        details = hardware_diagnostics.collect_extended_hardware_details()

        self.assertEqual(details["Battery cycle count"], "35")
        self.assertEqual(details["Battery condition"], "Normal")
        self.assertEqual(details["Battery maximum capacity"], "98%")
        self.assertEqual(details["System drive SMART status"], "Verified")
        self.assertNotIn("Battery health", details)
        self.assertNotIn("serial", " ".join(details).lower())

    @patch("hardware_diagnostics.platform.system", return_value="Windows")
    @patch(
        "hardware_diagnostics.diagnostics.command",
        return_value=("Baseboard: Example Board", None),
    )
    def test_windows_terminal_scan_uses_read_only_cim_inventory(
        self, command: Mock, _system: Mock
    ) -> None:
        details = hardware_diagnostics.collect_extended_hardware_details()

        self.assertIn("Baseboard: Example Board", details.values())
        powershell_command = command.call_args.args[0][-1]
        self.assertIn("Get-CimInstance Win32_PhysicalMemory", powershell_command)
        self.assertIn("Get-PhysicalDisk", powershell_command)
        self.assertIn("BatteryStaticData", powershell_command)
        self.assertIn("BatteryFullChargedCapacity", powershell_command)
        self.assertNotIn("SerialNumber", powershell_command)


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
        self.assertTrue(any("power-cycle" in item for item in result["recommendations"]))
        self.assertTrue(any("contact the ISP" in item for item in result["recommendations"]))

    @patch("wifi_diagnostics.socket.create_connection")
    @patch("wifi_diagnostics.socket.getaddrinfo", side_effect=OSError("resolver failed"))
    @patch("wifi_diagnostics.diagnostics.command", return_value=("reply", None))
    @patch("wifi_diagnostics.platform.system", return_value="Darwin")
    def test_dns_specific_recommendation_when_internet_endpoint_is_reachable(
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

        self.assertTrue(any(
            "endpoint responded but DNS lookup failed" in item
            for item in result["recommendations"]
        ))

    @patch("wifi_diagnostics.socket.create_connection", side_effect=OSError("offline"))
    @patch("wifi_diagnostics.socket.getaddrinfo")
    @patch("wifi_diagnostics.diagnostics.command", return_value=("reply", None))
    @patch("wifi_diagnostics.platform.system", return_value="Darwin")
    def test_modem_and_isp_recommendation_when_dns_works_but_internet_fails(
        self,
        _system: object,
        _command: object,
        dns: object,
        _connection: object,
    ) -> None:
        dns.return_value = [(2, 1, 6, "", ("93.184.216.34", 443))]
        result = wifi_diagnostics.run_wifi_diagnostics({
            "Wi-Fi interface": "en0",
            "Wi-Fi SSID": "Example",
            "Wi-Fi IPv4": "192.0.2.10",
            "Wi-Fi gateway": "192.0.2.1",
        })

        self.assertTrue(any(
            "modem/router Internet or Online light" in item
            for item in result["recommendations"]
        ))


class StorageCleanerTests(unittest.TestCase):
    def test_scan_sizes_only_known_folder_contents_and_clear_keeps_symlink_targets(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            base = Path(temporary_directory)
            cache_root = base / "cache"
            cache_folder = cache_root / "browser"
            external_folder = base / "outside"
            cache_folder.mkdir(parents=True)
            external_folder.mkdir()
            (cache_folder / "cache.bin").write_bytes(b"cache-data")
            (external_folder / "important.bin").write_bytes(b"keep-this")
            os.symlink(external_folder, cache_folder / "external-link")

            folders = storage_cleaner.scan_cache_folders([cache_root])

            self.assertEqual(len(folders), 1)
            self.assertEqual(folders[0].size_bytes, len(b"cache-data"))
            removed, errors = storage_cleaner.clear_cache_folders(
                folders,
                roots=[cache_root],
            )

            self.assertEqual(removed, len(b"cache-data"))
            self.assertEqual(errors, [])
            self.assertTrue((external_folder / "important.bin").exists())
            self.assertTrue((cache_folder / "external-link").is_symlink())
            self.assertEqual(list(cache_folder.iterdir()), [cache_folder / "external-link"])

    def test_clear_rejects_folder_outside_recognized_cache_root(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            base = Path(temporary_directory)
            allowed_root = base / "cache"
            outside_folder = base / "documents"
            allowed_root.mkdir()
            outside_folder.mkdir()
            (outside_folder / "important.txt").write_text("keep", encoding="utf-8")
            selected = storage_cleaner.CacheFolder(
                outside_folder.name,
                outside_folder,
                4,
            )

            removed, errors = storage_cleaner.clear_cache_folders(
                [selected],
                roots=[allowed_root],
            )

            self.assertEqual(removed, 0)
            self.assertTrue(errors)
            self.assertTrue((outside_folder / "important.txt").exists())


if __name__ == "__main__":
    unittest.main()
