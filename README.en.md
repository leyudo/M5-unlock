# M5 Unlock — Bootloader unlock for Huawei MediaPad M5 (Kirin 960)

A no-disassembly Bootloader unlock research tool for **HUAWEI MediaPad M5 (8.4" `SHT-AL09` / `SHT-W09`, 10.8" `CMR-AL09`) and Huawei P10 (`VTR-AL00`, Kirin 960 / `hi3660`)** on Android 9-based firmware. It uses CVE-2024-31317 to run a controlled payload in the `system_app` domain, writes NVE[315] (and optionally OEMINFO[98]) through the vendor `hwfactoryinterface` HAL, and then uses the stock `fastboot oem unlock` flow.

[![License: MITNC-1.1](https://img.shields.io/badge/License-MITNC--1.1-red.svg)](https://github.com/the-shop/mitnc/blob/v1.1/LICENSE) · [简体中文 README](README.md)

> **This is NOT an activation-lock or account-lock bypass.** Every write requires `OEMINFO 95 == 0` (Huawei account signed out and "Find My Phone" disabled) or a triple-verified uninitialized slot (typical on EU EMUI 9.1 devices that never enabled Find My Phone). Any non-zero value or HAL/read error is hard-rejected, and there is no code path that writes OEMINFO 95 or bypasses FRP/account locks. Use only on a device you own. Unlocking wipes all user data.

## Status

- **End-to-end tested (author, 2026-10-26)**: SHT-AL09 (M5 8.4" LTE), HarmonyOS 2.0.0.230 (C00E140R1P105) stock firmware. Result: `USER LockState: UNLOCKED`, `ro.boot.verifiedbootstate=orange`, `ro.boot.flash.locked=0`.
- **End-to-end community-verified (2026-12)**: SHT-W09 (M5 8.4" WiFi) on stock HarmonyOS 2.0 unlocked on the first try using this repository's clean-room `prebuilt/m5unlock.dex` and pure-Python `scripts/m5-unlock.py` on Windows — validating both the rebuilt codebase and the minimal two-step write (`NVE[315]` + `OEMINFO[98]`) on a fresh locked device.
- **End-to-end community-verified (2026-12)**: CMR-AL09 (M5 10.8" LTE, EU `C432` EMUI `9.1.0.343`) unlocked on the first try on Windows using `--skip-oeminfo98` (with OEM unlocking enabled in Developer options so fastboot already showed `FRP Unlock`, leaving `OEMINFO[98]` completely untouched and writing only `NVE[315]`; see [#1](https://github.com/leyudo/M5-unlock/issues/1)).
- **End-to-end community-verified (2026-12)**: Huawei P10 `VTR-AL00` (`HWVTR`, Mainland China `C00` EMUI `9.1.0.228/231`) unlocked on the first try on **macOS** using the default two-step write (`NVE[315]` + `OEMINFO[98]`; see [#2](https://github.com/leyudo/M5-unlock/issues/2)) — confirming full Linux / Windows / macOS host support.
- **Scope**: M5 8.4" (`SHT-AL09` / `SHT-W09` on stock HarmonyOS 2.0), M5 10.8" (`CMR-AL09` on stock EMUI 9.1), and Huawei P10 (`VTR-AL00` on stock EMUI 9.1) are confirmed working and allowed by default in `scripts/m5-unlock.py`. Other Kirin 960 devices/versions (`CMR-W09` / `SHT-*` EMUI 9.1 / Mate 9 / other P10 variants / Honor 9) remain **untested** (requiring `--allow-untested` / `--allow-untested-write`) — please run the read-only preflight/backup first and report.
- **Unsupported**: Kirin 710/970/980, EMUI 10+, HarmonyOS 3+, Android 10+ (SDK > 28), security patch >= 2024-06.

## Requirements

- Your own device on stock Android 9 firmware (`SHT-AL09` / `SHT-W09` HarmonyOS 2.0 and `CMR-AL09` / `VTR-AL00` EMUI 9.1 tested; other models/versions require `--allow-untested-write`), not rooted, not modified.
- USB debugging enabled and authorized. If **OEM unlocking** is available in Developer options (e.g. EU EMUI 9.1), enable it first — once fastboot shows `FRP Unlock`, you can pass `--skip-oeminfo98` to `apply` so `OEMINFO[98]` is never modified.
- Huawei account signed out and "Find My Phone" disabled (`OEMINFO 95 == 0`).
- `adb`, `fastboot`, **Python 3.8+** (Windows/Linux/macOS; no Bash, WSL or Git Bash needed). A prebuilt device payload is included at `prebuilt/m5unlock.dex` (or download it from [Releases](https://github.com/leyudo/M5-unlock/releases) and verify its SHA-256). To rebuild after editing the Java source, run `python scripts/build_dex.py` (`javac` + Android SDK `d8`; set `JAVAC` / `D8` if needed).
- A USB cable is strongly recommended. On Windows, install a Huawei HiSuite / universal ADB USB driver.

## Quick start

The main control script is a single pure-Python file `scripts/m5-unlock.py` (Windows / Linux / macOS; calls `adb` / `fastboot` directly). The device dex is bundled, so no build step is needed.

```bash
# 1. Read-only adb preflight (no injection, no changes)
python3 scripts/m5-unlock.py preflight -s <serial>

# 2. Inject once to read and back up OEMINFO 95/98 and NVE[315] to the computer
python3 scripts/m5-unlock.py backup -s <serial>

# 3. Reboot: only one injection per boot is possible
adb -s <serial> reboot

# 4. Generate a 16-character code whose SHA-256 is UTF-8 safe
python3 scripts/m5-unlock.py plan -s <serial>

# 5. Write NVE[315] and OEMINFO[98] (requires typing YES)
#    Add --accept-nve-unrecoverable if backup marked stock NVE[315] unreadable
#    Add --skip-oeminfo98 if fastboot already shows FRP Unlock (e.g. EU EMUI 9.1)
python3 scripts/m5-unlock.py apply -s <serial>

# 6. Reboot to bootloader and run fastboot oem unlock <code> (confirm on screen)
python3 scripts/m5-unlock.py unlock -s <serial>

# 7. After first boot, verify
python3 scripts/m5-unlock.py verify -s <serial>
```

### Windows (PowerShell / CMD)

No Git Bash or WSL required:

1. Install [Android platform-tools](https://developer.android.com/tools/releases/platform-tools), add the folder to `PATH` (verify `adb version` and `fastboot --version`), and install the Huawei / ADB USB driver.
2. Install Python 3 (check "Add python.exe to PATH"); verify `py -3 --version` or `python --version`.
3. Run the same commands with `py -3 scripts\m5-unlock.py ...`:

```powershell
py -3 scripts\m5-unlock.py preflight -s <serial>
py -3 scripts\m5-unlock.py backup -s <serial>
adb -s <serial> reboot
py -3 scripts\m5-unlock.py plan -s <serial>
py -3 scripts\m5-unlock.py apply -s <serial>
py -3 scripts\m5-unlock.py unlock -s <serial>
py -3 scripts\m5-unlock.py verify -s <serial>
```

Notes: only the Python standard library is used (no `pip install`); local state/backups live in `%LOCALAPPDATA%\m5-unlock\` (`--state-dir` overrides). The device trigger script is written with LF endings and pushed as a file, and `adb`/`fastboot` are invoked with argument lists (never through `cmd.exe`). If the tools are not in `PATH`, set `$env:ADB="C:\path\to\adb.exe"` and `$env:FASTBOOT="C:\path\to\fastboot.exe"`.

State and backups live outside the repository: `~/.local/state/m5-unlock/` on Linux/macOS, `%LOCALAPPDATA%\m5-unlock\` on Windows (mode 700/600) and are never committed.

## Safety guards

- Hard guard on `OEMINFO 95` before any write (must be all zero, or a triple-verified uninitialized slot when backed up as `UNINITIALIZED`); any non-zero value or HAL error is rejected, and no OEMINFO 95 write path exists.
- Mandatory backup; `apply` re-reads OEMINFO 98 and compares it with the backed-up SHA-256 before writing.
- NVE[315] backup: the stock value is usually non-UTF-8 binary and cannot be read back or restored through the HAL `hidl_string` path. It is recorded as `UNREADABLE`; `apply` refuses to continue unless `--accept-nve-unrecoverable` is given.
- The injected setting `hidden_api_blacklist_exemptions` is deleted both inside the device-side command and by the host, then verified to read back as `null`; cleanup failure aborts with a loud warning.
- One injection per boot is enforced with `boot_id`.
- Non-hi3660, SDK > 28, EMUI 10+/HarmonyOS 3+ signatures, patch >= 2024-06, missing M5-style partitions, and untested models are rejected by default.

## Recovery

If the device gets stuck on the boot animation after an injection, the leftover `hidden_api_blacklist_exemptions` value must be removed. See [docs/RECOVERY.md](docs/RECOVERY.md). NVE[315] cannot be restored from backup (see [docs/BACKUP.md](docs/BACKUP.md)); OEMINFO[98] can be restored with `rollback98`.

## Docs

- [docs/PRINCIPLE.md](docs/PRINCIPLE.md) — unlock chain, HAL transaction codes, UTF-8-safe code search
- [docs/COMPATIBILITY.md](docs/COMPATIBILITY.md) — supported/untested devices and how to report
- [docs/RECOVERY.md](docs/RECOVERY.md) — stuck boot animation, recovery, DLOAD
- [docs/BACKUP.md](docs/BACKUP.md) — backup format and what is not recoverable
- [M5-LineageOS](https://github.com/leyudo/M5-LineageOS) — companion unofficial LineageOS 22.2 (Android 15 QPR2) source & build manifest for CN `SHT-AL09` 8.4" LTE (separate repo)

## Disclaimer

For device owners researching and servicing their own hardware only. No Huawei proprietary binaries, firmware, or keys are included. Use at your own risk. Huawei and HarmonyOS are trademarks of their respective owners.

## License

This project is licensed under the **MIT + No Capture License 1.1 (MITNC-1.1)**, SPDX identifier `LicenseRef-MITNC-1.1`; see [LICENSE](LICENSE).

- It is a **source-available** license, not an OSI-approved open-source license (GitHub may report it as `Other`).
- The MIT-style grant (use, copy, modify, merge, publish, distribute, sublicense, sell) applies to everyone except an "Excluded Party" defined by the conduct criteria in Section 2.
- Incompatible with GPL/AGPL copyleft. License text from [the-shop/mitnc](https://github.com/the-shop/mitnc); the copyright line was replaced with the project maintainer's notice.
