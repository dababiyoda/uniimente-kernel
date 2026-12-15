"""P6 portfolio: the race returns a verified answer, the runner refuses a changed suite, and the record is honest."""
import json
from pathlib import Path

import pytest

pytest.importorskip("z3")
pytest.importorskip("ortools")

from greg.cognition import portfolio as pf  # noqa: E402
from greg.cognition.cortex import registry_view  # noqa: E402
from greg.cognition.routing_eval import correct, suite  # noqa: E402

EVIDENCE = Path(__file__).resolve().parents[2] / "tests" / "evidence" / "greg-portfolio-p6-v0.1"


def test_the_race_returns_the_first_verified_answer():
    s = suite(pf.SEED)
    item = next(i for i in s["development"] if i["kind"] == "optimize" and i["truth"]["feasible"])
    out = pf.portfolio(item["params"], registry=registry_view())
    assert out["winner"] in pf.ENGINES and correct(item, out["receipt"])
    assert out["answer_wall_s"] <= out["drain_wall_s"] and out["receipt"]["authority_created"] is False


def test_the_runner_refuses_a_suite_that_differs_from_its_freeze():
    frozen = json.loads((EVIDENCE / "freeze.json").read_text())
    with pytest.raises(ValueError, match="freeze"):
        pf.run({**frozen, "suite_digest": "sha256:" + "0" * 64})


def test_the_record_keeps_the_frozen_verdict_and_the_reason_it_is_not_adopted():
    frozen = json.loads((EVIDENCE / "freeze.json").read_text())
    result = json.loads((EVIDENCE / "results.json").read_text())
    assert result["suite_digest"] == frozen["suite_digest"] == pf.freeze()["suite_digest"]
    assert result["verdict"] == "GAIN" and result["regressions"] == [] and result["hard_failures"] == 0
    post = result["post_hoc_certificate_matched"]
    assert post["label"].startswith("POST HOC") and post["ci95"][1] < 0
    assert "not adopted" in (EVIDENCE / "README.md").read_text()
