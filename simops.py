"""SIMOPS agent - rules engine (entry point; the stages live in the simops_*.py modules).

Pipeline: load_model -> run (readiness -> safety gate -> priority -> sequence) -> build_brief.

    from simops import load_model, run, build_brief
    model = load_model("SIMOPS_Agent_Data_Model_UMW-01.xlsx")
    results = run(model)
    print(results.kpis)
"""
from simops_brief import build_brief
from simops_model import ModelError, SiteModel, load_model
from simops_pipeline import Results, check_answer_key, run
from simops_priority import Weights

__version__ = "1.0.0"
__all__ = ["load_model", "run", "build_brief", "check_answer_key", "Weights", "Results", "SiteModel", "ModelError"]
