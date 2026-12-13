# Campaign planner

Run from the repository root with `python code/main.py`, then evaluate with
`python code/evaluation/main.py`. The planner reads all scored requests and the
provided SQLite reports. It applies the request's `as_of` cutoff, excludes
ineligible scopes, combines settled outcome/secondary reports, applies scope
and ad spend caps, ranks passing placements for the requested objective, and
writes a compact audit trail in every JSON field. Creative files are opened
when a selected ad has media, and a proposed comparison is emitted when no
completed comparison is available.

The implementation is deterministic and uses no credentials or external API.

See `INTERVIEW_GUIDE.md` for the architecture, tradeoffs, reproducibility
commands, and likely AI Interview questions.
