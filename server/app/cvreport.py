"""What a tailored CV changed against its master, from the stored draft. Read-only, no AI.

    uv run python -m app.cvreport                 # the newest draft
    uv run python -m app.cvreport --job 8         # the newest draft of job 8
    uv run python -m app.cvreport --draft 5 --all # every bullet, not only the changed ones

It opens the database read-only, so it is safe to run next to the server. It answers the questions
that matter when judging a tailoring: how much really changed (and how much is only shorter), how
many rewrites were refused and why, which asks of the posting the CV words now and the master did
not, what the profile cannot answer, and what the reviewer found.
"""

import argparse
import difflib
import json
import sqlite3
import sys

from app.config import settings


def _similarity(a: str, b: str) -> int:
    return round(100 * difflib.SequenceMatcher(None, a, b).ratio())


def _count(items, **attrs) -> int:
    return sum(all(getattr(i, k) == v for k, v in attrs.items()) for i in items)


def _pct(n: int, total: int) -> str:
    return f"{n}/{total}" + (f" ({round(100 * n / total)}%)" if total else "")


def diagnostics_lines(d: dict) -> list[str]:
    """Where the time and money went (stages) and the measured quality (metrics) of one run."""
    out = [
        f"Run: pipeline {d['pipeline']} · {d['calls']} AI call(s) · "
        f"{d['prompt_tokens']} tokens in / {d['completion_tokens']} out · ${d['cost']:.4f} · "
        f"{d['total_ms'] / 1000:.1f} s · layout by {d['fitted_by'] or '-'} · XeLaTeX runs: "
        + (", ".join(f"{k} {v}" for k, v in d["compiles"].items()) or "none")
    ]
    out.append(f"  {'stage':<13}{'sec':>6}{'calls':>6}{'in':>8}{'out':>7}{'cost $':>9}  notes")
    for s in d["stages"]:
        bits = []
        if s["cached"]:
            bits.append("cached")
        if s["failed"]:
            bits.append(f"{s['failed']} failed")
        bits += [f"{k}={v}" for k, v in s["counters"].items()]
        out.append(
            f"  {s['name']:<13}{s['ms'] / 1000:>6.1f}{s['calls']:>6}{s['prompt_tokens']:>8}"
            f"{s['completion_tokens']:>7}{s['cost']:>9.4f}  {' '.join(bits)}"
        )
    m = d.get("metrics")
    if not m:
        return out
    out.append("Quality (changed is not improved: only the 'improved' bullets bring something):")
    out.append(
        f"  posting keywords worded: must {_pct(m['must_in_cv'], m['must_total'])} "
        f"(master {m['must_in_master']}), should {_pct(m['should_in_cv'], m['should_total'])} "
        f"(master {m['should_in_master']}) · asks the profile backs: {m['asks_backed']}/"
        f"{m['asks_total']}, worded: {m['asks_worded']}"
    )
    out.append(
        "  of the asks your profile can back: must "
        f"{_pct(m['must_backed_in_cv'], m['must_backed'])} "
        f"worded (master {m['must_backed_in_master']}), should "
        f"{_pct(m['should_backed_in_cv'], m['should_backed'])}"
    )
    if m["backed_not_worded"]:
        out.append("  provable but not worded: " + ", ".join(m["backed_not_worded"]))
    shown = m["bullets_shown"]
    out.append(
        f"  bullets shown {shown}: materially changed {_pct(m['bullets_changed'], shown)}, of "
        f"which improved {m['bullets_improved']}, only changed "
        f"{m['bullets_changed_not_improved']}, regressed {m['bullets_regressed']}"
    )
    if m["unchanged"]:
        out.append(
            "  unchanged: " + ", ".join(f"{k} {v}" for k, v in sorted(m["unchanged"].items()))
        )
    out.append(
        f"  rewrites that passed the checks {m['rewrites_offered']}, kept by the layout "
        f"{m['rewrites_selected']} · refusals by check: "
        + (", ".join(f"{k} {v}" for k, v in sorted(m["claims_rejected"].items())) or "none")
        + f" · judge refusals {m['judge_rejected']}"
    )
    if m["relevant_share"] is not None:
        out.append(
            f"  bullets of priority 4-5 among those shown: {round(100 * m['relevant_share'])}%"
        )
    for e in m["space"]:
        out.append(
            f"  space {e['ref']:<5}{e['shown']:>2}/{e['candidates']:<2} bullets "
            f"({round(100 * e['share'])}%) avg priority {e['avg_priority'] or '-'}  "
            f"{e['title'][:40]}"
        )
    return out


def build_report(job: dict, rec: dict, state: dict, show_all: bool = False) -> str:
    out: list[str] = []
    add = out.append
    layout = state["layout"]
    add(
        f"Draft {rec['id']} · job {job['id']} “{job['title']}” · {job['company'] or '-'} · "
        f"profile v{rec['profile_version']} · {rec['language']} · "
        f"${rec['cost_usd'] or 0:.3f} · {rec['created_at'][:16]}"
    )
    add(
        f"Layout: {layout['pages']}/{layout['master_pages']} page(s), "
        f"{'fits' if layout['fits'] else 'DOES NOT FIT'}, free {layout['free_pt'] or 0:.1f} pt "
        f"(master {layout['master_free_pt'] or 0:.1f}), overfull {layout['overfull']} "
        f"(master {layout['master_overfull']})"
    )
    roles = state["models"].get("roles") or {}
    if roles:
        add("Models: " + ", ".join(f"{r}={m}" for r, m in roles.items()))
    if state.get("diagnostics"):
        out.extend(diagnostics_lines(state["diagnostics"]))
    else:
        add("(no diagnostics: this draft was made before they were recorded)")

    bullets = [b for e in state["entries"] for b in e["bullets"]]
    shown = [b for e in state["entries"] if e["included"] for b in e["bullets"] if b["included"]]

    class _B:  # attribute access over the stored dicts
        def __init__(self, d):
            self.__dict__.update(d)

    shown_b = [_B(b) for b in shown]
    add(
        f"Bullets: {len(shown)} shown of {len(bullets)} candidates · "
        f"verified {_count(shown_b, verification='verified')} · "
        f"unchanged {_count(shown_b, verification='unchanged')} · "
        f"refused {_count([_B(b) for b in bullets], verification='rejected')} · "
        f"wording used: tailored {_count(shown_b, use='tailored')}, "
        f"one-line {_count(shown_b, use='short')}, original {_count(shown_b, use='original')}"
    )

    for name in ("summary", "skills"):
        sec = state.get(name)
        if sec:
            offered = [u for u in ("tailored", "short") if sec.get(u)]
            add(
                f"{name.capitalize()}: using {sec['use']} ({sec['verification']}); "
                f"offered: {', '.join(offered) or 'only the master’s'}"
                + (
                    f"; declared-only skills: {', '.join(sec['declared_only'])}"
                    if sec.get("declared_only")
                    else ""
                )
            )
            for why in [*sec.get("problems", []), sec.get("judge") or ""]:
                if why:
                    add(f"    {name} rewrite refused: {why}")
            if sec.get("tailored") and sec["verification"] == "rejected" and name == "summary":
                add(f"    refused text: {sec['tailored']}")

    ats = state.get("ats")
    if ats:
        add(
            f"ATS, posting keywords worded on the CV: must {ats['must_in_cv']}/{ats['must_total']} "
            f"(master {ats['must_in_master']}), should {ats['should_in_cv']}/{ats['should_total']} "
            f"(master {ats['should_in_master']})"
        )
        gained = [i["term"] for i in ats["items"] if i["in_cv"] and not i["in_master"]]
        lost = [i["term"] for i in ats["items"] if i["in_master"] and not i["in_cv"]]
        missing = [
            i["term"]
            for i in ats["items"]
            if not i["in_cv"] and i["importance"] != "nice" and i["level"] != "none"
        ]
        add(f"  gained: {', '.join(gained) or '-'} | lost: {', '.join(lost) or '-'}")
        add(f"  provable by the profile but not worded: {', '.join(missing) or '-'}")
    strategy = state.get("strategy")
    if strategy:
        add(f"Strategy ({strategy['source']}): {strategy['angle'] or '-'}")
        for g in strategy["gaps"]:
            add(f"  gap [{g['importance']}] {g['term']}: {g['note']}")
    review = state.get("review")
    if review:
        s = review["scores"]
        add(f"Review: relevance {s['relevance']} · proof {s['proof']} · clarity {s['clarity']}")
        add(f"  {review['summary']}")
        for i in review["issues"]:
            fixed = " (fixed)" if i["fixed"] else ""
            add(f"  - {i['kind']} @ {i['target_id']}{fixed}: {i['instruction']}")
    for n in state["notes"]:
        add(f"note: {n}")

    add("")
    for e in state["entries"]:
        add(f"## {e['ref']} {e['title']}" + ("" if e["included"] else "  [left out]"))
        for b in e["bullets"]:
            text = {"tailored": b["tailored"], "short": b["short"]}.get(b["use"]) or b["original"]
            mark = "x" if b["included"] and e["included"] else " "
            changed = text != b["original"]
            if not (show_all or changed or b["verification"] == "rejected"):
                continue
            add(f"  [{mark}] {b['id']} {b['use']} · {b['verification']} · priority {b['priority']}")
            if changed:
                source = "master " if b["original_latex"] is not None else "profile"
                add(f"      {source}: {b['original']}")
                add(f"      now    : {text}   ({_similarity(b['original'], text)}% alike)")
            elif show_all:
                add(f"      {text}")
            for p in b["problems"]:
                add(f"      refused: {p}")
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="app.cvreport", description=__doc__.split("\n")[0])
    ap.add_argument("--draft", type=int, help="draft id (default: the newest)")
    ap.add_argument("--job", type=int, help="the newest draft of this job")
    ap.add_argument("--all", action="store_true", help="show unchanged bullets too")
    args = ap.parse_args(argv)

    path = settings.db_path
    if not path.is_file():
        print(f"No database at {path}", file=sys.stderr)
        return 1
    db = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    # Only the legacy engine's drafts have this shape (the column does not exist before 0009).
    columns = {r[1] for r in db.execute("pragma table_info(cv_drafts)")}
    legacy = " and engine = 'legacy'" if "engine" in columns else ""
    if args.draft:
        row = db.execute(f"select * from cv_drafts where id = ?{legacy}", (args.draft,)).fetchone()
    elif args.job:
        row = db.execute(
            f"select * from cv_drafts where job_id = ?{legacy} order by id desc limit 1",
            (args.job,),
        ).fetchone()
    else:
        row = db.execute(
            f"select * from cv_drafts where 1 = 1{legacy} order by id desc limit 1"
        ).fetchone()
    if row is None:
        print("No such legacy draft (the new engine's drafts are not covered).", file=sys.stderr)
        return 1
    job = db.execute(
        "select id, title, company from jobs where id = ?", (row["job_id"],)
    ).fetchone()
    job = dict(job) if job else {"id": row["job_id"], "title": "(deleted job)", "company": None}
    print(build_report(job, dict(row), json.loads(row["state"]), args.all))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
