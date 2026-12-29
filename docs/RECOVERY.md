> Windows 下把下文命令里的 `python3 scripts/m5-unlock.py` 换成 `py -3 scripts\m5-unlock.py`（`adb` 命令不变）。

# 卡开机动画 / 恢复指南

[English](RECOVERY.en.md) · [首页](../README.md)

解锁流程本身只改 `NVE[315]` 与 `OEMINFO[98]`，但 **CVE-2024-31317 的注入设置如果没清理干净，下次开机可能卡在开机动画**。脚本已经在设备端与主机端各做了一次清理与校验；本文是手动兜底流程。

> 先判断问题类型：
> - **注入残留**：开机卡在品牌/开机动画，设备可能仍能被 adb 识别（`adb devices`）。
> - **OEMINFO[98] 被改**：系统可以正常开机，只是 `oem unlock` 门控状态变了 → 用 `python3 scripts/m5-unlock.py rollback98` 恢复。
> - **NVE[315] 被写**：系统可以正常开机，不会卡 logo；原值通常不可恢复（见 [BACKUP.md](BACKUP.md)），解锁后无需恢复。
> - **刷机/启动链损坏**：见第 4 节与第 5 节。

---

## 1. 能进系统或能连上 adb：清理注入残留

```bash
# 用工具清理并校验（推荐）
python3 scripts/m5-unlock.py clean-settings -s <序列号>

# 或手动
adb -s <序列号> shell settings delete global hidden_api_blacklist_exemptions
adb -s <序列号> shell settings get global hidden_api_blacklist_exemptions
# 输出必须是 null 或空；不是 null 就重复 delete，直到为 null
```

确认返回 `null` 之后再重启设备。

> 如果设备当前能正常进系统，但 `settings get` 显示还有残留值，**先不要重启**，清理并校验为 `null` 后再重启。

---

## 2. 卡在开机动画，但 adb 仍然可用

部分系统在开机动画阶段已经启动 adbd。先试：

```bash
adb devices
adb -s <序列号> shell settings delete global hidden_api_blacklist_exemptions
adb -s <序列号> shell settings get global hidden_api_blacklist_exemptions   # 需要看到 null
adb -s <序列号> reboot
```

如果 `adb shell` 返回 `device offline` / `unauthorized` / 无设备，转第 3 节。

---

## 3. 卡在开机动画且 adb 不可用：从 recovery 清理

设置项 `hidden_api_blacklist_exemptions` 属于 Global 设置，在 Android 9 上保存在：

```
/data/system/users/0/settings_global.xml
```

**思路**：进入一个能访问 `/data` 的 recovery（如第三方 TWRP，或能挂载 `/data` 的恢复环境），删除该文件里 `name="hidden_api_blacklist_exemptions"` 对应的 `<setting ... />` 节点，然后重启。

1. 进入 recovery（第三方 recovery 或支持 adb 的恢复环境）。
2. 挂载 `/data`（如需要，先输入锁屏密码解密；若 `/data` 是加密的且 recovery 无法解密，见下方说明）。
3. 备份并编辑文件（路径随 Android 版本可能略有差异，先 `find /data/system -name 'settings_*.xml'` 确认）：

```bash
cp /data/system/users/0/settings_global.xml /data/system/users/0/settings_global.xml.bak
# 用 sed/grep 定位包含 hidden_api_blacklist_exemptions 的 <setting .../> 行并删除
grep -n 'hidden_api_blacklist_exemptions' /data/system/users/0/settings_global.xml
```

4. 删除对应节点后保存，`chmod 660` / 属主保持 `system:system`（不要改整个目录权限），重启。

> 说明：这一步是**未实测的兜底方案**（原研究成功时脚本清理已生效，没有走到这一步）。如果 recovery 无法解密 `/data`，或者你不确定 XML 结构，**不要**盲目删除整个 `settings_global.xml`（会把所有全局设置重置，虽然通常能开机，但会丢失设置）；更稳妥的做法是刷回原厂 recovery / 用官方 SD 卡强刷（第 5 节），或先求助有经验的人。

---

## 4. 解锁前想回滚 OEMINFO[98]

如果 `apply` 成功后你不想继续解锁，且设备还能正常开机：

```bash
python3 scripts/m5-unlock.py rollback98 -s <序列号>
```

- 需要先重启过设备（一次开机只能注入一次）。
- 脚本会把 `OEMINFO[98]` 恢复为备份的 512 字节原值，并回读校验 SHA-256。
- `NVE[315]` 不会自动恢复：原值若不可读则无法恢复；如果你希望把 NVE[315] 也写回（仅当原值备份为 `OK` 时），目前需要手动使用 `M5Unlock write315 <原值hex>` 走一次注入（没有单独的包装命令，谨慎操作）。
- 解锁成功后**不需要**回滚 OEMINFO[98]。

---

## 5. 进不了系统 / DLOAD 模式 / 救砖

### 5.1 识别 DLOAD 模式

设备 USB 表现为 `12d1:107e`，只暴露一个约 2.8 MB 的 HiSuite 光驱/大容量存储接口。这是 `wipe_data` 后没有可启动内容时的兜底模式，只认官方固件。

### 5.2 官方固件 SD 卡强刷（原厂兜底）

1. 准备一张 FAT32 的 SD 卡。
2. 从官方售后固件包（或同版本官方 `UPDATE.APP`）中取出 `dload/UPDATE.APP`（有些售后包是 `Software/dload/` 目录，整体放到 SD 卡根目录，确保卡上是 `dload/UPDATE.APP`）。
3. 设备关机（或长按电源重启前先插卡），插入 SD 卡，按三键强刷组合键（通常为 **音量上 + 音量下 + 电源**，不同批次以官方说明为准）或开机自动检测升级。
4. 等待恢复完成。**此操作会清空数据。**

> 注意：原研究记录中，SD 卡容量/文件系统/是否真正冷启动都可能影响 DLOAD 触发；如果插卡没反应，尝试更换小容量 FAT32 卡并确保设备彻底断电后再开机。该路径属于原厂恢复手段，本仓库不自动化。

### 5.3 用 fastboot 刷回原厂镜像

`fastboot` 在解锁状态下可以写这些分区（SHT-AL09 没有 `boot` / `recovery` / `super`）：

```bash
fastboot flash kernel            kernel.img
fastboot flash recovery_ramdisk  recovery_ramdisk.img
fastboot flash recovery_vendor   recovery_vendor.img
fastboot flash recovery_vbmeta   recovery_vbmeta.img
fastboot flash vbmeta            vbmeta.img
```

- `fastboot erase` 在 SHT-AL09 上会被拒绝（`Command not allowed`），用 `flash` 覆盖。
- **不要只替换一半启动链**：只把第三方 `boot.img` 刷到 `kernel` 而不处理 `recovery_*` 启动链，可能出现一直回落到 recovery / 启动失败（原研究实际踩过）。刷第三方 ROM 请按对应 ROM 的完整说明操作。
- 原厂分区镜像可从官方 `UPDATE.APP` 解包（结构：`0x60` 字节头 + 载荷，magic `55 AA 5A A5`；`UPDATE.APP` 各条目按 `length` 顺序排列）。请使用与你设备版本匹配的官方固件，不要混用其他机型镜像。

### 5.4 刷第三方 recovery / ROM 的分区名提醒

```
kernel            ← 原厂 kernel（华为私有格式，非标准 ANDROID!）
recovery_ramdisk  ← 纯 ramdisk
recovery_vendor
recovery_vbmeta
vbmeta
oeminfo
nvme
frp
misc              ← fastboot 通常禁止写
```

SHT-AL09 **没有** `boot`、`recovery`、`super` 这些分区名。看到 `boot` 说明你看的教程不是这台机器，别照抄命令。

---

## 6. 错误次数与 fastboot 保护

- **屏幕确认解锁后 USB 立刻断开（常见于 macOS）**：华为设备在屏幕上点确认后常会立即断开 USB 开始清数据重启，导致电脑端 `fastboot` 报 `usb_read failed` / `Status read failed`；这通常是正常解锁流程，等开机后运行 `verify` 核对即可。
- `oem unlock` 输错约 4–5 次会触发“30 秒后重启”的保护；脚本在确认是密码校验失败后会立即停止并提示**不要连续重试**。
- 如果 `apply` 已经成功但 `oem unlock` 报 `check password failed!`，先检查 `apply` 输出是否真的 `RESULT=OK`、解锁码文件是否被换过；不要盲目重试。
- 如果报 `Necessary to disable Phone finder!`，说明 `OEMINFO 95` 非 0：先退出华为账号并关闭“查找设备”，重新 `backup` 确认 `OEMINFO 95` 全零后再继续。

---

## 7. 联系求助时请附上

- `preflight` 输出（删掉序列号）
- `apply` 的终端输出（`RESULT=` 行、`NVE315_*`、`OEMINFO98_*`；**不要**贴解锁码和完整备份文件）
- 当前设备状态：能否进系统 / 能否进 recovery / `adb devices` 输出 / USB 设备 ID（如 `12d1:107e`）
- 你执行到哪一步、看到了什么报错
