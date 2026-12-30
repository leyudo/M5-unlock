#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.1
# Rights-Reserved: TDM reserved under EU 2019/790 Art. 4(3), subject to LICENSE
"""M5 Unlock — cross-platform (Windows / Linux / macOS) control script.

Pure Python 3 standard library; calls adb / fastboot directly (no Bash, no WSL,
no Git Bash).  Same commands and safety guards as the original shell version:

  preflight        read-only adb checks (no injection, no changes)
  backup           one read-only injection; backs up OEMINFO 95/98 and NVE[315]
  plan             generate a 16-char code with a UTF-8-safe SHA-256
  apply            write NVE[315] and OEMINFO[98] (requires backup + plan)
  unlock           reboot to fastboot and run `fastboot oem unlock <code>`
  verify           verify the unlocked state
  rollback98       restore OEMINFO[98] from backup (before unlocking)
  clean-settings   delete hidden_api_blacklist_exemptions and verify it is null
  status           show local backup/plan state

Safety rules baked in:
  * every write path requires OEMINFO 95 == 0 (Huawei account signed out and
    Find My Phone disabled); there is no code path that writes OEMINFO 95
  * backup is mandatory before plan/apply; apply re-checks OEMINFO 98 and
    NVE[315] against the backup hashes on the device before writing
  * one injection per boot (enforced with boot_id)
  * hidden_api_blacklist_exemptions is deleted on-device and from the host,
    then verified to read back as null/empty
  * unsupported platforms / SDK > 28 / patch >= 2024-06 / untested models are
    blocked by default

License: MITNC-1.1 (MIT + No Capture License 1.1), see LICENSE.
"""

from __future__ import annotations

import argparse
import hashlib
import locale
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

REPO_DIR = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = Path(__file__).resolve().parent

# Globals filled from CLI / device discovery.
ADB_BIN = None
FB_BIN = None
ADB_SERIAL = None
HW_SERIAL = None
STATE_KEY = None
STATE_DIR = None
DEV_STATE = None
DEX_FILE = None
TMP_DIR = None
ASSUME_YES = False
ALLOW_UNTESTED = False
ALLOW_UNTESTED_WRITE = False
ACCEPT_NVE_UNRECOVERABLE = False
OEMINFO98_MODE = "auto"  # 'auto', 'skip', or 'patch'
UI_LANG = "en"


def detect_lang(explicit: str | None = None) -> str:
    """Resolve UI language ('zh' or 'en'). Defaults to 'zh' on Chinese locales, 'en' elsewhere."""
    cand = (explicit or os.environ.get("M5_LANG") or "").strip().lower()
    if cand in ("zh", "zh-cn", "zh_cn", "cn", "chinese"):
        return "zh"
    if cand in ("en", "en-us", "en_us", "english"):
        return "en"
    for var in ("LC_ALL", "LC_MESSAGES", "LANG", "LANGUAGE"):
        val = os.environ.get(var, "").strip().lower()
        if val:
            if val.startswith("zh") or "chinese" in val:
                return "zh"
            if val not in ("c", "posix", "c.utf-8", "c.utf8"):
                return "en"
    try:
        loc = locale.getlocale()[0] or ""
        if loc.lower().startswith("zh") or "chinese" in loc.lower():
            return "zh"
    except Exception:
        pass
    return "en"


def t(zh: str, en: str) -> str:
    return zh if UI_LANG == "zh" else en


# ------------------------------------------------------------------ output

def info(msg: str) -> None:
    print(f"[*] {msg}", flush=True)


def ok(msg: str) -> None:
    print(f"[+] {msg}", flush=True)


def warn(msg: str) -> None:
    print(f"[!] {msg}", file=sys.stderr, flush=True)


def err(msg: str) -> None:
    print(f"[x] {msg}", file=sys.stderr, flush=True)


def die(msg: str, code: int = 1):
    err(msg)
    raise SystemExit(code)


# ------------------------------------------------------------- subprocess

def run_cmd(cmd, timeout=None):
    """Run a command list; return (rc, stdout, stderr) as decoded text."""
    try:
        p = subprocess.run(
            [str(x) for x in cmd],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
        )
    except FileNotFoundError:
        die(t(
            f"找不到可执行文件：{cmd[0]}。请安装 Android platform-tools 并把 adb/fastboot 加入 PATH，"
            f"或用环境变量 ADB=/path/to/adb、FASTBOOT=/path/to/fastboot 指定。",
            f"Executable not found: {cmd[0]}. Install Android platform-tools and add adb/fastboot to PATH, "
            f"or set ADB=/path/to/adb and FASTBOOT=/path/to/fastboot.",
        ))
    except subprocess.TimeoutExpired:
        return 124, "", "timeout"
    except OSError as e:
        die(t(f"无法执行 {cmd[0]}：{e}", f"Failed to execute {cmd[0]}: {e}"))
    return (p.returncode,
            p.stdout.decode("utf-8", "replace"),
            p.stderr.decode("utf-8", "replace"))


def get_adb():
    global ADB_BIN
    if ADB_BIN is None:
        ADB_BIN = os.environ.get("ADB") or shutil.which("adb")
    if not ADB_BIN:
        die(t(
            "未找到 adb。请安装 Android platform-tools 并把 adb 加入 PATH，"
            "或设置环境变量 ADB=/path/to/adb（Windows 为 adb.exe）。",
            "adb not found. Install Android platform-tools and add adb to PATH, "
            "or set ADB=/path/to/adb (adb.exe on Windows).",
        ))
    return ADB_BIN


def get_fastboot():
    global FB_BIN
    if FB_BIN is None:
        FB_BIN = os.environ.get("FASTBOOT") or shutil.which("fastboot")
    if not FB_BIN:
        die(t(
            "未找到 fastboot。请安装 Android platform-tools 并把 fastboot 加入 PATH，"
            "或设置环境变量 FASTBOOT=/path/to/fastboot（Windows 为 fastboot.exe）。",
            "fastboot not found. Install Android platform-tools and add fastboot to PATH, "
            "or set FASTBOOT=/path/to/fastboot (fastboot.exe on Windows).",
        ))
    return FB_BIN


def adb(*args, timeout=None):
    return run_cmd([get_adb(), "-s", ADB_SERIAL, *args], timeout=timeout)


def adb_out(*args):
    rc, out, errout = adb(*args)
    return out.strip()


def fb(*args, timeout=None):
    return run_cmd([get_fastboot(), "-s", HW_SERIAL, *args], timeout=timeout)


def list_adb_devices():
    if not (os.environ.get("ADB") or shutil.which("adb")):
        return []
    rc, out, _ = run_cmd([get_adb(), "devices"])
    devs = []
    for line in out.splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 2 and parts[1] == "device":
            devs.append(parts[0])
    return devs


def list_fastboot_devices():
    if not (os.environ.get("FASTBOOT") or shutil.which("fastboot")):
        return []
    rc, out, _ = run_cmd([get_fastboot(), "devices"])
    devs = []
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 2 and "fastboot" in parts[1]:
            devs.append(parts[0])
    return devs


# ---------------------------------------------------------------- helpers

def sanitize(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]", "_", s)


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def chmod_private(path, mode=0o600):
    try:
        os.chmod(path, mode)
    except OSError:
        pass


def write_text_lf(path, text: str, mode=None):
    path = Path(path)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    if mode is not None:
        chmod_private(path, mode)


def kv_get(path, key: str) -> str:
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.rstrip("\r\n")
                if line.startswith(key + "="):
                    return line.split("=", 1)[1]
    except OSError:
        pass
    return ""


def parse_kv(text: str) -> dict:
    d = {}
    for line in text.splitlines():
        line = line.rstrip("\r")
        if "=" in line:
            k, v = line.split("=", 1)
            if k not in d:
                d[k] = v
    return d


def utf8_roundtrip_safe(b: bytes) -> bool:
    """Strict check matching gen-code.py and M5Unlock.utf8RoundTripSafe()."""
    if len(b) != 32:
        return False
    i = 0
    n = len(b)
    while i < n:
        c = b[i]
        if c == 0:
            return False
        if 0x01 <= c <= 0x7F:
            k = 1
        elif 0xC2 <= c <= 0xDF:
            k = 2
        elif 0xE0 <= c <= 0xEF:
            k = 3
        else:
            return False
        if i + k > n:
            return False
        for j in range(1, k):
            if not (0x80 <= b[i + j] <= 0xBF):
                return False
        if k == 3:
            b1 = b[i + 1]
            if c == 0xE0 and b1 < 0xA0:
                return False
            if c == 0xED and b1 >= 0xA0:
                return False
        i += k
    try:
        return b.decode("utf-8").encode("utf-8") == b
    except UnicodeError:
        return False


def cli_cmd(subcmd: str, extra_flags=None, include_serial: bool = True) -> str:
    py = "py -3" if os.name == "nt" else "python3"
    script = r"scripts\m5-unlock.py" if os.name == "nt" else "scripts/m5-unlock.py"
    parts = [py, script, subcmd]
    serial = ADB_SERIAL or HW_SERIAL
    if include_serial and serial:
        parts.extend(["-s", serial])
    if extra_flags:
        parts.extend(extra_flags)
    return " ".join(parts)


def is_harmonyos2(harmony: str, display: str, hw_display: str, base_ver: str) -> bool:
    return (
        harmony.startswith("2.")
        or any(re.search(r"(?:^|[^0-9])2\.0\.", v) for v in (display, hw_display, base_ver))
    )


def detect_firmware_region(harmony: str, display: str, hw_display: str, base_ver: str) -> str:
    """Classify stock firmware as 'cn', 'overseas', or 'unknown' from build strings."""
    if is_harmonyos2(harmony, display, hw_display, base_ver):
        return "cn"
    texts = [v for v in (display, hw_display, base_ver) if v]
    joined = " ".join(texts)
    has_ovs = bool(re.search(r"-OVS\b", joined, re.I))
    has_chn = bool(re.search(r"-CHN\b", joined, re.I))
    cust_codes = {
        c.upper()
        for c in re.findall(r"\((C\d{2,3})(?:E\d+|R\d+|P\d+|\))", joined, re.I)
    }
    cn_cust = {"C00", "C01", "C17", "C92", "C786"}
    has_cn_cust = bool(cust_codes & cn_cust)
    has_ovs_cust = bool(cust_codes - cn_cust)
    if has_ovs and not has_chn and not has_cn_cust:
        return "overseas"
    if (has_chn or has_cn_cust) and not has_ovs and not has_ovs_cust:
        return "cn"
    if has_ovs_cust and not has_cn_cust and not has_chn:
        return "overseas"
    return "unknown"


def decide_oeminfo98_mode(
    requested_mode: str,
    *,
    oem_unlock_allowed: str = "",
    oeminfo95_status: str = "",
    region: str = "unknown",
    is_hos2: bool = False,
) -> tuple[bool, str, str]:
    """Return (skip_oeminfo98, reason_zh, reason_en) for `apply`."""
    if requested_mode == "skip":
        return (
            True,
            "已指定跳过 OEMINFO[98]（仅写 NVE[315]）",
            "skip requested (NVE[315] only)",
        )
    if requested_mode == "patch":
        return (
            False,
            "已指定写入 OEMINFO[98]（写入 NVE[315] + OEMINFO[98]）",
            "patch requested (NVE[315] + OEMINFO[98])",
        )
    # Automatic selection based on verified device/firmware signals.
    if oem_unlock_allowed == "1":
        return (
            True,
            "检测到 sys.oem_unlock_allowed=1（已开启 OEM 解锁），仅写 NVE[315]",
            "sys.oem_unlock_allowed=1 detected (OEM unlocking enabled); writing NVE[315] only",
        )
    if oeminfo95_status == "UNINITIALIZED" and not is_hos2:
        return (
            True,
            "OEMINFO 95 为已核验未初始化空槽（典型海外 EMUI 9.1），优先仅写 NVE[315]",
            "verified uninitialized OEMINFO 95 slot (typical overseas EMUI 9.1); writing NVE[315] only first",
        )
    if region == "overseas" and not is_hos2:
        return (
            True,
            "检测到海外 EMUI 9.1 固件，优先仅写 NVE[315]（不动 OEMINFO[98]）",
            "overseas EMUI 9.1 firmware detected; writing NVE[315] only first (OEMINFO[98] untouched)",
        )
    if is_hos2 or region == "cn":
        return (
            False,
            "检测到国行底座（HarmonyOS 2.0 / C00 EMUI 9.1），需要写入 NVE[315] + OEMINFO[98]",
            "CN stock firmware (HarmonyOS 2.0 / C00 EMUI 9.1) detected; writing NVE[315] + OEMINFO[98]",
        )
    return (
        True,
        "未识别到国行特征，按最小改动原则先只写 NVE[315]（若 unlock 遇 FRP Lock 再补写 OEMINFO[98]）",
        "firmware region unknown; defaulting to NVE[315]-only first (can patch OEMINFO[98] later if fastboot reports FRP Lock)",
    )


def confirm_yes(prompt: str):
    if ASSUME_YES:
        return
    try:
        ans = input(prompt)
    except EOFError:
        ans = ""
    if ans != "YES":
        die(t("已取消（需要完整输入大写 YES）。", "Aborted (must type uppercase YES)."))


# ------------------------------------------------------- device / state

def default_state_dir() -> Path:
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home())
        return Path(base) / "m5-unlock"
    xdg = os.environ.get("XDG_STATE_HOME")
    if xdg:
        return Path(xdg) / "m5-unlock"
    return Path.home() / ".local" / "state" / "m5-unlock"


def resolve_adb_device():
    global ADB_SERIAL, HW_SERIAL, STATE_KEY
    if not (os.environ.get("ADB") or shutil.which("adb")):
        get_adb()  # die with a clear "adb not found" message
    if not ADB_SERIAL:
        devs = list_adb_devices()
        if not devs:
            die(t(
                "未发现处于 adb 模式的设备。请连接设备并打开 USB 调试（或先运行 adb devices 检查）。",
                "No adb device found. Connect the device with USB debugging enabled (check `adb devices`).",
            ))
        if len(devs) > 1:
            err(t("发现多台 adb 设备：", "Multiple adb devices found:"))
            for d in devs:
                print(f"    {d}", file=sys.stderr)
            die(t(
                "请用 -s <序列号> 指定目标设备，避免误操作。",
                "Specify the target device with -s <serial> to avoid touching the wrong device.",
            ))
        ADB_SERIAL = devs[0]
    rc, out, errout = adb("get-state")
    st = out.strip()
    if st != "device":
        die(t(
            f"设备 {ADB_SERIAL} 不在 adb device 状态（当前：{st or '无响应'}）。",
            f"Device {ADB_SERIAL} is not in adb 'device' state (current: {st or 'no response'}).",
        ))

    hw = adb_out("shell", "getprop", "ro.serialno")
    if not hw or ":" in hw:
        hw = adb_out("shell", "getprop", "ro.boot.serialno")
    if not hw or ":" in hw:
        hw = ADB_SERIAL
    HW_SERIAL = hw
    STATE_KEY = sanitize(HW_SERIAL)


def resolve_fastboot_device():
    global HW_SERIAL, STATE_KEY
    devs = list_fastboot_devices()
    if HW_SERIAL and HW_SERIAL in devs:
        return
    if ADB_SERIAL and ":" not in ADB_SERIAL and ADB_SERIAL in devs:
        HW_SERIAL = ADB_SERIAL
        STATE_KEY = sanitize(HW_SERIAL)
        return
    if len(devs) == 1:
        HW_SERIAL = devs[0]
        STATE_KEY = sanitize(HW_SERIAL)
        return
    if not devs:
        die(t(
            "未发现 fastboot 设备。请确认设备已进入 bootloader（音量下 + 电源）。",
            "No fastboot device found. Boot the device into bootloader (Vol- + Power).",
        ))
    err(t("发现多台 fastboot 设备：", "Multiple fastboot devices found:"))
    for d in devs:
        print(f"    {d}", file=sys.stderr)
    die(t("请用 -s <序列号> 指定目标设备。", "Specify the target device with -s <serial>."))


def ensure_state_dirs():
    global DEV_STATE
    if STATE_DIR is None:
        die(t("内部错误：STATE_DIR 未初始化", "Internal error: STATE_DIR is not initialized."))
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    chmod_private(STATE_DIR, 0o700)
    DEV_STATE = STATE_DIR / STATE_KEY
    DEV_STATE.mkdir(parents=True, exist_ok=True)
    chmod_private(DEV_STATE, 0o700)


def latest_backup_dir():
    if not DEV_STATE:
        return None
    f = DEV_STATE / "latest_backup"
    if not f.exists():
        return None
    name = f.read_text(encoding="utf-8", errors="replace").strip()
    d = DEV_STATE / name
    return d if d.is_dir() else None


def prop(key: str) -> str:
    return adb_out("shell", "getprop", key)


# -------------------------------------------------------------- injection

def ensure_dex(dex_arg=None):
    global DEX_FILE
    if dex_arg:
        p = Path(dex_arg).expanduser()
        if not p.is_file():
            die(t(f"指定的 dex 不存在：{p}", f"Specified dex file does not exist: {p}"))
        DEX_FILE = p
        return
    candidates = [REPO_DIR / "build" / "m5unlock.dex",
                  REPO_DIR / "prebuilt" / "m5unlock.dex"]
    for p in candidates:
        if p.is_file() and p.stat().st_size > 0:
            DEX_FILE = p
            return
    die(t(
        "未找到设备端 payload（prebuilt/m5unlock.dex 或 build/m5unlock.dex）。"
        "请运行 `python scripts/build_dex.py` 重新编译，或用 --dex 指定文件。",
        "Device payload not found (prebuilt/m5unlock.dex or build/m5unlock.dex). "
        "Run `python scripts/build_dex.py` to rebuild, or pass --dex <file>.",
    ))


def make_payload(dev_cmd: str) -> str:
    if "\n" in dev_cmd or "\r" in dev_cmd:
        raise ValueError("device command must be single-line")
    raw = [
        "--setuid=1000",
        "--setgid=1000",
        "--setgroups=3003",
        "--runtime-args",
        "--seinfo=platform",
        "--runtime-flags=1",
        "--nice-name=m5unlock",
        "--invoke-with",
        dev_cmd + " #",
    ]
    return "LClass1;->method1(\n" + "\n".join([str(len(raw))] + raw)


def clean_settings_host() -> bool:
    for _ in range(5):
        adb("shell", "settings", "delete", "global", "hidden_api_blacklist_exemptions")
        rc, out, _ = adb("shell", "settings", "get", "global", "hidden_api_blacklist_exemptions")
        val = out.strip()
        if val in ("", "null"):
            return True
        time.sleep(1)
    return False


def inject_and_collect(subcmd: str, args_list, dex_arg=None):
    """Run one M5Unlock subcommand in system_app via CVE-2024-31317.

    Returns the captured device output as text, or None on failure.
    Enforces one injection per boot and always attempts settings cleanup.
    """
    ensure_dex(dex_arg)
    boot_id = adb_out("shell", "cat", "/proc/sys/kernel/random/boot_id")
    if not boot_id:
        die(t("读取 boot_id 失败，设备可能已断开。", "Failed to read boot_id; the device may have disconnected."))

    last_file = DEV_STATE / "last_inject_boot_id"
    last = last_file.read_text(encoding="utf-8", errors="replace").strip() if last_file.exists() else ""
    if last and last == boot_id:
        die(t(
            "本次开机已经注入过一次（一个 boot 只有一次注入机会）。"
            f"请先重启设备：{os.path.basename(get_adb())} -s {ADB_SERIAL} reboot，等开机后再运行。",
            "Already injected once during this boot (only one injection is allowed per boot). "
            f"Reboot first: `{os.path.basename(get_adb())} -s {ADB_SERIAL} reboot`, then re-run after boot.",
        ))

    tag = f"{int(time.time())}_{os.getpid()}"
    outfile = f"m5out_{tag}.txt"
    remote_payload = f"/data/local/tmp/m5_payload_{tag}.txt"
    remote_trigger = f"/data/local/tmp/m5_inject_{tag}.sh"
    remote_out = f"/data/anr/{outfile}"
    remote_tmp = remote_out + ".tmp"
    local_out = Path(TMP_DIR) / outfile

    args_str = " ".join([subcmd] + [str(a) for a in args_list])
    # Run the dex into .tmp, chmod 644 and atomically move into place, then
    # best-effort delete the injected setting before returning.
    dev_cmd = (
        "cd /data/local/tmp && CLASSPATH=/data/local/tmp/m5unlock.dex "
        f"/system/bin/app_process /system/bin M5Unlock {args_str} > {remote_tmp} 2>&1; "
        f"/system/bin/chmod 644 {remote_tmp} 2>/dev/null; "
        f"/system/bin/mv {remote_tmp} {remote_out} 2>/dev/null; "
        "/system/bin/settings delete global hidden_api_blacklist_exemptions >/dev/null 2>&1"
    )
    local_payload = Path(TMP_DIR) / f"payload_{tag}.txt"
    write_text_lf(local_payload, make_payload(dev_cmd))

    # Device-side trigger script: pushed as a file with LF endings, so Windows
    # quoting never has to survive adb.exe -> device sh.
    trigger = "\n".join([
        "#!/system/bin/sh",
        "settings delete global hidden_api_blacklist_exemptions",
        "am force-stop com.android.settings",
        "settings put global hidden_api_blacklist_exemptions warm1",
        "sleep 1",
        f'settings put global hidden_api_blacklist_exemptions "$(cat {remote_payload})"',
        "sleep 1",
        "am start -a android.settings.SETTINGS",
    ]) + "\n"
    local_trigger = Path(TMP_DIR) / f"trigger_{tag}.sh"
    write_text_lf(local_trigger, trigger)

    info(t("推送 payload 与 dex 到设备 ...", "Pushing payload and dex to device ..."))
    rc, _, e = adb("push", str(DEX_FILE), "/data/local/tmp/m5unlock.dex")
    if rc != 0:
        die(t(f"推送 dex 失败：{e.strip()}", f"Failed to push dex: {e.strip()}"))
    adb("shell", "chmod", "644", "/data/local/tmp/m5unlock.dex")
    rc, _, e = adb("push", str(local_payload), remote_payload)
    if rc != 0:
        die(t(f"推送 payload 失败：{e.strip()}", f"Failed to push payload: {e.strip()}"))
    adb("shell", "chmod", "644", remote_payload)
    rc, _, e = adb("push", str(local_trigger), remote_trigger)
    if rc != 0:
        die(t(f"推送触发脚本失败：{e.strip()}", f"Failed to push trigger script: {e.strip()}"))
    adb("shell", "chmod", "644", remote_trigger)

    cur = adb_out("shell", "settings", "get", "global", "hidden_api_blacklist_exemptions")
    if cur and cur != "null":
        warn(t(
            "检测到残留的 hidden_api_blacklist_exemptions，先清理 ...",
            "Leftover hidden_api_blacklist_exemptions detected; cleaning up first ...",
        ))
        if not clean_settings_host():
            die(t(
                "无法清理残留的 hidden_api_blacklist_exemptions；为避免卡开机，已中止。请手动检查后再试。",
                "Failed to clear leftover hidden_api_blacklist_exemptions; aborting to avoid boot issues. Clean it manually first.",
            ))

    info(t("注入（CVE-2024-31317）... 本次开机仅此一次", "Injecting (CVE-2024-31317) ... one shot per boot"))
    # The injection opportunity is consumed as soon as the payload is accepted.
    write_text_lf(last_file, boot_id, 0o600)
    adb("shell", "sh", remote_trigger)

    wait_secs = int(os.environ.get("INJECT_WAIT", "45"))
    waited = 0
    got = False
    while waited < wait_secs:
        rc, out, _ = adb("shell", f"test -f {remote_out} && echo YES")
        if "YES" in out:
            got = True
            break
        time.sleep(1)
        waited += 1

    clean_ok = clean_settings_host()
    adb("shell", "rm", "-f", remote_payload, remote_trigger)
    if got:
        adb("pull", remote_out, str(local_out))
        adb("shell", "rm", "-f", remote_out, remote_tmp)

    if not clean_ok:
        err("================================================================")
        err(t(
            "严重：hidden_api_blacklist_exemptions 未能清理！",
            "CRITICAL: failed to clear hidden_api_blacklist_exemptions!",
        ))
        err(t(
            "重启前必须手动清理，否则设备可能卡在开机动画：",
            "You MUST clear it manually before rebooting, or the device may hang on boot animation:",
        ))
        err(f"  {os.path.basename(get_adb())} -s {ADB_SERIAL} shell settings delete global hidden_api_blacklist_exemptions")
        err(f"  {os.path.basename(get_adb())} -s {ADB_SERIAL} shell settings get global hidden_api_blacklist_exemptions   # {t('必须是 null', 'must return null')}")
        err(t(
            "若无法清理，请先阅读 docs/RECOVERY.md，不要重启。",
            "If it still cannot be cleared, read docs/RECOVERY.md before rebooting.",
        ))
        err("================================================================")
        return None

    if not got or not local_out.exists() or local_out.stat().st_size == 0:
        err(t(
            f"未在 {wait_secs} 秒内获取到设备输出（{remote_out}）。",
            f"No device output received within {wait_secs}s ({remote_out}).",
        ))
        err(t(
            "可能原因：系统已修复 CVE-2024-31317、HAL 不可用，或设备已断开。",
            "Possible causes: CVE-2024-31317 is patched, HAL unavailable, or device disconnected.",
        ))
        err(t(
            "hidden_api_blacklist_exemptions 已清理。建议重启设备后重试。",
            "hidden_api_blacklist_exemptions has been cleared. Reboot the device before retrying.",
        ))
        return None
    return local_out.read_text(encoding="utf-8", errors="replace")


# -------------------------------------------------------------- preflight

def do_preflight():
    device = prop("ro.product.device")
    model = prop("ro.product.model")
    platform = prop("ro.board.platform")
    sdk = prop("ro.build.version.sdk")
    release = prop("ro.build.version.release")
    patch = prop("ro.build.version.security_patch")
    display = prop("ro.build.display.id")
    hw_display = prop("ro.huawei.build.display.id")
    base_ver = prop("ro.comp.hl.product_base_version")
    emui = prop("ro.build.version.emui")
    harmony = prop("hw_sc.build.platform.version") or prop("ro.build.version.harmony")
    boot_locked = prop("ro.boot.flash.locked")
    vbstate = prop("ro.boot.verifiedbootstate")
    oem_unlock_supported = prop("ro.oem_unlock_supported")
    oem_unlock_allowed = prop("sys.oem_unlock_allowed")
    region = detect_firmware_region(harmony, display, hw_display, base_ver)
    rc, out, _ = adb("shell", "ls", "/dev/block/by-name/")
    partitions = set(out.replace("\r", "").split())

    lines = [
        "== M5 Unlock preflight ==",
        f"adb_serial={ADB_SERIAL}",
        f"hw_serial={HW_SERIAL}",
        f"device={device}",
        f"model={model}",
        f"platform={platform}",
        f"android_release={release}",
        f"sdk={sdk}",
        f"display_id={display}",
    ]
    if hw_display:
        lines.append(f"hw_display_id={hw_display}")
    if base_ver:
        lines.append(f"product_base_version={base_ver}")
    lines.extend([
        f"emui={emui}",
        f"harmony={harmony}",
        f"firmware_region={region}",
        f"security_patch={patch}",
        f"flash_locked={boot_locked}",
        f"verifiedbootstate={vbstate}",
    ])
    if oem_unlock_supported:
        lines.append(f"oem_unlock_supported={oem_unlock_supported}")
    if oem_unlock_allowed:
        lines.append(f"oem_unlock_allowed={oem_unlock_allowed}")

    if boot_locked == "0" or vbstate in ("orange", "yellow"):
        lines.append(t(
            f"[!] 设备已经解锁（flash.locked={boot_locked}, verifiedbootstate={vbstate}），无需运行解锁流程。",
            f"[!] Device is already unlocked (flash.locked={boot_locked}, verifiedbootstate={vbstate}); no need to run unlock.",
        ))
        lines.append("PREFLIGHT=ALREADY_UNLOCKED")
        return 2, "\n".join(lines)

    fail = False
    untested = False
    if platform != "hi3660":
        lines.append(t(
            f"[x] 不支持的平台：{platform}。本工具只适用于麒麟 960（hi3660）。麒麟 710/970/980 等平台不支持。",
            f"[x] Unsupported platform: {platform}. Only Kirin 960 (hi3660) is supported (Kirin 710/970/980 are not).",
        ))
        fail = True
    if not (sdk.isdigit() and int(sdk) <= 28):
        lines.append(t(
            f"[x] Android SDK={sdk}（需要 <= 28）。EMUI 10+ / HarmonyOS 3+ / 第三方 ROM 不支持。",
            f"[x] Android SDK={sdk} (requires <= 28). EMUI 10+ / HarmonyOS 3+ / custom ROMs are not supported.",
        ))
        fail = True
    major = release.split(".")[0]
    if not (major.isdigit() and int(major) <= 9):
        lines.append(t(
            f"[x] Android 版本 {release} 不受支持（需要 Android 9 或更低）。",
            f"[x] Android release {release} is not supported (requires Android 9 or lower).",
        ))
        fail = True
    joined = f" {display} {hw_display} {base_ver} {emui} {harmony} "
    bad_markers = ["EmotionUI_10", "EmotionUI_11", "EmotionUI_12", "EmotionUI_13",
                   "MagicOS", "HarmonyOS_3", "HarmonyOS_4", "HarmonyOS 3", "HarmonyOS 4"]
    if any(m in joined for m in bad_markers):
        lines.append(t(
            f"[x] 检测到 EMUI 10+ / HarmonyOS 3+ 特征（display={display} hw_display={hw_display} emui={emui} harmony={harmony}）。不支持。",
            f"[x] Detected EMUI 10+ / HarmonyOS 3+ markers (display={display} hw_display={hw_display} emui={emui} harmony={harmony}). Unsupported.",
        ))
        fail = True
    m = re.match(r"^(\d+)\.", harmony)
    if m and int(m.group(1)) >= 3:
        lines.append(t(
            f"[x] 检测到 HarmonyOS {harmony}（需要 HarmonyOS 2.x 或 EMUI 9.x）。不支持。",
            f"[x] Detected HarmonyOS {harmony} (requires HarmonyOS 2.x or EMUI 9.x). Unsupported.",
        ))
        fail = True

    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})$", patch)
    if m:
        p = int(m.group(1) + m.group(2) + m.group(3))
        if p >= 20240601:
            lines.append(t(
                f"[x] 安全补丁日期 {patch} >= 2024-06：CVE-2024-31317 可能已修复，不支持。",
                f"[x] Security patch {patch} >= 2024-06: CVE-2024-31317 is likely patched. Unsupported.",
            ))
            fail = True
    else:
        lines.append(t(
            f"[!] 无法读取安全补丁日期（'{patch}'），仅作警告。",
            f"[!] Could not parse security patch date ('{patch}'); warning only.",
        ))

    if not partitions:
        lines.append(t(
            "[x] 无法列举 /dev/block/by-name/（可能权限受限或分区路径不同）。",
            "[x] Failed to list /dev/block/by-name/ (permission denied or different layout).",
        ))
        fail = True
    else:
        missing = False
        for p in ["kernel", "recovery_ramdisk", "recovery_vendor", "recovery_vbmeta",
                  "vbmeta", "oeminfo", "nvme", "frp", "misc"]:
            if p not in partitions:
                lines.append(t(
                    f"[x] 缺少分区：{p}（分区名不符合本方案预期）",
                    f"[x] Missing expected partition: {p}",
                ))
                missing = True
        if missing:
            fail = True
        else:
            lines.append("partitions=ok")
        for p in ["boot", "recovery", "super"]:
            if p in partitions:
                lines.append(t(
                    f"[!] 检测到分区 {p}（M5 8.4\" 原厂布局通常没有该分区，请确认机型）。",
                    f"[!] Unexpected partition '{p}' present (stock M5 8.4\" layout normally lacks this; verify model).",
                ))

    is_hos2 = is_harmonyos2(harmony, display, hw_display, base_ver)
    is_emui91 = (
        emui.startswith("EmotionUI_9.1")
        or any(re.search(r"(?:^|[^0-9])9\.1\.", v) for v in (display, hw_display, base_ver))
    )
    if device == "HWSHT" and model in ("SHT-AL09", "SHT-W09") and is_hos2:
        lines.append(t(
            f"tested_model=yes ({model} / HWSHT, 端到端实测系列 HarmonyOS 2.0)",
            f"tested_model=yes ({model} / HWSHT, end-to-end tested on HarmonyOS 2.0)",
        ))
    elif device == "HWCMR09" and model in ("CMR-AL09", "CMR-W09") and is_emui91:
        lines.append(t(
            f"tested_model=yes ({model} / HWCMR09, 端到端实测 EMUI 9.1)",
            f"tested_model=yes ({model} / HWCMR09, end-to-end tested on EMUI 9.1)",
        ))
    elif device == "HWVTR" and model == "VTR-AL00" and is_emui91:
        lines.append(t(
            f"tested_model=yes ({model} / HWVTR, 端到端实测 EMUI 9.1)",
            f"tested_model=yes ({model} / HWVTR, end-to-end tested on EMUI 9.1)",
        ))
    else:
        lines.append(t(
            "tested_model=no (仅原厂 SHT-AL09 / SHT-W09 + HarmonyOS 2.0 及 CMR-AL09 / CMR-W09 / VTR-AL00 + EMUI 9.1 实测；其余机型或版本属于未实测范围)",
            "tested_model=no (only stock SHT-AL09 / SHT-W09 on HarmonyOS 2.0 and CMR-AL09 / CMR-W09 / VTR-AL00 on EMUI 9.1 are tested; other models/versions are untested)",
        ))
        untested = True

    if fail:
        lines.append("PREFLIGHT=FAIL")
        return 1, "\n".join(lines)
    lines.append("PREFLIGHT=PASS")
    if untested:
        lines.append("UNTESTED_MODEL=1")
    return 0, "\n".join(lines)


def run_preflight_saved():
    rc, report = do_preflight()
    print(report, flush=True)
    write_text_lf(DEV_STATE / "preflight.txt", report + "\n", 0o600)
    return rc, report


# --------------------------------------------------------------- commands

def cmd_preflight(args):
    resolve_adb_device()
    ensure_state_dirs()
    rc, _ = run_preflight_saved()
    return rc


def cmd_backup(args):
    resolve_adb_device()
    ensure_state_dirs()
    rc, report = run_preflight_saved()
    if rc == 2:
        die(t("设备已经解锁，无需备份解锁流程。", "Device is already unlocked; backup is not needed."))
    if rc != 0:
        die(t("只读预检未通过，已中止。", "Read-only preflight failed; aborted."))
    if "UNTESTED_MODEL=1" in report and not ALLOW_UNTESTED:
        die(t(
            "未实测机型。只读预检已完成；如要参与只读 HAL 数据采集，请加 --allow-untested（仍有注入风险）。",
            "Untested model. Preflight passed; re-run with --allow-untested for read-only HAL capture (still uses one injection).",
        ))

    info(t(
        "开始只读 HAL 读取（会消耗本次开机的唯一一次注入机会）...",
        "Starting read-only HAL capture (consumes this boot's single injection) ...",
    ))
    out = inject_and_collect("readall", [], dex_arg=args.dex)
    if out is None:
        return 1
    kv = parse_kv(out)

    hal_iface = kv.get("HAL_IFACE", "")
    v95status = kv.get("OEMINFO95_STATUS", "")
    v95 = kv.get("OEMINFO95_HEX", "")
    v95probe = kv.get("OEMINFO95_PROBE", "")
    v98len = kv.get("OEMINFO98_LEN", "")
    v98head4 = kv.get("OEMINFO98_HEAD4", "")
    v98hex = kv.get("OEMINFO98_HEX", "")
    v98sha = kv.get("OEMINFO98_SHA256", "")
    v98err = kv.get("OEMINFO98_ERROR", "")
    n315status = kv.get("NVE315_STATUS", "")
    n315hex = kv.get("NVE315_HEX", "")
    n315len = kv.get("NVE315_LEN", "")
    n315err = kv.get("NVE315_ERROR", "")
    boot_id = kv.get("BOOT_ID") or adb_out("shell", "cat", "/proc/sys/kernel/random/boot_id")

    # Backward compatibility with older dex builds that omit OEMINFO95_STATUS.
    if not v95status:
        if v95:
            v95status = "ZERO" if re.fullmatch(r"0+", v95) else "NONZERO"
        else:
            v95status = "ERROR"

    if v95status == "NONZERO" or (v95 and not re.fullmatch(r"0+", v95)):
        err(t(
            f"OEMINFO 95 = {v95}（非 0）：设备仍处于“查找设备/华为账号”状态。",
            f"OEMINFO 95 = {v95} (non-zero): Find My Phone / Huawei Account is still active.",
        ))
        err(t(
            "请先在设备上退出华为账号并关闭“查找设备”，再重新运行 backup。",
            "Sign out of your Huawei Account and turn off Find My Phone on the device, then re-run backup.",
        ))
        err(t(
            "本工具不会、也不能绕过账号锁。",
            "This tool does not and cannot bypass account / activation locks.",
        ))
        return 1
    if v95status not in ("ZERO", "UNINITIALIZED"):
        err(t(
            f"读取 OEMINFO 95 失败：{kv.get('OEMINFO95_ERROR', '')}",
            f"Failed to read OEMINFO 95: {kv.get('OEMINFO95_ERROR', '')}",
        ))
        if hal_iface:
            err(f"  HAL_IFACE      : {hal_iface}")
        if v95probe:
            err(f"  OEMINFO 95 PROBE: {v95probe}")
        if v98len or v98err:
            err(f"  OEMINFO 98     : len={v98len or '0'} head4={v98head4 or 'none'} err={v98err or 'none'}")
        if n315status or n315err:
            err(f"  NVE[315]       : status={n315status} len={n315len or '0'} err={n315err or 'none'}")
        if kv.get("EXCEPTION"):
            err(f"  EXCEPTION      : {kv.get('EXCEPTION')}")
        err(t(
            "请确认 HAL 可用后重试（若是未实测机型/EMUI 9.1，可把以上诊断信息反馈给作者）。",
            "Verify HAL availability and retry (for untested models / EMUI 9.1, please share the diagnostic lines above).",
        ))
        return 1
    if v95status == "ZERO" and (not v95 or not re.fullmatch(r"0+", v95)):
        err(t("OEMINFO 95 校验异常。已中止。", "Unexpected OEMINFO 95 data. Aborted."))
        return 1
    if v98len != "512" or len(v98hex) != 1024:
        err(t(
            f"OEMINFO 98 读取异常（len={v98len} hex_len={len(v98hex)}）。已中止。",
            f"Unexpected OEMINFO 98 read (len={v98len} hex_len={len(v98hex)} err={v98err}). Aborted.",
        ))
        return 1
    try:
        calc98 = sha256_hex(bytes.fromhex(v98hex))
    except ValueError:
        err(t("OEMINFO 98 十六进制数据非法。已中止。", "Invalid hex data in OEMINFO 98. Aborted."))
        return 1
    if calc98 != v98sha:
        err(t(
            f"OEMINFO 98 自校验失败（{calc98} != {v98sha}）。已中止。",
            f"OEMINFO 98 checksum mismatch ({calc98} != {v98sha}). Aborted.",
        ))
        return 1

    if n315status == "OK":
        if len(n315hex) != 64:
            warn(t(
                f"NVE[315] 读取长度异常（hex_len={len(n315hex)}, len={n315len}），按不可读记录。",
                f"Unexpected NVE[315] length (hex_len={len(n315hex)}, len={n315len}); recording as unreadable.",
            ))
            n315status = "UNREADABLE"
            n315err = f"unexpected length {len(n315hex)}"
            n315hex = ""
    else:
        n315status = "UNREADABLE"

    bdir = DEV_STATE / ("backup-" + datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S"))
    bdir.mkdir(parents=True, exist_ok=True)
    chmod_private(bdir, 0o700)
    if v95status == "ZERO":
        write_text_lf(bdir / "oeminfo95.hex", v95, 0o600)
    else:
        write_text_lf(bdir / "oeminfo95.uninitialized", v95probe or "uninitialized", 0o600)
    with open(bdir / "oeminfo98.bin", "wb") as f:
        f.write(bytes.fromhex(v98hex))
    chmod_private(bdir / "oeminfo98.bin", 0o600)
    write_text_lf(bdir / "oeminfo98.hex", v98hex, 0o600)
    if n315status == "OK":
        write_text_lf(bdir / "nve315.hex", n315hex, 0o600)
    else:
        write_text_lf(bdir / "nve315.unreadable", n315err or "unreadable", 0o600)
    write_text_lf(bdir / "readall.out", out, 0o600)
    write_text_lf(bdir / "preflight.txt", report + "\n", 0o600)
    pf_kv = parse_kv(report)
    pf_region = pf_kv.get("firmware_region", "unknown")
    pf_harmony = pf_kv.get("harmony", "")
    pf_display = pf_kv.get("display_id", "")
    pf_hw_display = pf_kv.get("hw_display_id", "")
    pf_base_ver = pf_kv.get("product_base_version", "")
    pf_emui = pf_kv.get("emui", "")
    pf_oem_allowed = pf_kv.get("oem_unlock_allowed", "")
    pf_is_hos2 = is_harmonyos2(pf_harmony, pf_display, pf_hw_display, pf_base_ver)
    pf_untested = "UNTESTED_MODEL=1" in report
    auto_skip98, auto_zh, auto_en = decide_oeminfo98_mode(
        "auto",
        oem_unlock_allowed=pf_oem_allowed,
        oeminfo95_status=v95status,
        region=pf_region,
        is_hos2=pf_is_hos2,
    )

    manifest = "\n".join([
        f"created_utc={datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}",
        f"hw_serial={HW_SERIAL}",
        f"adb_serial={ADB_SERIAL}",
        f"boot_id={boot_id}",
        f"device={kv.get('DEVICE', '')}",
        f"model={kv.get('MODEL', '')}",
        f"platform={kv.get('PLATFORM', '')}",
        f"sdk={kv.get('SDK', '')}",
        f"display_id={kv.get('DISPLAY_ID', '') or pf_display}",
        f"hw_display_id={pf_hw_display}",
        f"product_base_version={pf_base_ver}",
        f"emui={pf_emui}",
        f"harmony={pf_harmony}",
        f"firmware_region={pf_region}",
        f"oem_unlock_allowed={pf_oem_allowed}",
        f"oeminfo95_status={v95status}",
        f"oeminfo95_hex={v95}",
        f"oeminfo95_probe={v95probe}",
        f"oeminfo98_len={v98len}",
        f"oeminfo98_sha256={v98sha}",
        f"nve315_status={n315status}",
        f"nve315_hex={n315hex}",
        f"nve315_error={n315err}",
        f"dex_sha256={sha256_file(DEX_FILE)}",
    ]) + "\n"
    write_text_lf(bdir / "manifest.txt", manifest, 0o600)
    write_text_lf(DEV_STATE / "latest_backup", bdir.name, 0o600)

    ok(t(f"备份完成：{bdir}", f"Backup complete: {bdir}"))
    if v95status == "ZERO":
        print(f"  OEMINFO 95   : {v95}")
    else:
        print(f"  OEMINFO 95   : UNINITIALIZED (verified empty slot; {v95probe})")
        warn(t(
            "OEMINFO 95 经核验为从未写入的空槽（常见于未开启华为“查找我的设备”的欧版 EMUI 9.1）。",
            "OEMINFO 95 is a verified uninitialized slot (typical on EU EMUI 9.1 devices that never wrote Phone Finder state).",
        ))
        warn(t(
            "继续 apply 前，请确认设备无华为账号/查找设备锁，并已在开发者选项开启“OEM 解锁”（fastboot 显示 FRP Unlock）。",
            "Before running `apply`, confirm no Huawei Account / Find My Phone lock is active and enable 'OEM unlocking' in Developer options (fastboot shows `FRP Unlock`).",
        ))
    print(f"  OEMINFO 98   : 512 bytes, head4={v98head4 or v98hex[:8]}, sha256={v98sha}")
    print(f"  {t('apply 策略   ', 'apply mode   ')}: oeminfo98={'skip' if auto_skip98 else 'patch'} ({t(auto_zh, auto_en)})")
    if n315status == "OK":
        print(f"  NVE[315]     : 32 bytes, hex={n315hex}")
    else:
        warn(t(
            f"NVE[315] 原值不可读（非 UTF-8 二进制）：{n315err}",
            f"Stock NVE[315] is unreadable (non-UTF-8 binary): {n315err}",
        ))
        warn(t(
            "这说明原值无法通过当前 HAL 文本通道写回。解锁成功后无需恢复；",
            "The stock value cannot be restored via the text HAL channel. After unlocking this does not matter;",
        ))
        warn(t(
            "若中途放弃，OEMINFO 98 可用 rollback98 恢复，NVE[315] 会保留为你写入的新码摘要。",
            "if you abort later, rollback98 can restore OEMINFO 98 while NVE[315] keeps the new code digest.",
        ))
        warn(t(
            "继续 apply 时需加 --accept-nve-unrecoverable。",
            "Pass --accept-nve-unrecoverable when running `apply`.",
        ))
    apply_flags = []
    if pf_untested:
        apply_flags.append("--allow-untested-write")
    if n315status != "OK":
        apply_flags.append("--accept-nve-unrecoverable")
    print()
    info(t(
        "下一步：重启设备（一次开机只能注入一次），开机后运行 plan 与 apply：",
        "Next step: reboot the device (one injection per boot), then run `plan` and `apply`:",
    ))
    print(f"  {os.path.basename(get_adb())} -s {ADB_SERIAL} reboot")
    print(f"  {cli_cmd('plan')}")
    print(f"  {cli_cmd('apply', apply_flags)}")
    return 0


def cmd_plan(args):
    resolve_adb_device()
    ensure_state_dirs()
    bdir = latest_backup_dir()
    if not bdir:
        die(t("未找到备份。请先运行 backup。", "No backup found. Run `backup` first."))
    if (DEV_STATE / "apply.ok").exists():
        die(t(
            "apply 已成功执行过，不能重新生成解锁码（避免与已写入 NVE[315] 的码不一致）。",
            "`apply` already succeeded; refusing to regenerate the unlock code (must match NVE[315]).",
        ))
    codefile = DEV_STATE / "code.txt"
    if codefile.exists():
        info(t(
            f"复用已生成的解锁码：{codefile}（如需更换请先手动删除该文件）",
            f"Reusing existing unlock code: {codefile} (delete it manually to regenerate)",
        ))
    else:
        info(t(
            "正在生成 16 字符解锁码并搜索 UTF-8 安全的 SHA-256（通常几秒到几十秒）...",
            "Generating 16-char unlock code with a UTF-8-safe SHA-256 (typically a few seconds) ...",
        ))
        rc, out, errout = run_cmd([sys.executable, str(SCRIPTS_DIR / "gen-code.py"),
                                   "--out", str(codefile), "--quiet"])
        if rc != 0:
            die(t(
                f"生成解锁码失败：{errout.strip() or out.strip()}",
                f"Failed to generate unlock code: {errout.strip() or out.strip()}",
            ))
        chmod_private(codefile, 0o600)
    code = kv_get(codefile, "CODE")
    sha = kv_get(codefile, "SHA256")
    if len(code) != 16 or len(sha) != 64:
        die(t("code.txt 格式异常。", "Malformed code.txt."))
    ok(t(
        f"解锁码已就绪（保存在本机 {codefile}，请勿泄露/丢失）",
        f"Unlock code ready (saved locally at {codefile}; keep it safe)",
    ))
    print(f"  CODE   = {code}")
    print(f"  SHA256 = {sha}")
    mpath = bdir / "manifest.txt"
    nstatus = kv_get(mpath, "nve315_status")
    v95status = kv_get(mpath, "oeminfo95_status")
    m_harmony = kv_get(mpath, "harmony") or prop("hw_sc.build.platform.version") or prop("ro.build.version.harmony")
    m_display = kv_get(mpath, "display_id") or prop("ro.build.display.id")
    m_hw_display = kv_get(mpath, "hw_display_id") or prop("ro.huawei.build.display.id")
    m_base_ver = kv_get(mpath, "product_base_version") or prop("ro.comp.hl.product_base_version")
    m_region = kv_get(mpath, "firmware_region") or detect_firmware_region(m_harmony, m_display, m_hw_display, m_base_ver)
    m_oem_allowed = prop("sys.oem_unlock_allowed") or kv_get(mpath, "oem_unlock_allowed")
    m_is_hos2 = is_harmonyos2(m_harmony, m_display, m_hw_display, m_base_ver)
    auto_skip98, auto_zh, auto_en = decide_oeminfo98_mode(
        "auto",
        oem_unlock_allowed=m_oem_allowed,
        oeminfo95_status=v95status,
        region=m_region,
        is_hos2=m_is_hos2,
    )
    pf_txt = bdir / "preflight.txt"
    untested = pf_txt.exists() and "UNTESTED_MODEL=1" in pf_txt.read_text(encoding="utf-8", errors="replace")
    if nstatus != "OK":
        warn(t(
            "备份记录显示 NVE[315] 原值不可读；apply 时需要加 --accept-nve-unrecoverable。",
            "Backup shows stock NVE[315] is unreadable; pass --accept-nve-unrecoverable to `apply`.",
        ))
    apply_flags = []
    if untested:
        apply_flags.append("--allow-untested-write")
    if nstatus != "OK":
        apply_flags.append("--accept-nve-unrecoverable")
    print()
    info(t(
        f"下一步：apply（自动策略 -> {'skip（仅写 NVE[315]）' if auto_skip98 else 'patch（写入 NVE[315] + OEMINFO[98]）'}；{auto_zh}）",
        f"Next step: `apply` (auto mode -> {'skip (NVE[315] only)' if auto_skip98 else 'patch (NVE[315] + OEMINFO[98])'}; {auto_en})",
    ))
    print(f"  {cli_cmd('apply', apply_flags)}")
    return 0


def cmd_apply(args):
    resolve_adb_device()
    ensure_state_dirs()
    bdir = latest_backup_dir()
    if not bdir:
        die(t("未找到备份。请先运行 backup。", "No backup found. Run `backup` first."))
    codefile = DEV_STATE / "code.txt"
    if not codefile.exists():
        die(t("未找到解锁码。请先运行 plan。", "No unlock code found. Run `plan` first."))
    apply_ok_file = DEV_STATE / "apply.ok"
    resuming_patch98 = False
    if apply_ok_file.exists():
        prev_skipped98 = kv_get(apply_ok_file, "oeminfo98_skipped") == "1"
        if prev_skipped98 and OEMINFO98_MODE == "patch":
            resuming_patch98 = True
            info(t(
                "上次 apply 仅写入了 NVE[315]（跳过了 OEMINFO 98）；本次将复用 NVE[315] 并补写 OEMINFO 98。",
                "Previous `apply` wrote only NVE[315] (skipped OEMINFO 98); resuming to patch OEMINFO 98 now.",
            ))
        elif prev_skipped98:
            first = apply_ok_file.read_text(encoding="utf-8", errors="replace").splitlines()
            ok(t(
                f"apply 已完成 NVE[315] 写入（跳过 OEMINFO 98）：{first[0] if first else ''}",
                f"`apply` already wrote NVE[315] (skipped OEMINFO 98): {first[0] if first else ''}",
            ))
            print(t(
                f"请先直接运行 unlock：{cli_cmd('unlock')}",
                f"Run `unlock` first: {cli_cmd('unlock')}",
            ))
            print(t(
                f"若 fastboot 提示 FRP Lock 拒绝，再加 --oeminfo98 patch 补写 OEMINFO[98]：{cli_cmd('apply', ['--oeminfo98', 'patch'])}",
                f"If fastboot rejects with FRP Lock, patch OEMINFO[98] with: {cli_cmd('apply', ['--oeminfo98', 'patch'])}",
            ))
            return 0
        else:
            first = apply_ok_file.read_text(encoding="utf-8", errors="replace").splitlines()
            ok(t(
                f"apply 已经完成过：{first[0] if first else ''}",
                f"`apply` already completed: {first[0] if first else ''}",
            ))
            print(t(f"如需继续请运行 unlock：{cli_cmd('unlock')}", f"Run `unlock` to proceed: {cli_cmd('unlock')}"))
            return 0

    rc, report = run_preflight_saved()
    if rc == 2:
        die(t("设备已经解锁，无需 apply。", "Device is already unlocked; `apply` is not needed."))
    if rc != 0:
        die(t("只读预检未通过，已中止。", "Read-only preflight failed; aborted."))
    if "UNTESTED_MODEL=1" in report and not ALLOW_UNTESTED_WRITE:
        die(t(
            "未实测机型：写入默认禁止。确认风险自担并继续请加 --allow-untested-write。",
            "Untested model: writes are blocked by default. Pass --allow-untested-write to proceed at your own risk.",
        ))

    manifest = bdir / "manifest.txt"
    v95status = kv_get(manifest, "oeminfo95_status")
    v95hex = kv_get(manifest, "oeminfo95_hex")
    if not v95status:
        v95status = "ZERO" if (v95hex and re.fullmatch(r"0+", v95hex)) else "ERROR"
    if v95status not in ("ZERO", "UNINITIALIZED"):
        die(t(
            f"备份中的 OEMINFO 95 状态异常（{v95status}），已中止。",
            f"Backup has invalid OEMINFO 95 status ({v95status}); aborted.",
        ))
    pf_kv = parse_kv(report)
    pf_harmony = pf_kv.get("harmony", "")
    pf_display = pf_kv.get("display_id", "")
    pf_hw_display = pf_kv.get("hw_display_id", "")
    pf_base_ver = pf_kv.get("product_base_version", "")
    pf_region = pf_kv.get("firmware_region") or detect_firmware_region(pf_harmony, pf_display, pf_hw_display, pf_base_ver)
    pf_oem_allowed = pf_kv.get("oem_unlock_allowed", "")
    pf_is_hos2 = is_harmonyos2(pf_harmony, pf_display, pf_hw_display, pf_base_ver)
    skip98, mode_reason_zh, mode_reason_en = decide_oeminfo98_mode(
        OEMINFO98_MODE,
        oem_unlock_allowed=pf_oem_allowed,
        oeminfo95_status=v95status,
        region=pf_region,
        is_hos2=pf_is_hos2,
    )

    sha98 = kv_get(manifest, "oeminfo98_sha256")
    nstatus = kv_get(manifest, "nve315_status")
    nhex = kv_get(manifest, "nve315_hex")
    nerr = kv_get(manifest, "nve315_error")
    b_boot = kv_get(manifest, "boot_id")
    code = kv_get(codefile, "CODE")
    sha = kv_get(codefile, "SHA256")
    if len(sha98) != 64 or len(code) != 16 or len(sha) != 64:
        die(t("备份或解锁码文件不完整。", "Incomplete backup or code.txt."))

    calc_sha = sha256_hex(code.encode("ascii")).upper()
    if calc_sha != sha.upper():
        die(t("code.txt 中的 SHA256 与解锁码不匹配，已中止。", "SHA256 in code.txt does not match CODE; aborted."))
    try:
        digest = bytes.fromhex(sha)
    except ValueError:
        die(t("code.txt 中的 SHA256 非法，已中止。", "Invalid SHA256 hex in code.txt; aborted."))
    if not utf8_roundtrip_safe(digest):
        die(t("解锁码的 SHA-256 不满足 UTF-8 安全条件，已中止。", "Unlock code SHA-256 is not UTF-8 round-trip safe; aborted."))

    if nstatus == "OK" and len(nhex) == 64:
        nve_mode = "hex"
        nve_arg = nhex
    else:
        nve_mode = "unreadable"
        nve_arg = "-"
        if not ACCEPT_NVE_UNRECOVERABLE and not resuming_patch98:
            err(t(
                f"备份记录显示 NVE[315] 原值不可读（非 UTF-8 二进制：{nerr}）。",
                f"Backup shows stock NVE[315] is unreadable (non-UTF-8 binary: {nerr}).",
            ))
            err(t(
                "当前 HAL 文本通道无法把它读回或写回；解锁成功后无需恢复，但中止时无法还原。",
                "The text HAL cannot read/restore it; not needed after unlocking, but cannot be rolled back if you abort.",
            ))
            err(t(
                "确认接受这一点并继续，请加 --accept-nve-unrecoverable 重新运行 apply。",
                "Re-run `apply` with --accept-nve-unrecoverable to acknowledge and continue.",
            ))
            return 1

    cur_boot = adb_out("shell", "cat", "/proc/sys/kernel/random/boot_id")
    last_file = DEV_STATE / "last_inject_boot_id"
    last_boot = last_file.read_text(encoding="utf-8", errors="replace").strip() if last_file.exists() else ""
    if cur_boot and (cur_boot == b_boot or cur_boot == last_boot):
        die(t(
            "本次开机已经用过注入机会（备份或上一次注入）。"
            f"请先重启设备：{os.path.basename(get_adb())} -s {ADB_SERIAL} reboot，开机后再运行 apply。",
            "This boot's single injection has already been used (by backup or a previous attempt). "
            f"Reboot first: `{os.path.basename(get_adb())} -s {ADB_SERIAL} reboot`, then re-run `apply`.",
        ))

    print()
    print(t("================ 写入前确认 ================", "========== Confirm Before Write =========="))
    print(f"{t('设备          ', 'Device        ')}: {HW_SERIAL} ({prop('ro.product.model')} / {prop('ro.build.display.id')})")
    print(f"{t('解锁码        ', 'Unlock code   ')}: {code}")
    print(f"{t('NVE[315] 目标 ', 'NVE[315] new  ')}: {sha}")
    if v95status == "UNINITIALIZED":
        print(f"OEMINFO[95]   : {t('未初始化空槽（已核验；请确认 fastboot 屏幕显示 FRP Unlock 且无账号锁）', 'UNINITIALIZED (verified empty slot; confirm fastboot shows FRP Unlock)')}")
    print(f"OEMINFO[98]   : {t('原', 'orig')} sha256={sha98}")
    print(f"                {t('策略', 'mode')}: {OEMINFO98_MODE} -> {'skip' if skip98 else 'patch'} ({t(mode_reason_zh, mode_reason_en)})")
    if skip98:
        print(t(
            "                跳过写入（仅校验原值哈希，不修改 oeminfo 分区；如需改写请用 --oeminfo98 patch）",
            "                SKIP WRITE (verify backup hash only, leave oeminfo untouched; pass --oeminfo98 patch to override)",
        ))
    else:
        print(t(
            "                将写入 FRP\\0 到前 4 字节，后 508 字节保持原样（512 字节）",
            "                will patch first 4 bytes to FRP\\0, keeping remaining 508 bytes intact",
        ))
    if nve_mode == "unreadable":
        print(f"{t('NVE[315] 原值 ', 'NVE[315] orig ')}: {t('不可读（已接受不可恢复）', 'unreadable (accepted as unrecoverable)')}")
    else:
        print(f"{t('NVE[315] 原值 ', 'NVE[315] orig ')}: {nve_arg}")
    print("==========================================")
    if skip98:
        print(t(
            "注意：解锁成功后会清空设备数据；此步骤只改 NVE[315]，不动 OEMINFO[98]。",
            "Note: unlocking later will wipe all user data; this step only writes NVE[315] and leaves OEMINFO[98] untouched.",
        ))
    else:
        print(t(
            "注意：解锁成功后会清空设备数据；此步骤只改 NVE[315] 与 OEMINFO[98]。",
            "Note: unlocking later will wipe all user data; this step only writes NVE[315] and OEMINFO[98].",
        ))
    confirm_yes(t("确认写入请输入大写 YES: ", "Type uppercase YES to write: "))

    info(t(
        "开始写入（会消耗本次开机的唯一一次注入机会）...",
        "Writing (consumes this boot's single injection) ...",
    ))
    write_args = [sha, sha98, nve_mode, nve_arg]
    if skip98:
        write_args.append("skip98")
    if v95status == "UNINITIALIZED":
        write_args.append("allow_uninit95")
    out = inject_and_collect("write", write_args, dex_arg=args.dex)
    if out is None:
        return 1
    write_text_lf(DEV_STATE / "apply.out", out, 0o600)
    print(t("---- 设备返回 ----", "---- Device output ----"))
    print(out.rstrip())
    print("-----------------------")
    out_lines = [l.strip() for l in out.splitlines()]
    if "RESULT=OK" not in out_lines:
        reason = parse_kv(out).get("RESULT", "")
        err(t(f"apply 未成功：{reason}", f"`apply` failed: {reason}"))
        if "partial_nve_written" in out:
            warn(t(
                "NVE[315] 已写入目标值，但 OEMINFO[98] 尚未写入。",
                "NVE[315] was written, but OEMINFO[98] was not.",
            ))
            warn(t(
                "请重启设备后重新运行 apply --oeminfo98 patch；它会识别 NVE 已是目标值并只补写 OEMINFO[98]。",
                "Reboot and re-run `apply --oeminfo98 patch`; it will detect NVE[315] already matches and only finish OEMINFO[98].",
            ))
        return 1
    expected_98_marker = "OEMINFO98_WRITE=SKIPPED" if skip98 else "OEMINFO98_WRITE=OK"
    if "NVE315_WRITE=OK" not in out_lines or expected_98_marker not in out_lines:
        err(t(
            "apply 输出缺少写入成功标记，已按失败处理。",
            "`apply` output is missing write-success markers; treating as failure.",
        ))
        return 1

    write_text_lf(DEV_STATE / "apply.ok", "\n".join([
        f"applied_utc={datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}",
        f"hw_serial={HW_SERIAL}",
        f"boot_id={cur_boot}",
        f"code_sha256={sha}",
        f"oeminfo95_status={v95status}",
        f"oeminfo98_before_sha256={sha98}",
        f"oeminfo98_skipped={'1' if skip98 else '0'}",
        f"oeminfo98_mode={OEMINFO98_MODE}",
        f"nve315_backup_status={nstatus}",
    ]) + "\n", 0o600)
    if skip98:
        ok(t(
            "apply 成功：NVE[315] 已写入并回读校验（OEMINFO[98] 未改动）。",
            "`apply` succeeded: NVE[315] written and verified (OEMINFO[98] untouched).",
        ))
    else:
        ok(t(
            "apply 成功：NVE[315] 与 OEMINFO[98] 均已写入并回读校验。",
            "`apply` succeeded: NVE[315] and OEMINFO[98] written and verified.",
        ))
    print()
    info(t("下一步：unlock（重启到 fastboot 并执行 oem unlock）", "Next step: `unlock` (reboot to fastboot and run `oem unlock`)"))
    print(f"  {cli_cmd('unlock')}")
    return 0


def cmd_unlock(args):
    global ADB_SERIAL, HW_SERIAL, STATE_KEY, DEV_STATE
    adb_online = False
    if ADB_SERIAL:
        rc, out, _ = run_cmd([get_adb(), "-s", ADB_SERIAL, "get-state"])
        adb_online = out.strip() == "device"
    else:
        devs = list_adb_devices()
        if len(devs) == 1:
            ADB_SERIAL = devs[0]
            adb_online = True
        elif len(devs) > 1:
            die(t("发现多台 adb 设备，请用 -s <序列号> 指定目标设备。", "Multiple adb devices found; specify target with -s <serial>."))

    if adb_online:
        hw = adb_out("shell", "getprop", "ro.serialno")
        if not hw or ":" in hw:
            hw = adb_out("shell", "getprop", "ro.boot.serialno")
        if not hw or ":" in hw:
            hw = ADB_SERIAL
        HW_SERIAL = hw
    elif ADB_SERIAL and ":" not in ADB_SERIAL:
        HW_SERIAL = ADB_SERIAL
    else:
        fdevs = list_fastboot_devices()
        if len(fdevs) == 1:
            HW_SERIAL = fdevs[0]
        elif not fdevs:
            die(t("未发现 adb 或 fastboot 设备。", "No adb or fastboot device found."))
        else:
            die(t("发现多台 fastboot 设备，请用 -s <序列号> 指定目标设备。", "Multiple fastboot devices found; specify target with -s <serial>."))
    STATE_KEY = sanitize(HW_SERIAL)
    ensure_state_dirs()

    codefile = DEV_STATE / "code.txt"
    if not codefile.exists():
        die(t("未找到解锁码。请先运行 plan。", "No unlock code found. Run `plan` first."))
    if not (DEV_STATE / "apply.ok").exists():
        die(t("尚未成功执行 apply。请先完成 apply。", "`apply` has not completed yet. Run `apply` first."))
    code = kv_get(codefile, "CODE")
    if len(code) != 16:
        die(t("解锁码格式异常。", "Malformed unlock code."))

    if adb_online:
        locked = prop("ro.boot.flash.locked")
        vb = prop("ro.boot.verifiedbootstate")
        if locked == "0" or vb == "orange":
            ok(t(
                f"设备已经解锁（flash.locked={locked}, verifiedbootstate={vb}），无需再次解锁。",
                f"Device is already unlocked (flash.locked={locked}, verifiedbootstate={vb}).",
            ))
            return 0
        if ":" in ADB_SERIAL:
            warn(t(
                f"当前是无线 adb（{ADB_SERIAL}）。进入 fastboot 后无线连接会断开，请确保已插 USB 数据线；",
                f"Using wireless adb ({ADB_SERIAL}). Wireless disconnects in fastboot — connect a USB cable now;",
            ))
            warn(t(
                "如果 fastboot 阶段电脑看不到设备，请用 USB 连接后重新运行 unlock。",
                "if fastboot does not see the device, connect via USB and re-run `unlock`.",
            ))
        confirm_yes(t(
            "即将重启到 bootloader 并执行 oem unlock。解锁会清空数据，屏幕会要求手动确认。输入 YES 继续: ",
            "About to reboot to bootloader and run `oem unlock`. This wipes all data and requires on-screen confirmation. Type YES: ",
        ))
        info(t("重启到 bootloader ...", "Rebooting to bootloader ..."))
        rc, _, e = adb("reboot", "bootloader")
        if rc != 0:
            die(t(f"重启到 bootloader 失败：{e.strip()}", f"Failed to reboot to bootloader: {e.strip()}"))
    else:
        confirm_yes(t(
            "即将执行 oem unlock（解锁会清空数据，屏幕会要求手动确认）。输入 YES 继续: ",
            "About to run `oem unlock` (wipes all data; requires on-screen confirmation). Type YES: ",
        ))

    info(t("等待 fastboot 设备出现（最多 60 秒）...", "Waiting for fastboot device (up to 60s) ..."))
    found = False
    for _ in range(60):
        fdevs = list_fastboot_devices()
        if HW_SERIAL in fdevs:
            found = True
            break
        if not HW_SERIAL and len(fdevs) == 1:
            HW_SERIAL = fdevs[0]
            STATE_KEY = sanitize(HW_SERIAL)
            DEV_STATE = STATE_DIR / STATE_KEY
            DEV_STATE.mkdir(parents=True, exist_ok=True)
            found = True
            break
        time.sleep(1)
    if not found:
        die(t(
            "未等到 fastboot 设备。请确认设备已进入 bootloader（音量下 + 电源），并检查 fastboot 权限/驱动。",
            "Timed out waiting for fastboot device. Ensure the device is in bootloader (Vol- + Power) and check USB drivers/permissions.",
        ))

    rc, out, errout = fb("oem", "lock-state", "info")
    state_out = (out + errout).strip()
    print(state_out)
    if "USER LockState: UNLOCKED" in state_out:
        ok(t("设备已经是解锁状态。", "Device is already unlocked."))
        return 0
    if "USER LockState: LOCKED" not in state_out:
        warn(t(
            "无法确认锁状态（输出异常）。为避免误操作，已停止；请手动检查后再试。",
            "Could not confirm LOCKED state (unexpected output). Stopping safely; inspect manually.",
        ))
        return 1

    info(t(
        "执行 fastboot oem unlock ... 请在设备屏幕上确认（音量键/电源键或触屏提示）。",
        "Running `fastboot oem unlock` ... confirm on the device screen (Volume/Power keys or touch prompt).",
    ))
    rc, out, errout = fb("oem", "unlock", code)
    text = (out + errout).strip()
    print(text)
    usb_drop = bool(re.search(
        r"Status read failed|usb_read failed|No such process|No such device|Protocol error",
        text, re.I,
    ))
    bl_reject = bool(re.search(
        r"check password failed|Necessary to|not allowed|Command not allowed|root type is risk",
        text, re.I,
    ))
    if usb_drop and not bl_reject:
        warn(t(
            "fastboot 读取返回前发生 USB 断开（华为机型在屏幕确认解锁后常会立刻重启清数据，属于常见正常现象）。",
            "USB disconnected before fastboot read a final status (normal on Huawei devices when confirming unlock on-screen triggers an immediate wipe/reboot).",
        ))
        warn(t(
            "如果设备已开始清数据并重启，请等开机后重新打开 USB 调试再运行 verify 核对；仅在屏幕无反应时排查，切勿连续重试。",
            "If the device is wiping/rebooting now, wait for boot, re-enable USB debugging, and run `verify`; only investigate if the screen did not react (do NOT spam retries).",
        ))
    elif bl_reject or re.search(r"FAILED|error", text, re.I):
        err(t("fastboot oem unlock 返回失败。", "`fastboot oem unlock` failed."))
        apply_ok_file = DEV_STATE / "apply.ok"
        apply_skipped98 = kv_get(apply_ok_file, "oeminfo98_skipped") == "1"
        is_phone_finder = bool(re.search(r"Phone finder", text, re.I))
        is_pw_fail = bool(re.search(r"check password failed", text, re.I))
        is_frp_block = (
            bool(re.search(r"Command not allowed|not allowed|frp", text, re.I))
            and not is_phone_finder
            and not is_pw_fail
        )
        if apply_skipped98 and is_frp_block:
            pf_file = DEV_STATE / "preflight.txt"
            pf_untested = pf_file.exists() and "UNTESTED_MODEL=1" in pf_file.read_text(encoding="utf-8", errors="replace")
            patch_flags = ["--oeminfo98", "patch"]
            if pf_untested:
                patch_flags.append("--allow-untested-write")
            warn(t(
                "本次拒绝属于 FRP Lock 门控（上一步 apply 仅写入了 NVE[315]、未改动 OEMINFO[98]）。",
                "This rejection is the FRP Lock gate (your previous `apply` wrote only NVE[315] and left OEMINFO[98] untouched).",
            ))
            warn(t(
                "可先执行 `fastboot reboot` 开机：若开发者选项中有“OEM 解锁”开关，请开启后再运行 unlock；",
                "Run `fastboot reboot` to boot Android: if 'OEM unlocking' is visible in Developer options, turn it on and re-run `unlock`;",
            ))
            warn(t(
                "若无该开关或仍显示 FRP Lock，开机后直接补写 OEMINFO[98]（自动复用已写入的 NVE[315]，无需重做 backup/plan）：",
                "if no such toggle exists or fastboot still shows FRP Lock, patch OEMINFO[98] after booting (reuses NVE[315], no need to redo backup/plan):",
            ))
            print(f"  {cli_cmd('apply', patch_flags)}")
            print(f"  {cli_cmd('unlock')}")
        else:
            err(t(
                "不要连续重试：错误次数过多会触发 30 秒重启锁定。请检查 apply 输出与备份后再决定下一步。",
                "Do NOT spam retries (too many wrong tries trigger a 30s reboot guard). Inspect `apply` output and backups first.",
            ))
        return 1
    elif rc != 0:
        err(t(
            f"fastboot 返回非零状态（{rc}）。请检查设备屏幕是否还在等待确认。",
            f"fastboot exited with code {rc}. Check whether the device screen is waiting for confirmation.",
        ))
        return 1
    else:
        ok(t(
            "oem unlock 已提交。若屏幕出现确认框，请点“继续”；设备随后会清空数据并重启。",
            "`oem unlock` sent. Confirm on the device screen if prompted; it will wipe data and reboot.",
        ))
    info(t("等待目标设备重新出现（最多 180 秒）...", "Waiting for device to reappear (up to 180s) ..."))
    seen = False
    for _ in range(180):
        ad = list_adb_devices()
        fd = list_fastboot_devices()
        if HW_SERIAL in ad or (ADB_SERIAL and ADB_SERIAL in ad) or HW_SERIAL in fd:
            seen = True
            break
        time.sleep(1)
    if seen:
        info(t(
            "设备已重新出现。首次开机可能需要几分钟；开机后运行 verify 验证。",
            "Device reappeared. First boot may take a few minutes; run `verify` once booted.",
        ))
    else:
        warn(t(
            "等待超时。设备可能仍在清空数据/首次开机；稍后连接后运行 verify。",
            "Timed out waiting; the device may still be wiping/booting. Run `verify` once connected.",
        ))
    return 0


def cmd_verify(args):
    global ADB_SERIAL, HW_SERIAL, STATE_KEY
    devs = list_adb_devices()
    adb_online = False
    if ADB_SERIAL:
        rc, out, _ = run_cmd([get_adb(), "-s", ADB_SERIAL, "get-state"])
        adb_online = out.strip() == "device"
    elif len(devs) == 1:
        ADB_SERIAL = devs[0]
        adb_online = True

    if adb_online:
        locked = prop("ro.boot.flash.locked")
        vb = prop("ro.boot.verifiedbootstate")
        print(f"flash.locked={locked}")
        print(f"verifiedbootstate={vb}")
        if locked == "0" and vb == "orange":
            ok(t(
                "解锁验证通过：bootloader 已解锁（verifiedbootstate=orange, flash.locked=0）。",
                "Verified: bootloader is unlocked (verifiedbootstate=orange, flash.locked=0).",
            ))
            return 0
        err(t(
            f"尚未解锁（flash.locked={locked}, verifiedbootstate={vb}）。",
            f"Not unlocked yet (flash.locked={locked}, verifiedbootstate={vb}).",
        ))
        return 1

    fdevs = list_fastboot_devices()
    if HW_SERIAL and HW_SERIAL in fdevs:
        pass
    elif ADB_SERIAL and ":" not in ADB_SERIAL and ADB_SERIAL in fdevs:
        HW_SERIAL = ADB_SERIAL
        STATE_KEY = sanitize(HW_SERIAL)
    elif len(fdevs) == 1:
        HW_SERIAL = fdevs[0]
        STATE_KEY = sanitize(HW_SERIAL)
    elif not fdevs:
        die(t("未发现 adb 或 fastboot 设备。", "No adb or fastboot device found."))
    else:
        die(t("发现多台 fastboot 设备，请用 -s <序列号> 指定目标设备。", "Multiple fastboot devices found; specify target with -s <serial>."))

    rc, out, errout = fb("oem", "lock-state", "info")
    state_out = (out + errout).strip()
    print(state_out)
    if "USER LockState: UNLOCKED" in state_out:
        ok(t("解锁验证通过：USER LockState: UNLOCKED。", "Verified: USER LockState: UNLOCKED."))
        return 0
    err(t("尚未解锁。", "Not unlocked yet."))
    return 1


def cmd_rollback98(args):
    resolve_adb_device()
    ensure_state_dirs()
    locked = prop("ro.boot.flash.locked")
    vb = prop("ro.boot.verifiedbootstate")
    if locked == "0" or vb == "orange":
        warn(t(
            "设备已经解锁，通常无需恢复 OEMINFO[98]。已中止。",
            "Device is already unlocked; restoring OEMINFO[98] is normally unnecessary. Aborted.",
        ))
        return 2
    bdir = latest_backup_dir()
    if not bdir:
        die(t("未找到备份。", "No backup found."))
    bin98 = bdir / "oeminfo98.bin"
    if not bin98.is_file() or bin98.stat().st_size != 512:
        die(t("备份中缺少 oeminfo98.bin。", "Missing oeminfo98.bin in backup."))
    sha98 = kv_get(bdir / "manifest.txt", "oeminfo98_sha256")
    hex98 = bin98.read_bytes().hex()
    if len(hex98) != 1024:
        die(t("oeminfo98.bin 长度异常。", "Invalid oeminfo98.bin length."))
    b_boot = kv_get(bdir / "manifest.txt", "boot_id")
    cur_boot = adb_out("shell", "cat", "/proc/sys/kernel/random/boot_id")
    last_file = DEV_STATE / "last_inject_boot_id"
    last_boot = last_file.read_text(encoding="utf-8", errors="replace").strip() if last_file.exists() else ""
    if cur_boot and (cur_boot == b_boot or cur_boot == last_boot):
        die(t(
            "本次开机已经用过注入机会。请先重启设备，开机后再运行 rollback98。",
            "This boot's single injection has already been used. Reboot first, then re-run `rollback98`.",
        ))
    confirm_yes(t(
        f"将把 OEMINFO[98] 恢复为备份原值（sha256={sha98}）。输入 YES 继续: ",
        f"Restore OEMINFO[98] from backup (sha256={sha98}). Type uppercase YES to continue: ",
    ))
    rb_args = [hex98]
    if kv_get(bdir / "manifest.txt", "oeminfo95_status") == "UNINITIALIZED":
        rb_args.append("allow_uninit95")
    out = inject_and_collect("write98", rb_args, dex_arg=args.dex)
    if out is None:
        return 1
    print(out.rstrip())
    lines = [l.strip() for l in out.splitlines()]
    if "RESULT=OK" not in lines:
        err(t("恢复 OEMINFO[98] 失败。", "Failed to restore OEMINFO[98]."))
        return 1
    after = parse_kv(out).get("OEMINFO98_AFTER_SHA256", "")
    if after != sha98:
        err(t(
            f"回读校验不一致（{after} != {sha98}）。",
            f"Readback hash mismatch ({after} != {sha98}).",
        ))
        return 1
    try:
        (DEV_STATE / "apply.ok").unlink()
    except OSError:
        pass
    ok(t(
        "OEMINFO[98] 已恢复为备份原值。已清除 apply.ok；保留 code.txt 以便重新 apply。",
        "OEMINFO[98] restored to backup value. Cleared apply.ok; kept code.txt for future `apply`.",
    ))
    return 0


def cmd_clean_settings(args):
    resolve_adb_device()
    if clean_settings_host():
        ok(t(
            "hidden_api_blacklist_exemptions 已清理并校验为 null/空。",
            "hidden_api_blacklist_exemptions cleared and verified null/empty.",
        ))
        return 0
    err(t("清理失败。请在重启前手动执行：", "Cleanup failed. Run manually before rebooting:"))
    err(f"  {os.path.basename(get_adb())} -s {ADB_SERIAL} shell settings delete global hidden_api_blacklist_exemptions")
    err(f"  {os.path.basename(get_adb())} -s {ADB_SERIAL} shell settings get global hidden_api_blacklist_exemptions")
    err(t("并参考 docs/RECOVERY.md。", "And see docs/RECOVERY.md."))
    return 1


def print_state_summary():
    bdir = latest_backup_dir()
    if bdir:
        m = bdir / "manifest.txt"
        print(f"backup        : {bdir.name}  ({kv_get(m, 'created_utc')})")
        st95 = kv_get(m, "oeminfo95_status") or ("ZERO" if kv_get(m, "oeminfo95_hex") else "unknown")
        print(f"  oeminfo95   : {st95}")
        print(f"  oeminfo98   : sha256={kv_get(m, 'oeminfo98_sha256')}")
        print(f"  nve315      : {kv_get(m, 'nve315_status')}")
    else:
        print(f"backup        : {t('无', 'none')}")
    codefile = DEV_STATE / "code.txt"
    if codefile.exists():
        sha = kv_get(codefile, "SHA256")
        print(f"code          : {t('已生成', 'ready')} (sha256={sha[:12]}...)")
    else:
        print(f"code          : {t('无', 'none')}")
    applyok = DEV_STATE / "apply.ok"
    if applyok.exists():
        first = applyok.read_text(encoding="utf-8", errors="replace").splitlines()
        extra = " (oeminfo98 skipped)" if kv_get(applyok, "oeminfo98_skipped") == "1" else ""
        print(f"apply         : {first[0] if first else ''}{extra}")
    else:
        print(f"apply         : {t('未执行', 'not run')}")


def cmd_status(args):
    global DEV_STATE, ADB_SERIAL
    devs = list_adb_devices()
    adb_online = False
    if ADB_SERIAL:
        rc, out, _ = run_cmd([get_adb(), "-s", ADB_SERIAL, "get-state"])
        adb_online = out.strip() == "device"
    elif len(devs) == 1:
        ADB_SERIAL = devs[0]
        adb_online = True

    if adb_online:
        resolve_adb_device()
        ensure_state_dirs()
        print(t(f"设备：{HW_SERIAL} (adb: {ADB_SERIAL})", f"Device: {HW_SERIAL} (adb: {ADB_SERIAL})"))
        print_state_summary()
        return 0

    info(t("当前没有唯一可用的 adb 设备；仅显示本地状态。", "No single adb device online; showing local state only."))
    if STATE_DIR and STATE_DIR.is_dir():
        found = False
        for d in sorted(STATE_DIR.iterdir()):
            if d.is_dir():
                found = True
                DEV_STATE = d
                print(f"== {DEV_STATE} ==")
                print_state_summary()
        if not found:
            print(t(f"尚无本地状态目录：{STATE_DIR}", f"No local state found under: {STATE_DIR}"))
    else:
        print(t(f"尚无本地状态目录：{STATE_DIR}", f"No local state found under: {STATE_DIR}"))
    return 0


# -------------------------------------------------------------------- CLI

def _preparse_lang(argv):
    tokens = sys.argv[1:] if argv is None else list(argv)
    for i, tok in enumerate(tokens):
        if tok == "--lang" and i + 1 < len(tokens):
            return tokens[i + 1]
        if tok.startswith("--lang="):
            return tok.split("=", 1)[1]
    return None


def build_parser():
    p = argparse.ArgumentParser(
        prog="m5-unlock.py",
        description=t(
            "M5 Unlock — 麒麟 960（hi3660）华为设备免拆机 Bootloader 解锁工具（Windows/Linux/macOS 纯 Python 主控）",
            "M5 Unlock — No-disassembly bootloader unlock tool for Kirin 960 (hi3660) Huawei devices (cross-platform Python 3)",
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=t(
            "典型流程:\n"
            "  1) python scripts/m5-unlock.py preflight\n"
            "  2) python scripts/m5-unlock.py backup\n"
            "  3) adb -s <设备> reboot\n"
            "  4) python scripts/m5-unlock.py plan\n"
            "  5) python scripts/m5-unlock.py apply\n"
            "  6) python scripts/m5-unlock.py unlock\n"
            "  7) python scripts/m5-unlock.py verify\n\n"
            "注意: 本工具要求设备已退出华为账号并关闭“查找设备”（OEMINFO 95 == 0）。\n"
            "      它不包含任何绕过账号锁/激活锁的功能。解锁会清空设备数据。",
            "Typical workflow:\n"
            "  1) python3 scripts/m5-unlock.py preflight\n"
            "  2) python3 scripts/m5-unlock.py backup\n"
            "  3) adb -s <serial> reboot\n"
            "  4) python3 scripts/m5-unlock.py plan\n"
            "  5) python3 scripts/m5-unlock.py apply\n"
            "  6) python3 scripts/m5-unlock.py unlock\n"
            "  7) python3 scripts/m5-unlock.py verify\n\n"
            "Note: Huawei Account must be signed out and Find My Phone disabled (OEMINFO 95 == 0).\n"
            "      This tool does NOT bypass account/activation locks. Unlocking wipes all user data.",
        ),
    )
    p.add_argument("command", nargs="?", choices=[
        "preflight", "backup", "plan", "apply", "unlock", "verify",
        "rollback98", "clean-settings", "status",
    ], help=t("要执行的子命令", "Subcommand to run"))
    p.add_argument("-s", "--serial", dest="serial",
                   help=t("指定 adb/fastboot 设备序列号（多设备时必须）", "Target adb/fastboot serial (required with multiple devices)"))
    p.add_argument("-y", "--yes", action="store_true",
                   help=t("非交互确认（跳过输入 YES）", "Non-interactive confirmation (skip typing YES)"))
    p.add_argument("--lang", choices=["auto", "en", "zh"], default="auto",
                   help=t("界面语言：auto（自动检测）、en（英文）、zh（中文）", "UI language: auto (default), en, or zh"))
    p.add_argument("--state-dir",
                   help=t("本地状态/备份目录（默认见文档）", "Local state/backup directory"))
    p.add_argument("--dex",
                   help=t("指定设备端 dex 文件（默认 prebuilt/m5unlock.dex 或 build/m5unlock.dex）", "Path to device-side dex (default: prebuilt/m5unlock.dex)"))
    p.add_argument("--allow-untested", action="store_true",
                   help=t("允许对未实测的麒麟 960 机型运行 backup", "Allow read-only `backup` on untested Kirin 960 models"))
    p.add_argument("--allow-untested-write", action="store_true",
                   help=t("允许对未实测的麒麟 960 机型运行 apply（高风险）", "Allow `apply` writes on untested Kirin 960 models (high risk)"))
    p.add_argument("--accept-nve-unrecoverable", action="store_true",
                   help=t("接受 NVE[315] 原值为非 UTF-8、无法备份/恢复", "Acknowledge stock NVE[315] is non-UTF-8 and unrecoverable"))
    p.add_argument("--oeminfo98", choices=["auto", "skip", "patch"], default=None,
                   help=t("OEMINFO[98] 处理模式：auto（默认，海外 EMUI 9.1 / 已开 OEM 解锁自动跳过，国行自动写入）、skip（仅写 NVE[315]）、patch（强制写入 NVE[315] + OEMINFO[98]）",
                          "OEMINFO[98] mode: auto (default: skip on overseas EMUI 9.1 / OEM-unlock-enabled devices, patch on CN firmware), skip (NVE[315] only), or patch (NVE[315] + OEMINFO[98])"))
    p.add_argument("--skip-oeminfo98", action="store_true",
                   help=t("兼容别名，等价于 --oeminfo98 skip（仅写 NVE[315]，不动 OEMINFO[98]）",
                          "Compatibility alias for --oeminfo98 skip (write NVE[315] only, leave OEMINFO[98] untouched)"))
    return p


def main(argv=None):
    global ADB_BIN, FB_BIN, ADB_SERIAL, STATE_DIR, TMP_DIR, UI_LANG
    global ASSUME_YES, ALLOW_UNTESTED, ALLOW_UNTESTED_WRITE, ACCEPT_NVE_UNRECOVERABLE, OEMINFO98_MODE
    pre_lang = _preparse_lang(argv)
    UI_LANG = detect_lang(None if pre_lang in (None, "auto") else pre_lang)
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.lang != "auto":
        UI_LANG = detect_lang(args.lang)
    if not args.command:
        parser.print_help()
        return 0

    ADB_BIN = os.environ.get("ADB") or shutil.which("adb")
    FB_BIN = os.environ.get("FASTBOOT") or shutil.which("fastboot")
    ADB_SERIAL = args.serial
    ASSUME_YES = args.yes
    ALLOW_UNTESTED = args.allow_untested or args.allow_untested_write
    ALLOW_UNTESTED_WRITE = args.allow_untested_write
    ACCEPT_NVE_UNRECOVERABLE = args.accept_nve_unrecoverable
    if args.skip_oeminfo98 and args.oeminfo98 == "patch":
        die(t(
            "--skip-oeminfo98 与 --oeminfo98 patch 冲突，请只保留一个。",
            "--skip-oeminfo98 conflicts with --oeminfo98 patch; specify only one.",
        ))
    OEMINFO98_MODE = "skip" if args.skip_oeminfo98 else (args.oeminfo98 or "auto")
    if args.state_dir:
        STATE_DIR = Path(args.state_dir).expanduser()
    else:
        env_state = os.environ.get("M5_STATE_DIR") or os.environ.get("STATE_DIR")
        STATE_DIR = Path(env_state or default_state_dir()).expanduser()

    TMP_DIR = tempfile.mkdtemp(prefix="m5unlock_")
    try:
        dispatch = {
            "preflight": cmd_preflight,
            "backup": cmd_backup,
            "plan": cmd_plan,
            "apply": cmd_apply,
            "unlock": cmd_unlock,
            "verify": cmd_verify,
            "rollback98": cmd_rollback98,
            "clean-settings": cmd_clean_settings,
            "status": cmd_status,
        }
        return dispatch[args.command](args)
    except KeyboardInterrupt:
        err(t("已中断。", "Interrupted."))
        return 130
    finally:
        shutil.rmtree(TMP_DIR, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
