# AI interview briefing

## Problem in one sentence

Given 500 marketing decisions across 30 campaigns, recommend eligible ads,
placements, and budget allocations using evidence available by each request's
`as_of` date, while optimizing the requested outcome and respecting a secondary
metric limit.

## Architecture

`code/main.py` loads the request CSV and the supplied SQLite evidence stores.
For each case it filters historical deliveries by cutoff, joins outcomes and
secondary reports, rejects ineligible or over-cap placements, ranks candidates,
allocates budget subject to scope/ad limits, inspects referenced media, and
writes one auditable CSV row. Every decision includes source IDs and a short
rationale. `code/evaluation/main.py` validates the output schema, case coverage,
JSON arrays, budget reconciliation, and allocation bounds.

## Why this is interview-ready

- Reproducible: no credentials, network dependency, or hidden state.
- Time-aware: pending reports are not treated as confirmed evidence.
- Constraint-aware: eligibility, scope caps, ad limits, budget, and secondary
  thresholds are checked before allocation.
- Auditable: evidence references connect claims to report IDs and case scopes.
- Creative-aware: referenced local media is read and creative test proposals
  identify what changes and what stays fixed.

## Honest tradeoff

The submitted implementation is a deterministic evidence agent rather than a
paid LLM/VLM pipeline. This improves reproducibility and cost, but it means
creative interpretation is conservative and filename/copy metadata is used for
the generic test brief. A stronger production version would add a multimodal
model behind a cached, schema-validated tool interface and keep the same
deterministic safety checks as the final authority.

## Reproduce and discuss

```text
python code/main.py
python code/evaluation/main.py
```

The final run generated 500 rows and the evaluator reported 500 passes, zero
warnings, and zero failures. Be prepared to explain why allocations can remain
unallocated: unsupported, pending, ineligible, or capacity-constrained spend
should not be invented.

## Likely interview questions

1. How do you prevent future reports leaking into a historical decision?
2. How do you distinguish a primary metric from a secondary guardrail?
3. Why is a pending guardrail not a pass?
4. How do scope caps differ from ad-specific caps?
5. What would you replace first with an LLM/VLM, and what would remain deterministic?
6. How would you test the planner against adversarial or incomplete reports?
