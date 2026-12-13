"""Semantic evaluator for the isolated planner upgrade."""
import csv, json, sqlite3
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
DATA = ROOT / "dataset"
REQ = DATA / "marketing_requests.csv"
OUT = HERE / "output.csv"
TRACE = HERE / "agent_traces.jsonl"

def table(db_name, name):
    con = sqlite3.connect(DATA / db_name)
    con.row_factory = sqlite3.Row
    try: return [dict(x) for x in con.execute(f"select * from {name}")]
    finally: con.close()

def main():
    requests = list(csv.DictReader(open(REQ, encoding="utf-8", newline="")))
    output = list(csv.DictReader(open(OUT, encoding="utf-8", newline="")))
    scopes = {x["scope_id"]: x for x in table("case_scopes.sqlite", "case_scopes")}
    ads = {x["ad_id"]: x for x in table("ads.sqlite", "ads")}
    expected = {x["case_id"]: x for x in requests}
    verdict=[]; totals={"pass":0,"warn":0,"fail":0}
    traces = [json.loads(x) for x in open(TRACE, encoding="utf-8") if x.strip()] if TRACE.exists() else []
    trace_cases={x.get("case_id") for x in traces}
    for row in output:
        req=expected.get(row.get("case_id")); issues=[]
        if not req: issues.append("unknown case_id")
        parsed={}
        for key in ("allocations_json","decision_metrics_json","creative_recommendations_json","comparisons_json","evidence_refs_json"):
            try:
                parsed[key]=json.loads(row[key])
                if not isinstance(parsed[key],list): issues.append(f"{key} is not an array")
            except Exception: issues.append(f"invalid {key}")
        try:
            allocations=parsed["allocations_json"]
            total=sum(float(x.get("allocation_usd",0)) for x in allocations)
            if total-float(req["budget_usd"])>0.01: issues.append("allocation exceeds request budget")
            if abs(total+float(row["unallocated_budget_usd"])-float(req["budget_usd"]))>0.02: issues.append("budget does not reconcile")
            per_scope=defaultdict(float)
            for a in allocations:
                sid=a.get("scope",{}).get("scope_id"); aid=a.get("ad_variant_id")
                s=scopes.get(sid); ad=ads.get(aid)
                if not s: issues.append(f"unknown scope {sid}"); continue
                if s.get("case_id") != row["case_id"] or not s.get("eligible"): issues.append(f"ineligible or foreign scope {sid}")
                if not ad or ad.get("campaign_id") != req["campaign_id"] or ad.get("ad_source") != "campaign": issues.append(f"invalid campaign ad {aid}")
                per_scope[sid]+=float(a.get("allocation_usd",0))
            for sid, amount in per_scope.items():
                cap=scopes[sid].get("max_spend_usd")
                if cap is not None and amount-float(cap)>0.01: issues.append(f"scope cap exceeded {sid}")
            metrics=parsed["decision_metrics_json"]
            metric_keys={(m.get("ad_variant_id"),m.get("scope",{}).get("scope_id")) for m in metrics}
            for a in allocations:
                key=(a.get("ad_variant_id"),a.get("scope",{}).get("scope_id"))
                if key not in metric_keys: issues.append("allocation lacks decision metric")
                else:
                    m=next(x for x in metrics if (x.get("ad_variant_id"),x.get("scope",{}).get("scope_id"))==key)
                    if m.get("secondary",{}).get("meets_limit") is not True: issues.append("allocated placement lacks confirmed guardrail pass")
            refs=parsed["evidence_refs_json"]
            if not any(x.get("source_id")==row["case_id"] for x in refs): issues.append("missing case evidence reference")
        except Exception as exc: issues.append(f"semantic check unavailable: {exc}")
        status="pass" if not issues else "warn"; totals[status]+=1
        verdict.append(f"{row.get('case_id','?')}: {status.upper()} — {'; '.join(issues) if issues else 'schema, eligibility, caps, guardrail, and budget checks passed'}")
    missing=set(expected)-{x.get("case_id") for x in output}
    if missing: totals["fail"]+=1; verdict.append(f"GLOBAL: FAIL — missing {len(missing)} scored cases")
    if len(output)!=len(requests): totals["fail"]+=1; verdict.append(f"GLOBAL: FAIL — expected {len(requests)} rows, found {len(output)}")
    if trace_cases != set(expected): totals["warn"]+=1; verdict.append(f"TRACE: WARN — expected {len(expected)} case traces, found {len(trace_cases)}")
    summary=f"\nSummary: {totals}; rows={len(output)}; traces={len(traces)}.\n"
    (HERE/"evaluation.md").write_text("# Evaluation\n\n"+"\n".join(verdict)+summary, encoding="utf-8")
    print(totals)

if __name__ == "__main__": main()
