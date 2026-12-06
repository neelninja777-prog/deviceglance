package com.deviceglance.app;

import android.content.Context;
import android.net.Uri;

import com.wireguard.android.backend.BackendException;
import com.wireguard.android.backend.GoBackend;
import com.wireguard.android.backend.Tunnel;
import com.wireguard.config.BadConfigException;
import com.wireguard.config.Config;

import org.json.JSONException;
import org.json.JSONObject;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;

final class WireGuardController {
    private static final int MAX_PROFILE_BYTES = 131_072;
    private static final String PROFILE_FILENAME = "deviceglance-wireguard.conf";
    private static final Tunnel TUNNEL = new Tunnel() {
        @Override
        public String getName() {
            return "DeviceGlance";
        }

        @Override
        public void onStateChange(State newState) {}
    };

    private final Context context;
    private GoBackend backend;
    private Config config;
    private static WireGuardController shared;

    static synchronized WireGuardController shared(Context context) {
        if (shared == null) {
            shared = new WireGuardController(context.getApplicationContext());
        }
        return shared;
    }

    private WireGuardController(Context context) {
        this.context = context;
    }

    synchronized JSONObject importProfile(Uri uri) throws IOException, JSONException {
        if (isActive()) {
            throw new IOException("Disconnect the VPN before replacing its profile.");
        }
        byte[] bytes;
        try (InputStream input = context.getContentResolver().openInputStream(uri)) {
            if (input == null) {
                throw new IOException("The selected WireGuard profile could not be opened.");
            }
            bytes = readBounded(input);
        }

        Config parsed;
        try {
            parsed = Config.parse(new ByteArrayInputStream(bytes));
        } catch (BadConfigException exception) {
            throw new IOException("The selected file is not a valid WireGuard profile.");
        }
        if (parsed.getPeers().isEmpty()) {
            throw new IOException("The WireGuard profile must contain at least one peer.");
        }

        File destination = profileFile();
        File temporary = new File(context.getFilesDir(), PROFILE_FILENAME + ".tmp");
        try {
            try (FileOutputStream output = new FileOutputStream(temporary, false)) {
                output.write(bytes);
                output.getFD().sync();
            }
        } catch (IOException exception) {
            if (temporary.exists() && !temporary.delete()) {
                throw new IOException(
                    "The profile could not be saved and the temporary profile could not be removed.",
                    exception
                );
            }
            throw exception;
        }
        if (!temporary.renameTo(destination)) {
            if (temporary.exists() && !temporary.delete()) {
                throw new IOException(
                    "The WireGuard profile could not be saved or its temporary file removed."
                );
            }
            throw new IOException("The WireGuard profile could not be saved in app storage.");
        }
        config = parsed;
        return new JSONObject()
            .put("ok", true)
            .put("profileImported", true)
            .put("profileName", "Imported WireGuard profile");
    }

    synchronized JSONObject start() throws IOException, JSONException {
        Config selectedConfig = loadConfig();
        if (backend == null) {
            backend = new GoBackend(context);
        }
        try {
            backend.setState(TUNNEL, Tunnel.State.UP, selectedConfig);
        } catch (Exception exception) {
            if (exception instanceof InterruptedException) {
                Thread.currentThread().interrupt();
            }
            String message = exception instanceof BackendException
                ? backendError((BackendException) exception)
                : "The WireGuard tunnel could not be started.";
            throw new IOException(message, exception);
        }
        return status();
    }

    synchronized JSONObject stop() throws IOException, JSONException {
        if (backend != null && backend.getState(TUNNEL) == Tunnel.State.UP) {
            try {
                backend.setState(TUNNEL, Tunnel.State.DOWN, null);
            } catch (Exception exception) {
                if (exception instanceof InterruptedException) {
                    Thread.currentThread().interrupt();
                }
                throw new IOException("The WireGuard tunnel could not be stopped.", exception);
            }
        }
        return status();
    }

    synchronized JSONObject status() throws JSONException {
        return new JSONObject()
            .put("ok", true)
            .put("active", isActive())
            .put("profileImported", profileFile().isFile());
    }

    synchronized boolean hasProfile() {
        return profileFile().isFile();
    }

    synchronized JSONObject forgetProfile() throws IOException, JSONException {
        if (isActive()) {
            throw new IOException("Disconnect the VPN before removing its profile.");
        }
        File file = profileFile();
        if (file.exists() && !file.delete()) {
            throw new IOException("The WireGuard profile could not be removed.");
        }
        config = null;
        return status();
    }

    private boolean isActive() {
        return backend != null && backend.getState(TUNNEL) == Tunnel.State.UP;
    }

    private Config loadConfig() throws IOException {
        if (config != null) {
            return config;
        }
        File file = profileFile();
        if (!file.isFile()) {
            throw new IOException("Import a WireGuard profile before connecting.");
        }
        try (InputStream input = new FileInputStream(file)) {
            try {
                config = Config.parse(new ByteArrayInputStream(readBounded(input)));
            } catch (BadConfigException exception) {
                throw new IOException("The saved WireGuard profile is invalid.");
            }
        }
        if (config.getPeers().isEmpty()) {
            config = null;
            throw new IOException("The saved WireGuard profile has no peers.");
        }
        return config;
    }

    private File profileFile() {
        return new File(context.getFilesDir(), PROFILE_FILENAME);
    }

    private static byte[] readBounded(InputStream input) throws IOException {
        ByteArrayOutputStream output = new ByteArrayOutputStream();
        byte[] buffer = new byte[8192];
        int total = 0;
        int count;
        while ((count = input.read(buffer)) != -1) {
            total += count;
            if (total > MAX_PROFILE_BYTES) {
                throw new IOException("The WireGuard profile exceeds the 128 KB size limit.");
            }
            output.write(buffer, 0, count);
        }
        return output.toByteArray();
    }

    private static String backendError(BackendException exception) {
        switch (exception.getReason()) {
            case VPN_NOT_AUTHORIZED:
                return "Android VPN permission was not granted.";
            case DNS_RESOLUTION_FAILURE:
                return "A WireGuard peer endpoint could not be resolved.";
            case TUN_CREATION_ERROR:
                return "Android could not create the VPN network interface.";
            case UNABLE_TO_START_VPN:
                return "Android could not start the VPN service.";
            default:
                return "The WireGuard backend could not start the tunnel.";
        }
    }
}
