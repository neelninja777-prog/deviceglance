# DeviceGlance desktop app

DeviceGlance is a local desktop system monitor built on the existing
cross-platform collectors in `Debug.py`. It refreshes CPU, RAM, storage,
Wi-Fi IPv4, battery, uptime, process count, hardware, and OS information
without sending readings anywhere.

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

For iPhone and iPad, the native SwiftUI/WebKit app target is in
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
pixel dimensions, Wi-Fi interface and IPv4 address, gateway, DNS servers, link
speed, frequency, and signal strength. Android restricts some Wi-Fi identity
and process-wide details; those are not reported as if they were available.
iOS reports the values its APIs expose;
screen type, peak nits, pixel response time, system CPU load, and process-wide
statistics are not available to the iOS app.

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
send credentials. The desktop app loads slower macOS radio details only when
that page is opened, keeping routine refreshes responsive. SSID, MAC, and
private IP details may appear in exported reports, so review a report before
sharing it.

Display refresh and pixel dimensions are reported when the operating system
provides them. Browser refresh values are observed animation frame cadence,
not a guaranteed panel mode. Frame period is derived from refresh rate.
Peak brightness in nits and pixel response time are marked unavailable when
the device does not expose them.

The Review & feedback page opens an email draft to the inbox address entered
there. The app has no hosted feedback service, and it does not send anything
until the user reviews and sends the draft.
