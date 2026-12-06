import Darwin
import SwiftUI
import UIKit
import WebKit

@main
struct DeviceGlanceApp: App {
    init() {
        UIDevice.current.isBatteryMonitoringEnabled = true
    }

    var body: some Scene {
        WindowGroup {
            DeviceGlanceWebView()
                .preferredColorScheme(.dark)
        }
    }
}

private struct DeviceGlanceWebView: UIViewRepresentable {
    func makeUIView(context: Context) -> WKWebView {
        let configuration = WKWebViewConfiguration()
        let contentController = WKUserContentController()

        do {
            let script = try DeviceMetrics.javascript()
            contentController.addUserScript(
                WKUserScript(
                    source: script,
                    injectionTime: .atDocumentStart,
                    forMainFrameOnly: true
                )
            )
        } catch {
            let webView = WKWebView(frame: .zero, configuration: configuration)
            webView.loadHTMLString(
                "<main><h1>DeviceGlance could not prepare native device details.</h1><p>\(error.localizedDescription)</p></main>",
                baseURL: nil
            )
            return webView
        }

        configuration.userContentController = contentController
        let webView = WKWebView(frame: .zero, configuration: configuration)
        webView.navigationDelegate = context.coordinator
        webView.scrollView.contentInsetAdjustmentBehavior = .automatic

        guard
            let webRoot = Bundle.main.resourceURL?.appendingPathComponent("Web", isDirectory: true),
            FileManager.default.fileExists(atPath: webRoot.appendingPathComponent("index.html").path)
        else {
            webView.loadHTMLString(
                "<main><h1>DeviceGlance dashboard assets are missing.</h1><p>Rebuild the iOS app after running prepare-web-assets.sh.</p></main>",
                baseURL: nil
            )
            return webView
        }

        webView.loadFileURL(
            webRoot.appendingPathComponent("index.html"),
            allowingReadAccessTo: webRoot
        )
        return webView
    }

    func updateUIView(_ webView: WKWebView, context: Context) {}

    func makeCoordinator() -> Coordinator {
        Coordinator()
    }

    final class Coordinator: NSObject, WKNavigationDelegate {
        func webView(
            _ webView: WKWebView,
            decidePolicyFor navigationAction: WKNavigationAction,
            decisionHandler: @escaping (WKNavigationActionPolicy) -> Void
        ) {
            guard let url = navigationAction.request.url else {
                decisionHandler(.cancel)
                return
            }
            guard !url.isFileURL else {
                decisionHandler(.allow)
                return
            }

            decisionHandler(.cancel)
            UIApplication.shared.open(url)
        }

        func webView(
            _ webView: WKWebView,
            didFinish navigation: WKNavigation!
        ) {
            webView.evaluateJavaScript(
                """
                document.getElementById("desktop-download")?.style.setProperty("display", "none", "important");
                document.getElementById("install-button")?.style.setProperty("display", "none", "important");
                """
            ) { _, error in
                if let error {
                    NSLog("Could not hide web-only controls: %@", error.localizedDescription)
                }
            }
        }
    }
}

private enum DeviceMetrics {
    static func javascript() throws -> String {
        let screen = UIScreen.main
        let batteryLevel = UIDevice.current.batteryLevel
        let metrics: [String: Any] = [
            "getDeviceName": UIDevice.current.model,
            "getArchitecture": architecture,
            "getOsVersion": "\(UIDevice.current.systemName) \(UIDevice.current.systemVersion)",
            "getDeviceMemory": String(
                format: "%.1f GB",
                Double(ProcessInfo.processInfo.physicalMemory) / 1_073_741_824
            ),
            "getLogicalCPUCount": String(ProcessInfo.processInfo.activeProcessorCount),
            "getUptime": uptime,
            "getRunningProcessCount": "Not exposed by iOS",
            "getSystemStorage": systemStorage,
            "getBatteryLevel": batteryLevel >= 0
                ? String(Int((batteryLevel * 100).rounded()))
                : "",
            "isBatteryCharging": UIDevice.current.batteryState == .charging
                || UIDevice.current.batteryState == .full,
            "getWifiPrivateIPAddress": wifiIPv4Address,
            "getNativePixelResolution": "\(Int(screen.nativeBounds.width)) × \(Int(screen.nativeBounds.height)) px",
            "getConnectedDisplayCount": String(UIScreen.screens.count),
            "getConnectedDisplays": connectedDisplays,
            "getGraphicsAdapters": "Not exposed by iOS",
            "getRefreshRate": "\(screen.maximumFramesPerSecond) Hz",
            "getScreenType": "Not reported by iOS",
            "getPeakBrightnessNits": "Not reported by iOS"
        ]
        let data = try JSONSerialization.data(withJSONObject: metrics, options: [.sortedKeys])
        guard let json = String(data: data, encoding: .utf8) else {
            throw DeviceMetricsError.invalidEncoding
        }
        return """
        (() => {
          const metrics = \(json);
          window.DeviceGlanceNative = Object.fromEntries(
            Object.entries(metrics).map(([name, value]) => [name, () => value])
          );
        })();
        """
    }

    private static var architecture: String {
        #if arch(arm64)
        return "arm64 · 64-bit"
        #elseif arch(x86_64)
        return "x86_64 · 64-bit"
        #else
        return "Not reported by iOS"
        #endif
    }

    private static var connectedDisplays: String {
        UIScreen.screens.enumerated().map { index, display in
            let name = display === UIScreen.main ? "Main display" : "External display \(index)"
            return "\(name) (\(Int(display.nativeBounds.width)) × \(Int(display.nativeBounds.height)) px)"
        }.joined(separator: "; ")
    }

    private static var uptime: String {
        let uptimeSeconds = Int(ProcessInfo.processInfo.systemUptime)
        let days = uptimeSeconds / 86_400
        let hours = (uptimeSeconds % 86_400) / 3_600
        let minutes = (uptimeSeconds % 3_600) / 60
        return "\(days) days, \(hours) hours, \(minutes) minutes"
    }

    private static var systemStorage: String {
        let url = URL(fileURLWithPath: NSHomeDirectory())
        guard
            let values = try? url.resourceValues(forKeys: [
                .volumeTotalCapacityKey,
                .volumeAvailableCapacityForImportantUsageKey
            ]),
            let total = values.volumeTotalCapacity,
            let available = values.volumeAvailableCapacityForImportantUsage
        else {
            return "Not reported by iOS"
        }
        let gigabyte = 1_073_741_824.0
        return String(format: "%.1f GB total · %.1f GB available",
                      Double(total) / gigabyte,
                      Double(available) / gigabyte)
    }

    private static var wifiIPv4Address: String {
        var addresses: UnsafeMutablePointer<ifaddrs>?
        guard getifaddrs(&addresses) == 0, let firstAddress = addresses else {
            return "Unavailable"
        }
        defer { freeifaddrs(addresses) }

        var currentAddress: UnsafeMutablePointer<ifaddrs>? = firstAddress
        while let address = currentAddress {
            let interface = address.pointee
            if
                String(cString: interface.ifa_name) == "en0",
                let socketAddress = interface.ifa_addr,
                socketAddress.pointee.sa_family == UInt8(AF_INET)
            {
                var ipv4Address = socketAddress.withMemoryRebound(
                    to: sockaddr_in.self,
                    capacity: 1
                ) { $0.pointee.sin_addr }
                var buffer = [CChar](repeating: 0, count: Int(INET_ADDRSTRLEN))
                if inet_ntop(AF_INET, &ipv4Address, &buffer, socklen_t(buffer.count)) != nil {
                    return String(cString: buffer)
                }
            }
            currentAddress = interface.ifa_next
        }
        return "Not connected to Wi-Fi"
    }
}

private enum DeviceMetricsError: Error {
    case invalidEncoding
}
