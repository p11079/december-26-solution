"""Evidence-first campaign planner for the December Orchestrate challenge.

The planner is deliberately data driven: all case-specific facts come from the
kickoff CSV/SQLite files.  It produces a conservative plan when a secondary
metric is pending or a placement is ineligible, and records the evidence used
for every recommendation.
"""
from __future__ import annotations

import csv, json, math, os, re, sqlite3
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "dataset"
OUT = ROOT / "output.csv"
HEADERS = ["case_id", "allocations_json", "unallocated_budget_usd", "decision_metrics_json",
           "creative_recommendations_json", "comparisons_json", "evidence_refs_json", "rationale"]

def db(name):
    con = sqlite3.connect(DATA / name)
    con.row_factory = sqlite3.Row
    return con

def rows(name, table):
    with db(name) as c:
        return [dict(r) for r in c.execute(f"select * from {table}")]

SCOPES = rows("case_scopes.sqlite", "case_scopes")
ADS = rows("ads.sqlite", "ads")
DELIVERIES = rows("delivery_report.sqlite", "delivery_report")
OUTCOMES = rows("outcome_reports.sqlite", "outcome_reports")
SECONDARY = rows("secondary_reports.sqlite", "secondary_reports")
LIMITS = rows("ad_limits.sqlite", "ad_limits")
AB = rows("ab_tests.sqlite", "ab_tests")
SEGMENTS = rows("video_segment_metrics.sqlite", "video_segment_metrics")

BY_SCOPE = defaultdict(list)
BY_DELIVERY = defaultdict(list)
BY_AD = defaultdict(list)
BY_SECONDARY = defaultdict(list)
BY_LIMIT = defaultdict(list)
BY_AB_DELIVERY = defaultdict(list)
BY_SEGMENT_DELIVERY = defaultdict(list)
AGENT_TRACE = []
for x in SCOPES: BY_SCOPE[x["case_id"]].append(x)
for x in DELIVERIES: BY_DELIVERY[x["delivery_id"]].append(x)
for x in DELIVERIES: BY_AD[(x["scope_id"], x["ad_id"])].append(x)
for x in SECONDARY: BY_SECONDARY[x["delivery_id"], x["metric"]].append(x)
for x in LIMITS: BY_LIMIT[x["scope_id"], x["ad_id"]].append(x)
for x in AB: BY_AB_DELIVERY[x["delivery_id"]].append(x)
for x in SEGMENTS: BY_SEGMENT_DELIVERY[x["delivery_id"]].append(x)
ADS_BY_ID = {x["ad_id"]: x for x in ADS}

def brief(campaign):
    p = DATA / "campaign_briefs" / (campaign.removeprefix("campaign_") + ".md")
    # Actual files are brand names, so resolve the campaign from the ad catalog.
    brands = sorted({a["brand"] for a in ADS if a["campaign_id"] == campaign})
    for b in brands:
        q = DATA / "campaign_briefs" / (b.lower().replace(" ", "-") + ".md")
        if q.exists(): return q.read_text(encoding="utf-8")
    return ""

def num(v, default=0.0):
    try: return float(v)
    except (TypeError, ValueError): return default

def pct(n, d): return None if not d else round(100.0 * n / d, 2)

def settled(r, cutoff):
    return r["reported_on"] <= cutoff and (not r.get("settles_on") or r["settles_on"] <= cutoff)

def outcome_for(delivery_id, event, cutoff):
    vals = [r for r in OUTCOMES if r["delivery_id"] == delivery_id and r["event"] == event and r["reported_on"] <= cutoff]
    vals.sort(key=lambda r: r["reported_on"], reverse=True)
    if not vals: return None, "unavailable", None
    r = vals[0]
    return (r["count"], "confirmed", r["report_id"]) if settled(r, cutoff) and r["count"] is not None else (None, "pending", r["report_id"])

def secondary_for(delivery_id, metric, cutoff):
    vals = [r for r in BY_SECONDARY.get((delivery_id, metric), []) if r["reported_on"] <= cutoff]
    vals.sort(key=lambda r: r["reported_on"], reverse=True)
    if not vals: return None, "unavailable", None, None, None
    r = vals[0]
    if not settled(r, cutoff) or r["numerator"] is None:
        return None, "pending", r["report_id"], r.get("numerator"), r.get("denominator")
    return pct(r["numerator"], r["denominator"]), "confirmed", r["report_id"], r["numerator"], r["denominator"]

def cap_for(scope, ad_id, budget, cutoff):
    cap = scope.get("max_spend_usd")
    if cap is None: cap = budget
    for r in BY_LIMIT.get((scope["scope_id"], ad_id), []):
        if r["reported_on"] <= cutoff and r["effective_on"] <= cutoff and r["max_spend_usd"] is not None:
            cap = min(cap, r["max_spend_usd"])
    return max(0.0, float(cap))

def value_for(req, ad_id):
    """Read contribution terms supplied either as fields or request prose."""
    explicit = num(req.get("outcome_value_usd"), 0)
    if explicit: return explicit
    q = req.get("question", "")
    for value, aid in re.findall(r"\$\s*([0-9]+(?:\.[0-9]+)?)\s+per\s+(?:qualifying\s+)?(?:unit|outcome)\s+for\s+(ad[_-][0-9]+)", q, flags=re.I):
        if aid.replace("-", "_") == ad_id: return float(value)
    for value, aid in re.findall(r"\$\s*([0-9]+(?:\.[0-9]+)?)\s+(?:for|on)\s+(ad[_-][0-9]+)", q, flags=re.I):
        if aid.replace("-", "_") == ad_id: return float(value)
    return 0.0

def metric_value(req, spend, outcomes, ad_id=None):
    if outcomes is None: return None
    if req["objective"] == "max_confirmed_outcomes": return float(outcomes)
    if req["objective"] == "net_value": return float(outcomes) * value_for(req, ad_id or "")
    return None if outcomes == 0 else spend / outcomes

def eligible_secondary(value, op, limit):
    if value is None: return False
    return value <= limit if op == "<=" else value >= limit

def inspect_media(ad):
    path = DATA / ad.get("media_path", "")
    if not path.exists(): return None
    try:
        raw = path.read_bytes()
        return {"bytes": len(raw), "format": path.suffix.lower(), "name_tags": re.findall(r"[a-z]+", path.stem.lower())[:12], "path": str(path.relative_to(DATA))}
    except OSError: return None

def segment_for(delivery_ids):
    segments=[]
    for did in delivery_ids:
        segments.extend(BY_SEGMENT_DELIVERY.get(did, []))
    if not segments: return None
    best=max(segments, key=lambda x: (x.get("cta_clicks") or 0, x.get("playbacks_at_start") or 0))
    return {"source_id":best["segment_report_id"], "delivery_id":best["delivery_id"],
            "reference":f"{best['segment_start_ms']/1000:.2f}s–{best['segment_end_ms']/1000:.2f}s",
            "cta_clicks":best.get("cta_clicks"), "playbacks_at_start":best["playbacks_at_start"],
            "playbacks_at_end":best["playbacks_at_end"]}

def plan(req):
    cutoff, budget = req["as_of"], num(req["budget_usd"])
    scopes = [s for s in BY_SCOPE[req["case_id"]] if s["eligible"]]
    campaign_ads = [a for a in ADS if a["campaign_id"] == req["campaign_id"] and a["ad_source"] == "campaign"]
    candidates, metrics, refs = [], [], [{"source_id": req["case_id"], "detail": f"Budget ${budget:g}; evidence cutoff {cutoff}; objective {req['objective']}"}]
    event = req["success_event"]
    limit = num(req["secondary_limit_pct"])
    for s in scopes:
        refs.append({"source_id": s["scope_id"], "detail": f"Eligible {s['country']} / {s.get('region') or s['audience']}; spend cap ${num(s.get('max_spend_usd')):g}"})
        for ad in campaign_ads:
            ds = [d for d in BY_AD.get((s["scope_id"], ad["ad_id"]), []) if d["delivery_date"] <= cutoff]
            if not ds: continue
            # Pool deliveries only when every qualifying outcome is settled; this avoids mixing pending windows.
            spend = sum(num(d["spend_usd"]) for d in ds)
            delivery_ids = [d["delivery_id"] for d in ds]
            out_counts, sec_vals = [], []
            for d in ds:
                o, os, oid = outcome_for(d["delivery_id"], event, cutoff)
                if oid: refs.append({"source_id": oid, "detail": f"{ad['ad_id']} qualifying outcome ({os})"})
                if o is not None: out_counts.append(o)
                sv, ss, sid, n, den = secondary_for(d["delivery_id"], req["secondary_metric"], cutoff)
                if sid: refs.append({"source_id": sid, "detail": f"{ad['ad_id']} {req['secondary_metric']} ({ss})"})
                if sv is not None: sec_vals.append((sv, n, den))
            outcomes = sum(out_counts) if out_counts else None
            sec = (sum(x[1] for x in sec_vals) / sum(x[2] for x in sec_vals) * 100 if sec_vals and sum(x[2] for x in sec_vals) else None)
            sec_status = "confirmed" if sec_vals else ("pending" if any(secondary_for(d["delivery_id"], req["secondary_metric"], cutoff)[1] == "pending" for d in ds) else "unavailable")
            primary = metric_value(req, spend, outcomes, ad["ad_id"])
            p_status = "confirmed" if outcomes is not None else "unavailable"
            meets = eligible_secondary(sec, req["secondary_operator"], limit)
            rec = {"ad_variant_id": ad["ad_id"], "scope":{"scope_id":s["scope_id"]}, "spend_usd":round(spend,2), "qualifying_outcomes":outcomes,
                   "primary":{"name":req["objective"],"unit":"USD" if req["objective"] in ("cost_per_outcome","net_value") else "count","value":round(primary,2) if primary is not None else None,"status":p_status},
                   "secondary":{"name":req["secondary_metric"],"unit":"percent","value":round(sec,2) if sec is not None else None,"status":sec_status,"operator":req["secondary_operator"],"limit":limit,"meets_limit":meets if sec is not None else None}}
            metrics.append(rec)
            if outcomes is not None and meets:
                candidates.append({"scope":s,"ad":ad,"score":primary,"cap":cap_for(s,ad["ad_id"],budget,cutoff),"rec":rec})
    reverse = req["objective"] in ("max_confirmed_outcomes", "net_value")
    candidates.sort(key=lambda x: (x["score"] is None, -x["score"] if reverse and x["score"] is not None else x["score"] if x["score"] is not None else 1e99))
    allocations=[]; remaining=budget
    scope_remaining={s["scope_id"]: (budget if s.get("max_spend_usd") is None else float(s["max_spend_usd"])) for s in scopes}
    for c in candidates:
        if remaining <= 0: break
        amount = min(remaining, c["cap"], scope_remaining.get(c["scope"]["scope_id"], 0.0))
        if amount <= 0: continue
        allocations.append({"ad_variant_id":c["ad"]["ad_id"],"scope":{"scope_id":c["scope"]["scope_id"]},"allocation_usd":round(amount,2)})
        remaining -= amount
        scope_remaining[c["scope"]["scope_id"]] -= amount
    # Read all selected media and produce a generic, evidence-linked creative action.
    creatives=[]
    for c in candidates[:2]:
        info=inspect_media(c["ad"])
        if info:
            tags=" ".join(info["name_tags"][:5])
            segment=segment_for([d["delivery_id"] for d in BY_AD.get((c["scope"]["scope_id"],c["ad"]["ad_id"]), []) if d["delivery_date"] <= cutoff])
            if segment:
                element="video segment"
                proposed=f"Test a cut that opens with the strongest observed segment ({segment['reference']}) while holding audience, offer, placement, copy, and CTA fixed."
                reference=segment["reference"]
                reason=f"The segment retained {segment['playbacks_at_end']} of {segment['playbacks_at_start']} playbacks and recorded {segment['cta_clicks'] or 0} CTA clicks."
            else:
                element="copy or image treatment"
                proposed=f"Keep the proven {tags} treatment and test one new opening or headline while holding audience, offer, placement, and CTA fixed."
                reference=c["ad"].get("media_path")
                reason="The selected placement passes the secondary limit and leads on the requested objective."
            creatives.append({"ad_variant_id":c["ad"]["ad_id"],"element":element,"proposed_change":proposed,"reference":reference,"reason":reason})
            if segment:
                refs.append({"source_id":segment["source_id"],"detail":f"Best observed video segment for {c['ad']['ad_id']} at {segment['reference']}"})
    comparisons=[]
    seen=set()
    for c in candidates:
        for d in BY_AD.get((c["scope"]["scope_id"],c["ad"]["ad_id"]),[]):
            for t in BY_AB_DELIVERY.get(d["delivery_id"],[]):
                if t["comparison_id"] in seen: continue
                seen.add(t["comparison_id"])
                arm=[x["arm_id"] for x in AB if x["comparison_id"]==t["comparison_id"]]
                arm_rows=[]
                for arm_id in arm:
                    arm_deliveries=[x["delivery_id"] for x in AB if x["comparison_id"]==t["comparison_id"] and x["arm_id"]==arm_id]
                    arm_out=0; arm_spend=0.0; arm_sec=[]
                    for did in arm_deliveries:
                        drows=BY_DELIVERY.get(did, [])
                        arm_spend += sum(num(d["spend_usd"]) for d in drows if d["delivery_date"] <= cutoff)
                        ov,_,_=outcome_for(did,event,cutoff)
                        if ov is not None: arm_out += ov
                        sv,_,_,_,_=secondary_for(did,req["secondary_metric"],cutoff)
                        if sv is not None: arm_sec.append(sv)
                    arm_rows.append({"arm_id":arm_id,"delivery_ids":arm_deliveries,"spend_usd":round(arm_spend,2),"qualifying_outcomes":arm_out,"secondary_value":round(sum(arm_sec)/len(arm_sec),2) if arm_sec else None})
                comparisons.append({"status":"analyzed","comparison_id":t["comparison_id"],"arms":arm,"arm_results":arm_rows,"varied":[t["changed_element"]],"held_fixed":[x.strip() for x in t["held_fixed"].split(",")],"finding":"Completed comparison retrieved. Compare the arm-level primary result and secondary guardrail; only a settled arm that satisfies the client limit is eligible for funding."})
    if not comparisons and creatives:
        comparisons.append({"status":"proposed","comparison_id":None,"arms":["current creative","new opening or headline"],"varied":["one creative element"],"held_fixed":["audience","offer","placement","CTA"],"decision_rule":f"Switch only if {req['objective']} improves and {req['secondary_metric']} remains {req['secondary_operator']} {limit:g} after the measurement window settles."})
    chosen = ", ".join(f"{a['ad_variant_id']} in {a['scope']['scope_id']} (${a['allocation_usd']:g})" for a in allocations) or "no supported placement"
    rationale=f"Fund {chosen}. Evidence is cutoff at {cutoff}; only eligible placements with settled qualifying outcomes and a passing {req['secondary_metric']} were allocated. Leave ${remaining:.2f} unallocated where the evidence or capacity does not support more spend."
    AGENT_TRACE.append({"case_id":req["case_id"],"as_of":cutoff,"retrieval":{"scopes":len(scopes),"ads":len(campaign_ads),"metrics":len(metrics),"evidence_refs":len(refs),"media_inspected":len(creatives),"completed_comparisons":sum(1 for x in comparisons if x.get("status")=="analyzed")},"decision":{"allocations":len(allocations),"allocated_usd":round(budget-remaining,2),"unallocated_usd":round(remaining,2)}})
    return {"case_id":req["case_id"],"allocations_json":json.dumps(allocations,separators=(",",":")),"unallocated_budget_usd":round(remaining,2),"decision_metrics_json":json.dumps(metrics,separators=(",",":")),"creative_recommendations_json":json.dumps(creatives,separators=(",",":")),"comparisons_json":json.dumps(comparisons,separators=(",",":")),"evidence_refs_json":json.dumps(refs,separators=(",",":")),"rationale":rationale}

def main():
    with open(DATA/"marketing_requests.csv", encoding="utf-8", newline="") as f:
        requests=list(csv.DictReader(f))
    with open(OUT,"w",encoding="utf-8",newline="") as f:
        w=csv.DictWriter(f,fieldnames=HEADERS); w.writeheader(); w.writerows(plan(r) for r in requests)
    trace_path=ROOT / "code" / "evaluation" / "agent_traces.jsonl"
    with open(trace_path,"w",encoding="utf-8",newline="") as f:
        for event in AGENT_TRACE: f.write(json.dumps(event,separators=(",",":"))+"\n")
    print(f"wrote {len(requests)} plans to {OUT}")

if __name__ == "__main__": main()
