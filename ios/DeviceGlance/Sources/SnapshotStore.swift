import Foundation
import SQLite3

private let sqliteTransient = unsafeBitCast(-1, to: sqlite3_destructor_type.self)

final class SnapshotStore {
    private var connection: OpaquePointer?

    init() throws {
        let fileManager = FileManager.default
        let applicationSupport = try fileManager.url(
            for: .applicationSupportDirectory,
            in: .userDomainMask,
            appropriateFor: nil,
            create: true
        )
        var directory = applicationSupport.appendingPathComponent(
            "DeviceGlance",
            isDirectory: true
        )
        try fileManager.createDirectory(
            at: directory,
            withIntermediateDirectories: true
        )
        var directoryResourceValues = URLResourceValues()
        directoryResourceValues.isExcludedFromBackup = true
        try directory.setResourceValues(directoryResourceValues)
        let databaseURL = directory.appendingPathComponent("snapshots.sqlite3")
        let result = sqlite3_open(databaseURL.path, &connection)
        guard result == SQLITE_OK else {
            let detail = connection.map { String(cString: sqlite3_errmsg($0)) }
                ?? "SQLite could not open the database."
            if let connection {
                sqlite3_close(connection)
                self.connection = nil
            }
            throw SnapshotStoreError.database(detail)
        }
        try executeSQL(
            """
            CREATE TABLE IF NOT EXISTS snapshots (
                snapshot_id INTEGER PRIMARY KEY AUTOINCREMENT,
                saved_at TEXT NOT NULL,
                device_model TEXT NOT NULL,
                report_json TEXT NOT NULL
            )
            """
        )
    }

    deinit {
        if let connection {
            sqlite3_close(connection)
        }
    }

    func execute(action: String, payload: [String: Any]) throws -> [String: Any] {
        switch action {
        case "saveSnapshot":
            return try save(payload: payload)
        case "listSnapshots":
            return try list()
        case "loadSnapshot":
            return try load(payload: payload)
        case "deleteSnapshot":
            return try delete(payload: payload)
        default:
            return ["ok": false, "error": "Unsupported snapshot action."]
        }
    }

    private func save(payload: [String: Any]) throws -> [String: Any] {
        guard let report = payload["report"] as? [String: Any] else {
            return ["ok": false, "error": "A valid current report is required."]
        }
        let reportData = try JSONSerialization.data(
            withJSONObject: report,
            options: [.sortedKeys]
        )
        guard reportData.count <= 262_144 else {
            return ["ok": false, "error": "The report is too large to save."]
        }
        guard let reportJSON = String(data: reportData, encoding: .utf8) else {
            throw SnapshotStoreError.encoding
        }

        let values = report["values"] as? [String: Any]
        let deviceModel = (values?["Device model"] as? String)
            .flatMap { $0.isEmpty ? nil : $0 }
            ?? "Unknown device"
        let savedAt = ISO8601DateFormatter().string(from: Date())
        let statement = try prepare(
            "INSERT INTO snapshots (saved_at, device_model, report_json) VALUES (?, ?, ?)"
        )
        defer { sqlite3_finalize(statement) }
        try bind(savedAt, at: 1, to: statement)
        try bind(deviceModel, at: 2, to: statement)
        try bind(reportJSON, at: 3, to: statement)
        try step(statement)

        guard let connection else {
            throw SnapshotStoreError.database("The SQLite connection is unavailable.")
        }
        return [
            "ok": true,
            "id": sqlite3_last_insert_rowid(connection),
            "savedAt": savedAt,
            "deviceModel": deviceModel
        ]
    }

    private func list() throws -> [String: Any] {
        let statement = try prepare(
            "SELECT snapshot_id, saved_at, device_model FROM snapshots ORDER BY snapshot_id DESC"
        )
        defer { sqlite3_finalize(statement) }
        var snapshots: [[String: Any]] = []
        while true {
            let result = sqlite3_step(statement)
            if result == SQLITE_DONE {
                break
            }
            guard result == SQLITE_ROW else {
                throw databaseError()
            }
            snapshots.append([
                "id": sqlite3_column_int64(statement, 0),
                "savedAt": try columnText(statement, at: 1),
                "deviceModel": try columnText(statement, at: 2)
            ])
        }
        return ["ok": true, "snapshots": snapshots]
    }

    private func load(payload: [String: Any]) throws -> [String: Any] {
        guard let id = snapshotID(payload) else {
            return ["ok": false, "error": "The selected snapshot identifier is invalid."]
        }
        let statement = try prepare(
            "SELECT report_json FROM snapshots WHERE snapshot_id = ?"
        )
        defer { sqlite3_finalize(statement) }
        try bind(String(id), at: 1, to: statement)
        let result = sqlite3_step(statement)
        guard result == SQLITE_ROW else {
            if result != SQLITE_DONE {
                throw databaseError()
            }
            return ["ok": false, "error": "The selected snapshot no longer exists."]
        }
        let json = try columnText(statement, at: 0)
        guard let data = json.data(using: .utf8),
              let report = try JSONSerialization.jsonObject(with: data) as? [String: Any]
        else {
            throw SnapshotStoreError.encoding
        }
        return ["ok": true, "id": id, "report": report]
    }

    private func delete(payload: [String: Any]) throws -> [String: Any] {
        guard let id = snapshotID(payload) else {
            return ["ok": false, "error": "The selected snapshot identifier is invalid."]
        }
        let statement = try prepare("DELETE FROM snapshots WHERE snapshot_id = ?")
        defer { sqlite3_finalize(statement) }
        try bind(String(id), at: 1, to: statement)
        try step(statement)
        guard let connection else {
            throw SnapshotStoreError.database("The SQLite connection is unavailable.")
        }
        guard sqlite3_changes(connection) > 0 else {
            return ["ok": false, "error": "The selected snapshot no longer exists."]
        }
        return ["ok": true, "deleted": true]
    }

    private func snapshotID(_ payload: [String: Any]) -> Int64? {
        guard let number = payload["id"] as? NSNumber else { return nil }
        let id = number.int64Value
        return id > 0 ? id : nil
    }

    private func prepare(_ sql: String) throws -> OpaquePointer {
        guard let connection else {
            throw SnapshotStoreError.database("The SQLite connection is unavailable.")
        }
        var statement: OpaquePointer?
        let result = sql.withCString {
            sqlite3_prepare_v2(connection, $0, -1, &statement, nil)
        }
        guard result == SQLITE_OK,
              let statement
        else {
            throw databaseError()
        }
        return statement
    }

    private func executeSQL(_ sql: String) throws {
        guard let connection else {
            throw SnapshotStoreError.database("The SQLite connection is unavailable.")
        }
        let result = sql.withCString {
            sqlite3_exec(connection, $0, nil, nil, nil)
        }
        guard result == SQLITE_OK else {
            throw databaseError()
        }
    }

    private func bind(_ value: String, at index: Int32, to statement: OpaquePointer) throws {
        let result = value.withCString {
            sqlite3_bind_text(statement, index, $0, -1, sqliteTransient)
        }
        guard result == SQLITE_OK else {
            throw databaseError()
        }
    }

    private func step(_ statement: OpaquePointer) throws {
        guard sqlite3_step(statement) == SQLITE_DONE else {
            throw databaseError()
        }
    }

    private func columnText(_ statement: OpaquePointer, at index: Int32) throws -> String {
        guard let value = sqlite3_column_text(statement, index) else {
            throw SnapshotStoreError.database("SQLite returned an empty text field.")
        }
        return String(cString: value)
    }

    private func databaseError() -> SnapshotStoreError {
        let detail = connection.map { String(cString: sqlite3_errmsg($0)) }
            ?? "Unknown SQLite error."
        return .database(detail)
    }
}

private enum SnapshotStoreError: LocalizedError {
    case database(String)
    case encoding

    var errorDescription: String? {
        switch self {
        case .database(let detail):
            return "SQLite snapshot storage failed: \(detail)"
        case .encoding:
            return "The snapshot data could not be encoded or decoded."
        }
    }
}
