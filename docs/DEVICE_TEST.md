# Real-device test plan and results log

**Status: No physical-TV run has been recorded yet.**
A checklist is not a result. Hardware verification remains open until a row is added below by
someone who actually ran the test and saw the outcome on a physical TV.

## Safety rules for testers

- Use a TV you can reach physically, with its remote, and that you can factory-reset if needed.
- Run **Part A (default, stock launcher kept)** first on every TV. Do **Part B (`--disable-stock`)** only after Part A passed on that TV.
- Before Part B, make sure you know how to pick the Home app from the TV's own settings.
- Record what the TV *showed*, not only what CleanDeploy printed. A disagreement between the two is the most valuable finding.
- Never test Part B on someone else's TV or on a TV you cannot easily recover.

## Setup (all parts)

- [ ] TV, host computer and CleanDeploy on the same subnet; developer options, USB debugging and network debugging enabled.
- [ ] `python3 -m pytest -q` passes on the host (172+ tests) so you are testing a known build.
- [ ] Note: model, manufacturer, Android version/API (`getprop ro.build.version.sdk`), build id, and the output of
      `cmd package resolve-activity --brief -a android.intent.action.MAIN -c android.intent.category.HOME` before starting.

## Part A: default install, stock launcher kept

- [ ] A1 `cleandeploy <TV_IP> --apk <apk>`: banner, connection, "Allow USB debugging?" dialog appears; accept it.
- [ ] A2 Device summary matches the TV (model, Android version, stock launcher).
- [ ] A3 The plan says the stock launcher is **LEFT ENABLED**; only the "Proceed?" question is asked.
- [ ] A4 APK pushed (MD5 verified), `pm install -r` succeeds, launcher starts (`Status: ok`).
- [ ] A5 No `pm disable-user` happened (stock launcher still enabled in Settings → Apps).
- [ ] A6 The final message agrees with the screen:
      - If the TV shows CleanYourTV when you press **Home**, CleanDeploy must say it is the default Home.
      - If the TV still shows the stock launcher, CleanDeploy must say CleanYourTV is **NOT** the default Home and name the real owner.
- [ ] A7 All verification checks passed. Foreground check: if it fails because the TV went to a screensaver, note it.
- [ ] A8 Re-run the same command (upgrade path, `pm install -r`): still succeeds.
- [ ] A9 `cleandeploy <TV_IP> --check-adb-closed` while debugging is still ON reports the port OPEN. Turn debugging off, reboot, re-run:
      it must say the connection was refused. If it only says "did not answer", record that.

## Part B: `--disable-stock` (only after Part A passed)

- [ ] B1 `cleandeploy <TV_IP> --apk <apk> --disable-stock`: a separate "Disable the stock launcher …?" question appears, and the
      warning shows the exact `--restore-stock` command. Answer **no**: nothing must change on the TV.
- [ ] B2 Repeat answering **yes**. `~/.cleandeploy/<TV_IP>_recovery.sh` exists **before** the install starts and names the right package.
- [ ] B3 After success, pressing **Home** shows CleanYourTV; the stock launcher shows as disabled in Settings → Apps.
- [ ] B4 **Recovery command:** run `cleandeploy <TV_IP> --restore-stock <stock package>`. Stock launcher must be enabled and Home must show it again.
- [ ] B5 **Recovery script (needs adb):** repeat B2/B3, then `sh ~/.cleandeploy/<TV_IP>_recovery.sh`. Same expectation.
- [ ] B6 On a Google TV, if the setup wizard claims Home, CleanDeploy must refuse before disabling anything (exit code 3).
- [ ] B7 *(advanced, optional)* Interruption: press Ctrl+C right after the "Disabling stock launcher" line. Expect the stock launcher to be
      restored automatically and Home to show it. Record the exact outcome even if timing makes this hard to reproduce.

## Part C: refusal paths (no changes to the TV expected)

- [ ] C1 A TV below API 26 (or an emulator image) is refused with exit code 3.
- [ ] C2 A Fire TV is refused with exit code 3.
- [ ] C3 Wrong IP / ADB off: clean error with exit code 4 and a helpful hint.

## Results log (append one row per real run; do not edit past rows)

| Date | Tester | TV model / maker | Android (API) | CleanDeploy commit | Part A | Part B | Recovery B4/B5 | Notes (what the screen showed vs. what the tool said) |
|---|---|---|---|---|---|---|---|---|
| _no physical-TV runs recorded_ | | | | | | | | |
