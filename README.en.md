# M5 Unlock — No-Disassembly Bootloader Unlock for Kirin 960 (`hi3660`) Huawei Devices

[简体中文](README.md) · [Compatibility](docs/COMPATIBILITY.en.md) · [Architecture & Principle](docs/PRINCIPLE.en.md) · [Backup & Rollback](docs/BACKUP.en.md) · [Recovery Guide](docs/RECOVERY.en.md) · [Releases](https://github.com/leyudo/M5-unlock/releases)

Originally built for the **Huawei MediaPad M5 (8.4" / 10.8")**, this cross-platform pure-Python tool now supports **Kirin 960 (`hi3660`)** Huawei devices running stock **Android 9-based firmware (HarmonyOS 2.0 / EMUI 9.1)** — including the Huawei P10 — without opening the hardware (MITNC-1.1, source-available).

> **Safety boundary**: This is **NOT** an activation-lock or account-lock bypass. Every write requires `OEMINFO 95 == 0` (Huawei account signed out and "Find My Phone" disabled) or a triple-verified uninitialized slot (common on EU EMUI 9.1 devices that never enabled Find My Phone). Any non-zero value or HAL error is hard-rejected, and there is no code path to modify `OEMINFO 95` or bypass FRP/account locks. Use only on **your own device**. Unlocking wipes all user data.

---

## Compatibility & Verified Status

See [docs/COMPATIBILITY.en.md](docs/COMPATIBILITY.en.md) for full eligibility checks and reporting instructions.

| Device | Stock Firmware | Verified Host | Write Mode | Status |
|---|---|---|---|---|
| **MediaPad M5 8.4" LTE (`SHT-AL09`)** | CN HarmonyOS 2.0.0.230 | Linux | Default two-step (`NVE[315]` + `OEMINFO[98]`) | ✅ Verified (whitelisted) |
| **MediaPad M5 8.4" WiFi (`SHT-W09`)** | CN HarmonyOS 2.0 | Windows | Default two-step | ✅ Verified (whitelisted) |
| **MediaPad M5 10.8" LTE (`CMR-AL09`)** | EU C432 EMUI 9.1.0.343 | Windows | `NVE[315]` only (auto, [#1](https://github.com/leyudo/M5-unlock/issues/1)) | ✅ Verified (whitelisted) |
| **MediaPad M5 10.8" WiFi (`CMR-W09`)** | EU C432 EMUI 9.1.0.381 | Linux | `NVE[315]` only (auto, [XDA](https://xdaforums.com/t/4814879/)) | ✅ Verified (whitelisted) |
| **Huawei P10 (`VTR-AL00` / `HWVTR`)** | CN EMUI 9.1.0.228 / 231 | macOS | Default two-step ([#2](https://github.com/leyudo/M5-unlock/issues/2)) | ✅ Verified (whitelisted) |
| Other Kirin 960 / Android 9 models (M5 Pro `CMR-AL19`, M5 8.4" EMUI 9.1, Mate 9, EU/Global P10 / P10 Plus, Honor 9, etc.) | `hi3660` + SDK 28 | — | Read-only checks first | ⚠️ Untested (read-only by default) |
| Kirin 710 / 970 / 980, Android 10+ / EMUI 10+ / HOS 3+, security patch >= 2024-06 | — | — | — | ❌ Unsupported (blocked) |

> For untested Kirin 960 models: `preflight` runs read-only without extra flags; `backup` requires `--allow-untested`, and `apply` requires `--allow-untested-write` at your own risk.

---

## Requirements

1. Your own device on stock locked Android 9 firmware (not rooted, not modified), with all important data backed up.
2. **USB debugging** enabled and authorized (USB cable strongly recommended; install Huawei/ADB USB drivers on Windows).
3. **Huawei account signed out and "Find My Phone" disabled** (`OEMINFO 95 == 0`).
4. If **OEM unlocking** is visible in Developer options (e.g. EU/Global EMUI 9.1), enable it first — `apply` selects the `OEMINFO[98]` mode automatically (skipping `OEMINFO[98]` on overseas EMUI 9.1 / OEM-unlock-enabled devices and patching it on CN HarmonyOS 2.0 / `C00` EMUI 9.1).
5. `adb`, `fastboot`, and **Python 3.8+** (Linux / macOS / Windows — Python standard library only; no `pip install`, Bash, or WSL needed). A prebuilt device payload is bundled at `prebuilt/m5unlock.dex` (also attached to [Releases](https://github.com/leyudo/M5-unlock/releases)).

---

## Quick Start

On Windows (PowerShell / CMD), replace `python3 scripts/m5-unlock.py` with `py -3 scripts\m5-unlock.py` (set `ADB` / `FASTBOOT` environment variables if they are not in `PATH`).

```bash
# 1. Read-only adb preflight (makes no changes)
python3 scripts/m5-unlock.py preflight -s <serial>

# 2. Read and back up OEMINFO 95/98 and NVE[315] locally (uses this boot's single run)
python3 scripts/m5-unlock.py backup -s <serial>

# 3. Reboot the device (only one run is possible per boot)
adb -s <serial> reboot

# 4. Generate a random 16-char unlock code with a UTF-8-safe SHA-256 digest
python3 scripts/m5-unlock.py plan -s <serial>

# 5. Write target values and verify readback (requires typing uppercase YES)
#    - OEMINFO[98] mode is chosen automatically (NVE[315]-only on overseas EMUI 9.1,
#      two-step on CN firmware; override with --oeminfo98 skip|patch if needed)
#    - Add --accept-nve-unrecoverable if backup marked stock NVE[315] unreadable
python3 scripts/m5-unlock.py apply -s <serial>

# 6. Reboot to fastboot and run fastboot oem unlock <code> (confirm on device screen)
python3 scripts/m5-unlock.py unlock -s <serial>

# 7. After the device wipes data and boots back up, re-enable USB debugging and verify
python3 scripts/m5-unlock.py verify -s <serial>
```

> The CLI auto-detects system language (`--lang en` or `--lang zh` overrides). For Mainland China `SHT-AL09` 8.4" LTE owners looking for a modern ROM afterwards, see the companion repo **[M5-LineageOS](https://github.com/leyudo/M5-LineageOS)** (LineageOS 22.2 / Android 15).

---

## Commands

| Command | Purpose |
|---|---|
| `preflight` | Pure adb read-only check of platform, Android version, patch date, partitions, and lock state |
| `backup` | Verifies `OEMINFO 95` and saves `OEMINFO 98` (512 bytes) + `NVE[315]` locally |
| `plan` | Generates a random 16-character unlock code with a UTF-8-safe SHA-256 digest |
| `apply` | Re-checks `OEMINFO 95` and backup digest, writes `NVE[315]` (and `OEMINFO[98]` unless skipped), verifies readback |
| `unlock` | Reboots to fastboot, checks `USER LockState`, and runs `fastboot oem unlock` |
| `verify` | Confirms `ro.boot.flash.locked=0`, `ro.boot.verifiedbootstate=orange`, or fastboot `UNLOCKED` |
| `rollback98` | Restores original 512-byte `OEMINFO[98]` from backup before unlocking |
| `clean-settings` | Clears the temporary global setting and verifies it reads back as `null` |

Local state and backups live outside the repository (`~/.local/state/m5-unlock/` on Linux/macOS, `%LOCALAPPDATA%\m5-unlock\` on Windows, override with `--state-dir`) and are never committed.

---

## Safety Guards & Notes

- **Account-lock guard**: Device code re-verifies `OEMINFO 95` before any write and aborts on any non-zero value or HAL error. No `OEMINFO 95` write path exists.
- **Unrecoverable stock `NVE[315]`**: Stock `NVE[315]` is usually raw non-UTF-8 binary that cannot round-trip through the text HAL; it is recorded as `UNREADABLE` and requires `--accept-nve-unrecoverable`. Not needed after unlocking; see [docs/BACKUP.en.md](docs/BACKUP.en.md).
- **Cleanup & recovery**: Both device-side and host-side cleanup verify the temporary setting is `null` before rebooting. Read [docs/RECOVERY.en.md](docs/RECOVERY.en.md) if you ever encounter a boot hang or need rollback/stock recovery.
- **Fastboot behavior**: Confirming unlock on Huawei devices often causes an immediate USB drop and wipe reboot; on macOS, `fastboot` may print `usb_read failed` / `Status read failed` even when the unlock succeeded (the CLI handles this with a warning). If the bootloader genuinely rejects the code, **do NOT spam retries** (4–5 wrong tries trigger a 30s reboot guard).

---

## Helping Test Other Kirin 960 Devices

If you own an untested Kirin 960 (Android 9) device, please run read-only checks first and share the redacted summary via [examples/report-template.txt](examples/report-template.txt) in [Issues](https://github.com/leyudo/M5-unlock/issues) (strip serial numbers and never upload full backup directories):

```bash
python3 scripts/m5-unlock.py preflight -s <serial>
python3 scripts/m5-unlock.py backup -s <serial> --allow-untested   # optional read-only capture
```

---

## Repository Layout

```text
M5-unlock/
├── README.md / README.en.md      # Chinese & English READMEs
├── LICENSE                       # MITNC-1.1 (source-available)
├── android/M5Unlock.java         # Device-side payload (pure reflection, no SDK dependency)
├── prebuilt/m5unlock.dex         # Prebuilt device payload (ready to use)
├── scripts/
│   ├── m5-unlock.py              # Cross-platform pure-Python CLI
│   ├── gen-code.py               # UTF-8-safe unlock code searcher
│   ├── build_dex.py              # Cross-platform javac + d8 build helper
│   └── build-dex.sh              # Linux/macOS wrapper for build_dex.py
├── docs/
│   ├── COMPATIBILITY.md / .en.md # Supported/untested devices & reporting guide
│   ├── PRINCIPLE.md / .en.md     # Unlock chain & HAL architecture overview
│   ├── BACKUP.md / .en.md        # Backup files & unrecoverable data notes
│   └── RECOVERY.md / .en.md      # Cleanup, rollback & stock recovery guide
└── examples/report-template.txt  # Bilingual read-only test report template
```

To rebuild `m5unlock.dex` after modifying Java source, run `python3 scripts/build_dex.py` (requires JDK + Android SDK `d8`; set `JAVAC` / `D8` if needed).

---

## FAQ

- **Does unlocking wipe user data?** Yes — the stock `fastboot oem unlock` flow forces `wipe_data`. Back up first.
- **Can this bypass Huawei Account / FRP lock?** No. Writes are hard-blocked whenever `OEMINFO 95 != 0`, and no bypass code exists.
- **Why must I reboot between `backup` and `apply`?** The mechanism runs once per boot; `m5-unlock.py` tracks `boot_id` and enforces a reboot to keep state clean.
- **Why does `NVE[315]` backup say `UNREADABLE`?** The factory digest is raw binary, not valid UTF-8, so the text-only HAL channel cannot read it back. See [docs/BACKUP.en.md](docs/BACKUP.en.md).

---

## Credits, Disclaimer & License

- Thanks to community testers who verified `SHT-W09` (Windows), EU `CMR-AL09` ([#1](https://github.com/leyudo/M5-unlock/issues/1), Windows), EU `CMR-W09` ([XDA](https://xdaforums.com/t/4814879/), Linux), and Huawei P10 `VTR-AL00` ([#2](https://github.com/leyudo/M5-unlock/issues/2), macOS).
- **Disclaimer**: For device owners researching, backing up, and servicing their own hardware only. Contains no Huawei proprietary binaries, firmware, or keys. Use at your own risk.
- **License**: **MIT + No Capture License 1.1 (MITNC-1.1, source-available)**, SPDX `LicenseRef-MITNC-1.1`; see [LICENSE](LICENSE). MIT-style rights apply to all non-Excluded Parties; incompatible with GPL/AGPL.
