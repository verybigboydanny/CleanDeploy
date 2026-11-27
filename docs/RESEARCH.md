# CleanYourTV: Research Notes

Status: Pinned to upstream commit `7b7666ad05a3a62ba25768c51fbf06e9c4e67da5`.
Rule for this file: every fact names its source. Anything not read first-hand is under "UNVERIFIED".
Nothing here may be "improved" from memory. If upstream changes, re-read the source and update this file.

## 1. What CleanYourTV is

- Canonical project: https://github.com/Gathin23/cleanyourtv (MIT licence). Official site: https://cleanyour.tv
- Pinned commit SHA: `7b7666ad05a3a62ba25768c51fbf06e9c4e67da5`
- Upstream README states the official links are cleanyour.tv and the GitHub repo only, and that other
  domains using the name (it names cleanyourtv.com) are not run by the project (upstream issue #1004).
  CleanDeploy must never download or point users at any other domain. A paid "kit" at cleanyourtv.org
  appeared in search results; it is NOT the official project and is out of scope.
- It is an Android TV / Google TV tool with two halves: (a) debloat via `pm disable-user`, (b) a native
  launcher, package `com.gathin.tvhome`, written in Java with AndroidX RecyclerView.
- CleanDeploy scope = half (b) only: install the launcher. Debloat (`tools/disable.sh`) is out of scope.
- Other repos using the name are different projects, not supported: `matheus-caldeira/cleanyourtv-ui`
  (package `io.cleanyourtv.ui`, ships a release APK), `udhaykumarbala/cleanyourtv-app` (Android phone app),
  `lasharor/cleanyourtv-WebOS` (needs a rooted LG). Requirement says CleanYourTV is the only launcher, so
  the target is `Gathin23/cleanyourtv`.

## 2. There is no prebuilt APK (critical)

Sources: upstream README.it.md FAQ ("C'è un APK già pronto?"), upstream releases page, cleanyour.tv FAQ.
The launcher must be BUILT FROM SOURCE by `launcher/build-and-install.sh`, or built via Docker, or supplied
via `--apk`. Releases contain no binaries.
Consequence: CleanDeploy supports `--apk PATH` for environments without JDK/Android SDK, or builds using
upstream's Gradle project when the toolchain is present.

## 3. Exact existing procedure (macOS/Linux)

Source: README.it.md "Fai da te" + launcher/build-and-install.sh (312 lines at the pinned commit, NOT 178; saved verbatim as docs/reference/upstream-build-and-install.sh.7b7666a.txt. The step list below is a SUMMARY; the reference file is authoritative. Branches omitted from the summary: min-SDK precheck, install-failure handling, reading the set-home-activity result, chooser keep-handover logic, restore hints).

TV side (user, manual): Settings -> Device Preferences -> About -> press OK on "Build" 7 times -> Developer
options -> enable USB debugging, and Network/ADB debugging if shown. Accept "Allow USB debugging?" prompt.

Computer side prerequisites:
- Python 3 venv with `adb_shell` (verified on Python 3.14).
- JDK 17, Android SDK Platform 34, Build Tools 34.0.0 (if building from source).
- Network access for Gradle to fetch dependencies (when building from source).

The script, in order (verbatim from the pinned upstream script):
1. Require `TV_HOST`. Resolve JAVA_HOME and ANDROID_HOME. Write `launcher/local.properties` (`sdk.dir=...`).
2. `./gradlew assembleRelease -q --console=plain` -> `app/build/outputs/apk/release/app-release.apk`
   (or `SKIP_BUILD=1` if APK is already built).
3. Determine the stock launcher: ask the TV
   `cmd package resolve-activity --brief -a android.intent.action.MAIN -c android.intent.category.HOME`
   (last line, text before `/`). Accepted only if in KNOWN_STOCK_LAUNCHERS:
   `com.google.android.tvlauncher`, `com.google.android.apps.tv.launcherx`,
   `com.google.android.leanbacklauncher`, `com.mitv.tvhome`, `com.droidlogic.mboxlauncher`.
   - If result is `com.gathin.tvhome`: nothing is disabled (already ours).
   - If result is `android` (chooser): `cmd package query-activities --brief -a android.intent.action.MAIN -c android.intent.category.HOME`;
     proceed only if exactly one known stock launcher is among the claimants, else abort.
   - Anything else (e.g. `com.google.android.tungsten.setupwraith`, another launcher): abort with guidance.
   - Override: env `STOCK_LAUNCHER=<pkg>` or `none`.
4. Push APK: `tools/b64push.py <apk> /data/local/tmp/tvhome.apk` (base64 chunks via shell, verified with MD5).
5. Run installation batch on TV:
   - `pm install -r /data/local/tmp/tvhome.apk; rm -f /data/local/tmp/tvhome.apk`
   - Refresh accessibility and force stop previous instance:
     `s=$(settings get secure enabled_accessibility_services); a=$(settings get secure accessibility_enabled); am force-stop com.gathin.tvhome; ...`
   - Start launcher before disabling stock:
     `am start -W -a android.intent.action.MAIN -c android.intent.category.HOME -n com.gathin.tvhome/.MainActivity`
     Verify `Status: ok` and no `Error`.
   - Batch grant, compile, and disable stock:
     `pm grant com.gathin.tvhome android.permission.ACCESS_FINE_LOCATION 2>/dev/null; echo location-granted`
     `cmd package compile -m speed -f com.gathin.tvhome`
     `pm disable-user --user 0 <STOCK_LAUNCHER>` (or echo left alone)
   - Set home activity:
     `cmd package set-home-activity --user 0 com.gathin.tvhome/.MainActivity`
6. Verify Home: `cmd package resolve-activity --brief -c android.intent.category.HOME -a android.intent.action.MAIN | tail -n 1`
   must start with `com.gathin.tvhome/`. If not: rollback (`pm enable --user 0 <STOCK>`).
7. Optional accessibility services (env flags / CLI options):
   - `INPUT_KEY_SERVICE=1` -> `com.gathin.tvhome/.InputKeyService`
   - `HOME_KEY_SERVICE=1` -> `com.gathin.tvhome/.HomeKeyService`
   - `RESTORE_KEY_SERVICES=1` -> grants `android.permission.WRITE_SECURE_SETTINGS`
8. Print completion advice: "Installed. Press Home on the remote to see it."

## 4. Connection layer (upstream)

Source: tools/tv.py and tools/b64push.py.
- Pure-Python ADB over TCP using `adb_shell` (`AdbDeviceTcp`, `PythonRSASigner`, `keygen`).
- Host from `TV_HOST`, port from `TV_PORT` (default 5555). Connect/auth timeout 120 s, shell read timeout 120 s.
- Key: reuses `~/.android/adbkey` if present, else generates key with 0600 permissions.
- Large file push: base64 chunks (32 KB limit per command) and MD5 verification.

## 5. Compatibility (verified)

- Supported: Android TV / Google TV with Android 8.0 (API 26) or newer. Verified `minSdk 26` in `launcher/app/build.gradle`.
- Incompatible: Samsung Tizen, LG webOS, Roku, Vizio SmartCast, Hisense VIDAA, Amazon Fire TV.
- Quirks: CVTE boards (`com.cvte.*`), `setupwraith` blocking Home.

## 6. Post-install security guidance

ADB over TCP on port 5555 is unencrypted. User should disable USB debugging and Network debugging after installation and reboot TV.

## 7. Resolution of Research Gaps (R-1..R-6)

- [x] **R-1 Pin exact commit:** Pinned to `7b7666ad05a3a62ba25768c51fbf06e9c4e67da5`. Note: `com.droidlogic.mboxlauncher` was added to `KNOWN_STOCK_LAUNCHERS`.
- [x] **R-2 Upstream documentation read:** English README and troubleshooting notes reviewed.
- [x] **R-3 Upstream tools analyzed:** `tools/requirements.txt`, `tools/b64push.py`, `tools/tv.py` read in full. `adb_shell` and `pytest` confirmed working on Python 3.14.
- [x] **R-4 Build requirements confirmed:** Gradle wrapper requires JDK 17 and Android SDK 34 for compilation.
- [x] **R-5 SKIP_BUILD confirmed:** Confirmed `SKIP_BUILD=1` exists in upstream `build-and-install.sh`. CleanDeploy supports `--apk`.
- [ ] **R-6 Hardware testing: OPEN.** A written checklist exists in `docs/DEVICE_TEST.md`; no run on a real physical TV has been recorded yet.
