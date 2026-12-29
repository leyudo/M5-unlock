# M5 Unlock — 华为平板 M5（麒麟 960）免拆机 Bootloader 解锁工具

面向 **HUAWEI MediaPad M5 系列（8.4" `SHT-AL09` / `SHT-W09`、10.8" `CMR-AL09`）及华为 P10（`VTR-AL00`，麒麟 960 / `hi3660`）** 的免拆机 Bootloader 解锁研究与源码公开实现（MITNC-1.1，source-available）。通过 Android 9 的 CVE-2024-31317 在 `system_app` 域执行受控载荷，经 `hwfactoryinterface` HAL 写入 NVE[315]（以及必要时写入 OEMINFO[98]），再走官方 `fastboot oem unlock` 流程完成解锁。

[![License: MITNC-1.1](https://img.shields.io/badge/License-MITNC--1.1-red.svg)](https://github.com/the-shop/mitnc/blob/v1.1/LICENSE) · [English README](README.en.md)

> **本项目不是激活锁/账号锁绕过工具。** 写入前强制要求 `OEMINFO 95 == 0`（设备已退出华为账号并关闭“查找设备”），或经三重 HAL 核验确认为从未写入的空槽（常见于未开启查找设备的欧版 EMUI 9.1），任何非零值或通信错误均硬拒绝；代码里没有任何写 OEMINFO 95 或绕过 FRP/账号锁的逻辑。设备必须是你自己的，解锁会清空全部用户数据。

---

## 当前状态

| 项目 | 状态 |
|---|---|
| 端到端实测 | • **2026-10-26（SHT-AL09 / HarmonyOS 2.0.0.230 C00E140R1P105）**：作者真机端到端实测成功（Linux，`USER LockState: UNLOCKED`、`ro.boot.verifiedbootstate=orange`、`ro.boot.flash.locked=0`）<br>• **2026-12（SHT-W09 / HarmonyOS 2.0 原厂）**：社区在全新未解锁设备上直接使用本仓库成品（Windows 纯 Python 主控 + `prebuilt/m5unlock.dex`）一次解锁成功<br>• **2026-12（CMR-AL09 / 欧版 C432 EMUI 9.1.0.343）**：社区在 Windows 端使用 `--skip-oeminfo98`（开启开发者选项 OEM 解锁后 fastboot 已原生显示 `FRP Unlock`，零改动 `OEMINFO 98`，仅写 `NVE[315]`）一次解锁成功（见 [#1](https://github.com/leyudo/M5-unlock/issues/1)）<br>• **2026-12（VTR-AL00 / 华为 P10 国行 EMUI 9.1.0.228/231）**：社区在 macOS 端使用默认两步写入（`NVE[315]` + `OEMINFO[98]`）一次解锁成功（见 [#2](https://github.com/leyudo/M5-unlock/issues/2)） |
| 本仓库代码 | 依据 2026-10-26 实测记录重建的 `android/M5Unlock.java`（预编译为 `prebuilt/m5unlock.dex`）与 `scripts/m5-unlock.py` 已在 HarmonyOS 2.0（`SHT-W09`）与 EMUI 9.1（`CMR-AL09`、`VTR-AL00`）全新设备上端到端复核；Linux / Windows / macOS 三端流程、最小两步写入与欧版 `--skip-oeminfo98` 单步写入均已真机验通 |
| 支持范围 | M5 8.4"（`SHT-AL09` / `SHT-W09` + HarmonyOS 2.0）、M5 10.8"（`CMR-AL09` + EMUI 9.1）与华为 P10（`VTR-AL00` + EMUI 9.1）已实测并加入默认放行白名单；其余机型或系统版本（如 `CMR-W09` / `SHT-*` EMUI 9.1 / Mate 9 / P10 其他子型号 / 荣耀 9 等）仍**未实测**，欢迎按 [docs/COMPATIBILITY.md](docs/COMPATIBILITY.md) 帮跑只读检测 |
| 明确不支持 | 麒麟 710 / 970 / 980；EMUI 10+ / HarmonyOS 3+ / Android 10+；任何已修复 CVE-2024-31317 的系统 |

如果你的设备不在已实测白名单中，请先只跑只读检测，不要直接 `apply`。

---

## 支持范围

| 设备 / 系统 | 状态 |
|---|---|
| SHT-AL09（M5 8.4" LTE），HarmonyOS 2.0.0.230 原厂底座 | ✅ 2026-10-26 端到端实测成功 |
| SHT-W09（M5 8.4" WiFi），HarmonyOS 2.0 原厂底座 | ✅ 2026-12 社区端到端实测成功（Windows 原生流程） |
| CMR-AL09（M5 10.8" LTE），欧版 C432 EMUI 9.1.0.343 原厂底座 | ✅ 2026-12 社区端到端实测成功（Windows + `--skip-oeminfo98`） |
| VTR-AL00（华为 P10 国行），EMUI 9.1.0.228/231 原厂底座 | ✅ 2026-12 社区端到端实测成功（macOS，默认两步写入） |
| SHT-AL09 / SHT-W09（EMUI 9.1）与 CMR-W09 等其他 M5 型号 | ⚠️ 未实测（机制相同，请先只读检测） |
| Mate 9 / P10 其他子型号 / 荣耀 9（麒麟 960） | ⚠️ 未实测，分区布局可能不同 |
| 麒麟 710 / 970 / 980 等非 hi3660 平台 | ❌ 不支持，脚本直接拦截 |
| EMUI 10+ / HarmonyOS 3+ / Android 10+（SDK > 28） | ❌ 不支持，脚本直接拦截 |
| 安全补丁日期 ≥ 2024-06 的系统 | ❌ 不支持，脚本直接拦截（CVE-2024-31317 可能已修复） |

脚本对 `hi3660` + `SDK <= 28` + 补丁 < 2024-06 + 分区名检查通过 + `OEMINFO 95` 全零（或经三重核验的未初始化空槽）才放行；默认白名单自动放行原厂 `SHT-AL09` / `SHT-W09`（HarmonyOS 2.0）与 `CMR-AL09` / `VTR-AL00`（EMUI 9.1），其余机型或版本需显式加 `--allow-untested`（backup）/ `--allow-untested-write`（apply）。

---

## 前置条件

1. 设备是 **你自己的**，且为原厂 Android 9 底座（已实测 `SHT-AL09` / `SHT-W09` HarmonyOS 2.0 与 `CMR-AL09` / `VTR-AL00` EMUI 9.1；其余机型或版本写入需额外 `--allow-untested-write`），未 root、未刷第三方 ROM。
2. 已开机进入系统，已开启 USB 调试并授权电脑（`adb devices` 显示 `device`）；**若开发者选项中可见“OEM 解锁”（如欧版 EMUI 9.1），请先打开它**（开启后 fastboot 屏幕会原生显示 `FRP Unlock`，`apply` 时可直接加 `--skip-oeminfo98` 零改动 `OEMINFO 98`）。
3. **已退出华为账号并关闭“查找设备”**（`OEMINFO 95` 必须为 0）。
4. 已接受**解锁会清空设备全部数据**（解锁流程本身会触发 `wipe_data`）。
5. 电脑有 `adb`、`fastboot`、**Python 3.8+**（Windows/Linux/macOS 均可，不需要 Bash / WSL / Git Bash）。设备端 `m5unlock.dex` 已随仓库放在 `prebuilt/m5unlock.dex`（也可从 [Releases](https://github.com/leyudo/M5-unlock/releases) 下载并核对 SHA-256）；如需修改 Java 源码后重编，用 `python scripts/build_dex.py`（需 JDK 与 Android SDK 的 `d8`，可用环境变量 `JAVAC` / `D8` 指定路径）。
6. 建议用 **USB 数据线**连接（解锁后无线 adb 会断开；fastboot 阶段需要 USB）。Windows 需要能识别设备的 USB 驱动（华为 HiSuite 驱动或通用 ADB 驱动）。

---

## 快速开始

主控是纯 Python 单文件脚本 `scripts/m5-unlock.py`（Windows / Linux / macOS 通用，直接调用 `adb` / `fastboot`），设备端 dex 已内置在 `prebuilt/m5unlock.dex`，无需先编译。

```bash
# 1. 纯 adb 只读自检（不注入、不修改设备）
python3 scripts/m5-unlock.py preflight -s <设备序列号>

# 2. 注入一次，只读读取 OEMINFO 95/98 与 NVE[315] 并备份到电脑
#    （Linux/macOS 默认 ~/.local/state/m5-unlock/<序列号>/backup-...
#      Windows 默认 %LOCALAPPDATA%\m5-unlock\<序列号>\backup-...）
python3 scripts/m5-unlock.py backup -s <设备序列号>

# 3. 重启设备 —— 一次开机只有一次注入机会，备份已用掉本次机会
adb -s <设备序列号> reboot
# 等设备重新开机并连接 adb

# 4. 生成 16 字符解锁码，并搜索 UTF-8 安全的 SHA-256
python3 scripts/m5-unlock.py plan -s <设备序列号>

# 5. 写入 NVE[315] 与 OEMINFO[98]（需交互输入 YES 确认）
#    若 backup 时提示 NVE[315] 原值不可读，需要加 --accept-nve-unrecoverable
#    若欧版 EMUI 9.1 已打开开发者选项“OEM 解锁”（fastboot 显示 FRP Unlock），
#    可加 --skip-oeminfo98 仅写 NVE[315]，不改动 OEMINFO[98]
python3 scripts/m5-unlock.py apply -s <设备序列号>

# 6. 重启到 fastboot 并执行 fastboot oem unlock <解锁码>（屏幕弹窗需手动确认）
python3 scripts/m5-unlock.py unlock -s <设备序列号>

# 7. 解锁后首次开机可能需要几分钟；开机后验证
python3 scripts/m5-unlock.py verify -s <设备序列号>
```

### Windows 一键使用（PowerShell / CMD）

不需要 Git Bash、WSL 或任何 Linux 工具：

1. 安装 [Android platform-tools](https://developer.android.com/tools/releases/platform-tools)，把解压目录加入 `PATH`（确认 `adb version`、`fastboot --version` 能运行）；安装华为 USB 驱动或 HiSuite。
2. 安装 Python 3（安装时勾选 “Add python.exe to PATH”），确认 `py -3 --version` 或 `python --version` 可用。
3. 在仓库目录打开 PowerShell / CMD，把上面命令里的 `python3` 换成 `py -3` 即可，例如：

```powershell
py -3 scripts\m5-unlock.py preflight -s <设备序列号>
py -3 scripts\m5-unlock.py backup -s <设备序列号>
adb -s <设备序列号> reboot
py -3 scripts\m5-unlock.py plan -s <设备序列号>
py -3 scripts\m5-unlock.py apply -s <设备序列号>
py -3 scripts\m5-unlock.py unlock -s <设备序列号>
py -3 scripts\m5-unlock.py verify -s <设备序列号>
```

说明：

- 脚本只用 Python 标准库，不需要 `pip install`；本地状态/备份在 `%LOCALAPPDATA%\m5-unlock\`（可用 `--state-dir` 修改）。
- 注入触发脚本按 LF 换行写入并推送到设备执行，不依赖 Windows 换行或 shell 引号；`adb`/`fastboot` 通过参数列表直接调用（不经过 `cmd.exe`）。
- 如果 `adb` 或 `fastboot` 不在 `PATH`，可在 PowerShell 里临时设置 `$env:ADB="C:\path\to\adb.exe"`、`$env:FASTBOOT="C:\path\to\fastboot.exe"`（CMD 用 `set ADB=...`）。
- 如果下载的是仓库压缩包而不是 `git clone`，同样直接运行即可，`prebuilt/m5unlock.dex` 已包含在内。

解锁成功后可按常规方式刷入第三方 recovery / LineageOS（本仓库不包含 ROM 与刷机脚本；如果你是国行 `SHT-AL09` 8.4" LTE 机友，可参考独立开源的配套 Android 15 移植项目 **[M5-LineageOS](https://github.com/leyudo/M5-LineageOS)**；注意 SHT-AL09 的分区名是 `kernel` / `recovery_ramdisk` / `recovery_vendor` / `recovery_vbmeta`，没有 `boot` / `recovery` / `super`）。

### 脚本都做了什么

| 阶段 | 注入次数 | 作用 |
|---|---|---|
| `preflight` | 0 | 纯 adb 只读：型号、平台、Android 版本、补丁日期、分区名、锁状态 |
| `backup` | 1（只读） | 读 OEMINFO 95/98 完整 512 字节、NVE[315] 原值；**必须 95==0 才继续**；保存到电脑 |
| `plan` | 0 | 生成随机 16 字符解锁码；搜索 SHA-256 恰好是合法 UTF-8（排除 NUL/代理区/4 字节）的码 |
| `apply` | 1（写入） | 再次校验 95==0、OEMINFO 98 与备份一致、NVE 315 与备份一致；写 NVE[315]=SHA256(code)、OEMINFO[98] 前 4 字节改为 `FRP\0`（保留后 508 字节）；逐字节回读校验 |
| `unlock` | 0 | `adb reboot bootloader` → 检查 `USER LockState` → `fastboot oem unlock <code>` → 屏幕手动确认 |
| `verify` | 0 | 校验 `verifiedbootstate=orange`、`flash.locked=0` 或 fastboot `USER LockState: UNLOCKED` |
| `rollback98` | 1 | 解锁前用备份恢复 OEMINFO[98] 原值（NVE[315] 原值不可恢复，见下） |
| `clean-settings` | 0 | 清理 `hidden_api_blacklist_exemptions` 并二次校验为 null |

### 安全护栏

- **不碰账号锁**：`apply` 的设备端代码强制先读 OEMINFO 95，非全零立即 `RESULT=FAIL`；整个代码里没有写 OEMINFO 95 的路径。
- **写前强制备份**：没有 `backup` 记录不能 `plan`/`apply`；`apply` 时设备端会重新读取 OEMINFO 98 并比对备份 SHA-256，不一致就拒绝写入。
- **NVE[315] 备份**：原值若是非 UTF-8 二进制，HAL 文本通道读不出来（会在备份时明确记录为 `UNREADABLE`）；此时 `apply` 默认拒绝，必须显式加 `--accept-nve-unrecoverable` 才继续。
- **自动清理注入残留**：注入的设备端命令在 dex 执行结束后立即尝试 `settings delete global hidden_api_blacklist_exemptions`；主机侧随后再删除并校验为 `null/空`。清理失败会打印醒目警告并中止，提示重启前必须处理。
- **一次开机一次注入**：脚本记录 `boot_id`，同一 boot 内第二次注入会被拒绝并提示先重启。
- **防呆拦截**：非 hi3660、SDK > 28、EMUI 10+ / HarmonyOS 3+ 特征、补丁日期 ≥ 2024-06、缺少 SHT-AL09 式分区名、未实测机型（默认只读，写入需 `--allow-untested-write`）都会被拦下。
- **fastboot 失败不重试**：`oem unlock` 失败会提示不要连续重试（错误次数上限约 4–5 次，会触发 30 秒重启锁定）。

---

## 备份与不可恢复项（重要）

`backup` 会在电脑上保存（Linux/macOS 默认 `~/.local/state/m5-unlock/<序列号>/backup-<时间>/`，Windows 默认 `%LOCALAPPDATA%\m5-unlock\<序列号>\backup-<时间>/`，权限 700/600）：

- `oeminfo95.hex`：4 字节 Phone finder 状态（必须全零）
- `oeminfo98.bin` / `oeminfo98.hex`：**完整 512 字节** OEMINFO 98 原值（可回滚）
- `nve315.hex` 或 `nve315.unreadable`：NVE[315] 原值（32 字节）或不可读标记
- `manifest.txt`：设备属性、boot_id、各文件 SHA-256、dex 版本

**诚实说明：NVE[315] 原值通常无法恢复。** 原厂 NVE[315] 是 32 字节二进制摘要，不是合法 UTF-8；而 `hwfactoryinterface` 的 Java/HIDL 文本通道只能传 `hidl_string`，读取时遇到非 UTF-8 会抛异常，写入时也无法原样写回。因此：

- 原值可读时（例如设备已被写过 UTF-8 安全值）会完整备份，`apply` 前校验一致，必要时可用 `write315` 写回。
- 原值不可读时，备份文件会记录 `UNREADABLE`；`apply` 需要 `--accept-nve-unrecoverable`。解锁成功后无需恢复；如果中途放弃，OEMINFO[98] 可用 `rollback98` 恢复，而 NVE[315] 会保持为你写入的新码摘要（不影响系统正常使用，只是解锁码变成你自己设的那个）。
- 这也意味着“强制备份 NVE[315] 原值”在多数真实设备上只能做到**记录其不可读**，无法做到可恢复；这是当前 HAL 通道的限制，不是脚本遗漏。

---

## 卡开机动画 / 救砖

注入后如果 `hidden_api_blacklist_exemptions` 没清理干净，**下次开机可能卡在开机动画**。脚本已做设备端自动清理 + 主机侧二次校验，但仍建议阅读 [docs/RECOVERY.md](docs/RECOVERY.md)：

- 能进 adb：`python3 scripts/m5-unlock.py clean-settings -s <设备序列号>`（Windows 用 `py -3 scripts\m5-unlock.py clean-settings -s <设备序列号>`），校验返回 `null` 后再重启。
- 卡开机动画但能进 adb：先 `adb shell settings delete global hidden_api_blacklist_exemptions`；不行则按文档用 recovery 挂载 `/data` 清理设置数据库。
- 进不了系统 / 落到 DLOAD 模式（USB 显示 `12d1:107e`）：用官方固件 SD 卡 `dload/UPDATE.APP` 三键强刷恢复。
- 详细步骤、分区名注意事项、刷机启动链坑见 [docs/RECOVERY.md](docs/RECOVERY.md)。

---

## 原理速览

```
第 1 关  FRP 前置门控：读 OEMINFO 95（非 0 拒绝）→ 读 OEMINFO 98 与 "PRF\0" 比较
第 2 关  密码校验：    SHA256(输入 16 字符) == NVE[315]（32 字节）
第 3 关  屏幕确认：    fastboot oem unlock 弹出确认框，手动点继续
```

工具做的事：

1. CVE-2024-31317 → `system_app` 域执行 `M5Unlock`（一次开机一次注入）。
2. `nv_common_write(315, "USRKEY", 32, data)` 写 NVE[315] = `SHA256(code)`；`code` 是特意搜索的 16 字符码，使摘要恰好是合法 UTF-8，能无损通过 `hidl_string`。
3. `oeminfo_write` / `HwOemInfoCustEx.writeByteArrayToOeminfo(98, 512, buf)` 把 OEMINFO 98 从 `PRF\0` 改为 `FRP\0`（不匹配 `PRF\0` → 门控直接放行，不读 frp 分区）。
4. `fastboot oem unlock <code>` → 屏幕确认 → 解锁并 `wipe_data`。

详细调用链、HAL transact 码表（`0x38` oeminfo_Read / `0x39` oeminfo_write / `0x3c` nv_common_write / `0x3d` nv_common_read）、UTF-8 安全码搜索概率与验证见 [docs/PRINCIPLE.md](docs/PRINCIPLE.md)。

---

## 给其他麒麟 960 机型 / EMUI 9.1 测试者

请**只跑只读检测**并把输出发到 Issue（先删掉序列号和任何设备标识）：

```bash
python3 scripts/m5-unlock.py preflight -s <序列号>
# 想进一步参与 HAL 只读数据采集（会注入一次）：
python3 scripts/m5-unlock.py backup -s <序列号> --allow-untested
# 只需提供 backup 终端里打印的摘要，不要上传整个备份目录
```

Windows 用 `py -3 scripts\m5-unlock.py ...`。回报前请手动删掉输出里的 `adb_serial=` / `hw_serial=` 行。

回报模板见 [examples/report-template.txt](examples/report-template.txt)，兼容性列表见 [docs/COMPATIBILITY.md](docs/COMPATIBILITY.md)。

---

## 仓库结构

```
M5-unlock/
├── README.md                  # 本文件
├── README.en.md               # English README
├── LICENSE                    # MITNC-1.1 (source-available)
├── android/M5Unlock.java      # 设备端 payload（纯反射，无 Android SDK 依赖）
├── prebuilt/m5unlock.dex     # 预编译设备端 payload（开箱即用）
├── scripts/
│   ├── m5-unlock.py           # 纯 Python 跨平台主控（preflight/backup/plan/apply/unlock/verify/...）
│   ├── gen-code.py            # 生成 16 字符码并搜索 UTF-8 安全 SHA-256
│   ├── build_dex.py           # 跨平台 javac + d8 构建（输出 build/ 与 prebuilt/）
│   └── build-dex.sh           # build_dex.py 的 Linux/macOS 便捷包装
├── docs/
│   ├── PRINCIPLE.md           # 原理、HAL 协议、校验链
│   ├── COMPATIBILITY.md       # 支持范围与实测状态
│   ├── RECOVERY.md            # 卡开机/救砖/清理残留
│   └── BACKUP.md              # 备份内容与不可恢复项说明
└── examples/report-template.txt
```

本地状态与备份在仓库外：Linux/macOS 为 `~/.local/state/m5-unlock/`，Windows 为 `%LOCALAPPDATA%\m5-unlock\`（可用 `--state-dir` 修改），不会进入 git。

---

## 常见问题

**Q：会清空数据吗？**
会。官方 `oem unlock` 流程本身会触发 `wipe_data`，请提前备份。

**Q：可以绕过华为账号/查找设备吗？**
不可以，本项目明确不做也不包含这种功能。`OEMINFO 95 != 0` 时脚本会中止并提示先退出华为账号、关闭查找设备。

**Q：为什么注入一次后必须重启？**
CVE-2024-31317 触发后 `ZygoteProcess` 连接会 Broken pipe，每次开机只有一次注入机会；脚本用 `boot_id` 强制检查，避免白费或异常状态。

**Q：为什么 NVE[315] 备份显示不可读？**
原厂值是非 UTF-8 的二进制摘要，HAL 的 `hidl_string` 文本通道读回时会抛 `IllegalArgumentException`。这是预期现象，详见 [docs/BACKUP.md](docs/BACKUP.md)。

**Q：其他麒麟 960 机型能用吗？**
机制上同平台可能通用，目前已端到端实测 M5 8.4" 的 `SHT-AL09` / `SHT-W09`（HarmonyOS 2.0）、M5 10.8" 的 `CMR-AL09`（欧版 EMUI 9.1）以及华为 P10 国行 `VTR-AL00`（EMUI 9.1）。其他麒麟 960 机型或系统版本请先只读检测并反馈，写入需自行加 `--allow-untested-write` 并承担风险。

**Q：会不会变砖？**
正确按流程走，最坏情况是注入残留导致卡开机（有清理/恢复方案）或 OEMINFO 98 被改（可用备份 `rollback98` 恢复）。但任何解锁操作都有风险，请自行评估并先读 [docs/RECOVERY.md](docs/RECOVERY.md)。

---

## 参考与致谢

- CVE-2024-31317 公开研究与 `Anonymous941/zygote-injection-toolkit`（注入载荷格式参考）
- 华为 `hwfactoryinterface` HAL 1.1 接口与 `liboeminfo_jni.so` 的静态分析结论
- 2026-10-26 在 SHT-AL09 上的真机实测记录（本仓库文档已脱敏，不包含原设备解锁码、SHA-256、序列号或本地路径）
- 2026-12 酷安社区用户对 `SHT-W09`（M5 8.4" WiFi / HarmonyOS 2.0）及 Windows 纯 Python 流程的端到端实机复核反馈
- 2026-12 GitHub 社区用户对欧版 `CMR-AL09`（[#1](https://github.com/leyudo/M5-unlock/issues/1)）与华为 P10 `VTR-AL00`（[#2](https://github.com/leyudo/M5-unlock/issues/2)，macOS）的端到端实机复核反馈

## 免责声明

本项目仅供设备所有者对自己设备的研究、备份与互操作使用；不包含任何华为专有二进制、固件或密钥。请勿用于解锁他人设备、绕过账号锁或任何未经授权的用途。使用本工具造成的数据丢失、设备损坏、保修失效或其他后果由使用者自行承担。华为、HarmonyOS 等为其各自权利人的商标。

## 许可证

本项目采用 **MIT + No Capture License 1.1（MITNC-1.1）**，SPDX 标识 `LicenseRef-MITNC-1.1`，全文见 [LICENSE](LICENSE)。

- 对非 Excluded Party 保留 MIT 式的使用、复制、修改、分发、再许可与商业使用自由；
- 第 2 节对符合特定行为特征的 AI 实验室（抓取公开作品训练通用模型，同时对公众限制研究或只向少数人开放前沿能力）设置了排除条款与 TDM 权利保留；
- 这是 **source-available（源码公开）** 许可证，不是 OSI 批准的开源许可证，GitHub 可能显示为 `Other`；
- 与 GPL/AGPL 等 copyleft 许可证不兼容。许可证文本来自 [the-shop/mitnc](https://github.com/the-shop/mitnc)，Copyright 行已替换为本项目维护者；如需其他许可证或特殊授权，请联系项目维护者。
