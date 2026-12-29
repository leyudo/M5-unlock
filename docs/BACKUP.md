> Windows 下把下文命令里的 `python3 scripts/m5-unlock.py` 换成 `py -3 scripts\m5-unlock.py`。

# 备份说明与不可恢复项

[English](BACKUP.en.md) · [首页](../README.md)

`python3 scripts/m5-unlock.py backup` 会在**电脑本地**保存一份备份，默认目录：

```
Linux/macOS: ~/.local/state/m5-unlock/<设备序列号>/backup-<UTC 时间戳>/
Windows:     %LOCALAPPDATA%\m5-unlock\<设备序列号>\backup-<UTC 时间戳>\
```

目录权限 `700`，文件权限 `600`。**不要把备份目录提交到 git 或发给别人**（里面含设备专属的 OEMINFO/NVE 数据与序列号）。`.gitignore` 已忽略 `state/`、`*.bin`、`*.hex`。

## 备份文件

| 文件 | 内容 | 可恢复？ |
|---|---|---|
| `oeminfo95.hex` | OEMINFO 95 的 4 字节（必须全零；非零时 `backup` 直接中止） | 只读记录，不写回 |
| `oeminfo98.bin` | OEMINFO 98 完整 512 字节原值（通常是 `PRF\0` + 508×`00`） | ✅ 可写回（`rollback98`） |
| `oeminfo98.hex` | 同上，十六进制文本 | — |
| `nve315.hex` | NVE[315] 原值 32 字节（仅当原值能通过 UTF-8 文本通道读回时存在） | ⚠️ 仅当原值是合法 UTF-8 时可写回 |
| `nve315.unreadable` | 原值不可读时的错误说明（非 UTF-8 二进制） | ❌ 不可恢复 |
| `manifest.txt` | 时间、设备属性、boot_id、各原值 SHA-256、dex SHA-256 | — |
| `readall.out` | 设备端原始只读输出（KEY=VALUE） | — |
| `preflight.txt` | 备份前的纯 adb 自检输出 | — |

`latest_backup` 文件记录最新一次备份目录名；`apply` / `rollback98` 使用它。

## 为什么 NVE[315] 原值通常不可恢复

1. 原厂 NVE[315] 是 32 字节的二进制摘要（不是文本），字节序列大概率不是合法 UTF-8。
2. `hwfactoryinterface@1.1` 的 `nv_common_read` 返回的是 `hidl_string`；Java 的 `HwParcel.readString()` 在遇到非法 UTF-8 时会抛 `IllegalArgumentException`（同代其他麒麟机型 HAL 上也实测过类似现象）。
3. `nv_common_write` 同样只接受 Java `String`（UTF-8 编码），所以即便通过其他方式读到了原值，也无法原样写回。
4. 因此脚本在备份时尝试读取：成功则保存 `nve315.hex` 并在 `apply` 前要求设备当前值与之一致；失败则记录 `nve315.unreadable`，`apply` 默认拒绝，必须显式加 `--accept-nve-unrecoverable`。

**实际影响**：

- 解锁成功后，NVE[315] 保存的是你自己生成的解锁码的 SHA-256，**无需恢复原值**。
- 如果中途放弃：`OEMINFO[98]` 可用 `rollback98` 恢复；`NVE[315]` 会保留为你写入的新摘要。设备仍可正常开机使用，只是官方/旧解锁码不再匹配，而你可以用自己保存的解锁码解锁。
- 只要 `apply` 成功且 `code.txt` 没丢，解锁码就是可用的；**请妥善保存 `<状态目录>/<序列号>/code.txt`**（Linux/macOS 默认 `~/.local/state/m5-unlock/`，Windows 默认 `%LOCALAPPDATA%\m5-unlock\`，权限 600）。

## 如何手动校验备份

```bash
# Linux/macOS
cd ~/.local/state/m5-unlock/<序列号>/backup-*
sha256sum oeminfo98.bin
grep '^oeminfo98_sha256=' manifest.txt
# 两个值应一致（十六进制小写）
```

Windows（PowerShell）：

```powershell
cd "$env:LOCALAPPDATA\m5-unlock\<序列号>\backup-*"
Get-FileHash .\oeminfo98.bin -Algorithm SHA256
Select-String -Path .\manifest.txt -Pattern '^oeminfo98_sha256='
```

## 如果 `apply` 中途失败

- 输出里有 `partial_nve_written`：NVE[315] 已经写成目标值，但 OEMINFO[98] 尚未写入。重启设备后再运行 `apply`；设备端会识别 NVE 已是目标值并只补写 OEMINFO[98]。
- 输出里有 `oeminfo98_changed_since_backup`：说明备份之后 OEMINFO[98] 被改过（可能上次写入部分成功，或设备状态变化）。先检查当前状态；如果只是上次已经写入 `FRP\0`，需要确认后再决定是否重写，脚本当前会保守拒绝。
- 输出里有 `oeminfo95_nonzero_exit_huawei_account_first`：设备仍开着查找设备/登录着华为账号，先处理账号状态。
- 任何情况下都先确保 `hidden_api_blacklist_exemptions` 已清理为 `null`，再重启设备。
