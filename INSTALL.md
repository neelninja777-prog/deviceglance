# DeviceGlance desktop app

DeviceGlance is a local desktop system monitor built on the existing
cross-platform collectors in `Debug.py`. It refreshes CPU, RAM, storage,
battery, uptime, process count, hardware, and OS information automatically
every 10 seconds without sending readings anywhere. Wi-Fi connection details
are sampled at startup or when you select **Refresh**; recurring scans skip
Wi-Fi. Advanced radio details and connectivity tests run only when requested.

On the **Hardware health** page, **Run deeper read-only hardware scan** invokes
additional platform tools on demand: macOS `system_profiler` and `diskutil`,
Windows PowerShell/CIM providers, or Linux sysfs and optional `lsblk`/`smartctl`.
The scan does not request administrator access, change settings, or transmit
device details. Sensor, battery, and drive-health fields appear only when the
OS and installed tools expose them; `smartctl` may be absent or permission
restricted.

Select **Save snapshot** to add the current report to the desktop app's local
SQLite database. Saving is manual; scans are not automatically retained.
Saved entries can be reviewed or deleted from **Saved snapshots**. The database
is stored under the user's application-data directory and can include private
Wi-Fi details, so protect it like any other diagnostic report. The browser
dashboard keeps its separate **Export report** JSON download; it does not send
reports to a server.

The desktop app also checks the built-in firewall status using read-only
operating-system tools. It does not enable, configure, or replace a firewall.
Use the operating system's security settings to manage firewall protection;
an enabled firewall is only one part of device security.

On the web dashboard, **Storage cleaner** can remove only DeviceGlance's
versioned offline app-shell caches. On Android/iOS, native cleanup is limited
to DeviceGlance temporary cache. Cleanup is opt-in and does not delete saved
SQLite snapshots, personal files, or another app's data. The browser may not
report exact per-cache sizes.

The shared dashboard offers local SQLite snapshot save/review/delete in the
Android and iOS apps. The browser/PWA keeps its existing JSON export because
the browser cannot write to the native SQLite database. Snapshots can include
private network details; saving is manual. The iOS snapshot database is excluded
from device backups.

Battery wear is distinct from charge level. The opt-in desktop hardware scan
reports battery cycle count/condition/maximum capacity when macOS exposes them,
estimates Linux full-charge capacity against design capacity when sysfs
provides both values, and estimates Windows full-charge capacity from its WMI
battery providers when available. These are read-only estimates, not a repair
diagnosis. Android/iOS and ordinary browsers do not expose enough public data
for DeviceGlance to calculate wear; use the manufacturer's battery settings or
diagnostics.

**OS updates & end of support** includes official update links and an optional
on-demand lifecycle lookup. It contacts endoflife.date only after the user
selects **Load lifecycle data online**, sending the selected OS family or, for
**Other**, the entered endoflife.date product slug. It does not send the device
model or installed release. The user selects the release; where a mobile native
API reports its release, DeviceGlance can preselect it. Lifecycle records are
community-maintained, may not cover editions/carriers/device
models, and should be confirmed with the OS or device manufacturer. DeviceGlance
does not install updates or assert that a device model is discontinued unless
the manufacturer confirms it.

## Optional local AI assistant

The desktop app's **AI assistant** can analyze the current report using the
local Ollama service and the `llama3.2` model. Install Ollama, download the
model with `ollama pull llama3.2`, and make sure its local service is running.
DeviceGlance sends the question and current report only to `127.0.0.1:11434`;
it does not use a cloud provider or retain AI prompts as scan history. Local
model answers may be inaccurate and should be checked before acting. Model
download/setup is optional; the ordinary diagnostics work without it. In the
desktop app, **Import GGUF model** adds a user-selected model to Ollama's local
model store. Import runs locally and can require substantial disk space and
time; imported models remain managed by Ollama. The local assistant and GGUF
import are desktop-only. Native Android/iOS on-device models are not
implemented, and the mobile apps and browser/PWA do not send prompts to a
cloud AI service.

## Optional VPN

The Android and iOS apps can import one WireGuard `.conf` profile and connect
through their operating-system VPN approval flow. Android stores the profile in
private app storage; iOS saves it with the system VPN configuration. DeviceGlance
does not upload the profile. Use one from a VPN provider you trust; DeviceGlance
does not provide VPN servers, validate provider privacy claims, or guarantee
anonymity. Disconnect before switching VPN apps. The Android implementation
uses the official WireGuard tunnel library under Apache-2.0
([source and license](https://github.com/WireGuard/wireguard-android)). The
embedded VPN is limited to Android and iOS; Windows and Linux integrations are
not implemented.

Signed iOS distribution requires both the app provisioning profile and a
separate provisioning profile for the `com.deviceglance.ios.packet-tunnel`
Network Extension. The signed-IPA workflow expects this extension profile in
the `IOS_PACKET_TUNNEL_PROVISIONING_PROFILE_BASE64` GitHub Actions secret; both
profiles must include the Network Extension capability for your Apple team.
Before generating the iOS Xcode project locally, run
`sh ios/DeviceGlance/prepare-wireguardkit.sh`; this fetches the pinned upstream
WireGuardKit revision and applies local SwiftPM manifest and C-header
compatibility adjustments for current Xcode.

## Run from source

Python 3.9 or later and the platform's Tkinter package are required. On macOS,
use a Python distribution with Tcl/Tk 8.6 or newer; the Tcl/Tk 8.5 shipped with
Apple Command Line Tools is deprecated and is rejected by the macOS packager.

If `python3` reports Tcl/Tk 8.5, install the
[official Python 3.14.10 macOS installer](https://www.python.org/downloads/release/python-31410/).
Its installer includes a Tcl/Tk runtime; verify the installed version before
launching. This does not replace Apple's system Tcl/Tk:

```bash
PYTHON=/Library/Frameworks/Python.framework/Versions/3.14/bin/python3
"$PYTHON" -c 'import tkinter; print(f"Tcl {tkinter.TclVersion}, Tk {tkinter.TkVersion}")'
"$PYTHON" DeviceGlance.py
```

The version check should report 8.6 or newer for both Tcl and Tk. The packaged
macOS app bundles its own Tcl/Tk runtime and does not use the system's Tk 8.5.

```bash
python3 DeviceGlance.py
```

For a detailed text snapshot in Terminal on macOS/Linux, run
`./deviceglance-diagnostics.sh`. On macOS, you can also double-click
`DeviceGlance-Diagnostics.command`. On Windows, run
`.\deviceglance-diagnostics.ps1` in PowerShell. These read-only scripts print
the same platform-aware hardware, performance, battery, storage, display, and
network details used by the desktop app. The report may include private LAN
addresses and Wi-Fi network names; review it before sharing.

## Run tests

```bash
python3 -m unittest -v test_deviceglance
```

## Build desktop packages

PyInstaller does not cross-compile between macOS, Windows, and Linux. The
`Build DeviceGlance packages` workflow builds the macOS DMG, 64-bit Windows
`.exe`, Linux x86_64 ELF executable, and Android APK on their respective
runners. Download them from the workflow run's Artifacts section. The Linux
ELF is built on Ubuntu 22.04; it is a native executable, not an AppImage or
installer, and depends on system libraries. It supports x86_64 Linux systems
with compatible libraries, not every distribution or CPU architecture. To
build a desktop app locally, use the matching target OS:

```bash
python3 -m pip install -r requirements-build.txt
python3 build_app.py
```

On macOS, `build_app.py` creates `dist/DeviceGlance.app`. The workflow packages
it in a drag-to-Applications DMG and verifies the image.

Windows produces a standalone `DeviceGlance.exe`; Linux produces a standalone
`DeviceGlance-linux-x86_64.elf` ELF executable. After downloading the Linux
artifact, make it executable if needed with `chmod +x`. Neither is a guided
installer. macOS builds are unsigned; distribution outside the Mac may require
Apple Developer signing and notarization.

## Android and iOS

The Android project wraps the web dashboard in a local WebView and the
`Build DeviceGlance packages` workflow produces an installable, debug-signed
APK. Its native bridge supplements browser details with Android system values
the app is permitted to read. System-wide CPU load and other protected
statistics are not available. Download the APK from the workflow run's
Artifacts section.

Android and iOS restrict general-purpose terminal scripts. Their native apps
show the platform readings allowed by their operating systems. For iPhone and
iPad, the native SwiftUI/WebKit app target is in
`ios/DeviceGlance`. To build it locally, install full Xcode and XcodeGen, then
run:

```bash
sh ios/DeviceGlance/prepare-web-assets.sh
xcodegen generate --spec ios/DeviceGlance/project.yml --project ios/DeviceGlance
xcodebuild -project ios/DeviceGlance/DeviceGlance.xcodeproj -scheme DeviceGlance \
  -sdk iphonesimulator -destination 'generic/platform=iOS Simulator' \
  CODE_SIGNING_ALLOWED=NO build
```

The package workflow also compiles the iOS Simulator target. A distributable
`.ipa` can be exported by manually running the `Build signed iOS IPA` workflow
after adding these repository Actions secrets: `IOS_TEAM_ID`,
`IOS_BUNDLE_IDENTIFIER`, `IOS_DISTRIBUTION_CERTIFICATE_P12_BASE64`,
`IOS_DISTRIBUTION_CERTIFICATE_PASSWORD`, and
`IOS_PROVISIONING_PROFILE_BASE64`. The bundle ID must match the App ID in the
profile. Use an Apple Distribution certificate and matching App Store Connect
or Ad Hoc profile. Ad Hoc profiles must include the target devices; App Store
Connect exports still need to be uploaded through App Store Connect for
TestFlight or review. Keep certificates and profiles in Actions secrets, never
in the repository. This environment has Command Line Tools but not full Xcode
or an Apple signing identity, so it cannot produce or install-test a signed
IPA here. The PWA remains installable from Safari while signing is configured.

The Android WebView bridge can report model, OS version, architecture, logical
CPU count, total/used/available memory, battery state, display mode, native
pixel dimensions, OS-reported connected display count and per-display
resolutions, Wi-Fi interface and IPv4 address, gateway, DNS servers, link
speed, frequency, and signal strength. Graphics-adapter names are not exposed
by the mobile APIs used here. Android restricts some Wi-Fi identity
and process-wide details; those are not reported as if they were available.
iOS reports the values its APIs expose;
screen type, peak nits, pixel response time, system CPU load, and process-wide
statistics are not available to the iOS app. The iOS app also reports the
display count and resolutions available through UIKit; mobile operating
systems may restrict external-display and graphics-adapter details.

The website detects the browser's reported platform and opens matching
installation steps on first visit. The **Install on [device]** button uses the
browser's native install prompt when available; otherwise it shows the
platform's manual PWA steps. This website install flow supports modern browsers
on Windows, Linux/ChromeOS, Android, iOS/iPadOS, and macOS. iOS installation is
through Safari's Add to Home Screen flow; other browsers may need you to open
the site in Safari first. PWA availability varies by browser version and
configuration.

## Compatibility boundaries

The native packages are built for the targets listed above: macOS on the
macOS runner architecture, 64-bit Windows, Linux x86_64, Android, and iOS.
These builds are not universal binaries for every CPU, distribution, device,
or OS version. The browser dashboard can run on other devices with a modern
browser, but browser privacy restrictions mean it cannot provide every
system-level statistic. DeviceGlance reports unavailable when a platform
doesn't expose a value; it does not claim complete support for every device
or bypass OS privacy/security restrictions. External monitor count and
resolution update during each desktop refresh and depend on what the OS
reports.

## Legal and privacy

The desktop app and web dashboard include Terms & Conditions and a Privacy
Policy. The disclosures cover local device readings, optional Wi-Fi checks,
offline caching, report exports, and hosting connection metadata. The
DeviceGlance interface displays a copyright notice. Review the legal text
against the product's actual practices and applicable jurisdictions before
distribution.

The Wi-Fi diagnostics page shows advanced adapter, security, radio, gateway,
and DNS details. Its opt-in checks perform a single router ping, a DNS lookup,
and one TCP connection attempt to `1.1.1.1:443`; they do not change settings or
send credentials. Advanced radio details load only after you press
**Load/Refresh Wi-Fi details**; entering the page and scheduled system scans do
not trigger them. SSID, MAC, and private IP details may appear in exported
reports, so review a report before sharing it.

Display refresh and pixel dimensions are reported when the operating system
provides them. Browser refresh values are observed animation frame cadence,
not a guaranteed panel mode. Frame period is derived from refresh rate.
Peak brightness in nits and pixel response time are marked unavailable when
the device does not expose them.

The Review & feedback page opens an email draft to the inbox address entered
there. The app has no hosted feedback service, and it does not send anything
until the user reviews and sends the draft.

## Cache cleaner

The desktop app's Storage cleaner page scans recognized per-user application
cache locations and displays non-empty folders from largest to smallest. It
only clears the contents of selected listed folders, after an explicit
confirmation; it does not target Downloads, documents, or general system
folders. On Windows, the scan includes browser caches, the user Internet
cache, and packaged-app `LocalCache` locations. On macOS it scans
`~/Library/Caches`; on Linux it scans `$XDG_CACHE_HOME` or `~/.cache`.
Applications may recreate removed caches, and files in use may not be removed.
Review the listed paths before confirming.

## Optional TestFlight upload

To upload a signed build, manually run the `Build signed iOS IPA` workflow
with `app-store-connect` as the export method. Enable `Upload to TestFlight`
only when an App Store Connect API key is configured. In repository Actions
secrets, configure `APP_STORE_CONNECT_API_KEY_ID`,
`APP_STORE_CONNECT_ISSUER_ID`, and `APP_STORE_CONNECT_API_PRIVATE_KEY`
(the complete `.p8` key contents), in addition to the signing secrets above.
The API key must have permission to upload builds for the app. If upload is
disabled, the workflow only exports and stores the IPA as an artifact.
TestFlight processing and availability are managed by App Store Connect.
