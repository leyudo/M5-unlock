# Architecture & Unlock Principle (Kirin 960 / `hi3660`)

[简体中文](PRINCIPLE.md) · [README](../README.en.md)

This document summarizes the bootloader verification chain and HAL interaction observed on Kirin 960 (`hi3660`) Android 9-based Huawei firmware, initially reverse-engineered on `SHT-AL09` (HarmonyOS 2.0.0.230) and later verified end-to-end across `SHT-W09` (HarmonyOS 2.0), EU `CMR-AL09` (EMUI 9.1.0.343), EU `CMR-W09` (EMUI 9.1.0.381), and Huawei P10 `VTR-AL00` (EMUI 9.1.0.228/231).

---

## 1. Three Gates in `fastboot oem unlock`

Static analysis of `SHT-AL09` HOS 2.0.0.230 `FASTBOOT2.bin` shows three sequential checks:

1. **Gate 1 — FRP Pre-Check (`oeminfo_frp_stat_info`)**:
   - Reads `OEMINFO 95` (Find My Phone / account state). Any non-zero value is rejected immediately (`Necessary to disable Phone finder!`).
   - Reads `OEMINFO 98` (512-byte block) and compares the first 4 bytes against `"PRF\0"` (`50 52 46 00`).
   - If the header matches `"PRF\0"`, fastboot checks the `frp` partition (which blocks unlock unless OEM unlocking was toggled on). If it does **not** match `"PRF\0"`, the gate passes directly.
   - On EU/Global EMUI 9.1 devices where Developer options exposes **OEM unlocking**, enabling it causes fastboot to already display `FRP Unlock`; `apply` automatically skips `OEMINFO 98` on these devices (and can still resume with `--oeminfo98 patch` if `unlock` ever hits `FRP Lock`).
   - `OEMINFO 95` is read-only verified by this tool; there is no code path that writes `OEMINFO 95`.
2. **Gate 2 — Unlock Code Verification**:
   - Requires a 16-character ASCII unlock code.
   - Reads the 32-byte digest stored in `NVE[315]` (`"USRKEY"`) and compares `SHA256(input_16_chars) == NVE[315]`.
3. **Gate 3 — On-Screen Confirmation**:
   - Prompts the user directly on the device screen; confirming sets `USER LockState: UNLOCKED`, triggers `wipe_data`, and reboots.

---

## 2. Device-Side Execution & Vendor HAL (`hwfactoryinterface@1.1`)

On stock Android 9 Kirin 960 firmware (security patch `< 2024-06-01`), the device-side helper `android/M5Unlock.java` (compiled to `prebuilt/m5unlock.dex`) runs in the `system_app` domain once per boot and interacts with Huawei's factory HAL and JNI wrappers:

- **Direct HIDL service connection**: `HwBinder.getService("vendor.huawei.hardware.hwfactoryinterface@1.1::IHwFactoryInterface", "hwfactoryinterface_hal")`.
- **Key transaction codes**:
  - `0x38`: `oeminfo_Read(idx, len)`
  - `0x39`: `oeminfo_write(idx, len, data)` (not used by this tool; JNI byte-array path is preferred)
  - `0x3b`: `oeminfo_getinfo(idx)` (used to distinguish truly uninitialized `OEMINFO 95` empty slots on EU EMUI 9.1)
  - `0x3c`: `nv_common_write(315, "USRKEY", 32, data)`
  - `0x3d`: `nv_common_read(315, "USRKEY", 32)` (response contains two `int32` fields `status` and `ret` before `hidl_string data`)
- **Binary-safe OEMINFO access**: Reads and writes for `OEMINFO 95` / `98` prefer `com.huawei.android.os.HwOemInfoCustEx` JNI byte-array methods (`getByteArrayFromOeminfo` / `writeByteArrayToOeminfo`), avoiding NUL truncation and firmware-specific `0x38` reply header differences.

---

## 3. Why a "UTF-8-Safe" Unlock Code Is Required

`nv_common_write` transmits `data` as a `hidl_string`, which Java serializes as UTF-8. Arbitrary 32-byte SHA-256 digests usually contain invalid UTF-8 byte sequences (or `0x00` / 4-byte `0xF0+` sequences) that get corrupted during round-trip conversion.

`scripts/gen-code.py` therefore searches random 16-character unlock codes until `SHA256(code)` satisfies strict UTF-8 validity (no `0x00`, only valid 1-, 2-, and 3-byte UTF-8 sequences excluding overlong forms and surrogates). The probability is roughly `2.8e-7` (~3.6M hashes on average, typically 20–80 seconds on 8 CPU cores), ensuring the 32-byte digest written to `NVE[315]` reads back byte-for-byte identical.

---

## 4. Minimal Write Set & Safety Invariants

Every write entry point enforces `requireOeminfo95Zero()` first (allowing only all-zero `00000000` or a triple-verified `UNINITIALIZED` slot):

1. Write `NVE[315] = SHA256(code)` (32 bytes, UTF-8 safe) and verify byte-exact readback.
2. In `patch` mode (auto-selected on CN HarmonyOS 2.0 / `C00` EMUI 9.1, or forced via `--oeminfo98 patch`), patch only the first 4 bytes of `OEMINFO[98]` to `"FRP\0"` (preserving the remaining 508 bytes verbatim) and verify readback. In `skip` mode (auto-selected on overseas EMUI 9.1 / OEM-unlock-enabled devices), `OEMINFO[98]` is read-only hash-verified and left untouched.
3. Run standard `fastboot oem unlock <code>` and confirm on the device screen.

---

## 5. Verification Status

- **End-to-end verified (default whitelist)**:
  - `SHT-AL09` (M5 8.4" LTE, CN HarmonyOS 2.0.0.230, Linux)
  - `SHT-W09` (M5 8.4" WiFi, CN HarmonyOS 2.0, Windows)
  - `CMR-AL09` (M5 10.8" LTE, EU C432 EMUI 9.1.0.343, Windows + `--skip-oeminfo98` + `UNINITIALIZED` `OEMINFO 95`)
  - `CMR-W09` (M5 10.8" WiFi, EU C432 EMUI 9.1.0.381, Linux + `--skip-oeminfo98` + `UNINITIALIZED` `OEMINFO 95`)
  - `VTR-AL00` (Huawei P10 CN, EMUI 9.1.0.228/231, macOS, default two-step write)
- **Remaining untested boundary**: Other Kirin 960 Android 9 devices (e.g. M5 Pro `CMR-AL19`, Mate 9, EU/Global P10 / P10 Plus, Honor 9, Honor 8 Pro) are gated behind `--allow-untested` / `--allow-untested-write` until community read-only checks and end-to-end runs confirm their HAL and partition layouts.
