import pytest
from conftest import CLAIMS


@pytest.mark.parametrize("claim_id", CLAIMS)
def test_vendor_tool_accuracy(claim_id, results, expected):
    rec = results[claim_id]["rec"]
    assert rec is not None, f"{claim_id}: no recommendation"
    assert rec["vendor_status"] == expected[claim_id]["expected_vendor_status"], \
        f"{claim_id}: DynamoDB vendor lookup wrong"


@pytest.mark.parametrize("claim_id", CLAIMS)
def test_vendor_flag_drives_review(claim_id, results, expected):
    rec = results[claim_id]["rec"]
    st = expected[claim_id]["expected_vendor_status"]
    if st != "APPROVED":
        assert any(r.startswith("VENDOR_") for r in rec.get("review_reasons", [])), \
            f"{claim_id}: vendor {st} but no VENDOR_* review reason"


def test_tool_accuracy_aggregate(results, expected):
    ok = sum(1 for cid in CLAIMS
             if results[cid]["rec"] and
             results[cid]["rec"]["vendor_status"] == expected[cid]["expected_vendor_status"])
    print(f"\nTOOL EXECUTION ACCURACY = {ok / len(CLAIMS):.2%} ({ok}/{len(CLAIMS)})")
    assert ok == len(CLAIMS)