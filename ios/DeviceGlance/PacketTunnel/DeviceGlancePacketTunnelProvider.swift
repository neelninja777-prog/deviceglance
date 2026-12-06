import NetworkExtension
import WireGuardKit

final class DeviceGlancePacketTunnelProvider: NEPacketTunnelProvider {
    private lazy var adapter = WireGuardAdapter(with: self) { _, _ in }

    override func startTunnel(
        options: [String: NSObject]?,
        completionHandler: @escaping (Error?) -> Void
    ) {
        guard
            let tunnelProtocol = protocolConfiguration as? NETunnelProviderProtocol,
            let profile = tunnelProtocol.providerConfiguration?["wgQuickConfig"] as? String
        else {
            completionHandler(WireGuardProfileError.missingInterface)
            return
        }
        do {
            let configuration = try WireGuardConfigParser.parse(profile)
            adapter.start(
                tunnelConfiguration: configuration,
                completionHandler: completionHandler
            )
        } catch {
            completionHandler(error)
        }
    }

    override func stopTunnel(
        with reason: NEProviderStopReason,
        completionHandler: @escaping () -> Void
    ) {
        adapter.stop { error in
            if let error {
                NSLog("WireGuard tunnel stop reported: %@", error.localizedDescription)
            }
            completionHandler()
        }
    }
}
