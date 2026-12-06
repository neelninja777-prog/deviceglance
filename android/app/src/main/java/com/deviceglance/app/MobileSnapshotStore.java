package com.deviceglance.app;

import android.content.ContentValues;
import android.content.Context;
import android.database.Cursor;
import android.database.sqlite.SQLiteDatabase;
import android.database.sqlite.SQLiteOpenHelper;

import java.nio.charset.StandardCharsets;
import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.Locale;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

final class MobileSnapshotStore {
    private static final int DATABASE_VERSION = 1;
    private static final int MAX_REPORT_BYTES = 262_144;

    private MobileSnapshotStore() {}

    static JSONObject execute(
        Context context,
        String action,
        JSONObject payload
    ) throws JSONException {
        SnapshotDatabase database = new SnapshotDatabase(context);
        try {
            SQLiteDatabase connection = database.getWritableDatabase();
            switch (action) {
                case "saveSnapshot":
                    return save(connection, payload);
                case "listSnapshots":
                    return list(connection);
                case "loadSnapshot":
                    return load(connection, payload);
                case "deleteSnapshot":
                    return delete(connection, payload);
                default:
                    return failure("Unsupported snapshot action.");
            }
        } finally {
            database.close();
        }
    }

    private static JSONObject save(
        SQLiteDatabase database,
        JSONObject payload
    ) throws JSONException {
        JSONObject report = payload.optJSONObject("report");
        if (report == null) {
            return failure("A valid current report is required.");
        }
        String reportJson = report.toString();
        if (reportJson.getBytes(StandardCharsets.UTF_8).length > MAX_REPORT_BYTES) {
            return failure("The report is too large to save.");
        }
        JSONObject values = report.optJSONObject("values");
        String model = values == null
            ? "Unknown device"
            : values.optString("Device model", "Unknown device");
        if (model.trim().isEmpty()) {
            model = "Unknown device";
        }
        String savedAt = new SimpleDateFormat(
            "yyyy-MM-dd HH:mm:ss z",
            Locale.US
        ).format(new Date());
        ContentValues row = new ContentValues();
        row.put("saved_at", savedAt);
        row.put("device_model", model);
        row.put("report_json", reportJson);
        long id = database.insertOrThrow("snapshots", null, row);
        return new JSONObject()
            .put("ok", true)
            .put("id", id)
            .put("savedAt", savedAt)
            .put("deviceModel", model);
    }

    private static JSONObject list(SQLiteDatabase database) throws JSONException {
        JSONArray snapshots = new JSONArray();
        try (Cursor cursor = database.query(
            "snapshots",
            new String[] {"snapshot_id", "saved_at", "device_model"},
            null,
            null,
            null,
            null,
            "snapshot_id DESC"
        )) {
            while (cursor.moveToNext()) {
                snapshots.put(new JSONObject()
                    .put("id", cursor.getLong(0))
                    .put("savedAt", cursor.getString(1))
                    .put("deviceModel", cursor.getString(2)));
            }
        }
        return new JSONObject().put("ok", true).put("snapshots", snapshots);
    }

    private static JSONObject load(
        SQLiteDatabase database,
        JSONObject payload
    ) throws JSONException {
        long id = payload.optLong("id", -1);
        if (id <= 0) {
            return failure("The selected snapshot identifier is invalid.");
        }
        try (Cursor cursor = database.query(
            "snapshots",
            new String[] {"report_json"},
            "snapshot_id = ?",
            new String[] {Long.toString(id)},
            null,
            null,
            null
        )) {
            if (!cursor.moveToFirst()) {
                return failure("The selected snapshot no longer exists.");
            }
            return new JSONObject()
                .put("ok", true)
                .put("id", id)
                .put("report", new JSONObject(cursor.getString(0)));
        }
    }

    private static JSONObject delete(
        SQLiteDatabase database,
        JSONObject payload
    ) throws JSONException {
        long id = payload.optLong("id", -1);
        if (id <= 0) {
            return failure("The selected snapshot identifier is invalid.");
        }
        int deleted = database.delete(
            "snapshots",
            "snapshot_id = ?",
            new String[] {Long.toString(id)}
        );
        if (deleted == 0) {
            return failure("The selected snapshot no longer exists.");
        }
        return new JSONObject().put("ok", true).put("deleted", true);
    }

    private static JSONObject failure(String message) throws JSONException {
        return new JSONObject().put("ok", false).put("error", message);
    }

    private static final class SnapshotDatabase extends SQLiteOpenHelper {
        SnapshotDatabase(Context context) {
            super(context, "deviceglance-snapshots.db", null, DATABASE_VERSION);
        }

        @Override
        public void onCreate(SQLiteDatabase database) {
            database.execSQL(
                "CREATE TABLE snapshots (" +
                    "snapshot_id INTEGER PRIMARY KEY AUTOINCREMENT, " +
                    "saved_at TEXT NOT NULL, " +
                    "device_model TEXT NOT NULL, " +
                    "report_json TEXT NOT NULL)"
            );
        }

        @Override
        public void onUpgrade(
            SQLiteDatabase database,
            int oldVersion,
            int newVersion
        ) {
            throw new IllegalStateException(
                "Unsupported snapshot database upgrade from "
                    + oldVersion + " to " + newVersion
            );
        }
    }
}
