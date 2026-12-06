import Foundation
import NetworkExtension

enum WireGuardVPNStore {
    private static let profileKey = "wgQuickConfig"
    private static let displayName = "DeviceGlance WireGuard"

    static func status(completion: @escaping ([String: Any]) -> Void) {
        loadManager { manager, error in
            if let error {
                completion(failure(error))
                return
            }
            guard let manager else {
                completion(["ok": true, "active": false, "profileImported": false])
                return
            }
            let status = manager.connection.status
            completion([
                "ok": true,
                "active": status == .connecting
                    || status == .connected
                    || status == .reasserting
                    || status == .disconnecting,
                "profileImported": profile(in: manager) != nil
            ])
        }
    }

    static func importProfile(
        _ data: Data,
        completion: @escaping ([String: Any]) -> Void
    ) {
        guard let configuration = String(data: data, encoding: .utf8) else {
            completion(failure(WireGuardProfileError.invalidUTF8))
            return
        }
        do {
            _ = try WireGuardConfigParser.parse(data: data)
        } catch {
            completion(failure(error))
            return
        }
        loadManager { manager, error in
            if let error {
                completion(failure(error))
                return
            }
            let selectedManager = manager ?? NETunnelProviderManager()
            guard selectedManager.connection.status != .connected,
                  selectedManager.connection.status != .connecting,
                  selectedManager.connection.status != .reasserting,
                  selectedManager.connection.status != .disconnecting
            else {
                completion([
                    "ok": false,
                    "error": "Disconnect the VPN before replacing its profile."
                ])
                return
            }
            let tunnelProtocol = NETunnelProviderProtocol()
            guard let extensionIdentifier = Bundle.main.bundleIdentifier.map({
                "\($0).packet-tunnel"
            }) else {
                completion([
                    "ok": false,
                    "error": "The packet-tunnel extension identifier is unavailable."
                ])
                return
            }
            tunnelProtocol.providerBundleIdentifier = extensionIdentifier
            tunnelProtocol.serverAddress = displayName
            tunnelProtocol.providerConfiguration = [profileKey: configuration]
            selectedManager.protocolConfiguration = tunnelProtocol
            selectedManager.localizedDescription = displayName
            selectedManager.isEnabled = true
            selectedManager.saveToPreferences { saveError in
                if let saveError {
                    completion(failure(saveError))
                } else {
                    completion([
                        "ok": true,
                        "profileImported": true,
                        "profileName": "Imported WireGuard profile"
                    ])
                }
            }
        }
    }

    static func connect(completion: @escaping ([String: Any]) -> Void) {
        loadManager { manager, error in
            if let error {
                completion(failure(error))
                return
            }
            guard let manager, profile(in: manager) != nil else {
                completion([
                    "ok": false,
                    "error": "Import a WireGuard profile before connecting."
                ])
                return
            }
            do {
                try manager.connection.startVPNTunnel()
                status(completion: completion)
            } catch {
                completion(failure(error))
            }
        }
    }

    static func disconnect(completion: @escaping ([String: Any]) -> Void) {
        loadManager { manager, error in
            if let error {
                completion(failure(error))
                return
            }
            manager?.connection.stopVPNTunnel()
            status(completion: completion)
        }
    }

    static func forgetProfile(completion: @escaping ([String: Any]) -> Void) {
        loadManager { manager, error in
            if let error {
                completion(failure(error))
                return
            }
            guard let manager else {
                completion(["ok": true, "active": false, "profileImported": false])
                return
            }
            let state = manager.connection.status
            guard state != .connected
                && state != .connecting
                && state != .reasserting
                && state != .disconnecting
            else {
                completion([
                    "ok": false,
                    "error": "Disconnect the VPN before removing its profile."
                ])
                return
            }
            manager.removeFromPreferences { removeError in
                if let removeError {
                    completion(failure(removeError))
                } else {
                    completion(["ok": true, "active": false, "profileImported": false])
                }
            }
        }
    }

    private static func loadManager(
        completion: @escaping (NETunnelProviderManager?, Error?) -> Void
    ) {
        NETunnelProviderManager.loadAllFromPreferences { managers, error in
            if let error {
                completion(nil, error)
                return
            }
            let manager = managers?.first(where: { manager in
                (manager.protocolConfiguration as? NETunnelProviderProtocol)?
                    .providerBundleIdentifier == Bundle.main.bundleIdentifier.map({
                        "\($0).packet-tunnel"
                    })
            })
            completion(manager, nil)
        }
    }

    private static func profile(in manager: NETunnelProviderManager) -> String? {
        (manager.protocolConfiguration as? NETunnelProviderProtocol)?
            .providerConfiguration?[profileKey] as? String
    }

    private static func failure(_ error: Error) -> [String: Any] {
        ["ok": false, "error": error.localizedDescription]
    }
}
