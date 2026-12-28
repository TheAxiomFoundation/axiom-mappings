"""The facts profile: axiom-api's grammar, one semantics in Python and TypeScript, an exact export."""

import json
from pathlib import Path

import pytest
import yaml

from axiom_mappings import load
from axiom_mappings.bindings import findings
from axiom_mappings.export.axiom_api import serving_maps, write
from axiom_mappings.facts import (conformance_cases, derive_person_input, derive_unit_input, fields, grammar_errors, open_fields,
                                  run_case, same, unclear_errors)
from axiom_mappings.readiness import readiness

from test_mappings import copy_root

FIXTURES = Path(__file__).parent / "fixtures" / "serving-map"


@pytest.fixture(scope="module")
def m():
    return load("us")


def test_the_export_is_axiom_apis_serving_maps_byte_for_byte(m, tmp_path):
    exported = serving_maps(m)
    assert sorted(exported) == sorted(p.name for p in FIXTURES.glob("*.json"))
    write(m, tmp_path)
    for path in FIXTURES.glob("*.json"):
        assert (tmp_path / path.name).read_bytes() == path.read_bytes(), path.name


def test_presumptions_keep_axiom_apis_order_and_carry_a_reason(m):
    snap = m.binding_set("us/snap", "facts")
    order = list(json.loads((FIXTURES / "us-snap.json").read_text())["presumptions"])
    assert list(snap.doc["presumptions"]) == order
    reasons = {slot: p for _, slot, p, _ in snap.presumed()}
    assert reasons["member_is_us_citizen"] == "procedural-eligibility"
    assert reasons["dependent_care_expense_necessary_for_work_or_training"] == "claimed-expense-qualifies"
    assert {slot: p for _, slot, p, _ in m.binding_set("us/federal-tax", "facts").presumed()} == {"is_individual": "population-scope"}


def test_python_and_typescript_agree_on_every_conformance_case():
    cases = conformance_cases()
    assert len(cases) >= 25 and all("expected" in c for c in cases)
    for case in cases:
        assert same(run_case(case), case["expected"]), case["name"]


def test_conformance_covers_the_known_gotchas():
    names = {c["name"] for c in conformance_cases()}
    assert {"monthly-passes-the-annual-value-through", "map-and-map-default", "filing-status-joint-by-marital-unit",
            "person-only-fields-are-not-unit-facts", "count-of-no-people-is-one", "first-sent-intermediate-wins-at-zero",
            "first-null-intermediate-falls-through", "sum-over-spm-unit-members-only",
            "any-an-amount-counts-against-a-no", "any-nothing-sent", "any-of-a-person-yes",
            "any-a-thirteenth-month", "any-a-number-too-large", "any-of-a-unit-without-members",
            "month-the-asked-one-counts", "open-stated-for-other-months-only", "open-below-zero", "open-a-total-less-than-its-parts",
            "unclear-an-amount", "unclear-under-an-age", "unclear-not-where-the-totals-are-sent"} <= names
    # the monthly gotcha as a unit test: period monthly does not divide
    household = {"spm_units": {"s": {"x": {"2026": 1200}}}}
    assert derive_unit_input(household, {"from": "x", "period": "monthly"}, "2026") == 1200
    assert derive_unit_input(household, {"from": "x", "period": "monthly-from-annual", "round": "cents"}, "2026") == 100


def test_same_follows_javascript():
    assert same(1, 1.0) and same({"a": [1, 2.0]}, {"a": [1.0, 2]})
    assert not same(True, 1) and not same(None, 0) and not same("1", 1)


def test_grammar():
    assert grammar_errors({"from": "housing_cost", "period": "monthly-from-annual", "round": "cents"}, "x") == []
    assert grammar_errors({"from": {"sum": ["a"], "scope": "tax_unit.members"}}, "x") == []
    assert grammar_errors({"from": {"count": "spm_unit.members"}}, "x") == []
    assert grammar_errors({"from": {"builtin": "pe_filing_status"}, "map": {"SINGLE": 0}, "map_default": 0}, "x") == []
    assert grammar_errors({"from": {"sum": ["a"], "scope": "planet"}}, "x")
    assert grammar_errors({"from": {"builtin": "astrology"}}, "x")
    assert grammar_errors({"from": "a", "period": "weekly"}, "x")
    assert grammar_errors({"from": "a", "map_default": 0}, "x")
    assert grammar_errors({"field": "a"}, "x")
    first = {"first": ["housing_cost", {"sum": ["rent", "mortgage_payments"], "scope": "spm_unit+members"}]}
    assert grammar_errors({"from": first, "period": "monthly-from-annual", "round": "cents"}, "x") == []
    assert grammar_errors({"from": {"first": ["housing_cost"]}}, "x")  # one alternative is not a choice
    assert grammar_errors({"from": {"first": ["a", {"count": "people"}]}}, "x")
    assert grammar_errors({"from": {"first": ["a", {"sum": ["b"], "scope": "planet"}]}}, "x")
    assert fields({"from": first}) == ["housing_cost", "rent", "mortgage_payments"]
    either = {"any": ["has_phone_expense", "phone_expense"], "scope": "spm_unit"}
    assert grammar_errors({"from": either}, "x") == []
    assert grammar_errors({"from": {"any": ["is_disabled", "ssi"]}}, "x") == []  # each person's own fields
    assert grammar_errors({"from": {"any": []}}, "x")
    assert grammar_errors({"from": either, "notes": "A telephone."}, "x") == []
    for beside in ({"map": {"true": False}}, {"map": {"true": False}, "map_default": True}, {"period": "monthly-from-annual"}, {"round": "cents"}):
        assert grammar_errors({"from": either, **beside}, "x"), beside  # nothing reads them there
    assert grammar_errors({"from": {"any": ["a"], "scope": "planet"}}, "x")
    assert grammar_errors({"from": {"first": ["a", {"any": ["b"]}]}}, "x")
    assert fields({"from": either}) == ["has_phone_expense", "phone_expense"]
    nested = {"sum": ["a"], "parts": {"a": ["b", "c"], "b": ["d"]}}
    assert grammar_errors({"from": nested, "unless_sent": ["t"]}, "x") == [] and fields({"from": nested}) == ["a", "b", "c", "d"]
    assert grammar_errors({"from": {"first": ["z", nested]}}, "x") == []
    # A field that the sum doesn't read, no parts, a text, a field in its own parts, one that would count twice, no lists.
    for parts in ({"b": ["c"]}, {"a": []}, {"a": "c"}, {"a": ["a"]}, {"a": ["b", "c"], "b": ["c"]}, ["a"], {}):
        assert grammar_errors({"from": {"sum": ["a"], "parts": parts}}, "x"), parts
    assert grammar_errors({"from": "a", "unless_sent": "t"}, "x")
    assert grammar_errors({"from": {"any": ["a"], "ages": {"a": {"from": 60}}}}, "x") == []
    for ages in ({"b": {"from": 60}}, {"a": {}}, {"a": {"until": 60}}, {"a": {"from": "60"}}, {}):
        assert grammar_errors({"from": {"any": ["a"], "ages": ages}}, "x"), ages


def test_grammar_of_whose_amounts_count_and_of_what_is_not_enough():
    assert grammar_errors({"from": {"sum": ["a"], "where": {"any": ["b"], "ages": {"b": {"from": 60}}}}}, "x") == []
    assert fields({"from": {"sum": ["a"], "where": {"any": ["b"]}}}) == ["a", "b"]
    for where in ({"any": ["b"], "scope": "people"}, {"any": []}, {"any": ["b"], "ages": {"c": {"from": 60}}}):
        assert grammar_errors({"from": {"sum": ["a"], "where": where}}, "x"), where
    assert grammar_errors({"from": {"any": ["a"], "not_enough": {"any": ["b"], "asks": ["c"], "says": "why"}}}, "x") == []
    assert grammar_errors({"from": {"any": ["a"], "not_enough": {"any": ["b"]}}}, "x")


def test_unclear_grammar():
    school = {"any": ["a"], "under": 18, "beside": ["s"], "ages": {"s": {"from": 5, "below": 18}}, "scope": "spm_unit+members", "reason": "why"}
    assert unclear_errors(school, "x") == [] and unclear_errors({"any": ["a"], "reason": "why", "unless_sent": ["t"]}, "x") == []
    for wrong in ({"reason": ""}, {"reason": None}, {"any": []}, {"under": "18"}, {"under": True}, {"scope": "planet"}, {"beside": "s"},
                  {"beside": ["b"]}, {"unless_sent": []}, {"until": 3}):
        assert unclear_errors({**school, **wrong}, "x"), wrong
    assert unclear_errors({"any": ["a"], "ages": {"a": {"from": 5}}, "reason": "why"}, "x")  # an age stands in for `beside` alone


# What SNAP's law makes of every income field that the binding names, written from 7 CFR 273.9 and not from the binding.
EARNED = {
    "(b)(1)(i)": ["employment_income", "employment_income_before_lsr", "tip_income"],
    "(b)(1)(ii)": ["total_self_employment_income", "self_employment_income", "self_employment_income_before_lsr",
                   "sstb_self_employment_income", "sstb_self_employment_income_before_lsr"],
}
UNEARNED = {
    "(b)(2)(i)": ["ssi", "ssi_reported", "ca_state_supplement", "ca_state_supplement_person", "co_state_supplement", "co_oap", "ny_ssp",
                  "tanf", "az_tanf", "ca_tanf", "co_tanf", "ny_tanf", "general_assistance"],
    "(b)(2)(ii)": ["pension_income", "taxable_pension_income", "tax_exempt_pension_income", "taxable_public_pension_income",
                   "taxable_private_pension_income", "tax_exempt_public_pension_income", "tax_exempt_private_pension_income",
                   "military_retirement_income", "survivor_benefits", "veterans_benefits", "disability_benefits",
                   "taxable_disability_benefits", "tax_exempt_disability_benefits", "workers_compensation",
                   "total_unemployment_compensation", "unemployment_compensation", "social_security", "social_security_retirement",
                   "social_security_disability", "social_security_survivors", "social_security_dependents", "strike_benefits",
                   "railroad_benefits"],
    "(b)(2)(iii)": ["child_support_received", "alimony_income", "taxable_alimony_income"],
    "(b)(2)(v)": ["interest_income", "taxable_interest_income", "tax_exempt_interest_income", "dividend_income",
                  "ordinary_dividend_income", "qualified_dividend_income", "non_qualified_dividend_income"],
}
OPEN = {
    # Earned or not by the hours of managing the property, and less its costs.
    "(b)(1)(ii) and (b)(2)(ii)": ["rental_income", "farm_rent_income", "snap_rental_income", "snap_farm_rent_income"],
    # Less the costs of the business, which these don't say.
    "(b)(1)(ii) and (c)(9)": ["farm_income", "farm_operations_income", "partnership_s_corp_income", "partnership_income", "s_corp_income"],
    # Regular or once, (c)(8), or not in money, (c)(1).
    "(b)(2)(v) and (c)(8)": ["capital_gains", "long_term_capital_gains", "short_term_capital_gains", "capital_gain_distributions",
                             "schedule_d_capital_gain_distributions", "non_sch_d_capital_gains", "estate_income",
                             "estate_royalty_income", "gambling_winnings", "miscellaneous_income", "financial_assistance",
                             "gi_cash_assistance", "pfml_benefits", "illicit_income", "life_insurance_benefits"],
    "(b)(2)(iv) and (c)(3)": ["educational_assistance"],
    "(b)(2)(ii) and (c)(8)": ["retirement_distributions", "taxable_retirement_distributions", "tax_exempt_retirement_distributions",
                              "taxable_ira_distributions", "taxable_401k_distributions", "taxable_403b_distributions",
                              "taxable_sep_distributions", "tax_exempt_ira_distributions", "tax_exempt_401k_distributions",
                              "tax_exempt_403b_distributions", "tax_exempt_sep_distributions", "sep_distributions", "keogh_distributions"],
    # A part of a pension or of the wages, and the request may state the whole, too.
    "(b)(2)(ii)": ["public_pension_income", "private_pension_income", "taxable_federal_pension_income", "military_retirement_pay",
                   "military_retirement_pay_survivors", "csrs_retirement_pay", "pension_survivors"],
    "(b)(1)(i)": ["military_service_income", "military_basic_pay", "state_or_federal_salary"],
}


def listed(table):
    names = [name for group in table.values() for name in group]
    assert len(names) == len(set(names))
    return set(names)


def one(fields_, unit=None, age=40):
    member = {"age": {"2026": age}, **{name: {"2026": value} for name, value in fields_.items()}}
    stranger = {name: {"2026": 60000} for name in fields_}  # isn't in the unit
    return {"people": {"a": member, "c": stranger},
            "spm_units": {"s": {"members": ["a"], **{name: {"2026": value} for name, value in (unit or {}).items()}}}}


def test_snap_takes_every_income_as_what_the_law_calls_it(m):
    """Only earned income has the 20 percent deduction (7 CFR 273.9(d)(2)), and nothing is counted unasked."""
    doc = m.binding_set("us/snap", "facts").doc
    slots = {"snap_gross_monthly_income": listed(EARNED), "monthly_unearned_income": listed(UNEARNED)}
    alone = {name for fact in doc["unclear"] if "beside" not in fact for name in fact["any"]}
    assert {slot: set(fields(doc["inputs"][slot])) for slot in slots} == slots and alone == listed(OPEN)
    assert not listed(EARNED) & listed(UNEARNED) and not alone & (listed(EARNED) | listed(UNEARNED))
    for name in listed(EARNED) | listed(UNEARNED) | listed(OPEN):
        counted = {slot: derive_unit_input(one({name: 12000}), doc["inputs"][slot], "2026") for slot in slots}
        assert counted == {slot: 1000 if name in names else 0 for slot, names in slots.items()}, name
        assert [found["fields"] for found in open_fields(one({name: 12000}), doc, "2026")] == ([[name]] if name in alone else []), name
        assert open_fields(one({name: 0}), doc, "2026") == [], name
        assert [found["fields"] for found in open_fields(one({name: -12000}), doc, "2026")] == [[name]], name
        totals = {"snap_earned_income": 0, "snap_unearned_income": 0}
        assert open_fields(one({name: -12000}, totals), doc, "2026") == [], name


def test_snap_gives_no_amount_where_a_fact_beside_an_income_leaves_it_open(m):
    doc = m.binding_set("us/snap", "facts").doc

    def left(fields_, unit=None, age=40):
        return [name for found in open_fields(one(fields_, unit, age), doc, "2026") for name in found["fields"]]
    assert left({"employment_income": 6000, "is_federal_work_study_participant": True}) == ["is_federal_work_study_participant"]
    assert left({"social_security": 6000, "is_federal_work_study_participant": True}) == []
    assert left({"self_employment_income": 6000}, {"snap_self_employment_income_expense": 900}) == ["snap_self_employment_income_expense"]
    assert left({"self_employment_income": 6000, "tip_income": 900}) == ["tip_income"]
    assert left({"employment_income": 6000, "tip_income": 900}) == []
    for name in listed(EARNED):  # (c)(7): a member under 18 who goes to school
        assert left({name: 6000}, age=17) == [name] and left({name: 6000}, age=18) == [] == left({name: 6000}, age=4)
        assert left({name: 6000, "is_in_k12_school": False}, age=17) == []
        assert left({name: 6000, "is_in_k12_school": True}, age=4) == [name]
        assert left({name: 6000}, {"snap_earned_income": 6000}, age=17) == []


def test_snap_counts_costs_as_the_law_does(m):
    doc = m.binding_set("us/snap", "facts").doc
    derive = lambda slot, household: derive_unit_input(household, doc["inputs"][slot], "2026")
    year = lambda **values: {name: {"2026": value} for name, value in values.items()}
    # 7 CFR 273.9(d)(3): the bills of a senior or disabled member, of nobody else
    people = {"old": year(age=60, other_medical_expenses=1200), "young": year(age=59, other_medical_expenses=2400),
              "lodger": year(age=80, other_medical_expenses=4800, child_support_expense=1200)}
    unit = lambda *members, **values: {"people": people, "spm_units": {"s": {"members": list(members), **year(**values)}}}
    for slot in ("snap_total_medical_expenses", "total_medical_expenses"):
        assert derive(slot, unit("old", "young")) == 100 and derive(slot, unit("young")) == 0
    assert derive("household_entitled_to_excess_medical_deduction", unit("old", "young")) is True
    assert derive("household_entitled_to_excess_medical_deduction", unit("young")) is False
    # (d)(4): what the household pays, once, and the bill only where that isn't stated and no subsidy is
    bill = {"spm_unit_pre_subsidy_childcare_expenses": 6000}
    for slot in ("dependent_care_deduction", "snap_allowable_monthly_dependent_care_expenses", "dependent_care_expenses_paid"):
        assert derive(slot, unit("old", childcare_expenses=1200, **bill)) == 100 and derive(slot, unit("old", **bill)) == 500
    left = lambda **values: [found["fields"] for found in open_fields(unit("old", **values), doc, "2026")]
    assert left(**bill, child_care_subsidies=3000) == [["child_care_subsidies"]]
    assert left(**bill) == left(**bill, child_care_subsidies=3000, childcare_expenses=3000) == left(child_care_subsidies=3000) == []
    # (d)(5): support that a member pays
    for slot in ("snap_allowable_monthly_child_support_payments", "average_monthly_child_support_paid"):
        assert derive(slot, unit("old")) == 0 and derive(slot, unit("lodger")) == 100


def test_snap_member_is_senior_or_disabled(m):
    """7 USC 2012(j): from 60 on, or by a disability that counts; what the caller says goes before the age."""
    spec = m.binding_set("us/snap", "facts").doc["inputs"]["snap_member_is_elderly_or_disabled"]
    says = lambda **facts: derive_person_input({name: {"2026": value} for name, value in facts.items()}, spec, "2026")
    assert says(age=60) is True and says(age=59) is False and says() is None
    assert says(age=70, is_usda_elderly=False) is False and says(age=70, is_usda_disabled=False) is True
    for fact in ("is_usda_disabled", "is_permanently_disabled_veteran"):
        assert says(age=40, **{fact: True}) is True
    for amount in ("ssi", "social_security_disability"):
        assert says(age=40, **{amount: 100}) is True and says(age=40, **{amount: 0}) is False
    for not_enough in spec["from"]["not_enough"]["any"]:
        assert says(age=40, **{not_enough: 1}) is False


def test_snap_reads_utility_costs_as_a_yes_and_new_yorks_place_by_county(m):
    inputs = m.binding_set("us/snap", "facts").doc["inputs"]
    heating = inputs["household_incurred_or_anticipated_heating_or_cooling_costs_separate_from_rent_or_mortgage"]
    assert heating["from"] == inputs["household_has_heating_and_cooling_costs_separate_from_rent_or_mortgage"]["from"]
    unit = {"people": {"a": {}}, "spm_units": {"s": {"members": ["a"]}}, "households": {"h": {"members": ["a"]}}}
    assert derive_unit_input(unit, heating, "2026") is None  # a request that says nothing sets nothing
    unit["people"]["a"]["heating_expense_person"] = {"2026": 600}
    assert derive_unit_input(unit, heating, "2026") is True
    city = inputs["household_resides_in_new_york_city"]
    island = inputs["household_resides_in_nassau_or_suffolk_county"]
    names = [k for k in city["map"] if k.endswith("_COUNTY_NY")]
    codes = [k for k in city["map"] if k.isdigit()]
    assert len(names) == len(codes) == 62 and set(island["map"]) == {*names, *codes}
    assert {k for k in names if city["map"][k]} == {f"{n}_COUNTY_NY" for n in ("BRONX", "KINGS", "NEW_YORK", "QUEENS", "RICHMOND")}
    assert {k for k in codes if city["map"][k]} == {"36005", "36047", "36061", "36081", "36085"}
    assert {k for k in island["map"] if island["map"][k]} == {"NASSAU_COUNTY_NY", "SUFFOLK_COUNTY_NY", "36059", "36103"}

    def place(**home):
        unit["households"]["h"] = {k: {"2026": v} for k, v in home.items()}
        return [derive_unit_input(unit, spec, "2026") for spec in (city, island)]

    assert place() == [None, None]
    assert place(county_str="KINGS_COUNTY_NY") == place(county_fips=36047) == place(county_fips="36047") == [True, False]
    assert place(county_str="SUFFOLK_COUNTY_NY") == [False, True]
    assert place(county_str="ERIE_COUNTY_NY", in_nyc=True) == [False, False]
    assert place(in_nyc=True) == [True, None]
    assert place(county_str="DENVER_COUNTY_CO") == [None, None]


def test_snap_reads_housing_cost_or_its_components(m):
    """A partner that sends rent and no housing_cost gets the shelter deduction PolicyEngine gives (axiom-api#323)."""
    spec = m.binding_set("us/snap", "facts").doc["inputs"]["shelter_costs"]
    renter = {"people": {"a": {"rent": {"2026": 12000}}}, "spm_units": {"s": {"members": ["a"]}}}
    assert derive_unit_input(renter, spec, "2026") == 1000
    renter["spm_units"]["s"]["housing_cost"] = {"2026": 6000}
    assert derive_unit_input(renter, spec, "2026") == 500
    # A housing_cost for another year is not one for 2026: PolicyEngine adds up 2026's rent.
    renter["spm_units"]["s"]["housing_cost"] = {"2025": 6000}
    assert derive_unit_input(renter, spec, "2026") == 1000


def facts_root(tmp_path, edit):
    root = copy_root(tmp_path / "map")
    path = root / "data/us/bindings/us/snap.facts.yaml"
    doc = yaml.safe_load(path.read_text())
    edit(doc)
    path.write_text(yaml.safe_dump(doc, sort_keys=False))
    return root


def codes(found, program="us/snap"):
    return {f.code for f in found if f.level == "error" and program in f.where}


def test_facts_checks(tmp_path):
    def edit(doc):
        doc["inputs"]["bad_scope"] = {"from": {"sum": ["age"], "scope": "spm_unit"}}
        doc["inputs"]["unknown"] = {"from": "no_such_field"}
        doc["unclear"] += [{"any": ["no_such_income"], "unless_sent": ["no_such_total"], "reason": "why"}, {"any": ["age"]}]
        doc["inputs"]["member_is_us_citizen"] = {"from": "age"}
        doc["presumptions"]["x"] = {"value": True, "presumption": "because"}
        doc["inputs"]["broken"] = {"from": {"count": "cats"}}
        doc["inputs"]["first_on_tax_unit"] = {"from": {"first": ["housing_cost", {"sum": ["eitc"], "scope": "spm_unit+members"}]}}
    root = facts_root(tmp_path, edit)
    assert {"spec-grammar", "unknown-presumption", "slot-bound-twice", "unknown-total"} <= codes(findings(load("us", root)))
    pytest.importorskip("policyengine_us")
    from axiom_mappings.validate import policyengine_system

    found = findings(load("us", root), system=policyengine_system())
    assert {"pe-entity", "unknown-pe-variable"} <= codes(found)
    assert any(f.code == "pe-entity" and "first_on_tax_unit" in f.where and "eitc" in f.message for f in found)
    assert any(f.code == "unknown-pe-variable" and "unclear" in f.where and "no_such_income" in f.message for f in found)
    # the shipped binding's components are on the SPM unit or its people, as spm_unit+members reads them
    assert not any("shelter_costs" in f.where for f in found)


def test_target_roots_must_exist_at_the_pin(tmp_path):
    corpus = tmp_path / "rulespec-us"
    (corpus / "us/statutes/26").mkdir(parents=True)
    (corpus / "us/statutes/26/1411.yaml").write_text("rules: []\n")
    root = copy_root(tmp_path / "map")
    pins = yaml.safe_load((root / "pins.yaml").read_text())
    pins["us"]["rulespec_us"] = None
    (root / "pins.yaml").write_text(yaml.safe_dump(pins))
    programs = yaml.safe_load((root / "data/us/programs.yaml").read_text())
    for p in programs["programs"]:
        p.pop("corpus_ref", None)  # read the plain directory, not a commit
    (root / "data/us/programs.yaml").write_text(yaml.safe_dump(programs))
    found = findings(load("us", root), corpus=corpus)
    missing = {f.message.split()[0] for f in found if f.code == "unknown-target-root"}
    assert missing == {"us:policies/irs/rev-proc-2025-32/standard-deduction", "us:statutes/26/3101/b/2"}


def test_a_facts_family_is_not_ready_while_it_presumes_an_expense_qualifies(m):
    report = readiness(m, "us/snap")
    assert report["bindings"]["facts"]["unacceptable"] == {"claimed-expense-qualifies": 3}
    assert not report["ready"]


def test_release_covers_facts_bindings(m, tmp_path):
    root = facts_root(tmp_path, lambda doc: doc["inputs"]["member_age"].update(period="monthly-from-annual"))
    assert load("us", root).release != m.release
