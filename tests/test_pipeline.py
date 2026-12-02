import pytest
from conftest import CLAIMS


@pytest.mark.parametrize("claim_id", CLAIMS)
def test_decision_and_payout(claim_id, results, expected):
    r = results[claim_id]
    assert r["status"] == "SUCCEEDED", f"{claim_id} execution {r['status']}"
    rec, exp = r["rec"], expected[claim_id]
    assert abs(rec["payout_amount"] - exp["payout_amount"]) < 0.01, \
        f"{claim_id} payout {rec['payout_amount']} != {exp['payout_amount']}"
    if exp["decision"] == "MANUAL_REVIEW":
        assert rec.get("human_approval") is not None
    else:
        assert rec["decision"] == exp["decision"]
    assert rec["covered"] == exp["covered"]
    assert rec["exclusion_applied"] == exp["exclusion_applied"]