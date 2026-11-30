"""Engine tests: the workbook's Answer_Key is the test oracle.

Run from the project folder:  pytest -q
"""
from pathlib import Path

import pandas as pd
import pytest

from simops import ModelError, Weights, build_brief, check_answer_key, load_model, run
from simops_model import read_sheets
from simops_schedule import float_check

DATA = Path(__file__).resolve().parent / "SIMOPS_Agent_Data_Model_UMW-01.xlsx"


@pytest.fixture(scope="module")
def model():
    return load_model(DATA)


@pytest.fixture(scope="module")
def results(model):
    return run(model)


def key_rows(model, prefix):
    k = model.answer_key
    return k[k["Check_Type"].str.startswith(prefix)]


def test_float_matches_p6_export(model, results):
    assert float_check(model, results.schedule) == []


def test_not_ready_list(model, results):
    expected = set(key_rows(model, "Not ready")["Activity_A"])
    assert set(results.not_ready) == expected
    assert results.readiness["Excel_Agrees"].all(), "Python readiness disagrees with the Excel 'Ready' formula"


def test_exactly_the_planted_clashes(model, results):
    expected = {(frozenset((r.Activity_A, r.Activity_B)), r.Check_Type.replace("Clash - ", "").capitalize())
                for r in key_rows(model, "Clash").itertuples()}
    found = {(c.pair, c.scope) for c in results.clashes}
    assert found == expected


def test_flags_with_controls(model, results):
    expected = {frozenset((r.Activity_A, r.Activity_B)) for r in key_rows(model, "Flag").itertuples()}
    assert {f.pair for f in results.flags} == expected


def test_resolutions_and_scores(model, results):
    for r in key_rows(model, "Clash").itertuples():
        clash = next(c for c in results.clashes if c.pair == frozenset((r.Activity_A, r.Activity_B)))
        res = results.resolution(clash)
        assert res.text == r.Expected_Resolution, r.Check_ID
        assert res.keeps == r.Keeps_Slot, r.Check_ID
        scores = {clash.a: res.score_a, clash.b: res.score_b}
        assert scores[r.Activity_A] == pytest.approx(r.Score_A, abs=0.05), r.Check_ID
        assert scores[r.Activity_B] == pytest.approx(r.Score_B, abs=0.05), r.Check_ID


def test_answer_key_self_check(results):
    report = check_answer_key(results)
    assert report["passed"], report


def test_decoy_appears_only_without_readiness(model, results):
    unfiltered = run(model, use_readiness=False)
    extra = {(c.pair, c.scope) for c in unfiltered.clashes} - {(c.pair, c.scope) for c in results.clashes}
    assert extra == {(frozenset(("FLS-MP-060", "FLS-OWN-050")), "Same zone")}


def test_recommended_plan_leaves_only_decisions(results):
    assert {c.pair for c in results.residual} == {d.clash.pair for d in results.decisions}
    assert len(results.decisions) == 1


def test_fixed_window_beats_a_higher_score(results):
    c4 = next(c for c in results.clashes if c.scope == "Same system")
    res = results.resolution(c4)
    scores = {c4.a: res.score_a, c4.b: res.score_b}
    assert scores["FLS-MP-020"] > scores["ERM-EI-040"]   # lube skids score higher...
    assert res.keeps == "ERM-EI-040"                     # ...but the fixed energization window wins


def test_no_crew_overloads(results):
    assert results.crew_overloads == []


def test_weights_change_the_ranking(model, results):
    float_only = run(model, Weights(w_crit=1, w_down=0, w_rec=0, w_ms=0))
    assert float_only.scores["Score"].max() == 100
    assert not float_only.scores["Rank"].equals(results.scores["Rank"])


def test_weights_are_normalized(model):
    assert sum(Weights(w_crit=2, w_down=1, w_rec=1, w_ms=0).normalized().as_tuple()) == pytest.approx(1)


def test_brief_puts_decisions_first(results):
    md, html = build_brief(results)
    assert md.index("Decisions needed (1)") < md.index("Moves to confirm")
    assert "C4" in md and "<table>" in html


def test_bad_reference_is_reported(tmp_path):
    sheets = read_sheets(DATA)
    sheets["Activities"].loc[0, "Zone_ID"] = "Z99"
    path = tmp_path / "broken.xlsx"
    with pd.ExcelWriter(path) as xw:
        for name, df in sheets.items():
            df.to_excel(xw, sheet_name=name, index=False)
    with pytest.raises(ModelError) as err:
        load_model(path)
    assert "Z99" in str(err.value)
