> On Windows, replace `python3 scripts/m5-unlock.py` with `py -3 scripts\m5-unlock.py` (`adb` commands are unchanged).

# Recovery & Troubleshooting Guide

[简体中文](RECOVERY.md) · [README](../README.en.md)

The unlock writes touch only `NVE[315]` and (when patching `OEMINFO[98]` on CN/FRP-locked firmware) `OEMINFO[98]`. However, if the temporary global setting used during the run is not cleaned before rebooting, the device can hang at the boot animation. Both device-side and host-side code clean and verify it automatically; use this guide if you ever need manual recovery.

> Quick triage:
> - **Boot animation hang**: Usually leftover global setting; check whether `adb devices` still responds.
> - **Want to revert `OEMINFO[98]` before unlocking**: Run `python3 scripts/m5-unlock.py rollback98 -s <serial>`.
> - **`NVE[315]` written**: Does not prevent normal booting; see [BACKUP.en.md](BACKUP.en.md).
> - **Broken boot chain / DLOAD mode (`12d1:107e`)**: See Section 5 below.

---

## 1. Device Boots or ADB Is Accessible: Clear Leftover Setting

```bash
# Recommended
python3 scripts/m5-unlock.py clean-settings -s <serial>

# Or manually
adb -s <serial> shell settings delete global hidden_api_blacklist_exemptions
adb -s <serial> shell settings get global hidden_api_blacklist_exemptions
# Must print "null" or empty before rebooting
```

If the device is still running Android and `settings get` is not `null`, **do not reboot** until it reads back `null`.

---

## 2. Stuck on Boot Animation, ADB Still Responds

Some builds start `adbd` during the boot animation:

```bash
adb devices
adb -s <serial> shell settings delete global hidden_api_blacklist_exemptions
adb -s <serial> shell settings get global hidden_api_blacklist_exemptions   # must be null
adb -s <serial> reboot
```

If `adb` shows offline, unauthorized, or no device, move to Section 3.

---

## 3. Stuck on Boot Animation Without ADB: Recovery Cleanup

On Android 9, global settings live in `/data/system/users/0/settings_global.xml`. If you have a recovery capable of decrypting and mounting `/data`, back up the file, remove the `<setting ... name="hidden_api_blacklist_exemptions" ... />` entry while keeping `0660` (`system:system`) ownership, and reboot.

If `/data` cannot be decrypted in recovery, do **not** wipe random XML files — use stock firmware SD card recovery (Section 5).

---

## 4. Reverting `OEMINFO[98]` Before Unlocking

If `apply` succeeded and you decide not to unlock:

```bash
python3 scripts/m5-unlock.py rollback98 -s <serial>
```

- Reboot once first (only one run is possible per boot).
- Restores the full 512-byte backup to `OEMINFO[98]` and verifies SHA-256 readback.
- Not needed once the device is already unlocked.

---

## 5. Unbootable System / DLOAD Mode / Stock Recovery

### 5.1 Identifying DLOAD Mode

USB enumerates as `12d1:107e` (exposing a ~2.8 MB virtual HiSuite storage interface). This fallback mode accepts official signed firmware only.

### 5.2 Official SD Card Force-Flash (`dload/UPDATE.APP`)

1. Format a microSD card as FAT32 and place the matching official service firmware's `dload/UPDATE.APP` at the root of the SD card.
2. Fully power off the device, insert the card, and hold the 3-button combo (**Vol+ + Vol- + Power**) until upgrade starts.
3. This wipes user data and restores stock partitions.

### 5.3 Flashing Stock Images via Fastboot (Once Unlocked)

Kirin 960 EMUI 9 / HarmonyOS 2 devices use Huawei's partition naming (no `boot`, `recovery`, or `super` partitions):

```bash
fastboot flash kernel            kernel.img
fastboot flash recovery_ramdisk  recovery_ramdisk.img
fastboot flash recovery_vendor   recovery_vendor.img
fastboot flash recovery_vbmeta   recovery_vbmeta.img
fastboot flash vbmeta            vbmeta.img
```

- `fastboot erase` is typically rejected (`Command not allowed`); overwrite with `fastboot flash`.
- Never replace only half the boot chain (e.g. flashing a custom `boot.img` to `kernel` without matching recovery images).

---

## 6. Fastboot Unlock Notes & Retry Protection

- **USB disconnect right after confirming on screen**: On Huawei devices (especially on macOS), confirming unlock on the device screen often drops USB immediately to start wiping and rebooting, causing `fastboot` to print `usb_read failed` / `Status read failed`. Wait for the device to finish wiping and booting, then check with `verify`.
- **Genuine password rejection (`check password failed!`)**: **Do NOT spam retries** — 4–5 consecutive wrong tries trigger a 30-second forced reboot guard. Double-check `apply` output (`RESULT=OK`) and `code.txt`.
- **`Necessary to disable Phone finder!`**: `OEMINFO 95` is non-zero; sign out of Huawei Account, disable Find My Phone, and run a fresh `backup`.

---

## 7. What to Include When Opening an Issue

- Redacted `preflight` output (remove serial numbers)
- `apply` summary lines (`RESULT=`, `NVE315_*`, `OEMINFO98_*` — never upload full backup folders)
- Current device state (boots / recovery / fastboot / USB ID) and exact step where the error occurred
