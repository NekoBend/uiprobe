#!/usr/bin/env python3
r"""Parse a DEX file (or a jar holding only classes.dex) back and check it.

Stdlib only. Written apart from src/adbguest/clipjar.py (no shared code) so that an
encoding slip in one shows up as a mismatch in the other. It checks:

- header: magic "dex\n035\0", Adler-32 checksum, SHA-1 signature,
  file_size, header_size, endian_tag, link and data section bounds;
- map_list: sorted, contiguous items with zero alignment padding only,
  counts and offsets equal to the header, every offset in range;
- id sections: sort order and uniqueness rules, index ranges, MUTF-8
  string data, descriptors, shorty against prototype;
- class_def and class_data: method ownership, direct-method flags, every
  code_item and string_data used exactly once;
- each code_item: instruction widths fill insns_size exactly, every
  register below registers_size, ins_size from the prototype, outs_size
  covers every invoke, branch and handler targets on instruction starts,
  try ranges, move-result after a matching invoke, move-exception only on
  exception edges, no fall-through off the end, no dead code, and a small
  register-kind dataflow (int, reference, null, wide, uninitialised).

Only the opcodes clipjar.py emits are known; any other opcode fails. This is
not ART's verifier: it cannot prove that a device accepts the file.
Format: source.android.com/docs/core/runtime/dex-format (recalled).

Use `check_jar(bytes)`; it raises `DexError` with the first fault.
"""

from __future__ import annotations

import hashlib
import io
import itertools
import re
import struct
import zipfile
import zlib
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, NoReturn

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

FIXED_SIZE = {
    0x0000: 0x70,
    0x0001: 4,
    0x0002: 4,
    0x0003: 12,
    0x0004: 8,
    0x0005: 8,
    0x0006: 32,
}
ALIGN = {0x1000: 4, 0x1001: 4, 0x2000: 1, 0x2001: 4, 0x2002: 1} | dict.fromkeys(
    FIXED_SIZE, 4
)
HEADER_SLOT = {0x0001: 56, 0x0002: 64, 0x0003: 72, 0x0004: 80, 0x0005: 88, 0x0006: 96}
OPS = {
    0x07: ("move-object", "12x"), 0x0A: ("move-result", "11x"),
    0x0C: ("move-result-object", "11x"), 0x0D: ("move-exception", "11x"),
    0x0E: ("return-void", "10x"), 0x12: ("const/4", "11n"), 0x13: ("const/16", "21s"),
    0x16: ("const-wide/16", "21s"), 0x1A: ("const-string", "21c"),
    0x1C: ("const-class", "21c"), 0x21: ("array-length", "12x"),
    0x22: ("new-instance", "21c"), 0x23: ("new-array", "22c"), 0x27: ("throw", "11x"),
    0x28: ("goto", "10t"), 0x32: ("if-eq", "22t"), 0x33: ("if-ne", "22t"),
    0x35: ("if-ge", "22t"), 0x36: ("if-gt", "22t"), 0x38: ("if-eqz", "21t"),
    0x39: ("if-nez", "21t"), 0x3A: ("if-ltz", "21t"), 0x3C: ("if-gtz", "21t"),
    0x46: ("aget-object", "23x"), 0x4D: ("aput-object", "23x"),
    0x62: ("sget-object", "21c"), 0x6E: ("invoke-virtual", "35c"),
    0x70: ("invoke-direct", "35c"), 0x71: ("invoke-static", "35c"),
    0xD8: ("add-int/lit8", "22b"),
}  # fmt: skip
WIDTH = {"10x": 1, "11x": 1, "11n": 1, "12x": 1, "10t": 1, "35c": 3}
THROWS = {
    "const-string",
    "const-class",
    "array-length",
    "new-instance",
    "new-array",
    "throw",
    "aget-object",
    "aput-object",
    "sget-object",
}
DESCRIPTOR = re.compile(r"\[*(?:[ZBSCIJFD]|L[^;\s()]+;)|V")
REF, INT = {"R", "Z"}, {"I", "Z"}  # kinds; Z = constant 0 (int or null)


class DexError(Exception):
    """A check failed."""


def fail(msg: str) -> NoReturn:
    """Raise DexError with ``msg``."""
    raise DexError(msg)


@dataclass
class Insn:
    """One decoded instruction."""

    addr: int
    name: str
    width: int
    regs: list[int]
    lit: int = 0
    target: int = -1
    index: int = -1


@dataclass
class Code:
    """A parsed code_item."""

    registers: int
    ins: int
    outs: int
    units: list[int]
    tries: list[tuple[int, int, int]]
    handlers: dict[int, tuple[list[tuple[int, int]], int | None]]
    end: int
    insns: list[Insn] = field(default_factory=list)


class Dex:
    """A DEX file being parsed and checked; raises DexError on the first fault."""

    def __init__(self, data: bytes) -> None:
        self.d = data
        self.items: dict[int, list[int]] = {}
        self.codes: dict[int, Code] = {}
        self.check_header()
        self.walk_map()
        self.check_ids()
        self.check_class()

    def u(self, fmt: str, off: int) -> tuple[int, ...]:
        """Unpack ``fmt`` at ``off``, failing if it runs past the end."""
        if off < 0 or off + struct.calcsize(fmt) > len(self.d):
            fail(f"read of {fmt} at {off:#x} past end of file")
        return struct.unpack_from(fmt, self.d, off)

    def leb(self, off: int, *, signed: bool = False) -> tuple[int, int]:
        """Decode a (s|u)leb128 at ``off``; return value and next offset."""
        value = shift = 0
        for _ in range(5):
            (b,) = self.u("B", off)
            off += 1
            value |= (b & 0x7F) << shift
            shift += 7
            if b < 0x80:
                if signed and b & 0x40:
                    value -= 1 << shift
                return value, off
        return fail(f"leb128 longer than 5 bytes before {off:#x}")

    # --- header and map ----------------------------------------------------

    def check_header(self) -> None:
        """Check magic, checksum, signature, sizes, endian tag, link and data."""
        h = self.u("<8sI20s20I", 0)
        self.h = h
        if h[0] != b"dex\n035\0":
            fail(f"bad magic {h[0]!r}")
        if h[1] != zlib.adler32(self.d[12:]):
            fail("Adler-32 checksum mismatch")
        if h[2] != hashlib.sha1(self.d[32:], usedforsecurity=False).digest():
            fail("SHA-1 signature mismatch")
        file_size, header_size, endian, link_size, link_off = h[3:8]
        if file_size != len(self.d) or header_size != 0x70 or endian != 0x12345678:
            fail("file_size, header_size or endian_tag wrong")
        if link_size or link_off:
            fail("link section present")
        data_size, data_off = h[21], h[22]
        if data_off % 4 or data_size % 4 or data_off + data_size != len(self.d):
            fail("data section not aligned or not ending at end of file")

    def header_pair(self, slot: int) -> tuple[int, int]:
        """Return (size, off) from the header at byte offset ``slot``."""
        size, off = self.u("<2I", slot)
        return size, off

    def walk_map(self) -> None:
        """Walk map_list: order, padding, alignment, header agreement, item sizes."""
        map_off, data_off = self.h[8], self.h[22]
        if map_off % 4 or map_off < data_off:
            fail("map_off not aligned or outside data")
        (n,) = self.u("<I", map_off)
        entries = [self.u("<HHII", map_off + 4 + 12 * i) for i in range(n)]
        if entries[0] != (0, 0, 1, 0):
            fail("first map item is not the header at 0")
        pos = 0
        for kind, unused, count, off in entries:
            if kind not in ALIGN or kind in self.items or unused or count == 0:
                fail(f"map item {kind:#06x}: unknown, repeated, or empty")
            if off != pos + (-pos % ALIGN[kind]) or any(self.d[pos:off]):
                fail(
                    f"map item {kind:#06x} at {off:#x}: gap, overlap or non-zero"
                    " padding"
                )
            if kind in HEADER_SLOT and self.header_pair(HEADER_SLOT[kind]) != (
                count,
                off,
            ):
                fail(f"map item {kind:#06x} disagrees with header")
            if kind >= 0x1000 and off < data_off:
                fail(f"data item {kind:#06x} before data_off")
            self.items[kind] = []
            for _ in range(count):
                pos += -pos % ALIGN[kind]
                if any(self.d[off:pos]):
                    fail(f"non-zero padding before {pos:#x}")
                self.items[kind].append(pos)
                off = pos = self.item_end(kind, pos)
        if pos != len(self.d) or self.items.get(0x1000) != [map_off]:
            fail("map items do not end at end of file, or map_list missing")
        for kind in HEADER_SLOT:
            if kind not in self.items and self.header_pair(HEADER_SLOT[kind]) != (0, 0):
                fail(f"header lists section {kind:#06x} the map lacks")

    def item_end(self, kind: int, off: int) -> int:
        """Return the end offset of one item of ``kind`` starting at ``off``."""
        if kind in FIXED_SIZE:
            return off + FIXED_SIZE[kind]
        if kind in (0x1000, 0x1001):
            (n,) = self.u("<I", off)
            return off + 4 + (12 if kind == 0x1000 else 2) * n
        if kind == 0x2002:
            _, p = self.leb(off)
            end = self.d.find(b"\0", p)
            return end + 1 if end >= 0 else fail("unterminated string_data")
        if kind == 0x2000:
            counts = []
            for _ in range(4):
                v, off = self.leb(off)
                counts.append(v)
            for _ in range(2 * (counts[0] + counts[1]) + 3 * (counts[2] + counts[3])):
                _, off = self.leb(off)
            return off
        code = self.parse_code(off)
        self.codes[off] = code
        return code.end

    def parse_code(self, off: int) -> Code:
        """Parse a code_item with its tries and encoded_catch_handler_list."""
        regs, ins, outs, ntries, debug, size = self.u("<4H2I", off)
        if debug:
            fail(f"code_item {off:#x}: debug_info_off set, not supported here")
        units = list(self.u(f"<{size}H", off + 16))
        p = off + 16 + 2 * size
        tries: list[tuple[int, int, int]] = []
        handlers: dict[int, tuple[list[tuple[int, int]], int | None]] = {}
        if ntries:
            if size % 2:
                if self.u("<H", p)[0]:
                    fail(f"code_item {off:#x}: non-zero padding before tries")
                p += 2
            for i in range(ntries):
                start, count, hoff = self.u("<IHH", p + 8 * i)
                tries.append((start, count, hoff))
            base = p = p + 8 * ntries
            count, p = self.leb(p)
            for _ in range(count):
                rel = p - base
                n, p = self.leb(p, signed=True)
                pairs = []
                for _ in range(abs(n)):
                    t, p = self.leb(p)
                    a, p = self.leb(p)
                    pairs.append((t, a))
                catch_all = None
                if n <= 0:
                    catch_all, p = self.leb(p)
                handlers[rel] = (pairs, catch_all)
        return Code(regs, ins, outs, units, tries, handlers, p)

    # --- id sections -------------------------------------------------------

    def mutf8(self, off: int) -> str:
        """Decode a string_data_item; check its utf16_size."""
        size, p = self.leb(off)
        units: list[int] = []
        while (b := self.d[p]) != 0:
            if b < 0x80:
                units.append(b)
                p += 1
            elif b >> 5 == 0b110 and self.d[p + 1] >> 6 == 2:
                units.append((b & 0x1F) << 6 | self.d[p + 1] & 0x3F)
                p += 2
            elif (
                b >> 4 == 0b1110 and self.d[p + 1] >> 6 == 2 and self.d[p + 2] >> 6 == 2
            ):
                units.append(
                    (b & 0xF) << 12 | (self.d[p + 1] & 0x3F) << 6 | self.d[p + 2] & 0x3F
                )
                p += 3
            else:
                fail(f"bad MUTF-8 byte {b:#x} at {p:#x}")
        if len(units) != size:
            fail(f"string at {off:#x}: utf16_size {size}, found {len(units)}")
        return struct.pack(f"<{size}H", *units).decode("utf-16-le", "surrogatepass")

    def section(self, kind: int, fmt: str) -> list[tuple[int, ...]]:
        """Unpack every fixed-size item of an id section."""
        return [self.u(fmt, off) for off in self.items.get(kind, [])]

    def check_ids(self) -> None:  # noqa: PLR0912 - one rule per id section
        """Check string, type, proto, field and method ids: ranges and order."""
        sdata = self.items[0x2002]
        offs = [o for (o,) in self.section(0x0001, "<I")]
        if sorted(offs) != sorted(sdata):
            fail("string_ids and string_data items do not match one to one")
        self.strings = [self.mutf8(o) for o in offs]
        keys = [s.encode("utf-16-be", "surrogatepass") for s in self.strings]
        if keys != sorted(set(keys)):
            fail("string_ids not sorted by UTF-16 code units, or duplicated")
        tids = [i for (i,) in self.section(0x0002, "<I")]
        if tids != sorted(set(tids)) or tids[-1] >= len(self.strings):
            fail("type_ids not sorted, duplicated, or out of range")
        self.types = [self.strings[i] for i in tids]
        for t in self.types:
            if not DESCRIPTOR.fullmatch(t):
                fail(f"bad type descriptor {t!r}")
        lists = set(self.items.get(0x1001, []))
        used_lists: set[int] = set()
        self.protos: list[tuple[str, list[str]]] = []
        for shorty_i, ret_i, params_off in self.section(0x0003, "<3I"):
            params: list[int] = []
            if params_off:
                if params_off not in lists:
                    fail(f"parameters_off {params_off:#x} is not a type_list")
                used_lists.add(params_off)
                (n,) = self.u("<I", params_off)
                params = list(self.u(f"<{n}H", params_off + 4))
            descs = [self.type(i) for i in (ret_i, *params)]
            want = "".join("L" if d[0] in "L[" else d for d in descs)
            if self.string(shorty_i) != want or "V" in descs[1:]:
                fail(f"shorty {self.string(shorty_i)!r} does not match {descs}")
            self.protos.append((descs[0], descs[1:]))
        # return type, then parameters; the -1 sentinel sorts a prefix first
        pkeys = [(*map(self.types.index, (r, *ps)), -1) for r, ps in self.protos]
        self.sorted_unique(pkeys, "proto_ids")
        fields = self.section(0x0004, "<HHI")
        for c, t, n in fields:
            self.type(c), self.type(t), self.string(n)
        self.sorted_unique([(c, n, t) for c, t, n in fields], "field_ids")
        self.fields = [
            (self.types[c], self.strings[n], self.types[t]) for c, t, n in fields
        ]
        methods = self.section(0x0005, "<HHI")
        for c, p, n in methods:
            self.type(c), self.string(n)
            if p >= len(self.protos):
                fail(f"proto index {p} out of range")
        self.sorted_unique([(c, n, p) for c, p, n in methods], "method_ids")
        self.methods = [
            (self.types[c], self.strings[n], self.protos[p]) for c, p, n in methods
        ]
        if used_lists != lists:
            fail("unreferenced type_list item")

    def sorted_unique(self, keys: Sequence[tuple[int, ...]], what: str) -> None:
        """Fail unless ``keys`` is strictly increasing."""
        if any(a >= b for a, b in itertools.pairwise(keys)):
            fail(f"{what} not strictly sorted")

    def string(self, i: int) -> str:
        """Return string ``i`` or fail."""
        return (
            self.strings[i]
            if i < len(self.strings)
            else fail(f"string index {i} out of range")
        )

    def type(self, i: int) -> str:
        """Return type descriptor ``i`` or fail."""
        return (
            self.types[i]
            if i < len(self.types)
            else fail(f"type index {i} out of range")
        )

    # --- class and code ----------------------------------------------------

    def check_class(self) -> None:
        """Check class_defs, class_data, and every method's code."""
        used: list[int] = []
        self.methods_of: list[tuple[int, int, Code]] = []
        for cls, flags, sup, ifaces, src, annos, cdata, statics in self.section(
            0x0006, "<8I"
        ):
            if not self.type(cls).startswith("L") or not self.type(sup).startswith("L"):
                fail("class or superclass is not a class type")
            if (
                cls == sup
                or ifaces
                or annos
                or statics
                or src != 0xFFFFFFFF
                or flags & ~0x1
            ):
                fail(
                    "unexpected class_def field (only public, no interfaces etc."
                    " expected)"
                )
            if cdata not in self.items.get(0x2000, []):
                fail("class_data_off is not a class_data item")
            counts = []
            for _ in range(4):
                v, cdata = self.leb(cdata)
                counts.append(v)
            if counts[0] or counts[1] or counts[3]:
                fail("fields or virtual methods present; only direct methods expected")
            midx = 0
            for i in range(counts[2]):
                diff, cdata = self.leb(cdata)
                access, cdata = self.leb(cdata)
                code_off, cdata = self.leb(cdata)
                midx += diff
                if (i and not diff) or midx >= len(self.methods):
                    fail("encoded_method indices not increasing or out of range")
                if self.methods[midx][0] != self.types[cls]:
                    fail(f"method {midx} defined by a class it does not belong to")
                if not access & 0x1000A or code_off not in self.codes:
                    fail(
                        f"method {midx}: not a direct method, or code_off not a"
                        " code_item"
                    )
                used.append(code_off)
                self.methods_of.append((midx, access, self.codes[code_off]))
        if sorted(used) != sorted(self.codes):
            fail("code_items not used exactly once")
        for midx, access, code in self.methods_of:
            Verifier(self, midx, access, code).run()

    def describe(self, insn: Insn) -> str:
        """Return a dexdump-like rendering of one instruction."""
        parts = [f"v{r}" for r in insn.regs]
        if insn.name.startswith(("const/", "const-wide", "add-int")):
            parts.append(f"#{insn.lit}")
        if insn.target >= 0:
            parts.append(f"{insn.target:04x}")
        if insn.name == "const-string":
            parts.append(repr(self.strings[insn.index]))
        elif insn.name in ("const-class", "new-instance", "new-array"):
            parts.append(self.types[insn.index])
        elif insn.name == "sget-object":
            parts.append("{}->{}:{}".format(*self.fields[insn.index]))
        elif insn.name.startswith("invoke"):
            c, n, (r, ps) = self.methods[insn.index]
            parts.append(f"{c}->{n}({''.join(ps)}){r}")
        return f"{insn.addr:04x}: {insn.name} {', '.join(parts)}"


class Verifier:
    """Decode one code_item and check widths, registers, flow and kinds."""

    def __init__(self, dex: Dex, midx: int, access: int, code: Code) -> None:
        self.dex, self.code, self.static = dex, code, bool(access & 0x8)
        cls, name, (self.ret, self.params) = dex.methods[midx]
        self.name = f"{cls}->{name}"

    def fail(self, msg: str) -> NoReturn:
        """Fail with the method name prefixed."""
        fail(f"{self.name}: {msg}")

    def run(self) -> None:
        """Run every check on this method."""
        c = self.code
        want_ins = sum(2 if d in "JD" else 1 for d in self.params) + (not self.static)
        if c.ins != want_ins or c.registers < c.ins:
            self.fail(
                f"ins_size {c.ins}, prototype needs {want_ins}; registers {c.registers}"
            )
        self.decode()
        self.at = {i.addr: i for i in c.insns}
        self.check_tries()
        self.dataflow()

    def decode(self) -> None:  # noqa: PLR0912, PLR0915 - one case per opcode format
        """Decode instructions; widths must fill insns_size exactly."""
        c, u, addr = self.code, self.code.units, 0
        while addr < len(u):
            w = u[addr]
            if w & 0xFF not in OPS:
                self.fail(
                    f"{addr:04x}: opcode {w & 0xFF:#04x} not known to this checker"
                )
            name, fmt = OPS[w & 0xFF]
            width = WIDTH.get(fmt, 2)
            if addr + width > len(u):
                self.fail(f"{addr:04x}: {name} runs past insns_size")
            x = u[addr + 1] if width > 1 else 0
            a, b4 = w >> 8 & 0xF, w >> 12
            i = Insn(addr, name, width, [])
            match fmt:
                case "10x":
                    if w >> 8:
                        self.fail(f"{addr:04x}: non-zero high byte")
                case "11x":
                    i.regs = [w >> 8]
                case "11n":
                    i.regs, i.lit = [a], b4 - 16 * (b4 >= 8)
                case "12x":
                    i.regs = [a, b4]
                case "10t":
                    i.target = addr + (w >> 8) - 256 * (w >> 15)
                case "21s":
                    i.regs, i.lit = [w >> 8], x - 0x10000 * (x >= 0x8000)
                case "21c":
                    i.regs, i.index = [w >> 8], x
                case "21t":
                    i.regs, i.target = [w >> 8], addr + x - 0x10000 * (x >= 0x8000)
                case "22c":
                    i.regs, i.index = [a, b4], x
                case "22t":
                    i.regs, i.target = [a, b4], addr + x - 0x10000 * (x >= 0x8000)
                case "22b":
                    i.regs, i.lit = [w >> 8, x & 0xFF], (x >> 8) - 256 * (x >> 15)
                case "23x":
                    i.regs = [w >> 8, x & 0xFF, x >> 8]
                case "35c":
                    n, i.index = b4, x
                    if n > 5:
                        self.fail(f"{addr:04x}: {n} invoke arguments")
                    i.regs = [u[addr + 2] >> (4 * k) & 0xF for k in range(min(n, 4))]
                    i.regs += [a] if n == 5 else []
            top = max(i.regs, default=-1) + (name == "const-wide/16")
            if top >= c.registers:
                self.fail(
                    f"{addr:04x}: {name} uses v{top}, registers_size {c.registers}"
                )
            self.check_index(i)
            c.insns.append(i)
            addr += width

    def check_index(self, i: Insn) -> None:
        """Check the pool index an instruction carries, and invoke arg counts."""
        d = self.dex
        if i.name == "const-string" and i.index >= len(d.strings):
            self.fail(f"{i.addr:04x}: string index out of range")
        if i.name in ("const-class", "new-instance", "new-array"):
            t = d.type(i.index)
            ok = {"const-class": "L[", "new-instance": "L", "new-array": "["}[i.name]
            if t[0] not in ok:
                self.fail(f"{i.addr:04x}: {i.name} on type {t}")
        if i.name == "sget-object" and (
            i.index >= len(d.fields) or d.fields[i.index][2][0] not in "L["
        ):
            self.fail(f"{i.addr:04x}: sget-object field index bad")
        if i.name.startswith("invoke"):
            if i.index >= len(d.methods):
                self.fail(f"{i.addr:04x}: method index out of range")
            _, _, (_, ps) = d.methods[i.index]
            need = sum(2 if p in "JD" else 1 for p in ps) + (i.name != "invoke-static")
            if len(i.regs) != need:
                self.fail(
                    f"{i.addr:04x}: {len(i.regs)} argument registers, need {need}"
                )
            if need > self.code.outs:
                self.fail(f"{i.addr:04x}: needs outs_size {need}, has {self.code.outs}")

    def check_tries(self) -> None:
        """Check try_items and handlers land on instruction starts, in order."""
        c, end, prev = self.code, len(self.code.units), 0
        self.catch: dict[int, list[int]] = {}
        for start, count, hoff in c.tries:
            if start not in self.at or count == 0 or start < prev:
                self.fail(f"try at {start:04x}: bad start, empty, or overlapping")
            prev = start + count
            if prev != end and prev not in self.at:
                self.fail(
                    f"try at {start:04x}: end {prev:04x} not an instruction start"
                )
            if hoff not in c.handlers:
                self.fail(f"try at {start:04x}: handler_off {hoff} is not a handler")
            pairs, catch_all = c.handlers[hoff]
            targets = [a for _, a in pairs] + (
                [catch_all] if catch_all is not None else []
            )
            for t, _ in pairs:
                self.dex.type(t)
            for a in targets:
                if a not in self.at:
                    self.fail(f"handler address {a:04x} not an instruction start")
            for addr in self.at:
                if start <= addr < prev:
                    self.catch[addr] = targets

    def dataflow(self) -> None:
        """Propagate register kinds over normal and exception edges."""
        c = self.code
        state: list[str | None] = [None] * c.registers
        r = c.registers - c.ins
        for d in ([] if self.static else ["L"]) + self.params:
            kind = "R" if d[0] in "L[" else "J" if d in "JD" else "I"
            state[r] = kind
            if kind == "J":
                r += 1
                state[r] = "j"
            r += 1
        states = {0: state}
        normal, work = {0}, [0]
        self.targets = {i.target for i in c.insns if i.target >= 0}
        self.targets |= {a for ts in self.catch.values() for a in ts}
        while work:
            addr = work.pop()
            before = states[addr]
            after, succ, throws = self.step(self.at[addr], list(before))
            edges = [(s, after, True) for s in succ]
            edges += [(h, before, False) for h in self.catch.get(addr, []) if throws]
            for target, st, is_normal in edges:
                if target >= len(c.units):
                    self.fail(f"{addr:04x}: execution falls off the end")
                if target not in self.at:
                    self.fail(
                        f"{addr:04x}: branch to {target:04x}, not an instruction start"
                    )
                if is_normal:
                    normal.add(target)
                old = states.get(target)
                new = (
                    st
                    if old is None
                    else [merge(a, b) for a, b in zip(old, st, strict=True)]
                )
                if new != old:
                    states[target] = new
                    work.append(target)
        for i in c.insns:
            if i.addr not in states:
                self.fail(f"{i.addr:04x}: unreachable instruction")
            if i.name == "move-exception" and (
                i.addr in normal or i.addr not in self.targets
            ):
                self.fail(
                    f"{i.addr:04x}: move-exception reachable without an exception"
                )

    def step(  # noqa: PLR0912, PLR0915 - one case per opcode
        self, i: Insn, st: list[str | None]
    ) -> tuple[list[str | None], list[int], bool]:
        """Apply one instruction to register kinds.

        Return the state, the successors and whether it may throw.
        """
        r, nxt, name = i.regs, [i.addr + i.width], i.name

        def need(reg: int, allowed: set[str]) -> None:
            if st[reg] not in allowed:
                self.fail(
                    f"{i.addr:04x}: {name} reads v{reg} as {st[reg]}, needs {allowed}"
                )

        def put(reg: int, kind: str | None) -> None:
            if st[reg] == "J":
                st[reg + 1] = None
            if st[reg] == "j":
                st[reg - 1] = None
            st[reg] = kind

        if name in ("move-result", "move-result-object"):
            prev = self.code.insns[self.code.insns.index(i) - 1] if i.addr else None
            if (
                prev is None
                or not prev.name.startswith("invoke")
                or i.addr in self.targets
            ):
                self.fail(f"{i.addr:04x}: {name} not right after an invoke")
            ret = self.dex.methods[prev.index][2][0]
            if (ret[0] in "L[") != (name == "move-result-object") or ret in "VJD":
                self.fail(f"{i.addr:04x}: {name} after an invoke returning {ret}")
            put(r[0], "R" if ret[0] in "L[" else "I")
        elif name == "move-object":
            need(r[1], REF)
            put(r[0], st[r[1]])
        elif name in ("move-exception", "const-string", "const-class", "sget-object"):
            put(r[0], "R")
        elif name == "return-void":
            if self.ret != "V":
                self.fail("return-void in a method that returns a value")
            nxt = []
        elif name in ("const/4", "const/16"):
            put(r[0], "Z" if i.lit == 0 else "I")
        elif name == "const-wide/16":
            put(r[0], "J")
            put(r[0] + 1, "j")
        elif name == "array-length":
            need(r[1], REF)
            put(r[0], "I")
        elif name == "new-instance":
            put(r[0], "U")
        elif name == "new-array":
            need(r[1], INT)
            put(r[0], "R")
        elif name == "throw":
            need(r[0], REF)
            nxt = []
        elif name == "goto":
            nxt = [i.target]
        elif name.startswith("if-"):
            if name in ("if-eq", "if-ne"):
                same = st[r[0]] in REF and st[r[1]] in REF
                if not same:
                    need(r[0], INT)
                    need(r[1], INT)
            elif name in ("if-eqz", "if-nez"):
                need(r[0], REF | INT)
            else:
                for reg in r:
                    need(reg, INT)
            nxt.append(i.target)
        elif name == "aget-object":
            need(r[1], REF)
            need(r[2], INT)
            put(r[0], "R")
        elif name == "aput-object":
            need(r[0], REF)
            need(r[1], REF)
            need(r[2], INT)
        elif name == "add-int/lit8":
            need(r[1], INT)
            put(r[0], "I")
        elif name.startswith("invoke"):
            self.check_invoke(i, st, need)
        return st, nxt, name in THROWS or name.startswith("invoke")

    def check_invoke(
        self, i: Insn, st: list[str | None], need: Callable[[int, set[str]], None]
    ) -> None:
        """Check invoke argument kinds; mark an initialised receiver."""
        cls, mname, (_, ps) = self.dex.methods[i.index]
        regs = list(i.regs)
        if i.name != "invoke-static":
            recv = regs.pop(0)
            if i.name == "invoke-direct" and mname == "<init>":
                need(recv, {"U"})
                st[recv] = "R"
            else:
                need(recv, {"R"})
        for p in ps:
            reg = regs.pop(0)
            if p in "JD":
                if regs.pop(0) != reg + 1 or st[reg] != "J" or st[reg + 1] != "j":
                    self.fail(f"{i.addr:04x}: wide argument v{reg} is not a long pair")
            else:
                need(reg, REF if p[0] in "L[" else INT)
        if cls == self.dex.types[self.dex.section(0x0006, "<I")[0][0]]:
            own = {m: a for m, a, _ in self.dex.methods_of}
            if (i.name == "invoke-static") != bool(own.get(i.index, 0) & 0x8):
                self.fail(
                    f"{i.addr:04x}: {i.name} on own method with wrong static flag"
                )


def merge(a: str | None, b: str | None) -> str | None:
    """Join two register kinds.

    Equal stays, Z joins I or R, anything else is unusable.
    """
    if a == b:
        return a
    if {a, b} in ({"Z", "I"}, {"Z", "R"}):
        return "I" if "I" in (a, b) else "R"
    return None


def load_jar(data: bytes) -> bytes:
    """Return the sole, stored, 4-aligned ``classes.dex`` of the jar `data`."""
    with zipfile.ZipFile(io.BytesIO(data)) as jar:
        if jar.namelist() != ["classes.dex"]:
            fail(f"jar entries {jar.namelist()}, expected only classes.dex")
        if jar.testzip() is not None:
            fail("jar CRC check failed")
        info = jar.getinfo("classes.dex")
    name_len, extra_len = struct.unpack_from("<HH", data, info.header_offset + 26)
    start = info.header_offset + 30 + name_len + extra_len
    if info.compress_type != zipfile.ZIP_STORED or start % 4:
        fail(f"classes.dex not stored, or not 4-aligned in the jar (offset {start})")
    return data[start : start + info.file_size]


def check_jar(data: bytes) -> Dex:
    """Parse and check the jar `data`; return the parsed file.

    Raises:
        DexError: The first fault found.
    """
    return Dex(load_jar(data))
