#!/usr/bin/env python3
r"""uiprobe's clipboard helper, built in memory as a DEX file inside a jar.

Stdlib only: no Android SDK, no JDK, no network, and nothing is written to a
file here. `build_jar` returns the bytes of ``uiprobe-clip.jar`` (a zip
holding only ``classes.dex``); `pinned_jar` returns them only when their
SHA-256 is `JAR_SHA256`, the hash of the jar that was tried on API 24, 36 and
37 emulators. The jar is pushed to the device by ``type --via clipboard`` and
run with ``app_process``. The code is uiprobe's own: it was written by hand
from the DEX format pages and copies nothing from scrcpy or Android.

Format references, recalled from memory (not re-read for this file):
    DEX layout  source.android.com/docs/core/runtime/dex-format, version 035
    opcodes     source.android.com/docs/core/runtime/dalvik-bytecode
    formats     source.android.com/docs/core/runtime/instruction-formats
Comments name the spec's items ("header_item", "code_item", ...).

The class, written as the Java it stands for (never compiled):

    package uiprobe;
    public class ClipHelper {
      public static void main(String[] args) {
        try {
          new File("/data/local/tmp/uiprobe-clip.jar").delete();
          ByteArrayOutputStream buf = new ByteArrayOutputStream();
          for (int b; (b = System.in.read()) != '\n';) {
            // The input ended before the line did: the caller gave up or the
            // connection broke. Leave the clipboard as it is. (The bytecode
            // jumps to the exit at the end of main, outside this try.)
            if (b < 0) System.exit(1);
            buf.write(b);
          }
          String text = buf.toString("UTF-8");
          Object binder = Class.forName("android.os.ServiceManager")
              .getMethod("getService", String.class).invoke(null, "clipboard");
          Object clipboard = Class.forName("android.content.IClipboard$Stub")
              .getMethod("asInterface", IBinder.class).invoke(null, binder);
          set(clipboard, ClipData.newPlainText(null, text));
          System.out.println("ok");
          System.out.flush();
          try {  // clear on any byte on stdin, after 15 s, or on any error
            for (int i = 150; i > 0; i--) {
              if (System.in.available() > 0) break;
              Thread.sleep(100);
            }
          } catch (Throwable ignored) {}
          set(clipboard, ClipData.newPlainText(null, ""));
          System.out.println("cleared");
          System.exit(0);
        } catch (Throwable t) {
          Throwable c = t.getCause();
          System.out.println("error: " + (c != null ? c : t).getClass().getName());
          System.exit(1);
        }
      }

      // Arguments by parameter type: ClipData -> clip; first String -> pkg,
      // later Strings (attributionTag) -> null; int (userId, deviceId) -> 0.
      private static void set(Object clipboard, Object clip) throws Exception {
        Method[] ms = Class.forName("android.content.IClipboard").getMethods();
        int i = 0;
        while (true) {
          if (i >= ms.length) throw new NoSuchMethodException();
          if (ms[i].getName().equals("setPrimaryClip")) break;
          i++;
        }
        Class<?>[] types = ms[i].getParameterTypes();
        if (types.length > 5) throw new NoSuchMethodException();
        Object[] args = new Object[types.length];
        String pkg = "com.android.shell";
        for (int j = 0; j < types.length; j++) {
          if (types[j] == ClipData.class) args[j] = clip;
          else if (types[j] == String.class) { args[j] = pkg; pkg = null; }
          else if (types[j] == Integer.TYPE) args[j] = Integer.valueOf(0);
          else throw new NoSuchMethodException();
        }
        ms[i].invoke(clipboard, args);
      }
    }
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Final

DEVICE_JAR: Final = "/data/local/tmp/uiprobe-clip.jar"
"""Where the jar goes on the device; the helper deletes this exact path itself."""

JAR_SHA256: Final = "1b0ebd2892e8ec5cd49226c1ed30ffa776cb9bcc605f8d7a207c3c7f1432be0f"
"""SHA-256 of the 2,990-byte jar that `build_jar` must return (the one tried on
emulators). uiprobe never sends other bytes."""

NO_INDEX: Final = 0xFFFFFFFF
ACC_PUBLIC, ACC_PRIVATE, ACC_STATIC = 0x1, 0x2, 0x8


@dataclass(frozen=True)
class Str:
    """A string_ids reference."""

    value: str


@dataclass(frozen=True)
class Type:
    """A type_ids reference, by descriptor."""

    desc: str


@dataclass(frozen=True)
class Field:
    """A field_ids reference."""

    cls: str
    name: str
    type: str


@dataclass(frozen=True)
class Meth:
    """A method_ids reference; ``sig`` is a descriptor such as ``(I)V``."""

    cls: str
    name: str
    sig: str

    @property
    def params(self) -> tuple[str, ...]:
        """Return the parameter descriptors."""
        return split_descriptors(self.sig[1 : self.sig.index(")")])

    @property
    def ret(self) -> str:
        """Return the return-type descriptor."""
        return self.sig[self.sig.index(")") + 1 :]


type Operand = int | str | Str | Type | Field | Meth
type Insn = tuple[Operand, ...]  # (mnemonic, operands...); a bare str is a label


@dataclass(frozen=True)
class MethodDef:
    """A method of the class, with its code and try ranges (start, end, handler)."""

    ref: Meth
    access: int
    registers: int
    code: list[Insn | str]
    tries: list[tuple[str, str, str]]


def split_descriptors(s: str) -> tuple[str, ...]:
    """Split concatenated type descriptors (spec: "TypeDescriptor semantics")."""
    out: list[str] = []
    i = 0
    while i < len(s):
        j = i
        while s[j] == "[":
            j += 1
        j = s.index(";", j) if s[j] == "L" else j
        out.append(s[i : j + 1])
        i = j + 1
    return tuple(out)


def shorty(ret: str, params: tuple[str, ...]) -> str:
    """Return the ShortyDescriptor of a prototype."""
    return "".join("L" if d[0] in "L[" else d for d in (ret, *params))


def words(params: tuple[str, ...]) -> int:
    """Return the register words the parameters take (J and D take two)."""
    return sum(2 if d in ("J", "D") else 1 for d in params)


# --- the program -----------------------------------------------------------

OBJ, STR, CLS = "Ljava/lang/Object;", "Ljava/lang/String;", "Ljava/lang/Class;"
CLIPDATA, SELF = "Landroid/content/ClipData;", "Luiprobe/ClipHelper;"
M_REFL, PS, IS = (
    "Ljava/lang/reflect/Method;",
    "Ljava/io/PrintStream;",
    "Ljava/io/InputStream;",
)
BAOS, FILE = "Ljava/io/ByteArrayOutputStream;", "Ljava/io/File;"
NSME = "Ljava/lang/NoSuchMethodException;"

FOR_NAME = Meth(CLS, "forName", f"({STR}){CLS}")
GET_METHOD = Meth(CLS, "getMethod", f"({STR}[{CLS}){M_REFL}")
GET_METHODS = Meth(CLS, "getMethods", f"()[{M_REFL}")
CLASS_NAME = Meth(CLS, "getName", f"(){STR}")
INVOKE = Meth(M_REFL, "invoke", f"({OBJ}[{OBJ}){OBJ}")
METHOD_NAME = Meth(M_REFL, "getName", f"(){STR}")
PARAM_TYPES = Meth(M_REFL, "getParameterTypes", f"()[{CLS}")
EQUALS = Meth(STR, "equals", f"({OBJ})Z")
CONCAT = Meth(STR, "concat", f"({STR}){STR}")
GET_CLASS = Meth(OBJ, "getClass", f"(){CLS}")
GET_CAUSE = Meth("Ljava/lang/Throwable;", "getCause", "()Ljava/lang/Throwable;")
PRINTLN = Meth(PS, "println", f"({STR})V")
FLUSH = Meth(PS, "flush", "()V")
READ = Meth(IS, "read", "()I")
AVAILABLE = Meth(IS, "available", "()I")
EXIT = Meth("Ljava/lang/System;", "exit", "(I)V")
SLEEP = Meth("Ljava/lang/Thread;", "sleep", "(J)V")
BAOS_INIT = Meth(BAOS, "<init>", "()V")
BAOS_WRITE = Meth(BAOS, "write", "(I)V")
BAOS_TO_STRING = Meth(BAOS, "toString", f"({STR}){STR}")
FILE_INIT = Meth(FILE, "<init>", f"({STR})V")
FILE_DELETE = Meth(FILE, "delete", "()Z")
NEW_PLAIN_TEXT = Meth(
    CLIPDATA,
    "newPlainText",
    f"(Ljava/lang/CharSequence;Ljava/lang/CharSequence;){CLIPDATA}",
)
VALUE_OF = Meth("Ljava/lang/Integer;", "valueOf", "(I)Ljava/lang/Integer;")
NSME_INIT = Meth(NSME, "<init>", "()V")
MAIN = Meth(SELF, "main", f"([{STR})V")
SET = Meth(SELF, "set", f"({OBJ}{OBJ})V")
SYSTEM_IN = Field("Ljava/lang/System;", "in", IS)
SYSTEM_OUT = Field("Ljava/lang/System;", "out", PS)
INTEGER_TYPE = Field("Ljava/lang/Integer;", "TYPE", CLS)

# main: v0-v6 locals, v7 = args. v3 stays 0 (index 0 and null), v5 = binder,
# then the IClipboard proxy; v6 = text, then the wait counter.
MAIN_CODE: list[Insn | str] = [
    "start",
    ("new-instance", 0, Type(FILE)),
    ("const-string", 1, Str(DEVICE_JAR)),
    ("invoke-direct", FILE_INIT, 0, 1),
    ("invoke-virtual", FILE_DELETE, 0),
    ("new-instance", 0, Type(BAOS)),
    ("invoke-direct", BAOS_INIT, 0),
    ("sget-object", 1, SYSTEM_IN),
    ("const/16", 2, 10),
    "read",
    ("invoke-virtual", READ, 1),
    ("move-result", 3),
    ("if-ltz", 3, "quit"),
    ("if-eq", 3, 2, "got_text"),
    ("invoke-virtual", BAOS_WRITE, 0, 3),
    ("goto", "read"),
    "got_text",
    ("const-string", 1, Str("UTF-8")),
    ("invoke-virtual", BAOS_TO_STRING, 0, 1),
    ("move-result-object", 6),
    ("const/4", 1, 1),
    ("const/4", 3, 0),
    ("const-string", 0, Str("android.os.ServiceManager")),
    ("invoke-static", FOR_NAME, 0),
    ("move-result-object", 0),
    ("new-array", 2, 1, Type(f"[{CLS}")),
    ("const-class", 4, Type(STR)),
    ("aput-object", 4, 2, 3),
    ("const-string", 4, Str("getService")),
    ("invoke-virtual", GET_METHOD, 0, 4, 2),
    ("move-result-object", 0),
    ("new-array", 2, 1, Type(f"[{OBJ}")),
    ("const-string", 4, Str("clipboard")),
    ("aput-object", 4, 2, 3),
    ("invoke-virtual", INVOKE, 0, 3, 2),
    ("move-result-object", 5),
    ("const-string", 0, Str("android.content.IClipboard$Stub")),
    ("invoke-static", FOR_NAME, 0),
    ("move-result-object", 0),
    ("new-array", 2, 1, Type(f"[{CLS}")),
    ("const-class", 4, Type("Landroid/os/IBinder;")),
    ("aput-object", 4, 2, 3),
    ("const-string", 4, Str("asInterface")),
    ("invoke-virtual", GET_METHOD, 0, 4, 2),
    ("move-result-object", 0),
    ("new-array", 2, 1, Type(f"[{OBJ}")),
    ("aput-object", 5, 2, 3),
    ("invoke-virtual", INVOKE, 0, 3, 2),
    ("move-result-object", 5),
    ("invoke-static", NEW_PLAIN_TEXT, 3, 6),
    ("move-result-object", 0),
    ("invoke-static", SET, 5, 0),
    ("sget-object", 0, SYSTEM_OUT),
    ("const-string", 1, Str("ok")),
    ("invoke-virtual", PRINTLN, 0, 1),
    ("invoke-virtual", FLUSH, 0),
    ("const/16", 6, 150),
    "wait",
    ("sget-object", 0, SYSTEM_IN),
    ("invoke-virtual", AVAILABLE, 0),
    ("move-result", 1),
    ("if-gtz", 1, "clear"),
    ("const-wide/16", 1, 100),
    ("invoke-static", SLEEP, 1, 2),
    ("add-int/lit8", 6, 6, -1),
    ("if-gtz", 6, "wait"),
    "clear",
    ("const-string", 0, Str("")),
    ("invoke-static", NEW_PLAIN_TEXT, 3, 0),
    ("move-result-object", 0),
    ("invoke-static", SET, 5, 0),
    ("sget-object", 0, SYSTEM_OUT),
    ("const-string", 1, Str("cleared")),
    ("invoke-virtual", PRINTLN, 0, 1),
    ("const/4", 0, 0),
    ("invoke-static", EXIT, 0),
    ("return-void",),
    "error",
    ("move-exception", 0),
    ("invoke-virtual", GET_CAUSE, 0),
    ("move-result-object", 1),
    ("if-eqz", 1, "named"),
    ("move-object", 0, 1),
    "named",
    ("invoke-virtual", GET_CLASS, 0),
    ("move-result-object", 0),
    ("invoke-virtual", CLASS_NAME, 0),
    ("move-result-object", 0),
    ("const-string", 1, Str("error: ")),
    ("invoke-virtual", CONCAT, 1, 0),
    ("move-result-object", 0),
    ("sget-object", 1, SYSTEM_OUT),
    ("invoke-virtual", PRINTLN, 1, 0),
    "quit",
    ("const/4", 0, 1),
    ("invoke-static", EXIT, 0),
    ("return-void",),
]

# set: v0-v7 locals, v8 = clipboard, v9 = clip.
SET_CODE: list[Insn | str] = [
    ("const-string", 0, Str("android.content.IClipboard")),
    ("invoke-static", FOR_NAME, 0),
    ("move-result-object", 0),
    ("invoke-virtual", GET_METHODS, 0),
    ("move-result-object", 0),
    ("const/4", 1, 0),
    ("array-length", 2, 0),
    "find",
    ("if-ge", 1, 2, "fail"),
    ("aget-object", 3, 0, 1),
    ("invoke-virtual", METHOD_NAME, 3),
    ("move-result-object", 4),
    ("const-string", 5, Str("setPrimaryClip")),
    ("invoke-virtual", EQUALS, 4, 5),
    ("move-result", 4),
    ("if-nez", 4, "found"),
    ("add-int/lit8", 1, 1, 1),
    ("goto", "find"),
    "found",
    ("invoke-virtual", PARAM_TYPES, 3),
    ("move-result-object", 0),
    ("array-length", 1, 0),
    ("const/4", 2, 5),
    ("if-gt", 1, 2, "fail"),
    ("new-array", 2, 1, Type(f"[{OBJ}")),
    ("const-string", 4, Str("com.android.shell")),
    ("const/4", 5, 0),
    "arg",
    ("if-ge", 5, 1, "call"),
    ("aget-object", 6, 0, 5),
    ("const-class", 7, Type(CLIPDATA)),
    ("if-ne", 6, 7, "not_clip"),
    ("aput-object", 9, 2, 5),
    ("goto", "next"),
    "not_clip",
    ("const-class", 7, Type(STR)),
    ("if-ne", 6, 7, "not_str"),
    ("aput-object", 4, 2, 5),
    ("const/4", 4, 0),
    ("goto", "next"),
    "not_str",
    ("sget-object", 7, INTEGER_TYPE),
    ("if-ne", 6, 7, "fail"),
    ("const/4", 7, 0),
    ("invoke-static", VALUE_OF, 7),
    ("move-result-object", 7),
    ("aput-object", 7, 2, 5),
    "next",
    ("add-int/lit8", 5, 5, 1),
    ("goto", "arg"),
    "call",
    ("invoke-virtual", INVOKE, 3, 8, 2),
    ("return-void",),
    "fail",
    ("new-instance", 0, Type(NSME)),
    ("invoke-direct", NSME_INIT, 0),
    ("throw", 0),
]

METHODS: Final = [
    MethodDef(
        MAIN,
        ACC_PUBLIC | ACC_STATIC,
        8,
        MAIN_CODE,
        [
            ("start", "wait", "error"),
            ("wait", "clear", "clear"),
            ("clear", "error", "error"),
        ],
    ),
    MethodDef(SET, ACC_PRIVATE | ACC_STATIC, 10, SET_CODE, []),
]

# --- assembler (spec: "Dalvik bytecode", "instruction formats") ------------

OPS: Final[dict[str, tuple[int, str]]] = {
    "move-object": (0x07, "12x"),
    "move-result": (0x0A, "11x"),
    "move-result-object": (0x0C, "11x"),
    "move-exception": (0x0D, "11x"),
    "return-void": (0x0E, "10x"),
    "const/4": (0x12, "11n"),
    "const/16": (0x13, "21s"),
    "const-wide/16": (0x16, "21s"),
    "const-string": (0x1A, "21c"),
    "const-class": (0x1C, "21c"),
    "array-length": (0x21, "12x"),
    "new-instance": (0x22, "21c"),
    "new-array": (0x23, "22c"),
    "throw": (0x27, "11x"),
    "goto": (0x28, "10t"),
    "if-eq": (0x32, "22t"),
    "if-ne": (0x33, "22t"),
    "if-ge": (0x35, "22t"),
    "if-gt": (0x36, "22t"),
    "if-eqz": (0x38, "21t"),
    "if-nez": (0x39, "21t"),
    "if-ltz": (0x3A, "21t"),
    "if-gtz": (0x3C, "21t"),
    "aget-object": (0x46, "23x"),
    "aput-object": (0x4D, "23x"),
    "sget-object": (0x62, "21c"),
    "invoke-virtual": (0x6E, "35c"),
    "invoke-direct": (0x70, "35c"),
    "invoke-static": (0x71, "35c"),
    "add-int/lit8": (0xD8, "22b"),
}
WIDTH: Final = {"10x": 1, "11x": 1, "11n": 1, "12x": 1, "10t": 1, "35c": 3}


class Pools:
    """The sorted id sections (spec: string_ids ... method_ids ordering rules)."""

    def __init__(self, methods: list[MethodDef]) -> None:
        strings: set[str] = set()
        types: set[str] = {SELF, OBJ}
        protos: set[tuple[str, tuple[str, ...]]] = set()
        fields: set[Field] = set()
        meths: set[Meth] = set()
        refs: list[Operand] = [m.ref for m in methods]
        for m in methods:
            refs += [op for ins in m.code if isinstance(ins, tuple) for op in ins[1:]]
        for ref in refs:
            match ref:
                case Str(value=v):
                    strings.add(v)
                case Type(desc=d):
                    types.add(d)
                case Field():
                    fields.add(ref)
                    types.update((ref.cls, ref.type))
                    strings.add(ref.name)
                case Meth():
                    meths.add(ref)
                    protos.add((ref.ret, ref.params))
                    types.update((ref.cls, ref.ret, *ref.params))
                    strings.add(ref.name)
        strings |= types | {shorty(r, p) for r, p in protos}
        self.strings = sorted(strings, key=lambda s: s.encode("utf-16-be"))
        self.sidx = {s: i for i, s in enumerate(self.strings)}
        self.types = sorted(types, key=self.sidx.__getitem__)
        self.tidx = {t: i for i, t in enumerate(self.types)}
        self.protos = sorted(protos, key=self._proto_key)
        self.pidx = {p: i for i, p in enumerate(self.protos)}
        self.fields = sorted(
            fields,
            key=lambda f: (self.tidx[f.cls], self.sidx[f.name], self.tidx[f.type]),
        )
        self.methods = sorted(
            meths,
            key=lambda m: (
                self.tidx[m.cls],
                self.sidx[m.name],
                self.pidx[(m.ret, m.params)],
            ),
        )
        self.fidx = {f: i for i, f in enumerate(self.fields)}
        self.midx = {m: i for i, m in enumerate(self.methods)}

    def _proto_key(self, p: tuple[str, tuple[str, ...]]) -> tuple[int, tuple[int, ...]]:
        return self.tidx[p[0]], tuple(self.tidx[t] for t in p[1])

    def index(self, ref: Operand) -> int:
        """Return the pool index of a reference operand."""
        match ref:
            case Str(value=v):
                return self.sidx[v]
            case Type(desc=d):
                return self.tidx[d]
            case Field():
                return self.fidx[ref]
            case Meth():
                return self.midx[ref]
        raise TypeError(f"not a reference: {ref!r}")


def assemble(m: MethodDef, pools: Pools) -> tuple[list[int], int]:
    """Encode a method's code; return its 16-bit code units and outs_size."""
    labels = label_addresses(m)
    units: list[int] = []
    outs = 0
    for ins in m.code:
        if not isinstance(ins, str):
            encoded, need = encode(ins, len(units), labels, pools, m.registers)
            units += encoded
            outs = max(outs, need)
    return units, outs


def encode(  # noqa: PLR0912 - one case per instruction format
    ins: Insn, here: int, labels: dict[str, int], pools: Pools, registers: int
) -> tuple[list[int], int]:
    """Encode one instruction at address ``here``; return its units and arg words."""
    op, fmt = OPS[str(ins[0])]
    a = ins[1:]
    units: list[int] = []
    outs = 0

    def reg(x: Operand, bits: int) -> int:
        if not isinstance(x, int) or not 0 <= x < min(1 << bits, registers):
            raise ValueError(f"{ins}: bad register {x!r}")
        return x

    def lit(x: Operand, bits: int) -> int:
        if not isinstance(x, int) or not -(1 << (bits - 1)) <= x < 1 << (bits - 1):
            raise ValueError(f"{ins}: literal {x!r} needs more than {bits} bits")
        return x & ((1 << bits) - 1)

    def off(x: Operand, bits: int) -> int:
        return lit(labels[str(x)] - here, bits)

    match fmt:
        case "10x":
            units += [op]
        case "11x":
            units += [op | reg(a[0], 8) << 8]
        case "11n":
            units += [op | reg(a[0], 4) << 8 | lit(a[1], 4) << 12]
        case "12x":
            units += [op | reg(a[0], 4) << 8 | reg(a[1], 4) << 12]
        case "10t":
            units += [op | off(a[0], 8) << 8]
        case "21s":
            units += [op | reg(a[0], 8) << 8, lit(a[1], 16)]
        case "21c":
            units += [op | reg(a[0], 8) << 8, pools.index(a[1])]
        case "21t":
            units += [op | reg(a[0], 8) << 8, off(a[1], 16)]
        case "22c":
            units += [op | reg(a[0], 4) << 8 | reg(a[1], 4) << 12, pools.index(a[2])]
        case "22t":
            units += [op | reg(a[0], 4) << 8 | reg(a[1], 4) << 12, off(a[2], 16)]
        case "22b":
            units += [op | reg(a[0], 8) << 8, reg(a[1], 8) | lit(a[2], 8) << 8]
        case "23x":
            units += [op | reg(a[0], 8) << 8, reg(a[1], 8) | reg(a[2], 8) << 8]
        case "35c":
            ref, regs = a[0], [reg(r, 4) for r in a[1:]]
            if not isinstance(ref, Meth):
                raise TypeError(f"{ins}: a method reference is needed")
            need = words(ref.params) + (op != 0x71)
            if len(regs) != need or need > 4:
                raise ValueError(f"{ins}: {len(regs)} argument registers, need {need}")
            outs = max(outs, need)
            packed = sum(r << (4 * i) for i, r in enumerate(regs))
            units += [op | len(regs) << 12, pools.index(ref), packed]
        case _:
            raise ValueError(f"unsupported format {fmt}")
    return units, outs


def le(value: int, size: int) -> bytes:
    """Return `value` as `size` little-endian bytes (it must fit)."""
    return value.to_bytes(size, "little")


def put(out: bytearray, offset: int, *fields: tuple[int, int]) -> None:
    """Overwrite `out` at `offset` with the (value, size) fields, little-endian."""
    for value, size in fields:
        out[offset : offset + size] = le(value, size)
        offset += size


def crc32(data: bytes) -> int:
    """Return the CRC-32 of `data` (the zip checksum), computed bit by bit."""
    crc = 0xFFFFFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ (0xEDB88320 if crc & 1 else 0)
    return crc ^ 0xFFFFFFFF


def adler32(data: bytes) -> int:
    """Return the Adler-32 checksum of `data` (the DEX header checksum)."""
    a, b = 1, 0
    for byte in data:
        a = (a + byte) % 65521
        b = (b + a) % 65521
    return b << 16 | a


def uleb(n: int) -> bytes:
    """Encode an unsigned LEB128 (spec: "LEB128")."""
    out = bytearray()
    while True:
        b, n = n & 0x7F, n >> 7
        out.append(b | (0x80 if n else 0))
        if not n:
            return bytes(out)


def mutf8(s: str) -> bytes:
    """Encode a string as MUTF-8 (spec: "MUTF-8 (Modified UTF-8) Encoding")."""
    out = bytearray()
    raw = s.encode("utf-16-le", "surrogatepass")
    for at in range(0, len(raw), 2):
        u = int.from_bytes(raw[at : at + 2], "little")
        if 0 < u < 0x80:
            out.append(u)
        elif u < 0x800:
            out += bytes((0xC0 | u >> 6, 0x80 | u & 0x3F))
        else:
            out += bytes((0xE0 | u >> 12, 0x80 | u >> 6 & 0x3F, 0x80 | u & 0x3F))
    return bytes(out)


def code_item(m: MethodDef, pools: Pools) -> bytes:
    """Encode a code_item with its try_items and encoded_catch_handler_list."""
    units, outs = assemble(m, pools)
    ins = words(m.ref.params) + (0 if m.access & ACC_STATIC else 1)
    head = (m.registers, ins, outs, len(m.tries))
    out = b"".join(le(v, 2) for v in head) + le(0, 4) + le(len(units), 4)
    out += b"".join(le(u, 2) for u in units)
    if not m.tries:
        return out
    if len(units) % 2:
        out += b"\0\0"
    addr = label_addresses(m)
    handlers, handler_off = bytearray(), {}
    targets = list(dict.fromkeys(h for _, _, h in m.tries))
    handlers += uleb(len(targets))
    for t in targets:  # catch-all only: size 0 (sleb128), then catch_all_addr
        handler_off[t] = len(handlers)
        handlers += b"\0" + uleb(addr[t])
    for start, end, h in m.tries:
        out += (
            le(addr[start], 4) + le(addr[end] - addr[start], 2) + le(handler_off[h], 2)
        )
    return out + handlers


def label_addresses(m: MethodDef) -> dict[str, int]:
    """Return each label's code-unit address."""
    labels, addr = {}, 0
    for ins in m.code:
        if isinstance(ins, str):
            labels[ins] = addr
        else:
            addr += WIDTH.get(OPS[str(ins[0])][1], 2)
    return labels


def build_dex(methods: list[MethodDef]) -> bytes:  # noqa: PLR0915 - one section per step
    """Lay out a whole DEX file (spec: "File layout", "header_item", "map_list")."""
    p = Pools(methods)
    out = bytearray(0x70)
    sections: list[tuple[int, int, int]] = [
        (0x0000, 1, 0)
    ]  # map_item: type, size, offset

    def section(kind: int, count: int, item_size: int) -> int:
        start = len(out)
        out.extend(bytes(count * item_size))
        sections.append((kind, count, start))
        return start

    def align4() -> None:
        out.extend(bytes(-len(out) % 4))

    string_ids = section(0x0001, len(p.strings), 4)
    type_ids = section(0x0002, len(p.types), 4)
    proto_ids = section(0x0003, len(p.protos), 12)
    field_ids = section(0x0004, len(p.fields), 8)
    method_ids = section(0x0005, len(p.methods), 8)
    class_defs = section(0x0006, 1, 32)
    data_off = len(out)
    for i, t in enumerate(p.types):
        put(out, type_ids + 4 * i, (p.sidx[t], 4))
    for i, f in enumerate(p.fields):
        put(
            out,
            field_ids + 8 * i,
            (p.tidx[f.cls], 2),
            (p.tidx[f.type], 2),
            (p.sidx[f.name], 4),
        )
    for i, m in enumerate(p.methods):
        pi = p.pidx[(m.ret, m.params)]
        put(out, method_ids + 8 * i, (p.tidx[m.cls], 2), (pi, 2), (p.sidx[m.name], 4))

    code_off: dict[Meth, int] = {}
    for m in sorted(methods, key=lambda m: p.midx[m.ref]):
        align4()
        code_off[m.ref] = len(out)
        out.extend(code_item(m, p))
    sections.append(
        (0x2001, len(methods), code_off[min(code_off, key=p.midx.__getitem__)])
    )

    lists = list(dict.fromkeys(params for _, params in p.protos if params))
    list_off: dict[tuple[str, ...], int] = {}
    for params in lists:
        align4()
        list_off[params] = len(out)
        out.extend(le(len(params), 4) + b"".join(le(p.tidx[t], 2) for t in params))
    sections.append((0x1001, len(lists), list_off[lists[0]]))

    sections.append((0x2002, len(p.strings), len(out)))
    for i, s in enumerate(p.strings):
        put(out, string_ids + 4 * i, (len(out), 4))
        out.extend(
            uleb(len(s.encode("utf-16-le", "surrogatepass")) // 2) + mutf8(s) + b"\0"
        )
    for i, (ret, params) in enumerate(p.protos):
        values = (p.sidx[shorty(ret, params)], p.tidx[ret], list_off.get(params, 0))
        put(out, proto_ids + 12 * i, *((v, 4) for v in values))

    class_data = len(out)
    sections.append((0x2000, 1, class_data))
    out.extend(uleb(0) + uleb(0) + uleb(len(methods)) + uleb(0))  # class_data_item
    prev = 0
    for m in sorted(methods, key=lambda m: p.midx[m.ref]):  # encoded_method
        out.extend(uleb(p.midx[m.ref] - prev) + uleb(m.access) + uleb(code_off[m.ref]))
        prev = p.midx[m.ref]
    class_def = (p.tidx[SELF], ACC_PUBLIC, p.tidx[OBJ], 0, NO_INDEX, 0, class_data, 0)
    put(out, class_defs, *((v, 4) for v in class_def))

    align4()
    map_off = len(out)
    sections.append((0x1000, 1, map_off))
    out.extend(le(len(sections), 4))
    for kind, count, offset in sections:
        out.extend(le(kind, 2) + le(0, 2) + le(count, 4) + le(offset, 4))

    ids = [
        (len(p.strings), string_ids),
        (len(p.types), type_ids),
        (len(p.protos), proto_ids),
    ]
    ids += [(len(p.fields), field_ids), (len(p.methods), method_ids), (1, class_defs)]
    flat = [v for pair in ids for v in pair]
    header = (
        len(out),
        0x70,
        0x12345678,
        0,
        0,
        map_off,
        *flat,
        len(out) - data_off,
        data_off,
    )
    out[0:8] = b"dex\n035\0"
    put(out, 32, *((v, 4) for v in header))
    out[12:32] = hashlib.sha1(out[32:], usedforsecurity=False).digest()  # DEX signature
    put(out, 8, (adler32(bytes(out[12:])), 4))  # checksum: Adler-32
    return bytes(out)


def build_jar() -> bytes:
    """Return the helper jar: one stored, 4-aligned ``classes.dex``.

    The zip is written by hand (a fixed 1980-01-01 timestamp, no compression,
    Unix attributes ``0644``), so the same bytes come out on every Python
    version and system.
    """
    dex = build_dex(METHODS)
    name = b"classes.dex"
    # zipalign-style extra (id 0xD935: u16 alignment, then padding) so the dex
    # starts at 30 + 11 + 7 = 48, a multiple of 4, letting ART map it in place.
    extra = le(0xD935, 2) + le(3, 2) + le(4, 2) + b"\0"
    crc, size = le(crc32(dex), 4), le(len(dex), 4)
    shape = le(len(name), 2) + le(len(extra), 2)
    local = (
        b"PK\x03\x04"
        + le(20, 2)  # version needed
        + le(0, 2)  # flags
        + le(0, 2)  # method: stored
        + le(0, 2)  # time 00:00:00
        + le(33, 2)  # date 1980-01-01
        + crc
        + size
        + size
        + shape
        + name
        + extra
    )
    central = (
        b"PK\x01\x02"
        + le(20 | 3 << 8, 2)  # made by: version 2.0, Unix
        + le(20, 2)
        + le(0, 2)
        + le(0, 2)
        + le(0, 2)
        + le(33, 2)
        + crc
        + size
        + size
        + shape
        + le(0, 2)  # comment length
        + le(0, 2)  # disk number
        + le(0, 2)  # internal attributes
        + le(0o644 << 16, 4)  # external attributes
        + le(0, 4)  # offset of the local header
        + name
        + extra
    )
    end = (
        b"PK\x05\x06"
        + le(0, 2)
        + le(0, 2)
        + le(1, 2)
        + le(1, 2)
        + le(len(central), 4)
        + le(len(local) + len(dex), 4)
        + le(0, 2)
    )
    return local + dex + central + end


def require_pinned(data: object) -> bytes:
    """Return `data` when it is exactly the pinned jar.

    Raises:
        ValueError: It is not a `bytes` object with the SHA-256 `JAR_SHA256`;
            nothing may be sent.
    """
    if type(data) is not bytes or hashlib.sha256(data).hexdigest() != JAR_SHA256:
        msg = "the clipboard helper built here is not the pinned one"
        raise ValueError(msg)
    return data


def pinned_jar() -> bytes:
    """Return `build_jar()` when its SHA-256 is `JAR_SHA256`.

    Raises:
        ValueError: The bytes differ from the pinned ones; nothing may be sent.
    """
    return require_pinned(build_jar())
