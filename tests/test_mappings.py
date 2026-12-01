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
}
ADDED_SINCE_SEED = {
    "us:statutes/26/24/h#ctc_refundable_per_child_cap_under_subsection_h",
    "us-co:statutes/39/39-22-104/1.7/a#individual_estate_trust_income_tax_rate_before_2020",
    "us-co:statutes/39/39-22-104/1.7/b#individual_estate_trust_income_tax_rate_before_2022",
    "us-co:statutes/39/39-22-104/3/p/7#ongoing_single_return_deduction_threshold",
    "us-co:statutes/39/39-22-104/3/p/7#ongoing_joint_return_deduction_threshold",
}

# Whole-state prefixes split by program after seeding (axiom-oracles branch
# claude/split-state-blanket-prefixes): the "us-xx:" rows removed, and the narrower rows that keep
# directories whose program the path does not settle.
PREFIXES_REMOVED_SINCE_SEED = {
    "us-al:",
    "us-ar:",
    "us-az:",
    "us-ca:",
    "us-co:",
    "us-ct:",
    "us-dc:",
    "us-de:",
    "us-fl:",
    "us-ga:",
    "us-id:",
    "us-il:",
    "us-in:",
    "us-ks:",
    "us-ma:",
    "us-md:",
    "us-mn:",
    "us-mt:",
    "us-ut:",
    "us-nc:",
    "us-nh:",
    "us-nj:",
    "us-ny:",
    "us-oh:",
    "us-ok:",
    "us-pa:",
    "us-sc:",
    "us-tn:",
    "us-tx:",
}
PREFIXES_ADDED_SINCE_SEED = {
    "us-al:regulations/alabama-administrative-code/660/",
    "us-az:regulations/aac/title-6/",
    "us-ca:regulations/cdss/eas/",
    "us-co:regulations/9-ccr-2503-5/",
    "us-co:statutes/39/39-1-",
    "us-co:statutes/39/39-10-",
    "us-co:statutes/39/39-11-",
    "us-co:statutes/39/39-12-",
    "us-co:statutes/39/39-13-",
    "us-co:statutes/39/39-14-",
    "us-co:statutes/39/39-2-",
    "us-co:statutes/39/39-20-",
    "us-co:statutes/39/39-21-",
    "us-co:statutes/39/39-24-",
    "us-co:statutes/39/39-26-",
    "us-co:statutes/39/39-27-",
    "us-co:statutes/39/39-28-",
    "us-co:statutes/39/39-29-",
    "us-co:statutes/39/39-3-",
    "us-co:statutes/39/39-30-",
    "us-co:statutes/39/39-31-",
    "us-co:statutes/39/39-32-",
    "us-co:statutes/39/39-36-",
    "us-co:statutes/39/39-37-",
    "us-co:statutes/39/39-4-",
    "us-co:statutes/39/39-5-",
    "us-co:statutes/39/39-6-",
    "us-co:statutes/39/39-7-",
    "us-co:statutes/39/39-8-",
    "us-co:statutes/39/39-9-",
    "us-ct:policies/dss/program-standards/",
    "us-ct:policies/dss/upm/",
    "us-ct:statutes/17b-104#",
    "us-de:regulations/title-16/4000-financial-responsibility/",
    "us-fl:policies/dcf/ess-program-policy-manual/1400-technical-requirements-cic-rap/",
    "us-fl:policies/dcf/ess-program-policy-manual/1600-assets-cic-rap/",
    "us-fl:policies/dcf/ess-program-policy-manual/200-general-program-information/",
    "us-fl:policies/dcf/ess-program-policy-manual/2400-budgeting-income/",
    "us-fl:policies/dcf/ess-program-policy-manual/2600-calculation-of-benefits/",
    "us-fl:policies/dcf/ess-program-policy-manual/appendix-a-12-state-funded-programs-eligibility-standards/",
    "us-il:policies/dhs/csmm/",
    "us-in:statutes/12-15-32-6#",
    "us-in:statutes/12-15-32-6/",
    "us-nh:regulations/he-w-700/742/",
    "us-tn:regulations/1240-01/04/",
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
    added_prefixes = [e for e in exported["prefixes"] if key(e) in PREFIXES_ADDED_SINCE_SEED]
    assert len(added_prefixes) == len(PREFIXES_ADDED_SINCE_SEED)
    assert all(e["mapping_type"] == "not_comparable" for e in added_prefixes)
    assert not {key(e) for e in exported["prefixes"]} & PREFIXES_REMOVED_SINCE_SEED
    seeded_prefixes = [e for e in original["prefixes"] if key(e) not in PREFIXES_REMOVED_SINCE_SEED]
    assert norm([e for e in exported["prefixes"] if key(e) not in PREFIXES_ADDED_SINCE_SEED]) == norm(seeded_prefixes)
