"""PolicyEngine's side of ``verify parameters`` read from the YAML files, without installing PolicyEngine."""

import dataclasses
import textwrap
from pathlib import Path

import pytest

from axiom_mappings import load
from axiom_mappings.verify.offline import OfflineParameters
from axiom_mappings.verify.parameters import (
    Target,
    Version,
    _cells,
    _explicit_until,
    _pe_series,
    compare,
    verify,
)

AS_OF = "2026-09-30"


def write(root: Path, rel: str, text: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(text))


@pytest.fixture
def tree(tmp_path):
    root = tmp_path / "parameters"
    write(root, "gov/usda/snap/index.yaml", """\
        description: SNAP
        metadata:
          label: SNAP
        """)
    # A breakdown node: plain keys, then instants.
    write(root, "gov/usda/snap/standard.yaml", """\
        description: Standard deduction.
        CONTIGUOUS_US:
          1:
            2024-10-01: 204
            2025-10-01: 209
        AK:
          1:
            2025-10-01: 358
        """)
    # A leaf with values and uprating metadata.
    write(root, "gov/usda/snap/homeless.yaml", """\
        description: Homeless shelter deduction.
        values:
          2024-10-01: 190.30
          2025-10-01:
            value: 198.99
            metadata:
              reference: x
          2026-10-01: expected
        metadata:
          unit: currency-USD
          uprating: gov.bls.cpi.cpi_u
        """)
    # Metadata propagated to the leaves below a node.
    write(root, "gov/usda/snap/utility.yaml", """\
        metadata:
          propagate_metadata_to_children: true
          uprating: gov.usda.snap.uprating
          label: never propagated
        main:
          VT:
            2024-10-01: 900
            2025-10-01: 1000
        """)
    # A single-amount scale.
    write(root, "gov/states/ak/childcare.yaml", """\
        metadata:
          type: single_amount
          threshold_unit: year
          amount_unit: currency-USD
        brackets:
          - threshold:
              2010-01-01: 0
            amount:
              2010-01-01: 200
          - threshold:
              2010-01-01: 2
            amount:
              2010-01-01: 175
        """)
    # A marginal-rate scale.
    write(root, "gov/irs/rates.yaml", """\
        brackets:
          - threshold:
              2020-01-01: 0
            rate:
              2020-01-01: 0.1
          - threshold:
              2020-01-01: 100
            rate:
              2020-01-01: 0.2
        """)
    return root


def test_the_tree_has_policyengine_cores_shape(tree):
    pe = OfflineParameters(tree, version="9.9.9")
    standard = pe.get_parameter("gov.usda.snap.standard")
    assert type(standard).__name__ == "ParameterNode" and set(standard.children) == {"CONTIGUOUS_US", "AK"}
    leaf = pe.get_parameter("gov.usda.snap.standard.CONTIGUOUS_US.1")
    assert type(leaf).__name__ == "Parameter"
    assert [(p.instant_str, p.value) for p in leaf.values_list][:2] == [("2025-10-01", 209), ("2024-10-01", 204)]
    scale = pe.get_parameter("gov.states.ak.childcare")
    assert type(scale).__name__ == "ParameterScale" and len(scale.brackets) == 2
    assert type(pe.get_parameter("gov.states.ak.childcare[1].amount")).__name__ == "Parameter"
    with pytest.raises(KeyError):
        pe.get_parameter("gov.usda.snap.nothing")
    with pytest.raises(KeyError):
        pe.get_parameter("gov.nothing")


def test_values_follow_the_loading_rules(tree):
    pe = OfflineParameters(tree)
    homeless = pe.get_parameter("gov.usda.snap.homeless")
    # {value: ...} entries are read, `expected` entries skipped, metadata kept, 2015 backdated as policyengine-us does
    assert [(p.instant_str, p.value) for p in homeless.values_list] == [
        ("2025-10-01", 198.99), ("2024-10-01", 190.30), ("2015-01-01", 190.30)]
    assert homeless.metadata["unit"] == "currency-USD"
    vt = pe.get_parameter("gov.usda.snap.utility.main.VT")
    assert vt.metadata["uprating"] == "gov.usda.snap.uprating" and "label" not in vt.metadata
    assert pe.get_parameter("gov.usda.snap.standard.AK.1").metadata == {}
    assert [p.instant_str for p in OfflineParameters(tree, backdate_to=None)
            .get_parameter("gov.usda.snap.homeless").values_list] == ["2025-10-01", "2024-10-01"]


def test_series_and_scale_calc_go_through_verifys_own_reader(tree):
    pe = OfflineParameters(tree)
    assert _pe_series(pe, "gov.usda.snap.standard", ("CONTIGUOUS_US", 1)) == [
        ("2015-01-01", 204.0), ("2024-10-01", 204.0), ("2025-10-01", 209.0)]
    assert _pe_series(pe, "gov.states.ak.childcare", ("calc", 0)) == [("2010-01-01", 200.0)]
    assert _pe_series(pe, "gov.states.ak.childcare", ("calc", 2)) == [("2010-01-01", 175.0)]
    assert _pe_series(pe, "gov.states.ak.childcare.amounts", ("amounts", 1))[-1] == ("2010-01-01", 175.0)
    assert _pe_series(pe, "gov.irs.rates", ("calc", 150))[-1] == ("2020-01-01", 20.0)
    assert _pe_series(pe, "gov.usda.snap.standard", ("XX", 1)).startswith("PolicyEngine:")


def test_uprated_cells_end_at_their_last_explicit_value(tree):
    pe = OfflineParameters(tree)
    assert _explicit_until(pe, "gov.usda.snap.homeless", ()) == "2025-10-01"
    assert _explicit_until(pe, "gov.usda.snap.utility.main", ("VT",)) == "2025-10-01"
    assert _explicit_until(pe, "gov.usda.snap.standard", ("CONTIGUOUS_US", 1)) is None
    assert _explicit_until(object(), "gov.usda.snap.homeless", ()) is None  # the runtime reads uprated values itself


def test_an_axiom_change_after_the_last_explicit_value_is_a_projection_offline():
    """Offline, PolicyEngine's value after an uprated cell's last explicit entry is unknown: never a verdict."""
    t = Target("gov.x", (), "snap", comparison="money")
    t.versions += [Version("2024-10-01", None, 100.0, "a#x"), Version("2025-10-01", None, 110.0, "b#x")]
    t.axiom_ids += ["a#x", "b#x"]
    pe = [("2024-10-01", 100.0)]
    assert compare(t, pe, AS_OF)["verdict"] == "stale-pe"
    r = compare(t, pe, AS_OF, pe_explicit_until="2024-10-01")
    assert r["verdict"] == "match" and r["projected"] == {"stale-pe": 1}


def test_verify_runs_offline_end_to_end(tree, tmp_path):
    corpus = tmp_path / "rulespec-us"
    write(corpus, "us-vt/policies/x/block-7.yaml", """\
        rules:
          - name: homeless_shelter_deduction
            kind: parameter
            versions:
              - effective_from: '2024-10-01'
                formula: '190.30'
              - effective_from: '2025-10-01'
                formula: '198.99'
          - name: standard_deduction
            kind: parameter
            versions:
              - effective_from: '2025-10-01'
                values: {1: 209}
          - name: derived_thing
            kind: derived
            versions:
              - effective_from: '2025-10-01'
                formula: 'homeless_shelter_deduction * 2'
        """)
    rows = (
        {"axiom": "us-vt:policies/x/block-7#homeless_shelter_deduction", "program": "snap",
         "policyengine_parameter": "gov.usda.snap.homeless", "comparison": "money"},
        {"axiom": "us-vt:policies/x/block-7#standard_deduction", "program": "snap",
         "policyengine_parameter": "gov.usda.snap.standard", "parameter_key_path": ["CONTIGUOUS_US", {"input": "size"}],
         "comparison": "money"},
        {"axiom": "us-vt:policies/x/block-7#derived_thing", "program": "snap",
         "policyengine_parameter": "gov.usda.snap.homeless", "comparison": "money"},
    )
    m = load("us")
    m = dataclasses.replace(m, parameters=rows, pins={**m.pins, "rulespec_us": None})  # read the plain directory
    report = verify(m, corpus, OfflineParameters(tree, version="9.9.9"), as_of=AS_OF)
    assert report["policyengine_source"] == "offline" and report["policyengine_version"] == "9.9.9"
    by = {r["target"]: r for r in report["results"]}
    assert by["gov.usda.snap.homeless"]["verdict"] == "match"
    assert by["gov.usda.snap.homeless"]["pe_explicit_until"] == "2025-10-01"
    assert by["gov.usda.snap.standard[CONTIGUOUS_US][1]"]["verdict"] == "match"
    assert [u["reason"].split(":")[0] for u in report["unchecked"]] == ["Axiom"]  # the derived rule needs the engine


def test_the_offline_tree_matches_the_installed_runtime_for_every_mapped_cell():
    """The soundness check: every explicit value of every mapped cell equals the runtime's at the same instant."""
    policyengine_us = pytest.importorskip("policyengine_us")
    from policyengine_us import CountryTaxBenefitSystem

    offline = OfflineParameters(Path(policyengine_us.__file__).parent / "parameters")
    runtime = CountryTaxBenefitSystem()
    scalar = {"versions": [{"effective_from": "2000-01-01", "formula": "1"}]}
    cells = {(r["policyengine_parameter"], tuple(sel)) for r in load("us").parameters
             if not isinstance(c := _cells(r, scalar), str) for sel, _ in c}
    differ = []
    for path, sel in sorted(cells, key=str):
        a, b = _pe_series(offline, path, sel), _pe_series(runtime, path, sel)
        if isinstance(a, str) or isinstance(b, str):
            if isinstance(a, str) != isinstance(b, str):
                differ.append((path, sel, a if isinstance(a, str) else b))
            continue
        until = _explicit_until(offline, path, sel)
        b = [(d, v) for d, v in b if until is None or d <= until]
        if a != b:
            differ.append((path, sel, a[:3], b[:3]))
    assert not differ, differ[:10]
