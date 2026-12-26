#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.1
# Rights-Reserved: TDM reserved under EU 2019/790 Art. 4(3), subject to LICENSE
"""Generate a 16-character unlock code whose SHA-256 digest is safe to pass
through the Java/HIDL UTF-8 string channel used by the hwfactoryinterface HAL.

The bootloader checks:  SHA256(code) == NVE[315] (32 bytes)
The HAL only lets Java write a hidl_string, so the 32 digest bytes must
survive a Java String -> UTF-8 -> byte[] round trip unchanged.  We search
for a random code whose digest satisfies that constraint (roughly 1 in
3.6 million candidates).

This tool does not know or contain any real device unlock code.
"""

import argparse
import hashlib
import multiprocessing as mp
import os
import secrets
import sys
import time


def utf8_safe(bs: bytes) -> bool:
    """Strict check matching Java String round-trip through HIDL strings.

    - no NUL (Java's modified UTF-8 would encode it as C0 80)
    - ASCII 0x01..0x7F
    - 2-byte C2..DF + continuation
    - 3-byte E0..EF + 2 continuations, excluding overlong and surrogate forms
    - no 4-byte sequences (outside BMP, handled as surrogate pairs by Java)
    """
    if len(bs) != 32:
        return False
    i = 0
    n = len(bs)
    while i < n:
        b = bs[i]
        if b == 0:
            return False
        if 0x01 <= b <= 0x7F:
            k = 1
        elif 0xC2 <= b <= 0xDF:
            k = 2
        elif 0xE0 <= b <= 0xEF:
            k = 3
        else:
            return False
        if i + k > n:
            return False
        for j in range(1, k):
            if not (0x80 <= bs[i + j] <= 0xBF):
                return False
        if k == 3:
            b1 = bs[i + 1]
            if b == 0xE0 and b1 < 0xA0:
                return False
            if b == 0xED and b1 >= 0xA0:
                return False
        i += k
    return True


def fast_filter(d: bytes) -> bool:
    """C-speed prefilter; almost all digests die here."""
    if b"\x00" in d or b"\xed" in d or max(d) >= 0xF0:
        return False
    try:
        d.decode("utf-8")
    except UnicodeDecodeError:
        return False
    # Very rare: passed loose UTF-8; apply the strict modified-UTF-8 rules.
    return utf8_safe(d)


def search(prefix: str, limit: int, stop, result_q, start: int = 0):
    """Scan codes prefix + '%08X' for counter in [start, start+limit)."""
    try:
        for i in range(start, start + limit):
            if (i & 0xFFFFF) == 0 and stop.is_set():
                return
            code = f"{prefix}{i:08X}"
            d = hashlib.sha256(code.encode("ascii")).digest()
            if fast_filter(d):
                stop.set()
                result_q.put((code, d.hex().upper()))
                return
    except KeyboardInterrupt:
        return


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--jobs", type=int, default=min(8, os.cpu_count() or 1),
                    help="parallel worker processes (default: min(8, cpus))")
    ap.add_argument("--out", help="write CODE=/SHA256= to this file (mode 0600)")
    ap.add_argument("--prefix", help="8-character hex prefix (default: random)")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args()

    prefix = (args.prefix or secrets.token_hex(4)).upper()
    if len(prefix) != 8 or any(c not in "0123456789ABCDEF" for c in prefix):
        print("prefix must be 8 hex characters", file=sys.stderr)
        return 2

    stop = mp.Event()
    q = mp.Queue()
    jobs = max(1, args.jobs)
    # If the user passed --prefix explicitly, shard the 32-bit counter space
    # across all workers with that prefix; otherwise give each worker its own
    # random 8-hex prefix.
    procs = []
    if args.prefix:
        chunk = (1 << 32) // jobs
        for w in range(jobs):
            start = w * chunk
            limit = ((1 << 32) - start) if w == jobs - 1 else chunk
            pr = mp.Process(target=search, args=(prefix, limit, stop, q, start))
            pr.daemon = True
            pr.start()
            procs.append(pr)
    else:
        for w in range(jobs):
            p = prefix if w == 0 else secrets.token_hex(4).upper()
            pr = mp.Process(target=search, args=(p, 1 << 32, stop, q, 0))
            pr.daemon = True
            pr.start()
            procs.append(pr)

    t0 = time.time()
    code = sha = None
    try:
        code, sha = q.get(timeout=600)
    except Exception:
        pass
    finally:
        stop.set()
        for pr in procs:
            pr.join(timeout=1)

    if code is None:
        print("no code found", file=sys.stderr)
        return 1

    # Independent re-verification.
    digest = hashlib.sha256(code.encode("ascii")).digest()
    assert len(code) == 16
    assert digest.hex().upper() == sha
    assert utf8_safe(digest)
    assert digest.decode("utf-8").encode("utf-8") == digest

    if not args.quiet:
        print(f"CODE={code}")
        print(f"SHA256={sha}")
        print(f"ELAPSED={time.time() - t0:.2f}s")
    if args.out:
        fd = os.open(args.out, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(f"CODE={code}\nSHA256={sha}\n")
        os.chmod(args.out, 0o600)
    return 0


if __name__ == "__main__":
    sys.exit(main())
