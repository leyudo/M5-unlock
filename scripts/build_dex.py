#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.1
# Rights-Reserved: TDM reserved under EU 2019/790 Art. 4(3), subject to LICENSE
"""Cross-platform build helper: compile android/M5Unlock.java into a dex.

Needs a JDK (javac) and Android SDK build-tools (d8).  End users do NOT need
this: a prebuilt dex is shipped at prebuilt/m5unlock.dex.
"""

import glob
import hashlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

REPO_DIR = Path(__file__).resolve().parent.parent
SRC = REPO_DIR / "android" / "M5Unlock.java"
OUT_DIR = Path(os.environ.get("OUT_DIR", str(REPO_DIR / "build")))
PREBUILT = REPO_DIR / "prebuilt" / "m5unlock.dex"

IS_WIN = os.name == "nt"
EXE = ".exe" if IS_WIN else ""


def _glob_files(patterns):
    out = []
    for pat in patterns:
        out.extend(sorted(glob.glob(pat), reverse=True))
    return out


def find_javac():
    if os.environ.get("JAVAC"):
        return os.environ["JAVAC"]
    w = shutil.which("javac")
    if w:
        return w
    home = Path.home()
    pats = [
        os.path.join(os.environ.get("JAVA_HOME", "/nonexistent"), "bin", "javac" + EXE),
        str(home / ".sdkman" / "candidates" / "java" / "*" / "bin" / ("javac" + EXE)),
        "/usr/lib/jvm/*/bin/javac",
    ]
    if IS_WIN:
        pats += [
            r"C:\Program Files\Java\*\bin\javac.exe",
            r"C:\Program Files\Eclipse Adoptium\*\bin\javac.exe",
            r"C:\Program Files\Android\Android Studio\jbr\bin\javac.exe",
        ]
    for c in _glob_files(pats):
        if os.path.isfile(c):
            return c
    return None


def find_d8():
    if os.environ.get("D8"):
        return os.environ["D8"]
    for name in (["d8.bat", "d8"] if IS_WIN else ["d8"]):
        w = shutil.which(name)
        if w:
            return w
    home = Path.home()
    sdk_roots = []
    for var in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
        if os.environ.get(var):
            sdk_roots.append(Path(os.environ[var]))
    sdk_roots += [home / "Android" / "Sdk"]
    if IS_WIN:
        local = os.environ.get("LOCALAPPDATA")
        if local:
            sdk_roots.append(Path(local) / "Android" / "Sdk")
    pats = []
    for root in sdk_roots:
        pats += [
            str(root / "build-tools" / "*" / ("d8.bat" if IS_WIN else "d8")),
            str(root / "cmdline-tools" / "*" / "bin" / ("d8.bat" if IS_WIN else "d8")),
        ]
    pats.append("/usr/lib/android-sdk/build-tools/*/d8")
    for c in _glob_files(pats):
        if os.path.isfile(c):
            return c
    return None


def run_tool(tool, args):
    if IS_WIN and tool.lower().endswith((".bat", ".cmd")):
        cmd = [os.environ.get("COMSPEC", "cmd.exe"), "/c", tool] + args
    else:
        cmd = [tool] + args
    p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return p.returncode, p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")


def main():
    javac = find_javac()
    d8 = find_d8()
    if not javac:
        print("error: javac not found. Install a JDK (8+) or set JAVAC=/path/to/javac.", file=sys.stderr)
        return 1
    if not d8:
        print("error: d8 not found. Install Android SDK build-tools or set D8=/path/to/d8.", file=sys.stderr)
        return 1

    classes = OUT_DIR / "classes"
    if classes.exists():
        shutil.rmtree(classes)
    classes.mkdir(parents=True, exist_ok=True)
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    rc, out, errout = run_tool(javac, ["--release", "8", "-encoding", "UTF-8",
                                       "-d", str(classes), str(SRC)])
    if rc != 0:
        rc, out, errout = run_tool(javac, ["-source", "8", "-target", "8", "-encoding", "UTF-8",
                                           "-d", str(classes), str(SRC)])
    if rc != 0:
        print("error: javac failed:", file=sys.stderr)
        print((out + errout).strip(), file=sys.stderr)
        return 1

    class_files = [str(p) for p in classes.glob("*.class")]
    rc, out, errout = run_tool(d8, ["--min-api", "26", "--output", str(OUT_DIR)] + class_files)
    if rc != 0:
        print("error: d8 failed:", file=sys.stderr)
        print((out + errout).strip(), file=sys.stderr)
        return 1

    built = OUT_DIR / "classes.dex"
    target = OUT_DIR / "m5unlock.dex"
    if built.is_file():
        os.replace(built, target)
    if not target.is_file() or target.stat().st_size == 0:
        print("error: dex build failed", file=sys.stderr)
        return 1

    PREBUILT.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(target, PREBUILT)
    sha = hashlib.sha256(target.read_bytes()).hexdigest()
    print(f"built {target} ({target.stat().st_size} bytes)")
    print(f"copied to {PREBUILT}")
    print(f"sha256: {sha}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
