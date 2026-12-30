# 兼容性与实测状态

[English](COMPATIBILITY.en.md) · [首页](../README.md)

## 总表

| 机型 / 系统 | 平台 | 状态 | 说明 |
|---|---|---|---|
| **SHT-AL09（M5 8.4" LTE）** + HarmonyOS 2.0.0.230 原厂 | hi3660 | ✅ 端到端实测成功（2026-10-26） | 解锁码生成、注入、HAL 写 NVE[315]/OEMINFO[98]、`fastboot oem unlock` 全流程通过；重建版仓库代码与最小两步写入已由同系 `SHT-W09` 社区复核 |
| **SHT-W09（M5 8.4" WiFi）** + HarmonyOS 2.0 原厂 | hi3660 | ✅ 社区端到端实测成功（2026-12） | 全新未解锁设备直接用本仓库 Windows 纯 Python 脚本 + `prebuilt/m5unlock.dex` 一次解锁成功；已纳入脚本默认白名单 |
| **CMR-AL09（M5 10.8" LTE）** + 欧版 C432 EMUI 9.1.0.343 原厂 | hi3660 | ✅ 社区端到端实测成功（2026-12，[#1](https://github.com/leyudo/M5-unlock/issues/1)） | 开发者选项开启 OEM 解锁后 fastboot 原生显示 `FRP Unlock`；Windows 端用 `--skip-oeminfo98`（零改动 `OEMINFO[98]`，仅写 `NVE[315]`）一次解锁成功；已纳入脚本默认白名单 |
| **CMR-W09（M5 10.8" WiFi）** + 欧版 C432 EMUI 9.1.0.381 原厂 | hi3660 | ✅ 社区端到端实测成功（2026-12，[XDA](https://xdaforums.com/t/4814879/)） | `HWCMR09` / `C432` 底座，`OEMINFO 95` 为已核验未初始化空槽，fastboot 原生显示 `FRP Unlock`；Linux 端用 `--skip-oeminfo98`（仅写 `NVE[315]`）一次解锁成功；已纳入脚本默认白名单 |
| **VTR-AL00（华为 P10 国行）** + EMUI 9.1.0.228/231 原厂 | hi3660 | ✅ 社区端到端实测成功（2026-12，[#2](https://github.com/leyudo/M5-unlock/issues/2)） | `HWVTR` / `C00` 底座，`OEMINFO 95` 全零，macOS 端默认两步写入（`NVE[315]` + `OEMINFO[98]`）一次解锁成功；已纳入脚本默认白名单 |
| SHT-AL09 / SHT-W09（EMUI 9.1）与 M5 Pro（CMR-AL19）等其他 M5 型号 | hi3660 | ⚠️ 未实测 | 机制同为 Android 9 / hi3660；请先跑 `preflight` / `backup --allow-untested` 并回报 |
| Mate 9 / P10 其他子型号 / 荣耀 9（麒麟 960） | hi3660 | ⚠️ 未实测 | 分区名、OEMINFO 布局、fastboot 版本可能不同，请只读检测 |
| 麒麟 710（如荣耀 8X） | hi6260 等 | ❌ 不支持 | 平台不同，脚本按 `ro.board.platform != hi3660` 直接拦截 |
| 麒麟 970 / 980 等 | 非 hi3660 | ❌ 不支持 | 同上 |
| EMUI 10+ / HarmonyOS 3+ / Android 10+ | SDK >= 29 | ❌ 不支持 | 脚本按 `ro.build.version.sdk <= 28` 拦截；这些系统通常已移除 `oem unlock` 或修复注入 |
| 安全补丁 >= 2024-06 | — | ❌ 不支持 | CVE-2024-31317 可能已修复；脚本按 `ro.build.version.security_patch` 拦截 |
| 已 root / 第三方 ROM（如 LineageOS） | — | ❌ 不适用 | 目标是原厂未解锁系统；第三方 ROM 没有原厂 HAL/设置链 |

## 自动检测判据

`python3 scripts/m5-unlock.py preflight` 纯 adb 只读检查以下项目（不注入、不写设备）：

1. `ro.product.device` / `ro.product.model` / `ro.build.display.id` / `ro.build.version.emui` / `hw_sc.build.platform.version`：识别是否已实测白名单底座——原厂 M5 8.4"（`HWSHT` + `SHT-AL09` / `SHT-W09`）+ HarmonyOS 2.0、M5 10.8"（`HWCMR09` + `CMR-AL09` / `CMR-W09`）+ EMUI 9.1，或华为 P10（`HWVTR` + `VTR-AL00`）+ EMUI 9.1；其余机型或版本会标为未实测（`UNTESTED_MODEL=1`），需手动传 `--allow-untested` / `--allow-untested-write`。
2. `ro.board.platform == hi3660`：只放行麒麟 960。
3. `ro.build.version.sdk <= 28` 且 `ro.build.version.release` 主版本 <= 9：拦截 EMUI 10+ / HarmonyOS 3+ / Android 10+。
4. `ro.build.version.security_patch < 2024-06-01`：补丁日期过新直接拒绝。**注意**：华为会 backport 安全补丁，补丁日期不是“漏洞存在”的充分条件；日期新不等于一定修了，日期旧也不保证没被厂商回移修复。真正的验证只有注入本身，所以其他机型默认只允许只读预检。
5. `ro.boot.flash.locked` 与 `ro.boot.verifiedbootstate`：若已解锁（`0` / `orange`）则提示无需执行。
6. `/dev/block/by-name/` 分区名：要求存在 `kernel`、`recovery_ramdisk`、`recovery_vendor`、`recovery_vbmeta`、`vbmeta`、`oeminfo`、`nvme`、`frp`、`misc`；若出现 `boot` / `recovery` / `super` 会给出警告（SHT-AL09 原厂布局没有这些分区）。
7. 未实测机型：`preflight` 可以跑并输出报告；`backup`（只读 HAL 注入）需 `--allow-untested`；`apply`（写入）需 `--allow-untested-write`。

`backup` 阶段（设备端注入只读）还会强制检查：

- `OEMINFO 95` 必须全零，或经三重 HAL 核验确认为从未写入的空槽（`UNINITIALIZED`，常见于未启用查找设备的欧版 EMUI 9.1）；非零或通信异常均直接中止。
- `OEMINFO 98` 必须能读到完整 512 字节。
- `NVE[315]` 尝试读 32 字节；读不出（非 UTF-8）会明确记录为 `UNREADABLE`，不会假装备份成功。

## 帮测：其他麒麟 960 机型 / EMUI 9.1

请只做**只读检测**，不要直接 `apply`：

```bash
# 1) 纯 adb 只读，零注入风险
python3 scripts/m5-unlock.py preflight -s <序列号>

# 2) 可选：只读 HAL 采集（会注入一次并自动清理 settings；有卡开机风险，先读 RECOVERY.md）
python3 scripts/m5-unlock.py backup -s <序列号> --allow-untested
```

Windows 用 `py -3 scripts\m5-unlock.py ...`。回报前请手动删掉输出里的 `adb_serial=` / `hw_serial=` 行。

回报时请提供（**不要**提供序列号、完整备份文件、解锁码或任何个人数据）：

- 机型/型号、`ro.build.display.id`、`ro.build.version.sdk`、`ro.board.platform`、安全补丁日期
- `/dev/block/by-name/` 关键分区列表（`kernel`/`recovery_ramdisk`/`oeminfo`/`nvme`/`frp`/`misc` 是否存在）
- `preflight` 的 `PREFLIGHT=` 结果行
- 如果跑了 `backup`：`OEMINFO 95` 是否全零、`OEMINFO 98` 是否 512 字节、`NVE[315]` 是 `OK` 还是 `UNREADABLE`、以及终端里备份摘要那几行

模板见 [../examples/report-template.txt](../examples/report-template.txt)。确认兼容后会在本表更新状态。
