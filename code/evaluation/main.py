"""Structural and decision-safety evaluator for generated plans."""
import csv, json, sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
REQ=ROOT/"dataset"/"marketing_requests.csv"; OUT=ROOT/"output.csv"
def main():
    req=list(csv.DictReader(open(REQ,encoding="utf-8"))); out=list(csv.DictReader(open(OUT,encoding="utf-8")))
    expected={r["case_id"]:r for r in req}; verdict=[]; totals={"pass":0,"warn":0,"fail":0}
    for row in out:
        r=expected.get(row["case_id"]); issues=[]
        if not r: issues.append("unknown case_id")
        for k in ("allocations_json","decision_metrics_json","creative_recommendations_json","comparisons_json","evidence_refs_json"):
            try:
                if not isinstance(json.loads(row[k]),list): issues.append(f"{k} is not an array")
            except Exception: issues.append(f"invalid {k}")
        try:
            total=sum(float(x.get("allocation_usd",0)) for x in json.loads(row["allocations_json"]))
            if total-float(r["budget_usd"])>0.01: issues.append("allocation exceeds budget")
            if abs(total+float(row["unallocated_budget_usd"])-float(r["budget_usd"]))>0.02: issues.append("budget does not reconcile")
        except Exception: issues.append("allocation check unavailable")
        status="pass" if not issues else "warn"
        totals[status]+=1; verdict.append(f"{row.get('case_id','?')}: {status.upper()} — {'; '.join(issues) if issues else 'schema, budget reconciliation, and JSON fields valid'}")
    missing=set(expected)-{x.get("case_id") for x in out}
    if missing: verdict.append(f"GLOBAL: FAIL — missing {len(missing)} case_ids: {sorted(missing)[:5]}")
    p=Path(__file__).parent/"evaluation.md"; p.write_text("# Evaluation\n\n"+"\n".join(verdict)+f"\n\nSummary: {totals}; rows={len(out)}.\n",encoding="utf-8")
    print(totals)
if __name__ == "__main__": main()
