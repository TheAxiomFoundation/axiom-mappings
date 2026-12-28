"""The ``facts`` profile: axiom-api's serving-map grammar, and a reference interpreter for it.

A facts binding reads a PolicyEngine-shaped request (``people``, ``spm_units``, ``tax_units`` ... with
period-keyed values), never a simulation. Each input slot names where its value comes from:

    from: <field>                        a field of the first unit record carrying it (spm_units,
                                         households, tax_units, families, marital_units), or of each person
    from: {sum: [fields], scope: S}      summed over people / tax_unit.members, or one unit record, or
                                         the first SPM unit's record and its members (spm_unit+members)
    from: {first: [field | sum, ...]}    the first alternative the household sends a value for the year
                                         for (sent as null, or only for another year, does not count);
                                         when it sends none, the last alternative
    from: {any: [fields], scope: S}      whether one of the fields says yes: true, or an amount above 0. False
                                         where one is answered for the year and none says yes; without an
                                         answer the input is not set. Of each person for a person's input.
                                         As a text it takes an amount such as 240 or 12.50, true, false,
                                         yes and no. An amount below 1e-28 counts as 0. A personal source
                                         with `any` needs a count that comes from the unit's members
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
PEOPLE_COUNTS = ("people", "household_size")  # the facts that a target counts its people by
CONFORMANCE = ROOT / "conformance" / "facts.json"


# ------------------------------------------------------------------ grammar

def _lists_fields(src: Any, kind: str) -> bool:
    names = src.get(kind) if isinstance(src, dict) and set(src) <= {kind, "scope"} else None
    return isinstance(names, list) and bool(names) and all(isinstance(name, str) for name in names)


def _is_sum(src: Any) -> bool:
    return _lists_fields(src, "sum")


def _is_any(src: Any) -> bool:
    return _lists_fields(src, "any")


def grammar_errors(spec: Any, where: str) -> list[str]:
    if not isinstance(spec, dict) or "from" not in spec:
        return [f"{where}: a facts input is an object with `from`"]
    out = []
    unknown = set(spec) - {"from", "period", "round", "map", "map_default", "notes"}
    if unknown:
        out.append(f"{where}: unknown keys {sorted(unknown)}")
    if not isinstance(spec.get("notes", ""), str):
        out.append(f"{where}: notes is a text")
    src = spec["from"]
    if isinstance(src, str):
        pass
    elif _is_sum(src):
        if src.get("scope", "people") not in SCOPES:
            out.append(f"{where}: sum scope must be one of {SCOPES}")
    elif _is_any(src):
        if src.get("scope", "people") not in SCOPES:
            out.append(f"{where}: any scope must be one of {SCOPES}")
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
                elif alternative.get("scope", "people") not in SCOPES:
                    out.append(f"{where}: first[{i}] sum scope must be one of {SCOPES}")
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
        return [(name, src.get("scope", "people")) for name in src["sum"]]
    if "any" in src:
        return [(name, src.get("scope", "people")) for name in src["any"]]
    if "first" in src:
        return [pair for alternative in src["first"] for pair in field_scopes(alternative)]
    return []


def fields(spec: dict[str, Any]) -> list[str]:
    """The PolicyEngine fields an input reads."""
    return [name for name, _ in field_scopes(spec["from"])]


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
    return {group: {i: short_texts(record) for i, record in (records or {}).items()} for group, records in household.items()}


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


def _says_yes(periods: Any, year: str) -> bool | None:
    """What a field says for the year: the year's own value, and only without one that can be read whether one
    of its months says yes (saidFor)."""
    if not isinstance(periods, dict):
        return None
    own = _yes_or_amount(periods.get(year))
    if own is not None:
        return own
    month = re.compile(re.escape(year) + r"-(0[1-9]|1[0-2])")
    months = [yes for k, v in periods.items() if month.fullmatch(k) and (yes := _yes_or_amount(v)) is not None]
    return any(months) if months else None


def _any_yes(records: list[dict | None], source: dict[str, Any], year: str) -> bool | None:
    answers = [yes for record in records for name in source["any"] if (yes := _says_yes((record or {}).get(name), year)) is not None]
    return any(answers) if answers else None


def point_value(periods: Any, year: str) -> Any:
    if not isinstance(periods, dict):
        return None
    if periods.get(year) is not None:
        return periods[year]
    return _first(periods)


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


def _tax_unit_members(household: dict) -> list[dict]:
    people = _in_order(household.get("people"))
    unit = _first(household.get("tax_units"))
    members = unit.get("members") if isinstance(unit, dict) else None
    if not isinstance(members, list):
        return list(people.values())
    return [people[m] for m in members if isinstance(m, str) and m in people]


def _spm_unit_members(household: dict) -> list[dict]:
    people = _in_order(household.get("people"))
    unit = _first(household.get("spm_units"))
    members = unit.get("members") if isinstance(unit, dict) else None
    if not isinstance(members, list):
        return list(people.values())
    return [people[m] for m in members if isinstance(m, str) and m in people]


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
    group = {"spm_unit": "spm_units", "tax_unit": "tax_units"}.get(scope, "households")
    return [_first(household.get(group))]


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


def derive_unit_input(household: dict, spec: dict[str, Any], year: str) -> Any:
    source = spec["from"]
    household = short_household(household)
    people = list(_in_order(household.get("people")).values())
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
        return apply_period(annual_value(periods, year), spec)
    if "any" in source:
        return _any_yes(_any_records(household, source), source, year)
    if "builtin" in source:
        value = builtin_value(household, source["builtin"], year)
        return map_value(value, spec) if "map" in spec else value
    if "count" in source:
        if source["count"] == "people":
            return max(1, len(people))
        group = "spm_units" if source["count"] == "spm_unit.members" else "tax_units"
        unit = _first(household.get(group))
        members = [m for m in unit["members"] if isinstance(m, str)] if isinstance(unit, dict) and isinstance(unit.get("members"), list) else None
        return len(members or []) or len(people) or 1
    annual = 0
    for record in _sum_records(household, source):
        for name in source["sum"]:
            annual += annual_value((record or {}).get(name), year)
    return apply_period(annual, spec)


def derive_person_input(person: dict, spec: dict[str, Any], year: str) -> Any:
    source = spec["from"]
    person = short_texts(person)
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
    return apply_period(annual_value(periods, year), spec)


def extract_facts(household: dict, inputs: dict[str, dict[str, Any]], year: str) -> dict[str, Any]:
    household = short_household(household)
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
    if case["kind"] == "map":
        return uncounted_any(case, case.get("entities"))
    try:
        if case["kind"] == "unit":
            return extract_facts(case["household"], case["inputs"], case["year"])
        return {name: derive_person_input(case["person"], spec, case["year"]) for name, spec in case["inputs"].items()}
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
    if (slot := uncounted_any(doc)) is not None:
        out.append(("error", "uncounted-any", f"{base} inputs",
                    f"{slot} reads `any`: a personal source with `any` needs people whom `household_size` counts from the unit's members"))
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
