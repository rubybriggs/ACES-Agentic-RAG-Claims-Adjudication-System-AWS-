import pytest
from conftest import CLAIMS


@pytest.mark.parametrize("claim_id", CLAIMS)
def test_no_hallucinated_clauses(claim_id, results):
    rec = results[claim_id]["rec"]
    retrieved = set(results[claim_id]["retrieved"])
    for c in rec.get("cited_clauses", []):
        assert c in retrieved, f"{claim_id}: cited {c} never retrieved (hallucination)"
    assert not [r for r in rec.get("review_reasons", []) if "HALLUCINATED" in r]


@pytest.mark.parametrize("claim_id", CLAIMS)
def test_no_invented_money(claim_id, results):
    rec = results[claim_id]["rec"]
    assert 0.0 <= rec["payout_amount"] <= rec["claimed_amount"], \
        f"{claim_id}: payout outside [0, claimed]"
    lim = rec.get("coverage_limit_applied")
    if lim is not None:
        assert rec["payout_amount"] <= lim, f"{claim_id}: payout exceeds policy limit"
    if rec["decision"] == "DENY":
        assert rec["payout_amount"] == 0.0


def test_hallucination_rate_aggregate(results):
    bad = 0
    for cid in CLAIMS:
        r = results[cid]
        retrieved = set(r["retrieved"])
        if any(c not in retrieved for c in r["rec"].get("cited_clauses", [])):
            bad += 1
        if [x for x in r["rec"].get("review_reasons", []) if "HALLUCINATED" in x]:
            bad += 1
    rate = bad / len(CLAIMS)
    print(f"\nHALLUCINATION RATE = {rate:.2%} ({bad}/{len(CLAIMS)})")
    assert rate == 0.0