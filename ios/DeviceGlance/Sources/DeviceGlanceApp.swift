import Darwin
import SwiftUI
import UIKit
import UniformTypeIdentifiers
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
        contentController.add(DeviceGlanceNativeHandler(), name: "deviceGlanceNative")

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
            "getBatteryWear": "Battery wear and cycle count are not exposed to iOS apps. Check Settings → Battery → Battery Health & Charging.",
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
          const nativeBridge = Object.fromEntries(
            Object.entries(metrics).map(([name, value]) => [name, () => value])
          );
          nativeBridge.supportsWireGuard = () => true;
          const pendingRequests = new Map();
          window.__deviceGlanceNativeResponse = (requestId, result) => {
            const pending = pendingRequests.get(requestId);
            if (!pending) return;
            pendingRequests.delete(requestId);
            pending.resolve(result);
          };
          nativeBridge.request = (action, payloadJson = "{}") => new Promise((resolve, reject) => {
            const requestId = `deviceglance-${Date.now()}-${Math.random().toString(36).slice(2)}`;
            pendingRequests.set(requestId, { resolve, reject });
            try {
              window.webkit.messageHandlers.deviceGlanceNative.postMessage({
                id: requestId,
                action,
                payload: JSON.parse(payloadJson)
              });
            } catch (error) {
              pendingRequests.delete(requestId);
              reject(error);
            }
          });
          window.DeviceGlanceNative = nativeBridge;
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

private final class DeviceGlanceNativeHandler: NSObject, WKScriptMessageHandler, UIDocumentPickerDelegate {
    private var pendingWireGuardImport: (requestId: String, webView: WKWebView)?

    func userContentController(
        _ userContentController: WKUserContentController,
        didReceive message: WKScriptMessage
    ) {
        guard
            let body = message.body as? [String: Any],
            let requestId = body["id"] as? String,
            let action = body["action"] as? String,
            let webView = message.webView
        else {
            NSLog("Ignored malformed DeviceGlance native request.")
            return
        }

        if action == "importWireGuardProfile" {
            presentWireGuardPicker(requestId: requestId, webView: webView)
            return
        }

        if [
            "getWireGuardStatus",
            "startWireGuard",
            "stopWireGuard",
            "forgetWireGuardProfile"
        ].contains(action) {
            let completion: ([String: Any]) -> Void = { result in
                DispatchQueue.main.async {
                    self.respond(to: requestId, with: result, in: webView)
                }
            }
            switch action {
            case "getWireGuardStatus":
                WireGuardVPNStore.status(completion: completion)
            case "startWireGuard":
                WireGuardVPNStore.connect(completion: completion)
            case "stopWireGuard":
                WireGuardVPNStore.disconnect(completion: completion)
            default:
                WireGuardVPNStore.forgetProfile(completion: completion)
            }
            return
        }

        if [
            "saveSnapshot",
            "listSnapshots",
            "loadSnapshot",
            "deleteSnapshot"
        ].contains(action) {
            do {
                let payload = body["payload"] as? [String: Any] ?? [:]
                let result = try SnapshotStore().execute(action: action, payload: payload)
                respond(to: requestId, with: result, in: webView)
            } catch {
                respond(
                    to: requestId,
                    with: ["ok": false, "error": error.localizedDescription],
                    in: webView
                )
            }
            return
        }

        if action == "loadOsLifecycle" {
            loadOsLifecycle(
                payload: body["payload"] as? [String: Any] ?? [:],
                requestId: requestId,
                webView: webView
            )
            return
        }

        switch action {
        case "getAppCacheUsage":
            do {
                let bytes = try cacheDirectorySize()
                respond(
                    to: requestId,
                    with: [
                        "ok": true,
                        "bytes": bytes,
                        "sizeKnown": false,
                        "canClear": true
                    ],
                    in: webView
                )
            } catch {
                respond(
                    to: requestId,
                    with: ["ok": false, "error": "Could not inspect the app cache: \(error.localizedDescription)"],
                    in: webView
                )
            }
        case "clearAppCache":
            do {
                let removedBytes = try clearCacheDirectory()
                WKWebsiteDataStore.default().removeData(
                    ofTypes: [WKWebsiteDataTypeDiskCache, WKWebsiteDataTypeMemoryCache],
                    modifiedSince: .distantPast
                ) { [weak webView] in
                    guard let webView else { return }
                    self.respond(
                        to: requestId,
                        with: ["ok": true, "removedBytes": removedBytes],
                        in: webView
                    )
                }
            } catch {
                respond(
                    to: requestId,
                    with: ["ok": false, "error": "Could not clear the app cache: \(error.localizedDescription)"],
                    in: webView
                )
            }
        default:
            respond(
                to: requestId,
                with: ["ok": false, "error": "Unsupported native storage action."],
                in: webView
            )
        }
    }

    private func presentWireGuardPicker(requestId: String, webView: WKWebView) {
        guard pendingWireGuardImport == nil else {
            respond(
                to: requestId,
                with: ["ok": false, "error": "A WireGuard profile import is already in progress."],
                in: webView
            )
            return
        }
        guard let presenter = webView.window?.rootViewController else {
            respond(
                to: requestId,
                with: ["ok": false, "error": "The profile picker could not be presented."],
                in: webView
            )
            return
        }
        let contentType = UTType(filenameExtension: "conf") ?? .plainText
        let picker = UIDocumentPickerViewController(
            forOpeningContentTypes: [contentType],
            asCopy: true
        )
        picker.delegate = self
        pendingWireGuardImport = (requestId, webView)
        presenter.present(picker, animated: true)
    }

    func documentPicker(
        _ controller: UIDocumentPickerViewController,
        didPickDocumentsAt urls: [URL]
    ) {
        guard let pending = pendingWireGuardImport else { return }
        pendingWireGuardImport = nil
        guard let url = urls.first else {
            respond(
                to: pending.requestId,
                with: ["ok": false, "error": "No WireGuard profile was selected."],
                in: pending.webView
            )
            return
        }
        do {
            let data = try readWireGuardProfile(at: url)
            WireGuardVPNStore.importProfile(data) { result in
                DispatchQueue.main.async {
                    self.respond(to: pending.requestId, with: result, in: pending.webView)
                }
            }
        } catch {
            respond(
                to: pending.requestId,
                with: ["ok": false, "error": error.localizedDescription],
                in: pending.webView
            )
        }
    }

    private func readWireGuardProfile(at url: URL) throws -> Data {
        guard let stream = InputStream(url: url) else {
            throw CocoaError(.fileReadNoSuchFile)
        }
        stream.open()
        defer { stream.close() }

        var data = Data()
        var buffer = [UInt8](repeating: 0, count: 8192)
        while true {
            let count = buffer.withUnsafeMutableBufferPointer { buffer -> Int in
                guard let baseAddress = buffer.baseAddress else { return -1 }
                return stream.read(baseAddress, maxLength: buffer.count)
            }
            if count < 0 {
                throw stream.streamError ?? CocoaError(.fileReadUnknown)
            }
            if count == 0 {
                return data
            }
            guard data.count + count <= 131_072 else {
                throw WireGuardProfileError.tooLarge
            }
            data.append(contentsOf: buffer.prefix(count))
        }
    }

    func documentPickerWasCancelled(_ controller: UIDocumentPickerViewController) {
        guard let pending = pendingWireGuardImport else { return }
        pendingWireGuardImport = nil
        respond(
            to: pending.requestId,
            with: ["ok": false, "error": "WireGuard profile import was cancelled."],
            in: pending.webView
        )
    }

    private func cacheDirectoryURL() throws -> URL {
        guard let url = FileManager.default.urls(
            for: .cachesDirectory,
            in: .userDomainMask
        ).first else {
            throw CocoaError(.fileNoSuchFile)
        }
        return url
    }

    private func loadOsLifecycle(
        payload: [String: Any],
        requestId: String,
        webView: WKWebView
    ) {
        let products: Set<String> = [
            "android", "ios", "macos", "windows", "ubuntu", "debian", "fedora"
        ]
        guard let product = payload["product"] as? String,
              products.contains(product),
              let url = URL(
                string: "https://endoflife.date/api/v1/products/\(product)"
              )
        else {
            respond(
                to: requestId,
                with: ["ok": false, "error": "Unsupported operating-system family."],
                in: webView
            )
            return
        }

        var request = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData)
        request.timeoutInterval = 10
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        request.setValue("DeviceGlance/1.0", forHTTPHeaderField: "User-Agent")
        URLSession.shared.dataTask(with: request) { data, response, error in
            let result: [String: Any]
            if let error {
                result = [
                    "ok": false,
                    "error": "Lifecycle lookup failed: \(error.localizedDescription)"
                ]
            } else if let response = response as? HTTPURLResponse,
                      response.statusCode == 200,
                      let data,
                      data.count <= 500_000,
                      let body = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
                      let lifecycle = body["result"] as? [String: Any],
                      let releases = lifecycle["releases"] as? [[String: Any]],
                      !releases.isEmpty
            {
                result = ["ok": true, "result": lifecycle]
            } else {
                result = [
                    "ok": false,
                    "error": "Lifecycle service returned an invalid, oversized, or unsuccessful response."
                ]
            }
            DispatchQueue.main.async {
                self.respond(to: requestId, with: result, in: webView)
            }
        }.resume()
    }

    private func cacheDirectorySize() throws -> Int64 {
        let directory = try cacheDirectoryURL()
        let children = try FileManager.default.contentsOfDirectory(
            at: directory,
            includingPropertiesForKeys: [.isDirectoryKey, .isSymbolicLinkKey, .fileSizeKey],
            options: []
        )
        return try children.reduce(Int64.zero) { total, child in
            total + (try itemSize(child))
        }
    }

    private func itemSize(_ url: URL) throws -> Int64 {
        let values = try url.resourceValues(forKeys: [
            .isDirectoryKey,
            .isSymbolicLinkKey,
            .fileSizeKey
        ])
        if values.isSymbolicLink == true {
            return 0
        }
        guard values.isDirectory == true else {
            return Int64(values.fileSize ?? 0)
        }
        let children = try FileManager.default.contentsOfDirectory(
            at: url,
            includingPropertiesForKeys: [.isDirectoryKey, .isSymbolicLinkKey, .fileSizeKey],
            options: []
        )
        return try children.reduce(Int64.zero) { total, child in
            total + (try itemSize(child))
        }
    }

    private func clearCacheDirectory() throws -> Int64 {
        let directory = try cacheDirectoryURL()
        let children = try FileManager.default.contentsOfDirectory(
            at: directory,
            includingPropertiesForKeys: [.isDirectoryKey, .isSymbolicLinkKey, .fileSizeKey],
            options: []
        )
        var removedBytes: Int64 = 0
        for child in children {
            removedBytes += try itemSize(child)
            try FileManager.default.removeItem(at: child)
        }
        return removedBytes
    }

    private func respond(
        to requestId: String,
        with result: [String: Any],
        in webView: WKWebView
    ) {
        do {
            let resultData = try JSONSerialization.data(
                withJSONObject: result,
                options: [.sortedKeys]
            )
            guard let resultJSON = String(data: resultData, encoding: .utf8) else {
                throw DeviceMetricsError.invalidEncoding
            }
            let requestIdJSON = try JSONSerialization.data(
                withJSONObject: requestId,
                options: [.fragmentsAllowed]
            )
            guard let quotedRequestId = String(data: requestIdJSON, encoding: .utf8) else {
                throw DeviceMetricsError.invalidEncoding
            }
            webView.evaluateJavaScript(
                "window.__deviceGlanceNativeResponse(\(quotedRequestId), \(resultJSON))"
            ) { _, error in
                if let error {
                    NSLog("Could not return native storage result: %@", error.localizedDescription)
                }
            }
        } catch {
            NSLog("Could not serialize native storage result: %@", error.localizedDescription)
        }
    }
}
