/*
 * SPDX-License-Identifier: LicenseRef-MITNC-1.1
 * Rights-Reserved: TDM reserved under EU 2019/790 Art. 4(3), subject to LICENSE
 */
/*
 * M5Unlock - device-side payload for the Huawei MediaPad M5 (Kirin 960)
 * bootloader unlock research tool.
 *
 * Runs inside the "system_app" SELinux domain after the CVE-2024-31317
 * zygote injection.  Talks to the vendor hwfactoryinterface HAL (HIDL 1.1)
 * through reflection so that no Android SDK jar is needed to compile it.
 *
 * Commands:
 *   info                              print boot id / props / HAL availability
 *   readall                           read OEMINFO 95, OEMINFO 98, NVE 315 (read-only)
 *   write <sha256hex> <sha98> <nve315mode> <nve315hex|-> [skip98] [allow_uninit95]
 *                                     guarded write: NVE 315 (+ optional OEMINFO 98)
 *   write98 <hex512> [allow_uninit95] restore OEMINFO block 98 from backup
 *   write315 <hex64> [allow_uninit95] write NVE 315 (only if data is valid UTF-8)
 *
 * Safety rules baked into this payload:
 *   - OEMINFO 95 (Phone finder / Huawei account state) must be all zero, OR
 *     explicitly verified as an uninitialized slot (getinfo(98) valid + block 98
 *     readable, getinfo(95) == (0,-1,0), JNI 95 == null, HIDL read 95 == (0,-1))
 *     when allow_uninit95 is requested by the host controller.  Any non-zero
 *     value or HAL/read error is always rejected.  This payload has NO code path
 *     that writes block 95.
 *   - OEMINFO 98 must still hash to the value recorded in the computer-side
 *     backup before it is modified.
 *   - NVE 315 must still match the backup (or be recorded as unreadable)
 *     before it is modified.
 *   - Every write is read back and compared byte-for-byte.
 *
 * License: MITNC-1.1 (MIT + No Capture License 1.1), see LICENSE
 */

import java.io.ByteArrayOutputStream;
import java.io.FileInputStream;
import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Method;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.Arrays;

public class M5Unlock {
    static final String IFACE11 =
            "vendor.huawei.hardware.hwfactoryinterface@1.1::IHwFactoryInterface";
    static final String IFACE10 =
            "vendor.huawei.hardware.hwfactoryinterface@1.0::IHwFactoryInterface";
    static final String INST = "hwfactoryinterface_hal";
    static final String TAG = "M5Unlock";

    static final int TC_OEMINFO_READ = 0x38;
    static final int TC_OEMINFO_GETINFO = 0x3b;
    static final int TC_NV_WRITE = 0x3c;
    static final int TC_NV_READ = 0x3d;

    static Object binder;
    static String iface;
    static Class<?> parcelCls;
    static Method mWriteInterfaceToken;
    static Method mWriteInt32;
    static Method mWriteString;
    static Method mReadInt32;
    static Method mReadString;
    static Method mTransact;

    // ---------------------------------------------------------------- utils

    static void out(String s) {
        System.out.println(s);
        System.out.flush();
    }

    static void logcat(String s) {
        try {
            Class<?> c = Class.forName("android.util.Log");
            Method m = c.getMethod("i", String.class, String.class);
            m.invoke(null, TAG, s);
        } catch (Throwable ignored) {
        }
    }

    static String prop(String key) {
        try {
            Class<?> c = Class.forName("android.os.SystemProperties");
            Method m = c.getMethod("get", String.class, String.class);
            Object v = m.invoke(null, key, "");
            return v == null ? "" : (String) v;
        } catch (Throwable t) {
            return "";
        }
    }

    static String readSmallFile(String path) {
        try {
            FileInputStream in = new FileInputStream(path);
            try {
                ByteArrayOutputStream bo = new ByteArrayOutputStream();
                byte[] buf = new byte[256];
                int n;
                while ((n = in.read(buf)) > 0) bo.write(buf, 0, n);
                return new String(bo.toByteArray(), StandardCharsets.UTF_8).trim();
            } finally {
                in.close();
            }
        } catch (Throwable t) {
            return "";
        }
    }

    static String hex(byte[] b) {
        StringBuilder sb = new StringBuilder(b.length * 2);
        for (byte x : b) sb.append(String.format("%02x", x & 0xff));
        return sb.toString();
    }

    static byte[] unhex(String s) {
        s = s.trim();
        if ((s.length() & 1) != 0) throw new IllegalArgumentException("odd hex length");
        byte[] b = new byte[s.length() / 2];
        for (int i = 0; i < b.length; i++) {
            b[i] = (byte) Integer.parseInt(s.substring(i * 2, i * 2 + 2), 16);
        }
        return b;
    }

    static String sha256Hex(byte[] data) {
        try {
            MessageDigest md = MessageDigest.getInstance("SHA-256");
            return hex(md.digest(data));
        } catch (Exception e) {
            throw new RuntimeException(e);
        }
    }

    static String describeThrowable(Throwable t) {
        if (t == null) return "null";
        StringBuilder sb = new StringBuilder();
        Throwable cur = t;
        int depth = 0;
        while (cur != null && depth < 5) {
            if (depth > 0) sb.append(" -> ");
            sb.append(cur.toString());
            Throwable next = (cur instanceof InvocationTargetException)
                    ? ((InvocationTargetException) cur).getTargetException()
                    : cur.getCause();
            if (next == cur) break;
            cur = next;
            depth++;
        }
        return sb.toString();
    }

    static boolean allZero(byte[] b) {
        for (byte x : b) if (x != 0) return false;
        return true;
    }

    static boolean nveMatchesTarget(byte[] rb, byte[] target32) {
        if (rb == null || target32 == null || target32.length != 32) return false;
        if (Arrays.equals(rb, target32)) return true;
        // Some EMUI 9.1 HAL implementations append a single trailing NUL byte (len=33).
        if (rb.length == 33 && rb[32] == 0) {
            for (int i = 0; i < 32; i++) {
                if (rb[i] != target32[i]) return false;
            }
            return true;
        }
        return false;
    }

    static boolean hasFlag(String[] a, int startIdx, String flag) {
        for (int i = startIdx; i < a.length; i++) {
            if (flag.equals(a[i])) return true;
        }
        return false;
    }

    /*
     * True if the 32 raw bytes survive a Java String -> Modified UTF-8 -> byte[]
     * round trip on the HIDL string path.  Strictly matches scripts/gen-code.py:
     *   - reject NUL (0x00)
     *   - allow ASCII 0x01..0x7F
     *   - allow 2-byte 0xC2..0xDF + 1 continuation
     *   - allow 3-byte 0xE0..0xEF + 2 continuations, excluding overlong (E0 <A0)
     *     and UTF-16 surrogates (ED >=A0)
     *   - reject 4-byte sequences (0xF0+, outside BMP / surrogate pairs in Java)
     */
    static boolean utf8RoundTripSafe(byte[] b) {
        if (b == null || b.length != 32) return false;
        int i = 0;
        while (i < b.length) {
            int c = b[i] & 0xff;
            int k;
            if (c == 0) {
                return false;
            } else if (c >= 0x01 && c <= 0x7f) {
                k = 1;
            } else if (c >= 0xc2 && c <= 0xdf) {
                k = 2;
            } else if (c >= 0xe0 && c <= 0xef) {
                k = 3;
            } else {
                return false;
            }
            if (i + k > b.length) return false;
            for (int j = 1; j < k; j++) {
                int cont = b[i + j] & 0xff;
                if (cont < 0x80 || cont > 0xbf) return false;
            }
            if (k == 3) {
                int b1 = b[i + 1] & 0xff;
                if (c == 0xe0 && b1 < 0xa0) return false;
                if (c == 0xed && b1 >= 0xa0) return false;
            }
            i += k;
        }
        try {
            String s = new String(b, StandardCharsets.UTF_8);
            byte[] rt = s.getBytes(StandardCharsets.UTF_8);
            return Arrays.equals(b, rt);
        } catch (Throwable t) {
            return false;
        }
    }

    // ---------------------------------------------------------------- HAL

    static void initHal() throws Exception {
        Class<?> hwBinder = Class.forName("android.os.HwBinder");
        Method getService = hwBinder.getMethod("getService", String.class, String.class);
        Object b = null;
        try {
            b = getService.invoke(null, IFACE11, INST);
            if (b != null) iface = IFACE11;
        } catch (Throwable ignored) {
        }
        if (b == null) {
            try {
                b = getService.invoke(null, IFACE10, INST);
                if (b != null) iface = IFACE10;
            } catch (Throwable ignored) {
            }
        }
        if (b == null) throw new IllegalStateException("HwBinder.getService returned null");
        binder = b;

        parcelCls = Class.forName("android.os.HwParcel");
        Class<?> ihw = Class.forName("android.os.IHwBinder");
        mTransact = ihw.getMethod("transact", int.class, parcelCls, parcelCls, int.class);
        mWriteInterfaceToken = parcelCls.getMethod("writeInterfaceToken", String.class);
        mWriteInt32 = parcelCls.getMethod("writeInt32", int.class);
        mWriteString = parcelCls.getMethod("writeString", String.class);
        mReadInt32 = parcelCls.getMethod("readInt32");
        mReadString = parcelCls.getMethod("readString");
    }

    static Object newParcel() throws Exception {
        java.lang.reflect.Constructor<?> c = parcelCls.getDeclaredConstructor();
        c.setAccessible(true);
        return c.newInstance();
    }

    static void callTransact(int code, Object req, Object rep) throws Exception {
        mTransact.invoke(binder, code, req, rep, 0);
    }

    static int readInt(Object rep) throws Exception {
        return (Integer) mReadInt32.invoke(rep);
    }

    static String readStr(Object rep) throws Exception {
        return (String) mReadString.invoke(rep);
    }

    /*
     * Read one OEMINFO block.
     * Prefer the binary-safe JNI byte-array path (HwOemInfoCustEx), because
     * raw HwParcel.readString() truncates at embedded NUL bytes (such as
     * OEMINFO 95 all-zero or OEMINFO 98 "PRF\0...") and HAL reply int counts
     * can vary across firmware versions. Fall back to raw HIDL 0x38 only if
     * the JNI helper is unavailable.
     */
    static byte[] readOeminfo(int idx, int expectLen) throws Exception {
        Throwable first = null;
        StringBuilder diag = new StringBuilder();
        try {
            byte[] b = jniGetBytes(idx, expectLen);
            if (b != null && b.length > 0 && (expectLen <= 0 || b.length >= expectLen)) return b;
            if (b == null) {
                diag.append("jni=null");
                first = new IllegalStateException("JNI getByteArrayFromOeminfo(" + idx + ") returned null");
            } else {
                diag.append("jni=len(").append(b.length).append("<").append(expectLen).append(")");
                first = new IllegalStateException("JNI getByteArrayFromOeminfo(" + idx
                        + ") returned " + b.length + " bytes, expected >= " + expectLen);
            }
        } catch (Throwable t) {
            first = t;
            diag.append("jni=").append(describeThrowable(t));
        }
        int[] secondArgs = new int[]{expectLen, 0};
        for (int second : secondArgs) {
            // Try both 3-int header (status, ret, datalen) and 2-int header (status, ret).
            for (int headerInts : new int[]{3, 2}) {
                try {
                    Object req = newParcel();
                    Object rep = newParcel();
                    mWriteInterfaceToken.invoke(req, iface);
                    mWriteInt32.invoke(req, idx);
                    mWriteInt32.invoke(req, second);
                    callTransact(TC_OEMINFO_READ, req, rep);
                    int status = readInt(rep);
                    int ret = readInt(rep);
                    int datalen = (headerInts == 3) ? readInt(rep) : expectLen;
                    String data = readStr(rep);
                    byte[] raw = data.getBytes(StandardCharsets.UTF_8);
                    if (status == 0 && ret == 0 && datalen > 0 && datalen <= raw.length) {
                        byte[] out = new byte[datalen];
                        System.arraycopy(raw, 0, out, 0, datalen);
                        return out;
                    }
                    String msg = "hidl(" + second + ",h" + headerInts + "):status=" + status
                            + ",ret=" + ret + ",datalen=" + datalen + ",rawlen=" + raw.length;
                    diag.append("; ").append(msg);
                    if (first == null) {
                        first = new IllegalStateException("oeminfo_Read(" + idx + ") " + msg);
                    }
                } catch (Throwable t) {
                    diag.append("; hidl(").append(second).append(",h").append(headerInts)
                            .append(")=").append(describeThrowable(t));
                    if (first == null) first = t;
                }
            }
        }
        throw new IllegalStateException("readOeminfo(" + idx + ") failed [" + diag + "]", first);
    }

    static int[] oeminfoGetInfo(int idx) throws Exception {
        Object req = newParcel();
        Object rep = newParcel();
        mWriteInterfaceToken.invoke(req, iface);
        mWriteInt32.invoke(req, idx);
        callTransact(TC_OEMINFO_GETINFO, req, rep);
        int status = readInt(rep);
        int a = readInt(rep);
        int b = readInt(rep);
        return new int[]{status, a, b};
    }

    static int[] hidlOeminfoReadStatusRet(int idx, int len) throws Exception {
        Object req = newParcel();
        Object rep = newParcel();
        mWriteInterfaceToken.invoke(req, iface);
        mWriteInt32.invoke(req, idx);
        mWriteInt32.invoke(req, len);
        callTransact(TC_OEMINFO_READ, req, rep);
        int status = readInt(rep);
        int ret = readInt(rep);
        return new int[]{status, ret};
    }

    static String oeminfoGetInfoDiag(int idx) {
        try {
            int[] r = oeminfoGetInfo(idx);
            return "status=" + r[0] + ",a=" + r[1] + ",b=" + r[2];
        } catch (Throwable t) {
            return describeThrowable(t);
        }
    }

    static String probeOeminfo95Diag() {
        StringBuilder sb = new StringBuilder();
        sb.append("getinfo(95)=").append(oeminfoGetInfoDiag(95));
        sb.append("; getinfo(98)=").append(oeminfoGetInfoDiag(98));
        for (int len : new int[]{1, 8, 512}) {
            sb.append("; jni95(").append(len).append(")=");
            try {
                byte[] b = jniGetBytes(95, len);
                if (b == null) {
                    sb.append("null");
                } else {
                    int show = Math.min(b.length, 16);
                    sb.append("len=").append(b.length).append(",head=").append(hex(Arrays.copyOf(b, show)));
                }
            } catch (Throwable t) {
                sb.append(describeThrowable(t));
            }
        }
        return sb.toString();
    }

    static final class Oem95Check {
        final String status; // ZERO, NONZERO, UNINITIALIZED, ERROR
        final byte[] data;
        final String error;
        final String probe;

        Oem95Check(String status, byte[] data, String error, String probe) {
            this.status = status;
            this.data = data;
            this.error = error;
            this.probe = probe;
        }
    }

    /*
     * Strictly classify OEMINFO block 95 (Phone finder / Huawei account lock state).
     *   - ZERO          : block 95 exists and is all 0x00 bytes.
     *   - NONZERO       : block 95 exists and has at least one non-zero byte (LOCKED).
     *   - UNINITIALIZED : block 95 does not exist on this device AND all 3 checks prove
     *                     the OEMINFO HAL is healthy rather than failing:
     *                       1) getinfo(98) == (0, 0, >=1) and readOeminfo(98, 512) returns 512 bytes
     *                       2) getinfo(95) == (0, -1, 0)
     *                       3) jniGetBytes(95, 4) == null and HIDL read(95, 4) == (0, -1)
     *   - ERROR         : anything else (always rejected on write paths).
     */
    static Oem95Check checkOeminfo95() {
        try {
            byte[] b95 = readOeminfo(95, 4);
            if (b95.length > 0 && allZero(b95)) {
                return new Oem95Check("ZERO", b95, null, null);
            }
            return new Oem95Check("NONZERO", b95, null, null);
        } catch (Throwable readErr) {
            String errStr = describeThrowable(readErr);
            String probe = probeOeminfo95Diag();
            try {
                int[] info98 = oeminfoGetInfo(98);
                int[] info95 = oeminfoGetInfo(95);
                byte[] b98 = readOeminfo(98, 512);
                byte[] j95 = jniGetBytes(95, 4);
                int[] h95 = hidlOeminfoReadStatusRet(95, 4);
                boolean halHealthy = info98[0] == 0 && info98[1] == 0 && info98[2] >= 1
                        && b98 != null && b98.length == 512;
                boolean slot95Absent = info95[0] == 0 && info95[1] == -1 && info95[2] == 0
                        && j95 == null && h95[0] == 0 && h95[1] == -1;
                if (halHealthy && slot95Absent) {
                    return new Oem95Check("UNINITIALIZED", null, errStr, probe);
                }
            } catch (Throwable ignored) {
            }
            return new Oem95Check("ERROR", null, errStr, probe);
        }
    }

    /*
     * Read an NVE item via nv_common_read (0x3d).
     * Reply: int32 status, int32 ret, hidl_string data.  The HAL returns raw
     * bytes in a hidl_string; if those bytes are not valid UTF-8, readString()
     * throws.
     */
    static byte[] readNve(int idx, String name, int len) throws Exception {
        Object req = newParcel();
        Object rep = newParcel();
        mWriteInterfaceToken.invoke(req, iface);
        mWriteInt32.invoke(req, idx);
        mWriteString.invoke(req, name);
        mWriteInt32.invoke(req, len);
        callTransact(TC_NV_READ, req, rep);
        int status = readInt(rep);
        if (status != 0) throw new IllegalStateException("nv_common_read(" + idx + ") status=" + status);
        int ret = readInt(rep);
        if (ret != 0) throw new IllegalStateException("nv_common_read(" + idx + ") ret=" + ret);
        String data = readStr(rep);
        return data.getBytes(StandardCharsets.UTF_8);
    }

    static int[] writeNve(int idx, String name, byte[] data) throws Exception {
        if (!utf8RoundTripSafe(data)) {
            throw new IllegalArgumentException("NVE data is not UTF-8 round-trip safe");
        }
        String s = new String(data, StandardCharsets.UTF_8);
        Object req = newParcel();
        Object rep = newParcel();
        mWriteInterfaceToken.invoke(req, iface);
        mWriteInt32.invoke(req, idx);
        mWriteString.invoke(req, name);
        mWriteInt32.invoke(req, data.length);
        mWriteString.invoke(req, s);
        callTransact(TC_NV_WRITE, req, rep);
        int status = readInt(rep);
        int ret = -999;
        try {
            ret = readInt(rep);
        } catch (Throwable ignored) {
        }
        return new int[]{status, ret};
    }

    // ------------------------------------------------------- JNI fallback

    static Class<?> oemClass() throws Exception {
        return Class.forName("com.huawei.android.os.HwOemInfoCustEx");
    }

    static byte[] jniGetBytes(int idx, int len) throws Exception {
        Class<?> c = oemClass();
        Method m;
        try {
            m = c.getDeclaredMethod("getByteArrayFromOeminfo", int.class, int.class);
        } catch (NoSuchMethodException e) {
            m = c.getDeclaredMethod("native_getByteArrayFromOeminfo", int.class, int.class);
        }
        m.setAccessible(true);
        Object r = m.invoke(null, idx, len);
        return r instanceof byte[] ? (byte[]) r : null;
    }

    static int jniWriteBytes(int idx, int len, byte[] data) throws Exception {
        Class<?> c = oemClass();
        Method m;
        try {
            m = c.getDeclaredMethod("writeByteArrayToOeminfo", int.class, int.class, byte[].class);
        } catch (NoSuchMethodException e) {
            m = c.getDeclaredMethod("native_writeByteArrayToOeminfo", int.class, int.class, byte[].class);
        }
        m.setAccessible(true);
        Object r = m.invoke(null, idx, len, data);
        return r instanceof Integer ? (Integer) r : -1;
    }

    /*
     * Write OEMINFO block 98 (512 bytes).
     * Primary path: HwOemInfoCustEx.writeByteArrayToOeminfo(98, 512, data)
     * (binary safe, same channel used by the Method 3 tests).
     * Fallback: binder transact 0x39 (int 98, int 1, string) as recorded in
     * the 2026-10-26 tutorial; it only writes the leading bytes, so it is
     * accepted only if the full 512-byte readback matches.
     * Returns 1 if readback matches, 0 otherwise.
     */
    static int writeOeminfo98(byte[] data512) throws Exception {
        try {
            int rc = jniWriteBytes(98, 512, data512);
            out("OEMINFO98_JNI_RC=" + rc);
        } catch (Throwable t) {
            out("OEMINFO98_JNI_ERROR=" + describeThrowable(t));
        }
        byte[] rb = null;
        try {
            rb = readOeminfo(98, 512);
        } catch (Throwable t) {
            out("OEMINFO98_JNI_READBACK_ERROR=" + describeThrowable(t));
        }
        if (rb != null && Arrays.equals(rb, data512)) return 1;

        try {
            String s4 = new String(data512, 0, 4, StandardCharsets.UTF_8);
            Object req = newParcel();
            Object rep = newParcel();
            mWriteInterfaceToken.invoke(req, iface);
            mWriteInt32.invoke(req, 98);
            mWriteInt32.invoke(req, 1);
            mWriteString.invoke(req, s4);
            callTransact(0x39, req, rep);
            int status = readInt(rep);
            int ret = -999;
            try {
                ret = readInt(rep);
            } catch (Throwable ignored) {
            }
            out("OEMINFO98_BINDER_STATUS=" + status + " ret=" + ret);
        } catch (Throwable t) {
            out("OEMINFO98_BINDER_ERROR=" + describeThrowable(t));
        }
        try {
            rb = readOeminfo(98, 512);
        } catch (Throwable t) {
            out("OEMINFO98_BINDER_READBACK_ERROR=" + describeThrowable(t));
            return 0;
        }
        return (rb != null && Arrays.equals(rb, data512)) ? 1 : 0;
    }

    // ------------------------------------------------------------- commands

    static void cmdInfo() throws Exception {
        out("BOOT_ID=" + readSmallFile("/proc/sys/kernel/random/boot_id"));
        out("DEVICE=" + prop("ro.product.device"));
        out("MODEL=" + prop("ro.product.model"));
        out("PLATFORM=" + prop("ro.board.platform"));
        out("SDK=" + prop("ro.build.version.sdk"));
        out("DISPLAY_ID=" + prop("ro.build.display.id"));
        out("SECURITY_PATCH=" + prop("ro.build.version.security_patch"));
        try {
            initHal();
            out("HAL=OK");
            out("HAL_IFACE=" + iface);
        } catch (Throwable t) {
            out("HAL=FAIL");
            out("HAL_ERROR=" + t);
        }
    }

    static void cmdReadall() throws Exception {
        out("BOOT_ID=" + readSmallFile("/proc/sys/kernel/random/boot_id"));
        out("DEVICE=" + prop("ro.product.device"));
        out("MODEL=" + prop("ro.product.model"));
        out("PLATFORM=" + prop("ro.board.platform"));
        out("SDK=" + prop("ro.build.version.sdk"));
        out("DISPLAY_ID=" + prop("ro.build.display.id"));
        initHal();
        out("HAL_IFACE=" + iface);

        Oem95Check c95 = checkOeminfo95();
        out("OEMINFO95_STATUS=" + c95.status);
        if (c95.data != null) {
            out("OEMINFO95_LEN=" + c95.data.length);
            out("OEMINFO95_HEX=" + hex(c95.data));
        } else {
            if (c95.error != null) out("OEMINFO95_ERROR=" + c95.error);
            if (c95.probe != null) out("OEMINFO95_PROBE=" + c95.probe);
        }

        try {
            byte[] b98 = readOeminfo(98, 512);
            out("OEMINFO98_LEN=" + b98.length);
            if (b98.length >= 4) {
                out("OEMINFO98_HEAD4=" + hex(Arrays.copyOf(b98, 4)));
            }
            out("OEMINFO98_SHA256=" + sha256Hex(b98));
            out("OEMINFO98_HEX=" + hex(b98));
        } catch (Throwable t) {
            out("OEMINFO98_ERROR=" + describeThrowable(t));
        }

        try {
            byte[] n315 = readNve(315, "USRKEY", 32);
            out("NVE315_STATUS=OK");
            out("NVE315_LEN=" + n315.length);
            out("NVE315_HEX=" + hex(n315));
        } catch (Throwable t) {
            out("NVE315_STATUS=UNREADABLE");
            out("NVE315_ERROR=" + describeThrowable(t));
        }
        out("RESULT=OK");
    }

    // Every write path calls this first: Phone finder / Huawei account state
    // must be all zero, OR strictly verified as an uninitialized slot when
    // explicitly authorized by the host backup check. There is no code path
    // in this payload that writes OEMINFO block 95.
    static boolean requireOeminfo95Safe(boolean allowUninitialized) {
        Oem95Check c95 = checkOeminfo95();
        out("OEMINFO95_STATUS=" + c95.status);
        if ("ZERO".equals(c95.status)) {
            out("OEMINFO95_HEX=" + hex(c95.data));
            return true;
        }
        if ("NONZERO".equals(c95.status)) {
            out("OEMINFO95_HEX=" + hex(c95.data));
            out("RESULT=FAIL reason=oeminfo95_nonzero_exit_huawei_account_first");
            return false;
        }
        if ("UNINITIALIZED".equals(c95.status)) {
            if (c95.probe != null) out("OEMINFO95_PROBE=" + c95.probe);
            if (allowUninitialized) {
                return true;
            }
            out("RESULT=FAIL reason=oeminfo95_uninitialized_not_allowed");
            return false;
        }
        if (c95.error != null) out("OEMINFO95_ERROR=" + c95.error);
        if (c95.probe != null) out("OEMINFO95_PROBE=" + c95.probe);
        out("RESULT=FAIL reason=oeminfo95_read_error");
        return false;
    }

    /*
     * write <sha256hex(64)> <expected98sha256(64)> <nve315mode: unreadable|hex> <expected315hex(64)|-> [skip98] [allow_uninit95]
     */
    static void cmdWrite(String[] a) throws Exception {
        if (a.length < 4) {
            out("RESULT=FAIL reason=bad_args");
            return;
        }
        byte[] target315 = unhex(a[1]);
        if (target315.length != 32) {
            out("RESULT=FAIL reason=bad_sha_length");
            return;
        }
        if (!utf8RoundTripSafe(target315)) {
            out("RESULT=FAIL reason=sha_not_utf8_safe");
            return;
        }
        String expect98sha = a[2].toLowerCase();
        String nveMode = a[3];
        String expect315hex = a.length > 4 ? a[4].toLowerCase() : "";
        boolean skip98 = hasFlag(a, 5, "skip98");
        boolean allowUninit95 = hasFlag(a, 5, "allow_uninit95");

        initHal();
        out("HAL_IFACE=" + iface);

        // 1. Hard guard: Phone finder / Huawei account state must be zero (or strictly verified empty slot).
        if (!requireOeminfo95Safe(allowUninit95)) {
            return;
        }

        // 2. OEMINFO 98 must match the computer-side backup (even when skip98 is set, as a HAL sanity check).
        byte[] b98 = readOeminfo(98, 512);
        if (b98.length != 512) {
            out("RESULT=FAIL reason=oeminfo98_bad_len_" + b98.length);
            return;
        }
        String cur98sha = sha256Hex(b98);
        out("OEMINFO98_BEFORE_SHA256=" + cur98sha);
        if (!cur98sha.equalsIgnoreCase(expect98sha)) {
            out("RESULT=FAIL reason=oeminfo98_changed_since_backup");
            return;
        }

        // 3. NVE 315 must match the backup (or the backup must say unreadable).
        //    Exception: if NVE 315 already equals the target (a previous run
        //    wrote NVE and skipped/failed at OEMINFO 98), allow resuming.
        byte[] cur315Bytes = null;
        String cur315 = null;
        try {
            cur315Bytes = readNve(315, "USRKEY", 32);
            cur315 = hex(cur315Bytes);
            out("NVE315_BEFORE_LEN=" + cur315Bytes.length);
            out("NVE315_BEFORE_HEX=" + cur315);
        } catch (Throwable t) {
            out("NVE315_BEFORE_UNREADABLE=" + t);
        }
        boolean nveAlready = nveMatchesTarget(cur315Bytes, target315);
        if (nveAlready) {
            out("NVE315_ALREADY_TARGET=1");
        } else {
            if ("hex".equals(nveMode)) {
                if (cur315 == null || !cur315.equalsIgnoreCase(expect315hex)) {
                    out("RESULT=FAIL reason=nve315_changed_since_backup");
                    return;
                }
            } else if ("unreadable".equals(nveMode)) {
                if (cur315 != null) {
                    // It is readable now: still require an explicit match if provided.
                    if (!expect315hex.isEmpty() && !"-".equals(expect315hex)
                            && !cur315.equalsIgnoreCase(expect315hex)) {
                        out("RESULT=FAIL reason=nve315_changed_since_backup");
                        return;
                    }
                }
            } else {
                out("RESULT=FAIL reason=bad_nve_mode");
                return;
            }

            // 4. Write NVE 315 and verify byte-for-byte.
            int[] wrc = writeNve(315, "USRKEY", target315);
            out("NVE315_WRITE_STATUS=" + wrc[0] + " ret=" + wrc[1]);
            if (wrc[0] != 0) {
                out("RESULT=FAIL reason=nve315_write_status_" + wrc[0]);
                return;
            }
            byte[] rb315 = readNve(315, "USRKEY", 32);
            out("NVE315_READBACK_LEN=" + rb315.length);
            out("NVE315_READBACK_HEX=" + hex(rb315));
            if (!nveMatchesTarget(rb315, target315)) {
                out("RESULT=FAIL reason=nve315_verify_failed");
                return;
            }
        }
        out("NVE315_WRITE=OK");

        // 5. Optionally skip OEMINFO 98 (e.g. EU EMUI 9.1 already showing FRP Unlock).
        if (skip98) {
            out("OEMINFO98_WRITE=SKIPPED");
            out("RESULT=OK");
            return;
        }

        // 6. Patch OEMINFO 98 bytes [0..3] to "FRP\0" while preserving bytes [4..511], then verify.
        byte[] new98 = Arrays.copyOf(b98, b98.length);
        new98[0] = 'F';
        new98[1] = 'R';
        new98[2] = 'P';
        new98[3] = 0;
        int rc;
        try {
            rc = writeOeminfo98(new98);
        } catch (Throwable t) {
            out("OEMINFO98_WRITE_ERROR=" + t);
            out("RESULT=FAIL reason=oeminfo98_write_exception_partial_nve_written");
            return;
        }
        out("OEMINFO98_WRITE_RC=" + rc);
        if (rc != 1) {
            out("OEMINFO98_AFTER_SHA256=" + sha256Hex(readOeminfo(98, 512)));
            out("RESULT=FAIL reason=oeminfo98_verify_failed_partial_nve_written");
            return;
        }
        out("OEMINFO98_AFTER_SHA256=" + sha256Hex(new98));
        out("OEMINFO98_WRITE=OK");
        out("RESULT=OK");
    }

    static void cmdWrite98(String[] a) throws Exception {
        if (a.length < 2) {
            out("RESULT=FAIL reason=bad_args");
            return;
        }
        byte[] target = unhex(a[1]);
        if (target.length != 512) {
            out("RESULT=FAIL reason=bad_len");
            return;
        }
        boolean allowUninit95 = hasFlag(a, 2, "allow_uninit95");
        initHal();
        if (!requireOeminfo95Safe(allowUninit95)) {
            return;
        }
        byte[] cur = readOeminfo(98, 512);
        out("OEMINFO98_BEFORE_SHA256=" + sha256Hex(cur));
        int rc = writeOeminfo98(target);
        out("OEMINFO98_WRITE_RC=" + rc);
        byte[] rb = readOeminfo(98, 512);
        out("OEMINFO98_AFTER_SHA256=" + sha256Hex(rb));
        if (!Arrays.equals(rb, target)) {
            out("RESULT=FAIL reason=verify_failed");
            return;
        }
        out("RESULT=OK");
    }

    static void cmdWrite315(String[] a) throws Exception {
        if (a.length < 2) {
            out("RESULT=FAIL reason=bad_args");
            return;
        }
        byte[] target = unhex(a[1]);
        if (target.length != 32 || !utf8RoundTripSafe(target)) {
            out("RESULT=FAIL reason=not_utf8_safe");
            return;
        }
        boolean allowUninit95 = hasFlag(a, 2, "allow_uninit95");
        initHal();
        if (!requireOeminfo95Safe(allowUninit95)) {
            return;
        }
        int[] wrc = writeNve(315, "USRKEY", target);
        out("NVE315_WRITE_STATUS=" + wrc[0] + " ret=" + wrc[1]);
        byte[] rb = readNve(315, "USRKEY", 32);
        out("NVE315_READBACK_LEN=" + rb.length);
        out("NVE315_READBACK_HEX=" + hex(rb));
        if (!nveMatchesTarget(rb, target)) {
            out("RESULT=FAIL reason=verify_failed");
            return;
        }
        out("RESULT=OK");
    }

    public static void main(String[] args) {
        try {
            String cmd = args.length == 0 ? "info" : args[0];
            if ("info".equals(cmd)) {
                cmdInfo();
            } else if ("readall".equals(cmd)) {
                cmdReadall();
            } else if ("write".equals(cmd)) {
                cmdWrite(args);
            } else if ("write98".equals(cmd)) {
                cmdWrite98(args);
            } else if ("write315".equals(cmd)) {
                cmdWrite315(args);
            } else {
                out("RESULT=FAIL reason=unknown_command");
            }
        } catch (Throwable t) {
            out("RESULT=FAIL reason=exception");
            out("EXCEPTION=" + t);
            t.printStackTrace(System.out);
        }
    }
}
