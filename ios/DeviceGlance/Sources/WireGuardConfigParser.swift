import Foundation
import WireGuardKit

enum WireGuardProfileError: LocalizedError {
    case tooLarge
    case invalidUTF8
    case invalidSection
    case invalidKey(String)
    case duplicateKey(String)
    case invalidValue(String)
    case missingInterface
    case missingPeers
    case duplicatePeer

    var errorDescription: String? {
        switch self {
        case .tooLarge:
            return "The WireGuard profile exceeds the 128 KB size limit."
        case .invalidUTF8:
            return "The WireGuard profile is not valid UTF-8 text."
        case .invalidSection:
            return "The WireGuard profile contains an unsupported section."
        case .invalidKey(let key):
            return "The WireGuard profile contains an unsupported \(key) setting."
        case .duplicateKey(let key):
            return "The WireGuard profile contains a duplicate \(key) setting."
        case .invalidValue(let key):
            return "The WireGuard profile contains an invalid \(key) value."
        case .missingInterface:
            return "The WireGuard profile must contain one interface section."
        case .missingPeers:
            return "The WireGuard profile must contain at least one peer."
        case .duplicatePeer:
            return "The WireGuard profile contains duplicate peer keys."
        }
    }
}

enum WireGuardConfigParser {
    private static let maximumProfileBytes = 131_072

    private enum Section {
        case interface
        case peer
    }

    static func parse(data: Data) throws -> TunnelConfiguration {
        guard data.count <= maximumProfileBytes else {
            throw WireGuardProfileError.tooLarge
        }
        guard let text = String(data: data, encoding: .utf8) else {
            throw WireGuardProfileError.invalidUTF8
        }
        return try parse(text)
    }

    static func parse(_ text: String) throws -> TunnelConfiguration {
        guard text.utf8.count <= maximumProfileBytes else {
            throw WireGuardProfileError.tooLarge
        }
        var sections: [(Section, [String: String])] = []
        var currentSection: Section?
        var values: [String: String] = [:]

        for rawLine in text.split(whereSeparator: \.isNewline) {
            let uncommented = rawLine.split(separator: "#", maxSplits: 1).first ?? ""
            let line = uncommented.trimmingCharacters(in: .whitespaces)
            guard !line.isEmpty else { continue }

            if line.hasPrefix("[") && line.hasSuffix("]") {
                if let currentSection {
                    sections.append((currentSection, values))
                }
                switch line.lowercased() {
                case "[interface]":
                    currentSection = .interface
                case "[peer]":
                    currentSection = .peer
                default:
                    throw WireGuardProfileError.invalidSection
                }
                values = [:]
                continue
            }

            guard let currentSection,
                  let separator = line.firstIndex(of: "=")
            else {
                throw WireGuardProfileError.invalidSection
            }
            let key = line[..<separator].trimmingCharacters(in: .whitespaces).lowercased()
            let value = line[line.index(after: separator)...]
                .trimmingCharacters(in: .whitespaces)
            let listKeys: Set<String> = currentSection == .interface
                ? ["address", "dns"]
                : ["allowedips"]
            let allowedKeys: Set<String> = currentSection == .interface
                ? ["privatekey", "address", "listenport", "dns", "mtu"]
                : ["publickey", "presharedkey", "allowedips", "endpoint", "persistentkeepalive"]
            guard allowedKeys.contains(key) else {
                throw WireGuardProfileError.invalidKey(key)
            }
            if let existing = values[key] {
                guard listKeys.contains(key) else {
                    throw WireGuardProfileError.duplicateKey(key)
                }
                values[key] = "\(existing),\(value)"
            } else {
                values[key] = value
            }
        }
        if let currentSection {
            sections.append((currentSection, values))
        }

        let interfaces = sections.filter { $0.0 == .interface }
        guard interfaces.count == 1, let interfaceValues = interfaces.first?.1 else {
            throw WireGuardProfileError.missingInterface
        }
        let peerSections = sections.filter { $0.0 == .peer }
        guard !peerSections.isEmpty else {
            throw WireGuardProfileError.missingPeers
        }

        guard let privateKeyValue = interfaceValues["privatekey"],
              let privateKey = PrivateKey(base64Key: privateKeyValue)
        else {
            throw WireGuardProfileError.invalidValue("private key")
        }
        var interface = InterfaceConfiguration(privateKey: privateKey)
        if let addressValue = interfaceValues["address"] {
            interface.addresses = try addressValue.split(separator: ",").map { part in
                guard let address = IPAddressRange(from: part.trimmingCharacters(in: .whitespaces)) else {
                    throw WireGuardProfileError.invalidValue("address")
                }
                return address
            }
        }
        if let listenPort = interfaceValues["listenport"] {
            guard let parsed = UInt16(listenPort) else {
                throw WireGuardProfileError.invalidValue("listen port")
            }
            interface.listenPort = parsed
        }
        if let mtu = interfaceValues["mtu"] {
            guard let parsed = UInt16(mtu) else {
                throw WireGuardProfileError.invalidValue("MTU")
            }
            interface.mtu = parsed
        }
        if let dnsValue = interfaceValues["dns"] {
            for entry in dnsValue.components(separatedBy: ",").map({
                $0.trimmingCharacters(in: .whitespaces)
            }) {
                guard !entry.isEmpty else {
                    throw WireGuardProfileError.invalidValue("DNS")
                }
                if let server = DNSServer(from: entry) {
                    interface.dns.append(server)
                } else {
                    interface.dnsSearch.append(entry)
                }
            }
        }

        let peers = try peerSections.map { section -> PeerConfiguration in
            let peerValues = section.1
            guard let publicKeyValue = peerValues["publickey"],
                  let publicKey = PublicKey(base64Key: publicKeyValue)
            else {
                throw WireGuardProfileError.invalidValue("peer public key")
            }
            var peer = PeerConfiguration(publicKey: publicKey)
            if let keyValue = peerValues["presharedkey"] {
                guard let key = PreSharedKey(base64Key: keyValue) else {
                    throw WireGuardProfileError.invalidValue("pre-shared key")
                }
                peer.preSharedKey = key
            }
            if let allowedIPs = peerValues["allowedips"] {
                peer.allowedIPs = try allowedIPs.split(separator: ",").map { part in
                    guard let address = IPAddressRange(
                        from: part.trimmingCharacters(in: .whitespaces)
                    ) else {
                        throw WireGuardProfileError.invalidValue("allowed IP")
                    }
                    return address
                }
            }
            if let endpointValue = peerValues["endpoint"] {
                guard let endpoint = Endpoint(from: endpointValue) else {
                    throw WireGuardProfileError.invalidValue("peer endpoint")
                }
                peer.endpoint = endpoint
            }
            if let keepAlive = peerValues["persistentkeepalive"] {
                guard let parsed = UInt16(keepAlive) else {
                    throw WireGuardProfileError.invalidValue("persistent keepalive")
                }
                peer.persistentKeepAlive = parsed
            }
            return peer
        }
        guard Set(peers.map(\.publicKey)).count == peers.count else {
            throw WireGuardProfileError.duplicatePeer
        }
        return TunnelConfiguration(name: "DeviceGlance", interface: interface, peers: peers)
    }
}
