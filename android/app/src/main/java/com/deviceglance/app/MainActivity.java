package com.deviceglance.app;

import android.app.Activity;
import android.app.ActivityManager;
import android.content.ActivityNotFoundException;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.net.ConnectivityManager;
import android.net.LinkAddress;
import android.net.LinkProperties;
import android.net.Network;
import android.net.NetworkCapabilities;
import android.net.RouteInfo;
import android.net.Uri;
import android.os.BatteryManager;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.os.StatFs;
import android.os.SystemClock;
import android.database.sqlite.SQLiteException;
import android.view.Display;
import android.hardware.display.DisplayManager;
import android.view.ViewGroup;
import android.view.WindowManager;
import android.util.DisplayMetrics;
import android.net.wifi.WifiInfo;
import android.net.wifi.WifiManager;
import android.net.VpnService;
import android.webkit.JavascriptInterface;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Toast;

import java.io.File;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.Inet4Address;
import java.net.InetAddress;
import java.net.URL;
import java.net.UnknownHostException;
import java.util.Arrays;
import java.util.HashSet;
import java.util.Locale;
import java.util.Set;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import javax.net.ssl.HttpsURLConnection;
import org.json.JSONObject;

public final class MainActivity extends Activity {
    private static final int REQUEST_WIREGUARD_PROFILE = 2401;
    private static final int REQUEST_WIREGUARD_PERMISSION = 2402;

    private WebView webView;
    private DeviceGlanceBridge nativeBridge;
    private String pendingWireGuardProfileRequest;
    private String pendingWireGuardStartRequest;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);

        webView = new WebView(this);
        webView.setLayoutParams(new ViewGroup.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT,
            ViewGroup.LayoutParams.MATCH_PARENT
        ));
        WebSettings settings = webView.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setBlockNetworkLoads(true);
        settings.setJavaScriptCanOpenWindowsAutomatically(false);
        nativeBridge = new DeviceGlanceBridge(this, webView);
        webView.addJavascriptInterface(nativeBridge, "DeviceGlanceNative");
        webView.setWebChromeClient(new WebChromeClient());
        webView.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                Uri uri = request.getUrl();
                if ("file".equals(uri.getScheme())) {
                    return false;
                }
                try {
                    startActivity(new Intent(Intent.ACTION_VIEW, uri));
                } catch (ActivityNotFoundException exception) {
                    Toast.makeText(MainActivity.this, "No app can open this link.", Toast.LENGTH_SHORT).show();
                }
                return true;
            }

            @Override
            public void onPageFinished(WebView view, String url) {
                view.evaluateJavascript(
                    "document.getElementById('desktop-download')?.style.setProperty('display','none','important');" +
                    "document.getElementById('install-button')?.style.setProperty('display','none','important');",
                    null
                );
            }
        });
        setContentView(webView);
        webView.loadUrl("file:///android_asset/index.html");
    }

    @Override
    public void onBackPressed() {
        if (webView != null && webView.canGoBack()) {
            webView.goBack();
            return;
        }
        super.onBackPressed();
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode == REQUEST_WIREGUARD_PROFILE) {
            String requestId = pendingWireGuardProfileRequest;
            pendingWireGuardProfileRequest = null;
            if (requestId == null || nativeBridge == null) {
                return;
            }
            Uri profileUri = data == null ? null : data.getData();
            if (resultCode != RESULT_OK || profileUri == null) {
                nativeBridge.respondError(requestId, "No WireGuard profile was imported.");
                return;
            }
            nativeBridge.importWireGuardProfile(requestId, profileUri);
        } else if (requestCode == REQUEST_WIREGUARD_PERMISSION) {
            String requestId = pendingWireGuardStartRequest;
            pendingWireGuardStartRequest = null;
            if (requestId == null || nativeBridge == null) {
                return;
            }
            if (resultCode != RESULT_OK) {
                nativeBridge.respondError(requestId, "Android VPN permission was not granted.");
                return;
            }
            nativeBridge.startWireGuard(requestId);
        }
    }

    private void requestWireGuardProfile(String requestId) {
        runOnUiThread(() -> {
            if (pendingWireGuardProfileRequest != null) {
                nativeBridge.respondError(requestId, "A WireGuard profile import is already in progress.");
                return;
            }
            pendingWireGuardProfileRequest = requestId;
            Intent picker = new Intent(Intent.ACTION_OPEN_DOCUMENT);
            picker.addCategory(Intent.CATEGORY_OPENABLE);
            picker.setType("*/*");
            try {
                startActivityForResult(picker, REQUEST_WIREGUARD_PROFILE);
            } catch (ActivityNotFoundException exception) {
                pendingWireGuardProfileRequest = null;
                nativeBridge.respondError(requestId, "No file picker is available on this device.");
            }
        });
    }

    private void requestWireGuardStart(String requestId) {
        runOnUiThread(() -> {
            if (pendingWireGuardStartRequest != null) {
                nativeBridge.respondError(requestId, "A WireGuard connection request is already in progress.");
                return;
            }
            if (!nativeBridge.wireGuard.hasProfile()) {
                nativeBridge.respondError(requestId, "Import a WireGuard profile before connecting.");
                return;
            }
            Intent permissionIntent = VpnService.prepare(this);
            if (permissionIntent == null) {
                nativeBridge.startWireGuard(requestId);
                return;
            }
            pendingWireGuardStartRequest = requestId;
            try {
                startActivityForResult(permissionIntent, REQUEST_WIREGUARD_PERMISSION);
            } catch (ActivityNotFoundException exception) {
                pendingWireGuardStartRequest = null;
                nativeBridge.respondError(requestId, "Android VPN permission could not be requested.");
            }
        });
    }

    @Override
    protected void onDestroy() {
        if (nativeBridge != null) {
            nativeBridge.close();
        }
        super.onDestroy();
    }

    private static final class DeviceGlanceBridge {
        private static final int INVALID_WIFI_RSSI = -127;

        private final Activity activity;
        private final WebView webView;
        private final WireGuardController wireGuard;
        private final ExecutorService requestExecutor =
            Executors.newSingleThreadExecutor();

        private DeviceGlanceBridge(Activity activity, WebView webView) {
            this.activity = activity;
            this.webView = webView;
            this.wireGuard = WireGuardController.shared(activity);
        }

        @JavascriptInterface
        public void requestAsync(String requestId, String action, String payload) {
            if ("importWireGuardProfile".equals(action)) {
                activity.requestWireGuardProfile(requestId);
                return;
            }
            if ("startWireGuard".equals(action)) {
                activity.requestWireGuardStart(requestId);
                return;
            }
            requestExecutor.execute(() -> {
                respond(requestId, request(action, payload));
            });
        }

        private void respond(String requestId, String result) {
            String script = "window.__deviceGlanceNativeResponse("
                + JSONObject.quote(requestId)
                + ", "
                + result
                + ")";
            activity.runOnUiThread(() -> {
                if (!activity.isFinishing() && !activity.isDestroyed()) {
                    webView.evaluateJavascript(script, null);
                }
            });
        }

        private void respondError(String requestId, String message) {
            try {
                respond(
                    requestId,
                    new JSONObject().put("ok", false).put("error", message).toString()
                );
            } catch (org.json.JSONException exception) {
                throw new IllegalStateException("Could not report the WireGuard error.", exception);
            }
        }

        private void importWireGuardProfile(String requestId, Uri uri) {
            requestExecutor.execute(() -> {
                try {
                    respond(requestId, wireGuard.importProfile(uri).toString());
                } catch (IOException | org.json.JSONException exception) {
                    respondError(requestId, exception.getMessage());
                }
            });
        }

        private void startWireGuard(String requestId) {
            requestExecutor.execute(() -> {
                try {
                    respond(requestId, wireGuard.start().toString());
                } catch (IOException | org.json.JSONException exception) {
                    respondError(requestId, exception.getMessage());
                }
            });
        }

        @JavascriptInterface
        public boolean supportsWireGuard() {
            return true;
        }

        private void close() {
            requestExecutor.shutdownNow();
        }

        @JavascriptInterface
        public String request(String action, String payload) {
            try {
                JSONObject arguments = new JSONObject(payload == null ? "{}" : payload);
                if ("loadOsLifecycle".equals(action)) {
                    return loadOsLifecycle(arguments).toString();
                }
                if ("getWireGuardStatus".equals(action)) {
                    return wireGuard.status().toString();
                }
                if ("stopWireGuard".equals(action)) {
                    return wireGuard.stop().toString();
                }
                if ("forgetWireGuardProfile".equals(action)) {
                    return wireGuard.forgetProfile().toString();
                }
                if ("saveSnapshot".equals(action)
                    || "listSnapshots".equals(action)
                    || "loadSnapshot".equals(action)
                    || "deleteSnapshot".equals(action)) {
                    return MobileSnapshotStore.execute(activity, action, arguments).toString();
                }
                if ("getAppCacheUsage".equals(action)) {
                    long bytes = appCacheUsage();
                    return new JSONObject()
                        .put("ok", true)
                        .put("bytes", bytes)
                        .put("sizeKnown", true)
                        .put("canClear", bytes > 0)
                        .toString();
                }
                if ("clearAppCache".equals(action)) {
                    long removedBytes = clearAppCache();
                    activity.runOnUiThread(() -> webView.clearCache(true));
                    return new JSONObject()
                        .put("ok", true)
                        .put("removedBytes", removedBytes)
                        .toString();
                }
                return new JSONObject()
                    .put("ok", false)
                    .put("error", "Unsupported native storage action.")
                    .toString();
            } catch (IOException | org.json.JSONException | SQLiteException exception) {
                try {
                    return new JSONObject()
                        .put("ok", false)
                        .put(
                            "error",
                            ("loadOsLifecycle".equals(action)
                                ? "Lifecycle lookup failed: "
                                : action.contains("WireGuard")
                                    ? "WireGuard operation failed: "
                                    : "Native storage operation failed: ")
                                + exception.getMessage()
                        )
                        .toString();
                } catch (org.json.JSONException serializationException) {
                    throw new IllegalStateException(
                        "Could not report the native storage error.",
                        serializationException
                    );
                }
            }
        }

        private static JSONObject loadOsLifecycle(JSONObject arguments)
            throws IOException, org.json.JSONException {
            String product = arguments.optString("product", "");
            Set<String> products = new HashSet<>(Arrays.asList(
                "android", "ios", "macos", "windows", "ubuntu", "debian", "fedora"
            ));
            if (!products.contains(product)) {
                return new JSONObject()
                    .put("ok", false)
                    .put("error", "Unsupported operating-system family.");
            }

            HttpsURLConnection connection = (HttpsURLConnection) new URL(
                "https://endoflife.date/api/v1/products/" + product
            ).openConnection();
            connection.setConnectTimeout(6000);
            connection.setReadTimeout(6000);
            connection.setRequestMethod("GET");
            connection.setRequestProperty("Accept", "application/json");
            connection.setRequestProperty("User-Agent", "DeviceGlance/1.0");
            try {
                int status = connection.getResponseCode();
                if (status < 200 || status >= 300
                    || !"endoflife.date".equalsIgnoreCase(connection.getURL().getHost())) {
                    throw new IOException("Lifecycle service returned HTTP " + status + ".");
                }
                byte[] response = readBounded(connection.getInputStream(), 500_000);
                JSONObject body = new JSONObject(
                    new String(response, java.nio.charset.StandardCharsets.UTF_8)
                );
                JSONObject result = body.optJSONObject("result");
                if (result == null || result.optJSONArray("releases") == null) {
                    throw new IOException("Lifecycle service returned an unsupported response.");
                }
                return new JSONObject().put("ok", true).put("result", result);
            } finally {
                connection.disconnect();
            }
        }

        private static byte[] readBounded(InputStream input, int maximumBytes)
            throws IOException {
            try (InputStream stream = input;
                 ByteArrayOutputStream output = new ByteArrayOutputStream()) {
                byte[] buffer = new byte[8192];
                int total = 0;
                int count;
                while ((count = stream.read(buffer)) != -1) {
                    total += count;
                    if (total > maximumBytes) {
                        throw new IOException("Lifecycle response exceeded the size limit.");
                    }
                    output.write(buffer, 0, count);
                }
                return output.toByteArray();
            }
        }

        private long appCacheUsage() throws IOException {
            File root = activity.getCacheDir().getCanonicalFile();
            return directoryBytes(root, root, new HashSet<>());
        }

        private long clearAppCache() throws IOException {
            File root = activity.getCacheDir().getCanonicalFile();
            return clearDirectoryContents(root, root, new HashSet<>());
        }

        private static long directoryBytes(
            File directory,
            File root,
            Set<String> visited
        ) throws IOException {
            File canonical = directory.getCanonicalFile();
            if (!isSafeCachePath(canonical, root) || !visited.add(canonical.getPath())) {
                return 0;
            }
            File[] children = directory.listFiles();
            if (children == null) {
                throw new IOException("Could not read the app cache directory.");
            }
            long total = 0;
            for (File child : children) {
                File childCanonical = child.getCanonicalFile();
                if (!isSafeCachePath(childCanonical, root)
                    || !childCanonical.equals(child.getAbsoluteFile())) {
                    continue;
                }
                total += child.isDirectory()
                    ? directoryBytes(child, root, visited)
                    : child.length();
            }
            return total;
        }

        private static long clearDirectoryContents(
            File directory,
            File root,
            Set<String> visited
        ) throws IOException {
            File canonical = directory.getCanonicalFile();
            if (!isSafeCachePath(canonical, root) || !visited.add(canonical.getPath())) {
                return 0;
            }
            File[] children = directory.listFiles();
            if (children == null) {
                throw new IOException("Could not read the app cache directory.");
            }
            long removed = 0;
            for (File child : children) {
                File childCanonical = child.getCanonicalFile();
                if (!isSafeCachePath(childCanonical, root)
                    || !childCanonical.equals(child.getAbsoluteFile())) {
                    continue;
                }
                if (child.isDirectory()) {
                    removed += clearDirectoryContents(child, root, visited);
                    if (!child.delete()) {
                        throw new IOException("Could not remove a temporary cache folder.");
                    }
                } else {
                    long size = child.length();
                    if (!child.delete()) {
                        throw new IOException("Could not remove a temporary cache file.");
                    }
                    removed += size;
                }
            }
            return removed;
        }

        private static boolean isSafeCachePath(File path, File root) throws IOException {
            String rootPath = root.getCanonicalPath();
            String pathValue = path.getCanonicalPath();
            return pathValue.equals(rootPath)
                || pathValue.startsWith(rootPath + File.separator);
        }

        @JavascriptInterface
        public String getDeviceName() {
            String manufacturer = Build.MANUFACTURER;
            String model = Build.MODEL;
            if (model == null || model.trim().isEmpty()) {
                return "Android device";
            }
            if (manufacturer == null || manufacturer.trim().isEmpty()
                || model.toLowerCase(Locale.ROOT).startsWith(manufacturer.toLowerCase(Locale.ROOT))) {
                return model;
            }
            return manufacturer + " " + model;
        }

        @JavascriptInterface
        public String getArchitecture() {
            String[] supportedAbis = Build.SUPPORTED_ABIS;
            if (supportedAbis.length == 0) {
                return "Unavailable";
            }
            String bitness = Build.SUPPORTED_64_BIT_ABIS.length > 0 ? "64-bit" : "32-bit";
            return supportedAbis[0] + " · " + bitness;
        }

        @JavascriptInterface
        public String getOsVersion() {
            return String.format(
                Locale.US,
                "Android %s (API %d)",
                Build.VERSION.RELEASE,
                Build.VERSION.SDK_INT
            );
        }

        @JavascriptInterface
        public String getDeviceMemory() {
            ActivityManager.MemoryInfo memory = memoryInfo();
            return memory != null && memory.totalMem > 0
                ? formatGigabytes(memory.totalMem)
                : "";
        }

        @JavascriptInterface
        public String getUsedDeviceMemory() {
            ActivityManager.MemoryInfo memory = memoryInfo();
            return memory != null && memory.totalMem > 0
                ? formatGigabytes(Math.max(0, memory.totalMem - memory.availMem))
                : "";
        }

        @JavascriptInterface
        public String getAvailableDeviceMemory() {
            ActivityManager.MemoryInfo memory = memoryInfo();
            return memory != null && memory.availMem > 0
                ? formatGigabytes(memory.availMem)
                : "";
        }

        @JavascriptInterface
        public String getLogicalCPUCount() {
            return Integer.toString(Runtime.getRuntime().availableProcessors());
        }

        @JavascriptInterface
        public String getUptime() {
            long uptimeSeconds = SystemClock.elapsedRealtime() / 1000;
            long days = uptimeSeconds / 86400;
            long hours = (uptimeSeconds % 86400) / 3600;
            long minutes = (uptimeSeconds % 3600) / 60;
            return String.format(Locale.US, "%d days, %d hours, %d minutes", days, hours, minutes);
        }

        @JavascriptInterface
        public String getRunningProcessCount() {
            return "Restricted by Android";
        }

        @JavascriptInterface
        public String getSystemStorage() {
            StatFs storage = new StatFs(Environment.getDataDirectory().getAbsolutePath());
            long available = storage.getAvailableBytes();
            long total = storage.getTotalBytes();
            return String.format(
                Locale.US,
                "%.1f GB total · %.1f GB available",
                total / 1_073_741_824.0,
                available / 1_073_741_824.0
            );
        }

        @JavascriptInterface
        public String getBatteryLevel() {
            Intent battery = batteryStatus();
            if (battery == null) {
                return "";
            }
            int level = battery.getIntExtra(BatteryManager.EXTRA_LEVEL, -1);
            int scale = battery.getIntExtra(BatteryManager.EXTRA_SCALE, -1);
            return level >= 0 && scale > 0
                ? Integer.toString(Math.round(level * 100f / scale))
                : "";
        }

        @JavascriptInterface
        public String getBatteryWear() {
            return "Battery wear and cycle count are not exposed by Android's public app APIs.";
        }

        @JavascriptInterface
        public boolean isBatteryCharging() {
            Intent battery = batteryStatus();
            if (battery == null) {
                return false;
            }
            int status = battery.getIntExtra(BatteryManager.EXTRA_STATUS, -1);
            return status == BatteryManager.BATTERY_STATUS_CHARGING
                || status == BatteryManager.BATTERY_STATUS_FULL;
        }

        @JavascriptInterface
        public String getWifiPrivateIPAddress() {
            ConnectivityManager manager =
                (ConnectivityManager) activity.getSystemService(Context.CONNECTIVITY_SERVICE);
            if (manager == null) {
                return "Unavailable";
            }
            Network network = manager.getActiveNetwork();
            NetworkCapabilities capabilities =
                network == null ? null : manager.getNetworkCapabilities(network);
            if (capabilities == null || !capabilities.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)) {
                return "Not connected to Wi-Fi";
            }
            LinkProperties properties = manager.getLinkProperties(network);
            if (properties == null) {
                return "Unavailable";
            }
            for (LinkAddress link : properties.getLinkAddresses()) {
                InetAddress address = link.getAddress();
                if (address instanceof Inet4Address
                    && !address.isLoopbackAddress()
                    && !address.isLinkLocalAddress()) {
                    return address.getHostAddress();
                }
            }
            return "Unavailable";
        }

        @JavascriptInterface
        public String getWifiInterfaceName() {
            LinkProperties properties = activeWifiLinkProperties();
            return properties != null && properties.getInterfaceName() != null
                ? properties.getInterfaceName()
                : "Not connected to Wi-Fi";
        }

        @JavascriptInterface
        public String getWifiGatewayAddress() {
            LinkProperties properties = activeWifiLinkProperties();
            if (properties == null) {
                return "Not connected to Wi-Fi";
            }
            for (RouteInfo route : properties.getRoutes()) {
                if ((route.getDestination() == null
                    || route.getDestination().getPrefixLength() == 0)
                    && route.getGateway() instanceof Inet4Address) {
                    return route.getGateway().getHostAddress();
                }
            }
            return "Unavailable";
        }

        @JavascriptInterface
        public String getWifiDnsServers() {
            LinkProperties properties = activeWifiLinkProperties();
            if (properties == null) {
                return "Not connected to Wi-Fi";
            }
            StringBuilder servers = new StringBuilder();
            for (InetAddress server : properties.getDnsServers()) {
                if (!(server instanceof Inet4Address)) {
                    continue;
                }
                if (servers.length() > 0) {
                    servers.append(", ");
                }
                servers.append(server.getHostAddress());
            }
            return servers.length() > 0 ? servers.toString() : "Unavailable";
        }

        @JavascriptInterface
        public String getWifiLinkSpeed() {
            WifiInfo info = activeWifiInfo();
            int speed = info == null ? -1 : info.getLinkSpeed();
            return speed > 0 ? speed + " Mb/s" : "Unavailable";
        }

        @JavascriptInterface
        public String getWifiFrequency() {
            WifiInfo info = activeWifiInfo();
            int frequency = info == null ? 0 : info.getFrequency();
            return frequency > 0
                ? String.format(Locale.US, "%.3f GHz (%d MHz)", frequency / 1000.0, frequency)
                : "Unavailable";
        }

        @JavascriptInterface
        public String getWifiSignalStrength() {
            WifiInfo info = activeWifiInfo();
            int rssi = info == null ? INVALID_WIFI_RSSI : info.getRssi();
            return rssi == INVALID_WIFI_RSSI ? "Unavailable" : rssi + " dBm";
        }

        @JavascriptInterface
        public void checkDns() {
            Thread check = new Thread(() -> {
                long startedAt = SystemClock.elapsedRealtime();
                String result;
                try {
                    InetAddress[] addresses = InetAddress.getAllByName("example.com");
                    long elapsed = SystemClock.elapsedRealtime() - startedAt;
                    result = addresses.length > 0
                        ? String.format(Locale.US, "DNS resolved example.com in %d ms.", elapsed)
                        : "DNS returned no addresses. Check the DNS troubleshooting steps.";
                } catch (UnknownHostException exception) {
                    result = "DNS lookup failed. Check Private DNS, VPN, and router DNS settings.";
                }
                String script = "window.deviceGlanceDnsResult?.("
                    + JSONObject.quote(result)
                    + ")";
                activity.runOnUiThread(() -> {
                    if (!activity.isFinishing() && !activity.isDestroyed()) {
                        webView.evaluateJavascript(script, null);
                    }
                });
            }, "DeviceGlanceDnsCheck");
            check.setDaemon(true);
            check.start();
        }

        @JavascriptInterface
        public String getNativePixelResolution() {
            DisplayMetrics metrics = new DisplayMetrics();
            currentDisplay().getRealMetrics(metrics);
            if (metrics.widthPixels <= 0 || metrics.heightPixels <= 0) {
                return "Not reported by Android";
            }
            return String.format(
                Locale.US,
                "%d × %d px",
                metrics.widthPixels,
                metrics.heightPixels
            );
        }

        @JavascriptInterface
        public String getConnectedDisplayCount() {
            DisplayManager manager =
                (DisplayManager) activity.getSystemService(Context.DISPLAY_SERVICE);
            Display[] displays = manager == null ? null : manager.getDisplays();
            return displays == null ? "Not reported by Android" : Integer.toString(displays.length);
        }

        @JavascriptInterface
        public String getConnectedDisplays() {
            DisplayManager manager =
                (DisplayManager) activity.getSystemService(Context.DISPLAY_SERVICE);
            Display[] displays = manager == null ? null : manager.getDisplays();
            if (displays == null || displays.length == 0) {
                return "Not reported by Android";
            }
            StringBuilder result = new StringBuilder();
            for (int index = 0; index < displays.length; index++) {
                Display display = displays[index];
                DisplayMetrics metrics = new DisplayMetrics();
                display.getRealMetrics(metrics);
                if (result.length() > 0) {
                    result.append("; ");
                }
                result.append(display.getName())
                    .append(" (")
                    .append(metrics.widthPixels)
                    .append(" × ")
                    .append(metrics.heightPixels)
                    .append(" px)");
            }
            return result.toString();
        }

        @JavascriptInterface
        public String getGraphicsAdapters() {
            return "Not exposed by Android";
        }

        @JavascriptInterface
        public String getRefreshRate() {
            float refreshRate = currentDisplay().getRefreshRate();
            return refreshRate > 0
                ? String.format(Locale.US, "%.1f Hz", refreshRate)
                : "Not reported by Android";
        }

        @JavascriptInterface
        public String getPeakBrightnessNits() {
            return "Not reported by Android";
        }

        @JavascriptInterface
        public String getScreenType() {
            return "Not reported by Android";
        }

        private Display currentDisplay() {
            WindowManager windowManager =
                (WindowManager) activity.getSystemService(Context.WINDOW_SERVICE);
            return windowManager.getDefaultDisplay();
        }

        private ActivityManager.MemoryInfo memoryInfo() {
            ActivityManager manager =
                (ActivityManager) activity.getSystemService(Context.ACTIVITY_SERVICE);
            if (manager == null) {
                return null;
            }
            ActivityManager.MemoryInfo memory = new ActivityManager.MemoryInfo();
            manager.getMemoryInfo(memory);
            return memory;
        }

        private LinkProperties activeWifiLinkProperties() {
            ConnectivityManager manager =
                (ConnectivityManager) activity.getSystemService(Context.CONNECTIVITY_SERVICE);
            if (manager == null) {
                return null;
            }
            Network network = manager.getActiveNetwork();
            NetworkCapabilities capabilities =
                network == null ? null : manager.getNetworkCapabilities(network);
            if (network == null || capabilities == null
                || !capabilities.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)) {
                return null;
            }
            return manager.getLinkProperties(network);
        }

        private WifiInfo activeWifiInfo() {
            if (activeWifiLinkProperties() == null) {
                return null;
            }
            WifiManager manager =
                (WifiManager) activity.getApplicationContext().getSystemService(Context.WIFI_SERVICE);
            return manager == null ? null : manager.getConnectionInfo();
        }

        private static String formatGigabytes(long bytes) {
            return String.format(Locale.US, "%.1f GB", bytes / (1024.0 * 1024 * 1024));
        }

        private Intent batteryStatus() {
            return activity.registerReceiver(
                null,
                new IntentFilter(Intent.ACTION_BATTERY_CHANGED)
            );
        }
    }
}
