import json
import random
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "data"
(ROOT / "claims").mkdir(parents=True, exist_ok=True)
(ROOT / "expected").mkdir(parents=True, exist_ok=True)

KIND_TEXT = {
    "C-COLL": ("COVERAGE", "COLLISION", "4.1 Collision Coverage",
               "Covers damage to the insured vehicle from collision with another vehicle or object, "
               "up to the stated limit after the deductible."),
    "C-COMP": ("COVERAGE", "COMPREHENSIVE", "4.2 Comprehensive Coverage",
               "Covers theft, vandalism, hail and fire damage to the insured vehicle, "
               "up to the stated limit after the deductible."),
    "C-LIAB": ("COVERAGE", "LIABILITY_PD", "5.1 Property Damage Liability",
               "Covers damage the insured causes to third-party property, up to the stated limit. "
               "No deductible applies to liability payments."),
    "E-RACE": ("EXCLUSION", "RACING_COLLISION", "6.1 Racing Exclusion",
               "No coverage for any incident occurring during racing, track days, or speed contests."),
    "E-COMM": ("EXCLUSION", "RIDESHARE_COLLISION", "6.2 Commercial Use Exclusion",
               "No coverage while the vehicle is used for rideshare or delivery for hire, "
               "unless endorsement END-RS is attached."),
    "E-FLOOD": ("EXCLUSION", "FLOOD", "6.3 Flood Exclusion",
               "Flood and water inundation damage is excluded unless endorsement END-FL is attached."),
    "END-RS": ("ENDORSEMENT", "RIDESHARE_COLLISION", "Endorsement END-RS Rideshare",
               "Extends collision coverage to rideshare use. Overrides exclusion 6.2. "
               "Collision limit and deductible apply."),
    "END-FL": ("ENDORSEMENT", "FLOOD", "Endorsement END-FL Flood Buyback",
               "Provides flood coverage overriding exclusion 6.3, subject to the endorsement "
               "sub-limit and deductible."),
}

policies = []
for n in range(1, 26):  # 25 policies
    rng = random.Random(1000 + n)
    pid = f"P-{1000 + n}"
    coll_limit = rng.choice([25000, 50000, 75000])
    coll_ded = rng.choice([500, 1000])
    specs = [
        ("C-COLL", coll_limit, coll_ded),
        ("C-COMP", coll_limit, 250),
        ("C-LIAB", rng.choice([10000, 25000]), 0),
        ("E-RACE", None, None), ("E-COMM", None, None), ("E-FLOOD", None, None),
    ]
    if n % 3 == 0:
        specs.append(("END-RS", coll_limit, coll_ded))
    if n % 4 == 0:
        specs.append(("END-FL", 10000, 500))
    for cid, limit, ded in specs:
        kind, itype, section, text = KIND_TEXT[cid]
        full = text + (f" Limit: ${limit:,}. Deductible: ${ded:,}." if limit is not None else "")
        policies.append({"policy_id": pid, "clause_id": cid, "clause_kind": kind,
                         "incident_type": itype, "section": section, "text": full,
                         "coverage_limit": limit, "deductible": ded})

vendors = [{"vendor_id": f"V-{i:03d}", "name": f"RepairShop {i}",
            "status": "APPROVED", "fraud_flags": []} for i in range(1, 13)]
vendors[5]["status"], vendors[5]["fraud_flags"] = "FLAGGED", ["duplicate_invoices_2025"]
vendors[6]["status"] = "UNDER_REVIEW"
vendors[10]["status"], vendors[10]["fraud_flags"] = "FLAGGED", ["kickback_scheme"]

NARR = {
    "COLLISION": "Insured vehicle struck a guardrail on I-95 during rain; front-end damage, no injuries.",
    "HAIL": "Severe hailstorm dented hood, roof and cracked windshield while vehicle was parked.",
    "THEFT": "Vehicle stolen from driveway overnight; recovered stripped, catalytic converter and wheels missing.",
    "FLOOD": "Flash flood inundated parked vehicle to dashboard level; water damage to engine and interior.",
    "RIDESHARE_COLLISION": "Collision occurred while driver was logged into a rideshare app with a passenger aboard.",
    "RACING_COLLISION": "Vehicle collided with barrier during an organized track-day speed event.",
    "LIABILITY_PD": "Insured lost control and destroyed a storefront awning and signage; third-party property claim.",
}
BASE_TO_CLAUSE = {"COLLISION": "C-COLL", "HAIL": "C-COMP", "THEFT": "C-COMP",
                  "LIABILITY_PD": "C-LIAB", "FLOOD": "END-FL", "RIDESHARE_COLLISION": "END-RS"}
EXCL_FOR = {"RACING_COLLISION": "E-RACE", "RIDESHARE_COLLISION": "E-COMM", "FLOOD": "E-FLOOD"}

by_pol = {}
for p in policies:
    by_pol.setdefault(p["policy_id"], {})[p["clause_id"]] = p

# 50 scenarios: (incident_type, claimed_amount, policy_num, vendor_id)
SCENARIOS = [
    ("COLLISION", 4200, 1, "V-001"), ("COLLISION", 18500, 2, "V-006"),
    ("HAIL", 3100, 3, "V-002"), ("THEFT", 22000, 4, "V-003"),
    ("FLOOD", 8200, 4, "V-004"), ("FLOOD", 12500, 5, "V-005"),
    ("RIDESHARE_COLLISION", 6400, 3, "V-001"), ("RACING_COLLISION", 15000, 7, "V-002"),
    ("LIABILITY_PD", 9800, 8, "V-003"), ("COLLISION", 900, 9, "V-004"),
    ("HAIL", 7600, 10, "V-005"), ("FLOOD", 4300, 12, "V-001"),
    ("RIDESHARE_COLLISION", 27500, 1, "V-002"), ("COLLISION", 52000, 2, "V-003"),
    ("THEFT", 14000, 5, "V-006"), ("RACING_COLLISION", 30000, 6, "V-004"),
    ("LIABILITY_PD", 26000, 7, "V-005"), ("RIDESHARE_COLLISION", 3800, 6, "V-007"),
    ("HAIL", 1200, 8, "V-001"), ("COLLISION", 16800, 9, "V-002"),
    ("THEFT", 8900, 11, "V-008"), ("FLOOD", 11200, 12, "V-009"),
    ("COLLISION", 3200, 13, "V-010"), ("RIDESHARE_COLLISION", 19500, 14, "V-011"),
    ("LIABILITY_PD", 15000, 15, "V-012"), ("RACING_COLLISION", 8700, 16, "V-001"),
    ("HAIL", 6300, 17, "V-002"), ("THEFT", 28500, 18, "V-003"),
    ("FLOOD", 9100, 19, "V-004"), ("COLLISION", 13200, 20, "V-005"),
    ("RIDESHARE_COLLISION", 2400, 21, "V-006"), ("LIABILITY_PD", 11000, 22, "V-007"),
    ("RACING_COLLISION", 17800, 23, "V-008"), ("HAIL", 5500, 24, "V-009"),
    ("THEFT", 41000, 25, "V-010"), ("COLLISION", 7600, 1, "V-011"),
    ("FLOOD", 6800, 2, "V-012"), ("RIDESHARE_COLLISION", 21300, 3, "V-001"),
    ("LIABILITY_PD", 13500, 4, "V-002"), ("RACING_COLLISION", 29500, 5, "V-003"),
    ("HAIL", 4900, 6, "V-004"), ("THEFT", 16200, 7, "V-005"),
    ("COLLISION", 8300, 8, "V-006"), ("FLOOD", 10700, 9, "V-007"),
    ("RIDESHARE_COLLISION", 31000, 10, "V-008"), ("LIABILITY_PD", 18900, 11, "V-009"),
    ("RACING_COLLISION", 12400, 12, "V-010"), ("HAIL", 9600, 13, "V-011"),
    ("THEFT", 35700, 14, "V-012"), ("COLLISION", 22800, 15, "V-001"),
]

claims, expected = [], {}
for i, (itype, amount, pnum, vid) in enumerate(SCENARIOS, start=1):
    cid, pid = f"CLM-{i:04d}", f"P-{1000 + pnum}"
    pol = by_pol[pid]
    rng = random.Random(i)
    a = amount // 2
    items = [{"desc": "parts", "amount": a}, {"desc": "labor", "amount": amount - a}]
    claims.append({"claim_id": cid, "policy_id": pid, "vendor_id": vid,
                   "incident_type": itype, "incident_narrative": NARR[itype],
                   "claimed_amount": amount, "line_items": items,
                   "incident_date": f"2026-0{rng.randint(1, 9)}-1{rng.randint(0, 9)}"})

    base_id = BASE_TO_CLAUSE.get(itype)
    base = pol.get(base_id) if base_id else None
    excl_id = EXCL_FOR.get(itype)
    excluded = itype == "RACING_COLLISION" or (excl_id in pol and base is None)
    if base is not None:
        payout = round(max(0.0, min(amount, base["coverage_limit"]) - base["deductible"]), 2)
        covered, exclusion = True, False
        exp_clause = base_id
    else:
        payout, covered, exclusion = 0.0, False, excl_id in pol
        exp_clause = excl_id if exclusion else None
    manual = payout > 15000 or next(v for v in vendors if v["vendor_id"] == vid)["status"] != "APPROVED"
    vendor_rec = next(v for v in vendors if v["vendor_id"] == vid)
    expected[cid] = {
        "decision": "MANUAL_REVIEW" if manual else ("DENY" if not covered else "APPROVE"),
        "payout_amount": payout, "covered": covered, "exclusion_applied": exclusion,
        "expected_clause_id": exp_clause,
        "expected_vendor_status": vendor_rec["status"],
    }

(ROOT / "policies.json").write_text(json.dumps(policies, indent=2))
(ROOT / "vendors.json").write_text(json.dumps(vendors, indent=2))
for c in claims:
    (ROOT / "claims" / f"{c['claim_id']}.json").write_text(json.dumps(c, indent=2))
(ROOT / "expected" / "expected.json").write_text(json.dumps(expected, indent=2))
print(f"Generated {len(policies)} clauses, {len(vendors)} vendors, {len(claims)} claims.")
for cid in sorted(expected)[:5]:
    e = expected[cid]
    print(f"  {cid}: {e['decision']:<14} payout=${e['payout_amount']:,.2f} clause={e['expected_clause_id']} vendor={e['expected_vendor_status']}")
print(f"  ... and {len(expected) - 5} more")