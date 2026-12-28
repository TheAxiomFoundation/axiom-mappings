"""The facts profile: axiom-api's grammar, one semantics in Python and TypeScript, an exact export."""

import json
from pathlib import Path

import pytest
import yaml

from axiom_mappings import load
from axiom_mappings.bindings import findings
from axiom_mappings.export.axiom_api import serving_maps, write
from axiom_mappings.facts import conformance_cases, derive_person_input, derive_unit_input, fields, grammar_errors, run_case, same, short_period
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
            "any-below-zero-as-a-text", "any-a-hexadecimal-text", "any-digits-of-another-script",
            "any-a-whole-number-that-rounds-to-the-largest", "any-of-the-first-unit-by-its-number",
            "map-an-any-and-a-size-that-is-a-number", "map-a-personal-any-for-one-fixed-person",
            "any-a-year-in-its-long-text", "two-values-for-one-period", "map-a-personal-any-for-a-fixed-person-beside-a-count",
            "map-an-any-and-a-count-under-another-name", "map-a-personal-any-that-the-package-sets-too"} <= names
    # the monthly gotcha as a unit test: period monthly does not divide
    household = {"spm_units": {"s": {"x": {"2026": 1200}}}}
    assert derive_unit_input(household, {"from": "x", "period": "monthly"}, "2026") == 1200
    assert derive_unit_input(household, {"from": "x", "period": "monthly-from-annual", "round": "cents"}, "2026") == 100
    # a name is a number only up to ten digits: Python can't turn a very long one into a number at all
    household = {"spm_units": {"s": {"members": ["a"]}, "9" * 4301: {"members": ["a", "b"]}}}
    assert derive_unit_input(household, {"from": {"count": "spm_unit.members"}}, "2026") == 1
    assert derive_unit_input({"spm_units": {"12345678901": {"x": {"2026": 1}}, "7": {"x": {"2026": 2}}}}, {"from": "x"}, "2026") == 2


def test_periods_are_read_as_axiom_api_does():
    same_text = {"year:2026": "2026", "year:2026:1": "2026", "year:2026-01": "2026", "month:2026-03": "2026-03", "month:2026-3:1": "2026-03", "2026-3": "2026-03"}
    for text, short in same_text.items():
        assert short_period(text) == short, text
    for text in ("2026", "2026-03", "2026-13", "2026-00", "2026-003", "month:2026", "year:2026-03", "year:2026:2", "day:2026-03-01", "ETERNITY", "Year:2026", "year: 2026", "year:2026\n", "\u0662026"):
        assert short_period(text) == text, text


def test_an_amount_is_read_as_javascript_has_it():
    says = lambda value: derive_person_input({"x": {"2026": value}}, {"from": {"any": ["x"]}}, "2026")
    assert says(79 * 10**27) is True and says(79 * 10**27 + 10**15) is None  # the first rounds to the limit, the second above it
    assert says(10**400) is None and says(-(10**400)) is None
    assert says(1e-29) is False and says("0." + "0" * 28 + "1") is False and says(1e-28) is True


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
    for names in ("ssi", [7], ["ssi", None], [["ssi"]]):  # a list of field names, and nothing else
        assert grammar_errors({"from": {"any": names}}, "x") and grammar_errors({"from": {"sum": names}}, "x"), names
    assert grammar_errors({"from": either, "notes": "A telephone."}, "x") == []
    for notes in (False, None, 7, ["A telephone."]):
        assert grammar_errors({"from": either, "notes": notes}, "x") and grammar_errors({"from": "a", "notes": notes}, "x"), notes
    for beside in ({"map": {"true": False}}, {"map": {"true": False}, "map_default": True}, {"period": "monthly-from-annual"}, {"round": "cents"}):
        assert grammar_errors({"from": either, **beside}, "x"), beside  # nothing reads them there
    assert grammar_errors({"from": {"any": ["a"], "scope": "planet"}}, "x")
    assert grammar_errors({"from": {"first": ["a", {"any": ["b"]}]}}, "x")
    assert fields({"from": either}) == ["has_phone_expense", "phone_expense"]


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
        doc["inputs"]["member_is_us_citizen"] = {"from": "age"}
        doc["presumptions"]["x"] = {"value": True, "presumption": "because"}
        doc["inputs"]["broken"] = {"from": {"count": "cats"}}
        doc["inputs"]["household_size"] = {"from": "spm_unit_size"}
        doc["inputs"]["somebody_is_disabled"] = {"from": {"any": ["is_disabled"]}}
        doc["inputs"]["first_on_tax_unit"] = {"from": {"first": ["housing_cost", {"sum": ["eitc"], "scope": "spm_unit+members"}]}}
    root = facts_root(tmp_path, edit)
    assert {"spec-grammar", "unknown-presumption", "slot-bound-twice", "uncounted-any"} <= codes(findings(load("us", root)))
    pytest.importorskip("policyengine_us")
    from axiom_mappings.validate import policyengine_system

    found = findings(load("us", root), system=policyengine_system())
    assert {"pe-entity", "unknown-pe-variable"} <= codes(found)
    assert any(f.code == "pe-entity" and "first_on_tax_unit" in f.where and "eitc" in f.message for f in found)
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
    assert report["bindings"]["facts"]["unacceptable"] == {"claimed-expense-qualifies": 1}
    assert not report["ready"]


def test_release_covers_facts_bindings(m, tmp_path):
    root = facts_root(tmp_path, lambda doc: doc["inputs"]["member_age"].update(period="monthly-from-annual"))
    assert load("us", root).release != m.release
