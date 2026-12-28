"""The ``facts`` profile: axiom-api's serving-map grammar, and a reference interpreter for it.

A facts binding reads a PolicyEngine-shaped request (``people``, ``spm_units``, ``tax_units`` ... with
period-keyed values), never a simulation. Each input slot names where its value comes from:

    from: <field>                        a field of the first unit record carrying it (spm_units,
                                         households, tax_units, families, marital_units), or of each person
    from: {sum: [fields], scope: S}      summed over people / tax_unit.members, or one unit record, or
                                         the first SPM unit's record and its members (spm_unit+members)
        parts: {field: [fields]}         where a record has no value of that field for the year, its parts
                                         count instead, and theirs in turn, as PolicyEngine adds them up
        where: {any, ages}               only the amounts of people for whom one of these fields says yes
        losses: none                     an amount below 0 counts as 0
        unless: {any, ages, under, says} leaves out somebody under this age for whom one of these fields says
                                         yes, where somebody who isn't under it is there too
    from: {first: [field | sum, ...]}    the first alternative the household sends a value for the year
                                         for (sent as null, or only for another year, does not count);
                                         when it sends none, the last alternative
    from: {any: [fields], scope: S}      whether one of the fields says yes: true, or an amount above 0. False
                                         where one is answered for the year and none says yes; without an
                                         answer the input is not set. Of each person for a person's input
        ages: {field: {from, below}}     a field that PolicyEngine works out from the age: without an answer
                                         for the year, yes from one age on and below another
        not_enough: {any, asks, says}    what the answer says where these fields say yes for a person and the
                                         source doesn't, and nothing that it asks for is sent (axiom-api's part)
    from: {count: people | spm_unit.members | tax_unit.members}
    from: {builtin: pe_filing_status | aged_or_blind_count}
    period: annual | monthly-from-annual | monthly     round: cents     map: {value: code}, map_default

The interpreter below is a line-by-line port of axiom-api's ``src/household-compat.ts`` (``annualValue``,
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

def _is_sum(src: Any) -> bool:
    return (isinstance(src, dict) and set(src) <= {"sum", "scope", "parts", "losses", "unless", "where"}
            and isinstance(src.get("sum"), list) and bool(src["sum"]))


def _is_any(src: Any) -> bool:
    return isinstance(src, dict) and set(src) <= {"any", "ages", "scope", "not_enough"} and isinstance(src.get("any"), list) and bool(src["any"])


def _sum_errors(src: dict[str, Any], where: str) -> list[str]:
    out = []
    if src.get("scope", "people") not in SCOPES:
        out.append(f"{where} scope must be one of {SCOPES}")
    parts = src.get("parts", {})
    if not isinstance(parts, dict) or not all(isinstance(p, list) and p for p in parts.values()):
        out.append(f"{where} parts give a field the list of those that add up to it")
    else:
        read = [*src["sum"], *(name for p in parts.values() for name in p)]
        if len(read) != len(set(read)) or not set(parts) <= set(read):
            out.append(f"{where} reads each field once, and parts are of a field that it reads")
    if src.get("losses", "none") != "none":
        out.append(f"{where} losses can only be none")
    where_ = src.get("where")
    if where_ is not None:
        out += _any_errors(where_, f"{where} where") if _is_any(where_) and "scope" not in where_ else [f"{where} where has any, and can have ages"]
    unless = src.get("unless")
    if unless is not None and not (isinstance(unless, dict) and set(unless) <= {"any", "ages", "under", "says"}
                                   and {"any", "under", "says"} <= set(unless)):
        out.append(f"{where} unless has any, under and says, and can have ages")
    elif unless is not None:
        out += _any_errors(unless, f"{where} unless")
    return out


def _any_errors(src: dict[str, Any], where: str) -> list[str]:
    more = src.get("not_enough")
    if more is not None and not (isinstance(more, dict) and set(more) == {"any", "asks", "says"}):
        return [f"{where} not_enough has any, asks and says"]
    ages = src.get("ages", {})
    if isinstance(ages, dict) and set(ages) <= set(src["any"]) and all(r and set(r) <= {"from", "below"} for r in ages.values()):
        return []
    return [f"{where} ages give one of its fields the age from which, or below which, it is a yes"]


def grammar_errors(spec: Any, where: str) -> list[str]:
    if not isinstance(spec, dict) or "from" not in spec:
        return [f"{where}: a facts input is an object with `from`"]
    out = []
    unknown = set(spec) - {"from", "period", "round", "map", "map_default", "notes"}
    if unknown:
        out.append(f"{where}: unknown keys {sorted(unknown)}")
    src = spec["from"]
    if isinstance(src, str):
        pass
    elif _is_sum(src):
        out += _sum_errors(src, f"{where}: sum")
    elif _is_any(src):
        if src.get("scope", "people") not in SCOPES:
            out.append(f"{where}: any scope must be one of {SCOPES}")
        out += _any_errors(src, f"{where}: any")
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
                    out += _sum_errors(alternative, f"{where}: first[{i}] sum")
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
    return out


def field_scopes(src: Any) -> list[tuple[str, str | None]]:
    """(PolicyEngine field, sum scope or None) for each field a ``from`` clause reads; every alternative of a ``first``."""
    if isinstance(src, str):
        return [(src, None)]
    if not isinstance(src, dict):
        return []
    if "sum" in src:
        return [(name, src.get("scope", "people")) for name in [*_sum_fields(src), *src.get("unless", {}).get("any", []), *src.get("where", {}).get("any", [])]]
    if "any" in src:
        return [(name, src.get("scope", "people")) for name in src["any"]]
    if "first" in src:
        return [pair for alternative in src["first"] for pair in field_scopes(alternative)]
    return []


def _sum_fields(src: dict[str, Any]) -> list[str]:
    """Every amount a sum can read: its own fields, and the parts of a total (fieldsOfSum)."""
    return [*src["sum"], *(name for p in src.get("parts", {}).values() for name in p)]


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


def annual_value(periods: Any, year: str, month: str | None = None) -> float:
    """The amount for the year. Without one its months are summed, and a single month is a steady rate. An input by the
    month gives a ``month``: for the year, a twelfth of all twelve months counts or, of fewer, that month's amount and,
    where it isn't stated, the average of those that are (annualValue)."""
    if not isinstance(periods, dict):
        return 0
    bare = _number(periods.get(year))
    if bare is not None:
        return bare
    months = {k: n for k, v in periods.items() if k.startswith(f"{year}-") and (n := _number(v)) is not None}
    if not months:
        return 0
    if len(months) > 1 if month is None else len(months) == 12:
        return sum(months.values())
    return months.get(month, sum(months.values()) / len(months)) * 12


def _month(spec: dict[str, Any], year: str) -> str | None:
    """The month whose amount an input by the month takes in an answer for the year: January. axiom-api also answers for
    one month, and takes that one's (answeredPeriod). None for an input by the year."""
    return f"{year}-01" if spec.get("period") == "monthly-from-annual" else None


BOOLEAN_WORDS = {"true": True, "yes": True, "false": False, "no": False}


def _yes_or_amount(value: Any) -> bool | None:
    """An amount says yes above 0, also as a text; anything else says what it plainly says (yesOrAmount)."""
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        text = value.strip().lower()
        if text in BOOLEAN_WORDS:
            return BOOLEAN_WORDS[text]
        try:
            value = float(text)
        except ValueError:
            return None
    number = _number(value)
    return None if number is None else number > 0


def _says_yes(periods: Any, year: str) -> bool | None:
    """What a field says for the year: its own value, else yes where one of its months does (saysYes)."""
    if not isinstance(periods, dict):
        return None
    own = _yes_or_amount(periods.get(year))
    if own is not None:
        return own
    months = [yes for k, v in periods.items() if k.startswith(f"{year}-") and (yes := _yes_or_amount(v)) is not None]
    return any(months) if months else None


def _yes_by_age(record: dict | None, ages: dict[str, Any] | None, year: str) -> bool | None:
    """What the age says of a field that PolicyEngine works out from it (yesByAge)."""
    age = _number(point_value((record or {}).get("age"), year)) if ages else None
    return None if age is None else ages.get("from", 0) <= age < ages.get("below", math.inf)


def _any_yes(records: list[dict | None], source: dict[str, Any], year: str) -> bool | None:
    answers = []
    for record in records:
        for name in source["any"]:
            yes = _says_yes((record or {}).get(name), year)
            answers.append(_yes_by_age(record, source.get("ages", {}).get(name), year) if yes is None else yes)
    answers = [yes for yes in answers if yes is not None]
    return any(answers) if answers else None


def point_value(periods: Any, year: str) -> Any:
    if not isinstance(periods, dict):
        return None
    if periods.get(year) is not None:
        return periods[year]
    return next(iter(periods.values()), None)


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
    return [people[m] for m in members if isinstance(m, str) and m in people]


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


def _counted_by(household: dict, source: dict[str, Any], year: str) -> list[dict | None]:
    """The records that a sum counts: without the people whom ``unless`` leaves out (countedBy)."""
    records = _sum_records(household, source)
    unless, where = source.get("unless"), source.get("where")
    everybody = list((household.get("people") or {}).values())
    people = [r for r in records if any(r is p for p in everybody)]
    if where:
        records = [p for p in people if _any_yes([p], where, year) is True]
    if not unless:
        return records
    younger = [p for p in people if _yes_by_age(p, {"below": unless["under"]}, year) is True]
    left_out = [p for p in younger if _any_yes([p], unless, year) is True] if len(younger) < len(people) else []
    return [r for r in records if not any(r is p for p in left_out)]


def _amount_of(record: dict, name: str, source: dict[str, Any], year: str, month: str | None) -> float:
    """A field's amount for the year or, where the record has no value of it, what its parts add up to (amountOf)."""
    parts = source.get("parts", {}).get(name)
    if parts and not _has_value_for(record.get(name), year):
        amount = sum(_amount_of(record, part, {"parts": source["parts"]}, year, month) for part in parts)
    else:
        amount = annual_value(record.get(name), year, month)
    return max(0, amount) if source.get("losses") == "none" else amount


def _alternative_sent(household: dict, alternative: Any, year: str) -> bool:
    """A value for the year (alternativeSent): on the record a field is read from, or on any record of a
    sum's scope. A value for another year does not count; PolicyEngine computes the year's intermediate."""
    if isinstance(alternative, str):
        record = _first_record_with(household, UNIT_GROUPS, alternative)
        return _has_value_for((record or {}).get(alternative), year)
    return any(_has_value_for((record or {}).get(name), year)
               for record in _sum_records(household, alternative) for name in _sum_fields(alternative))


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


def derive_unit_input(household: dict, spec: dict[str, Any], year: str) -> Any:
    source = spec["from"]
    people = list((household.get("people") or {}).values())
    if isinstance(source, dict) and "first" in source:
        alternatives = source["first"]
        chosen = next((a for a in alternatives if _alternative_sent(household, a, year)), None)
        if chosen is None:
            if not alternatives:
                return None
            chosen = alternatives[-1]
        return derive_unit_input(household, {**spec, "from": chosen}, year)
    if isinstance(source, str):
        record = _first_record_with(household, UNIT_GROUPS, source)
        periods = record.get(source) if record else None
        if "map" in spec:
            return map_value(point_value(periods, year), spec)
        if spec.get("period") is None and _number(point_value(periods, year)) is None:
            return point_value(periods, year)
        return apply_period(annual_value(periods, year, _month(spec, year)), spec)
    if "any" in source:
        return _any_yes(_sum_records(household, source), source, year)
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
    for record in _counted_by(household, source, year):
        for name in source["sum"]:
            annual += _amount_of(record or {}, name, source, year, _month(spec, year))
    return apply_period(annual, spec)


def derive_person_input(person: dict, spec: dict[str, Any], year: str) -> Any:
    source = spec["from"]
    if isinstance(source, dict) and "any" in source:
        return _any_yes([person], source, year)
    if not isinstance(source, str):
        return None
    periods = person.get(source)
    if "map" in spec:
        return map_value(point_value(periods, year), spec)
    if spec.get("period") in ("annual", None):
        point = point_value(periods, year)
        if _number(point) is None:
            return point
        return point if spec.get("period") is None else apply_period(annual_value(periods, year), spec)
    return apply_period(annual_value(periods, year, _month(spec, year)), spec)


def extract_facts(household: dict, inputs: dict[str, dict[str, Any]], year: str) -> dict[str, Any]:
    facts = {}
    for name, spec in inputs.items():
        if isinstance(spec["from"], str) and spec["from"] in PERSON_ONLY_SOURCES:
            continue
        value = derive_unit_input(household, spec, year)
        if value is not None:
            facts[name] = value
    return facts


# ------------------------------------------------------------------ conformance

def conformance_cases(path: Path = CONFORMANCE) -> list[dict[str, Any]]:
    return json.loads(path.read_text())["cases"]


def run_case(case: dict[str, Any]) -> Any:
    if case["kind"] == "unit":
        return extract_facts(case["household"], case["inputs"], case["year"])
    return {name: derive_person_input(case["person"], spec, case["year"]) for name, spec in case["inputs"].items()}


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
        source = {k: v for k, v in fact.items() if k in ("any", "scope")}
        if not _is_any(source) or not fact.get("reason") or not set(fact) <= {"any", "scope", "beside", "unless_sent", "reason"}:
            out.append(("error", "spec-grammar", f"{base} unclear", f"unclear[{i}] has any and reason, and can have scope, beside and unless_sent"))
        elif source.get("scope", "people") not in SCOPES:
            out.append(("error", "spec-grammar", f"{base} unclear", f"unclear[{i}] scope must be one of {SCOPES}"))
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
        for i, fact in enumerate(doc.get("unclear") or []):
            for name in [*fact["any"], *fact.get("beside", []), *fact.get("unless_sent", [])]:
                if name not in variables:
                    out.append(("error", "unknown-pe-variable", f"{base} unclear[{i}]", f"no PolicyEngine variable {name}"))
        for name, entry in (doc.get("variables") or {}).items():
            v = variables.get(name)
            if v is None:
                out.append(("error", "unknown-pe-variable", f"{base} variables", f"no PolicyEngine variable {name}"))
            elif entry.get("entity") and entry["entity"] != v.entity.key:
                out.append(("error", "pe-entity", f"{base} variables {name}", f"declared {entry['entity']}, PolicyEngine has {v.entity.key}"))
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
