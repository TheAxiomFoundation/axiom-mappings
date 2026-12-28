"""The ``facts`` profile: axiom-api's serving-map grammar, and a reference interpreter for it.

A facts binding reads a PolicyEngine-shaped request (``people``, ``spm_units``, ``tax_units`` ... with
period-keyed values), never a simulation. Each input slot names where its value comes from:

    from: <field>                        a field of the first unit record carrying it (spm_units,
                                         households, tax_units, families, marital_units), or of each person
    from: {sum: [fields], scope: S}      summed over people / tax_unit.members, or one unit record, or
                                         the first SPM unit's record and its members (spm_unit+members)
          parts: {field: [fields]}       what adds up to a field, and to its parts in turn. They count where a
                                         record doesn't state the field, and never beside it
          where: {any, ages, amounts}    only the amounts of the people for whom one of these fields says yes, by the
                                         month alone
    from: {first: [field | sum, ...]}    the first alternative the household sends a value for the year
                                         for (sent as null, or only for another year, does not count);
                                         when it sends none, the last alternative
    from: {any: [fields], scope: S}      whether one of the fields says yes: true, or an amount above 0. False
                                         where one is answered for the year and none says yes; without an
                                         answer the input is not set. Of each person for a person's input.
                                         As a text it takes an amount such as 240 or 12.50, true, false,
                                         yes and no. An amount below 1e-28 counts as 0. A personal source
                                         with `any` needs a count that comes from the unit's members
          amounts: [fields]              those that hold an amount: true and yes can't be read there
          not_enough: {any, asks, says}  what the answer says where one of these fields says yes for a person, the
                                         source doesn't, and nothing that it asks for is answered with yes or no
          agree: true | [[fields]]       true: no month may say something else than the year, also beside another field's
                                         yes. With lists, neither may a field that says something else than the others of
                                         its list, or than a list in it, which is a part of the same cost
          ages: {field: {from, below}}   a field that PolicyEngine works out from the age: where a person has no
                                         answer of it, it's a yes from one age on and below another
    from: {place: [fields], flag: field} where the unit lives: the first of these fields of its household that is stated
                                         for the month, by the `map`, in upper or lower case. A value that isn't in the map
                                         leaves it open. Without any of them the flag, a yes or no
    from: {any: [<the input's own name>], scope: spm_unit}
                                         a fact that PolicyEngine has no field for, stated by the caller on the SPM unit
    from: {count: people | spm_unit.members | tax_unit.members}
    from: {builtin: pe_filing_status | aged_or_blind_count}
    period: annual | monthly-from-annual | monthly | stock (what the unit has and not gets, such as savings: as it is)
    round: cents     map: {value: code}, map_default
    unless_sent: [totals]                these totals take the input's place where all of them are sent
    above_0: true                        an amount by the month, handed on as a yes or no
    stated_as: <the input's own name>    the field of the SPM unit that states an `above_0` itself
    with: [inputs]                       handed on only beside a yes of one of these inputs
    if_needed: true                      axiom-api hands it on only where a result that is asked for reads it, and not as
                                         0 or as no: the rules take that where nothing is sent

**One month.** An input with ``monthly-from-annual``, a yes and an age are read for one month: its own value, else the
one for the year (of an amount, a twelfth). A question for the year is one for January.

**What stays open.** A field can be stated for other months only, say one thing for the month and another for the year,
be below 0, not add up with its parts, or stand on the unit and on a member. Then nobody has said what it is, and a
result that reads it has no value. The same goes for what ``unclear`` lists, a field of the unit for each of its members:

    unclear: [{any: [fields], scope: S, reason}]     one of the fields says something other than 0 and no
        when: false | {not: value}       it says no, or anything but the value
        above: amount                    only above it, for something that the unit has and not gets, such as savings
        from: age, under: age            only from the one age on and under the other. Without an age it's 40
        with_others: true                only in a unit with more than one member
        beside: [fields], ages           only beside a yes of another field
        unless: {field: yes or no}       not where one of these says this
        unless_stated: [fields]          not where one of these is stated, as 0 too: it says what counts
        unless_income: [inputs]          not where one of these inputs of the map has an amount above 0
        unless_sent: [totals]            not where all of these totals are sent
        inside: [fields]                 not where one of these is stated and at least as much: it's in there
        about: [fields]                  the fields whose inputs it leaves open, where the keys above don't say it, or a
                                         variable of the map: what the variable itself comes from
        former: true                     PolicyEngine had these fields under earlier versions, and callers still send them

``remarks: [{jurisdiction, any, scope, about: [inputs], says}]`` are sentences that axiom-api adds where one of the fields
says yes, for a result that reads one of the inputs.

A map with ``reviewed`` is closed: an amount in any other field of a member or of the unit leaves its results without a
value. ``reviewed`` is a list of what somebody has checked and that changes nothing:

    reviewed: {group: {why, law, names: [fields]}}

``open_fields`` finds all of it, and names the fields. One request is one calculation, so it also names what isn't the
same in all the months that are asked for.

The interpreter below is a line-by-line port of axiom-api's ``src/household-compat.ts`` (``statedFor``,
``amountOf``, ``sumOf``, ``monthlyAmount``, ``anyOf``, ``unclearFields``, ``unknownFields``, ``varyingFields``,
``openFields``, ``annualValue``, ``pointValue``, ``plainValue``, ``hasValueFor``, ``sumRecords``, ``alternativeSent``, ``deriveUnitInput``,
``derivePersonInput``, ``mapValue``, ``builtinValue``, ``extractFacts``). ``conformance/facts.json`` holds cases whose expected values come from running the
TypeScript; the Python must reproduce them, and axiom-api runs the same file, so the two stay one
semantics.
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any, NamedTuple

from . import ROOT

UNIT_GROUPS = ("spm_units", "households", "tax_units", "families", "marital_units")
PERSON_ONLY_SOURCES = {"age", "is_disabled", "is_blind", "is_pregnant"}
PERIODS = ("annual", "monthly-from-annual", "monthly", "stock")
ROUNDS = ("none", "cents", "whole-dollar")
SCOPES = ("people", "tax_unit.members", "spm_unit", "tax_unit", "household", "spm_unit+members")
COUNTS = ("people", "spm_unit.members", "tax_unit.members")
BUILTINS = ("pe_filing_status", "aged_or_blind_count")
PEOPLE_COUNTS = ("people", "household_size")  # the facts that a target counts its people by
CONFORMANCE = ROOT / "conformance" / "facts.json"


# ------------------------------------------------------------------ grammar

def _names(value: Any) -> bool:
    return isinstance(value, list) and bool(value) and all(isinstance(name, str) for name in value)


def _is_sum(src: Any) -> bool:
    return isinstance(src, dict) and set(src) <= {"sum", "scope", "parts", "where"} and _names(src.get("sum"))


def _is_place(src: Any) -> bool:
    return isinstance(src, dict) and {"place"} <= set(src) <= {"place", "flag"} and _names(src["place"]) and isinstance(src.get("flag", ""), str)


def _is_any(src: Any) -> bool:
    return isinstance(src, dict) and set(src) <= {"any", "scope", "ages", "amounts", "not_enough", "agree"} and _names(src.get("any"))


def _agreeing(one: Any, named: list[str]) -> bool:
    return isinstance(one, list) and bool(one) and all(name in named if isinstance(name, str) else _agreeing(name, named) for name in one)


def _source_errors(src: dict[str, Any], where: str) -> list[str]:
    """What is wrong inside a sum, an any, or an entry of `unclear`."""
    out = []
    if src.get("scope", "people") not in SCOPES:
        out.append(f"{where}: scope must be one of {SCOPES}")
    if "parts" in src:
        parts, reached, ahead = src["parts"], set(), list(src["sum"])
        if not isinstance(parts, dict) or not parts or not all(_names(names) for names in parts.values()):
            out.append(f"{where}: `parts` lists fields for a field")
        else:
            while ahead:
                name = ahead.pop()
                if name in reached:
                    out.append(f"{where}: {name} would count twice")
                    break
                reached.add(name)
                ahead += parts.get(name, [])
            else:
                if unreached := sorted(set(parts) - reached):
                    out.append(f"{where}: `parts` of {unreached}, which the sum doesn't read")
    if "where" in src:
        if not _is_any(src["where"]) or set(src["where"]) - {"any", "ages", "amounts"}:
            out.append(f"{where}: `where` has `any`, and can have `ages` and `amounts`")
        else:
            out += _source_errors(src["where"], f"{where} where")
    if "amounts" in src and (not _names(src["amounts"]) or not set(src["amounts"]) <= set(src["any"])):
        out.append(f"{where}: `amounts` lists some of the `any` fields")
    if "not_enough" in src:
        more = src["not_enough"]
        if not isinstance(more, dict) or set(more) != {"any", "asks", "says"} or not _names(more["any"]) or not _names(more["asks"]) or not isinstance(more["says"], str):
            out.append(f"{where}: `not_enough` lists fields in `any` and `asks`, and gives the text `says`")
    if "agree" in src and src["agree"] is not True and (
            not isinstance(src["agree"], list) or not src["agree"] or not all(_agreeing(one, src["any"]) for one in src["agree"])):
        out.append(f"{where}: `agree` is true, or lists `any` fields of one cost")
    if "ages" in src:
        ages, named = src["ages"], src.get("beside", src.get("any"))
        if not isinstance(ages, dict) or not ages or not set(ages) <= set(named) or not all(
                isinstance(r, dict) and r and set(r) <= {"from", "below"} and all(_number(v) is not None for v in r.values()) for r in ages.values()):
            out.append(f"{where}: `ages` gives `from`, `below` or both, as numbers, for a field that is read")
    return out


UNCLEAR_KEYS = {"any", "scope", "reason", "when", "above", "from", "under", "beside", "ages", "unless", "unless_stated", "unless_income",
                "unless_sent", "inside", "about", "with_others", "former"}


def unclear_errors(fact: Any, where: str) -> list[str]:
    if not isinstance(fact, dict) or not _names(fact.get("any")) or not isinstance(fact.get("reason"), str) or not fact["reason"]:
        return [f"{where}: an unclear fact lists fields in `any` and gives a `reason`"]
    out = _source_errors(fact, where)
    if unknown := set(fact) - UNCLEAR_KEYS:
        out.append(f"{where}: unknown keys {sorted(unknown)}")
    out += [f"{where}: `{key}` is a number" for key in ("above", "from", "under") if key in fact and _number(fact[key]) is None]
    when, unless = fact.get("when", False), fact.get("unless", {"": True})
    if when is not False and not (isinstance(when, dict) and set(when) == {"not"} and isinstance(when["not"], str)):
        out.append(f"{where}: `when` is false or {{not: a text}}")
    out += [f"{where}: `{key}` is true" for key in ("with_others", "former") if fact.get(key, True) is not True]
    if not isinstance(unless, dict) or not unless or not all(isinstance(v, bool) for v in unless.values()):
        out.append(f"{where}: `unless` gives true or false for a field")
    if "ages" in fact and "beside" not in fact:
        out.append(f"{where}: `ages` without `beside`")
    return out + [f"{where}: `{key}` lists fields" for key in ("beside", "unless_stated", "unless_income", "unless_sent", "inside", "about") if key in fact and not _names(fact[key])]


def grammar_errors(spec: Any, where: str) -> list[str]:
    if not isinstance(spec, dict) or "from" not in spec:
        return [f"{where}: a facts input is an object with `from`"]
    out = []
    unknown = set(spec) - {"from", "period", "round", "map", "map_default", "notes", "unless_sent", "if_needed", "above_0", "stated_as", "with"}
    if unknown:
        out.append(f"{where}: unknown keys {sorted(unknown)}")
    if not isinstance(spec.get("notes", ""), str):
        out.append(f"{where}: notes is a text")
    src = spec["from"]
    if isinstance(src, str):
        pass
    elif _is_sum(src):
        out += _source_errors(src, f"{where} sum")
    elif _is_any(src):
        out += _source_errors(src, f"{where} any")
        if beside := sorted(set(spec) & {"period", "round", "map", "map_default"}):
            out.append(f"{where}: beside `any` nothing reads {beside}")
    elif isinstance(src, dict) and set(src) == {"first"}:
        alternatives = src["first"]
        if not isinstance(alternatives, list) or len(alternatives) < 2:
            out.append(f"{where}: `first` lists at least two alternatives")
        else:
            for i, alternative in enumerate(alternatives):
                if isinstance(alternative, str):
                    continue
                if not _is_sum(alternative):
                    out.append(f"{where}: first[{i}] is a field or {{sum, scope}}, got {alternative!r}")
                elif "where" in alternative:
                    out.append(f"{where}: first[{i}] can't have `where`")
                else:
                    out += _source_errors(alternative, f"{where} first[{i}] sum")
    elif _is_place(src):
        if not isinstance(spec.get("map"), dict) or not all(isinstance(v, bool) for v in spec["map"].values()) or any(key != key.upper() for key in spec["map"]):
            out.append(f"{where}: `place` needs a `map` from names in upper case to true or false")
        if beside := sorted(set(spec) & {"period", "round", "map_default", "unless_sent"}):
            out.append(f"{where}: beside `place` nothing reads {beside}")
    elif isinstance(src, dict) and set(src) == {"count"}:
        if src["count"] not in COUNTS:
            out.append(f"{where}: count must be one of {COUNTS}")
    elif isinstance(src, dict) and set(src) == {"builtin"}:
        if src["builtin"] not in BUILTINS:
            out.append(f"{where}: builtin must be one of {BUILTINS}")
    else:
        out.append(f"{where}: `from` is a field, {{sum, scope}}, {{any, scope}}, {{first}}, {{place}}, {{count}} or {{builtin}}, got {src!r}")
    if spec.get("period") is not None and spec["period"] not in PERIODS:
        out.append(f"{where}: period must be one of {PERIODS}")
    if spec.get("round") is not None and spec["round"] not in ROUNDS:
        out.append(f"{where}: round must be one of {ROUNDS}")
    if "map_default" in spec and "map" not in spec:
        out.append(f"{where}: map_default without map")
    if spec.get("period") != "monthly-from-annual" or "map" in spec:
        out += [f"{where}: `{key}` is read for an amount by the month alone" for key in ("where", "above_0") if key in spec or (isinstance(src, dict) and key in src)]
    if spec.get("above_0", True) is not True or (isinstance(src, dict) and not {"sum", "first"} & set(src) and "above_0" in spec):
        out.append(f"{where}: `above_0` is true, for an amount")
    if "stated_as" in spec and ("above_0" not in spec or not isinstance(spec["stated_as"], str)):
        out.append(f"{where}: `stated_as` is a field beside `above_0`")
    if spec.get("period") == "stock" and (not isinstance(src, str) or "map" in spec):
        out.append(f"{where}: a `stock` is one field")
    if "with" in spec and not _names(spec["with"]):
        out.append(f"{where}: `with` lists inputs")
    if spec.get("if_needed", True) is not True:
        out.append(f"{where}: `if_needed` is true or isn't there")
    if "unless_sent" in spec and not _names(spec["unless_sent"]):
        out.append(f"{where}: `unless_sent` lists fields")
    return out


def field_scopes(src: Any) -> list[tuple[str, str | None]]:
    """(PolicyEngine field, sum scope or None) for each field a ``from`` clause reads; every alternative of a ``first``."""
    if isinstance(src, str):
        return [(src, None)]
    if not isinstance(src, dict):
        return []
    if "sum" in src:
        parts = [name for names in (src.get("parts") or {}).values() for name in names]
        return [(name, src.get("scope", "people")) for name in (*src["sum"], *parts, *(src.get("where") or {}).get("any", []))]
    if "any" in src:
        more = src.get("not_enough") or {}
        return [(name, src.get("scope", "people")) for name in dict.fromkeys((*src["any"], *more.get("any", []), *more.get("asks", [])))]
    if "place" in src:
        return [(name, "household") for name in (*src["place"], *([src["flag"]] if "flag" in src else []))]
    if "first" in src:
        return [pair for alternative in src["first"] for pair in field_scopes(alternative)]
    return []


def fields(spec: dict[str, Any]) -> list[str]:
    """The PolicyEngine fields an input reads."""
    return [*(name for name, _ in field_scopes(spec["from"])), *([spec["stated_as"]] if "stated_as" in spec else [])]


def reads(spec: dict[str, Any]) -> list[str]:
    """The same, and the age that a field is worked out from."""
    return [name for name, _ in _read_by(spec)]


def uncounted_any(doc: dict[str, Any], entities: list[dict[str, Any]] | None = None) -> str | None:
    """The input whose ``any`` could give a person somebody else's answer; None where none can (uncountedAny).

    A personal source with ``any`` needs people whom ``household_size`` counts from the unit's members, and nothing
    of the package that sets their inputs, too (``own_facts``): only then is it known who belongs to the unit and
    that the answer stays that person's. Of a map alone it's asked for every count that it makes, and with
    ``entities`` for the people of the target that the map is used for."""
    inputs = doc.get("inputs") or {}
    others = {entry.get("pin") for entry in (doc.get("overrides") or {}).values()} | set(doc.get("presumptions") or {})

    def source(name: str | None) -> Any:
        spec = inputs.get(name)
        return spec.get("from") if isinstance(spec, dict) else None

    def counted(fact: str | None) -> str | None:
        src = source(fact)
        return src.get("count") if isinstance(src, dict) else None

    def counts_members(fact: str | None) -> bool:
        return fact == "household_size" and counted(fact) in ("spm_unit.members", "tax_unit.members") and fact not in others

    def by(one: dict[str, Any]) -> str | None:
        """The fact that counts the entity. A fixed number goes before the fact beside it."""
        return None if "count" in one or "allocation" in one or one.get("own_facts") else one.get("count_from")

    if entities is None:
        people = [(fact, list(inputs)) for fact in dict.fromkeys((*PEOPLE_COUNTS, *inputs))
                  if counted(fact) or (fact in PEOPLE_COUNTS and (fact in inputs or fact in others))]
    else:
        people = [(by(one), [slot["name"] for slot in one["inputs"]]) for one in entities
                  if one["entity"] == "Person" or one.get("count_from") in PEOPLE_COUNTS or counted(one.get("count_from"))]
    for fact, names in people:
        reads = next((name for name in names if isinstance(source(name), dict) and "any" in source(name)), None)
        if reads is not None and not counts_members(fact):
            return reads
    return None


# ------------------------------------------------------------------ reference interpreter (household-compat.ts)

def _in_order(group: Any) -> dict[str, Any]:
    """The entries in the order in which JavaScript has them: whole-number names ascending, then the others as
    they were sent. "The first unit" and "the first value" are the same ones in both readers then."""
    numbers = [k for k in group or {} if re.fullmatch(r"0|[1-9][0-9]{0,9}", k) and int(k) < 2**32 - 1]
    return {k: group[k] for k in dict.fromkeys((*sorted(numbers, key=int), *(group or {})))}


def short_period(text: str) -> str:
    """PolicyEngine's other texts for one year or one month, as ``2026`` or ``2026-03`` (axiom-api's shortPeriod):
    ``year:2026``, ``month:2026-03``, both also with ``:1`` behind them, ``year:2026-01`` and ``2026-3``. Any other
    text stays as it is, and nothing reads a value under it."""
    whole = re.fullmatch(r"(year|month):(.*?)(?::1)?", text)
    unit, rest = whole.groups() if whole else (None, text)
    parts = re.fullmatch(r"([0-9]{4})(?:-(0?[1-9]|1[0-2]))?", rest)
    if parts is None or (unit == "month" and parts[2] is None):
        return text
    year, month = parts.groups()
    if month is None or (unit == "year" and int(month) == 1):
        return year
    return text if unit == "year" else f"{year}-{month.zfill(2)}"


def short_texts(record: Any) -> Any:
    """A record with every period in its short text, as axiom-api has it before anything reads the request. Two
    values for one period are refused."""
    if not isinstance(record, dict):
        return record
    out = {}
    for name, periods in record.items():
        if name == "members" or not isinstance(periods, dict):
            out[name] = periods
            continue
        texts: dict[str, str] = {}
        values: dict[str, Any] = {}
        for text, value in _in_order(periods).items():
            period = short_period(text)
            if period in values and not same(values[period], value):
                raise ValueError(f"`{name}` has two values for the same period, under `{texts[period]}` and `{text}`. Send one of them.")
            texts.setdefault(period, text)
            values[period] = value
        out[name] = values
    return out


def short_household(household: dict) -> dict:
    return {group: {i: short_texts(record) for i, record in _in_order(records).items()} for group, records in household.items()}


def _first(group: Any) -> Any:
    return next(iter(_in_order(group).values()), None)


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value if math.isfinite(value) else None


def _js_round(value: float) -> float:
    return math.floor(value + 0.5)  # Math.round: halves go up


def annual_value(periods: Any, year: str) -> float:
    if not isinstance(periods, dict):
        return 0
    bare = _number(periods.get(year))
    if bare is not None:
        return bare
    monthly = [_number(v) for k, v in periods.items() if k.startswith(f"{year}-")]
    monthly = [v for v in monthly if v is not None]
    if not monthly:
        return 0
    if len(monthly) == 1:
        return monthly[0] * 12
    return sum(monthly)


BOOLEAN_WORDS = {"true": True, "yes": True, "false": False, "no": False}
AMOUNT_TEXT = re.compile(r"-?[0-9]+(\.[0-9]+)?")
LARGEST = 7.9e28  # the rules engine holds decimals up to just above this (readNumber)


def _yes_or_amount(value: Any) -> bool | None:
    """An amount says yes above 0, true and false say what they are, and anything else says nothing. As a
    text an amount is in the digits 0 to 9, with a minus and a decimal point at most (yesOrAmount). The limits
    hold for the number as JavaScript has it, and one that is too large for that can't be read."""
    if isinstance(value, str):
        if value.lower() in BOOLEAN_WORDS:
            return BOOLEAN_WORDS[value.lower()]
        value = float(value) if AMOUNT_TEXT.fullmatch(value) else None
    if value is None or isinstance(value, bool):
        return value
    try:
        value = float(value) if isinstance(value, (int, float)) else math.inf
    except OverflowError:
        return None
    return value >= 1e-28 if abs(value) <= LARGEST else None


def _only_amount(value: Any) -> bool | None:
    """Of a field that holds an amount: true and yes are none there (onlyAmount)."""
    return None if isinstance(value, bool) or (isinstance(value, str) and value.lower() in BOOLEAN_WORDS) else _yes_or_amount(value)


def _amount_or_no(value: Any) -> bool | None:
    """Of a field in ``amounts``: a no or an empty text is no amount, as 0 is (amountOrNo)."""
    return False if value == "" or _yes_or_amount(value) is False else _only_amount(value)


# An amount that is added up reads as a text what JavaScript's Number does, as in every map before: blanks around it,
# a sign, an exponent, and a whole number behind 0x, 0o or 0b.
NUMBER_TEXT = re.compile(r"[+-]?([0-9]+\.?[0-9]*|\.[0-9]+)([eE][+-]?[0-9]+)?")
WHOLE_NUMBER_TEXT = re.compile(r"0([xX][0-9a-fA-F]+|[oO][0-7]+|[bB][01]+)")
BLANKS = "".join(map(chr, (9, 10, 11, 12, 13, 32, 0xA0, 0x1680, *range(0x2000, 0x200B), 0x2028, 0x2029, 0x202F, 0x205F, 0x3000, 0xFEFF)))


def _amount(value: Any) -> float | None:
    """A number, also as a text, that the rules engine can hold (readNumber)."""
    if isinstance(value, str):
        text = value.strip(BLANKS)
        value = float(text) if NUMBER_TEXT.fullmatch(text) else int(text, 0) if WHOLE_NUMBER_TEXT.fullmatch(text) else None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        value = float(value)
    except OverflowError:
        return None
    if not abs(value) <= LARGEST:
        return None
    return 0 if abs(value) < 1e-28 else value


class Asked(NamedTuple):
    """The month that a request is worked out for. ``yearly``: for a map whose results are for a year, such as the
    income tax; an age is the year's there."""
    year: str
    month: str
    yearly: bool = False


def asked_for(year: str, periods: list[str] | None = None, doc: dict[str, Any] | None = None) -> list[Asked]:
    """Every month that is asked for, each once (askedFor). A question for the year is one for January: axiom-api answers
    it with January's amount times twelve."""
    variables = (doc or {}).get("variables")
    yearly = variables is not None and not any(v.get("period") == "annualize-monthly" for v in variables.values())
    months = [p if PERIOD.fullmatch(p) and len(p) > 4 else f"{year}-01" for p in periods or [year]]
    return [Asked(year, month, yearly) for month in dict.fromkeys(months)]


PERIOD = re.compile(r"[0-9]{4}(-(0[1-9]|1[0-2]))?")
ROUNDED = 0.06  # half a cent a month, by the year: two texts of one amount that were rounded


class Reading(NamedTuple):
    """How a field's values are read: what one says, a month's as one for the year, whether two say the same, whether one
    for another month leaves open what the field says, and (of an age) that one for another year does, too, and that the
    month's goes before the year's."""
    of: Any
    of_month: Any
    same: Any
    leaves_open: Any
    any_period: bool = False


AMOUNT = Reading(_amount, lambda v: v * 12, lambda a, b: abs(a - b) < ROUNDED, lambda v: v != 0)
ANSWER = Reading(_yes_or_amount, lambda v: v, lambda a, b: a == b, lambda v: v)
STOCK = AMOUNT._replace(of_month=lambda v: v)  # what the unit has and not gets: a month's value isn't a part of the year's
AS_SENT = Reading(lambda v: v, lambda v: v, lambda a, b: True, lambda v: False)  # the month's own value, else the year's
AGE = Reading(_amount, lambda v: v, lambda a, b: a == b, lambda v: True, True)


def stated_for(periods: Any, asked: Asked, how: Reading) -> Any:
    """What a field says for the asked month: the month's own value, else the one for the year. None where it says
    nothing. A text where the request has it for other months only, or two different values: then nobody has said what it
    is (statedFor)."""
    values = periods if isinstance(periods, dict) else {}
    own, whole = how.of(values.get(asked.month)), how.of(values.get(asked.year))
    if own is not None and not (how.any_period and asked.yearly and whole is not None):
        return how.of_month(own) if whole is None or how.any_period or how.same(how.of_month(own), whole) else "two"
    if whole is not None:
        return whole
    others = [how.of(v) for k, v in values.items() if PERIOD.fullmatch(k) and (how.any_period or k.startswith(f"{asked.year}-"))]
    return "elsewhere" if any(v is not None and how.leaves_open(v) for v in others) else None


def _months_of(period: str) -> tuple[int, int]:
    """A period's first month and the one after its last, counted from the year 0."""
    first = int(period[:4]) * 12 + (int(period[5:7]) - 1 if len(period) > 4 else 0)
    return first, first + (1 if len(period) > 4 else 12)


def _age_in(periods: Any, asked: Asked, lowest: float, below: float) -> Any:
    """Whether somebody is from the one age on and under the other in the asked month. None without an age. An age for
    another period says it, too, where every age that it leaves for the month gives the same answer (ageIn)."""
    age = stated_for(periods, asked, AGE)
    if age != "elsewhere":
        return age if age is None or isinstance(age, str) else lowest <= age < below
    first, after = _months_of(asked.month)
    low, high = -math.inf, math.inf
    for period, value in periods.items():
        stated = _amount(value) if PERIOD.fullmatch(period) else None
        if stated is not None:
            start, end = _months_of(period)
            low, high = max(low, stated + (first - end) // 12), min(high, stated - (start - after) // 12)
    if low > high:
        return age
    if lowest <= low and high < below:
        return True
    return False if high < lowest or low >= below else age


Amount = tuple[float | None, list[dict[str, Any]]]  # by the year, None where nothing is stated; and what stays open


def _is_unreadable(periods: Any, asked: Asked, how: Reading) -> bool:
    """Whether the value that counts for the asked month, its own or else the year's, is none that the field takes
    (isUnreadable)."""
    values = periods if isinstance(periods, dict) else {}
    first = values.get(asked.month) if values.get(asked.month) is not None else values.get(asked.year)
    return first is not None and how.of(first) is None


def _open(field: str, why: str) -> dict[str, Any]:
    return {"field": field, "why": why}


def _together(amounts: list[Amount]) -> Amount:
    values = [value for value, _ in amounts if value is not None]
    return (sum(values) if values else None), [one for _, found in amounts for one in found]


def _amount_of(record: dict | None, name: str, asked: Asked, parts: dict[str, list[str]] | None = None, how: Reading = AMOUNT) -> Amount:
    """What a record says of a field: the field itself or, where it isn't stated, its parts. Where it states both, they
    have to add up, and each has to be readable (amountOf)."""
    record, below_names = record or {}, (parts or {}).get(name, [])
    own = stated_for(record.get(name), asked, how)
    below = [_amount_of(record, part, asked, parts) for part in below_names]
    value, found = _together(below)
    if (bad := next((f for f in (below_names if own is not None else [name] if value is not None else []) if _is_unreadable(record.get(f), asked, AMOUNT)), None)) is not None:
        return None, [_open(bad, "unreadable")]
    if own is None or (own == "elsewhere" and value is not None):
        return value, found
    if isinstance(own, str):
        return None, [_open(name, own)]
    if own < 0:
        return None, [_open(name, "below 0")]
    if wrong := [one for one in found if one["why"] != "elsewhere"]:
        return None, wrong
    rounded = ROUNDED * (len(below) + 1)
    if value is not None and value > own + rounded:
        return None, [_open(name, "less than its parts")]
    # One part alone is never said to be the whole: tips are a part of the wages.
    if len(below) > 1 and all(part is not None for part, _ in below) and value < own - rounded:
        return None, [_open(name, "more than its parts")]
    return own, []


def _sum_of(household: dict, source: dict[str, Any], asked: Asked) -> Amount:
    """A sum over its records. PolicyEngine has each field on one kind of record. So where the unit and a member both
    state one, a 0 included, nobody has said which counts (sumOf)."""
    if source.get("where"):
        return _sum_where(household, source, asked)
    amounts = [[_amount_of(record, name, asked, source.get("parts")) for name in source["sum"]] for record in _sum_records(household, source)]
    twice = []
    if source.get("scope") == "spm_unit+members":
        for i, name in enumerate(source["sum"]):
            unit, *members = [own[i][0] for own in amounts]
            if unit is not None and any(v is not None for v in members) and any(v for v in (unit, *members)):
                twice.append(name)
    value, found = _together([one for own in amounts for one in own])
    return value, found + [_open(name, "twice") for name in twice]


def _sum_where(household: dict, source: dict[str, Any], asked: Asked) -> Amount:
    """The amounts of the people for whom ``where`` says yes. Where that stays open, so does the sum. Whose an amount of
    the unit is, nobody has said (sumWhere)."""
    everybody, records, amounts = list((household.get("people") or {}).values()), _sum_records(household, source), []
    says = {id(r): _any_of([r], source["where"], asked) for r in records if any(r is person for person in everybody)}
    for record in records:
        each = [(name, _amount_of(record, name, asked, source.get("parts"))) for name in source["sum"]]
        stated, (yes, left) = [name for name, (value, found) in each if value or found], says.get(id(record), (None, None))
        if not stated or yes:
            amounts.append(_together([one for _, one in each]))
        elif left is not None:
            amounts.append((None, left))
        else:
            amounts.append((None, [_open(name, "of the unit") for name in stated] if any(y or o for y, o in says.values()) else []))
    return _together(amounts)


def _total_of(household: dict, name: str, asked: Asked) -> Amount:
    """A total of the unit, such as ``snap_earned_income`` (totalOf)."""
    return _amount_of(_first_record_with(household, UNIT_GROUPS, name), name, asked)


def monthly_amount(household: dict, source: Any, asked: Asked) -> Amount:
    """What a monthly input reads: a field, a sum, or the first of several that is stated for the asked month
    (monthlyAmount)."""
    if isinstance(source, str):
        return _total_of(household, source, asked)
    if "sum" in source:
        return _sum_of(household, source, asked)
    found = [monthly_amount(household, alternative, asked) for alternative in source["first"]]
    settled = next((one for one in found if one[0] is not None or any(o["why"] != "elsewhere" for o in one[1])), None)
    return settled or next((one for one in found if one[1]), (None, []))


def _is_monthly(spec: dict[str, Any]) -> bool:
    source = spec["from"]
    return spec.get("period") == "monthly-from-annual" and "map" not in spec and (isinstance(source, str) or "sum" in source or "first" in source)


def _amount_for(household: dict, spec: dict[str, Any], asked: Asked) -> Amount | None:
    """What an input reads as an amount for one month, and what it leaves open; None for any other input (amountFor)."""
    if spec.get("period") == "stock":
        return _amount_of(_first(household.get("spm_units")), spec["from"], asked, None, STOCK)
    return monthly_amount(household, spec["from"], asked) if _is_monthly(spec) else None


def _is_above_0(household: dict, spec: dict[str, Any], amount: Amount, asked: Asked) -> tuple[bool | None, list[dict[str, Any]]]:
    """Whether an amount is above 0, or what the caller states of it. Two different answers leave it open (isAbove0)."""
    (value, found), field = amount, spec.get("stated_as")
    yes = None if value is None or found else value > 0
    said = _said((_first(household.get("spm_units")) or {}).get(field), asked, ANSWER) if field else None
    if said is None or (isinstance(said, str) and said != "two" and yes is not None):
        return yes, found
    if isinstance(said, str):
        return None, [*found, _open(field, said)]
    if yes is not None and yes != said:
        return None, [*found, _open(field, "the amount that it states says otherwise")]
    return said, found


def _said(periods: Any, asked: Asked, how: Reading) -> Any:
    return "unreadable" if _is_unreadable(periods, asked, how) else stated_for(periods, asked, how)


def is_not_enough(person: dict, spec: dict[str, Any], asked: Asked | str) -> bool:
    """Whether somebody states something that isn't enough for a yes, and nobody has answered what would settle it with yes
    or no. An amount of $0 is no such answer (isNotEnough)."""
    asked, source = _month(asked), spec["from"]
    more = source.get("not_enough") if isinstance(source, dict) else None
    answer = ANSWER._replace(of=lambda v: None if (yes := _yes_or_amount(v)) is None else (yes, _only_amount(v) is not None),
                             same=lambda a, b: a[0] == b[0], leaves_open=lambda v: v[0])
    return more is not None and not _any_of([person], source, asked)[0] and _any_of([person], {"any": more["any"]}, asked)[0] is True \
        and all(said is None or isinstance(said, str) or said[1] for said in (_said(person.get(name), asked, answer) for name in more["asks"]))


def _any_of(records: list[dict | None], source: dict[str, Any], asked: Asked) -> tuple[bool | None, list[dict[str, Any]]]:
    """What the fields of an ``any`` say for the asked month. A yes settles it; without one, a field that isn't stated for
    it, or that has a value which can't be read, leaves it open (anyOf)."""
    answers, found = [], []
    for record in records:
        for name in source["any"]:
            stated, field = _said((record or {}).get(name), asked, ANSWER._replace(of=_amount_or_no) if name in source.get("amounts", []) else ANSWER), name
            bounds = (source.get("ages") or {}).get(name)
            if stated is None and bounds:
                ages, field = (record or {}).get("age"), "age"
                stated = "unreadable" if _is_unreadable(ages, asked, AGE) else _age_in(ages, asked, bounds.get("from", 0), bounds.get("below", math.inf))
            if isinstance(stated, str):
                found.append(_open(field, stated))
            elif stated is not None:
                answers.append((field, stated))
    yes, agree = any(said for _, said in answers) if answers else None, source.get("agree")
    if yes:
        found = [one for one in found if agree and one["why"] == "two"]
    return yes, found + ([one for names in agree for one in _agreed(answers, names)[1]] if isinstance(agree, list) else [])


def _agreed(answers: list[tuple[str, bool]], names: list[Any]) -> tuple[tuple[str, bool] | None, list[dict[str, Any]]]:
    """What the fields of one cost say together, and which of them says something else than another. A list in the list is
    a part of the cost (agreed)."""
    own = [(name, any(said)) for name in names if isinstance(name, str) and (said := [yes for field, yes in answers if field == name])]
    parts = [_agreed(answers, part) for part in names if not isinstance(part, str)]
    yes, no = next((one for one in own if one[1]), None), next((one for one in own if not one[1]), None)
    part = next((said for said, _ in parts if said and said[1]), None)
    none = parts[0][0] if parts and all(said and not said[1] for said, _ in parts) else None
    found = [one for _, more in parts for one in more]
    against = (no, yes or part) if no and (yes or part) else (none, yes) if yes and none else None
    if against:
        found.append(_open(against[0][0], f"`{against[1][0]}` says otherwise about the same cost"))
    return yes or no or part or none, found


def _place_of(household: dict, spec: dict[str, Any], asked: Asked) -> bool | None:
    """Where the unit lives, by the map. None where that stays open: nobody says it, the map doesn't have it, or two
    households differ (placeOf)."""
    source, said = spec["from"], []

    def at(periods: Any) -> Any:
        values = periods if isinstance(periods, dict) else {}
        return values.get(asked.month) if values.get(asked.month) is not None else values.get(asked.year)

    for home in _homes_of(household):
        value = next((v for name in source["place"] if (v := at(home.get(name))) is not None), None)
        if value is not None:
            said.append(None if isinstance(value, bool) or not isinstance(value, (str, int, float)) else spec["map"].get(_js_string(value).upper()))
        else:
            flag = at(home.get(source["flag"])) if "flag" in source else None
            said.append(_yes_or_amount(flag) if _only_amount(flag) is None else None)
    return said[0] if said and all(value is said[0] for value in said) else None


def _unit_input(household: dict, inputs: dict[str, dict[str, Any]], spec: dict[str, Any], asked: Asked) -> Any:
    """What an input of the unit is, where the map hands it on at all: ``with`` (unitInput)."""
    if "with" in spec and not any(derive_unit_input(household, inputs[name], asked) is True for name in spec["with"]):
        return None
    return derive_unit_input(household, spec, asked)


def is_remarked(household: dict, remark: dict[str, Any], months: list[Asked]) -> bool:
    """Whether a remark holds for one of the asked months (isRemarked)."""
    return any(_any_of(_any_records(household, remark), remark, asked)[0] is True for asked in months)


def _of_nobody(household: dict, source: dict[str, Any], asked: Asked) -> list[dict[str, Any]]:
    """What the people's own fields say where the SPM unit doesn't name its members. Nobody knows whether a yes of
    theirs counts, so it leaves the answer open (ofNobody)."""
    if source.get("scope") != "spm_unit+members" or _members_of(household, "spm_units"):
        return []
    found = []
    for person in _in_order(household.get("people")).values():
        for name in source["any"]:
            yes, left = _any_of([person], {**source, "any": [name]}, asked)
            own = stated_for(person.get(name), asked, ANSWER) is not None
            found += [_open(name if own else "age", "its SPM unit doesn't name its `members`")] if yes else left
    return found


def _sends_all(household: dict, names: list[str] | None, asked: Asked) -> bool:
    """Whether the request sends all of these totals for the asked month (sendsAll)."""
    return names is not None and all(_total_of(household, name, asked)[0] is not None for name in names)


def _is_undated(periods: Any) -> bool:
    """Whether a field has an amount under a period that can't be read, or under none: it may be the asked month's
    (isUndated)."""
    values = periods if isinstance(periods, dict) else {"": periods}
    return any(not PERIOD.fullmatch(k) and _amount(v) not in (None, 0) for k, v in values.items())


AGE_WITHOUT_ONE = 40  # PolicyEngine's age of a person whose age the request doesn't have


def _plain_boolean(value: Any) -> bool | None:
    """What a value plainly says as true or false (plainBoolean)."""
    if isinstance(value, (bool, int, float)):
        return value != 0
    if not isinstance(value, str):
        return None
    number = _amount(value)
    return number != 0 if number is not None else BOOLEAN_WORDS.get(value.strip(BLANKS).lower())


def _unclear_fields(household: dict, doc: dict[str, Any], fact: dict[str, Any], asked: Asked) -> list[dict[str, Any]]:
    """What the request states and nothing can be calculated with (unclearFields)."""
    inputs = doc.get("inputs") or {}
    incomes = [s for name in fact.get("unless_income", []) for s in (inputs[name]["from"], *inputs[name].get("unless_sent", []))]
    if _sends_all(household, fact.get("unless_sent"), asked) or any((monthly_amount(household, s, asked)[0] or 0) > 0 for s in incomes):
        return []
    when, lowest, below = fact.get("when", True), fact.get("from", 0), fact.get("under", math.inf)

    def marks(value: Any) -> bool | None:
        if isinstance(when, dict):
            return None if value is None else not same(value, when["not"])
        plain = _plain_boolean(value)
        return None if plain is None else not plain

    def says(periods: Any) -> Any:
        amount = stated_for(periods, asked, AMOUNT)
        return amount if amount is not None else stated_for(periods, asked, ANSWER)

    def is_stated(periods: Any) -> bool:
        if "above" in fact:
            stock = stated_for(periods, asked, AGE)
            return isinstance(stock, str) or (stock or 0) > fact["above"]
        if when is True and _is_undated(periods):
            return True
        stated = says(periods) if when is True else stated_for(periods, asked, ANSWER._replace(of=marks))
        return stated is not None and stated is not False and (isinstance(stated, (str, bool)) or stated != 0)

    def is_inside(record: dict | None, name: str, whole: Any) -> bool:
        part, all_of_it = stated_for((record or {}).get(name), asked, AMOUNT), stated_for(whole, asked, AMOUNT)
        return isinstance(part, (int, float)) and isinstance(all_of_it, (int, float)) and all_of_it >= part - ROUNDED

    unit, members, found = _first(household.get("spm_units")), _spm_unit_members(household), []
    if "with_others" in fact and len(_members_of(household, "spm_units") or members) < 2:
        return []
    for record in _sum_records(household, fact):
        # What stands on the unit can be any member's, and a member's amount can stand on the unit.
        own = any(record is person for person in members)
        near = [record, unit] if own else [record, unit, *members]
        if any(says((one or {}).get(name)) is not None for one in near for name in fact.get("unless_stated", [])):
            continue
        stated = [name for name in fact["any"] if is_stated((record or {}).get(name))
                  and not any(is_inside(record, name, (one or {}).get(whole)) for one in near for whole in fact.get("inside", []))]
        for person in ([record] if own else members or [record]) if stated else []:
            person = person or {}
            if "from" in fact or "under" in fact:
                inside = _age_in(person.get("age"), asked, lowest, below)
                if isinstance(inside, str):
                    found.append(_open("age", inside))
                    continue
                if not (lowest <= AGE_WITHOUT_ONE < below if inside is None else inside):
                    continue
            if any(stated_for(person.get(name), asked, ANSWER) is value for name, value in fact.get("unless", {}).items()):
                continue
            if "beside" in fact:
                besides = {"any": fact["beside"], "ages": fact.get("ages")}
                (alone, left), (of_unit, more) = _any_of([person], besides, asked), _any_of([unit], besides, asked)
                if not alone and not of_unit:
                    found += [*left, *more]
                    continue
                if own and not alone:
                    found += [_open(name, "of the unit") for name in fact["beside"] if _any_of([unit], {**besides, "any": [name]}, asked)[0]]
                    continue
            found += [_open(name, "of the unit" if not own and "under" in fact else fact["reason"]) for name in stated]
    return found


def _known(doc: dict[str, Any]) -> set[str]:
    """The fields that a map reads or that somebody has looked at, but its totals of the unit."""
    return {*(doc.get("variables") or {}), *(name for spec in (doc.get("inputs") or {}).values() for name in (*reads(spec), *fields(spec))),
            *(name for fact in doc.get("unclear") or [] for name in (*fact["any"], *fact.get("beside", []))),
            *(name for group in (doc.get("reviewed") or {}).values() for name in group["names"])}


def _unknown_fields(household: dict, doc: dict[str, Any], asked: Asked) -> list[dict[str, Any]]:
    """The amounts that the request states and that nobody has looked at (unknownFields)."""
    if not doc.get("reviewed"):
        return []
    known, unit = _known(doc), _first(household.get("spm_units"))
    return [_open(name, "unknown") for record in _sum_records(household, {"scope": "spm_unit+members"}) for name, periods in (record or {}).items()
            if name not in known and not (record is unit and name in (doc.get("overrides") or {}))
            and (_is_undated(periods) or stated_for(periods, asked, AMOUNT) not in (None, 0))]


def _varying_fields(household: dict, doc: dict[str, Any], months: list[Asked]) -> list[dict[str, Any]]:
    """The fields that make an input another one in one of the asked months. One request is one calculation
    (varyingFields)."""
    def differs(read) -> bool:
        return any(not same(read(asked), read(months[0])) for asked in months)

    members = _spm_unit_members(household)
    records = [*members, *_homes_of(household), *(record for group in UNIT_GROUPS for record in list(_in_order(household.get(group)).values())[:1])]
    found = []
    for spec in (doc.get("inputs") or {}).values():
        totals = spec.get("unless_sent")
        if differs(lambda asked: _sends_all(household, totals, asked) or [_unit_input(household, doc["inputs"], spec, asked), *(derive_person_input(p, spec, asked) for p in members)]):
            how = [*_read_by(spec), *((name, AMOUNT) for name in totals or [])]
            found += [_open(name, "varies") for name, read in how if any(
                differs(lambda asked: stated_for(record.get(name), asked, read) if read else plain_value(record.get(name), asked)) for record in records)]
    return found + [_open(name, "varies") for name, override in (doc.get("overrides") or {}).items()
                    if override.get("period") == "monthly-from-annual" and differs(lambda asked: _total_of(household, name, asked)[0])]


def open_fields(household: dict, doc: dict[str, Any], months: list[Asked] | str) -> list[dict[str, Any]]:
    """The fields that leave open what a binding's variables are, and why: every asked month by itself, and the months
    against each other (openFields; axiom-api also works out which results each one is about)."""
    months, found = asked_for(months, doc=doc) if isinstance(months, str) else months, []
    for asked in months:
        for spec in (doc.get("inputs") or {}).values():
            if _sends_all(household, spec.get("unless_sent"), asked):
                continue
            if (amount := _amount_for(household, spec, asked)) is not None:
                found += _is_above_0(household, spec, amount, asked)[1] if spec.get("above_0") else amount[1]
            elif isinstance(spec["from"], dict) and "any" in spec["from"]:
                found += _any_of(_any_records(household, spec["from"]), spec["from"], asked)[1]
                found += _of_nobody(household, spec["from"], asked)
        for name, override in (doc.get("overrides") or {}).items():
            if override.get("period") == "monthly-from-annual":
                found += _total_of(household, name, asked)[1]
        for fact in doc.get("unclear") or []:
            found += _unclear_fields(household, doc, fact, asked)
        found += _unknown_fields(household, doc, asked)
    units = list(_in_order(household.get("spm_units")).values())
    if doc.get("reviewed") and len(units) > 1 and not isinstance(units[0].get("members"), list):
        found.append(_open("members", "no members"))
    # That a field differs is said only where it's clear in each of the months.
    if len(months) > 1:
        found += [one for one in _varying_fields(household, doc, months) if all(one["field"] != other["field"] for other in found)]
    return [one for i, one in enumerate(found) if one not in found[:i]]


def point_value(periods: Any, year: str) -> Any:
    if not isinstance(periods, dict):
        return None
    if periods.get(year) is not None:
        return periods[year]
    return _first(periods)


def plain_value(periods: Any, asked: Asked) -> Any:
    """A value that isn't added up, such as an age: the asked month's own where it has one, else point_value's
    (plainValue)."""
    own = periods.get(asked.month) if isinstance(periods, dict) and not asked.yearly else None
    return own if own is not None else point_value(periods, asked.year)


def _read_by(spec: dict[str, Any]) -> list[tuple[str, Reading | None]]:
    """Every field that an input reads, and how; None for a value that is taken as it stands (readBy)."""
    source = spec["from"]
    if "stated_as" in spec:
        return [*_read_by({k: v for k, v in spec.items() if k != "stated_as"}), (spec["stated_as"], ANSWER)]
    if isinstance(source, str):
        return [(source, STOCK if spec.get("period") == "stock" else AMOUNT if _is_monthly(spec) else None)]
    if "place" in source:
        return [(name, AS_SENT) for name in (*source["place"], *([source["flag"]] if "flag" in source else []))]
    if "any" in source:
        return [*((name, ANSWER) for name in source["any"]), *([("age", None)] if source.get("ages") else [])]
    if "first" in source:
        return [pair for one in source["first"] for pair in _read_by({"from": one, "period": "monthly-from-annual"})]
    if "sum" not in source:
        return []
    own = [(name, AMOUNT) for name in (*source["sum"], *(name for names in (source.get("parts") or {}).values() for name in names))]
    return [*own, *(_read_by({"from": source["where"]}) if source.get("where") else [])]


def _round2(value: float) -> float:
    return _js_round(value * 100) / 100


def apply_period(annual: float, spec: dict[str, Any]) -> float:
    value = annual / 12 if spec.get("period", "annual") == "monthly-from-annual" else annual
    return _round2(value) if spec.get("round") == "cents" else value


def _has_value_for(periods: Any, year: str) -> bool:
    """A value for the year or one of its months; sent as null means "compute", so it is not a value."""
    if not isinstance(periods, dict):
        return False
    return any((k == year or k.startswith(f"{year}-")) and v is not None for k, v in periods.items())


def _first_record_with(household: dict, groups: tuple[str, ...], field: str) -> dict | None:
    fallback = None
    for group in groups:
        record = _first(household.get(group))
        if not record:
            continue
        if field in record:
            return record
        fallback = fallback or record
    return fallback


def map_value(value: Any, spec: dict[str, Any]) -> Any:
    if "map" not in spec:
        return value
    if value is None:
        return spec.get("map_default")
    key = _js_string(value)
    if key in spec["map"]:
        return spec["map"][key]
    return spec.get("map_default")


def _js_string(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _members_of(household: dict, group: str) -> list[str] | None:
    """Whom the first unit of a group names as its members, each once: for its size and for what its members have. None
    where it has no list (membersOf)."""
    unit = _first(household.get(group))
    members = unit.get("members") if isinstance(unit, dict) else None
    return list(dict.fromkeys(m for m in members if isinstance(m, str))) if isinstance(members, list) else None


def _unit_members(household: dict, group: str) -> list[dict]:
    """What the request has of those members (all people where there is no list)."""
    people, members = _in_order(household.get("people")), _members_of(household, group)
    return list(people.values()) if members is None else [people[m] for m in members if m in people]


def _tax_unit_members(household: dict) -> list[dict]:
    return _unit_members(household, "tax_units")


def _spm_unit_members(household: dict) -> list[dict]:
    return _unit_members(household, "spm_units")


def _homes_of(household: dict) -> list[dict]:
    """The households that somebody of the calculated SPM unit lives in: the only one of the request where it or the unit
    has no list of members (homesOf)."""
    homes, members = list(_in_order(household.get("households")).values()), _members_of(household, "spm_units")
    return [home for home in homes if (any(m in members for m in home["members"] if isinstance(m, str))
                                       if members is not None and isinstance(home.get("members"), list) else len(homes) == 1)]


def _sum_records(household: dict, source: dict[str, Any]) -> list[dict | None]:
    """The records a sum reads (sumRecords): people, a unit's members, one unit record, or the first SPM
    unit's record and its members, where PolicyEngine's ``adds`` finds components on either entity."""
    scope = source.get("scope", "people")
    if scope == "people":
        return list(_in_order(household.get("people")).values())
    if scope == "tax_unit.members":
        return _tax_unit_members(household)
    if scope == "spm_unit+members":
        return [_first(household.get("spm_units")), *_spm_unit_members(household)]
    if scope == "household":
        return [next(iter(_homes_of(household)), None)]
    return [_first(household.get("spm_units" if scope == "spm_unit" else "tax_units"))]


def _any_records(household: dict, source: dict[str, Any]) -> list[dict | None]:
    """The records an ``any`` reads. Of a unit that doesn't say who its members are it reads the unit alone:
    somebody else's yes isn't this unit's (anyRecords)."""
    group = {"spm_unit+members": "spm_units", "tax_unit.members": "tax_units"}.get(source.get("scope", "people"))
    unit = _first(household.get(group)) if group else None
    if unit is not None and not isinstance(unit.get("members"), list):
        return [unit] if group == "spm_units" else []
    return _sum_records(household, source)


def _alternative_sent(household: dict, alternative: Any, year: str) -> bool:
    """A value for the year (alternativeSent): on the record a field is read from, or on any record of a
    sum's scope. A value for another year does not count; PolicyEngine computes the year's intermediate."""
    if isinstance(alternative, str):
        record = _first_record_with(household, UNIT_GROUPS, alternative)
        return _has_value_for((record or {}).get(alternative), year)
    return any(_has_value_for((record or {}).get(name), year)
               for record in _sum_records(household, alternative) for name in alternative["sum"])


def _truthy(periods: Any, year: str) -> bool:
    return point_value(periods, year) is True


def _head_and_spouse(household: dict, year: str) -> list[dict]:
    members = _tax_unit_members(household)
    flagged = [p for p in members if _truthy(p.get("is_tax_unit_head"), year) or _truthy(p.get("is_tax_unit_spouse"), year)]
    if flagged:
        return flagged
    adults = [p for p in members if (a := _number(point_value(p.get("age"), year))) is None or a >= 18]
    return adults[:2]


def builtin_value(household: dict, builtin: str, year: str) -> Any:
    if builtin == "pe_filing_status":
        unit = _first(household.get("tax_units"))
        explicit = point_value(unit.get("filing_status"), year) if unit else None
        if isinstance(explicit, str) and explicit:
            return explicit.upper()
        members = _tax_unit_members(household)
        hs = _head_and_spouse(household, year)
        spouse_flagged = any(_truthy(p.get("is_tax_unit_spouse"), year) for p in members)
        married = spouse_flagged or (len(hs) == 2 and any(
            isinstance(mu.get("members"), list) and len(mu["members"]) == 2
            for mu in (household.get("marital_units") or {}).values()))
        if married:
            return "JOINT"
        dependents = [p for p in members if not any(p is h for h in hs) and (
            _truthy(p.get("is_tax_unit_dependent"), year)
            or (_number(point_value(p.get("age"), year)) if _number(point_value(p.get("age"), year)) is not None else 99) < 19)]
        return "HEAD_OF_HOUSEHOLD" if dependents else "SINGLE"
    if builtin == "aged_or_blind_count":
        count = 0
        for p in _head_and_spouse(household, year):
            age = _number(point_value(p.get("age"), year))
            if age is not None and age >= 65:
                count += 1
            if _truthy(p.get("is_blind"), year):
                count += 1
        return count
    return None


def derive_unit_input(household: dict, spec: dict[str, Any], asked: Asked | str) -> Any:
    """One input of the unit for a month, or for a year's January."""
    asked, source, household = _month(asked), spec["from"], short_household(household)
    year = asked.year
    if (amount := _amount_for(household, spec, asked)) is not None:
        # What the request leaves open is left unset, for the results that don't need it.
        if spec.get("above_0"):
            return _is_above_0(household, spec, amount, asked)[0]
        return None if amount[1] else apply_period(amount[0] or 0, spec)
    people = list(_in_order(household.get("people")).values())
    if isinstance(source, dict) and "first" in source:
        alternatives = source["first"]
        chosen = next((a for a in alternatives if _alternative_sent(household, a, year)), None)
        if chosen is None:
            if not alternatives:
                return None
            chosen = alternatives[-1]
        return derive_unit_input(household, {**spec, "from": chosen}, asked)
    if isinstance(source, str):
        record = _first_record_with(household, UNIT_GROUPS, source)
        periods = record.get(source) if record else None
        if "map" in spec:
            return map_value(plain_value(periods, asked), spec)
        return plain_value(periods, asked) if spec.get("period") is None else apply_period(annual_value(periods, year), spec)
    if "any" in source:
        return _any_of(_any_records(household, source), source, asked)[0]
    if "place" in source:
        return _place_of(household, spec, asked)
    if "builtin" in source:
        value = builtin_value(household, source["builtin"], year)
        return map_value(value, spec) if "map" in spec else value
    if "count" in source:
        if source["count"] == "people":
            return max(1, len(people))
        # A member of whom the request has nothing else is counted, too.
        return len(_members_of(household, "spm_units" if source["count"] == "spm_unit.members" else "tax_units") or []) or len(people) or 1
    annual = 0
    for record in _sum_records(household, source):
        for name in source["sum"]:
            annual += annual_value((record or {}).get(name), year)
    return apply_period(annual, spec)


def _month(asked: Asked | str) -> Asked:
    return asked_for(asked)[0] if isinstance(asked, str) else asked


def derive_person_input(person: dict, spec: dict[str, Any], asked: Asked | str) -> Any:
    asked, source, person = _month(asked), spec["from"], short_texts(person)
    if isinstance(source, dict) and "any" in source:
        return _any_of([person], source, asked)[0]
    if not isinstance(source, str):
        return None
    if spec.get("period") == "stock" or _is_monthly(spec):
        return apply_period(_amount_of(person, source, asked, None, STOCK if spec["period"] == "stock" else AMOUNT)[0] or 0, spec)
    periods = person.get(source)
    plain = plain_value(periods, asked)
    if "map" in spec:
        return map_value(plain, spec)
    # An age is no amount of a year, also where the map says `annual`.
    if spec.get("period") is None or (spec["period"] == "annual" and (_number(plain) is None or source in PERSON_ONLY_SOURCES)):
        return plain
    return apply_period(annual_value(periods, asked.year), spec)


def extract_facts(household: dict, inputs: dict[str, dict[str, Any]], asked: Asked | str) -> dict[str, Any]:
    household = short_household(household)
    facts = {}
    for name, spec in inputs.items():
        if isinstance(spec["from"], str) and spec["from"] in PERSON_ONLY_SOURCES:
            continue
        value = _unit_input(household, inputs, spec, _month(asked))
        if value is not None:
            facts[name] = value
    return facts


# ------------------------------------------------------------------ conformance

def conformance_cases(path: Path = CONFORMANCE) -> list[dict[str, Any]]:
    return json.loads(path.read_text())["cases"]


def run_case(case: dict[str, Any]) -> Any:
    if case["kind"] == "map":
        return uncounted_any(case, case.get("entities"))
    months = asked_for(case["year"], case.get("asked"))
    try:
        # The address puts every period into its short text before anything reads it.
        case = {**case, **({"household": short_household(case["household"])} if "household" in case else {"person": short_texts(case["person"])})}
        if case["kind"] == "open":
            return open_fields(case["household"], case, months)
        if case["kind"] == "unit":
            return extract_facts(case["household"], case["inputs"], months[0])
        if case["kind"] == "remark":
            return [is_remarked(case["household"], remark, months) for remark in case["remarks"]]
        if case["kind"] == "not enough":
            return {name: is_not_enough(case["person"], spec, months[0]) for name, spec in case["inputs"].items()}
        return {name: derive_person_input(case["person"], spec, months[0]) for name, spec in case["inputs"].items()}
    except ValueError as refusal:
        return str(refusal)


def slug(program: str) -> str:
    """axiom-api's serving-map file name for a program id: ``us/snap`` -> ``us-snap.json``."""
    return re.sub(r"[/]", "-", program) + ".json"


def same(a: Any, b: Any) -> bool:
    """Equal as JSON values in JavaScript: one number type (1 == 1.0), but a boolean is never a number."""
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool) and a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(same(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(same(x, y) for x, y in zip(a, b))
    return a == b


# ------------------------------------------------------------------ validation

SCOPE_ENTITIES = {"people": {"person"}, "tax_unit.members": {"person"}, "spm_unit": {"spm_unit"},
                  "tax_unit": {"tax_unit"}, "household": {"household"}, "spm_unit+members": {"spm_unit", "person"}}


def checks(m, bs, *, system=None, corpus=None) -> list[tuple[str, str, str, str]]:
    """(level, code, where, message) for one facts binding set."""
    out = []
    doc = bs.doc
    base = f"{bs.program}.facts"
    program = m.programs.get(bs.program)
    if program is None:
        out.append(("error", "unknown-program", base, "not in programs.yaml"))
    if str(bs.path) != f"{bs.program}.facts.yaml":
        out.append(("error", "binding-path", base, f"file {bs.path} should be {bs.program}.facts.yaml"))
    for consumer in doc.get("consumers") or []:
        if program is not None and consumer not in program.get("consumers", {}):
            out.append(("error", "unknown-consumer", base, f"{consumer} has no name for this program in programs.yaml"))
    inputs = doc.get("inputs") or {}
    for slot, spec in inputs.items():
        for e in grammar_errors(spec, f"{base} inputs {slot}"):
            out.append(("error", "spec-grammar", f"{base} inputs", e))
    for i, fact in enumerate(doc.get("unclear") or []):
        for e in unclear_errors(fact, f"{base} unclear[{i}]"):
            out.append(("error", "spec-grammar", f"{base} unclear", e))
    for slot, spec in inputs.items():
        for name in spec.get("with") or [] if isinstance(spec, dict) else []:
            if name not in inputs:
                out.append(("error", "unknown-input", f"{base} inputs {slot}", f"`with` names {name}, which isn't an input here"))
        if isinstance(spec, dict) and spec.get("stated_as", slot) != slot:
            out.append(("error", "spec-grammar", f"{base} inputs {slot}", "`stated_as` is the input's own name"))
    for i, remark in enumerate(doc.get("remarks") or []):
        if not isinstance(remark, dict) or set(remark) - {"scope"} != {"jurisdiction", "any", "about", "says"} or not _is_any({"any": remark["any"]}) \
                or not _names(remark["about"]) or not isinstance(remark["says"], str) or remark.get("scope", "people") not in SCOPES:
            out.append(("error", "spec-grammar", f"{base} remarks[{i}]", "a remark has a `jurisdiction`, fields in `any`, inputs in `about` and a text in `says`"))
        elif unread := sorted(set(remark["any"]) - {name for slot, spec in inputs.items() if not grammar_errors(spec, slot) for name in fields(spec)}):
            out.append(("error", "unknown-field", f"{base} remarks[{i}]", f"`any` names {unread}, which no input here reads"))
        elif strange := sorted(set(remark["about"]) - set(inputs)):
            out.append(("error", "unknown-input", f"{base} remarks[{i}]", f"`about` names {strange}, which isn't an input here"))
    totals = {name for part in (*inputs.values(), *(doc.get("unclear") or [])) if _names(part.get("unless_sent")) for name in part["unless_sent"]}
    for total in sorted(totals - set(doc.get("overrides") or {}) - {name for slot, spec in inputs.items() if not grammar_errors(spec, slot) for name in fields(spec)}):
        out.append(("error", "unknown-total", base, f"`unless_sent` names {total}, which nothing here reads"))
    if (slot := uncounted_any(doc)) is not None:
        out.append(("error", "uncounted-any", f"{base} inputs",
                    f"{slot} reads `any`: a personal source with `any` needs people whom `household_size` counts from the unit's members"))
    for i, fact in enumerate(doc.get("unclear") or []):
        for name in fact.get("unless_income") or []:
            if name not in inputs or not _is_monthly(inputs[name]):
                out.append(("error", "unknown-input", f"{base} unclear[{i}]", f"`unless_income` names {name}, which is no monthly input here"))
    reviewed = doc.get("reviewed") or {}
    checked = [name for group in reviewed.values() for name in group["names"]]
    elsewhere = _known({**doc, "reviewed": {}}) if not out else set()
    for name in sorted({name for name in checked if checked.count(name) > 1 or name in elsewhere}):
        out.append(("error", "field-listed-twice", f"{base} reviewed", f"{name} is read, unclear or reviewed already"))
    for slot, p in (doc.get("presumptions") or {}).items():
        if p.get("presumption") not in m.presumptions:
            out.append(("error", "unknown-presumption", f"{base} presumptions", f"{slot}: presumption {p.get('presumption')!r} is not defined"))
        if slot in inputs:
            out.append(("error", "slot-bound-twice", f"{base} presumptions", f"{slot} is both an input and presumed"))
        if p.get("with", "") and p["with"] not in inputs:
            out.append(("error", "unknown-input", f"{base} presumptions", f"{slot} goes with {p['with']}, which isn't an input here"))
    if system is not None:
        variables = system.variables
        for slot, spec in inputs.items():
            if grammar_errors(spec, slot):
                continue
            for name, scope in field_scopes(spec["from"]):
                v = variables.get(name)
                at = f"{base} inputs {slot}"
                if v is None:
                    # A fact that PolicyEngine has no field for: the caller states it under the input's own name.
                    if spec["from"] != {"any": [slot], "scope": "spm_unit"}:
                        out.append(("error", "unknown-pe-variable", at, f"no PolicyEngine variable {name}"))
                    continue
                if scope and v.entity.key not in SCOPE_ENTITIES[scope]:
                    out.append(("error", "pe-entity", at, f"sums {name} over {scope}, but it is on {v.entity.key}"))
        for name, entry in (doc.get("variables") or {}).items():
            v = variables.get(name)
            if v is None:
                out.append(("error", "unknown-pe-variable", f"{base} variables", f"no PolicyEngine variable {name}"))
            elif entry.get("entity") and entry["entity"] != v.entity.key:
                out.append(("error", "pe-entity", f"{base} variables {name}", f"declared {entry['entity']}, PolicyEngine has {v.entity.key}"))
        for i, fact in enumerate(doc.get("unclear") or []):
            if unclear_errors(fact, ""):
                continue
            scope, at = fact.get("scope", "people"), f"{base} unclear[{i}]"
            for name in (*fact["any"], *(name for key in ("beside", "unless", "unless_stated", "inside", "about") for name in fact.get(key, []))):
                if "former" in fact and name in fact["any"]:
                    if name in variables:
                        out.append(("error", "pe-variable-not-former", at, f"PolicyEngine still has {name}"))
                elif name not in variables:
                    out.append(("error", "unknown-pe-variable", at, f"no PolicyEngine variable {name}"))
                elif name in fact["any"] and variables[name].entity.key not in SCOPE_ENTITIES[scope]:
                    out.append(("error", "pe-entity", at, f"reads {name} of {scope}, but it is on {variables[name].entity.key}"))
        for name in doc.get("overrides") or {}:
            if name not in variables:
                out.append(("error", "unknown-pe-variable", f"{base} overrides", f"no PolicyEngine variable {name}"))
    if corpus is not None:
        from .corpus import Corpus

        at = Corpus(corpus, m.pins.get("rulespec_us"))
        for target in doc.get("targets") or []:
            if target.get("kind") == "root" and at.module(target["root"]) is None:
                out.append(("error", "unknown-target-root", f"{base} targets",
                            f"{target['root']} is not a module at {at.commit[:9] if at.commit else corpus}"))
    return out
