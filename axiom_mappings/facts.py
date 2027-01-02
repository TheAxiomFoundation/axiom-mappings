"""The ``facts`` profile: axiom-api's serving-map grammar, and a reference interpreter for it.

A facts binding reads a PolicyEngine-shaped request (``people``, ``spm_units``, ``tax_units`` ... with
period-keyed values), never a simulation. Each input slot names where its value comes from:

    from: <field>                        a field of the first unit record carrying it (spm_units,
                                         households, tax_units, families, marital_units), or of each person
    from: {sum: [fields], scope: S}      summed over people / tax_unit.members (by the year only those of them who
                                         file, once the request settles who does), or one unit record, or
                                         the first SPM unit's record and its members (spm_unit+members)
          parts: {field: [fields]}       what adds up to a field, and to its parts in turn. They count where a
                                         record doesn't state the field, and never beside it
          or: {field: field}             in an annual sum, a fallback on the same record when the first field has no
                                         amount for the year (zero counts). For monthly amounts another member must
                                         state the first field and the unit must leave it unstated
          where: {any, ages, amounts}    only the amounts of the people for whom one of these fields says yes, by the
                                         month alone, and with a scope that has people
    from: {first: [field | sum, ...]}    the first alternative the household sends a value for the year
                                         or the month for (sent as null, or only for another one, does not count);
                                         when it sends none, the last alternative
    from: {any: [fields], scope: S}      whether one of the fields says yes: true, or an amount above 0. False
                                         where one is answered and none says yes; without an
                                         answer the input is not set. Of each person for a person's input.
                                         As a text it takes an amount as everywhere else, true, false,
                                         yes and no. An amount below 1e-28 counts as 0. A personal source
                                         with `any` needs a count that comes from the unit's members
          amounts: [fields]              those that hold an amount: true and yes can't be read there
          not_enough: {any, asks, says}  what the answer says where one of these fields says yes for a person, the
                                         source doesn't, and nothing that it asks for is answered with yes or no.
                                         answered_by: {field: [fields]}: an amount in one of them, 0 too, says it instead
          agree: true | [[fields]]       true: no amount of a month may be another than the year's, also beside another
                                         field's yes. With lists, neither may a field that says something else than the others of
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
    between: {reason, states: {jurisdiction: {name, above, below, amount, law}}}
                                         States that take off a standard amount which their package doesn't know: a month's
                                         costs between the two edges leave the input open
    if_needed: true                      axiom-api hands it on only where a result that is asked for reads it, and not as
                                         0 or as no: the rules take that where nothing is sent

**One table.** ``at_door`` makes one table of the request for each asked month, and everything after it reads that alone.
It holds what each field says there: the month's own value, else the year's; of an amount what the month's comes to in a
year, in whole cents. A question for the year is one for January. For the questions of SNAP ``monthly_age`` is an ``age``,
too, and what is stated for the month goes before the year, and a person's own before the unit's. A group that has nobody of
the SPM unit in it isn't there, and what a unit of one person states of its members is that person's. A map by the year,
such as the income tax's, reads the whole year's amounts, and its own values in the same way.

**What stays open.** A field can be stated for other months only, say one thing for the month and another for the year,
be below 0 or unreadable, not add up with its parts, or stand on the unit and on a member, or on a group that has somebody
outside the unit in it. Then nobody has said what it is, and a
result that reads it has no value. So do the builtins where the request doesn't settle who files the tax return. The same
goes for what ``unclear`` lists, a field of the unit for each of its members:

    unclear: [{any: [fields], scope: S, reason}]     one of the fields says something other than 0 and no. The reason is a
                                         whole sentence and what to send, and where; {field} stands for the fields
        when: false | {not: value}       it says no, or anything but the value. With ``of: [values]`` one of these, and
                                         another text can't be read
        above: amount                    only above it, for something that the unit has and not gets, such as savings.
                                         together: true: what the fields and the members have together
        from: age, under: age            only from the one age on and under the other. Without an age it's 40
        with_others: true                only in a unit with more than one member
        beside: [fields], ages           only beside a yes of another field
        beside_no: [fields]              only beside a no of the unit to one of these
        unless: {field: yes or no}       not where one of these says this
        unless_stated: [fields]          not where one of these is stated, as 0 too: it says what counts
        unless_yes: [fields]             not where one of these says yes
        unless_income: [inputs]          not where one of these inputs of the map has an amount above 0, or each has one
        unless_sent: [totals]            not where all of these totals are sent
        inside: [fields]                 not where one of these is stated and at least as much: it's in there
        about: [fields]                  the fields whose inputs it leaves open, where the keys above don't say it, or a
                                         variable of the map: what the variable itself comes from
        former: true                     names that PolicyEngine doesn't have, and callers send: of earlier versions, or their own

An answer counts only where the calculation reads its field. An amount or a yes that stands somewhere else, and nowhere
right, leaves open what would read it.

``remarks: [{jurisdiction, any, scope, about: [inputs], says}]`` are sentences that axiom-api adds where one of the fields
says yes, for a result that reads one of the inputs.

A map with ``reviewed`` is closed: an amount in any other field of a member or of the unit leaves its results without a
value. ``reviewed`` is a list of what somebody has checked and that changes nothing:

    reviewed: {group: {why, law, names: [fields]}}

``open_fields`` finds all of it, and names the fields.

The interpreter below is a port of axiom-api's ``src/household-compat.ts``, function by function; each names its
counterpart. ``conformance/facts.json`` holds cases with their expected values, and axiom-api runs the same file, so the
two stay one semantics.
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
    return isinstance(src, dict) and set(src) <= {"sum", "scope", "parts", "or", "where"} and _names(src.get("sum"))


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
    if "or" in src and (not isinstance(src["or"], dict) or not src["or"] or not set(src["or"]) <= set(src["sum"]) or not all(isinstance(v, str) for v in src["or"].values())):
        out.append(f"{where}: `or` gives a field for one that the sum adds")
    if "where" in src:
        if not _is_any(src["where"]) or set(src["where"]) - {"any", "ages", "amounts"}:
            out.append(f"{where}: `where` has `any`, and can have `ages` and `amounts`")
        elif src.get("scope", "people") not in ("people", "tax_unit.members", "spm_unit+members"):
            out.append(f"{where}: `where` needs a scope that has people")
        else:
            out += _source_errors(src["where"], f"{where} where")
    if "amounts" in src and (not _names(src["amounts"]) or not set(src["amounts"]) <= set(src["any"])):
        out.append(f"{where}: `amounts` lists some of the `any` fields")
    if "not_enough" in src:
        more = src["not_enough"]
        instead = more.get("answered_by", {"": [""]}) if isinstance(more, dict) else None
        if not isinstance(instead, dict) or not instead or not all(_names(names) for names in instead.values()):
            out.append(f"{where}: `answered_by` lists fields for a field")
        if not isinstance(more, dict) or set(more) - {"answered_by"} != {"any", "asks", "says"} or not _names(more["any"]) or not _names(more["asks"]) or not isinstance(more["says"], str):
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
                "unless_sent", "inside", "about", "with_others", "former", "together", "beside_no", "unless_yes"}


def unclear_errors(fact: Any, where: str) -> list[str]:
    if not isinstance(fact, dict) or not _names(fact.get("any")) or not isinstance(fact.get("reason"), str) or not fact["reason"]:
        return [f"{where}: an unclear fact lists fields in `any` and gives a `reason`"]
    out = _source_errors(fact, where)
    if unknown := set(fact) - UNCLEAR_KEYS:
        out.append(f"{where}: unknown keys {sorted(unknown)}")
    out += [f"{where}: `{key}` is a number" for key in ("above", "from", "under") if key in fact and _number(fact[key]) is None]
    when, unless = fact.get("when", False), fact.get("unless", {"": True})
    if when is not False and not (isinstance(when, dict) and set(when) - {"of"} == {"not"} and isinstance(when["not"], str) and _names(when.get("of", ["one"]))):
        out.append(f"{where}: `when` is false or {{not: a text}}, and can list the other texts in `of`")
    if "together" in fact and "above" not in fact:
        out.append(f"{where}: `together` without `above`")
    out += [f"{where}: `{key}` is true" for key in ("with_others", "former", "together") if fact.get(key, True) is not True]
    if not isinstance(unless, dict) or not unless or not all(isinstance(v, bool) for v in unless.values()):
        out.append(f"{where}: `unless` gives true or false for a field")
    if "ages" in fact and "beside" not in fact:
        out.append(f"{where}: `ages` without `beside`")
    return out + [f"{where}: `{key}` lists fields" for key in ("beside", "beside_no", "unless_stated", "unless_yes", "unless_income", "unless_sent", "inside", "about") if key in fact and not _names(fact[key])]


def grammar_errors(spec: Any, where: str) -> list[str]:
    if not isinstance(spec, dict) or "from" not in spec:
        return [f"{where}: a facts input is an object with `from`"]
    out = []
    unknown = set(spec) - {"from", "period", "round", "map", "map_default", "notes", "unless_sent", "if_needed", "above_0", "stated_as", "with", "between"}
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
        if beside := sorted(set(spec) & {"period", "round", "map_default"}):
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
    if "between" in spec:
        table = spec["between"] if isinstance(spec["between"], dict) else {}
        states = table.get("states") if isinstance(table.get("states"), dict) else {}
        if spec.get("period") != "monthly-from-annual" or set(table) != {"reason", "states"} or not isinstance(table["reason"], str) or not states or not all(
                isinstance(one, dict) and set(one) == {"name", "above", "below", "amount", "law"} and one["above"] + one["amount"] == one["below"] for one in states.values()):
            out.append(f"{where}: `between` gives a `reason` and by State `name`, `law`, `amount` and its edges: from `above` + `amount` on the costs are more")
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
        return [(name, src.get("scope", "people")) for name in (*src["sum"], *parts, *(src.get("or") or {}).values(), *(src.get("where") or {}).get("any", []))]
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
    return _read_by(spec)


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
    text stays as it is, and a request that has one is refused."""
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
    values for one period are refused, and so is a period that is none."""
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
            if not PERIOD.fullmatch(period):
                raise ValueError(f"We can't read the period `{text}` of `{name}`. Use a year, such as 2026 or year:2026, or a month, such as 2026-03 or month:2026-03.")
            texts.setdefault(period, text)
            values[period] = value
        out[name] = values
    return out


def member_name(one: Any) -> Any:
    """A client may send a name such as 2 as a number. Any other number is no name: languages write 0.00001 in different
    ways, and a reader of JSON may have changed a very large one."""
    return str(int(one)) if type(one) in (int, float) and abs(one) < 2 ** 53 and one == int(one) else one


def short_household(household: dict) -> dict:
    out = {}
    for group, records in household.items():
        out[group] = {}
        for i, record in _in_order(records).items():
            if isinstance(record, dict) and isinstance(record.get("members"), list):
                record = {**record, "members": [member_name(one) for one in record["members"]]}
                if any(not isinstance(one, str) for one in record["members"]):
                    raise ValueError(f"`{group}.{i}.members` has a name that isn't a text. Write each as the request names the person, such as \"1\".")
            out[group][i] = short_texts(record)
    return out


def _first(group: Any) -> Any:
    return next(iter(_in_order(group).values()), None)


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value if math.isfinite(value) else None


def _js_round(value: float) -> float:
    return math.floor(value + 0.5)  # Math.round: halves go up


BOOLEAN_WORDS = {"true": True, "yes": True, "false": False, "no": False}
LARGEST = 7.9e28  # the rules engine holds decimals up to just above this (readNumber)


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


def _plain_boolean(value: Any) -> bool | None:
    """What a value plainly says as true or false (plainBoolean)."""
    if isinstance(value, (bool, int, float)):
        return value != 0
    if not isinstance(value, str):
        return None
    number = _amount(value)
    return number != 0 if number is not None else BOOLEAN_WORDS.get(value.strip(BLANKS).lower())


def _yes_or_amount(value: Any) -> bool | None:
    """An amount says yes above 0, true and false say what they are, and anything else says nothing (yesOrAmount)."""
    amount = _amount(value)
    return amount > 0 if amount is not None else _plain_boolean(value) if isinstance(value, (bool, str)) else None


def _is_no(value: Any) -> bool:
    """A plain no, which is no amount (isNo)."""
    return _amount(value) is None and isinstance(value, (bool, str)) and _plain_boolean(value) is False


class Asked(NamedTuple):
    """The month that a request is worked out for. ``yearly``: for a map whose results are for a year, such as the
    income tax; an age is the year's there."""
    year: str
    month: str
    yearly: bool = False


def asked_for(year: str, periods: list[str] | None = None, doc: dict[str, Any] | None = None) -> list[Asked]:
    """Every month that is asked for, each once (askedFor). A question for the year is one for January: axiom-api answers
    it with January's amount times twelve. A map by the year takes the year's amounts for each of them, and the month's own
    facts where none is stated for the year."""
    variables = (doc or {}).get("variables")
    yearly = variables is not None and not any(v.get("period") == "annualize-monthly" for v in variables.values())
    months = [p if PERIOD.fullmatch(p) and len(p) > 4 else f"{year}-01" for p in periods or [year]]
    return [Asked(year, month, yearly) for month in dict.fromkeys(months)]


PERIOD = re.compile(r"[0-9]{4}(-(0[1-9]|1[0-2]))?")


class Said(NamedTuple):
    """What a field says for the asked month. It's worked out once, at the door: everything after it reads this alone,
    and no period (Said)."""
    sent: Any  # the month's own value, else the year's
    amount: float | str | None  # what the month's comes to in a year, in whole cents; "two" where the year's differs, "elsewhere" for other months only
    annual: float | None  # the dollars of the whole year, for what goes by the year: its own, else what its months add up to
    others: list[Any]  # without a value for the month: those for the other months of the year, or of no period
    value: Any  # for what is taken as it stands: also one for another month or, where this year has none, for another year
    ages: tuple[float, float] | None = None  # of an age: the youngest and the oldest that somebody can be in the month
    open: str | None = None  # why it stays open where the two differ, if not for another month


class Record(NamedTuple):
    """A record of the request with what its fields say, and the members that it names, each once."""
    members: list[str] | None
    says: dict[str, Said]


Plain = dict[str, dict[str, Record]]


FLAG = re.compile(r"^(is|has|receives|meets|in|household_has)_|_student$|_lives_in_|_eligible(_|$)")  # a field that takes yes or no (isFlag)


def _is_near(one: float, other: float, times: int = 1) -> bool:
    """Whether two amounts by the year are one: two texts that were rounded to a cent a month differ by less than half a
    cent, so by less than 6 cents a year (isNear)."""
    return abs(one - other) < 6 * times


def _cents(value: Any, times: int, money: bool) -> float | str | None:
    """The amount in whole cents, None for a no, and "unreadable" for what is no amount. A yes is one where the field takes
    an amount alone, and elsewhere an answer."""
    amount = _amount(value)
    return None if value is None or _is_no(value) or not money and amount is None and _plain_boolean(value) is not None else "unreadable" if amount is None else float(_js_round(amount * times))


def _added(numbers: list[float]) -> float:
    """A sum as JavaScript has it, one after the other. Python's own ``sum`` makes up for the rests."""
    total = 0.0
    for number in numbers:
        total += number
    return total


def _is_blank(value: Any) -> bool:
    """Whether a value has nothing in it: a blank text, an empty list or an empty record (isBlank)."""
    return not value.strip(BLANKS) if isinstance(value, str) else isinstance(value, list | dict) and not value


def _say(periods: Any, asked: Asked, money: bool = False, flag: bool = False) -> Said | None:
    """What a field says for the asked month. None says nothing, and neither does a blank, which forms send for a field
    that nobody has filled in. ``money``: the field takes an amount alone, so a no says nothing either. ``flag``: it takes
    yes or no, so the month's own holds in every form, 1 and 0 too. An empty list is a field without periods, as ``{}``
    is (say)."""
    record = periods if isinstance(periods, dict) else {}

    def is_stated(value: Any) -> bool:
        return value is not None and (asked.yearly or not (_is_blank(value) or money and _is_no(value)))

    stated, without = {k: v for k, v in _in_order(record).items() if is_stated(v)}, [] if isinstance(periods, dict) or periods == [] or not is_stated(periods) else [periods]
    if not stated and not without:
        return None
    months, year = [v for k, v in stated.items() if k.startswith(f"{asked.year}-")], stated.get(asked.year)
    own = None if asked.yearly else stated.get(asked.month)
    sent = year if own is None else own
    others = [*months, *without] if sent is None else []
    mine, of_year, whole = _cents(own, 1200, money), None if flag and own is not None else _cents(year, 100, money), _amount(year)
    numbers = [number for number in map(_amount, months) if number is not None]
    if mine is None:
        amount = of_year if of_year is not None else "elsewhere" if any((money or _amount(one) is not None) and _amount(one) != 0 for one in others) else None
    else:
        amount = "two" if not isinstance(mine, str) and isinstance(of_year, float) and not _is_near(mine, of_year) else mine
    annual = whole if whole is not None else _added(numbers) * (12 if len(numbers) == 1 else 1) if numbers else None
    value = next((v for v in (own, year, stated.get(asked.month), *months, *stated.values()) if v is not None), None)
    return Said(sent, amount, annual, others, value)


def _months_of(period: str) -> tuple[int, int]:
    """A period's first month and the one after its last, counted from the year 0."""
    first = int(period[:4]) * 12 + (int(period[5:7]) - 1 if len(period) > 4 else 0)
    return first, first + (1 if len(period) > 4 else 12)


AGE_NAMES = ("age", "monthly_age")  # PolicyEngine has the age under two names


def _ages_of(stated: list[Any], asked: Asked) -> tuple[float, float]:
    """The ages that somebody can have in the asked month by what is stated for other periods. 5 in January is no 60 in
    March, and a text that nobody can read leaves every age (agesOf)."""
    ages = [(k, age) for one in stated if isinstance(one, dict) for k, v in one.items() if PERIOD.fullmatch(k) and (age := _amount(v)) is not None]
    if not ages:
        return -math.inf, math.inf
    begin, after = _months_of(asked.month)
    low = max(age + (begin - _months_of(k)[1]) // 12 for k, age in ages)
    high = min(age - (_months_of(k)[0] - after) // 12 for k, age in ages)
    return (-math.inf, math.inf) if low > high else (low, high)


def _age_of(own: Any, unit: Any, asked: Asked) -> Said | None:
    """Somebody's age for the questions of SNAP: what is stated for the month goes before what is stated for the year, and
    the person's own before what a unit says of its only member. Two different ages for the same time leave both. The year
    of birth alone leaves every age (ageOf)."""
    records = [one for one in (own, unit) if isinstance(one, dict)]
    said = [[(one, record[name]) for name in AGE_NAMES if name in record and (one := _say(record[name], asked)) is not None] for record in records]
    for period in (asked.month, asked.year):
        for each in said:
            stated = [(one, periods[period]) for one, periods in each if isinstance(periods, dict) and periods.get(period) is not None and not _is_blank(periods[period])]
            readable = [(one, value, age) for one, value in stated if (age := _amount(value)) is not None]
            if not stated:
                continue
            (one, value), ages = (readable or stated)[0][:2], [age for *_, age in readable]
            return one._replace(sent=value, value=value, ages=(min(ages), max(ages)) if ages else None, open="two ages" if len(set(ages)) > 1 else None)
    for each in said:
        for one, periods in each:
            if isinstance(periods, dict):
                return one._replace(ages=_ages_of([periods for _, periods in each], asked))
    if any((born := _say(record.get("birth_year"), asked)) is not None and (born.sent is not None or isinstance(record["birth_year"], dict)) for record in records):
        return Said(None, None, None, [], None, (-math.inf, math.inf), "birth year")
    return None


def at_door(household: dict, doc: dict[str, Any], asked: Asked) -> Plain:
    """The household for one asked month: each field with what it says there. Everything after this reads the table alone
    (atDoor)."""
    plain, named, money, household = {}, _named(doc), _amounts(doc), short_household(household)

    def names_of(record: Any) -> list[str] | None:
        members = record.get("members") if isinstance(record, dict) else None
        return list(dict.fromkeys(members)) if isinstance(members, list) else None

    # What a group states that nobody of the calculated unit is in is somebody else's.
    ours = None if asked.yearly else names_of(_first(household.get("spm_units")))
    checked = {*(doc.get("variables") or {}), *(name for group in (doc.get("reviewed") or {}).values() for name in group["names"])}
    for group, records in household.items():
        plain[group] = {}
        for i, record in records.items():
            members, says = names_of(record), {}
            # One that names somebody whom ``people`` doesn't have could be ours under another spelling.
            if group not in ("people", "spm_units") and ours and members is not None \
                    and not any(one in ours or one not in (household.get("people") or {}) for one in members):
                continue
            for name, periods in (record or {}).items():
                # A field that nobody has looked at stands here too. One that changes nothing doesn't.
                if name == "members" or (doc.get("reviewed") and name not in named and (name in checked or group not in ("people", "spm_units"))):
                    continue
                if (said := _say(periods, asked, name in money, FLAG.search(name) is not None)) is not None:
                    says[name] = said
            plain[group][i] = Record(members, says)
    if asked.yearly:
        return plain
    # A unit of one person is that person.
    unit, members = _first(plain.get("spm_units")), _spm_unit_members(plain)
    only = members[0] if unit and len(members) == 1 and (unit.members is None or len(unit.members) == 1) else None
    for i, person in (plain.get("people") or {}).items():
        age = _age_of(household["people"][i], _first(household["spm_units"]) if person is only else None, asked)
        for one in [person, *([unit] if person is only else [])]:
            for name in (*AGE_NAMES, "birth_year"):
                one.says.pop(name, None)
        if age:
            person.says["age"] = age
    if only:
        for name in _shared(doc):
            if name in unit.says and name not in members[0].says:
                members[0].says[name] = unit.says.pop(name)
    return plain


def _at(record: Record | None, name: str) -> Said | None:
    return record.says.get(name) if record else None


def _read_as(said: Said | None, of: Any, counts: Any) -> Any:
    """A value as ``of`` reads it, and "unreadable" where it can't. Where only another month has one that counts, or that
    can't be read, nobody has said what this month's is (readAs)."""
    if said is None:
        return None
    if said.sent is not None:
        return "unreadable" if (value := of(said.sent)) is None else value
    return "elsewhere" if any((value := of(one)) is None or counts(value) for one in said.others) else None


def _answer_of(said: Said | None) -> bool | str | None:
    return _read_as(said, _yes_or_amount, bool)


def _is_unread(said: Said | None) -> bool:
    return said is not None and said.sent is not None and _amount(said.sent) is None


def _age_in(said: Said | None, lowest: float = 0, below: float = math.inf) -> bool | str | None:
    """Whether somebody is from the one age on and under the other. None without an age (ageIn)."""
    if said is None or said.ages is None:
        return "unreadable" if _is_unread(said) else None
    low, high = said.ages
    if low >= lowest and high < below:
        return True
    return False if high < lowest or low >= below else said.open or "elsewhere"


Amount = tuple[float | None, list[dict[str, Any]]]  # by the year, None where nothing is stated; and what stays open


def _open(field: str, why: str) -> dict[str, Any]:
    return {"field": field, "why": why}


def _together(amounts: list[Amount]) -> Amount:
    values = [value for value, _ in amounts if value is not None]
    return (sum(values) if values else None), [one for _, found in amounts for one in found]


def _amount_of(record: Record | None, name: str, parts: dict[str, list[str]] | None = None) -> Amount:
    """What a record says of a field: the field itself or, where it isn't stated, its parts. Where it states both, they
    have to add up, and each has to be readable (amountOf)."""
    own = said.amount if (said := _at(record, name)) else None
    below = [_amount_of(record, part, parts) for part in (parts or {}).get(name, [])]
    value, found = _together(below)
    if own is None:
        return value, found
    if isinstance(own, str):
        return None, [_open(name, own)]
    if own < 0:
        return None, [_open(name, "below 0")]
    if wrong := [one for one in found if one["why"] != "elsewhere"]:
        return None, wrong
    if value is None or _is_near(value, own, len(below) + 1):
        return own, []
    if value > own:
        return None, [_open(name, "less than its parts")]
    # One part alone is never said to be the whole: tips are a part of the wages.
    return (None, [_open(name, "more than its parts")]) if len(below) > 1 and all(part is not None for part, _ in below) else (own, [])


def _sum_of(household: Plain, source: dict[str, Any]) -> Amount:
    """A sum over its records. PolicyEngine has each field on one kind of record. So where the unit and a member both
    state one, a 0 included, nobody has said which counts (sumOf)."""
    if source.get("where"):
        return _sum_where(household, source)
    records, other = _sum_records(household, source), source.get("or", {})
    unit = records[0] if source.get("scope") == "spm_unit+members" else None

    def states(record: Record | None, name: str) -> bool:
        return (said := _at(record, name)) is not None and said.amount is not None

    def instead(record: Record | None, name: str) -> str:
        # Another field stands in for a member who doesn't state this one, where another member does.
        return other[name] if name in other and record is not unit and not states(record, name) and not states(unit, name) and any(states(one, name) for one in records) else name

    amounts = [[_amount_of(record, instead(record, name), source.get("parts")) for name in source["sum"]] for record in records]
    twice = []
    if source.get("scope") == "spm_unit+members":
        for i, name in enumerate(source["sum"]):
            unit, *members = [own[i][0] for own in amounts]
            if unit is not None and any(v is not None for v in members) and any(v for v in (unit, *members)):
                twice.append(name)
    value, found = _together([one for own in amounts for one in own])
    return value, found + [_open(name, "twice") for name in twice]


def _sum_where(household: Plain, source: dict[str, Any]) -> Amount:
    """The amounts of the people for whom ``where`` says yes. Where that stays open, so does the sum. Whose an amount of
    the unit is, nobody has said (sumWhere)."""
    everybody, records, amounts = list((household.get("people") or {}).values()), _sum_records(household, source), []
    says = {id(r): _any_of([r], source["where"]) for r in records if any(r is person for person in everybody)}

    def its_names(record: Record, field: str) -> list[str]:
        # The field, or its parts where the record states those alone.
        parts, said = [one for part in source.get("parts", {}).get(field, []) for one in its_names(record, part)], _at(record, field)
        return parts if parts and (said is None or said.amount is None) else [field] if said else []

    for record in records:
        each = [(name, _amount_of(record, name, source.get("parts"))) for name in source["sum"]]
        stated, (yes, left) = [name for name, (value, found) in each if value or found], says.get(id(record), (None, None))
        if not stated or yes:
            amounts.append(_together([one for _, one in each]))
        elif left is not None:
            amounts.append((None, left))
        else:
            amounts.append((None, [_open(one, "of the unit") for name in stated for one in its_names(record, name)] if any(y or o for y, o in says.values()) else []))
    return _together(amounts)


def _total_of(household: Plain, name: str) -> Amount:
    """A total of the unit, such as ``snap_earned_income``: its own, else that of the one other group that states it. One
    of a group that has somebody else in it, too, isn't the unit's alone, and nobody has said whether two of them are to
    be added up (totalOf)."""
    unit = _first(household.get("spm_units"))
    groups = [unit, *(record for group in UNIT_GROUPS[1:] for record in (household.get(group) or {}).values())]
    stated = [record for record in groups if (said := _at(record, name)) and said.amount is not None]
    if stated and stated[0] is unit:
        return _amount_of(unit, name)
    if len(stated) > 1 and any(one.says[name].amount != 0 for one in stated):
        return None, [_open(name, "of several groups")]
    record = stated[0] if stated else None
    if record and any(one not in _names_of_unit(household) for one in record.members or []):
        return None, [_open(name, "of others")]
    return _amount_of(record, name)


def _monthly_amount(household: Plain, source: Any) -> Amount:
    """What a monthly input reads: a field, a sum, or the first of several that is stated for the asked month
    (monthlyAmount)."""
    if isinstance(source, str):
        return _total_of(household, source)
    if "sum" in source:
        return _sum_of(household, source)
    found = [_monthly_amount(household, alternative) for alternative in source["first"]]
    return next((one for one in found if one[0] is not None or one[1]), (None, []))


def _is_monthly(spec: dict[str, Any]) -> bool:
    source = spec["from"]
    return spec.get("period") == "monthly-from-annual" and "map" not in spec and (isinstance(source, str) or "sum" in source or "first" in source)


def _amount_for(household: Plain, spec: dict[str, Any]) -> Amount | None:
    """What an input reads as an amount for one month, and what it leaves open; None for any other input. What the unit has
    and not gets (``stock``) is taken as it stands. Whether one that can't be read matters, axiom-api's calculation says
    (amountFor)."""
    if spec.get("period") != "stock":
        return _monthly_amount(household, spec["from"]) if _is_monthly(spec) else None
    stock = _read_as(_at(_first(household.get("spm_units")), spec["from"]), _amount, bool)
    if stock is None or stock == "unreadable":
        return None, []
    why = stock if isinstance(stock, str) else "below 0" if stock < 0 else None
    return (None, [_open(spec["from"], why)]) if why else (float(_js_round(stock * 1200)), [])


def _is_above_0(household: Plain, spec: dict[str, Any], amount: Amount) -> tuple[bool | None, list[dict[str, Any]]]:
    """Whether an amount is above 0, or what the caller states of it. Two different answers leave it open (isAbove0)."""
    (value, found), field = amount, spec.get("stated_as")
    yes = None if value is None or found else value > 0
    said = _answer_of(_at(_first(household.get("spm_units")), field)) if field else None
    if said is None or (said == "elsewhere" and yes is not None):
        return yes, found
    if isinstance(said, str):
        return None, [*found, _open(field, said)]
    if yes is None or yes == said:
        return said, found
    # The field that has the amount, and the one that goes before it.
    every, names = spec["from"]["first"] if isinstance(spec["from"], dict) and "first" in spec["from"] else [spec["from"]], []
    for one in every:
        if _monthly_amount(household, one)[0] is not None:
            records = [_first_record_with(household, one)] if isinstance(one, str) else _sum_records(household, one)
            names += [name for name in _read_by({"from": one}) if any(isinstance(own.amount, float) and (own.amount > 0) is yes for record in records if (own := _at(record, name)))]
    before = _read_by({"from": every[0]})[0]
    return None, [*found, _open(field, f"`{names[0]}` says otherwise about the same cost" + (". State one of them" if names[0] == before else f". State `{before}` instead"))]


def is_not_enough(person: dict, spec: dict[str, Any], asked: Asked | str) -> bool:
    """Whether somebody states something that isn't enough for a yes, and nobody has answered what would settle it with yes
    or no. An amount of $0 is no such answer (isNotEnough)."""
    source, person = spec["from"], at_door({"people": {"one": person}}, {}, _month(asked))["people"]["one"]
    more = source.get("not_enough") if isinstance(source, dict) else None
    if more is None:
        return False
    told = [name for name in more["any"] if any((said := _at(person, one)) is not None and isinstance(said.amount, (int, float)) for one in more.get("answered_by", {}).get(name, []))]
    return not _any_of([person], source)[0] and _any_of([person], {"any": [name for name in more["any"] if name not in told]})[0] is True \
        and all(isinstance(_answer_of(said := _at(person, name)), (str, type(None))) or _amount(said.sent) is not None for name in more["asks"])


def _any_of(records: list[Record | None], source: dict[str, Any]) -> tuple[bool | None, list[dict[str, Any]]]:
    """What the fields of an ``any`` say for the asked month. A yes settles it; without one, a field that isn't stated for
    it, or that has a value which can't be read, leaves it open. So does an amount of one cost that isn't the same for the
    month and the year (anyOf)."""
    answers, found = [], []
    for record in records:
        for name in source["any"]:
            own, field, bounds = _at(record, name), name, (source.get("ages") or {}).get(name)
            money = own.amount if own else None
            if name in source.get("amounts", []):
                stated = money > 0 if isinstance(money, (int, float)) else money
            else:
                stated = "two" if source.get("agree") and money == "two" else _answer_of(own)
            if stated is None and bounds:
                field, age = "age", _at(record, "age")
                stated = _age_in(age, bounds.get("from", 0), bounds.get("below", math.inf))
            if isinstance(stated, str):
                found.append(_open(field, stated))
            elif stated is not None:
                answers.append((field, stated))
    yes, agree = any(said for _, said in answers) if answers else None, source.get("agree")
    if yes:
        found = [one for one in found if agree and one["why"] in ("two", "elsewhere")]
    return yes, found + ([one for names in agree for one in _agreed(answers, names)[1]] if isinstance(agree, list) else [])


def _agreed(answers: list[tuple[str, bool]], names: list[Any]) -> tuple[tuple[str, bool] | None, list[dict[str, Any]]]:
    """What the fields of one cost say together, and which of them says something else than another. A list in the list is
    a part of the cost (agreed)."""
    own = [(name, any(said)) for name in names if isinstance(name, str) and (said := [yes for field, yes in answers if field == name])]
    parts = [_agreed(answers, part) for part in names if not isinstance(part, str)]
    yes, no = next((one for one in own if one[1]), None), next((one for one in own if not one[1]), None)
    part = next((said for said, _ in parts if said and said[1]), None)
    # One part alone is never said to be the whole.
    none = parts[0][0] if len(parts) > 1 and all(said and not said[1] for said, _ in parts) else None
    found = [one for _, more in parts for one in more]
    against = (no, yes or part) if no and (yes or part) else (none, yes) if yes and none else None
    if against:
        found.append(_open(against[0][0], f"`{against[1][0]}` says otherwise about the same cost. State one of them"))
    return yes or no or part or none, found


def _place_of(household: Plain, spec: dict[str, Any]) -> bool | None:
    """Where the unit lives, by the map. None where that stays open: nobody says it, the map doesn't have it, or two
    households differ (placeOf)."""
    source, said = spec["from"], []
    for home in _homes_of(household):
        sent = {name: one.sent for name, one in home.says.items() if one.sent is not None}
        value = next((sent[name] for name in source["place"] if name in sent), None)
        if value is not None:
            said.append(None if isinstance(value, bool) or not isinstance(value, (str, int, float)) else spec["map"].get(_js_string(value).upper()))
        else:
            flag = sent.get(source.get("flag"))
            said.append(_plain_boolean(flag) if _amount(flag) is None and isinstance(flag, (bool, str)) else None)
    return said[0] if said and all(value is said[0] for value in said) else None


def _unit_input(household: Plain, inputs: dict[str, dict[str, Any]], spec: dict[str, Any]) -> Any:
    """What an input of the unit is, where the map hands it on at all: ``with`` (unitInput)."""
    if "with" in spec and not any(_of_unit(household, inputs[name]) is True for name in spec["with"]):
        return None
    return _of_unit(household, spec)


def is_remarked(household: dict, remark: dict[str, Any], asked: Asked | str) -> bool:
    """Whether a remark holds for the asked month (isRemarked)."""
    plain = at_door(household, {}, _month(asked))
    return _any_of(_any_records(plain, remark), remark)[0] is True


def _of_nobody(household: Plain, source: dict[str, Any]) -> list[dict[str, Any]]:
    """What the people's own fields say where the SPM unit doesn't name its members. Nobody knows whether a yes of
    theirs counts, so it leaves the answer open. So does a yes of the unit to what one of several members is (ofNobody)."""
    if source.get("scope") != "spm_unit+members":
        return []
    if (unit := _first(household.get("spm_units"))) and unit.members:
        def says(record: Record | None, name: str) -> bool | None:
            return _any_of([record], {"any": [name], "amounts": source.get("amounts", [])})[0]

        # Of the only member the unit says it again, or something else.
        members = _spm_unit_members(household)
        alone = members[0] if len(unit.members) == 1 and len(members) == 1 else None
        return [_open(name, "twice" if alone else "of the unit") for name in source["any"]
                if source.get("ages") and says(unit, name) and not (alone and says(alone, name))]
    found = []
    for person in (household.get("people") or {}).values():
        for name in source["any"]:
            yes, left = _any_of([person], {**source, "any": [name]})
            own = _answer_of(_at(person, name)) is not None
            found += [_open(name if own else "age", "the SPM unit doesn't name its `members`, and it's about one of them. List them in the `members` of the SPM unit")] if yes else left
    return found


def _sends_all(household: Plain, names: list[str] | None) -> bool:
    """Whether the request sends all of these totals for the asked month (sendsAll)."""
    return names is not None and all(_total_of(household, name)[0] is not None for name in names)


AGE_WITHOUT_ONE = 40  # PolicyEngine's age of a person whose age the request doesn't have


class Place(NamedTuple):
    """Where the calculation reads a field: an answer counts there alone. ``total``: the unit's own, else that of the one
    other group that states it."""
    records: list[Record]
    kinds: set[str]
    total: bool


def _places_of(household: Plain, doc: dict[str, Any]) -> dict[str, Place]:
    """Of every field, the records in which the calculation reads it. The age and the place in the State have readers of
    their own (placesOf)."""
    places: dict[str, Place] = {}
    unit = _first(household.get("spm_units"))

    def add(names: Any, kinds: set[str], records: list[Record | None], total: bool = False) -> None:
        for name in names:
            known = places.get(name, Place([], set(), False))
            places[name] = Place([*known.records, *(one for one in records if one is not None and not any(one is other for other in known.records))], known.kinds | kinds, known.total or total)

    def in_scope(names: Any, source: dict[str, Any]) -> None:
        scope = source.get("scope")
        add(names, {"spm_unit": {"unit"}, "tax_unit": {"tax unit"}, "household": {"home"}, "spm_unit+members": {"unit", "person"}}.get(scope, {"person"}),
            list((household.get("tax_units") or {}).values()) if scope == "tax_unit" else _sum_records(household, source))

    groups = [unit, *(one for group in UNIT_GROUPS[1:] for one in (household.get(group) or {}).values())]
    for spec in (doc.get("inputs") or {}).values():
        for source in spec["from"]["first"] if isinstance(spec["from"], dict) and "first" in spec["from"] else [spec["from"]]:
            if isinstance(source, str):
                if spec.get("period") == "stock":
                    add([source], {"unit"}, [unit])
                elif _is_monthly(spec):
                    add([source], {"unit"}, groups, True)
            elif "sum" in source or "any" in source:
                more = source.get("not_enough") or {}
                in_scope([*_read_by({"from": source}), *more.get("any", []), *more.get("asks", [])], source)
        if "stated_as" in spec:
            add([spec["stated_as"]], {"unit"}, [unit])
    add(doc.get("overrides") or {}, {"unit"}, groups, True)
    for fact in [*(doc.get("unclear") or []), *(doc.get("remarks") or [])]:
        in_scope(fact["any"], fact)
    for name in (*AGE_NAMES, "birth_year"):
        places[name] = Place(_spm_unit_members(household), {"person"}, False)
    return places


def _is_said(said: Said | None) -> bool:
    """Whether a field has an answer or an amount for the month, 0 and no among them (isSaid)."""
    return said is not None and (isinstance(said.amount, (int, float)) or said.amount == "two" or isinstance(_answer_of(said), bool))


def _is_stated_at(places: dict[str, Place], name: str) -> bool:
    return name in places and any(_is_said(_at(one, name)) for one in places[name].records)


def _is_answered_at(places: dict[str, Place], name: str) -> bool:
    """The same of an age under each of its names: a person has one in the table. A year of birth says nothing beside it
    (isAnsweredAt)."""
    if name == "birth_year":
        return any(_at(one, "age") is not None for one in places[name].records)
    return _is_stated_at(places, "age" if name == "monthly_age" else name)


def _are_told(kinds: list[list[float | None]]) -> bool:
    """Whether the caller's own totals say what a question on incomes is about. One amount above 0 says what counts, and
    so does a 0 of each kind (areTold)."""
    numbers = [[value for value in values if value is not None] for values in kinds]
    return bool(numbers) and (any(value > 0 for values in numbers for value in values) or all(numbers))


def _is_told_by_totals(household: Plain, doc: dict[str, Any], fact: dict[str, Any]) -> bool:
    return _sends_all(household, fact.get("unless_sent")) or \
        _are_told([[_total_of(household, total)[0] for total in doc["inputs"][name].get("unless_sent", [])] for name in fact.get("unless_income", [])])


def _is_covered(household: Plain, doc: dict[str, Any], field: str) -> bool:
    """Whether the unit's own total, or an amount that goes before it, takes the place of a field for everything that
    reads it. Then it doesn't matter where the field stands (isCovered)."""
    members = _spm_unit_members(household)

    def is_the_units(name: str) -> bool:
        # What a unit of one person states is that person's.
        return any(_is_said(_at(one, name)) for one in [_first(household.get("spm_units")), *(members if len(members) == 1 else [])])

    def goes_before(spec: dict[str, Any]) -> bool:
        # Of several sources the first that is stated counts, and in one a field can only stand in for another.
        sources = spec["from"].get("first", []) if isinstance(spec["from"], dict) else []
        return bool(sources) and all(
            field not in _read_by({"from": one}) or any(_monthly_amount(household, earlier)[0] is not None for earlier in sources[:i])
            or isinstance(one, dict) and field not in one["sum"] and any(other == field and is_the_units(name) for name, other in one.get("or", {}).items())
            for i, one in enumerate(sources))

    readers = [spec for spec in (doc.get("inputs") or {}).values() if field in _read_by(spec)]
    facts = [fact for fact in doc.get("unclear") or [] if field in fact["any"]]
    return field not in (doc.get("overrides") or {}) and bool(readers or facts) \
        and all(_sends_all(household, spec.get("unless_sent")) or goes_before(spec) for spec in readers) \
        and all(_is_told_by_totals(household, doc, fact) or any(map(is_the_units, fact.get("unless_stated", []))) for fact in facts)


def _worth(record: Record | None, name: str) -> float:
    """What a record says that somebody owns, in whole cents (worthOf)."""
    return max(0, _js_round(((_amount(said.sent) if (said := _at(record, name)) else None) or 0) * 100))


def _misplaced(household: Plain, doc: dict[str, Any], places: dict[str, Place]) -> list[dict[str, Any]]:
    """The amounts and the yeses that stand where nothing reads them, and nowhere else (misplaced)."""
    if not doc.get("reviewed"):
        return []
    # A status is no amount, and what the household owns matters above a limit: a balance, so one for the year is the
    # month's, and what several people have is added up.
    other = {name for fact in doc.get("unclear") or [] if fact.get("when", True) is not True or "above" in fact for name in fact["any"]}
    found, unit = [], _first(household.get("spm_units"))
    groups = [one for group, records in household.items() if group not in ("people", "spm_units") for one in records.values()]
    records = [unit, *_spm_unit_members(household), *groups]
    for record in records:
        for name, said in (record.says if record else {}).items():
            place = places.get(name)
            if place is None or name in other or any(record is one for one in place.records) or _is_answered_at(places, name) or _is_covered(household, doc, name):
                continue
            limit = next((fact["above"] for fact in doc.get("unclear") or [] if "above" in fact and name in fact.get("unless_stated", [])), None)
            if limit is not None and _amount(said.sent) is not None:
                if sum(_worth(one, name) for one in records) <= limit * 100:
                    continue
            elif said.amount == 0 or said.amount is None and _answer_of(said) not in (True, "elsewhere"):
                continue
            kinds = place.kinds
            found.append(_open(name, "place: " + (("either" if "person" in kinds else "unit") if "unit" in kinds else "person" if "person" in kinds else "home" if "home" in kinds else "tax unit")))
    return found


def _unclear_fields(household: Plain, doc: dict[str, Any], fact: dict[str, Any], places: dict[str, Place]) -> list[dict[str, Any]]:
    """What the request states and nothing can be calculated with (unclearFields)."""
    incomes = [doc["inputs"][name] for name in fact.get("unless_income", [])]
    if _is_told_by_totals(household, doc, fact):
        return []
    when, lowest, below = fact.get("when", True), fact.get("from", 0), fact.get("under", math.inf)

    def marks(value: Any) -> bool | None:
        if isinstance(when, dict):
            return False if same(value, when["not"]) else True if "of" not in when or value in when["of"] else None
        plain = _plain_boolean(value)
        return None if plain is None else plain is when

    def is_stated(said: Said | None) -> bool:
        # A value that can't be read could be one that counts.
        if "above" in fact:
            stock = _read_as(said, _amount, lambda value: value > fact["above"])
            return isinstance(stock, str) or (stock or 0) > fact["above"]
        if when is True:
            return (said is not None and said.amount not in (None, 0)) or _answer_of(said) in (True, "elsewhere")
        marked = _read_as(said, marks, bool)
        return marked is True or isinstance(marked, str)

    def cannot_be_read(said: Said | None) -> bool:
        return _is_unread(said) if "above" in fact else (_read_as(said, marks, bool) if isinstance(when, dict) else _answer_of(said)) == "unreadable"

    def is_inside(part: Said | None, whole: Said | None) -> bool:
        # The whole of March has March's part in it, also where the part is stated for another month.
        if part is not None and whole is not None and part.amount == "elsewhere" and isinstance(whole.amount, (int, float)):
            return whole.amount > 0
        return part is not None and whole is not None and isinstance(part.amount, (int, float)) and isinstance(whole.amount, (int, float)) \
            and (whole.amount > part.amount or _is_near(whole.amount, part.amount))

    def has_income(one: Record | None) -> bool:
        return _are_told([[_amount_of(one, name, spec["from"].get("parts"))[0] for name in spec["from"]["sum"]] for spec in incomes])

    def counts(one: Record | None, name: str) -> bool:
        return one is not None and (name not in places or any(one is other for other in places[name].records))

    unit, members, found = _first(household.get("spm_units")), _spm_unit_members(household), []
    if "with_others" in fact and len(unit.members if unit and unit.members is not None else members) < 2:
        return []
    if "beside_no" in fact and not any(_answer_of(_at(unit, name)) is False for name in fact["beside_no"]):
        return []
    settled = fact.get("unless_stated", [])
    if "together" in fact:
        # What stands on the unit is all of it, or its members' together is.
        most = max(sum(_worth(one, name) for one in records for name in fact["any"]) for records in ([unit], members))
        return [] if any(_is_stated_at(places, name) for name in settled) or most <= fact["above"] * 100 else \
            [_open(name, fact["reason"]) for name in fact["any"] if any(_worth(one, name) > 0 for one in (unit, *members))]
    for record in list((household.get("tax_units") or {}).values()) if fact.get("scope") == "tax_unit" else _sum_records(household, fact):
        # What stands on the unit can be any member's, and a member's amount can stand on the unit.
        own = any(record is person for person in members)
        near = [record, unit] if own else [record, unit, *members]

        def settles(some: list[Record | None]) -> bool:
            return any(_total_of(household, name)[0] is not None if name in places and places[name].total else any(counts(one, name) and _is_said(_at(one, name)) for one in some) for name in settled)

        # What the unit alone states (subsidies) beside what each member has (a bill): the unit's own answer settles it,
        # and a member's does so for that member.
        each_own = not own and "beside" in fact and fact.get("scope") == "spm_unit" and not settles([record, unit])
        if not each_own and settles(near):
            continue
        if any(counts(one, name) and _any_of([one], {"any": [name]})[0] for one in near for name in fact.get("unless_yes", [])) or any(map(has_income, near)):
            continue
        stated = [name for name in fact["any"] if is_stated(_at(record, name))
                  and not any(counts(one, whole) and is_inside(_at(record, name), _at(one, whole)) for one in near for whole in fact.get("inside", []))]
        for person in ([record] if own else members or [record]) if stated else []:
            in_range = _age_in(_at(person, "age"), lowest, below) if "from" in fact or "under" in fact else True
            in_range = lowest <= AGE_WITHOUT_ONE < below if in_range is None else in_range
            if in_range is False or any(_answer_of(_at(person, name)) is value for name, value in fact.get("unless", {}).items()):
                continue
            # Without what it has to stand beside, the age doesn't matter.
            besides = {"any": fact.get("beside", []), "ages": fact.get("ages")}
            (alone, left), (of_unit, more) = _any_of([person], besides), _any_of([unit], besides)
            if each_own and settles(members) and (settles([person]) or not alone):
                continue
            if "beside" in fact and not alone and not of_unit:
                found += [*left, *more]
            elif isinstance(in_range, str):
                found.append(_open("age", in_range))
            elif "beside" in fact and own and not alone:
                found += [_open(name, "of the unit") for name in fact["beside"] if _any_of([unit], {**besides, "any": [name]})[0]]
            else:
                found += [_open(name, "unreadable" if cannot_be_read(_at(record, name)) else "of the unit" if not own and "under" in fact else fact["reason"])
                          for name in stated]
    return found


def _shared(doc: dict[str, Any]) -> list[str]:
    """The fields that a map reads of the unit and of its members alike (sharedIn)."""
    sources = [one for spec in (doc.get("inputs") or {}).values() for one in (spec["from"]["first"] if isinstance(spec["from"], dict) and "first" in spec["from"] else [spec["from"]])]
    both = [one for one in sources if isinstance(one, dict) and one.get("scope") == "spm_unit+members"]
    return list(dict.fromkeys([*(name for one in both for name in (*reads({"from": one}), *fields({"from": one}))),
                               *(name for fact in doc.get("unclear") or [] if fact.get("scope") == "spm_unit+members" for name in fact["any"])]))


def _amounts(doc: dict[str, Any]) -> set[str]:
    """Every field that a map takes an amount of, and nothing else (amountsIn)."""
    found = {*(doc.get("overrides") or {}), *(name for fact in doc.get("unclear") or [] if "above" in fact for name in fact["any"])}
    for spec in (doc.get("inputs") or {}).values():
        source = spec["from"]
        if spec.get("period") != "stock" and not _is_monthly(spec):
            found |= set(source.get("amounts") or []) if isinstance(source, dict) and "any" in source else set()
            continue
        for one in source["first"] if isinstance(source, dict) and "first" in source else [source]:
            found |= {one} if isinstance(one, str) else {*one["sum"], *(name for names in (one.get("parts") or {}).values() for name in names), *(one.get("or") or {}).values(),
                                                         *((one.get("where") or {}).get("amounts") or [])} if "sum" in one else set()
    return found


def _named(doc: dict[str, Any]) -> set[str]:
    """Every field that a map names, but for those in ``reviewed`` (namesIn)."""
    return {*AGE_NAMES, "birth_year", *(doc.get("overrides") or {}), *(name for remark in doc.get("remarks") or [] for name in remark["any"]),
            *(name for spec in (doc.get("inputs") or {}).values() for name in (*reads(spec), *fields(spec), *spec.get("unless_sent", []))),
            *(name for fact in doc.get("unclear") or [] for key in ("any", "beside", "beside_no", "unless", "unless_stated", "unless_yes", "unless_sent", "inside") for name in fact.get(key, []))}


def _known(doc: dict[str, Any]) -> set[str]:
    """The fields that a map reads or that somebody has looked at, but its totals of the unit."""
    return {*(doc.get("variables") or {}), *(name for spec in (doc.get("inputs") or {}).values() for name in (*reads(spec), *fields(spec))),
            *(name for fact in doc.get("unclear") or [] for name in (*fact["any"], *fact.get("beside", []))),
            *(name for group in (doc.get("reviewed") or {}).values() for name in group["names"])}


def _unknown_fields(household: Plain, doc: dict[str, Any]) -> list[dict[str, Any]]:
    """The amounts that the request states and that nobody has looked at (unknownFields)."""
    named = _named(doc) if doc.get("reviewed") else None
    return [] if named is None else [_open(name, "unknown") for record in _sum_records(household, {"scope": "spm_unit+members"})
                                     for name, said in (record.says if record else {}).items() if name not in named and said.amount not in (None, 0, "unreadable")]


def _names_apart(household: Plain) -> tuple[list[str], list[str]]:
    """The members of the calculated unit that ``people`` doesn't have, and the people whom no unit names. Where there are
    both, one can be the other under another spelling (namesApart)."""
    people, units = household.get("people") or {}, [unit.members for unit in (household.get("spm_units") or {}).values()]
    alone = [one for one in people if not any(one in (members or []) for members in units)]
    return [one for one in (units[0] if units else None) or [] if one not in people], alone


def _between(household: Plain, spec: dict[str, Any], value: float | None, jurisdiction: str | None) -> list[dict[str, Any]]:
    """An amount that the State's package can't take off as the State does."""
    state = spec.get("between", {}).get("states", {}).get(jurisdiction)
    if state is None or value is None or not state["above"] * 1200 < value < state["below"] * 1200:
        return []
    records, why = [_first(household.get("spm_units")), *_spm_unit_members(household)], spec["between"]["reason"].replace("{state}", state["name"]).replace("{law}", state["law"])
    return [_open(name, why) for name in _fields_of_sum(spec["from"]) if any((said := _at(one, name)) is not None and isinstance(said.amount, (int, float)) and said.amount > 0 for one in records)]


def open_fields(household: dict, doc: dict[str, Any], asked: Asked | str, jurisdiction: str | None = None) -> list[dict[str, Any]]:
    """The fields that leave open what a binding's variables are in the asked month, and why (openFields; axiom-api also works
    out which results each one is about). ``jurisdiction``: whose package calculates."""
    asked, found = asked_for(asked, doc=doc)[0] if isinstance(asked, str) else asked, []
    plain = at_door(household, doc, asked)
    places = _places_of(plain, doc)
    for spec in (doc.get("inputs") or {}).values():
        if _sends_all(plain, spec.get("unless_sent")):
            continue
        if (amount := _amount_for(plain, spec)) is not None:
            found += _is_above_0(plain, spec, amount)[1] if spec.get("above_0") else amount[1]
            found += _between(plain, spec, amount[0], jurisdiction)
        elif isinstance(spec["from"], dict) and "any" in spec["from"]:
            found += _any_of(_any_records(plain, spec["from"]), spec["from"])[1]
            found += _of_nobody(plain, spec["from"])
    for name, override in (doc.get("overrides") or {}).items():
        if override.get("period") == "monthly-from-annual":
            found += _total_of(plain, name)[1]
    for fact in doc.get("unclear") or []:
        found += _unclear_fields(plain, doc, fact, places)
    found += _misplaced(plain, doc, places)
    if doc.get("reviewed"):
        found += [_open("age", "two ages") for person in _spm_unit_members(plain) if person.says.get("age") and person.says["age"].open == "two ages"]
    found += _unknown_fields(plain, doc)
    units = list((plain.get("spm_units") or {}).values())
    if doc.get("reviewed") and len(units) > 1 and units[0].members is None:
        found.append(_open("members", "no members"))
    if doc.get("reviewed") and all(_names_apart(plain)):
        found.append(_open("members", "other names"))
    found += _filing_fields(plain, doc)
    return [one for i, one in enumerate(found) if one not in found[:i]]


def _fields_of_sum(source: dict[str, Any]) -> list[str]:
    """Every amount a sum can read: its own fields, the parts of a total, and what stands in for one (fieldsOfSum)."""
    return [*source["sum"], *(name for names in (source.get("parts") or {}).values() for name in names), *(source.get("or") or {}).values()]


def _read_by(spec: dict[str, Any]) -> list[str]:
    """Every field that an input reads (fieldsRead)."""
    source, own = spec["from"], [spec["stated_as"]] if "stated_as" in spec else []
    if isinstance(source, str):
        return [*own, source]
    if "place" in source:
        return [*own, *source["place"], *([source["flag"]] if "flag" in source else [])]
    if "any" in source:
        return [*own, *source["any"], *(["age"] if source.get("ages") else [])]
    if "first" in source:
        return [*own, *(name for one in source["first"] for name in _read_by({"from": one}))]
    if "sum" not in source:
        return own
    return [*own, *_fields_of_sum(source), *(_read_by({"from": source["where"]}) if source.get("where") else [])]


def _round2(value: float) -> float:
    return _js_round(value * 100) / 100


def apply_period(annual: float, spec: dict[str, Any]) -> float:
    value = annual / 12 if spec.get("period", "annual") == "monthly-from-annual" else annual
    return _round2(value) if spec.get("round") == "cents" else value


def _first_record_with(household: Plain, field: str) -> Record | None:
    """The first unit record that states a field, else the first at all (firstRecordWith)."""
    records = [record for group in UNIT_GROUPS if (record := _first(household.get(group)))]
    return next((record for record in records if field in record.says), records[0] if records else None)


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


def _unit_members(household: Plain, group: str) -> list[Record]:
    """What the request has of the members of a group's first unit (all people where there is no list)."""
    people, unit = household.get("people") or {}, _first(household.get(group))
    return list(people.values()) if unit is None or unit.members is None else [people[m] for m in unit.members if m in people]


def _tax_unit_members(household: Plain) -> list[Record]:
    return _unit_members(household, "tax_units")


def _spm_unit_members(household: Plain) -> list[Record]:
    return _unit_members(household, "spm_units")


def _names_of_unit(household: Plain) -> Any:
    """The names of the calculated SPM unit's members: everybody where it has no list (namesOfUnit)."""
    unit = _first(household.get("spm_units"))
    return (unit.members if unit else None) or household.get("people") or {}


def _homes_of(household: Plain) -> list[Record]:
    """The households that somebody of the calculated SPM unit lives in, else those without a list of members (homesOf)."""
    homes, ours = list((household.get("households") or {}).values()), _names_of_unit(household)
    return [home for home in homes if any(m in ours for m in home.members or [])] or [home for home in homes if not home.members]


def _sum_records(household: Plain, source: dict[str, Any]) -> list[Record | None]:
    """The records a sum reads (sumRecords): people, a unit's members, one unit record, or the first SPM
    unit's record and its members, where PolicyEngine's ``adds`` finds components on either entity."""
    scope = source.get("scope", "people")
    if scope == "people":
        return list((household.get("people") or {}).values())
    if scope == "tax_unit.members":
        return _tax_unit_members(household)
    if scope == "spm_unit+members":
        return [_first(household.get("spm_units")), *_spm_unit_members(household)]
    if scope == "household":
        return [next(iter(_homes_of(household)), None)]
    return [_first(household.get("spm_units" if scope == "spm_unit" else "tax_units"))]


def _any_records(household: Plain, source: dict[str, Any]) -> list[Record | None]:
    """The records an ``any`` reads. Of a unit that doesn't say who its members are it reads the unit alone:
    somebody else's yes isn't this unit's (anyRecords)."""
    group = {"spm_unit+members": "spm_units", "tax_unit.members": "tax_units"}.get(source.get("scope", "people"))
    unit = _first(household.get(group)) if group else None
    if unit is not None and unit.members is None:
        return [unit] if group == "spm_units" else []
    return _sum_records(household, source)


def _is_true(record: Record | None, name: str) -> bool:
    return (said := _at(record, name)) is not None and _plain_boolean(said.value) is True


def _age(record: Record | None) -> float | None:
    return _amount(said.value) if (said := _at(record, "age")) else None


def _stated_status(household: Plain) -> str | None:
    """The first tax unit's own ``filing_status`` in capitals (statedStatus)."""
    said = _at(_first(household.get("tax_units")), "filing_status")
    return said.value.upper() if said and isinstance(said.value, str) and said.value else None


DEDUCTION = "standard_deduction"


class TaxUnit(NamedTuple):
    """The first tax unit's people by their ids, and what the request says of them. Somebody whom ``people`` doesn't have is
    one of them, without an age or a mark (taxUnit)."""
    ids: list[str]
    ages: dict[str, float | None]
    grown: list[str]  # of 18 or older, or without an age
    adds: dict[str, int]  # to the deduction (26 U.S.C. 63(f)): 1 for 65 or older and 1 for blind
    marked: dict[str, list[str]]


def _tax_unit(household: Plain) -> TaxUnit:
    people, unit = household.get("people") or {}, _first(household.get("tax_units"))
    ids = list(unit.members if unit and unit.members is not None else people)
    ages = {m: _age(people.get(m)) for m in ids}
    return TaxUnit(ids, ages, [m for m in ids if (18 if ages[m] is None else ages[m]) >= 18],
                   {m: ((ages[m] or 0) >= 65) + _is_true(people.get(m), "is_blind") for m in ids},
                   {flag: [m for m in ids if _is_true(people.get(m), flag)] for flag in ("is_tax_unit_head", "is_tax_unit_spouse", "is_tax_unit_dependent")})


class Filers(NamedTuple):
    """The person who files, and the spouse where the request names one, by their ids."""
    taxpayer: str
    spouse: str | None = None


def _filers_of(household: Plain) -> Filers | None:
    """Who files for the first tax unit; None where the request doesn't settle it (filersOf). It does so in three ways.
    ``is_tax_unit_head`` marks the person who files and, on a joint return, ``is_tax_unit_spouse`` the spouse, and everybody
    else of 18 or older, or without an age, is marked ``is_tax_unit_dependent``. On a separate return the spouse is in another
    tax unit. Nobody who files is marked as a dependent, too. Or there's one person, or one of 18 or older and nobody without
    an age. Or it's a joint return, or a marital unit of two without a filing status or a mark on who files, with just two
    people of 18 or older, neither of them marked as a dependent, and nobody without an age."""
    unit, status = _tax_unit(household), _stated_status(household)
    heads, spouses, dependents = unit.marked.values()
    marital = [record.members or [] for record in (household.get("marital_units") or {}).values()]

    def without(taxpayer: str) -> Filers | None:
        # Somebody's dependent doesn't file here. Without a status, somebody who is married to an adult that doesn't file here
        # has to say how they file.
        married = any(taxpayer in names and any(m != taxpayer and (m in unit.grown or m not in unit.ids) for m in names) for names in marital)
        unknown = taxpayer not in (household.get("people") or {}) or taxpayer in dependents
        return None if unknown or (status is None and (taxpayer in spouses or married)) else Filers(taxpayer)

    head, spouse = heads[0] if heads else None, spouses[0] if spouses else None
    if (head is not None and len(heads) == 1 and len(spouses) < 2 and head != spouse and not any(m in (head, spouse) for m in dependents)
            and all(m in (head, spouse) or m in dependents for m in unit.grown)):
        if spouse is None and status != "JOINT":
            return without(head)
        if spouse is not None and status in (None, "JOINT"):
            return Filers(head, spouse)
    if len(unit.ids) == 1:
        return without(unit.ids[0])
    if None in unit.ages.values() or not all(m in unit.grown for m in heads + spouses):
        return None
    if len(unit.grown) == 1 and not spouses:
        return without(unit.grown[0])
    couple = status == "JOINT" or (status is None and not heads + spouses and any(len(names) == 2 and all(m in names for m in unit.grown) for names in marital))
    return Filers(*unit.grown) if len(unit.grown) == 2 and couple and not any(m in dependents for m in unit.grown) else None


def _is_same_for_all(household: Plain) -> bool:
    """Whether the deduction is the same whoever files: the status is stated, it isn't a separate return, and nobody who can
    file is 64 or older, without an age, or blind. Somebody under 18 can where the request marks them, or where nobody is
    older (isSameForAll)."""
    unit, status = _tax_unit(household), _stated_status(household)
    can_file = (unit.grown or unit.ids) + unit.marked["is_tax_unit_head"] + unit.marked["is_tax_unit_spouse"]
    return status not in (None, "SEPARATE") and all((64 if unit.ages[m] is None else unit.ages[m]) < 64 and not unit.adds[m] for m in can_file)


def _has_both_spouses(household: Plain) -> bool:
    """Whether the first tax unit has somebody beside the one who files that can be the spouse of a separate return
    (hasBothSpouses)."""
    unit = _tax_unit(household)
    others = [m for m in unit.grown if m not in unit.marked["is_tax_unit_dependent"]]
    return _stated_status(household) == "SEPARATE" and (bool(unit.marked["is_tax_unit_spouse"]) or len(others) > 1)


def _filing_fields(household: Plain, doc: dict[str, Any]) -> list[dict[str, Any]]:
    """What the request leaves open of the return, for a binding that goes by it. Names that don't agree come first: nobody
    can be marked under a name that ``people`` doesn't have (filingFields)."""
    if not any(isinstance(spec["from"], dict) and "builtin" in spec["from"] for spec in (doc.get("inputs") or {}).values()):
        return []
    results = [one["symbol"] for one in (doc.get("variables") or {}).values() if one.get("symbol")]
    if _filers_of(household) is not None or not any(name != DEDUCTION or not _is_same_for_all(household) for name in results):
        return []
    if any(m not in (household.get("people") or {}) for m in _tax_unit(household).ids):
        return [_open("members", "tax unit names")]
    return [_open("is_tax_unit_spouse", "separate return") if _has_both_spouses(household) else _open("is_tax_unit_head", "who files")]


def _builtin_value(household: Plain, builtin: str) -> Any:
    """None where the request leaves open who files. On a separate return the count is the person's own (builtinValue)."""
    filers, unit, status = _filers_of(household), _tax_unit(household), _stated_status(household)
    if builtin == "pe_filing_status":
        if status is not None or filers is None:
            return status
        return "JOINT" if filers.spouse is not None else "HEAD_OF_HOUSEHOLD" if len(unit.ids) > 1 else "SINGLE"
    if builtin != "aged_or_blind_count":
        return None
    if filers is None:
        return 0 if _is_same_for_all(household) else None
    return unit.adds[filers.taxpayer] + (0 if filers.spouse is None else unit.adds[filers.spouse])


def _of_month(cents: float, spec: dict[str, Any]) -> float:
    """The dollars of a month, from the whole cents of a year. Rounded here, once (ofMonth)."""
    return _js_round(cents / 12) / 100 if spec.get("round") == "cents" else cents / 1200


def _number_of(said: Said | None) -> float:
    """The amount of the whole year, and 0 where there is none (numberOf)."""
    return said.annual if said and said.annual is not None else 0


def _taxpayers_of(household: Plain) -> list[Record]:
    """Of the first tax unit's people those who file, where the request settles who does, else all: then no result that goes
    by an income is given (taxpayersOf)."""
    filers = _filers_of(household)
    return _tax_unit_members(household) if filers is None else [household["people"][m] for m in _tax_unit(household).ids if m in filers]


def _annual_terms(household: Plain, source: dict[str, Any]) -> list[float]:
    """Stated amounts in sum order. Keep zeros so `first` can distinguish them from an empty sum. Of a tax unit's members only
    those who file count: a tax falls on a taxpayer's own income, and a joint return puts that of two people together
    (26 U.S.C. 1411(a)(1) and 3101(b)(2); annualTerms)."""
    other = source.get("or", {})
    terms = []
    for record in _taxpayers_of(household) if source.get("scope") == "tax_unit.members" else _sum_records(household, source):
        for name in source["sum"]:
            said = _at(record, name)
            if name in other and (said is None or said.annual is None):
                said = _at(record, other[name])
            if said is not None and said.annual is not None:
                terms.append(said.annual)
    return terms


def derive_unit_input(household: dict, spec: dict[str, Any], asked: Asked | str) -> Any:
    """One input of the unit for a month, or for a year's January."""
    return _of_unit(at_door(household, {}, _month(asked)), spec)


def _of_unit(household: Plain, spec: dict[str, Any]) -> Any:
    source, people = spec["from"], household.get("people") or {}
    if (amount := _amount_for(household, spec)) is not None:
        # What the request leaves open is left unset, for the results that don't need it.
        if spec.get("above_0"):
            return _is_above_0(household, spec, amount)[0]
        return None if amount[1] else _of_month(amount[0] or 0, spec)
    if isinstance(source, dict) and "first" in source:
        # In a map by the year: the first alternative that has a value for it.
        def is_sent(alternative: Any) -> bool:
            if isinstance(alternative, str):
                said = _at(_first_record_with(household, alternative), alternative)
                return said is not None and said.annual is not None
            return bool(_annual_terms(household, alternative))
        return _of_unit(household, {**spec, "from": next((a for a in source["first"] if is_sent(a)), source["first"][-1])}) if source["first"] else None
    if isinstance(source, str):
        said = _at(_first_record_with(household, source), source)
        if "map" in spec:
            return map_value(said.value if said else None, spec)
        return (said.value if said else None) if spec.get("period") is None else apply_period(_number_of(said), spec)
    if "any" in source:
        return _any_of(_any_records(household, source), source)[0]
    if "place" in source:
        return _place_of(household, spec)
    if "builtin" in source:
        value = _builtin_value(household, source["builtin"])
        # What the request leaves open is left unset.
        return map_value(value, spec) if "map" in spec and value is not None else value
    if "count" in source:
        if source["count"] == "people":
            return max(1, len(people))
        # A member of whom the request has nothing else is counted, too.
        unit = _first(household.get("spm_units" if source["count"] == "spm_unit.members" else "tax_units"))
        return len(unit.members or [] if unit else []) or len(people) or 1
    return apply_period(_added(_annual_terms(household, source)), spec)


def _month(asked: Asked | str) -> Asked:
    return asked_for(asked)[0] if isinstance(asked, str) else asked


def derive_person_input(person: dict, spec: dict[str, Any], asked: Asked | str) -> Any:
    source, person = spec["from"], at_door({"people": {"one": person}}, {}, _month(asked))["people"]["one"]
    if isinstance(source, dict) and "any" in source:
        return _any_of([person], source)[0]
    if not isinstance(source, str):
        return None
    if _is_monthly(spec):
        value = _amount_of(person, source)[0] or 0
        return value > 0 if spec.get("above_0") else _of_month(value, spec)
    said = _at(person, source)
    plain = said.value if said else None
    if "map" in spec:
        return map_value(plain, spec)
    # An age is no amount of a year, also where the map says `annual`.
    if spec.get("period") is None or (spec["period"] == "annual" and (_number(plain) is None or source in PERSON_ONLY_SOURCES)):
        return plain
    return apply_period(_number_of(said), spec)


def extract_facts(household: dict, inputs: dict[str, dict[str, Any]], asked: Asked | str) -> dict[str, Any]:
    plain, facts = at_door(household, {"inputs": inputs}, _month(asked)), {}
    for name, spec in inputs.items():
        if isinstance(spec["from"], str) and spec["from"] in PERSON_ONLY_SOURCES:
            continue
        value = _unit_input(plain, inputs, spec)
        if value is not None:
            facts[name] = value
    return facts


# ------------------------------------------------------------------ conformance

def conformance_cases(path: Path = CONFORMANCE) -> list[dict[str, Any]]:
    return json.loads(path.read_text())["cases"]


def run_case(case: dict[str, Any]) -> Any:
    if case["kind"] == "map":
        return uncounted_any(case, case.get("entities"))
    months = asked_for(case["year"], case.get("asked"), case)
    try:
        each = {asked.month: _run_for(case, asked) for asked in months}
    except ValueError as refusal:
        return str(refusal)
    # One answer for a month; where several are asked for, each under its own.
    return each if len(each) > 1 else each[months[0].month]


def _run_for(case: dict[str, Any], asked: Asked) -> Any:
    if case["kind"] == "open":
        return open_fields(case["household"], case, asked, case.get("jurisdiction"))
    if case["kind"] == "unit":
        return extract_facts(case["household"], case["inputs"], asked)
    if case["kind"] == "remark":
        return [is_remarked(case["household"], remark, asked) for remark in case["remarks"]]
    if case["kind"] == "not enough":
        return {name: is_not_enough(case["person"], spec, asked) for name, spec in case["inputs"].items()}
    return {name: derive_person_input(case["person"], spec, asked) for name, spec in case["inputs"].items()}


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
        if unread := sorted(set(fact.get("beside_no") or []) - {name for slot, spec in inputs.items() if not grammar_errors(spec, slot) for name in fields(spec)}):
            out.append(("error", "unknown-field", f"{base} unclear[{i}]", f"`beside_no` names {unread}, which no input here reads"))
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
            for name in (*fact["any"], *(name for key in ("beside", "unless", "unless_stated", "unless_yes", "inside", "about") for name in fact.get(key, []))):
                if "former" in fact and name in fact["any"]:
                    if name in variables:
                        out.append(("error", "pe-variable-not-former", at, f"PolicyEngine has {name}"))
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
