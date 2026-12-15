"""The DEX encoder behind the clipboard helper: what it refuses, and its small parts.

The encoder turns instructions into 16-bit code units. A check that goes
missing here would not fail at once: it would build a different helper than
the one that was tried. So every refusal has a test, with the value just
inside the limit and the value just outside. Expected bytes and units are
written out from the DEX format, not computed with the code under test.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from adbguest import clipjar
from adbguest.clipjar import (
    ACC_PUBLIC,
    ACC_STATIC,
    Field,
    Meth,
    MethodDef,
    Pools,
    Str,
    Type,
)

if TYPE_CHECKING:
    from adbguest.clipjar import Insn

HOLDER = "LA;"
VOID = Meth(HOLDER, "m", "()V")
S0 = Meth(HOLDER, "s0", "()V")
S1 = Meth(HOLDER, "s1", "(I)V")
S3 = Meth(HOLDER, "s3", "(III)V")
S4 = Meth(HOLDER, "s4", "(IIJ)V")
S5 = Meth(HOLDER, "s5", "(IIIJ)V")
SJ = Meth(HOLDER, "sj", "(J)V")
SD = Meth(HOLDER, "sd", "(ID)V")
FIELD = Field(HOLDER, "g", "LB;")
FIELD_BEFORE = Field(HOLDER, "f", "LB;")

# Pool order, worked out by hand. Strings sort by UTF-16 code unit: "#" first,
# then the descriptors "D" "I" "J" "LA;" "LB;" "Ljava/lang/Object;"
# "Luiprobe/ClipHelper;" "V", then the shorties "VI" "VID" "VIII" "VIIIJ"
# "VIIJ" "VJ", then "[I" (the bracket sorts after the capitals), then the
# names and text "f" "g" "hi" "m" "s0" "s1" "s3" "s4" "s5" "sd" "sj". That
# makes "hi" string 18 and "#" string 0. The types follow the order of their
# descriptors: D I J LA; LB; Object ClipHelper V [I, so LB; is type 4 (its
# descriptor is string 5) and [I is type 8 (string 15). Fields of one class
# follow their names (f, then g); methods too (m, s0, s1, s3, s4, s5, sd, sj).
# The method here only supplies the references; its code is never encoded.
POOLS = Pools(
    [
        MethodDef(
            VOID,
            ACC_PUBLIC | ACC_STATIC,
            1,
            [
                ("const-string", 0, Str("#")),
                ("const-string", 0, Str("hi")),
                ("new-instance", 0, Type("LB;")),
                ("new-array", 0, 1, Type("[I")),
                ("sget-object", 0, FIELD),
                ("sget-object", 0, FIELD_BEFORE),
                *[("invoke-static", m) for m in (S0, S1, S3, S4, S5, SJ, SD)],
            ],
            [],
        )
    ]
)
FIRST_STRING, HI, TYPE_B, TYPE_INT_ARRAY, FIELD_G, FIELD_F = 0, 18, 4, 8, 1, 0
LABELS = {"x": 2}


def encode(ins, *, here=0, labels=None, registers=300):
    """Encode `ins` against the shared pools."""
    return clipjar.encode(ins, here, labels or {}, POOLS, registers)


def encoded_units(ins, **kwargs):
    return encode(ins, **kwargs)[0]


# --- Pools.index ------------------------------------------------------------


def test_each_kind_of_reference_has_its_pool_index():
    assert POOLS.index(Str("#")) == FIRST_STRING
    assert POOLS.index(Str("hi")) == HI
    assert POOLS.index(Type("LB;")) == TYPE_B
    assert POOLS.index(Type("[I")) == TYPE_INT_ARRAY
    assert POOLS.index(FIELD) == FIELD_G
    assert POOLS.index(FIELD_BEFORE) == FIELD_F
    assert POOLS.index(S1) == 2
    assert POOLS.index(SJ) == 7


@pytest.mark.parametrize("operand", [0, 5, -1, "hi", "", "LB;", 1.5, None, b"x"])
def test_an_operand_that_is_not_a_reference_has_no_index(operand):
    with pytest.raises(TypeError, match="not a reference"):
        POOLS.index(operand)


# --- registers --------------------------------------------------------------

# One instruction per register field: (builder, width of the field in bits).
REGISTER_FIELDS = {
    "11x": (lambda r: ("move-result", r), 8),
    "12x first": (lambda r: ("move-object", r, 0), 4),
    "12x second": (lambda r: ("move-object", 0, r), 4),
    "11n": (lambda r: ("const/4", r, 0), 4),
    "21s": (lambda r: ("const/16", r, 0), 8),
    "21c": (lambda r: ("const-string", r, Str("hi")), 8),
    "22c first": (lambda r: ("new-array", r, 0, Type("[I")), 4),
    "22c second": (lambda r: ("new-array", 0, r, Type("[I")), 4),
    "22b first": (lambda r: ("add-int/lit8", r, 0, 0), 8),
    "22b second": (lambda r: ("add-int/lit8", 0, r, 0), 8),
    "23x first": (lambda r: ("aget-object", r, 0, 0), 8),
    "23x second": (lambda r: ("aget-object", 0, r, 0), 8),
    "23x third": (lambda r: ("aget-object", 0, 0, r), 8),
    "22t first": (lambda r: ("if-eq", r, 0, "x"), 4),
    "22t second": (lambda r: ("if-eq", 0, r, "x"), 4),
    "21t": (lambda r: ("if-eqz", r, "x"), 8),
    "35c first": (lambda r: ("invoke-virtual", S3, r, 0, 1, 2), 4),
    "35c second": (lambda r: ("invoke-virtual", S3, 0, r, 1, 2), 4),
    "35c third": (lambda r: ("invoke-virtual", S3, 0, 1, r, 2), 4),
    "35c fourth": (lambda r: ("invoke-virtual", S3, 0, 1, 2, r), 4),
}
FIELD_IDS = list(REGISTER_FIELDS)


@pytest.mark.parametrize("field", FIELD_IDS)
def test_the_highest_register_the_field_holds_is_accepted(field):
    build, bits = REGISTER_FIELDS[field]
    encoded_units(build((1 << bits) - 1), labels=LABELS)


@pytest.mark.parametrize("field", FIELD_IDS)
def test_a_register_over_the_field_width_is_refused(field):
    build, bits = REGISTER_FIELDS[field]
    with pytest.raises(ValueError, match="bad register"):
        encoded_units(build(1 << bits), labels=LABELS)


@pytest.mark.parametrize("field", FIELD_IDS)
def test_the_last_register_of_the_method_is_accepted(field):
    build, _ = REGISTER_FIELDS[field]
    encoded_units(build(4), labels=LABELS, registers=5)


@pytest.mark.parametrize("field", FIELD_IDS)
def test_a_register_equal_to_the_register_count_is_refused(field):
    build, _ = REGISTER_FIELDS[field]
    with pytest.raises(ValueError, match="bad register"):
        encoded_units(build(5), labels=LABELS, registers=5)


@pytest.mark.parametrize("field", FIELD_IDS)
@pytest.mark.parametrize("register", [-1, "1", 1.5, None, b"\1"])
def test_a_register_that_is_not_a_non_negative_int_is_refused(field, register):
    build, _ = REGISTER_FIELDS[field]
    with pytest.raises(ValueError, match="bad register"):
        encoded_units(build(register), labels=LABELS)


def test_sixteen_registers_leave_v15_the_highest_in_a_four_bit_field():
    assert encoded_units(("move-object", 15, 15), registers=16) == [0xFF07]
    with pytest.raises(ValueError, match="bad register"):
        encoded_units(("move-object", 16, 0), registers=16)


def test_more_than_sixteen_registers_still_cap_a_four_bit_field_at_v15():
    assert encoded_units(("move-object", 15, 15), registers=40) == [0xFF07]
    with pytest.raises(ValueError, match="bad register"):
        encoded_units(("move-object", 0, 16), registers=40)


def test_the_highest_eight_bit_register_is_encoded():
    assert encoded_units(("move-result", 255)) == [0xFF0A]
    assert encoded_units(("move-result", 0)) == [0x000A]


# --- literals ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("literal", "units"),
    [(-8, [0x8112]), (-1, [0xF112]), (0, [0x0112]), (7, [0x7112])],
)
def test_const4_accepts_four_bit_signed_literals(literal, units):
    assert encoded_units(("const/4", 1, literal)) == units


@pytest.mark.parametrize("literal", [-9, 8])
def test_const4_refuses_a_literal_one_beyond_four_bits(literal):
    with pytest.raises(ValueError, match="needs more than 4 bits"):
        encoded_units(("const/4", 1, literal))


@pytest.mark.parametrize(
    ("literal", "units"),
    [(-128, [0x02D8, 0x8003]), (-1, [0x02D8, 0xFF03]), (127, [0x02D8, 0x7F03])],
)
def test_add_int_lit8_accepts_eight_bit_signed_literals(literal, units):
    assert encoded_units(("add-int/lit8", 2, 3, literal)) == units


@pytest.mark.parametrize("literal", [-129, 128])
def test_add_int_lit8_refuses_a_literal_one_beyond_eight_bits(literal):
    with pytest.raises(ValueError, match="needs more than 8 bits"):
        encoded_units(("add-int/lit8", 2, 3, literal))


@pytest.mark.parametrize(
    ("literal", "units"),
    [
        (-32768, [0x0413, 0x8000]),
        (-1, [0x0413, 0xFFFF]),
        (0, [0x0413, 0x0000]),
        (32767, [0x0413, 0x7FFF]),
    ],
)
def test_const16_accepts_sixteen_bit_signed_literals(literal, units):
    assert encoded_units(("const/16", 4, literal)) == units


@pytest.mark.parametrize("literal", [-32769, 32768])
def test_const16_refuses_a_literal_one_beyond_sixteen_bits(literal):
    with pytest.raises(ValueError, match="needs more than 16 bits"):
        encoded_units(("const/16", 4, literal))


def test_const_wide16_takes_the_same_sixteen_bit_literals():
    assert encoded_units(("const-wide/16", 1, -32768)) == [0x0116, 0x8000]
    with pytest.raises(ValueError, match="needs more than 16 bits"):
        encoded_units(("const-wide/16", 1, 32768))


@pytest.mark.parametrize("literal", ["1", 1.5, None, Str("1")])
@pytest.mark.parametrize("ins", ["const/4", "const/16", "add-int/lit8"])
def test_a_literal_that_is_not_an_int_is_refused(ins, literal):
    operands = (2, 3, literal) if ins == "add-int/lit8" else (2, literal)
    with pytest.raises(ValueError, match="needs more than"):
        encoded_units((ins, *operands))


# --- branch offsets ---------------------------------------------------------


@pytest.mark.parametrize(
    ("here", "target", "units"),
    [
        (0, 127, [0x7F28]),
        (0, 1, [0x0128]),
        (5, 4, [0xFF28]),
        (200, 72, [0x8028]),
    ],
)
def test_goto_reaches_offsets_from_minus_128_to_127(here, target, units):
    assert encoded_units(("goto", "x"), here=here, labels={"x": target}) == units


@pytest.mark.parametrize(("here", "target"), [(0, 128), (200, 71), (0, 1000)])
def test_goto_refuses_an_offset_beyond_eight_bits(here, target):
    with pytest.raises(ValueError, match="needs more than 8 bits"):
        encoded_units(("goto", "x"), here=here, labels={"x": target})


@pytest.mark.parametrize(
    ("here", "target", "units"),
    [
        (0, 32767, [0x0338, 0x7FFF]),
        (40000, 7232, [0x0338, 0x8000]),
        (3, 2, [0x0338, 0xFFFF]),
    ],
)
def test_if_eqz_reaches_offsets_from_minus_32768_to_32767(here, target, units):
    assert encoded_units(("if-eqz", 3, "x"), here=here, labels={"x": target}) == units


@pytest.mark.parametrize(("here", "target"), [(0, 32768), (40000, 7231)])
def test_if_eqz_refuses_an_offset_beyond_sixteen_bits(here, target):
    with pytest.raises(ValueError, match="needs more than 16 bits"):
        encoded_units(("if-eqz", 3, "x"), here=here, labels={"x": target})


def test_a_two_register_branch_has_the_same_sixteen_bit_offset():
    ins = ("if-eq", 1, 2, "x")
    assert encoded_units(ins, here=0, labels={"x": 32767}) == [0x2132, 0x7FFF]
    with pytest.raises(ValueError, match="needs more than 16 bits"):
        encoded_units(ins, here=0, labels={"x": 32768})


def test_a_branch_to_a_label_that_does_not_exist_is_an_error():
    with pytest.raises(KeyError):
        encoded_units(("goto", "nowhere"))


# --- invokes ----------------------------------------------------------------


@pytest.mark.parametrize("ref", ["clipjar", 1, Str("x"), Type("LB;"), FIELD, None])
def test_an_invoke_needs_a_method_as_its_first_operand(ref):
    with pytest.raises(TypeError, match="a method reference is needed"):
        encoded_units(("invoke-static", ref, 0))


def test_a_static_invoke_with_no_parameters_takes_no_registers():
    assert encode(("invoke-static", S0)) == ([0x0071, 1, 0x0000], 0)


def test_a_static_invoke_packs_its_registers_four_bits_each():
    assert encode(("invoke-static", S3, 1, 2, 3)) == ([0x3071, 3, 0x0321], 3)
    assert encode(("invoke-static", S1, 9)) == ([0x1071, 2, 0x0009], 1)


def test_an_instance_invoke_takes_the_receiver_as_one_more_register():
    assert encode(("invoke-virtual", S1, 5, 6)) == ([0x206E, 2, 0x0065], 2)
    assert encode(("invoke-direct", S1, 5, 6)) == ([0x2070, 2, 0x0065], 2)
    assert encode(("invoke-virtual", S0, 7)) == ([0x106E, 1, 0x0007], 1)


def test_a_static_invoke_refuses_a_register_for_a_receiver():
    with pytest.raises(ValueError, match="2 argument registers, need 1"):
        encoded_units(("invoke-static", S1, 5, 6))


def test_an_instance_invoke_refuses_a_call_without_a_receiver():
    with pytest.raises(ValueError, match="1 argument registers, need 2"):
        encoded_units(("invoke-virtual", S1, 5))
    with pytest.raises(ValueError, match="0 argument registers, need 1"):
        encoded_units(("invoke-virtual", S0))


def test_an_invoke_refuses_too_few_registers():
    with pytest.raises(ValueError, match="2 argument registers, need 3"):
        encoded_units(("invoke-static", S3, 1, 2))
    with pytest.raises(ValueError, match="0 argument registers, need 3"):
        encoded_units(("invoke-static", S3))


def test_an_invoke_refuses_too_many_registers():
    with pytest.raises(ValueError, match="4 argument registers, need 3"):
        encoded_units(("invoke-static", S3, 1, 2, 3, 4))


def test_a_long_parameter_takes_two_register_words():
    assert encode(("invoke-static", SJ, 2, 3)) == ([0x2071, 7, 0x0032], 2)
    with pytest.raises(ValueError, match="1 argument registers, need 2"):
        encoded_units(("invoke-static", SJ, 2))
    with pytest.raises(ValueError, match="3 argument registers, need 2"):
        encoded_units(("invoke-static", SJ, 2, 3, 4))


def test_a_double_parameter_takes_two_register_words_too():
    assert encode(("invoke-static", SD, 1, 2, 3)) == ([0x3071, 6, 0x0321], 3)
    with pytest.raises(ValueError, match="2 argument registers, need 3"):
        encoded_units(("invoke-static", SD, 1, 2))


def test_this_encoder_takes_up_to_four_argument_words():
    assert encode(("invoke-static", S4, 1, 2, 3, 4)) == ([0x4071, 4, 0x4321], 4)
    assert encode(("invoke-virtual", S3, 1, 2, 3, 4)) == ([0x406E, 3, 0x4321], 4)


def test_this_encoder_refuses_five_argument_words_though_the_format_allows_five():
    with pytest.raises(ValueError, match="argument registers"):
        encoded_units(("invoke-static", S5, 1, 2, 3, 4, 5))
    with pytest.raises(ValueError, match="argument registers"):
        encoded_units(("invoke-virtual", S4, 1, 2, 3, 4, 5))


def test_an_invoke_reports_the_words_it_needs_as_outs():
    assert encode(("invoke-static", S0))[1] == 0
    assert encode(("invoke-static", S4, 0, 1, 2, 3))[1] == 4
    assert encode(("move-result", 0))[1] == 0


# --- the other formats --------------------------------------------------------

ONE_OF_EACH_FORMAT = [
    (("return-void",), [0x000E]),
    (("move-result", 3), [0x030A]),
    (("const/4", 1, 2), [0x2112]),
    (("move-object", 1, 2), [0x2107]),
    (("goto", "x"), [0x0228]),
    (("const/16", 1, 300), [0x0113, 0x012C]),
    (("const-string", 2, Str("hi")), [0x021A, 18]),
    (("new-instance", 1, Type("LB;")), [0x0122, 4]),
    (("sget-object", 0, FIELD), [0x0062, 1]),
    (("if-eqz", 2, "x"), [0x0238, 0x0002]),
    (("new-array", 2, 1, Type("[I")), [0x1223, 8]),
    (("if-eq", 1, 2, "x"), [0x2132, 0x0002]),
    (("add-int/lit8", 2, 3, -1), [0x02D8, 0xFF03]),
    (("aget-object", 3, 0, 1), [0x0346, 0x0100]),
    (("invoke-static", S0), [0x0071, 1, 0x0000]),
]


@pytest.mark.parametrize(
    ("ins", "units"), ONE_OF_EACH_FORMAT, ids=[i[0][0] for i in ONE_OF_EACH_FORMAT]
)
def test_an_instruction_of_each_format_encodes_to_its_units(ins, units):
    assert encoded_units(ins, labels=LABELS) == units


def test_every_format_in_the_table_is_covered_above():
    covered = {clipjar.OPS[ins[0]][1] for ins, _ in ONE_OF_EACH_FORMAT}
    assert covered == {fmt for _, fmt in clipjar.OPS.values()}


def test_an_unknown_instruction_format_is_refused(monkeypatch):
    monkeypatch.setitem(clipjar.OPS, "odd-op", (0x99, "31i"))
    with pytest.raises(ValueError, match="unsupported format 31i"):
        encoded_units(("odd-op", 0, 1))


def test_an_unknown_mnemonic_is_refused():
    with pytest.raises(KeyError):
        encoded_units(("no-such-op", 0))


# --- descriptors ------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("", ()),
        ("I", ("I",)),
        ("IZ", ("I", "Z")),
        ("Ljava/lang/String;", ("Ljava/lang/String;",)),
        ("[I", ("[I",)),
        ("[[J", ("[[J",)),
        ("[Ljava/lang/Object;", ("[Ljava/lang/Object;",)),
        (
            "ILjava/lang/String;[I[[Landroid/os/IBinder;JLA;D",
            (
                "I",
                "Ljava/lang/String;",
                "[I",
                "[[Landroid/os/IBinder;",
                "J",
                "LA;",
                "D",
            ),
        ),
    ],
)
def test_descriptors_split_at_the_end_of_each_type(text, expected):
    assert clipjar.split_descriptors(text) == expected


@pytest.mark.parametrize(
    ("ret", "params", "expected"),
    [
        ("V", (), "V"),
        ("I", ("I",), "II"),
        ("Ljava/lang/String;", (), "L"),
        ("[I", (), "L"),
        ("V", ("[Ljava/lang/Object;",), "VL"),
        ("Z", ("I", "Ljava/lang/String;", "[J", "D", "[[I"), "ZILLDL"),
    ],
)
def test_the_shorty_has_one_letter_per_type_with_references_as_l(ret, params, expected):
    assert clipjar.shorty(ret, params) == expected


@pytest.mark.parametrize(
    ("params", "expected"),
    [
        ((), 0),
        (("I",), 1),
        (("J",), 2),
        (("D",), 2),
        (("I", "J", "D", "Z"), 6),
        (("[J",), 1),
        (("[[D",), 1),
        (("Ljava/lang/Long;",), 1),
        (("Ljava/lang/String;", "[I", "F"), 3),
    ],
)
def test_long_and_double_take_two_register_words_and_the_rest_one(params, expected):
    assert clipjar.words(params) == expected


def test_a_method_reads_its_parameters_and_return_from_its_signature():
    ref = Meth(HOLDER, "m", "(I[JLjava/lang/String;D)Ljava/lang/Object;")
    assert ref.params == ("I", "[J", "Ljava/lang/String;", "D")
    assert ref.ret == "Ljava/lang/Object;"
    assert Meth(HOLDER, "m", "()V").params == ()


# --- LEB128, MUTF-8 and fixed-size integers -------------------------------------


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (0, b"\x00"),
        (1, b"\x01"),
        (127, b"\x7f"),
        (128, b"\x80\x01"),
        (129, b"\x81\x01"),
        (16383, b"\xff\x7f"),
        (16384, b"\x80\x80\x01"),
        (0x1FFFFF, b"\xff\xff\x7f"),
        (0x200000, b"\x80\x80\x80\x01"),
        (0x0FFFFFFF, b"\xff\xff\xff\x7f"),
        (0x10000000, b"\x80\x80\x80\x80\x01"),
        (0xFFFFFFFF, b"\xff\xff\xff\xff\x0f"),
    ],
)
def test_uleb_uses_seven_bits_a_byte_with_the_high_bit_meaning_more(value, expected):
    assert clipjar.uleb(value) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("", b""),
        ("A", b"\x41"),
        ("\x00", b"\xc0\x80"),
        ("a\x00b", b"a\xc0\x80b"),
        ("\x01", b"\x01"),
        ("\x7f", b"\x7f"),
        ("\x80", b"\xc2\x80"),
        ("\xe9", b"\xc3\xa9"),
        ("\u07ff", b"\xdf\xbf"),
        ("\u0800", b"\xe0\xa0\x80"),
        ("\u20ac", b"\xe2\x82\xac"),
        ("\uffff", b"\xef\xbf\xbf"),
        ("\ud800", b"\xed\xa0\x80"),
        ("\udc00", b"\xed\xb0\x80"),
        ("\U0001f600", b"\xed\xa0\xbd\xed\xb8\x80"),
        ("\U00010000", b"\xed\xa0\x80\xed\xb0\x80"),
        ("\U0010ffff", b"\xed\xaf\xbf\xed\xbf\xbf"),
    ],
)
def test_mutf8_encodes_nul_in_two_bytes_and_other_characters_by_their_utf16_units(
    text, expected
):
    assert clipjar.mutf8(text) == expected


@pytest.mark.parametrize(
    ("value", "size", "expected"),
    [
        (0, 1, b"\x00"),
        (255, 1, b"\xff"),
        (0x0102, 2, b"\x02\x01"),
        (0xFFFF, 2, b"\xff\xff"),
        (0, 4, b"\x00\x00\x00\x00"),
        (0x01020304, 4, b"\x04\x03\x02\x01"),
        (0xFFFFFFFF, 4, b"\xff\xff\xff\xff"),
    ],
)
def test_le_writes_the_low_byte_first(value, size, expected):
    assert clipjar.le(value, size) == expected


@pytest.mark.parametrize(
    ("value", "size"), [(256, 1), (65536, 2), (0x100000000, 4), (-1, 1), (-1, 4)]
)
def test_le_refuses_a_value_that_does_not_fit(value, size):
    with pytest.raises(OverflowError):
        clipjar.le(value, size)


def test_put_overwrites_fields_one_after_another_from_the_offset():
    out = bytearray(b"\xaa" * 10)
    clipjar.put(out, 2, (0x0102, 2), (0xAABBCCDD, 4), (7, 1))
    assert out == bytearray(b"\xaa\xaa\x02\x01\xdd\xcc\xbb\xaa\x07\xaa")


def test_put_with_no_fields_changes_nothing():
    out = bytearray(b"abc")
    clipjar.put(out, 1)
    assert out == bytearray(b"abc")


def test_put_refuses_a_value_that_does_not_fit_its_field():
    out = bytearray(4)
    with pytest.raises(OverflowError):
        clipjar.put(out, 0, (256, 1))
    assert out == bytearray(4)


# --- label addresses ----------------------------------------------------------


def test_a_label_is_the_code_unit_address_of_the_next_instruction():
    code: list[Insn | str] = [
        "start",
        ("return-void",),  # 1 unit
        "after_return",
        ("const/16", 0, 1),  # 2 units
        "after_const",
        ("invoke-static", S0),  # 3 units
        "twin_a",
        "twin_b",
        ("goto", "start"),  # 1 unit
        ("const-string", 0, Str("hi")),  # 2 units
        "end",
    ]
    method = MethodDef(VOID, ACC_STATIC, 1, code, [])
    assert clipjar.label_addresses(method) == {
        "start": 0,
        "after_return": 1,
        "after_const": 3,
        "twin_a": 6,
        "twin_b": 6,
        "end": 9,
    }


def test_a_method_with_no_labels_has_no_addresses():
    method = MethodDef(VOID, ACC_STATIC, 1, [("return-void",)], [])
    assert clipjar.label_addresses(method) == {}


@pytest.mark.parametrize(
    ("ins", "width"),
    [
        (ins, len(units))
        for ins, units in ONE_OF_EACH_FORMAT
        if ins[0] != "invoke-static"
    ]
    + [(("invoke-static", S0), 3), (("invoke-virtual", S1, 0, 1), 3)],
    ids=lambda v: v[0] if isinstance(v, tuple) else str(v),
)
def test_each_instruction_advances_the_address_by_the_units_it_encodes_to(ins, width):
    method = MethodDef(VOID, ACC_STATIC, 4, [ins, "next"], [])
    assert clipjar.label_addresses(method) == {"next": width}


# --- code_item ----------------------------------------------------------------

THREE_RETURNS = ["a", ("return-void",), "b", ("return-void",), "c", ("return-void",)]
FOUR_RETURNS = [*THREE_RETURNS, "d", ("return-void",)]


def code_item(code, tries, *, ref=VOID, access=ACC_STATIC, registers=1):
    return clipjar.code_item(MethodDef(ref, access, registers, code, tries), POOLS)


def test_code_without_tries_has_only_a_header_and_its_units():
    assert code_item(THREE_RETURNS, []) == (
        b"\x01\x00\x00\x00\x00\x00\x00\x00"  # registers 1, ins 0, outs 0, tries 0
        b"\x00\x00\x00\x00"  # debug_info_off
        b"\x03\x00\x00\x00"  # insns_size
        b"\x0e\x00\x0e\x00\x0e\x00"
    )


def test_an_odd_number_of_units_is_padded_before_the_tries():
    assert code_item(THREE_RETURNS, [("a", "b", "c")]) == (
        b"\x01\x00\x00\x00\x00\x00\x01\x00"  # one try
        b"\x00\x00\x00\x00"
        b"\x03\x00\x00\x00"
        b"\x0e\x00\x0e\x00\x0e\x00"
        b"\x00\x00"  # padding
        b"\x00\x00\x00\x00\x01\x00\x01\x00"  # try: start 0, 1 unit, handler at 1
        b"\x01"  # one handler
        b"\x00\x02"  # catch-all only, at address 2
    )


def test_an_even_number_of_units_is_not_padded():
    assert code_item(FOUR_RETURNS, [("a", "b", "c")]) == (
        b"\x01\x00\x00\x00\x00\x00\x01\x00"
        b"\x00\x00\x00\x00"
        b"\x04\x00\x00\x00"
        b"\x0e\x00\x0e\x00\x0e\x00\x0e\x00"
        b"\x00\x00\x00\x00\x01\x00\x01\x00"
        b"\x01"
        b"\x00\x02"
    )


def test_two_tries_that_share_a_handler_share_one_handler_entry():
    item = code_item(FOUR_RETURNS, [("a", "b", "d"), ("b", "c", "d")])
    assert item == (
        b"\x01\x00\x00\x00\x00\x00\x02\x00"  # two tries
        b"\x00\x00\x00\x00"
        b"\x04\x00\x00\x00"
        b"\x0e\x00\x0e\x00\x0e\x00\x0e\x00"
        b"\x00\x00\x00\x00\x01\x00\x01\x00"  # [0, 1) -> handler at 1
        b"\x01\x00\x00\x00\x01\x00\x01\x00"  # [1, 2) -> handler at 1
        b"\x01"  # one handler
        b"\x00\x03"  # catch-all at address 3
    )


def test_tries_with_different_handlers_each_get_an_entry_in_order_of_first_use():
    code = [
        *["a", ("return-void",), "b", ("return-void",)],
        *["c", ("return-void",), "d", ("return-void",)],
        *["e", ("return-void",), "f", ("return-void",)],
        *["h", ("return-void",), "i", ("return-void",)],
    ]
    item = code_item(code, [("a", "b", "i"), ("c", "d", "h"), ("e", "f", "i")])
    assert item == (
        b"\x01\x00\x00\x00\x00\x00\x03\x00"  # three tries
        b"\x00\x00\x00\x00"
        b"\x08\x00\x00\x00"
        b"\x0e\x00\x0e\x00\x0e\x00\x0e\x00\x0e\x00\x0e\x00\x0e\x00\x0e\x00"
        b"\x00\x00\x00\x00\x01\x00\x01\x00"  # [0, 1) -> first handler
        b"\x02\x00\x00\x00\x01\x00\x03\x00"  # [2, 3) -> second handler
        b"\x04\x00\x00\x00\x01\x00\x01\x00"  # [4, 5) -> first handler
        b"\x02"  # two handlers
        b"\x00\x07"  # first: catch-all at 7, entry at offset 1
        b"\x00\x06"  # second: catch-all at 6, entry at offset 3
    )


def test_a_handler_address_over_127_takes_two_bytes_of_leb128():
    code = ["a", *[("return-void",)] * 130, "h", ("return-void",)]
    item = code_item(code, [("a", "h", "h")])
    assert item.endswith(b"\x01\x00\x82\x01")
    assert item[-12:-4] == b"\x00\x00\x00\x00\x82\x00\x01\x00"


def test_a_static_method_has_no_receiver_among_its_ins():
    ref = Meth(HOLDER, "m", "(IJ)V")
    item = code_item(THREE_RETURNS, [], ref=ref, registers=5)
    assert item[:6] == b"\x05\x00\x03\x00\x00\x00"


def test_an_instance_method_counts_its_receiver_among_its_ins():
    ref = Meth(HOLDER, "m", "(IJ)V")
    item = code_item(THREE_RETURNS, [], ref=ref, access=ACC_PUBLIC, registers=5)
    assert item[:6] == b"\x05\x00\x04\x00\x00\x00"


def test_the_outs_are_the_most_words_any_invoke_passes():
    code = [
        ("invoke-static", S1, 1),
        ("invoke-static", S4, 1, 2, 4, 5),
        ("invoke-static", S3, 1, 2, 3),
        ("return-void",),
    ]
    # The parameters of S5 sit in v1 to v5: three ints, then a long in v4 and v5.
    item = code_item(code, [], ref=S5, registers=6)
    assert item == (
        b"\x06\x00\x05\x00\x04\x00\x00\x00"  # registers 6, ins 5, outs 4
        b"\x00\x00\x00\x00"
        b"\x0a\x00\x00\x00"
        b"\x71\x10\x02\x00\x01\x00"  # invoke-static {v1}, method 2
        b"\x71\x40\x04\x00\x21\x54"  # invoke-static {v1, v2, v4, v5}, method 4
        b"\x71\x30\x03\x00\x21\x03"  # invoke-static {v1..v3}, method 3
        b"\x0e\x00"
    )
