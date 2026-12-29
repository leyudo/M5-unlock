> On Windows, replace `python3 scripts/m5-unlock.py` with `py -3 scripts\m5-unlock.py`.

# Backup Format & Unrecoverable Data

[简体中文](BACKUP.md) · [README](../README.en.md)

`python3 scripts/m5-unlock.py backup` saves a local backup on your computer outside the git repository:

```text
Linux/macOS: ~/.local/state/m5-unlock/<serial>/backup-<UTC-timestamp>/
Windows:     %LOCALAPPDATA%\m5-unlock\<serial>\backup-<UTC-timestamp>\
```

Directory permissions are set to `700` and files to `600`. **Do not commit or share your backup directory** — it contains device-specific OEMINFO/NVE data and identifiers.

## Backup Files

| File | Contents | Restorable? |
|---|---|---|
| `oeminfo95.hex` | 4-byte `OEMINFO 95` Find My Phone status (`00000000` or `UNINITIALIZED`) | Read-only check, never written |
| `oeminfo98.bin` | Full 512-byte original `OEMINFO 98` block (typically `PRF\0` + 508 zero bytes) | ✅ Yes (`rollback98`) |
| `oeminfo98.hex` | Hex representation of `oeminfo98.bin` | — |
| `nve315.hex` | Original 32-byte `NVE[315]` value (present only if valid UTF-8) | ⚠️ Only if stock value was valid UTF-8 |
| `nve315.unreadable` | Diagnostic note when stock `NVE[315]` is non-UTF-8 binary | ❌ Not restorable |
| `manifest.txt` | Timestamp, device properties, `boot_id`, SHA-256 digests, dex SHA-256 | — |
| `readall.out` | Raw device-side `KEY=VALUE` diagnostic capture | — |
| `preflight.txt` | Pure adb preflight report saved before backup | — |

`latest_backup` points to the most recent backup folder used by `apply` and `rollback98`.

## Why Stock `NVE[315]` Is Usually Unrecoverable

1. Factory `NVE[315]` stores a raw 32-byte binary SHA-256 digest, which is almost never valid UTF-8.
2. `hwfactoryinterface@1.1`'s `nv_common_read` returns a `hidl_string`, so Java `HwParcel.readString()` throws `IllegalArgumentException` on invalid UTF-8 sequences.
3. `nv_common_write` likewise accepts only a Java UTF-8 `String`, so arbitrary raw non-UTF-8 bytes cannot be written back via this channel.
4. During `backup`, the tool attempts a read: if readable, it saves `nve315.hex`; if not, it writes `nve315.unreadable`, and `apply` refuses to proceed unless you explicitly pass `--accept-nve-unrecoverable`.

**Practical impact**:

- Once unlocked, `NVE[315]` holds the SHA-256 of your generated unlock code and does not need restoration.
- If you abort before unlocking, `rollback98` restores `OEMINFO[98]` byte-for-byte, while `NVE[315]` retains your newly written digest (the system boots and works normally, and your saved code remains valid).
- Keep `<state-dir>/<serial>/code.txt` safe.

## Verifying Backup Integrity Manually

Linux / macOS:

```bash
cd ~/.local/state/m5-unlock/<serial>/backup-*
sha256sum oeminfo98.bin
grep '^oeminfo98_sha256=' manifest.txt
```

Windows (PowerShell):

```powershell
cd "$env:LOCALAPPDATA\m5-unlock\<serial>\backup-*"
Get-FileHash .\oeminfo98.bin -Algorithm SHA256
Select-String -Path .\manifest.txt -Pattern '^oeminfo98_sha256='
```

## Partial `apply` Failure Recovery

- `partial_nve_written`: `NVE[315]` was updated to your target digest, but `OEMINFO[98]` has not been written yet. Reboot and re-run `apply`; the device side detects `NVE[315]` already matches and completes `OEMINFO[98]`.
- `oeminfo98_changed_since_backup`: `OEMINFO[98]` differs from your backup snapshot. Inspect current state before retrying.
- `oeminfo95_nonzero_exit_huawei_account_first`: Sign out of Huawei Account and disable Find My Phone, then run a fresh `backup`.
- Always confirm cleanup succeeded (`clean-settings` returns `null`) before rebooting.
