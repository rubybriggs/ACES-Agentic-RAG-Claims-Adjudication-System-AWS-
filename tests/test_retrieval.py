import pytest
from conftest import CLAIMS


@pytest.mark.parametrize("claim_id", CLAIMS)
def test_correct_clause_retrieved(claim_id, results, expected):
    exp_clause = expected[claim_id]["expected_clause_id"]
    retrieved = results[claim_id]["retrieved"]
    assert retrieved, f"{claim_id}: nothing retrieved"
    if exp_clause is not None:
        assert exp_clause in retrieved, \
            f"{claim_id}: expected {exp_clause} not in retrieved {retrieved}"


def test_retrieval_recall_aggregate(results, expected):
    hits = sum(1 for cid in CLAIMS
               if expected[cid]["expected_clause_id"] is None
               or expected[cid]["expected_clause_id"] in results[cid]["retrieved"])
    recall = hits / len(CLAIMS)
    print(f"\nRETRIEVAL RECALL@6 = {recall:.2%} ({hits}/{len(CLAIMS)})")
    assert recall >= 0.95