# Compatibility & Verified Status

[简体中文](COMPATIBILITY.md) · [README](../README.en.md)

## Overview

| Device / Firmware | Platform | Status | Notes |
|---|---|---|---|
| **SHT-AL09 (M5 8.4" LTE)** + CN HarmonyOS 2.0.0.230 | `hi3660` | ✅ Verified (2026-10-26) | Author's original Linux end-to-end verification; minimal two-step write (`NVE[315]` + `OEMINFO[98]`) and rebuilt codebase later confirmed on `SHT-W09` |
| **SHT-W09 (M5 8.4" WiFi)** + CN HarmonyOS 2.0 | `hi3660` | ✅ Community-verified (2026-12) | Fresh locked unit unlocked on the first try using Windows pure-Python CLI + `prebuilt/m5unlock.dex`; whitelisted by default |
| **CMR-AL09 (M5 10.8" LTE)** + EU C432 EMUI 9.1.0.343 | `hi3660` | ✅ Community-verified (2026-12, [#1](https://github.com/leyudo/M5-unlock/issues/1)) | OEM unlocking enabled in Developer options -> fastboot showed `FRP Unlock`; unlocked on Windows with `--skip-oeminfo98` (`OEMINFO[98]` untouched, `NVE[315]` only); whitelisted by default |
| **CMR-W09 (M5 10.8" WiFi)** + EU C432 EMUI 9.1.0.381 | `hi3660` | ✅ Community-verified (2026-12, [XDA](https://xdaforums.com/t/4814879/)) | `HWCMR09` / `C432` stock firmware, verified uninitialized `OEMINFO 95` slot, fastboot showed `FRP Unlock`; unlocked on Linux with `--skip-oeminfo98` (`NVE[315]` only); whitelisted by default |
| **VTR-AL00 (Huawei P10 CN)** + EMUI 9.1.0.228 / 231 | `hi3660` | ✅ Community-verified (2026-12, [#2](https://github.com/leyudo/M5-unlock/issues/2)) | `HWVTR` / `C00` stock firmware, `OEMINFO 95` all zero, unlocked on **macOS** via default two-step write (`NVE[315]` + `OEMINFO[98]`); whitelisted by default |
| Other M5 variants (M5 Pro `CMR-AL19`, `SHT-*` on EMUI 9.1) | `hi3660` | ⚠️ Untested | Same Kirin 960 / Android 9 architecture; run read-only `preflight` / `backup --allow-untested` first |
| Mate 9 / other P10 variants (`VTR-L09`/`L29`, `VKY`) / Honor 9 / Honor 8 Pro (V9) | `hi3660` | ⚠️ Untested | Partition names, OEMINFO layout, or fastboot behavior may differ; run read-only checks first |
| Kirin 710 (e.g. Honor 8X) / Kirin 970 / 980 | non-`hi3660` | ❌ Unsupported | Blocked automatically (`ro.board.platform != hi3660`) |
| EMUI 10+ / HarmonyOS 3+ / Android 10+ | SDK > 28 | ❌ Unsupported | Blocked automatically (`ro.build.version.sdk <= 28` required) |
| Security patch >= 2024-06 | — | ❌ Unsupported | Blocked automatically (`ro.build.version.security_patch < 2024-06-01` required) |
| Already rooted / custom ROM (e.g. LineageOS) | — | ❌ Not applicable | Targets stock locked Huawei firmware with vendor `hwfactoryinterface` HAL |

## Automatic Eligibility Checks

`python3 scripts/m5-unlock.py preflight` runs pure read-only `adb` checks (no device modification):

1. **Model & firmware whitelist** (`ro.product.device`, `ro.product.model`, `ro.build.display.id`, `ro.build.version.emui`, `hw_sc.build.platform.version`): allows stock M5 8.4" (`HWSHT` + `SHT-AL09` / `SHT-W09` on HarmonyOS 2.0), M5 10.8" (`HWCMR09` + `CMR-AL09` / `CMR-W09` on EMUI 9.1), and Huawei P10 (`HWVTR` + `VTR-AL00` on EMUI 9.1) by default. Other devices output `UNTESTED_MODEL=1` and require `--allow-untested` (`backup`) / `--allow-untested-write` (`apply`).
2. **SoC check**: `ro.board.platform == hi3660` (Kirin 960 only).
3. **Android / SDK check**: `ro.build.version.sdk <= 28` and Android release <= 9.
4. **Security patch check**: `ro.build.version.security_patch < 2024-06-01`.
5. **Lock state check**: exits cleanly if `ro.boot.flash.locked == 0` or `ro.boot.verifiedbootstate == orange`.
6. **Partition layout check** (`/dev/block/by-name/`): expects `kernel`, `recovery_ramdisk`, `recovery_vendor`, `recovery_vbmeta`, `vbmeta`, `oeminfo`, `nvme`, `frp`, `misc`; warns if `boot`, `recovery`, or `super` appear.

The `backup` step additionally enforces:

- `OEMINFO 95` must be all zero, or a triple-verified never-written empty slot (`UNINITIALIZED`, typical on EU EMUI 9.1 units that never enabled Find My Phone). Any non-zero value or HAL error aborts immediately.
- `OEMINFO 98` must read back a full 512-byte block.
- `NVE[315]` attempts a 32-byte read; if non-UTF-8 binary, it is explicitly logged as `UNREADABLE`.

## Helping Test Other Kirin 960 Models

Please run **read-only** checks first — do not jump straight to `apply`:

```bash
# 1. Pure adb read-only check
python3 scripts/m5-unlock.py preflight -s <serial>

# 2. Optional read-only HAL capture (read RECOVERY.en.md first)
python3 scripts/m5-unlock.py backup -s <serial> --allow-untested
```

On Windows, use `py -3 scripts\m5-unlock.py ...`. Before posting an issue, remove `adb_serial=` / `hw_serial=` and **never** upload full backup directories. Use [../examples/report-template.txt](../examples/report-template.txt) when reporting.
