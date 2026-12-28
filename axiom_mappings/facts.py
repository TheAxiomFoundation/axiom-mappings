"""The ``facts`` profile: axiom-api's serving-map grammar, and a reference interpreter for it.

A facts binding reads a PolicyEngine-shaped request (``people``, ``spm_units``, ``tax_units`` ... with
period-keyed values), never a simulation. Each input slot names where its value comes from:

    from: <field>                        a field of the first unit record carrying it (spm_units,
                                         households, tax_units, families, marital_units), or of each person
    from: {sum: [fields], scope: S}      summed over people / tax_unit.members, or one unit record, or
                                         the first SPM unit's record and its members (spm_unit+members)
          parts: {field: [fields]}       what adds up to a field, and to its parts in turn. They count where a
                                         record doesn't state the field, and never beside it
          where: {any, ages}             only the amounts of people for whom one of these fields says yes
    from: {first: [field | sum, ...]}    the first alternative the household sends a value for the year
                                         for (sent as null, or only for another year, does not count);
                                         when it sends none, the last alternative
    from: {any: [fields], scope: S}      whether one of the fields says yes: true, or an amount above 0. False
                                         where one is answered for the year and none says yes; without an
                                         answer the input is not set. Of each person for a person's input
          ages: {field: {from, below}}   a field that PolicyEngine works out from the age: where a person has no
                                         answer of it, it's a yes from one age on and below another
          not_enough: {any, asks, says}  what the answer says where these fields say yes for a person and the
                                         source doesn't, and nothing that it asks for is stated (axiom-api's part)
    from: {count: people | spm_unit.members | tax_unit.members}
    from: {builtin: pe_filing_status | aged_or_blind_count}
    period: annual | monthly-from-annual | monthly     round: cents     map: {value: code}, map_default
    unless_sent: [totals]                these totals take the input's place where all of them are sent

**One month.** An input with ``monthly-from-annual``, a yes and an age are read for the months that are asked for: a
month's own value, else the one for the year (of an amount, a twelfth). A question for the year is one for January.

**What stays open.** A field can be stated for other months only, say one thing for the month and another for the year,
be below 0 or less than its parts, or stand on the unit and on a member. Then nobody has said what it is, and none of
the binding's variables has a value. The same goes for what ``unclear`` lists:

    unclear: [{any: [fields], scope: S, under: age, beside: [fields], ages, unless_sent, reason}]
                                         one of the fields, other than 0 and no, of somebody under an age, beside a
                                         yes of another field, and where not all of the totals are sent

``open_fields`` finds both, and names the fields.

The interpreter below is a line-by-line port of axiom-api's ``src/household-compat.ts`` (``statedFor``,
``amountOf``, ``sumOf``, ``monthlyAmount``, ``anyOf``, ``unclearFields``, ``openFields``, ``annualValue``,
``pointValue``, ``hasValueFor``, ``sumRecords``, ``alternativeSent``, ``deriveUnitInput``,
``derivePersonInput``, ``mapValue``, ``builtinValue``, ``extractFacts``). ``conformance/facts.json`` holds cases whose expected values come from running the
TypeScript; the Python must reproduce them, and axiom-api runs the same file, so the two stay one
semantics.
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any

from . import ROOT

UNIT_GROUPS = ("spm_units", "households", "tax_units", "families", "marital_units")
PERSON_ONLY_SOURCES = {"age", "is_disabled", "is_blind", "is_pregnant"}
PERIODS = ("annual", "monthly-from-annual", "monthly")
ROUNDS = ("none", "cents", "whole-dollar")
SCOPES = ("people", "tax_unit.members", "spm_unit", "tax_unit", "household", "spm_unit+members")
COUNTS = ("people", "spm_unit.members", "tax_unit.members")
BUILTINS = ("pe_filing_status", "aged_or_blind_count")
CONFORMANCE = ROOT / "conformance" / "facts.json"


# ------------------------------------------------------------------ grammar

def _names(value: Any) -> bool:
    return isinstance(value, list) and bool(value) and all(isinstance(name, str) for name in value)


def _is_sum(src: Any) -> bool:
    return isinstance(src, dict) and set(src) <= {"sum", "scope", "parts", "where"} and _names(src.get("sum"))


def _is_any(src: Any) -> bool:
    return isinstance(src, dict) and set(src) <= {"any", "scope", "ages", "not_enough"} and _names(src.get("any"))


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
        if not _is_any(src["where"]) or set(src["where"]) - {"any", "ages"}:
            out.append(f"{where}: `where` has `any`, and can have `ages`")
        else:
            out += _source_errors(src["where"], f"{where} where")
    if "not_enough" in src:
        more = src["not_enough"]
        if not isinstance(more, dict) or set(more) != {"any", "asks", "says"} or not _names(more["any"]) or not _names(more["asks"]) or not isinstance(more["says"], str):
            out.append(f"{where}: `not_enough` lists fields in `any` and `asks`, and gives the text `says`")
    if "ages" in src:
        ages, named = src["ages"], src.get("beside", src.get("any"))
        if not isinstance(ages, dict) or not ages or not set(ages) <= set(named) or not all(
                isinstance(r, dict) and r and set(r) <= {"from", "below"} and all(_number(v) is not None for v in r.values()) for r in ages.values()):
            out.append(f"{where}: `ages` gives `from`, `below` or both, as numbers, for a field that is read")
    return out


def unclear_errors(fact: Any, where: str) -> list[str]:
    if not isinstance(fact, dict) or not _names(fact.get("any")) or not isinstance(fact.get("reason"), str) or not fact["reason"]:
        return [f"{where}: an unclear fact lists fields in `any` and gives a `reason`"]
    out = _source_errors(fact, where)
    if unknown := set(fact) - {"any", "scope", "under", "beside", "ages", "unless_sent", "reason"}:
        out.append(f"{where}: unknown keys {sorted(unknown)}")
    if "under" in fact and _number(fact["under"]) is None:
        out.append(f"{where}: `under` is an age")
    if "ages" in fact and "beside" not in fact:
        out.append(f"{where}: `ages` without `beside`")
    return out + [f"{where}: `{key}` lists fields" for key in ("beside", "unless_sent") if key in fact and not _names(fact[key])]


def grammar_errors(spec: Any, where: str) -> list[str]:
    if not isinstance(spec, dict) or "from" not in spec:
        return [f"{where}: a facts input is an object with `from`"]
    out = []
    unknown = set(spec) - {"from", "period", "round", "map", "map_default", "notes", "unless_sent"}
    if unknown:
        out.append(f"{where}: unknown keys {sorted(unknown)}")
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
                else:
                    out += _source_errors(alternative, f"{where} first[{i}] sum")
    elif isinstance(src, dict) and set(src) == {"count"}:
        if src["count"] not in COUNTS:
            out.append(f"{where}: count must be one of {COUNTS}")
    elif isinstance(src, dict) and set(src) == {"builtin"}:
        if src["builtin"] not in BUILTINS:
            out.append(f"{where}: builtin must be one of {BUILTINS}")
    else:
        out.append(f"{where}: `from` is a field, {{sum, scope}}, {{any, scope}}, {{first}}, {{count}} or {{builtin}}, got {src!r}")
    if spec.get("period") is not None and spec["period"] not in PERIODS:
        out.append(f"{where}: period must be one of {PERIODS}")
    if spec.get("round") is not None and spec["round"] not in ROUNDS:
        out.append(f"{where}: round must be one of {ROUNDS}")
    if "map_default" in spec and "map" not in spec:
        out.append(f"{where}: map_default without map")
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
        return [(name, src.get("scope", "people")) for name in src["any"]]
    if "first" in src:
        return [pair for alternative in src["first"] for pair in field_scopes(alternative)]
    return []


def fields(spec: dict[str, Any]) -> list[str]:
    """The PolicyEngine fields an input reads."""
    return [name for name, _ in field_scopes(spec["from"])]


# ------------------------------------------------------------------ reference interpreter (household-compat.ts)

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
NUMBER_TEXT = re.compile(r"[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?")
LARGEST = 7.9e28  # the rules engine holds decimals up to just above this (readNumber)


def _yes_or_amount(value: Any) -> bool | None:
    """An amount says yes above 0, also as a text; anything else says what it plainly says. A number that
    can't be read says nothing (yesOrAmount)."""
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        text = value.strip().lower()
        if text in BOOLEAN_WORDS:
            return BOOLEAN_WORDS[text]
        if not NUMBER_TEXT.fullmatch(text):
            return None
        value = float(text)
    number = _number(value)
    return None if number is None or abs(number) > LARGEST else number >= 1e-28


def asked_for(year: str, periods: list[str] | None = None) -> list[str]:
    """The months that are asked for, and the year itself where that is (askedFor). A question for the year is one for
    January: axiom-api answers it with January's amount times twelve."""
    return list(dict.fromkeys(periods or [year]))


def _amount(value: Any) -> float | None:
    """A number, also as a text, that the rules engine can hold (readNumber)."""
    if isinstance(value, str):
        value = float(value) if NUMBER_TEXT.fullmatch(value.strip()) else None
    number = _number(value)
    return None if number is None or abs(number) > LARGEST else 0 if abs(number) < 1e-28 else number


PERIOD = re.compile(r"\d{4}(-(0[1-9]|1[0-2]))?")

# How a field's values are read: (what one says, a month's as one for the year, whether two say the same, whether one for
# another month leaves open what the field says; and, with an age, True: one for another year does, too, and what is asked
# for goes first, the month's or the year's).
AMOUNT = (_amount, lambda v: v * 12, lambda a, b: abs(a - b) < 0.06, lambda v: v != 0, False)
ANSWER = (_yes_or_amount, lambda v: v, lambda a, b: a == b, lambda v: v, False)
AGE = (_amount, lambda v: v, lambda a, b: a == b, lambda v: True, True)


def stated_for(periods: Any, year: str, months: list[str], reading: tuple) -> Any:
    """What a field says for the months that are asked for: a month's own value, else the one for the year. None where it
    says nothing. A text where the request has it for other months only, or two different values: then nobody has said
    what it is (statedFor)."""
    of, of_month, same_as, leaves_open, any_period = reading
    values = periods if isinstance(periods, dict) else {}
    whole = of(values.get(year))

    def one(period: str) -> Any:
        own = of(values.get(f"{year}-01" if period == year else period))
        if any_period and whole is not None and (own is None or period == year):
            return whole
        if own is not None:
            return of_month(own) if whole is None or any_period or same_as(of_month(own), whole) else "two"
        if whole is not None:
            return whole
        others = [of(v) for k, v in values.items() if PERIOD.fullmatch(k) and (any_period or k.startswith(f"{year}-"))]
        return "elsewhere" if any(v is not None and leaves_open(v) for v in others) else None

    stated = [one(month) for month in months]
    if why := next((value for value in stated if isinstance(value, str)), None):
        return why
    first = next((value for value in stated if value is not None), None)
    if all((first is None or not leaves_open(first)) if value is None else same_as(value, first) for value in stated):
        return first
    return "varies"


Amount = tuple[float | None, list[dict[str, Any]]]  # by the year, None where nothing is stated; and what stays open


def _open(fields: list[str], why: str) -> dict[str, Any]:
    return {"fields": fields, "why": why}


def _together(amounts: list[Amount]) -> Amount:
    values = [value for value, _ in amounts if value is not None]
    return (sum(values) if values else None), [one for _, found in amounts for one in found]


def _amount_of(record: dict | None, name: str, year: str, months: list[str], parts: dict[str, list[str]] | None = None) -> Amount:
    """What a record says of a field: the field itself or, where it isn't stated, its parts (amountOf)."""
    own = stated_for((record or {}).get(name), year, months, AMOUNT)
    below = _together([_amount_of(record, part, year, months, parts) for part in (parts or {}).get(name, [])])
    if isinstance(own, str):
        return below if own == "elsewhere" and below[0] is not None else (None, [_open([name], own)])
    if own is None:
        return below
    if own < 0:
        return None, [_open([name], "below 0")]
    if below[0] is not None and below[0] > own + 0.06:
        return None, [_open([name], "less than its parts")]
    return own, []


def _sum_where(people: list[dict], source: dict[str, Any], year: str, months: list[str]) -> Amount:
    """The amounts of the people for whom ``where`` says yes. Who states one and leaves open whether they are among them
    leaves the sum open (sumWhere)."""
    amounts = []
    for person in people:
        own = _together([_amount_of(person, name, year, months, source.get("parts")) for name in source["sum"]])
        yes, left = _any_of([person], source["where"], year, months)
        amounts.append(own if yes else (None, left if own[0] or own[1] else []))
    return _together(amounts)


def _sum_of(household: dict, source: dict[str, Any], year: str, months: list[str]) -> Amount:
    """A sum over its records. PolicyEngine has each field on one kind of record, so an amount on the unit and on a
    member, too, may be the same one (sumOf)."""
    if source.get("where"):
        everybody = list((household.get("people") or {}).values())
        return _sum_where([r for r in _sum_records(household, source) if any(r is person for person in everybody)], source, year, months)
    amounts = [[_amount_of(record, name, year, months, source.get("parts")) for name in source["sum"]] for record in _sum_records(household, source)]
    unit, *members = amounts if source.get("scope") == "spm_unit+members" else [None]
    twice = [name for i, name in enumerate(source["sum"]) if unit and unit[i][0] and any(own[i][0] for own in members)]
    value, found = _together([one for own in amounts for one in own])
    return value, found + [_open([name], "twice") for name in twice]


def monthly_amount(household: dict, source: Any, year: str, months: list[str]) -> Amount:
    """What a monthly input reads: a field, a sum, or the first of several that is stated for the months that are asked
    for (monthlyAmount)."""
    if isinstance(source, str):
        return _amount_of(_first_record_with(household, UNIT_GROUPS, source), source, year, months)
    if "sum" in source:
        return _sum_of(household, source, year, months)
    found = [monthly_amount(household, alternative, year, months) for alternative in source["first"]]
    settled = next((one for one in found if one[0] is not None or any(o["why"] != "elsewhere" for o in one[1])), None)
    return settled or next((one for one in found if one[1]), (None, []))


def _is_monthly(spec: dict[str, Any]) -> bool:
    source = spec["from"]
    return spec.get("period") == "monthly-from-annual" and "map" not in spec and (isinstance(source, str) or "sum" in source or "first" in source)


def _any_of(records: list[dict | None], source: dict[str, Any], year: str, months: list[str]) -> tuple[bool | None, list[dict[str, Any]]]:
    """What the fields of an ``any`` say for the months that are asked for. A yes settles it; without one, a field that
    isn't stated for them leaves it open (anyOf)."""
    answers, found = [], []
    for record in records:
        for name in source["any"]:
            stated, field = stated_for((record or {}).get(name), year, months, ANSWER), name
            bounds = (source.get("ages") or {}).get(name)
            if stated is None and bounds:
                stated, field = stated_for((record or {}).get("age"), year, months, AGE), "age"
                if stated is not None and not isinstance(stated, str):
                    stated = bounds.get("from", 0) <= stated < bounds.get("below", math.inf)
            if isinstance(stated, str):
                found.append(_open([field], stated))
            elif stated is not None:
                answers.append(stated)
    yes = any(answers) if answers else None
    return yes, [] if yes else found


def _sends_all(household: dict, names: list[str] | None, year: str, months: list[str]) -> bool:
    """Whether the request sends all of these totals for the months that are asked for (sendsAll)."""
    return names is not None and all(_amount_of(_first_record_with(household, UNIT_GROUPS, name), name, year, months)[0] is not None for name in names)


def _states(periods: Any, year: str, months: list[str]) -> bool:
    """Whether a field is stated: not 0, below 0 too, and no plain no (statedOf)."""
    amount = stated_for(periods, year, months, AMOUNT)
    return amount != 0 if amount is not None else stated_for(periods, year, months, ANSWER) not in (None, False)


def _unclear_fields(household: dict, fact: dict[str, Any], year: str, months: list[str]) -> list[dict[str, Any]]:
    """What the request states and nothing can be calculated with (unclearFields)."""
    if _sends_all(household, fact.get("unless_sent"), year, months):
        return []
    people = list((household.get("people") or {}).values())
    found, fields = [], []
    for record in _sum_records(household, fact):
        stated = [name for name in fact["any"] if _states((record or {}).get(name), year, months)]
        if not stated:
            continue
        if "under" in fact:
            age = stated_for(record.get("age"), year, months, AGE)
            if isinstance(age, str):
                found.append(_open(["age"], age))
                continue
            if age is None or age >= fact["under"]:
                continue
        if "beside" in fact:
            records = [record] if any(record is person for person in people) else _sum_records(household, {"scope": "spm_unit+members"})
            yes, left = _any_of(records, {"any": fact["beside"], "ages": fact.get("ages")}, year, months)
            if not yes:
                found += left
                continue
        fields += [name for name in stated if name not in fields]
    return found + ([_open(fields, fact["reason"])] if fields else [])


def open_fields(household: dict, doc: dict[str, Any], year: str, asked: list[str] | None = None) -> list[dict[str, Any]]:
    """The fields that leave open what a binding's variables are for the months that are asked for, and why (openFields)."""
    months, found = asked_for(year, asked), []
    for spec in (doc.get("inputs") or {}).values():
        if _sends_all(household, spec.get("unless_sent"), year, months):
            continue
        if _is_monthly(spec):
            found += monthly_amount(household, spec["from"], year, months)[1]
        elif isinstance(spec["from"], dict) and "any" in spec["from"]:
            found += _any_of(_any_records(household, spec["from"]), spec["from"], year, months)[1]
    for name, override in (doc.get("overrides") or {}).items():
        if override.get("period") == "monthly-from-annual":
            found += _amount_of(_first_record_with(household, UNIT_GROUPS, name), name, year, months)[1]
    for fact in doc.get("unclear") or []:
        found += _unclear_fields(household, fact, year, months)
    return [one for i, one in enumerate(found) if one not in found[:i]]


def point_value(periods: Any, year: str) -> Any:
    if not isinstance(periods, dict):
        return None
    if periods.get(year) is not None:
        return periods[year]
    return next(iter(periods.values()), None)


def plain_value(periods: Any, year: str, months: list[str]) -> Any:
    """A value that is no amount, as it is: the asked month's own where it has one, else point_value's (plainValue)."""
    own = [periods.get(month) if isinstance(periods, dict) else None for month in months]
    return own[0] if own[0] is not None and all(same(value, own[0]) for value in own) else point_value(periods, year)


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
        record = next(iter((household.get(group) or {}).values()), None)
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


def _tax_unit_members(household: dict) -> list[dict]:
    people = household.get("people") or {}
    unit = next(iter((household.get("tax_units") or {}).values()), None)
    members = unit.get("members") if isinstance(unit, dict) else None
    if not isinstance(members, list):
        return list(people.values())
    return [people[m] for m in members if isinstance(m, str) and m in people]


def _spm_unit_members(household: dict) -> list[dict]:
    people = household.get("people") or {}
    unit = next(iter((household.get("spm_units") or {}).values()), None)
    members = unit.get("members") if isinstance(unit, dict) else None
    if not isinstance(members, list):
        return list(people.values())
    return [people[m] for m in dict.fromkeys(m for m in members if isinstance(m, str)) if m in people]


def _sum_records(household: dict, source: dict[str, Any]) -> list[dict | None]:
    """The records a sum reads (sumRecords): people, a unit's members, one unit record, or the first SPM
    unit's record and its members, where PolicyEngine's ``adds`` finds components on either entity."""
    scope = source.get("scope", "people")
    if scope == "people":
        return list((household.get("people") or {}).values())
    if scope == "tax_unit.members":
        return _tax_unit_members(household)
    if scope == "spm_unit+members":
        return [next(iter((household.get("spm_units") or {}).values()), None), *_spm_unit_members(household)]
    group = {"spm_unit": "spm_units", "tax_unit": "tax_units"}.get(scope, "households")
    return [next(iter((household.get(group) or {}).values()), None)]


def _any_records(household: dict, source: dict[str, Any]) -> list[dict | None]:
    """The records an ``any`` reads. Of a unit that doesn't say who its members are it reads the unit alone:
    somebody else's yes isn't this unit's (anyRecords)."""
    group = {"spm_unit+members": "spm_units", "tax_unit.members": "tax_units"}.get(source.get("scope", "people"))
    unit = next(iter((household.get(group) or {}).values()), None) if group else None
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
        unit = next(iter((household.get("tax_units") or {}).values()), None)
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


def derive_unit_input(household: dict, spec: dict[str, Any], year: str, asked: list[str] | None = None) -> Any:
    source = spec["from"]
    if _is_monthly(spec):
        return apply_period(monthly_amount(household, source, year, asked_for(year, asked))[0] or 0, spec)
    people = list((household.get("people") or {}).values())
    if isinstance(source, dict) and "first" in source:
        alternatives = source["first"]
        chosen = next((a for a in alternatives if _alternative_sent(household, a, year)), None)
        if chosen is None:
            if not alternatives:
                return None
            chosen = alternatives[-1]
        return derive_unit_input(household, {**spec, "from": chosen}, year, asked)
    if isinstance(source, str):
        record = _first_record_with(household, UNIT_GROUPS, source)
        periods = record.get(source) if record else None
        if "map" in spec:
            return map_value(point_value(periods, year), spec)
        if spec.get("period") is None and _number(plain := plain_value(periods, year, asked_for(year, asked))) is None:
            return plain
        return apply_period(annual_value(periods, year), spec)
    if "any" in source:
        return _any_of(_any_records(household, source), source, year, asked_for(year, asked))[0]
    if "builtin" in source:
        value = builtin_value(household, source["builtin"], year)
        return map_value(value, spec) if "map" in spec else value
    if "count" in source:
        if source["count"] == "people":
            return max(1, len(people))
        group = "spm_units" if source["count"] == "spm_unit.members" else "tax_units"
        unit = next(iter((household.get(group) or {}).values()), None)
        members = [m for m in unit["members"] if isinstance(m, str)] if isinstance(unit, dict) and isinstance(unit.get("members"), list) else None
        return len(members or []) or len(people) or 1
    annual = 0
    for record in _sum_records(household, source):
        for name in source["sum"]:
            annual += annual_value((record or {}).get(name), year)
    return apply_period(annual, spec)


def derive_person_input(person: dict, spec: dict[str, Any], year: str, asked: list[str] | None = None) -> Any:
    source = spec["from"]
    if isinstance(source, dict) and "any" in source:
        return _any_of([person], source, year, asked_for(year, asked))[0]
    if not isinstance(source, str):
        return None
    if _is_monthly(spec):
        return apply_period(_amount_of(person, source, year, asked_for(year, asked))[0] or 0, spec)
    periods = person.get(source)
    if "map" in spec:
        return map_value(point_value(periods, year), spec)
    if spec.get("period") in ("annual", None):
        point = plain_value(periods, year, asked_for(year, asked))
        if _number(point) is None:
            return point
        return point if spec.get("period") is None else apply_period(annual_value(periods, year), spec)
    return apply_period(annual_value(periods, year), spec)


def extract_facts(household: dict, inputs: dict[str, dict[str, Any]], year: str, asked: list[str] | None = None) -> dict[str, Any]:
    facts = {}
    for name, spec in inputs.items():
        if isinstance(spec["from"], str) and spec["from"] in PERSON_ONLY_SOURCES:
            continue
        value = derive_unit_input(household, spec, year, asked)
        if value is not None:
            facts[name] = value
    return facts


# ------------------------------------------------------------------ conformance

def conformance_cases(path: Path = CONFORMANCE) -> list[dict[str, Any]]:
    return json.loads(path.read_text())["cases"]


def run_case(case: dict[str, Any]) -> Any:
    year, asked = case["year"], case.get("asked")
    if case["kind"] == "open":
        return open_fields(case["household"], case, year, asked)
    if case["kind"] == "unit":
        return extract_facts(case["household"], case["inputs"], year, asked)
    return {name: derive_person_input(case["person"], spec, year, asked) for name, spec in case["inputs"].items()}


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
    totals = {name for part in (*inputs.values(), *(doc.get("unclear") or [])) if _names(part.get("unless_sent")) for name in part["unless_sent"]}
    for total in sorted(totals - set(doc.get("overrides") or {}) - {name for slot, spec in inputs.items() if not grammar_errors(spec, slot) for name in fields(spec)}):
        out.append(("error", "unknown-total", base, f"`unless_sent` names {total}, which nothing here reads"))
    for slot, p in (doc.get("presumptions") or {}).items():
        if p.get("presumption") not in m.presumptions:
            out.append(("error", "unknown-presumption", f"{base} presumptions", f"{slot}: presumption {p.get('presumption')!r} is not defined"))
        if slot in inputs:
            out.append(("error", "slot-bound-twice", f"{base} presumptions", f"{slot} is both an input and presumed"))
    if system is not None:
        variables = system.variables
        for slot, spec in inputs.items():
            if grammar_errors(spec, slot):
                continue
            for name, scope in field_scopes(spec["from"]):
                v = variables.get(name)
                at = f"{base} inputs {slot}"
                if v is None:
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
            for name in (*fact["any"], *fact.get("beside", [])):
                if name not in variables:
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
