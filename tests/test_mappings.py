import shutil
from pathlib import Path

import pytest
import yaml

from axiom_mappings import ROOT, load, matches
from axiom_mappings.validate import coverage, validate


@pytest.fixture(scope="module")
def m():
    return load("us")


def copy_root(tmp_path: Path) -> Path:
    for name in ("data", "schema"):
        shutil.copytree(ROOT / name, tmp_path / name)
    shutil.copy(ROOT / "pins.yaml", tmp_path / "pins.yaml")
    return tmp_path


def edit(root: Path, table: str, fn) -> None:
    path = root / "data" / "us" / f"{table}.yaml"
    data = yaml.safe_load(path.read_text())
    fn(data[table])
    path.write_text(yaml.safe_dump(data, sort_keys=False))


def errors(findings):
    return {f.code for f in findings if f.level == "error"}


def test_seeded_tables_load(m):
    assert len(m.concepts) >= 30 and len(m.inputs) >= 200 and len(m.outputs) >= 3000 and len(m.parameters) >= 700
    assert [r["priority"] for r in m.inputs] == sorted(r["priority"] for r in m.inputs)
    # The guard that a pin moves deliberately. The basis is the pair PolicyEngine's
    # household API runs, where Door 1 serves: 2.94.7 breaks on core 3.34, so core
    # is pinned with it.
    assert (m.pins["policyengine_us"], m.pins["policyengine_core"]) == ("2.94.7", "3.33.1")


def test_the_committed_data_has_no_errors():
    findings, _ = validate("us")
    assert errors(findings) == set()


def test_match_kinds():
    rule = lambda kind, value: {"match": {"kind": kind, "value": value}}
    assert matches(rule("exact", "household_size"), "household_size")
    assert not matches(rule("exact", "household_size"), "us:x#input.household_size")
    assert matches(rule("suffix", "household_size"), "us:x#input.household_size")
    assert matches(rule("substring", "wages"), "employee_wages_received")


def test_lowest_priority_wins(m):
    slot = "us-co:policies/x#input.snap_gross_monthly_earned_income"
    rules = m.rules_for_slot(slot)
    assert rules and m.rule_for_slot(slot) is rules[0]
    assert [r["priority"] for r in rules] == sorted(r["priority"] for r in rules)


def test_concept_policyengine_lookup_is_per_entity(m):
    rent = "axiom:housing/household#rent_paid"
    assert m.policyengine_variable(rent, "person") == "pre_subsidy_rent"
    assert m.policyengine_variable(rent, "spm_unit") == "housing_cost"
    assert m.policyengine_variable(rent, "tax_unit") is None


def test_validator_catches_duplicate_priority_and_unknown_concept(tmp_path):
    root = copy_root(tmp_path)

    def corrupt(rows):
        rows[1]["priority"] = rows[0]["priority"]
        concept_rule = next(r for r in rows if r["source"]["kind"] == "concept")
        concept_rule["source"]["concept"] = "axiom:nowhere/person#nothing"

    edit(root, "inputs", corrupt)
    found = errors(validate("us", root)[0])
    assert {"duplicate-input-priority", "unknown-concept"} <= found


def test_schema_requires_a_policyengine_variable_on_direct_mappings(tmp_path):
    root = copy_root(tmp_path)
    edit(root, "outputs", lambda rows: next(r for r in rows if r["type"] == "direct_variable").pop("policyengine_variable"))
    assert "schema" in errors(validate("us", root)[0])


def test_coverage_reports_covered_missing_and_ambiguous(m):
    compiled = {"metadata": {"input_catalog": [
        {"slot": "household_size", "request_names": ["household_size"]},
        {"slot": "no_rule_matches_this_slot_xyz", "request_names": []},
    ]}}
    report = coverage(m, compiled)
    assert report["slots"] == 2 and report["covered"] == 1
    assert report["missing"] == ["no_rule_matches_this_slot_xyz"]


@pytest.mark.skipif(not __import__("importlib").util.find_spec("policyengine_us"), reason="needs policyengine-us")
def test_policyengine_checks_pass_and_flag_unprojected_entity_mismatch(tmp_path):
    findings, _ = validate("us", policyengine=True)
    assert errors(findings) == set()
    root = copy_root(tmp_path)
    edit(root, "outputs", lambda rows: next(r for r in rows if r.get("entity_projection")).pop("entity_projection"))
    assert "pe-entity" in errors(validate("us", root, policyengine=True)[0])


def test_both_halves_of_the_policyengine_pair_are_checked(tmp_path):
    from axiom_mappings.validate import _version_findings

    root = copy_root(tmp_path)
    pins = yaml.safe_load((root / "pins.yaml").read_text())
    pins["us"]["policyengine_core"] = "0.0.0"
    (root / "pins.yaml").write_text(yaml.safe_dump(pins, sort_keys=False))
    messages = [f.message for f in _version_findings(load("us", root)) if f.code == "policyengine-version"]
    assert any(message.startswith("installed policyengine-core ") and message.endswith(", pinned 0.0.0")
               for message in messages)


def test_release_is_a_stable_content_hash(m, tmp_path):
    assert m.release.startswith("us-") and m.release == load("us").release
    root = copy_root(tmp_path)
    edit(root, "presumptions", lambda rows: rows[0].__setitem__("disclosure", "changed"))
    assert load("us", root).release != m.release


def test_crosswalk_maps_existing_vocabularies_onto_shared_causes(m):
    assert m.classify("axiom-oracles-disposition-kind", "axiom_encoding_gap") == "axiom-encoding-wrong"
    assert m.classify("axiom-api-known-reason", "allotment-rounding") == "convention"
    assert m.classify("axiom-api-known-reason", "something-new") == "unclassified"


def test_validator_rejects_unknown_presumption_and_cause(tmp_path):
    root = copy_root(tmp_path)
    edit(root, "inputs", lambda rows: next(r for r in rows if r["source"]["kind"] == "constant")["source"]
         .__setitem__("presumption", "not-a-presumption"))
    tax = root / "data" / "taxonomy.yaml"
    data = yaml.safe_load(tax.read_text())
    data["crosswalk"]["axiom-api-known-reason"]["allotment-rounding"] = "not-a-cause"
    tax.write_text(yaml.safe_dump(data, sort_keys=False))
    assert {"unknown-presumption", "unknown-cause"} <= errors(validate("us", root)[0])


def test_readiness_counts_slot_kinds_and_supplied_parameters(m):
    from axiom_mappings.readiness import readiness

    compiled = {"metadata": {"input_catalog": [
        {"slot": "household_size", "request_names": ["household_size"]},
        {"slot": "no_rule_matches_this_slot_xyz", "request_names": []},
    ]}}
    tax = readiness(m, "us/federal-income-tax", compiled)  # no bindings: the global slot rules are read
    assert tax["inputs"]["slots"] == 2 and tax["inputs"]["missing"] == 1 and not tax["ready"]
    assert tax["supplied_parameters"] == 54 and tax["supplied_matching_a_counterpart"] > 0
    assert readiness(m, "us-co/snap-fy2026", compiled)["inputs"] is None  # bindings take precedence


def test_program_lookup_by_consumer_name(m):
    assert m.program_for("policyengine-axiom", "us-oasdi-wage-tax")["id"] == "us/oasdi-employee-tax"


def test_findings_are_filed_once_and_looked_up(m):
    assert m.cause_of("us/ctc", "ctc_refundable_maximum") == "axiom-encoding-wrong"
    assert m.cause_of("us/ctc", "ctc_maximum") == "unclassified"
    assert "1343" in m.known_finding("us/ctc", "ctc_refundable_maximum")["issue"]


ORACLES = Path.home() / "axiom-oracles"
# Rows the map gained after it was seeded from oracles, each reviewed (its rationale says why), and the
# seeded not-comparable rows they replaced. With renames.yaml, these are the whole difference between the
# export and the seeded registry.
RECLASSIFIED_SINCE_SEED = {
    "us-co:statutes/39/39-22-104/1.7/a#individual_estate_trust_income_tax_rate_before_2020",
    "us-co:statutes/39/39-22-104/1.7/b#individual_estate_trust_income_tax_rate_before_2022",
    "us-co:statutes/39/39-22-104/3/p/7#ongoing_single_return_deduction_threshold",
    "us-co:statutes/39/39-22-104/3/p/7#ongoing_joint_return_deduction_threshold",
    # Parameter counterparts verified against policyengine-us 2.162.1 (2026-12-02).
    "us:regulations/7-cfr/273/10#snap_allotment_net_income_reduction_rate",
    "us:regulations/7-cfr/273/10#snap_earned_income_deduction_rate_for_net_income",
    "us:regulations/7-cfr/273/10#snap_excess_shelter_income_share",
    "us:regulations/7-cfr/273/10#snap_medical_expense_threshold",
    "us:regulations/7-cfr/273/10#snap_minimum_benefit_household_size_limit",
    "us:regulations/7-cfr/273/10#snap_minimum_benefit_rate",
    "us:statutes/7/2017/a#snap_minimum_allotment_rate",
    "us:statutes/7/2017/a#snap_minimum_allotment_household_size_limit",
    "us-nc:policies/dhhs/fns/fns-360-determining-benefit-levels/page-8#fns_allotment_income_reduction_rate",
    "us-nc:policies/dhhs/fns/fns-390-resources/page-1#regular_fns_unit_resource_limit",
    "us-nc:policies/dhhs/fns/fns-390-resources/page-1#elderly_or_specified_person_fns_unit_resource_limit",
    "us-sc:policies/dss/snap-policy-manual/page-159#mandatory_utility_allowance_amount",
    "us-sc:policies/dss/snap-policy-manual/page-159#basic_utility_allowance_amount",
    "us-sc:policies/dss/snap-policy-manual/page-159#telephone_allowance_amount",
    "us-sc:policies/dss/snap-policy-manual/page-169#standard_medical_deduction_amount",
    "us-sc:policies/dss/snap-policy-manual/page-445#maximum_homeless_shelter_deduction",
    "us-sc:policies/dss/snap-policy-manual/page-180#homeless_shelter_deduction_cap",
    "us-sc:policies/dss/snap-policy-manual/page-377#maximum_excess_shelter_deduction",
    "us-sc:policies/dss/snap-policy-manual/page-160#earned_income_deduction_rate",
    "us-sc:policies/dss/snap-policy-manual/page-160#shelter_excess_income_fraction",
    "us-sc:policies/dss/snap-policy-manual/page-180#medical_expense_disregard_threshold",
    "us-sc:policies/dss/snap-policy-manual/page-128#gross_income_standard_percentage",
    "us-ga:policies/dfcs/snap/standard-utility-allowances#ga_heating_cooling_standard_utility_allowance_amount",
    "us-ga:policies/dfcs/snap/standard-utility-allowances#ga_limited_standard_utility_allowance_amount",
    "us-ga:policies/dfcs/snap/standard-utility-allowances#ga_telephone_standard_amount",
    "us-ga:policies/dfcs/snap/3618#homeless_shelter_deduction_amount",
    "us-ga:policies/dfcs/snap/3614#standard_medical_deduction_net_amount",
    "us-ga:policies/dfcs/snap/3614#medical_expense_disregard",
    "us-ga:policies/dfcs/snap/3612#earned_income_deduction_rate",
    "us-fl:policies/dcf/ess-program-policy-manual/appendix-a-1-food-assistance-income-eligibility-standards-and-deductions/page-1#standard_utility_allowance",
    "us-fl:policies/dcf/ess-program-policy-manual/appendix-a-1-food-assistance-income-eligibility-standards-and-deductions/page-1#basic_utility_allowance",
    "us-fl:policies/dcf/ess-program-policy-manual/appendix-a-1-food-assistance-income-eligibility-standards-and-deductions/page-1#telephone_standard",
    "us-fl:policies/dcf/ess-program-policy-manual/appendix-a-1-food-assistance-income-eligibility-standards-and-deductions/page-1#homeless_income_deduction",
    "us-fl:policies/dcf/ess-program-policy-manual/appendix-a-1-food-assistance-income-eligibility-standards-and-deductions/page-1#gross_income_limit_130_percent_rate",
    "us-fl:policies/dcf/ess-program-policy-manual/appendix-a-1-food-assistance-income-eligibility-standards-and-deductions/page-1#net_income_limit_100_percent_rate",
    "us-co:regulations/10-ccr-2506-1/4.407.6#snap_medical_deduction_threshold",
    "us-md:policies/dhs/fia/snap/standard-utility-allowances#md_standard_utility_allowance_amount",
    "us-md:policies/dhs/fia/snap/standard-utility-allowances#md_limited_utility_allowance_amount",
    "us-md:policies/dhs/fia/snap/standard-utility-allowances#md_telephone_allowance_amount",
    "us-az:policies/des/faa5/na-eligibility-and-benefit-determination/benefit-amount#net_income_reduction_rate",
    "us-az:policies/des/faa5/na-eligibility-and-benefit-determination/net-income-test#na_earned_income_deduction_rate",
    "us:policies/irs/rev-proc-2025-32/standard-deduction#unmarried_individual_standard_deduction_amount",
    "us:policies/irs/rev-proc-2025-32/standard-deduction#married_filing_separately_standard_deduction_amount",
    "us:policies/irs/rev-proc-2025-32/standard-deduction#head_of_household_standard_deduction_amount",
    "us:policies/irs/rev-proc-2025-32/standard-deduction#joint_or_surviving_spouse_standard_deduction_amount",
    "us:policies/irs/rev-proc-2025-32/standard-deduction#additional_standard_deduction_amount",
    "us:policies/irs/rev-proc-2025-32/standard-deduction#additional_standard_deduction_amount_unmarried_not_surviving_spouse",
    "us:policies/irs/rev-proc-2025-32/standard-deduction#dependent_standard_deduction_floor_amount",
    "us:policies/irs/rev-proc-2025-32/standard-deduction#dependent_earned_income_addition_amount",
    "us:policies/irs/rev-proc-2025-32/qualified-business-income#qualified_business_income_threshold_joint",
    "us:policies/irs/rev-proc-2025-32/qualified-business-income#qualified_business_income_threshold_separate",
    "us:policies/irs/rev-proc-2025-32/qualified-business-income#qualified_business_income_threshold_all_other",
    "us:policies/irs/rev-proc-2025-32/qualified-business-income#qualified_business_income_phase_in_width_joint",
    "us:policies/irs/rev-proc-2025-32/qualified-business-income#qualified_business_income_phase_in_width_separate",
    "us:policies/irs/rev-proc-2025-32/qualified-business-income#qualified_business_income_phase_in_width_all_other",
    "us:policies/irs/notice-2025-67/savers-credit#savers_credit_50_percent_agi_limit_joint",
    "us:policies/irs/notice-2025-67/savers-credit#savers_credit_50_percent_agi_limit_head_of_household",
    "us:policies/irs/notice-2025-67/savers-credit#savers_credit_50_percent_agi_limit_all_other",
    "us:policies/irs/notice-2025-67/savers-credit#savers_credit_20_percent_agi_limit_joint",
    "us:policies/irs/notice-2025-67/savers-credit#savers_credit_20_percent_agi_limit_head_of_household",
    "us:policies/irs/notice-2025-67/savers-credit#savers_credit_20_percent_agi_limit_all_other",
    "us:policies/irs/notice-2025-67/savers-credit#savers_credit_10_percent_agi_limit_joint",
    "us:policies/irs/notice-2025-67/savers-credit#savers_credit_10_percent_agi_limit_head_of_household",
    "us:policies/irs/notice-2025-67/savers-credit#savers_credit_10_percent_agi_limit_all_other",
    "us:statutes/7/2014/d#student_child_income_age_limit",
    "us:statutes/7/2017/a#snap_household_food_contribution_rate",
}
ADDED_SINCE_SEED = {
    "us:statutes/26/24/h#ctc_refundable_per_child_cap_under_subsection_h",
    "us-co:statutes/39/39-22-104/1.7/a#individual_estate_trust_income_tax_rate_before_2020",
    "us-co:statutes/39/39-22-104/1.7/b#individual_estate_trust_income_tax_rate_before_2022",
    "us-co:statutes/39/39-22-104/3/p/7#ongoing_single_return_deduction_threshold",
    "us-co:statutes/39/39-22-104/3/p/7#ongoing_joint_return_deduction_threshold",
    # Parameter counterparts verified against policyengine-us 2.162.1 (2026-12-02).
    "us:regulations/7-cfr/273/10#snap_allotment_net_income_reduction_rate",
    "us:regulations/7-cfr/273/10#snap_earned_income_deduction_rate_for_net_income",
    "us:regulations/7-cfr/273/10#snap_excess_shelter_income_share",
    "us:regulations/7-cfr/273/10#snap_medical_expense_threshold",
    "us:regulations/7-cfr/273/10#snap_minimum_benefit_household_size_limit",
    "us:regulations/7-cfr/273/10#snap_minimum_benefit_rate",
    "us:statutes/7/2017/a#snap_minimum_allotment_rate",
    "us:statutes/7/2017/a#snap_minimum_allotment_household_size_limit",
    "us-nc:policies/dhhs/fns/fns-360-determining-benefit-levels/page-8#fns_allotment_income_reduction_rate",
    "us-nc:policies/dhhs/fns/fns-390-resources/page-1#regular_fns_unit_resource_limit",
    "us-nc:policies/dhhs/fns/fns-390-resources/page-1#elderly_or_specified_person_fns_unit_resource_limit",
    "us-sc:policies/dss/snap-policy-manual/page-159#mandatory_utility_allowance_amount",
    "us-sc:policies/dss/snap-policy-manual/page-159#basic_utility_allowance_amount",
    "us-sc:policies/dss/snap-policy-manual/page-159#telephone_allowance_amount",
    "us-sc:policies/dss/snap-policy-manual/page-169#standard_medical_deduction_amount",
    "us-sc:policies/dss/snap-policy-manual/page-445#maximum_homeless_shelter_deduction",
    "us-sc:policies/dss/snap-policy-manual/page-180#homeless_shelter_deduction_cap",
    "us-sc:policies/dss/snap-policy-manual/page-377#maximum_excess_shelter_deduction",
    "us-sc:policies/dss/snap-policy-manual/page-160#earned_income_deduction_rate",
    "us-sc:policies/dss/snap-policy-manual/page-160#shelter_excess_income_fraction",
    "us-sc:policies/dss/snap-policy-manual/page-180#medical_expense_disregard_threshold",
    "us-sc:policies/dss/snap-policy-manual/page-128#gross_income_standard_percentage",
    "us-ga:policies/dfcs/snap/standard-utility-allowances#ga_heating_cooling_standard_utility_allowance_amount",
    "us-ga:policies/dfcs/snap/standard-utility-allowances#ga_limited_standard_utility_allowance_amount",
    "us-ga:policies/dfcs/snap/standard-utility-allowances#ga_telephone_standard_amount",
    "us-ga:policies/dfcs/snap/3618#homeless_shelter_deduction_amount",
    "us-ga:policies/dfcs/snap/3614#standard_medical_deduction_net_amount",
    "us-ga:policies/dfcs/snap/3614#medical_expense_disregard",
    "us-ga:policies/dfcs/snap/3612#earned_income_deduction_rate",
    "us-fl:policies/dcf/ess-program-policy-manual/appendix-a-1-food-assistance-income-eligibility-standards-and-deductions/page-1#standard_utility_allowance",
    "us-fl:policies/dcf/ess-program-policy-manual/appendix-a-1-food-assistance-income-eligibility-standards-and-deductions/page-1#basic_utility_allowance",
    "us-fl:policies/dcf/ess-program-policy-manual/appendix-a-1-food-assistance-income-eligibility-standards-and-deductions/page-1#telephone_standard",
    "us-fl:policies/dcf/ess-program-policy-manual/appendix-a-1-food-assistance-income-eligibility-standards-and-deductions/page-1#homeless_income_deduction",
    "us-fl:policies/dcf/ess-program-policy-manual/appendix-a-1-food-assistance-income-eligibility-standards-and-deductions/page-1#gross_income_limit_130_percent_rate",
    "us-fl:policies/dcf/ess-program-policy-manual/appendix-a-1-food-assistance-income-eligibility-standards-and-deductions/page-1#net_income_limit_100_percent_rate",
    "us-co:regulations/10-ccr-2506-1/4.407.6#snap_medical_deduction_threshold",
    "us-md:policies/dhs/fia/snap/standard-utility-allowances#md_standard_utility_allowance_amount",
    "us-md:policies/dhs/fia/snap/standard-utility-allowances#md_limited_utility_allowance_amount",
    "us-md:policies/dhs/fia/snap/standard-utility-allowances#md_telephone_allowance_amount",
    "us-az:policies/des/faa5/na-eligibility-and-benefit-determination/benefit-amount#net_income_reduction_rate",
    "us-az:policies/des/faa5/na-eligibility-and-benefit-determination/net-income-test#na_earned_income_deduction_rate",
    "us:policies/irs/rev-proc-2025-32/standard-deduction#unmarried_individual_standard_deduction_amount",
    "us:policies/irs/rev-proc-2025-32/standard-deduction#married_filing_separately_standard_deduction_amount",
    "us:policies/irs/rev-proc-2025-32/standard-deduction#head_of_household_standard_deduction_amount",
    "us:policies/irs/rev-proc-2025-32/standard-deduction#joint_or_surviving_spouse_standard_deduction_amount",
    "us:policies/irs/rev-proc-2025-32/standard-deduction#additional_standard_deduction_amount",
    "us:policies/irs/rev-proc-2025-32/standard-deduction#additional_standard_deduction_amount_unmarried_not_surviving_spouse",
    "us:policies/irs/rev-proc-2025-32/standard-deduction#dependent_standard_deduction_floor_amount",
    "us:policies/irs/rev-proc-2025-32/standard-deduction#dependent_earned_income_addition_amount",
    "us:policies/irs/rev-proc-2025-32/qualified-business-income#qualified_business_income_threshold_joint",
    "us:policies/irs/rev-proc-2025-32/qualified-business-income#qualified_business_income_threshold_separate",
    "us:policies/irs/rev-proc-2025-32/qualified-business-income#qualified_business_income_threshold_all_other",
    "us:policies/irs/rev-proc-2025-32/qualified-business-income#qualified_business_income_phase_in_width_joint",
    "us:policies/irs/rev-proc-2025-32/qualified-business-income#qualified_business_income_phase_in_width_separate",
    "us:policies/irs/rev-proc-2025-32/qualified-business-income#qualified_business_income_phase_in_width_all_other",
    "us:policies/irs/notice-2025-67/savers-credit#savers_credit_50_percent_agi_limit_joint",
    "us:policies/irs/notice-2025-67/savers-credit#savers_credit_50_percent_agi_limit_head_of_household",
    "us:policies/irs/notice-2025-67/savers-credit#savers_credit_50_percent_agi_limit_all_other",
    "us:policies/irs/notice-2025-67/savers-credit#savers_credit_20_percent_agi_limit_joint",
    "us:policies/irs/notice-2025-67/savers-credit#savers_credit_20_percent_agi_limit_head_of_household",
    "us:policies/irs/notice-2025-67/savers-credit#savers_credit_20_percent_agi_limit_all_other",
    "us:policies/irs/notice-2025-67/savers-credit#savers_credit_10_percent_agi_limit_joint",
    "us:policies/irs/notice-2025-67/savers-credit#savers_credit_10_percent_agi_limit_head_of_household",
    "us:policies/irs/notice-2025-67/savers-credit#savers_credit_10_percent_agi_limit_all_other",
    "us:statutes/7/2014/d#student_child_income_age_limit",
    "us:statutes/7/2017/a#snap_household_food_contribution_rate",
}


@pytest.mark.skipif(not (ORACLES / ".git").exists(), reason="needs a local axiom-oracles clone")
def test_export_reproduces_the_oracles_registry_it_was_seeded_from(m):
    """Lossless round trip: oracles can read the map instead of its own file with no change in behaviour."""
    import subprocess

    from axiom_mappings.export import oracles_registry

    commit = m.pins["seeded_from"]["commit"]
    raw = subprocess.check_output(["git", "-C", str(ORACLES), "show", f"{commit}:axiom_oracles/bridges/mappings/us.yaml"], text=True)
    original = yaml.safe_load(raw)
    for row in original["mappings"]:  # ids the map changed since seeding, each a reviewed rename
        if "legal_id" in row:
            row["legal_id"] = m.current_id(row["legal_id"])
    exported = oracles_registry(m)

    def key(e):
        return e.get("legal_id") or e.get("legal_id_prefix")

    def norm(rows):
        return sorted((key(e), yaml.safe_dump(e, sort_keys=True)) for e in rows)

    added = [e for e in exported["mappings"] if key(e) in ADDED_SINCE_SEED]
    assert len(added) == len(ADDED_SINCE_SEED)
    assert all(e["mapping_type"] == "parameter_value" for e in added if key(e) in RECLASSIFIED_SINCE_SEED)
    seeded = [e for e in original["mappings"] if key(e) not in RECLASSIFIED_SINCE_SEED]
    assert norm([e for e in exported["mappings"] if key(e) not in ADDED_SINCE_SEED]) == norm(seeded)
    assert norm(exported["prefixes"]) == norm(original["prefixes"])
