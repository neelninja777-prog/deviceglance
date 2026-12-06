"use strict";

const installButton = document.querySelector("#install-button");
const installGuide = document.querySelector("#install-guide");
const installTitle = document.querySelector("#guide-title");
const installSteps = document.querySelector("#guide-steps");
const appInstallLink = document.querySelector("#app-install-link");
const copyStatus = document.querySelector("#copy-status");
const dnsTestButton = document.querySelector("#dns-test-button");
const dnsTestStatus = document.querySelector("#dns-test-status");
const modemHelpForm = document.querySelector("#modem-help-form");
const modemHelpResult = document.querySelector("#modem-help-result");
const specModelInput = document.querySelector("#spec-model-input");
const specLookupButton = document.querySelector("#spec-search-button");
const specLookupResult = document.querySelector("#spec-lookup-result");
const healthSummary = document.querySelector("#health-summary");
const healthFindings = document.querySelector("#health-findings");
const healthSearchLink = document.querySelector("#health-search-link");
const healthSearchStatus = document.querySelector("#health-search-status");
const feedbackForm = document.querySelector("#feedback-form");
const feedbackStatus = document.querySelector("#feedback-status");
const scanAppCacheButton = document.querySelector("#scan-app-cache-button");
const clearAppCacheButton = document.querySelector("#clear-app-cache-button");
const storageCleanerStatus = document.querySelector("#storage-cleaner-status");
const saveSnapshotButton = document.querySelector("#save-snapshot-button");
const showSnapshotsButton = document.querySelector("#show-snapshots-button");
const snapshotManager = document.querySelector("#snapshot-manager");
const refreshSnapshotsButton = document.querySelector("#refresh-snapshots-button");
const snapshotStatus = document.querySelector("#snapshot-status");
const snapshotList = document.querySelector("#snapshot-list");
const snapshotDetail = document.querySelector("#snapshot-detail");
const osSupportProduct = document.querySelector("#os-support-product");
const osSupportCustomProductLabel = document.querySelector("#os-support-custom-product-label");
const osSupportCustomProduct = document.querySelector("#os-support-custom-product");
const osSupportRelease = document.querySelector("#os-support-release");
const loadOsLifecycleButton = document.querySelector("#load-os-lifecycle-button");
const checkOsSupportButton = document.querySelector("#check-os-support-button");
const osSupportCurrent = document.querySelector("#os-support-current");
const osSupportStatus = document.querySelector("#os-support-status");
const osUpdateLink = document.querySelector("#os-update-link");
const deviceLifecycleLink = document.querySelector("#device-lifecycle-link");
const osLifecycleSourceLink = document.querySelector("#os-lifecycle-source-link");
const wireGuardPanel = document.querySelector("#wireguard-panel");
const wireGuardStatus = document.querySelector("#wireguard-status");
const wireGuardControls = document.querySelector("#wireguard-controls");
const wireGuardImportButton = document.querySelector("#wireguard-import");
const wireGuardConnectButton = document.querySelector("#wireguard-connect");
const wireGuardDisconnectButton = document.querySelector("#wireguard-disconnect");
const wireGuardForgetButton = document.querySelector("#wireguard-forget");
const sessionStartedAt = performance.now();
let installPrompt = null;
let batteryManager = null;
let batteryPromise = null;
let batteryListenersAttached = false;
let networkListenersAttached = false;
let lastDnsTest = null;
let eligibleBrowserCaches = [];
let osLifecycleData = null;
const androidNativeRequests = new Map();
let wireGuardHasProfile = false;

if (typeof window.__deviceGlanceNativeResponse !== "function") {
  window.__deviceGlanceNativeResponse = (requestId, result) => {
    const resolve = androidNativeRequests.get(requestId);
    if (!resolve) return;
    androidNativeRequests.delete(requestId);
    resolve(result);
  };
}

const osLifecycleProducts = new Set([
  "android",
  "ios",
  "macos",
  "windows",
  "ubuntu",
  "debian",
  "fedora",
]);
const lifecycleProductSlugPattern = /^[a-z0-9]+(?:-[a-z0-9]+)*$/;
const osUpdateLinks = {
  android: "https://support.google.com/android/answer/7680439?hl=en",
  ios: "https://support.apple.com/en-us/118575",
  macos: "https://support.apple.com/en-us/108382",
  windows: "https://support.microsoft.com/windows/install-windows-updates-3c5ae7fc-9fb5-9af7-1983-b5e0412c556a",
  ubuntu: "https://ubuntu.com/tutorials/upgrading-ubuntu-desktop",
  debian: "https://www.debian.org/releases/",
  fedora: "https://docs.fedoraproject.org/en-US/quick-docs/upgrading-fedora-new-release/",
};
const deviceSupportLinks = {
  android: "https://support.google.com/android/",
  ios: "https://support.apple.com/en-us/102772",
  macos: "https://support.apple.com/en-us/102772",
  windows: "https://learn.microsoft.com/en-us/lifecycle/products/",
  ubuntu: "https://ubuntu.com/about/release-cycle",
  debian: "https://www.debian.org/releases/",
  fedora: "https://docs.fedoraproject.org/en-US/releases/lifecycle/",
};

const hasNativeSnapshotStorage =
  typeof window.DeviceGlanceNative?.request === "function";
saveSnapshotButton.hidden = !hasNativeSnapshotStorage;
showSnapshotsButton.hidden = !hasNativeSnapshotStorage;
snapshotManager.hidden = !hasNativeSnapshotStorage;
const hasNativeWireGuard =
  typeof window.DeviceGlanceNative?.supportsWireGuard === "function" &&
  window.DeviceGlanceNative.supportsWireGuard();
wireGuardPanel.hidden = !hasNativeSnapshotStorage;
wireGuardControls.hidden = !hasNativeWireGuard;
if (hasNativeSnapshotStorage && !hasNativeWireGuard) {
  wireGuardStatus.textContent = "Embedded WireGuard is currently supported only in the Android app.";
}

function reportedOsVersion() {
  const nativeVersion = window.DeviceGlanceNative?.getOsVersion?.();
  return nativeVersion || `${platformInfo()} (full OS version not shared by this browser)`;
}

function setOsSupportProduct(product) {
  if (product === "other") {
    osSupportProduct.value = product;
    osSupportCustomProductLabel.hidden = false;
    osUpdateLink.hidden = true;
    deviceLifecycleLink.hidden = true;
    updateCustomLifecycleSource();
    return;
  }
  if (!osLifecycleProducts.has(product)) return;
  osSupportCustomProductLabel.hidden = true;
  osUpdateLink.hidden = false;
  deviceLifecycleLink.hidden = false;
  osSupportProduct.value = product;
  osUpdateLink.href = osUpdateLinks[product];
  osLifecycleSourceLink.href = `https://endoflife.date/${product}`;
  const model = window.DeviceGlanceNative?.getDeviceName?.();
  const genericModels = new Set(["iPhone", "iPad", "iPod touch", "Android device", "Mac computer"]);
  const specificModel = model && !genericModels.has(model) ? model : null;
  deviceLifecycleLink.href = specificModel
    ? `https://www.google.com/search?q=${encodeURIComponent(`${model} official support end of life`)}`
    : deviceSupportLinks[product];
  deviceLifecycleLink.textContent = specificModel
    ? "Search manufacturer support for this model"
    : "Open OS/device support information";
}

function selectedOsLifecycleProduct() {
  if (osSupportProduct.value !== "other") {
    return osLifecycleProducts.has(osSupportProduct.value)
      ? osSupportProduct.value
      : null;
  }
  const product = osSupportCustomProduct.value.trim().toLowerCase();
  return product.length <= 64 && lifecycleProductSlugPattern.test(product)
    ? product
    : null;
}

function updateCustomLifecycleSource() {
  const product = selectedOsLifecycleProduct();
  osLifecycleSourceLink.href = product
    ? `https://endoflife.date/${encodeURIComponent(product)}`
    : "https://endoflife.date/";
}

function detectedReleaseName(product) {
  const version = reportedOsVersion();
  const patterns = {
    android: /Android\s+(\d+)/i,
    ios: /(?:iOS|iPadOS)\s+(\d+)/i,
    macos: /macOS\s+(\d+)/i,
    ubuntu: /Ubuntu\s+(\d+\.\d+)/i,
    debian: /Debian\s+(\d+)/i,
    fedora: /Fedora\s+(\d+)/i,
  };
  const match = patterns[product]?.exec(version);
  return match?.[1] || null;
}

function initializeOsSupport() {
  osSupportCurrent.textContent = `Reported operating system: ${reportedOsVersion()}`;
  const platform = platformInfo().toLowerCase();
  const product = platform.includes("android")
    ? "android"
    : platform.includes("ios") || platform.includes("ipad")
      ? "ios"
      : platform.includes("mac")
        ? "macos"
        : platform.includes("windows")
          ? "windows"
          : null;
  if (product) setOsSupportProduct(product);
}

function setValue(id, value, detail) {
  const valueElement = document.querySelector(`#${id}-value`);
  if (valueElement) {
    valueElement.textContent = value;
  }
  if (detail) {
    const detailElement = document.querySelector(`#${id}-detail`);
    if (detailElement) {
      detailElement.textContent = detail;
    }
  }
}

function completeDnsTest(result) {
  lastDnsTest = {
    passed: /succeeded|resolved/i.test(result),
    detail: result,
  };
  dnsTestStatus.textContent = result;
  dnsTestButton.disabled = false;
  dnsTestButton.textContent = "Test DNS again";
  renderHealthCheck();
}

window.deviceGlanceDnsResult = completeDnsTest;

async function runDnsTest() {
  dnsTestButton.disabled = true;
  dnsTestButton.textContent = "Testing…";
  dnsTestStatus.textContent = "Checking whether example.com resolves…";

  if (typeof window.DeviceGlanceNative?.checkDns === "function") {
    window.DeviceGlanceNative.checkDns();
    return;
  }

  const controller = new AbortController();
  const timeout = window.setTimeout(() => controller.abort(), 8000);
  try {
    await fetch("https://example.com/", {
      mode: "no-cors",
      cache: "no-store",
      signal: controller.signal,
    });
    completeDnsTest("DNS and HTTPS connection to example.com succeeded.");
  } catch {
    completeDnsTest(
      "No response. DNS, internet access, VPN, or firewall may be blocking the test. See DNS fixes below.",
    );
  } finally {
    window.clearTimeout(timeout);
  }
}

function showModemTroubleshooting(event) {
  event.preventDefault();
  const formData = new FormData(modemHelpForm);
  const scope = formData.get("scope");
  const symptom = formData.get("symptom");
  const light = formData.get("light");
  const recommendations = [];

  if (scope === "many") {
    recommendations.push(
      "Because several devices are affected, first focus on the modem/router, its WAN connection, or an ISP outage rather than changing settings on this device.",
      "Check that the modem/router has power and that the coax/fiber/phone line and WAN/Ethernet cables are firmly seated. Do not disconnect fiber connectors.",
    );
    if (light === "off" || light === "red") {
      recommendations.push(
        "An off/red Internet or Online light can indicate a line, service, or modem problem. Check your ISP's outage/service-status page from mobile data, then contact the ISP if the light stays off/red.",
      );
    } else if (light === "blinking") {
      recommendations.push(
        "If the modem is still starting, wait several minutes for its Online/Internet light to settle before testing again.",
      );
    }
    recommendations.push(
      "If there is no outage notice, safely power-cycle the modem/router: unplug power (not the reset pin), wait 30 seconds, reconnect, then allow several minutes for it to reconnect.",
    );
  } else {
    recommendations.push(
      "Since other devices work, focus on this device: toggle Wi-Fi off/on, reconnect to the intended network, and restart the device.",
      "Temporarily pause a VPN, proxy, filtering app, or custom DNS setting, then try the DNS test and restore the setting if it made no difference.",
    );
  }

  if (symptom === "wifi") {
    recommendations.push(
      "Move closer to the router and check whether the network appears on another device. If it is missing everywhere, verify router Wi-Fi is enabled; if only this device cannot see it, check its adapter, airplane mode, and supported band.",
    );
  } else if (symptom === "slow") {
    recommendations.push(
      "Test near the router and, if available, compare over Ethernet. Pause large downloads and compare another device; a wired test helps separate Wi-Fi signal/interference from the ISP connection.",
    );
  } else if (symptom === "service") {
    recommendations.push(
      "If other sites work, avoid resetting the modem or changing DNS immediately. Check the affected service's status page and try it on another device/network; the service itself may be unavailable.",
    );
  } else if (lastDnsTest?.passed === false) {
    recommendations.push(
      "The example.com DNS/HTTPS check failed, but a browser cannot tell whether DNS, a captive portal, VPN/firewall, or upstream service caused it. Restore DNS to Automatic and retry after checking the router.",
    );
  } else if (lastDnsTest?.passed === true) {
    recommendations.push(
      "The example.com check succeeded, so name resolution and HTTPS worked at that moment. If internet still seems unavailable, check the affected app/site, captive portal, VPN, and another device.",
    );
  } else {
    recommendations.push(
      "Run the optional DNS test above. A passed test confirms only that example.com was reachable at that moment; it does not prove every internet service is healthy.",
    );
  }

  if (light === "normal" && scope === "many") {
    recommendations.push(
      "If the Online light is normal but several devices still fail, check router WAN status and any captive-portal/service notice; contact your ISP if its outage page or line test reports a problem.",
    );
  }

  modemHelpResult.replaceChildren();
  const list = document.createElement("ol");
  for (const recommendation of recommendations) {
    const item = document.createElement("li");
    item.textContent = recommendation;
    list.append(item);
  }
  modemHelpResult.append(list);
  modemHelpResult.hidden = false;
}

function setText(id, value) {
  const element = document.getElementById(id);
  if (element) {
    element.textContent = value;
  }
}

function platformInfo() {
  const userAgent = navigator.userAgent;
  const platform = navigator.userAgentData?.platform || navigator.platform || "";
  if (/iPhone|iPad|iPod/i.test(userAgent) || (platform === "MacIntel" && navigator.maxTouchPoints > 1)) {
    return "iOS";
  }
  if (/Android/i.test(userAgent) || /Android/i.test(platform)) {
    return "Android";
  }
  if (/CrOS/i.test(userAgent)) {
    return "ChromeOS";
  }
  if (/Windows/i.test(platform) || /Windows/i.test(userAgent)) {
    return "Windows";
  }
  if (/Mac/i.test(platform) || /Mac OS/i.test(userAgent)) {
    return "macOS";
  }
  if (/Linux/i.test(platform) || /Linux/i.test(userAgent)) {
    return "Linux";
  }
  return platform || "Unknown";
}

function browserInfo() {
  const brands = navigator.userAgentData?.brands?.filter(
    (brand) => !/not.?a.?brand/i.test(brand.brand),
  );
  if (brands?.length) {
    return brands.map((brand) => `${brand.brand} ${brand.version}`).join(", ");
  }

  const agent = navigator.userAgent;
  const patterns = [
    ["Microsoft Edge", /Edg(?:A|iOS)?\/([\d.]+)/],
    ["Opera", /(?:OPR|Opera)\/([\d.]+)/],
    ["Google Chrome", /(?:Chrome|CriOS)\/([\d.]+)/],
    ["Firefox", /(?:Firefox|FxiOS)\/([\d.]+)/],
    ["Safari", /Version\/([\d.]+).*Safari/],
  ];
  for (const [name, pattern] of patterns) {
    const match = agent.match(pattern);
    if (match) {
      return `${name} ${match[1]}`;
    }
  }
  return "Browser version not shared";
}

function formatBytes(bytes) {
  if (!Number.isFinite(bytes)) {
    return "Not available";
  }
  const units = ["B", "KB", "MB", "GB", "TB"];
  let amount = bytes;
  let unit = 0;
  while (amount >= 1024 && unit < units.length - 1) {
    amount /= 1024;
    unit += 1;
  }
  return `${amount.toFixed(unit > 0 ? 1 : 0)} ${units[unit]}`;
}

function showInstallGuide({ scroll = true } = {}) {
  const platform = platformInfo();
  const stepsByPlatform = {
    iOS: [
      "If you are in another app or browser, open this page in Safari.",
      "Tap Share, choose “Add to Home Screen”, then tap Add.",
    ],
    Android: [
      "Tap the install button above if your browser offers direct installation.",
      "Otherwise, open the browser menu and choose “Install app” or “Add to Home screen”.",
    ],
    macOS: [
      "Select the install button above. In Safari, use File → Add to Dock; in Chrome or Edge, use the install icon or browser menu.",
      "Confirm to add DeviceGlance to your Dock or Applications.",
    ],
    Windows: [
      "Select the install button above if your browser offers direct installation.",
      "Otherwise, in Edge or Chrome use the install icon in the address bar or the browser menu and choose “Install DeviceGlance”.",
    ],
    Linux: [
      "Select the install button above if your browser offers direct installation.",
      "Otherwise, in a supported Chromium browser open the menu and choose “Install page as app” or “Install DeviceGlance”.",
    ],
    ChromeOS: [
      "Select the install button above if Chrome offers direct installation.",
      "Otherwise, open the Chrome menu and choose “Install DeviceGlance” or “Create shortcut”, then enable “Open as window”.",
    ],
  };
  const steps = stepsByPlatform[platform] || [
    "Open this page in a browser that supports Progressive Web Apps.",
    "Use the browser menu’s Install app or Add to Home Screen option, if available.",
  ];

  installTitle.textContent = `Install DeviceGlance on ${platform}`;
  installSteps.replaceChildren(
    ...steps.map((step) => {
      const item = document.createElement("li");
      item.textContent = step;
      return item;
    }),
  );
  installGuide.hidden = false;
  if (scroll) {
    installGuide.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }
}

function setAppInstallLink() {
  const appUrl = new URL(window.location.href);
  appUrl.search = "";
  appUrl.hash = "";
  appInstallLink.href = appUrl.href;
  appInstallLink.textContent = appUrl.href;
}

async function copyAppInstallLink() {
  try {
    if (!navigator.clipboard?.writeText) {
      throw new Error("Clipboard access is unavailable in this browser.");
    }
    await navigator.clipboard.writeText(appInstallLink.href);
    copyStatus.textContent = "Link copied.";
  } catch {
    copyStatus.textContent = "Copy unavailable. Select the link above and copy it.";
  }
}

function setupInstallButton() {
  const platform = platformInfo();
  installButton.textContent = `Install on ${platform}`;

  if (window.DeviceGlanceNative) {
    installButton.hidden = true;
    return;
  }

  if (window.matchMedia("(display-mode: standalone)").matches || navigator.standalone === true) {
    installButton.textContent = "Installed";
    installButton.disabled = true;
    return;
  }

  installButton.addEventListener("click", async () => {
    if (!installPrompt) {
      showInstallGuide();
      return;
    }
    try {
      await installPrompt.prompt();
      const { outcome } = await installPrompt.userChoice;
      installPrompt = null;
      if (outcome === "accepted") {
        installButton.textContent = "Installed";
        installButton.disabled = true;
        installGuide.hidden = true;
      }
    } catch (error) {
      console.error("The browser install prompt could not be opened:", error);
      showInstallGuide();
    }
  });

  window.addEventListener("beforeinstallprompt", (event) => {
    event.preventDefault();
    installPrompt = event;
    installButton.textContent = `Install on ${platform}`;
  });
  window.addEventListener("appinstalled", () => {
    installPrompt = null;
    installButton.textContent = "Installed";
    installButton.disabled = true;
    installGuide.hidden = true;
  });

  showInstallGuide({ scroll: false });
}

async function showDeviceModel() {
  const nativeBridge = window.DeviceGlanceNative;
  const nativeName = nativeBridge?.getDeviceName?.() || "";
  const nativeArchitecture = nativeBridge?.getArchitecture?.() || "";
  const nativeOsVersion = nativeBridge?.getOsVersion?.() || "";
  if (!navigator.userAgentData?.getHighEntropyValues) {
    setValue("model", nativeName || "Not shared by browser");
    setValue(
      "architecture",
      nativeArchitecture || "Not shared",
      nativeArchitecture ? "Reported by the native app" : "Browser keeps processor details private",
    );
    setValue("os-version", nativeOsVersion || "Not shared");
    if (nativeName) specModelInput.value = nativeName;
    showDeviceIdentity(nativeName);
    return;
  }

  try {
    const info = await navigator.userAgentData.getHighEntropyValues([
      "architecture",
      "bitness",
      "model",
      "platformVersion",
    ]);
    const model = nativeName || info.model || "";
    if (model) specModelInput.value = model;
    setValue("model", model || "Not shared by browser");
    showDeviceIdentity(model);
    const arch = nativeArchitecture || (info.architecture
      ? `${info.architecture}${info.bitness ? ` · ${info.bitness}-bit` : ""}`
      : "");
    setValue(
      "architecture",
      arch || "Not shared",
      nativeArchitecture ? "Reported by the native app" : info.architecture ? "Reported by your browser" : "Browser keeps processor details private",
    );
    setValue("os-version", nativeOsVersion || info.platformVersion || "Not shared");
  } catch {
    setValue("model", nativeName || "Not shared by browser");
    setValue(
      "architecture",
      nativeArchitecture || "Not shared",
      nativeArchitecture ? "Reported by the native app" : "Browser keeps processor details private",
    );
    setValue("os-version", nativeOsVersion || "Not shared");
    if (nativeName) specModelInput.value = nativeName;
    showDeviceIdentity(nativeName);
  }
}

function showMacBookNeoSpecs(model) {
  const heading = document.createElement("strong");
  heading.textContent = "Apple-published MacBook Neo family specifications";
  const specs = document.createElement("ul");
  for (const detail of [
    "13.0-inch display, 2408 × 1506 native resolution, 500 nits",
    "Apple A18 Pro: 6-core CPU and 5-core GPU",
    "8 GB unified memory; 256 GB or 512 GB storage configurations",
    "Wi-Fi 6E",
    "Published battery estimates: up to 16 hours video streaming or 11 hours wireless web",
  ]) {
    const item = document.createElement("li");
    item.textContent = detail;
    specs.append(item);
  }
  const note = document.createElement("p");
  note.textContent = "These are model-family specifications, not live readings. Storage configuration and current battery/runtime still need to be read from macOS.";
  const source = document.createElement("a");
  source.href = "https://www.apple.com/macbook-neo/specs/";
  source.target = "_blank";
  source.rel = "noopener noreferrer";
  source.textContent = "Source: Apple technical specifications";
  specLookupResult.replaceChildren(heading, specs, note, source);
}

function lookupManufacturerSpecs() {
  const model = specModelInput.value.trim();
  if (!model) {
    specModelInput.focus();
    specLookupResult.textContent = "Enter the device model or model number first.";
    return;
  }
  if (/macbook\s+neo/i.test(model)) {
    showMacBookNeoSpecs(model);
    return;
  }

  const query = `${model} official manufacturer technical specifications`;
  const searchUrl = new URL("https://www.google.com/search");
  searchUrl.searchParams.set("q", query);
  const link = document.createElement("a");
  link.href = searchUrl.href;
  link.target = "_blank";
  link.rel = "noopener noreferrer";
  link.textContent = "Open manufacturer-spec search";
  const notice = document.createElement("p");
  notice.textContent = "Search results come from Google; verify specifications on the device maker’s own site.";
  specLookupResult.replaceChildren(notice, link);
}

function showDeviceIdentity(model) {
  const platform = platformInfo();
  const isMobile = platform === "Android" || platform === "iOS";
  const genericNames = {
    Android: "Android device",
    iOS: "Apple mobile device",
    Linux: "Linux device",
    macOS: "Mac computer",
    Windows: "Windows PC",
  };
  const modelSource = window.DeviceGlanceNative?.getDeviceName
    ? "the native app"
    : "your browser";
  setText("device-name", model || genericNames[platform] || `${platform} device`);
  setText(
    "device-name-detail",
    model ? `Model reported by ${modelSource}` : "Exact model hidden by browser privacy",
  );
  const laptopArt = document.getElementById("device-laptop-art");
  const phoneArt = document.getElementById("device-phone-art");
  if (laptopArt && phoneArt) {
    laptopArt.style.display = isMobile ? "none" : "";
    phoneArt.style.display = isMobile ? "" : "none";
  }
  configurePlatformPresentation(platform);
  renderHealthCheck();
}

function configurePlatformPresentation(platform = platformInfo()) {
  const downloadBanner = document.querySelector("#desktop-download");
  const introCopy = document.querySelector("#intro-copy");
  const nativeApp = Boolean(window.DeviceGlanceNative);
  const showMacDownload = platform === "macOS" && !nativeApp;

  downloadBanner.hidden = !showMacDownload;
  if (nativeApp) {
    introCopy.textContent =
      "DeviceGlance is running in its native app on this device. Available readings depend on the operating system and its privacy controls.";
  } else if (showMacDownload) {
    introCopy.textContent =
      "This browser preview can be installed on your Mac. For additional system readings, download the native macOS app below; device details remain on this device.";
  } else {
    introCopy.textContent =
      `DeviceGlance runs as an installable web app on ${platform}. Install it for quick access; system readings vary with browser and operating-system privacy limits.`;
  }
}

function showNetwork() {
  const connection =
    navigator.connection || navigator.mozConnection || navigator.webkitConnection;
  const nativeBridge = window.DeviceGlanceNative;
  const wifiPrivateIp = nativeBridge?.getWifiPrivateIPAddress?.();
  setValue("wifi-ip", wifiPrivateIp || "Hidden by browser privacy");
  setValue("wifi-interface", nativeBridge?.getWifiInterfaceName?.() || "Not exposed by browser");
  setValue("wifi-gateway", nativeBridge?.getWifiGatewayAddress?.() || "Not exposed by browser");
  setValue("wifi-dns", nativeBridge?.getWifiDnsServers?.() || "Not exposed by browser");
  setValue("wifi-link-speed", nativeBridge?.getWifiLinkSpeed?.() || "Not exposed by browser");
  setValue("wifi-frequency", nativeBridge?.getWifiFrequency?.() || "Not exposed by browser");
  setValue("wifi-signal", nativeBridge?.getWifiSignalStrength?.() || "Not exposed by browser");
  const refresh = () => {
    const online = navigator.onLine;
    setValue("online", online ? "Online" : "Offline");
    setValue("network", online ? "Connected" : "Offline");

    if (!connection) {
      setValue("connection-type", "Not shared");
      setValue("downlink", "Not shared");
      setValue("save-data", "Not shared");
      setValue("rtt", "Not shared");
      setValue("network", online ? "Online" : "Offline", "Connection details are not shared by this browser");
      renderHealthCheck();
      return;
    }

    const type = connection.effectiveType || connection.type || "Connected";
    const downlink = Number.isFinite(connection.downlink)
      ? `${connection.downlink} Mb/s (estimate)`
      : "Not shared";
    const status = `${navigator.onLine ? type : "Offline"}${Number.isFinite(connection.downlink) ? ` · ${connection.downlink} Mb/s` : ""}`;
    setValue("network", status, "Connection hints provided by browser");
    setValue("connection-type", connection.type || connection.effectiveType || "Not shared");
    setValue("downlink", downlink);
    setValue("save-data", typeof connection.saveData === "boolean" ? (connection.saveData ? "On" : "Off") : "Not shared");
    setValue("rtt", Number.isFinite(connection.rtt) ? `${connection.rtt} ms (estimate)` : "Not shared");
    renderHealthCheck();
  };

  if (!networkListenersAttached) {
    window.addEventListener("online", refresh);
    window.addEventListener("offline", refresh);
    connection?.addEventListener?.("change", refresh);
    networkListenersAttached = true;
  }
  refresh();
}

function showNativeBattery() {
  const nativeBatteryLevel = window.DeviceGlanceNative?.getBatteryLevel?.();
  if (!nativeBatteryLevel) {
    return false;
  }
  const charging = window.DeviceGlanceNative?.isBatteryCharging?.();
  setValue("battery", `${nativeBatteryLevel}%`, charging ? "Charging" : "On battery");
  renderHealthCheck();
  return true;
}

async function showBattery() {
  const nativeWear = window.DeviceGlanceNative?.getBatteryWear?.();
  setValue("battery-wear", nativeWear || "Not exposed by this browser");
  if (!navigator.getBattery) {
    if (showNativeBattery()) {
      return;
    }
    setValue("battery", "Not available", "Battery information is restricted by this browser");
    return;
  }

  try {
    batteryPromise ||= navigator.getBattery();
    batteryManager = await batteryPromise;
    const update = () => {
      setValue(
        "battery",
        `${Math.round(batteryManager.level * 100)}%`,
        batteryManager.charging ? "Charging" : "On battery",
      );
      renderHealthCheck();
    };
    update();
    if (!batteryListenersAttached) {
      batteryManager.addEventListener("levelchange", update);
      batteryManager.addEventListener("chargingchange", update);
      batteryListenersAttached = true;
    }
  } catch {
    if (!showNativeBattery()) {
      setValue("battery", "Not shared", "Browser blocked battery information");
    }
  }
}

async function showStorage() {
  const nativeBridge = window.DeviceGlanceNative;
  const nativeStorage = nativeBridge?.getSystemStorage?.();
  if (nativeStorage) {
    setValue("system-storage", nativeStorage);
  }
  if (!navigator.storage?.estimate) {
    setValue("storage-used", "Not available");
    setValue("storage-quota", "Not available");
    renderHealthCheck();
    return;
  }
  try {
    const estimate = await navigator.storage.estimate();
    setValue("storage-used", formatBytes(estimate.usage));
    setValue("storage-quota", formatBytes(estimate.quota));
  } catch {
    setValue("storage-used", "Not shared");
    setValue("storage-quota", "Not shared");
  }
  renderHealthCheck();
}

async function requestNative(action, payload = {}) {
  const bridge = window.DeviceGlanceNative;
  if (typeof bridge?.request !== "function") {
    throw new Error("This native app does not provide the requested operation.");
  }
  let reply;
  if (typeof bridge.requestAsync === "function") {
    const requestId = `deviceglance-${Date.now()}-${Math.random().toString(36).slice(2)}`;
    reply = await new Promise((resolve, reject) => {
      androidNativeRequests.set(requestId, resolve);
      try {
        bridge.requestAsync(requestId, action, JSON.stringify(payload));
      } catch (error) {
        androidNativeRequests.delete(requestId);
        reject(error);
      }
    });
  } else {
    reply = await bridge.request(action, JSON.stringify(payload));
  }
  const result = typeof reply === "string" ? JSON.parse(reply) : reply;
  if (!result || result.ok !== true) {
    throw new Error(result?.error || "The native operation failed.");
  }
  return result;
}

function updateWireGuardControls(state) {
  wireGuardHasProfile = state.profileImported;
  wireGuardImportButton.disabled = state.active;
  wireGuardConnectButton.disabled = !state.profileImported || state.active;
  wireGuardDisconnectButton.disabled = !state.active;
  wireGuardForgetButton.disabled = !state.profileImported || state.active;
}

async function refreshWireGuardStatus() {
  if (!hasNativeWireGuard) return;
  try {
    const state = await requestNative("getWireGuardStatus");
    wireGuardStatus.textContent = state.active
      ? "WireGuard is connecting or active; traffic follows the selected tunnel profile."
      : state.profileImported
        ? "Disconnected. A WireGuard profile is stored locally."
        : "Disconnected. Import a WireGuard profile to begin.";
    updateWireGuardControls(state);
  } catch (error) {
    wireGuardStatus.textContent = `Could not read VPN status: ${error.message || "unknown error"}`;
  }
}

async function runWireGuardAction(action, pendingText, successText) {
  for (const button of [
    wireGuardImportButton,
    wireGuardConnectButton,
    wireGuardDisconnectButton,
    wireGuardForgetButton,
  ]) {
    button.disabled = true;
  }
  wireGuardStatus.textContent = pendingText;
  try {
    await requestNative(action);
    wireGuardStatus.textContent = successText;
  } catch (error) {
    wireGuardStatus.textContent = `WireGuard action failed: ${error.message || "unknown error"}`;
  }
  await refreshWireGuardStatus();
}

wireGuardImportButton.addEventListener("click", () => {
  if (
    wireGuardHasProfile &&
    !window.confirm("Replace the saved WireGuard profile with a newly imported one?")
  ) {
    return;
  }
  runWireGuardAction(
    "importWireGuardProfile",
    "Choose a WireGuard .conf profile.",
    "WireGuard profile imported into private app storage.",
  );
});
wireGuardConnectButton.addEventListener("click", () => {
  runWireGuardAction(
    "startWireGuard",
    "Requesting Android VPN permission and connecting…",
    "WireGuard tunnel connected.",
  );
});
wireGuardDisconnectButton.addEventListener("click", () => {
  runWireGuardAction("stopWireGuard", "Disconnecting…", "WireGuard tunnel disconnected.");
});
wireGuardForgetButton.addEventListener("click", () => {
  if (!window.confirm("Remove the saved WireGuard profile from this app?")) return;
  runWireGuardAction("forgetWireGuardProfile", "Removing saved profile…", "WireGuard profile removed.");
});

async function loadOsLifecycle() {
  const product = selectedOsLifecycleProduct();
  if (!product) {
    osSupportStatus.textContent = osSupportProduct.value === "other"
      ? "Enter a valid product slug using letters, numbers, and hyphens."
      : "Choose an operating-system family.";
    return;
  }
  loadOsLifecycleButton.disabled = true;
  checkOsSupportButton.disabled = true;
  osSupportStatus.textContent = "Requesting lifecycle data for the selected OS family…";
  try {
    let result;
    if (typeof window.DeviceGlanceNative?.request === "function") {
      result = await requestNative("loadOsLifecycle", { product });
    } else {
      const controller = new AbortController();
      const timeout = window.setTimeout(() => controller.abort(), 10000);
      try {
        const response = await fetch(
          `https://endoflife.date/api/v1/products/${encodeURIComponent(product)}`,
          { cache: "no-store", signal: controller.signal },
        );
        if (!response.ok) {
          throw new Error(`Lifecycle service returned HTTP ${response.status}.`);
        }
        const body = await response.text();
        if (body.length > 500_000) {
          throw new Error("Lifecycle data exceeded the size limit.");
        }
        result = JSON.parse(body);
      } finally {
        window.clearTimeout(timeout);
      }
    }
    if (result?.ok === false) {
      throw new Error(result.error || "Lifecycle service rejected the request.");
    }
    const data = result.result || result;
    if (!Array.isArray(data.releases) || data.releases.length === 0) {
      throw new Error("The lifecycle service did not return release information.");
    }
    osLifecycleData = data;
    osSupportRelease.replaceChildren(new Option("Choose installed release…", ""));
    for (const release of data.releases) {
      const option = document.createElement("option");
      option.value = release.name;
      option.textContent = release.label || release.name;
      osSupportRelease.append(option);
    }
    osSupportRelease.disabled = false;
    const detectedRelease = detectedReleaseName(product);
    const detectedCycle = detectedRelease
      ? data.releases.find((release) => release.name === detectedRelease)
      : null;
    if (detectedCycle) {
      osSupportRelease.value = detectedCycle.name;
      checkOsSupportButton.disabled = false;
      checkOsLifecycle();
    } else {
      checkOsSupportButton.disabled = true;
      osSupportStatus.textContent =
        `Loaded ${data.releases.length} release records for ${data.label || product}. Choose the installed release to check its reported lifecycle.`;
    }
  } catch (error) {
    console.error("Could not load OS lifecycle data:", error);
    osSupportStatus.textContent =
      `Lifecycle data could not be loaded: ${error.message || "unknown error"}`;
  } finally {
    loadOsLifecycleButton.disabled = false;
  }
}

function checkOsLifecycle() {
  const release = osLifecycleData?.releases?.find(
    (item) => item.name === osSupportRelease.value,
  );
  if (!release) {
    osSupportStatus.textContent = "Choose a release from the loaded lifecycle data.";
    return;
  }
  const supportLabel = osLifecycleData.labels?.eol || "support";
  let status;
  if (release.isEol === true) {
    status = `${release.label || release.name}: the lifecycle data marks ${supportLabel.toLowerCase()} as ended${release.eolFrom ? ` on ${release.eolFrom}` : ""}.`;
  } else if (release.isMaintained === true) {
    status = `${release.label || release.name}: the lifecycle data currently marks this release as maintained.`;
  } else if (release.eolFrom) {
    status = `${release.label || release.name}: lifecycle data lists ${supportLabel.toLowerCase()} ending on ${release.eolFrom}.`;
  } else {
    status = `${release.label || release.name}: support status is not clear in the lifecycle data.`;
  }
  const latest = release.latest;
  if (latest?.name) {
    status += ` Latest listed update: ${latest.name}${latest.date ? ` (${latest.date})` : ""}.`;
  }
  osSupportStatus.textContent =
    `${status} Confirm the result with your OS vendor; device-model support and editions may differ.`;
}

async function scanAppCache() {
  scanAppCacheButton.disabled = true;
  clearAppCacheButton.disabled = true;
  storageCleanerStatus.textContent = "Checking DeviceGlance-owned cache…";
  try {
    if (typeof window.DeviceGlanceNative?.request === "function") {
      const result = await requestNative("getAppCacheUsage");
      storageCleanerStatus.textContent = result.sizeKnown === false
        ? "DeviceGlance cache size is not fully reported by iOS. The cleanup can still remove app-owned temporary files and WebKit disk/memory cache; saved snapshots and personal files are excluded."
        : `DeviceGlance temporary cache: ${formatBytes(result.bytes)}. Saved snapshots and personal files are outside this cleanup.`;
      clearAppCacheButton.disabled = result.canClear !== true;
      return;
    }

    if (!("caches" in window)) {
      storageCleanerStatus.textContent =
        "This browser does not expose a removable DeviceGlance offline cache.";
      return;
    }

    eligibleBrowserCaches = (await caches.keys()).filter((name) =>
      name.startsWith("deviceglance-shell-"),
    );
    const estimate = await navigator.storage?.estimate?.();
    const siteUsage = Number.isFinite(estimate?.usage)
      ? ` Browser-reported site storage is about ${formatBytes(estimate.usage)}; the browser does not expose exact per-cache size.`
      : "";
    storageCleanerStatus.textContent = eligibleBrowserCaches.length
      ? `Found ${eligibleBrowserCaches.length} DeviceGlance offline cache(s).${siteUsage} Clear removes only those app-shell caches.`
      : `No DeviceGlance offline cache was found.${siteUsage}`;
    clearAppCacheButton.disabled = eligibleBrowserCaches.length === 0;
  } catch (error) {
    console.error("DeviceGlance cache scan failed:", error);
    storageCleanerStatus.textContent =
      `Could not check the app cache: ${error.message || "unknown error"}`;
  } finally {
    scanAppCacheButton.disabled = false;
  }
}

async function clearAppCache() {
  const confirmed = window.confirm(
    "Clear only DeviceGlance temporary cache? This may remove offline app files until they are cached again. Saved snapshots, personal files, and other apps' data will not be deleted.",
  );
  if (!confirmed) return;

  scanAppCacheButton.disabled = true;
  clearAppCacheButton.disabled = true;
  storageCleanerStatus.textContent = "Clearing DeviceGlance temporary cache…";
  try {
    let removedBytes = 0;
    if (typeof window.DeviceGlanceNative?.request === "function") {
      const result = await requestNative("clearAppCache");
      removedBytes = result.removedBytes;
    } else {
      for (const name of eligibleBrowserCaches) {
        if (name.startsWith("deviceglance-shell-")) {
          await caches.delete(name);
        }
      }
      eligibleBrowserCaches = [];
    }
    storageCleanerStatus.textContent =
      `DeviceGlance cache cleared${Number.isFinite(removedBytes) ? ` (about ${formatBytes(removedBytes)} removed)` : ""}. Reload to rebuild the offline app shell.`;
  } catch (error) {
    console.error("DeviceGlance cache cleanup failed:", error);
    storageCleanerStatus.textContent =
      `Could not clear the app cache: ${error.message || "unknown error"}`;
    clearAppCacheButton.disabled = false;
  } finally {
    scanAppCacheButton.disabled = false;
  }
}

function bytesFromText(value) {
  const match = value.match(/([\d,]+(?:\.\d+)?)\s*(B|KB|MB|GB|TB)\b/i);
  if (!match) return null;
  const units = ["B", "KB", "MB", "GB", "TB"];
  return Number(match[1].replaceAll(",", "")) * 1024 ** units.indexOf(match[2].toUpperCase());
}

function renderHardwareCheck(name, passed, detail, fix, checks, findings) {
  const check = { name, passed, detail, fix };
  checks.push(check);
  if (!passed) findings.push(check);
}

function renderHealthCheck() {
  if (!healthSummary || !healthFindings || !healthSearchLink) return;

  const checks = [];
  const findings = [];
  renderHardwareCheck(
    "Internet connection",
    navigator.onLine,
    navigator.onLine ? "The browser reports this device online." : "The browser reports this device offline.",
    "Reconnect to a trusted network, then check whether a sign-in page, VPN, or firewall is blocking access.",
    checks,
    findings,
  );

  const bridge = window.DeviceGlanceNative;
  const usedMemory = bytesFromText(bridge?.getUsedDeviceMemory?.() || "");
  const availableMemory = bytesFromText(bridge?.getAvailableDeviceMemory?.() || "");
  if (usedMemory !== null && availableMemory !== null && usedMemory + availableMemory > 0) {
    const memoryPercent = (usedMemory / (usedMemory + availableMemory)) * 100;
    if (memoryPercent >= 90) {
      renderHardwareCheck(
        "Memory use",
        false,
        `${memoryPercent.toFixed(0)}% of reported memory is in use.`,
        "Review memory-heavy apps and recheck. A high reading can be temporary and does not diagnose faulty RAM.",
        checks,
        findings,
      );
    } else {
      renderHardwareCheck(
        "Memory use",
        true,
        `${memoryPercent.toFixed(0)}% of reported memory is in use.`,
        "",
        checks,
        findings,
      );
    }
  }

  const systemStorage = bridge?.getSystemStorage?.() || "";
  const storageMatch = systemStorage.match(/([\d.]+)\s*GB total.*?([\d.]+)\s*GB available/i);
  if (storageMatch) {
    const total = Number(storageMatch[1]);
    const available = Number(storageMatch[2]);
    if (total > 0 && Number.isFinite(available)) {
      const freePercent = Math.min(100, Math.max(0, (available / total) * 100));
      if (freePercent <= 10) {
        renderHardwareCheck(
          "System storage",
          false,
          `${freePercent.toFixed(1)}% of reported system storage is available.`,
          "Back up important files, then use your operating system's storage settings to remove or move files you recognize.",
          checks,
          findings,
        );
      } else {
        renderHardwareCheck(
          "System storage",
          true,
          `${freePercent.toFixed(1)}% of reported system storage is available.`,
          "",
          checks,
          findings,
        );
      }
    }
  }

  const battery = document.querySelector("#battery-value")?.textContent || "";
  const batteryDetail = document.querySelector("#battery-detail")?.textContent || "";
  const batteryMatch = battery.match(/(\d+(?:\.\d+)?)%/);
  if (batteryMatch) {
    const level = Number(batteryMatch[1]);
    if (level <= 20 && !/charg/i.test(batteryDetail)) {
      renderHardwareCheck(
        "Battery charge",
        false,
        `${level}% charge; battery wear is not measured.`,
        "Connect the device to power. A low charge reading is not a battery health diagnosis.",
        checks,
        findings,
      );
    } else {
      renderHardwareCheck(
        "Battery charge",
        true,
        `${level}% charge; battery wear is not measured.`,
        "",
        checks,
        findings,
      );
    }
  }

  if (lastDnsTest) {
    renderHardwareCheck(
      "DNS / HTTPS test",
      lastDnsTest.passed,
      lastDnsTest.detail,
      "Reconnect to Wi-Fi, check the router's DNS or VPN settings, and retry. DeviceGlance does not change network settings.",
      checks,
      findings,
    );
  }

  healthFindings.replaceChildren();
  for (const check of checks) {
    const item = document.createElement("li");
    item.className = check.passed ? "health-ok" : "health-attention";
    const label = document.createElement("strong");
    label.textContent = `${check.passed ? "OK" : "CHECK"} · ${check.name}: `;
    item.append(label, document.createTextNode(check.detail));
    if (!check.passed) {
      const fix = document.createElement("span");
      fix.className = "health-fix";
      fix.textContent = ` Suggested next step: ${check.fix}`;
      item.append(fix);
    }
    healthFindings.append(item);
  }

  if (findings.length) {
    healthSummary.textContent = `${findings.length} attention signal(s) found in readings available to this app. This is not proof of hardware failure.`;
    healthSummary.dataset.state = "attention";
  } else if (checks.some((check) => ["Memory use", "System storage", "Battery charge"].includes(check.name))) {
    healthSummary.textContent = `No warning signals found across ${checks.length} available check(s).`;
    healthSummary.dataset.state = "clear";
    const item = document.createElement("li");
    item.className = "health-limited";
    item.textContent = "Temperature, fan, disk SMART health, and battery wear are not reliably exposed to this app.";
    healthFindings.append(item);
  } else {
    healthSummary.textContent = "Limited: this browser does not expose system-level hardware health readings.";
    healthSummary.dataset.state = "limited";
    const item = document.createElement("li");
    item.className = "health-limited";
    item.textContent = checks.length
      ? "Network status is available, but no hardware readings were shared. Open a native app for supported system metrics."
      : "Open a native app for supported system readings. No hardware failure can be confirmed from this browser.";
    healthFindings.append(item);
  }

  const model = specModelInput.value.trim();
  const issueNames = findings.map((item) => item.name);
  const query = `${model || platformInfo()} official manufacturer support ${issueNames.join(" ") || "hardware diagnostics"}`;
  healthSearchLink.href = `https://www.google.com/search?${new URLSearchParams({ q: query })}`;
  healthSearchStatus.textContent = "The search includes the device model and warning labels only after you select the link.";
}

async function showOfflineState() {
  if (!("serviceWorker" in navigator)) {
    setValue("offline", "Not supported by browser");
    return;
  }
  try {
    const registrations = await navigator.serviceWorker.getRegistrations();
    setValue("offline", registrations.length ? "App shell cached" : "Not installed yet");
  } catch {
    setValue("offline", "Status unavailable");
  }
}

function showNativeRuntime() {
  const nativeBridge = window.DeviceGlanceNative;
  const uptime = nativeBridge?.getUptime?.();
  const processes = nativeBridge?.getRunningProcessCount?.();
  if (uptime) {
    setValue("uptime", uptime);
  }
  if (processes) {
    setValue("processes", processes);
  }
}

function showDisplayAndHardware() {
  const screen = window.screen;
  const pixelRatio = window.devicePixelRatio || 1;
  const nativeBridge = window.DeviceGlanceNative;
  const nativePixels = nativeBridge?.getNativePixelResolution?.();
  const nativeDisplayCount = nativeBridge?.getConnectedDisplayCount?.();
  const nativeConnectedDisplays = nativeBridge?.getConnectedDisplays?.();
  const nativeGraphicsAdapters = nativeBridge?.getGraphicsAdapters?.();
  const nativeRefresh = nativeBridge?.getRefreshRate?.();
  const nativeScreenType = nativeBridge?.getScreenType?.();
  const nativeBrightness = nativeBridge?.getPeakBrightnessNits?.();
  const orientation = screen.orientation?.type || "Not shared";
  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const memory = navigator.deviceMemory;
  const nativeMemory = nativeBridge?.getDeviceMemory?.() || "";
  const nativeMemoryUsed = nativeBridge?.getUsedDeviceMemory?.() || "";
  const nativeMemoryAvailable = nativeBridge?.getAvailableDeviceMemory?.() || "";
  const threads = nativeBridge?.getLogicalCPUCount?.() || navigator.hardwareConcurrency;
  const touchPoints = navigator.maxTouchPoints;

  setValue("threads", threads ? String(threads) : "Not shared");
  setValue(
    "threads-detail",
    threads
      ? nativeBridge?.getLogicalCPUCount?.()
        ? "Logical processors reported by the native app"
        : "Logical processors reported to this page"
      : "Processor count is not exposed",
  );
  setText("threads-detail-value", threads ? String(threads) : "Not shared");
  const memoryValue = nativeMemory || (memory ? `≈ ${memory} GB` : "");
  const memoryDetail = nativeMemory
    ? "Reported by the native app"
    : memory
      ? "Approximate browser-provided estimate"
      : "This browser does not expose device RAM";
  setValue("memory", memoryValue || "Not shared");
  setValue("memory-detail", memoryDetail);
  setText("memory-detail-value", memoryValue || "Not shared");
  setValue("memory-used", nativeMemoryUsed || "Not exposed by browser");
  setValue("memory-available", nativeMemoryAvailable || "Not exposed by browser");
  setValue("touch", touchPoints ? `${touchPoints} touch point${touchPoints === 1 ? "" : "s"}` : "No touch reported");
  setValue("connected-display-count", nativeDisplayCount || "Not exposed by browser");
  setValue("connected-displays", nativeConnectedDisplays || "Not exposed by browser");
  setValue("graphics-adapters", nativeGraphicsAdapters || "Not exposed by browser");
  setValue("screen", `${screen.width} × ${screen.height} CSS px`);
  setValue(
    "native-pixels",
    nativePixels ||
      `${Math.round(screen.width * pixelRatio)} × ${Math.round(screen.height * pixelRatio)} px (estimated)`,
  );
  setValue("available-screen", `${screen.availWidth} × ${screen.availHeight} CSS px`);
  setValue("display", `${window.innerWidth} × ${window.innerHeight} px`);
  setValue("pixel-ratio", `${pixelRatio}×`);
  setValue("color-depth", `${screen.colorDepth}-bit`);
  setValue("orientation", orientation.replace("-", " "));
  setValue("motion", reducedMotion ? "Preferred" : "No preference");
  setValue("screen-type", nativeScreenType || "Not exposed by browser");
  setValue("brightness", nativeBrightness || "Not exposed by browser");
  setValue("response-time", "Not exposed by browser");
  if (nativeRefresh) {
    setValue("refresh", nativeRefresh);
    const refreshRate = Number.parseFloat(nativeRefresh);
    setValue(
      "frame-interval",
      Number.isFinite(refreshRate) && refreshRate > 0
        ? `${(1000 / refreshRate).toFixed(2)} ms (from display mode)`
        : "Display refresh rate unavailable",
    );
  } else {
    measureFrameCadence();
  }
}

function measureFrameCadence() {
  const intervals = [];
  let firstFrame;
  let previousFrame;

  const capture = (timestamp) => {
    if (firstFrame === undefined) {
      firstFrame = timestamp;
    } else {
      intervals.push(timestamp - previousFrame);
    }
    previousFrame = timestamp;

    if (timestamp - firstFrame < 1200) {
      requestAnimationFrame(capture);
      return;
    }

    intervals.sort((left, right) => left - right);
    const median = intervals[Math.floor(intervals.length / 2)];
    if (!Number.isFinite(median) || median <= 0) {
      setValue("refresh", "Unavailable");
      setValue("frame-interval", "Unavailable");
      return;
    }
    setValue("refresh", `${(1000 / median).toFixed(1)} Hz (observed)`);
    setValue("frame-interval", `${median.toFixed(2)} ms (observed)`);
  };

  setValue("refresh", "Measuring…");
  setValue("frame-interval", "Measuring…");
  requestAnimationFrame(capture);
}

function showSystemInfo() {
  const platform = platformInfo();
  document.querySelector("#live-platform").textContent = `· ${platform.toUpperCase()}`;
  setValue("platform", platform);
  setValue("system", platform);
  setValue("browser", browserInfo());
  setValue("language", navigator.languages?.join(", ") || navigator.language || "Not shared");
  setValue("timezone", Intl.DateTimeFormat().resolvedOptions().timeZone || "Not shared");
  setValue("cookies", navigator.cookieEnabled ? "Enabled" : "Disabled");
  setValue("secure", window.isSecureContext ? "Secure context" : "Not secure");
}

function showLoadTime() {
  const navigation = performance.getEntriesByType("navigation")[0];
  if (!navigation) {
    setValue("startup", "Not available");
    return;
  }
  if (!navigation.loadEventEnd) {
    setValue("startup", "Measuring…");
    window.addEventListener("load", () => window.setTimeout(showLoadTime, 0), { once: true });
    return;
  }
  setValue("startup", `${Math.round(navigation.loadEventEnd - navigation.startTime)} ms`);
}

function formatDuration(milliseconds) {
  const seconds = Math.floor(milliseconds / 1000);
  const hours = Math.floor(seconds / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  const remainder = seconds % 60;
  if (hours) return `${hours}h ${minutes}m`;
  if (minutes) return `${minutes}m ${remainder}s`;
  return `${remainder}s`;
}

function updateSessionDuration() {
  setValue("session", formatDuration(performance.now() - sessionStartedAt));
}

function updateReportStatus() {
  const status = document.querySelector("#refresh-status");
  status.textContent = `Updated ${new Intl.DateTimeFormat(undefined, { hour: "numeric", minute: "2-digit", second: "2-digit" }).format(new Date())}`;
}

function feedbackMailto(category, rating, message) {
  const subject = encodeURIComponent(`DeviceGlance ${category}`);
  const body = encodeURIComponent(`Type: ${category}\nRating: ${rating}\n\n${message}`);
  return `mailto:neelninja777@gmail.com?subject=${subject}&body=${body}`;
}

function openFeedbackDraft(event) {
  event.preventDefault();
  if (!feedbackForm.reportValidity()) return;

  const formData = new FormData(feedbackForm);
  const category = String(formData.get("category") || "General feedback");
  const rating = String(formData.get("rating") || "Not rated");
  const message = String(formData.get("message") || "").trim();
  feedbackStatus.textContent = "Opening your email app. Review the draft before sending.";
  window.location.href = feedbackMailto(category, rating, message);
}

function openLegalDisclosureFromHash() {
  const disclosure = document.getElementById(window.location.hash.slice(1));
  if (disclosure instanceof HTMLDetailsElement) {
    disclosure.open = true;
  }
}

async function refreshReport() {
  configurePlatformPresentation();
  showSystemInfo();
  showDisplayAndHardware();
  showNetwork();
  showNativeRuntime();
  await showBattery();
  showLoadTime();
  updateSessionDuration();
  updateReportStatus();
  await Promise.all([showDeviceModel(), showStorage(), showOfflineState()]);
  renderHealthCheck();
}

function exportReport() {
  const report = collectReport();
  const blob = new Blob([JSON.stringify(report, null, 2)], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = `deviceglance-report-${new Date().toISOString().slice(0, 10)}.json`;
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function collectReport() {
  const values = {};
  for (const panel of document.querySelectorAll(".details-panel")) {
    for (const row of panel.querySelectorAll(".detail-list > div")) {
      const label = row.querySelector("dt")?.textContent.trim();
      const value = row.querySelector("dd")?.textContent.trim();
      if (label && value) {
        values[label] = value;
      }
    }
  }
  const report = {
    app: "DeviceGlance System Snapshot",
    generatedAt: new Date().toISOString(),
    values,
    health: {
      summary: healthSummary.textContent,
      checks: [...healthFindings.querySelectorAll("li")].map((item) => item.textContent),
      scope: document.querySelector("#health-scope").textContent,
    },
  };
  return report;
}

async function saveCurrentSnapshot() {
  saveSnapshotButton.disabled = true;
  snapshotStatus.textContent = "Saving this report to the local SQLite database…";
  try {
    const result = await requestNative("saveSnapshot", { report: collectReport() });
    snapshotStatus.textContent =
      `Snapshot saved on this device (${result.deviceModel}, ${result.savedAt}).`;
  } catch (error) {
    console.error("Could not save snapshot:", error);
    snapshotStatus.textContent = `Snapshot was not saved: ${error.message || "unknown error"}`;
  } finally {
    saveSnapshotButton.disabled = false;
  }
}

function renderSnapshotList(snapshots) {
  snapshotList.replaceChildren();
  for (const snapshot of snapshots) {
    const item = document.createElement("li");
    const openButton = document.createElement("button");
    openButton.className = "snapshot-open";
    openButton.type = "button";
    openButton.textContent = `${snapshot.deviceModel} · ${snapshot.savedAt}`;
    openButton.addEventListener("click", () => loadSnapshot(snapshot.id));
    const deleteButton = document.createElement("button");
    deleteButton.className = "snapshot-delete";
    deleteButton.type = "button";
    deleteButton.textContent = "Delete";
    deleteButton.setAttribute("aria-label", `Delete snapshot from ${snapshot.savedAt}`);
    deleteButton.addEventListener("click", () => deleteSnapshot(snapshot.id));
    item.append(openButton, deleteButton);
    snapshotList.append(item);
  }
  if (snapshots.length === 0) {
    const empty = document.createElement("li");
    empty.textContent = "No saved snapshots.";
    snapshotList.append(empty);
  }
}

async function refreshSnapshotList() {
  refreshSnapshotsButton.disabled = true;
  snapshotStatus.textContent = "Loading saved snapshots…";
  try {
    const result = await requestNative("listSnapshots");
    renderSnapshotList(result.snapshots);
    snapshotStatus.textContent = `${result.snapshots.length} snapshot(s) stored locally.`;
  } catch (error) {
    console.error("Could not list snapshots:", error);
    snapshotStatus.textContent = `Could not load snapshots: ${error.message || "unknown error"}`;
  } finally {
    refreshSnapshotsButton.disabled = false;
  }
}

async function loadSnapshot(id) {
  snapshotStatus.textContent = "Loading selected snapshot…";
  try {
    const result = await requestNative("loadSnapshot", { id });
    snapshotDetail.textContent = JSON.stringify(result.report, null, 2);
    snapshotDetail.hidden = false;
    snapshotStatus.textContent = `Showing snapshot ${result.id}.`;
  } catch (error) {
    console.error("Could not load snapshot:", error);
    snapshotStatus.textContent = `Could not open snapshot: ${error.message || "unknown error"}`;
  }
}

async function deleteSnapshot(id) {
  if (!window.confirm("Permanently delete this saved snapshot from this device?")) return;
  snapshotStatus.textContent = "Deleting selected snapshot…";
  try {
    await requestNative("deleteSnapshot", { id });
    snapshotDetail.hidden = true;
    snapshotDetail.textContent = "";
    await refreshSnapshotList();
  } catch (error) {
    console.error("Could not delete snapshot:", error);
    snapshotStatus.textContent = `Could not delete snapshot: ${error.message || "unknown error"}`;
  }
}

document.querySelector("#guide-close").addEventListener("click", () => {
  installGuide.hidden = true;
});
document.querySelector("#copy-install-link").addEventListener("click", copyAppInstallLink);
document.querySelector("#refresh-button").addEventListener("click", refreshReport);
document.querySelector("#health-refresh-button").addEventListener("click", refreshReport);
dnsTestButton.addEventListener("click", runDnsTest);
specLookupButton.addEventListener("click", lookupManufacturerSpecs);
specModelInput.addEventListener("keydown", (event) => {
  if (event.key === "Enter") lookupManufacturerSpecs();
});
document.querySelector("#export-button").addEventListener("click", exportReport);
saveSnapshotButton.addEventListener("click", saveCurrentSnapshot);
showSnapshotsButton.addEventListener("click", () => {
  snapshotManager.hidden = !snapshotManager.hidden;
  if (!snapshotManager.hidden) refreshSnapshotList();
});
refreshSnapshotsButton.addEventListener("click", refreshSnapshotList);
scanAppCacheButton.addEventListener("click", scanAppCache);
clearAppCacheButton.addEventListener("click", clearAppCache);
osSupportProduct.addEventListener("change", () => {
  osLifecycleData = null;
  osSupportRelease.replaceChildren(new Option("Load version list first", ""));
  osSupportRelease.disabled = true;
  checkOsSupportButton.disabled = true;
  setOsSupportProduct(osSupportProduct.value);
  osSupportStatus.textContent =
    "No network request is made until you select Load lifecycle data online.";
});
osSupportCustomProduct.addEventListener("input", () => {
  osLifecycleData = null;
  osSupportRelease.replaceChildren(new Option("Load version list first", ""));
  osSupportRelease.disabled = true;
  checkOsSupportButton.disabled = true;
  updateCustomLifecycleSource();
  osSupportStatus.textContent =
    "No network request is made until you select Load lifecycle data online.";
});
osSupportRelease.addEventListener("change", () => {
  checkOsSupportButton.disabled = !osSupportRelease.value;
});
loadOsLifecycleButton.addEventListener("click", loadOsLifecycle);
checkOsSupportButton.addEventListener("click", checkOsLifecycle);
feedbackForm.addEventListener("submit", openFeedbackDraft);
modemHelpForm.addEventListener("submit", showModemTroubleshooting);
window.addEventListener("resize", showDisplayAndHardware);
window.addEventListener("hashchange", openLegalDisclosureFromHash);
setInterval(updateSessionDuration, 1000);

openLegalDisclosureFromHash();
initializeOsSupport();
if (hasNativeWireGuard) refreshWireGuardStatus();
refreshReport();
setAppInstallLink();
setupInstallButton();

if ("serviceWorker" in navigator && window.isSecureContext) {
  navigator.serviceWorker.register("./service-worker.js").catch((error) => {
    console.error("Offline support could not be enabled:", error);
    setValue("offline", "Unavailable");
  }).then((registration) => registration && navigator.serviceWorker.ready).then((registration) => {
    if (registration) {
      setValue("offline", "App shell cached");
    }
  });
}
