"""DATA003 reports a date or time only when XSD 1.1 rejects its lexical form (issue: false positives of RDFLib).

DATA003 asks ``rdflib.Literal.ill_typed``.  For ``xsd:date``, ``xsd:dateTime`` and ``xsd:time`` that answer rejects
lexical forms XSD 1.1 (the datatypes OWL 2 maps, Structural Specification 4) accepts: ``24:00:00`` (``endOfDayFrag``),
the year ``0000`` and a negative year (``yearFrag``) and a year of more than four digits.  A finding says "it is not a
valid xsd:dateTime", so on these forms it states something false.  The forms XSD rejects stay findings.

The validator that decides it (``literals._xsd_accepts``) is checked against an independent XSD 1.1 implementation,
``xmlschema`` (issue #239), on a grid of edge cases and on generated forms of the three datatypes.
"""

from __future__ import annotations

import re
from calendar import isleap, monthrange
from collections.abc import Callable

import pytest
import xmlschema
from hypothesis import given
from hypothesis import strategies as st
from hypothesis_strategies import budget
from rdflib import Literal
from rdflib.namespace import XSD
from rule_harness import graph

from ontolint import Linter
from ontolint.rules import literals as literals_module

VALID = [
    ("dateTime", "2020-01-01T24:00:00"),
    ("dateTime", "2020-01-01T24:00:00Z"),
    ("dateTime", "2020-01-01T24:00:00.000+01:00"),
    ("dateTime", "0000-01-01T00:00:00"),
    ("dateTime", "-0044-03-15T12:00:00Z"),
    ("dateTime", "12020-01-01T00:00:00"),
    ("time", "24:00:00"),
    ("time", "24:00:00.0Z"),
    ("date", "0000-01-01"),
    ("date", "-0001-01-01"),
    ("date", "12020-01-01"),
    ("date", "0000-02-29"),  # year 0000 is a leap year in XSD 1.1
    ("date", "-0004-02-29"),
    ("date", "2000-02-29"),
    ("date", "2020-12-31+14:00"),
    # whiteSpace is collapse for these atomic datatypes (XSD 1.1 Part 2, 4.3.6): the lexical form is normalized first
    ("dateTime", " 2020-01-01T24:00:00 "),
    ("dateTime", "\t2020-01-01T24:00:00Z\n"),
    ("dateTime", "\r\n0000-01-01T00:00:00\r\n"),
    ("time", " 24:00:00 "),
    ("date", "\t12020-01-01\t"),
    ("date", " 0000-02-29\n"),
]
INVALID = [
    ("dateTime", "2020-01-01T24:00:01"),
    ("dateTime", "2020-01-01T24:01:00"),
    ("dateTime", "2020-01-01T25:00:00"),
    ("dateTime", "2020-02-30T00:00:00"),
    ("dateTime", "2020-13-01T00:00:00"),
    ("dateTime", "20-01-01T00:00:00"),
    ("dateTime", "tomorrow"),
    ("time", "24:00:01"),
    ("time", "23:59:60"),
    ("date", "2021-02-29"),
    ("date", "1900-02-29"),
    ("date", "-0001-02-29"),
    ("date", "2020-00-10"),
    ("date", "2020-1-1"),
    ("date", "01-01-01"),
    ("dateTime", "2020-01-01T 24:00:00"),  # collapse trims the ends, it does not delete inner whitespace
    ("date", "2020-01-01\u00a0"),  # only #x20, #x9, #xA and #xD are XML whitespace
    ("date", " 2021-02-29 "),
]


def _messages(datatype: str, lexical: str) -> list[str]:
    turtle = lexical.replace("\\", "\\\\").replace("\t", "\\t").replace("\n", "\\n").replace("\r", "\\r")
    data = graph(f'ex:A a owl:Class ; rdfs:label "A" ; ex:p "{turtle}"^^xsd:{datatype} .')
    return [f.message for f in Linter(data).execute(["DATA003"]).findings]


@pytest.mark.parametrize(("datatype", "lexical"), VALID)
def test_a_lexical_form_xsd_1_1_accepts_is_not_reported(datatype: str, lexical: str) -> None:
    assert _messages(datatype, lexical) == []


@pytest.mark.parametrize(("datatype", "lexical"), INVALID)
def test_a_lexical_form_xsd_1_1_rejects_is_still_reported(datatype: str, lexical: str) -> None:
    assert len(_messages(datatype, lexical)) == 1


# --- a model of the lexical space, against the validator (hypothesis) ------------------------------------------------


XSD_DATE, XSD_DATE_TIME = XSD.date, XSD.dateTime

DATE = st.tuples(st.integers(-9999, 99999), st.integers(0, 13), st.integers(0, 32))
ZONE = st.sampled_from(["", "Z", "+14:00", "-14:00", "+05:30", "-00:00", "+14:01", "+15:00", "+1:00", "Z0"])


def _year(year: int) -> str:
    return f"{'-' if year < 0 else ''}{abs(year):04d}"


def _date_is_real(year: int, month: int, day: int) -> bool:
    """A date of the proleptic Gregorian calendar with the astronomical year numbering of XSD 1.1 (0000 = 1 BCE)."""
    if not 1 <= month <= 12:  # noqa: PLR2004
        return False
    february = 2
    days = 29 if month == february and isleap(year) else 28 if month == february else monthrange(2001, month)[1]
    return 1 <= day <= days


@given(DATE, ZONE)
def test_xsd_date_validator_agrees_with_the_calendar(date: tuple[int, int, int], zone: str) -> None:
    year, month, day = date
    lexical = f"{_year(year)}-{month:02d}-{day:02d}{zone}"
    zone_ok = zone in {"", "Z", "+14:00", "-14:00", "+05:30", "-00:00"}
    assert literals_module._xsd_accepts(XSD_DATE, lexical) == (_date_is_real(year, month, day) and zone_ok)


CLOCK = st.tuples(
    st.integers(0, 25), st.integers(0, 61), st.integers(0, 61), st.sampled_from(["", ".0", ".5", ".000", "."])
)


@given(DATE, CLOCK, ZONE)
def test_xsd_date_time_validator_agrees_with_the_model(
    date: tuple[int, int, int], clock: tuple[int, int, int, str], zone: str
) -> None:
    year, month, day = date
    hour, minute, second, fraction = clock
    time = f"{hour:02d}:{minute:02d}:{second:02d}{fraction}"
    lexical = f"{_year(year)}-{month:02d}-{day:02d}T{time}{zone}"
    fraction_ok = fraction != "."
    ordinary = hour < 24 and minute < 60 and second < 60  # noqa: PLR2004
    end_of_day = (hour, minute, second) == (24, 0, 0) and fraction in {"", ".0", ".000"}
    zone_ok = zone in {"", "Z", "+14:00", "-14:00", "+05:30", "-00:00"}
    expected = _date_is_real(year, month, day) and fraction_ok and (ordinary or end_of_day) and zone_ok
    assert literals_module._xsd_accepts(XSD_DATE_TIME, lexical) == expected


# --- an independent XSD 1.1 validator, against the validator (issue #239) --------------------------------------------
#
# The model above mirrors the validator's own choices.  ``xmlschema`` (MIT, a dev dependency) is a separate
# implementation of XSD 1.1 Part 2: its built-in ``date``, ``dateTime`` and ``time`` types parse with ``elementpath``'s
# own patterns and calendar.  Where the two disagree, the suite fails, unless the input falls in one of the oracle's own
# defects below.  Each defect is handled by rewriting the input the oracle sees (never the validator's) into one XSD 1.1
# judges the same way and the oracle judges correctly; each has a witness that fails once the oracle is fixed, so the
# list cannot outlive the defects it names.

ORACLE = xmlschema.XMLSchema11.builtin_types()
XML_SPACE = " \t\n\r"
_LONG_YEAR = re.compile(r"^([ \t\n\r]*)(-?[1-9][0-9]{4,})(?=-)")
_END_OF_DAY_FRACTION = re.compile(r"(24:00:00\.)([0-9]{7,})")
OVERFLOW = 2**31


def _no_unicode_space(lexical: str, datatype: str) -> str:
    """elementpath trims with ``str.strip()``, every Unicode space; collapse (Part 2, 4.3.6) trims XML spaces only.

    A space of another kind is not in any lexical form of these types, nor removed by collapse: "x" is as wrong."""
    return "".join("x" if c.isspace() and c not in XML_SPACE else c for c in lexical)


def _year_in_range(lexical: str, datatype: str) -> str:
    """elementpath tests a year above 9999 for leap with ``isleap(year + 1)`` and overflows past 2**31.

    XSD 1.1's proleptic Gregorian calendar repeats every 400 years, so year y and 2000 + y mod 400 have the same
    February; the long year's lexical form was valid, and so is its replacement."""
    if datatype == "time" or not (match := _LONG_YEAR.match(lexical)):
        return lexical
    year = int(match.group(2))
    if -OVERFLOW < year <= 9999:  # noqa: PLR2004 - in the oracle's range, negative long years included
        return lexical
    return f"{match.group(1)}{2000 + year % 400}{lexical[match.end() :]}"


def _six_fraction_digits(lexical: str, datatype: str) -> str:
    """elementpath keeps six fraction digits, so ``24:00:00.0000001`` reads as ``24:00:00``; ``endOfDayFrag`` (Part 2)
    allows zeros only.  A fraction of zeros stays valid as ``.0``, any other one stays invalid as ``.1``."""
    return _END_OF_DAY_FRACTION.sub(lambda m: m.group(1) + ("0" if set(m.group(2)) == {"0"} else "1"), lexical)


ORACLE_DEFECTS = (
    # (rewrite, datatype, witness, what XSD 1.1 says of the witness)
    (_no_unicode_space, "date", "2020-01-01\u00a0", False),
    (_no_unicode_space, "time", "\u200312:00:00", False),
    (_year_in_range, "date", "10000-02-29", True),  # 10000 is divisible by 400
    (_year_in_range, "dateTime", f"{OVERFLOW + 4}-02-29T00:00:00", True),
    (_six_fraction_digits, "dateTime", "2020-01-01T24:00:00.0000001", False),
    (_six_fraction_digits, "time", "24:00:00.0000005Z", False),
)


def _oracle_accepts(datatype: str, lexical: str) -> bool:
    for rewrite in dict.fromkeys(defect[0] for defect in ORACLE_DEFECTS):
        lexical = rewrite(lexical, datatype)
    return ORACLE[datatype].is_valid(lexical)


@pytest.mark.parametrize(("rewrite", "datatype", "witness", "xsd"), ORACLE_DEFECTS)
def test_each_oracle_defect_is_still_there_and_its_rewrite_corrects_it(
    rewrite: Callable[[str, str], str], datatype: str, witness: str, xsd: bool
) -> None:
    def raw() -> bool | None:
        try:
            return ORACLE[datatype].is_valid(witness)
        except OverflowError:
            return None

    assert raw() is not xsd, "the oracle is fixed: drop this rewrite"
    assert ORACLE[datatype].is_valid(rewrite(witness, datatype)) is xsd
    assert _oracle_accepts(datatype, witness) is xsd
    assert literals_module._xsd_accepts(XSD[datatype], witness) is xsd


@pytest.mark.parametrize(
    ("datatype", "lexical", "xsd"), [(*case, True) for case in VALID] + [(*c, False) for c in INVALID]
)
def test_the_examples_agree_with_the_oracle(datatype: str, lexical: str, xsd: bool) -> None:
    assert _oracle_accepts(datatype, lexical) is xsd


def _digits(low: int, high: int) -> st.SearchStrategy[str]:
    return st.integers(low, high).map("{:02d}".format)


def _years(scale: int) -> st.SearchStrategy[str]:
    return st.integers(-scale, scale).map(_year)


# Each part of a form, as XSD 1.1 allows it (``USUAL``) and not (``ODD``).  A form gets at most one odd part, so that
# each example tests one rule of the lexical space; whether the day exists in that month and year is left to the two
# validators.
MALFORMED = ["0", "001", "+1", " 1", "1\u0661", ""]
ODD = {
    "space": ["\u00a0", "\u2003", "\x0c", "\x85", "\u3000"],
    "year": ["00000", "010000", "999", "-999", "+2020", "--2020", "2020 ", "", "y2020"],
    "month": ["00", "13", "99", *MALFORMED],
    "day": ["00", "32", "99", *MALFORMED],
    "T": ["t", " ", "", "TT", "Z"],
    "clock": [
        *("24:00:01", "24:01:00", "24:59:59", "25:00:00", "23:60:00", "23:59:60", "23:59:61", "12:00", "120000"),
        *(f"{n}:00:00" for n in MALFORMED),
        *(f"12:{n}:00" for n in MALFORMED),
        *(f"12:00:{n}" for n in MALFORMED),
    ],
    "fraction": [".", ".5", ".0000001", "..0", ".-1", ",5", ".0 "],
    "zone": [
        "+14:01",
        "-14:59",
        "+15:00",
        "-99:00",
        "z",
        "+0100",
        "+01",
        "Z0",
        "+14:00:00",
        "-",
        "+1:00",
        "+01:0",
        "UTC",
    ],
}
"""Each part of a form as XSD 1.1 does not allow it, at least in some forms (``.5`` only after ``24:00:00``)."""
USUAL = {
    "space": st.sampled_from(["", "", " ", "\t", "\n", "\r\n"]),
    "year": _years(99999) | _years(10**12) | st.integers(-1000, 1000).map(lambda c: _year(100 * c)),
    "month": st.just("02") | _digits(1, 12),
    "day": st.sampled_from(["28", "29", "30", "31"]) | _digits(1, 31),
    "T": st.just("T"),
    "clock": st.builds("{}:{}:{}".format, _digits(0, 23), _digits(0, 59), _digits(0, 59)) | st.just("24:00:00"),
    "fraction": st.sampled_from(["", ".0", ".000000000"]) | st.from_regex(r"\.[0-9]{1,12}", fullmatch=True),
    "zone": st.one_of(
        st.sampled_from(["", "Z", "+14:00", "-14:00", "-00:00"]),
        st.builds("{}{}:{}".format, st.sampled_from("+-"), _digits(0, 13), _digits(0, 59)),
    ),
}
PARTS = {
    "date": ("space", "year", "month", "day", "zone"),
    "dateTime": ("space", "year", "month", "day", "T", "clock", "fraction", "zone"),
    "time": ("space", "clock", "fraction", "zone"),
}
TYPO = st.sampled_from(["", "0", "-", ":", "T", "."])


def _form(datatype: str, part: dict[str, str]) -> str:
    date = "{year}-{month}-{day}".format_map(part) if datatype != "time" else ""
    clock = "{clock}{fraction}".format_map(part) if datatype != "date" else ""
    return part["space"] + date + part["T"] * bool(date and clock) + clock + part["zone"] + part["space"]


@st.composite
def _lexical_forms(draw: st.DrawFn, datatype: str) -> str:
    odd = draw(st.none() | st.sampled_from(PARTS[datatype]))
    part = {name: draw(st.sampled_from(ODD[name]) if name == odd else USUAL[name]) for name in USUAL}
    if part["clock"] == "24:00:00" and odd != "fraction":  # endOfDayFrag: a fraction of zeros only
        part["fraction"] = draw(st.sampled_from(["", ".0", ".000000000"]))
    form = _form(datatype, part)
    if draw(st.integers(0, 9)) == 0:  # a character dropped or replaced, as a typo would
        at = draw(st.integers(0, len(form)))
        form = form[:at] + draw(TYPO) + form[at + 1 :]
    return form


BASELINE = {
    "space": "",
    "year": "2024",
    "month": "02",
    "day": "29",
    "T": "T",
    "clock": "24:00:00",
    "fraction": "",
    "zone": "",
}
EDGES = {
    "space": [" ", "\t", "\n", "\r", " \t\n\r "],
    "year": ["0000", "-0000", "-0001", "-0004", "-0100", "-0400", "1900", "2000", "2023", "9999", "10000", "10100"],
    "month": ["01", "12"],
    "day": ["01", "28", "30", "31"],
    "T": ["T"],
    "clock": ["00:00:00", "23:59:59", "24:00:00"],
    "fraction": ["", ".0", ".000000000", ".000000"],
    "zone": ["Z", "+14:00", "-14:00", "-00:00", "+13:59", "-13:59", "+00:00"],
}
"""Forms of each part XSD 1.1 allows, near the limits of the ``ODD`` ones."""
EDGE_FORMS = sorted(
    {
        (datatype, _form(datatype, {**BASELINE, name: value}))
        for datatype, names in PARTS.items()
        for name in names
        for value in EDGES[name] + ODD[name]
    }
    | {
        (datatype, _form(datatype, {**BASELINE, "clock": clock, "fraction": fraction, "zone": zone}))
        for datatype in ("dateTime", "time")
        for clock in ("24:00:00", "23:59:59", "24:00:01")
        for fraction in EDGES["fraction"] + ODD["fraction"]
        for zone in ("", "Z", "+14:00", "+14:01")
    }
    | {
        (datatype, _form(datatype, {**BASELINE, "year": year, "month": f"{month:02d}", "day": day, "zone": zone}))
        for datatype, zone in (("date", ""), ("date", "Z"), ("dateTime", "-14:00"))
        for year in [*EDGES["year"], "-10000", "-10001", "10400", f"{OVERFLOW + 4}"]
        for month in range(1, 13)
        for day in ("28", "29", "30", "31")
    }
)


@pytest.mark.parametrize("datatype", ["date", "dateTime", "time"])
def test_the_validator_agrees_with_an_independent_xsd_1_1_validator_at_the_edges(datatype: str) -> None:
    forms = [lexical for kind, lexical in EDGE_FORMS if kind == datatype]
    disagreements = [
        (lexical, accepted)
        for lexical in forms
        if (accepted := literals_module._xsd_accepts(XSD[datatype], lexical)) is not _oracle_accepts(datatype, lexical)
    ]
    assert disagreements == [], f"the validator's answer, where XSD 1.1 gives the other (of {len(forms)} forms)"


@pytest.mark.slow
@pytest.mark.parametrize("datatype", ["date", "dateTime", "time"])
@given(data=st.data())
@budget(2.0)
def test_the_validator_agrees_with_an_independent_xsd_1_1_validator(datatype: str, data: st.DataObject) -> None:
    noise = st.text("0123456789-+:.TZ \t\u00a0", max_size=30)
    lexical = data.draw(_lexical_forms(datatype) | noise, label="lexical")
    assert literals_module._xsd_accepts(XSD[datatype], lexical) is _oracle_accepts(datatype, lexical)


# --- where RDFLib accepts what XSD 1.1 rejects ------------------------------------------------------------------------
#
# DATA003 adds no finding RDFLib does not make (the module notes), so these forms are not reported, though XSD 1.1
# rejects them.  The list pins that documented gap: a change to report them changes the rule's specification too.

RDFLIB_ACCEPTS = [
    ("integer", "1_0"),
    ("integer", "\u0661\u0662"),  # Arabic-Indic digits: Python's int() reads them
    ("double", "inf"),
    ("double", "Infinity"),
    ("dateTime", "2020-01-01"),
    ("dateTime", "2020-01-01T00:00"),
    ("dateTime", "2020-01-01T00:00:00+14:30"),
    ("time", "12:00"),
    ("date", "2020-W01-1"),
]
XSD_INTEGER = re.compile(r"[\-+]?[0-9]+")
"""XSD 1.1 Part 2, 3.4.13.1.  Not the oracle's: elementpath reads an integer with Python's int(), as RDFLib does."""


@pytest.mark.parametrize(("datatype", "lexical"), RDFLIB_ACCEPTS)
def test_a_form_rdflib_accepts_is_not_reported_though_xsd_1_1_rejects_it(datatype: str, lexical: str) -> None:
    if datatype == "integer":
        assert ORACLE[datatype].is_valid(lexical), "the oracle reads integers as XSD 1.1 does: use it, not the pattern"
        xsd = XSD_INTEGER.fullmatch(lexical) is not None
    else:
        xsd = _oracle_accepts(datatype, lexical)
    assert not xsd
    assert Literal(lexical, datatype=XSD[datatype]).ill_typed is False  # RDFLib accepts it
    assert _messages(datatype, lexical) == []
