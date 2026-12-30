# M5 Unlock — 麒麟 960（`hi3660`）华为设备免拆机 Bootloader 解锁工具

[English](README.en.md) · [兼容性列表](docs/COMPATIBILITY.md) · [原理与架构](docs/PRINCIPLE.md) · [备份与回滚](docs/BACKUP.md) · [恢复与救砖](docs/RECOVERY.md) · [Releases](https://github.com/leyudo/M5-unlock/releases)

最初为 **华为平板 M5（8.4" / 10.8"）** 开发，现已扩展至 **麒麟 960（`hi3660`）Android 9 底座（HarmonyOS 2.0 / EMUI 9.1）** 华为设备（含华为 P10）的跨平台纯 Python Bootloader 解锁研究与自救工具（MITNC-1.1，source-available）。

> **安全边界**：本项目**不是**激活锁/账号锁绕过工具。所有写入前均强制校验 `OEMINFO 95 == 0`（已退出华为账号并关闭“查找设备”），或经三重 HAL 核验确认为从未写入的空槽（常见于欧版 EMUI 9.1），任何非零值或通信异常均硬拒绝；代码里不存在修改 `OEMINFO 95` 或绕过 FRP/账号锁的逻辑。仅限在**你自己的设备**上使用，解锁会清空全部用户数据。

---

## 兼容性与实测状态

完整检测条件与帮测说明见 [docs/COMPATIBILITY.md](docs/COMPATIBILITY.md)。

| 机型 | 固件底座 | 实测主机 | 写入方式 | 状态 |
|---|---|---|---|---|
| **MediaPad M5 8.4" LTE (`SHT-AL09`)** | 国行 HarmonyOS 2.0.0.230 | Linux | 默认两步（`NVE[315]` + `OEMINFO[98]`） | ✅ 实测通过（默认白名单） |
| **MediaPad M5 8.4" WiFi (`SHT-W09`)** | 国行 HarmonyOS 2.0 | Windows | 默认两步 | ✅ 实测通过（默认白名单） |
| **MediaPad M5 10.8" LTE (`CMR-AL09`)** | 欧版 C432 EMUI 9.1.0.343 | Windows | 仅写 `NVE[315]`（自动，[#1](https://github.com/leyudo/M5-unlock/issues/1)） | ✅ 实测通过（默认白名单） |
| **MediaPad M5 10.8" WiFi (`CMR-W09`)** | 欧版 C432 EMUI 9.1.0.381 | Linux | 仅写 `NVE[315]`（自动，[XDA](https://xdaforums.com/t/4814879/)） | ✅ 实测通过（默认白名单） |
| **华为 P10 (`VTR-AL00` / `HWVTR`)** | 国行 EMUI 9.1.0.228 / 231 | macOS | 默认两步（[#2](https://github.com/leyudo/M5-unlock/issues/2)） | ✅ 实测通过（默认白名单） |
| 其他麒麟 960 / Android 9 机型（M5 Pro `CMR-AL19`、M5 8.4" EMUI 9.1、Mate 9、P10 海外版/Plus、荣耀 9 等） | `hi3660` + SDK 28 | — | 需先跑只读检测 | ⚠️ 未实测（默认仅只读） |
| 麒麟 710 / 970 / 980、Android 10+ / EMUI 10+ / HOS 3+、安全补丁 ≥ 2024-06 | — | — | — | ❌ 不支持（自动拦截） |

> 未在白名单内的麒麟 960 机型：`preflight` 可直接只读运行；`backup` 需加 `--allow-untested`，`apply` 需加 `--allow-untested-write` 风险自担。

---

## 前置条件

1. 设备为原厂未解锁 Android 9 底座（未 root、未刷第三方 ROM），已备份全部重要数据。
2. 已开启 **USB 调试**并授权电脑（建议用 USB 数据线；Windows 需装好 ADB / Fastboot 驱动）。
3. **已退出华为账号并关闭“查找设备”**（`OEMINFO 95` 必须为 0）。
4. 若开发者选项中可见 **“OEM 解锁”**（如欧版/海外 EMUI 9.1），请先打开它——`apply` 默认按设备地区与锁状态自动选择策略（海外 EMUI 9.1 自动仅写 `NVE[315]`、不动 `OEMINFO[98]`；国行 HarmonyOS 2.0 / `C00` EMUI 9.1 自动执行两步写入）。
5. 电脑具备 `adb`、`fastboot` 与 **Python 3.8+**（Linux / macOS / Windows 通用，仅用标准库，无需 `pip install`、Bash 或 WSL）。设备端 `prebuilt/m5unlock.dex` 已随仓库与 [Releases](https://github.com/leyudo/M5-unlock/releases) 提供，开箱即用。

---

## 快速开始

Windows（PowerShell / CMD）将下文 `python3 scripts/m5-unlock.py` 替换为 `py -3 scripts\m5-unlock.py` 即可（若工具不在 `PATH`，可设环境变量 `ADB` / `FASTBOOT`）。

```bash
# 1. 纯 adb 只读自检（不修改设备）
python3 scripts/m5-unlock.py preflight -s <序列号>

# 2. 只读备份 OEMINFO 95/98 与 NVE[315] 到电脑（占用本次开机唯一一次触发机会）
python3 scripts/m5-unlock.py backup -s <序列号>

# 3. 重启设备（每次开机仅允许触发一次）
adb -s <序列号> reboot

# 4. 生成 16 位随机解锁码并搜索 UTF-8 安全的 SHA-256 摘要
python3 scripts/m5-unlock.py plan -s <序列号>

# 5. 写入目标值并回读校验（需输入大写 YES）
#    - 默认自动选择 OEMINFO[98] 策略：海外 EMUI 9.1 仅写 NVE[315]，国行两步写入；
#      如需手动覆盖可传 --oeminfo98 skip|patch（兼容旧别名 --skip-oeminfo98）
#    - 若 backup 提示原厂 NVE[315] 不可读：加 --accept-nve-unrecoverable
python3 scripts/m5-unlock.py apply -s <序列号>

# 6. 重启至 fastboot 并执行 fastboot oem unlock <解锁码>（需在设备屏幕手动确认）
python3 scripts/m5-unlock.py unlock -s <序列号>

# 7. 解锁清空数据并首次开机后，重新开启 USB 调试核验状态
python3 scripts/m5-unlock.py verify -s <序列号>
```

> 命令行默认按系统语言自动切换中/英文，也可手动指定 `--lang zh` 或 `--lang en`。解锁后若你是国行 `SHT-AL09` 8.4" LTE 机友，可参考配套开源系统项目 **[M5-LineageOS](https://github.com/leyudo/M5-LineageOS)**（LineageOS 22.2 / Android 15）。

---

## 命令一览

| 命令 | 作用 |
|---|---|
| `preflight` | 纯 adb 只读检测平台、版本、补丁日期、分区名与锁状态 |
| `backup` | 校验 `OEMINFO 95` 并备份 `OEMINFO 98`（512 字节）与 `NVE[315]` 到本地状态目录 |
| `plan` | 生成随机 16 字符解锁码并搜索满足 UTF-8 传输约束的 SHA-256 |
| `apply` | 复核 `OEMINFO 95` 与备份指纹后写入 `NVE[315]`（及必要时 `OEMINFO[98]`）并回读校验 |
| `unlock` | 进 fastboot 核对 `USER LockState` 并执行 `fastboot oem unlock` |
| `verify` | 核验 `ro.boot.flash.locked=0`、`ro.boot.verifiedbootstate=orange` 或 fastboot 解锁状态 |
| `rollback98` | 解锁前按本地备份还原 `OEMINFO[98]` 原 512 字节 |
| `clean-settings` | 手动清理全局设置项并校验返回 `null` |

本地状态与备份默认保存在仓库外（Linux/macOS：`~/.local/state/m5-unlock/`，Windows：`%LOCALAPPDATA%\m5-unlock\`，可用 `--state-dir` 指定），不会进入 git。

---

## 安全护栏与注意事项

- **账号锁硬拦截**：写入前设备端强制复核 `OEMINFO 95`，非零或通信异常立即中止，绝不写入 `OEMINFO 95`。
- **原厂 `NVE[315]` 不可恢复**：原厂值通常是非 UTF-8 二进制，HAL 文本接口读出时会记为 `UNREADABLE`，需加 `--accept-nve-unrecoverable` 确认。解锁成功后无需恢复；详见 [docs/BACKUP.md](docs/BACKUP.md)。
- **自动清理与卡开机兜底**：设备端与主机端双重清理临时设置并校验为 `null`；若遇异常卡开机动画或需回滚/强刷，请先读 [docs/RECOVERY.md](docs/RECOVERY.md)。
- **fastboot 保护**：华为设备在屏幕确认解锁后可能立刻断 USB 重启，导致 macOS 等主机 `fastboot` 报 `usb_read failed` / `Status read failed`（正常现象，脚本已做提示）。若确为密码校验失败，**切勿连续重试**（连续错约 4–5 次会触发 30 秒强制重启）。

---

## 帮测其他麒麟 960 机型

如果你手头有其他未实测的麒麟 960（Android 9）设备，欢迎先只跑只读检测并按 [examples/report-template.txt](examples/report-template.txt) 在 [Issues](https://github.com/leyudo/M5-unlock/issues) 回报（回报前请删掉序列号，不要上传完整备份目录）：

```bash
python3 scripts/m5-unlock.py preflight -s <序列号>
python3 scripts/m5-unlock.py backup -s <序列号> --allow-untested   # 可选，只读采集
```

---

## 仓库结构

```text
M5-unlock/
├── README.md / README.en.md      # 中英文主文档
├── LICENSE                       # MITNC-1.1 (source-available)
├── android/M5Unlock.java         # 设备端代码（纯反射，无 SDK 依赖）
├── prebuilt/m5unlock.dex         # 预编译设备端载荷（开箱即用）
├── scripts/
│   ├── m5-unlock.py              # 跨平台纯 Python 主控
│   ├── gen-code.py               # UTF-8 安全解锁码搜索器
│   ├── build_dex.py              # 跨平台 javac + d8 构建脚本
│   └── build-dex.sh              # Linux/macOS 便捷包装
├── docs/
│   ├── COMPATIBILITY.md / .en.md # 兼容性列表与帮测指南
│   ├── PRINCIPLE.md / .en.md     # 解锁原理与 HAL 接口说明
│   ├── BACKUP.md / .en.md        # 备份结构与不可恢复项
│   └── RECOVERY.md / .en.md      # 清理残留、回滚与救砖
└── examples/report-template.txt  # 双语只读检测回报模板
```

如需自行重编 `m5unlock.dex`，安装 JDK 与 Android SDK `d8` 后运行 `python3 scripts/build_dex.py`（可用环境变量 `JAVAC` / `D8` 指定路径）。

---

## 常见问题

- **会清空数据吗？** 会，官方 `oem unlock` 流程本身会触发 `wipe_data`，请提前备份。
- **可以绕过华为账号/激活锁吗？** 不可以，本工具显式拦截 `OEMINFO 95 != 0` 且不包含任何绕过逻辑。
- **为什么每次开机只能运行一次？** 触发机制每次开机仅生效一次，脚本通过 `boot_id` 强制要求重启后再执行下一步，防止状态错乱。
- **为什么 `NVE[315]` 备份提示不可读？** 原厂摘要为二进制非 UTF-8 字节，无法通过文本 HAL 读回，属正常现象，详见 [docs/BACKUP.md](docs/BACKUP.md)。

---

## 致谢、免责声明与许可

- 感谢社区用户在 `SHT-W09`（Windows）、欧版 `CMR-AL09`（[#1](https://github.com/leyudo/M5-unlock/issues/1)，Windows）、欧版 `CMR-W09`（[XDA](https://xdaforums.com/t/4814879/)，Linux）与华为 P10 `VTR-AL00`（[#2](https://github.com/leyudo/M5-unlock/issues/2)，macOS）上的实机复核反馈。
- **免责声明**：本项目仅供设备所有者对自己合法持有的设备进行研究、备份与互操作，不包含任何华为专有二进制、固件或密钥，使用风险由使用者自行承担。
- **许可证**：采用 **MIT + No Capture License 1.1（MITNC-1.1，source-available）**，SPDX `LicenseRef-MITNC-1.1`，全文见 [LICENSE](LICENSE)。对非 Excluded Party 保留 MIT 式使用、修改与分发自由，不兼容 GPL/AGPL。
