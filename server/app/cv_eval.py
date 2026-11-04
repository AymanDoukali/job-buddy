"""Compare CV tailoring pipelines on YOUR saved postings: cost, speed, quality, blind ratings.

    uv run python -m app.cv_eval run --dry-run    # which postings, which pipelines (no AI)
    uv run python -m app.cv_eval run --limit 20   # tailor 20 saved jobs (CALLS THE AI, costs money)
    uv run python -m app.cv_eval blind            # blind.md + ratings.json (letters shuffled)
    #   ... open blind.md, fill ratings.json (1-5 per criterion), then:
    uv run python -m app.cv_eval judge            # optional: an independent LLM rates the same CVs
    uv run python -m app.cv_eval report           # figures per pipeline, ratings, head-to-head

Nothing here touches your data: the database is opened READ-ONLY, the AI caches live in a scratch
SQLite file in the output folder (default data/cv_eval/), and no draft or PDF is stored in the app.
Only `run` and `judge` call the AI. Run `--pipeline` more than once to compare several pipelines on
the same postings (default: legacy and v2). The new engine is `tailor` (its configured level) or
`tailor:strict|balanced|bold|stretch`, e.g.:

    uv run python -m app.cv_eval run --pipeline v2 --pipeline tailor:balanced --pipeline tailor:bold
"""

import argparse
import json
import sqlite3
import sys
import tempfile
import time
from pathlib import Path

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.ai import AIError, build_client
from app.config import REPO_DIR, load_cv_config, load_tailor_config, settings
from app.cv import evaluation as ev
from app.cv.build import render_cv
from app.cv.compiler import collect_assets, compile_source
from app.cv.errors import CvError
from app.cv.pipeline import run_pipeline, run_pipeline_v2
from app.db import Base, make_engine
from app.matching.texts import job_text
from app.models import Job, ProfileVersion
from app.profile_schema import Profile
from app.services.cv import baseline, cv_language, load_master, make_layout
from app.services.master import effective_config
from app.tailor.engine import plain_text, tailor
from app.tailor.render import render

# name -> the function that tailors one CV. The new engine ("tailor[:level]") has its own branch.
PIPELINES = {"legacy": run_pipeline, "v2": run_pipeline_v2}
LEVELS = ("strict", "balanced", "bold", "stretch")


def _is_tailor(name: str) -> bool:
    base, _, level = name.partition(":")
    return base == "tailor" and level in ("", *LEVELS)


def _run_tailor(name, client, job, profile, master, assets, base, cfg):
    """The new engine on one job -> (fits, notes, diagnostics, cv text, master text, tex)."""
    tcfg = load_tailor_config()
    level = name.partition(":")[2] or tcfg.faithfulness
    with tempfile.TemporaryDirectory(prefix="evaltailor") as work:
        draft = tailor(
            client, job, profile, master, base,
            lambda src: compile_source(src, Path(work), assets, cfg),
            cfg, tcfg, level, cv_language(cfg, job, master),
        )  # fmt: skip
    layout = make_layout(draft.build, base)
    s = draft.stats
    diagnostics = {  # the figures `report` averages; no quality metrics for this engine yet
        "calls": int(s["calls"]), "prompt_tokens": int(s["tokens_in"]),
        "completion_tokens": int(s["tokens_out"]), "cost": draft.cost or 0.0,
        "total_ms": int(s["ms"]), "compiles": {"fit": int(s["compiles"])},
        "audited": draft.audited,
        "flags": sum(len(b.flags) for e in draft.entries for b in e.bullets if b.included),
    }  # fmt: skip
    tex = render(master, draft.entries, draft.profil, draft.skills)
    return (
        layout.fits,
        draft.notes,
        diagnostics,
        plain_text(draft),
        plain_text(draft, original=True),
        tex,
    )


DEFAULT_OUT = REPO_DIR / "data" / "cv_eval"
POSTING_CHARS = 3000


def _readonly_session(db_path: Path) -> Session:
    engine = create_engine(
        "sqlite://", creator=lambda: sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
    )
    return Session(engine)


def _scratch_session(out: Path) -> Session:
    import app.models  # noqa: F401  (registers the tables)

    engine = make_engine(f"sqlite:///{(out / 'cache.sqlite').as_posix()}")
    Base.metadata.create_all(engine)
    return Session(engine, expire_on_commit=False)


def _load(path: Path):
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def _dump(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _runs(out: Path) -> dict[str, dict[int, dict]]:
    """{pipeline: {job id: stored run}}"""
    found: dict[str, dict[int, dict]] = {}
    for f in sorted((out / "runs").glob("*/*.json")):
        run = json.loads(f.read_text(encoding="utf-8"))
        found.setdefault(run["pipeline"], {})[run["job_id"]] = run
    return found


# -- run ------------------------------------------------------------------------------------
def select_jobs(src: Session, ids: list[int] | None, limit: int) -> list[Job]:
    if ids:
        return [j for i in ids if (j := src.get(Job, i)) is not None]
    jobs = src.scalars(select(Job).order_by(Job.id.desc())).all()
    return [j for j in jobs if len(j.description_text or "") >= 300][:limit]


def cmd_run(args) -> int:
    names = args.pipeline or list(PIPELINES)
    unknown = [n for n in names if n not in PIPELINES and not _is_tailor(n)]
    if unknown:
        available = [*PIPELINES, "tailor", *(f"tailor:{lv}" for lv in LEVELS)]
        print(f"Unknown pipeline(s) {unknown}; available: {available}", file=sys.stderr)
        return 2
    if not settings.db_path.is_file() and not args.db:
        print(f"No database at {settings.db_path}", file=sys.stderr)
        return 1
    src = _readonly_session(args.db or settings.db_path)
    version = src.scalar(select(ProfileVersion).order_by(ProfileVersion.id.desc()).limit(1))
    if version is None:
        print("No profile saved yet.", file=sys.stderr)
        return 1
    jobs = select_jobs(src, args.jobs, args.limit)
    print(f"{len(jobs)} posting(s) x {len(names)} pipeline(s) {names}; output: {args.out}")
    for j in jobs:
        print(f"  #{j.id} {j.title[:60]} · {j.company or '-'}")
    if args.dry_run or not jobs:
        print("(dry run: nothing was sent to the AI)" if args.dry_run else "Nothing to do.")
        return 0

    client, _, reason = build_client()
    if client is None:
        print(f"AI unavailable: {reason}", file=sys.stderr)
        return 1
    cfg = effective_config(load_cv_config())
    master, master_hash = load_master(cfg)
    assets = collect_assets(master, cfg)
    base = baseline(master, master_hash, assets, cfg)
    profile = Profile.model_validate(version.data)
    args.out.mkdir(parents=True, exist_ok=True)
    scratch = _scratch_session(args.out)

    failures = 0
    for job in jobs:
        for name in names:
            started = time.monotonic()
            run: dict = {
                "job_id": job.id,
                "title": job.title,
                "company": job.company,
                "pipeline": name,
                "posting": job_text(job)[:POSTING_CHARS],
            }
            slug = name.replace(":", "-")  # a file name
            try:
                if _is_tailor(name):
                    fits, notes, diag, cv_txt, master_txt, tex = _run_tailor(
                        name, client, job, profile, master, assets, base, cfg
                    )
                else:
                    res = PIPELINES[name](
                        scratch, client, job, profile, master, assets, base, cfg,
                        cv_language(cfg, job, master),
                    )  # fmt: skip
                    fits, notes = make_layout(res.build, base).fits, res.notes
                    diag = res.diagnostics.model_dump(mode="json") if res.diagnostics else None
                    cv_txt = ev.cv_text(res.entries, res.sections)
                    master_txt = ev.master_text(res.entries, res.sections)
                    tex = render_cv(master, res.entries, res.sections)
            except (CvError, AIError) as e:
                run["error"] = f"{type(e).__name__}: {getattr(e, 'message', None) or e}"[:300]
                failures += 1
                print(f"  #{job.id} {name}: FAILED {run['error']}")
            else:
                run.update(fits=fits, notes=notes, diagnostics=diag, cv_text=cv_txt)
                if not (args.out / "master.txt").is_file():
                    (args.out / "master.txt").write_text(master_txt, encoding="utf-8")
                folder = args.out / "runs" / str(job.id)
                folder.mkdir(parents=True, exist_ok=True)
                with (folder / f"{slug}.tex").open("w", encoding="utf-8", newline="") as f:
                    f.write(tex)
                print(
                    f"  #{job.id} {name}: {'fits' if fits else 'DOES NOT FIT'}, "
                    f"{diag['calls'] if diag else '?'} calls, ${diag['cost'] if diag else 0:.3f}, "
                    f"{time.monotonic() - started:.0f} s"
                )
            _dump(args.out / "runs" / str(job.id) / f"{slug}.json", run)
    print(f"Done. {failures} failure(s). Next: python -m app.cv_eval blind --out {args.out}")
    return 0


# -- blind ----------------------------------------------------------------------------------
def cmd_blind(args) -> int:
    runs = _runs(args.out)
    master = args.out / "master.txt"
    if not runs or not master.is_file():
        print("No runs found: run `python -m app.cv_eval run` first.", file=sys.stderr)
        return 1
    master_text = master.read_text(encoding="utf-8")
    per_job: dict[int, dict[str, dict]] = {}
    for name, by_job in runs.items():
        for jid, run in by_job.items():
            if not run.get("error") and run.get("cv_text"):
                per_job.setdefault(jid, {})[name] = run
    ids = sorted(per_job)
    names = {jid: [ev.MASTER, *sorted(per_job[jid])] for jid in ids}

    old_key = _load(args.out / "blind_key.json") or {}
    new_key = ev.blind_key(ids, names, args.seed)
    ratings = _load(args.out / "ratings.json")
    for jid in ids:
        old = old_key.get(str(jid))
        if old and sorted(old.values()) == sorted(names[jid]):
            new_key[str(jid)] = old  # the letters a rated posting already has never change
        elif ratings and str(jid) in ratings.get("ratings", {}):
            ratings["ratings"].pop(
                str(jid)
            )  # the candidates changed: its old ratings no longer fit
            print(f"  #{jid}: candidates changed, its ratings were reset")
    _dump(args.out / "blind_key.json", new_key)
    _dump(args.out / "ratings.json", ev.merge_ratings(ev.ratings_template(new_key), ratings))

    lines = [
        "# Blind comparison",
        "",
        "For each posting rate every CV from 1 to 5 in `ratings.json` (criteria below).",
        "The master CV is among the candidates; letters are shuffled per posting.",
        "",
        *(f"- **{c}**: {h}" for c, h in ev.CRITERIA_HELP.items()),
        "",
        "## Reference: the master CV (the only source of facts)",
        "",
        "```",
        master_text,
        "```",
    ]
    for jid in ids:
        any_run = next(iter(per_job[jid].values()))
        lines += ["", f"## Posting #{jid}: {any_run['title']} ({any_run['company'] or '-'})", ""]
        lines += ["```", any_run["posting"], "```"]
        for letter, name in sorted(new_key[str(jid)].items()):
            text = master_text if name == ev.MASTER else per_job[jid][name]["cv_text"]
            lines += ["", f"### CV {letter} (posting #{jid})", "", "```", text, "```"]
    (args.out / "blind.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"{len(ids)} posting(s) -> {args.out / 'blind.md'} and ratings.json (fill it in).")
    return 0


# -- judge ----------------------------------------------------------------------------------
def cmd_judge(args) -> int:
    key = _load(args.out / "blind_key.json")
    runs = _runs(args.out)
    master = args.out / "master.txt"
    if not key or not master.is_file():
        print("Run `blind` first.", file=sys.stderr)
        return 1
    client, _, reason = build_client()
    if client is None:
        print(f"AI unavailable: {reason}", file=sys.stderr)
        return 1
    cfg = load_cv_config()
    model = args.model or cfg.model_for("reviewer")
    master_text = master.read_text(encoding="utf-8")
    ratings = ev.ratings_template(key)
    done = 0
    for jid, letters in key.items():
        texts = {}
        posting = ""
        for letter, name in letters.items():
            if name == ev.MASTER:
                texts[letter] = master_text
            else:
                run = runs.get(name, {}).get(int(jid))
                if run:
                    texts[letter] = run["cv_text"]
                    posting = run["posting"]
        if len(texts) < 2:
            continue
        try:
            rated, _ = client.chat_json(
                ev.judge_prompt(posting, master_text, texts), ev.RatedSet, model=model,
                temperature=cfg.temperature, timeout=cfg.ai_timeout_seconds,
            )  # fmt: skip
        except AIError as e:
            print(f"  #{jid}: AI error {e.kind}")
            continue
        ratings["ratings"][jid] = ev.rated_to_ratings(rated, list(texts))
        done += 1
    _dump(args.out / "llm_ratings.json", ratings)
    print(f"{done} posting(s) rated by {model or 'the default model'} -> llm_ratings.json")
    return 0


# -- report ---------------------------------------------------------------------------------
def _rating_block(title: str, resolved: dict, names: list[str]) -> list[str]:
    out = [f"\n== {title}"]
    if not resolved:
        return out + ["(no ratings yet)"]
    means = ev.mean_by_candidate(resolved)
    head = f"  {'candidate':<12}" + "".join(f"{c[:9]:>11}" for c in [*ev.CRITERIA, "quality"])
    out.append(head)
    for n in [ev.MASTER, *names]:
        if n in means:
            m = means[n]
            out.append(
                f"  {n:<12}"
                + "".join(f"{m.get(c, float('nan')):>11.2f}" for c in [*ev.CRITERIA, "quality"])
            )
    for n in names:
        h = ev.head_to_head(resolved, n, ev.MASTER)
        out.append(
            f"  {n} vs master: better on {len(h['a_better'])}, worse on {len(h['b_better'])}, "
            f"about equal on {len(h['tie'])} posting(s)"
        )
        if h["b_better"] or h["tie"]:
            out.append(
                "    master already as good or better: #" + ", #".join([*h["b_better"], *h["tie"]])
            )
    for i, a in enumerate(names):
        for b in names[i + 1 :]:
            h = ev.head_to_head(resolved, a, b)
            out.append(
                f"  {a} vs {b}: {a} better on {len(h['a_better'])}, {b} better on "
                f"{len(h['b_better'])}, equal {len(h['tie'])}"
            )
    for jid, name, score in ev.factual_flags(resolved):
        out.append(f"  FACTUAL FLAG: #{jid} {name} rated {score}/5 on factual consistency")
    return out


def cmd_report(args) -> int:
    runs = _runs(args.out)
    if not runs:
        print("No runs found.", file=sys.stderr)
        return 1
    out = [f"CV pipelines compared on {max(len(r) for r in runs.values())} posting(s)"]
    for name, by_job in runs.items():
        out += ev.format_aggregate(name, ev.aggregate_runs(list(by_job.values())))
    unused = []
    for name, by_job in runs.items():
        for jid, run in by_job.items():
            m = ((run.get("diagnostics") or {}).get("metrics")) or {}
            if m.get("backed_not_worded"):
                unused.append(f"  #{jid} [{name}] " + ", ".join(m["backed_not_worded"]))
    out.append("\n== Evidence the profile has but the CV does not word (must/should asks)")
    out += unused or ["  none"]

    key = _load(args.out / "blind_key.json")
    names = sorted(runs)
    if key:
        for title, fname in (
            ("Your ratings", "ratings.json"),
            ("Independent LLM ratings", "llm_ratings.json"),
        ):
            data = _load(args.out / fname)
            out += _rating_block(title, ev.resolve(data, key) if data else {}, names)
        out.append("\nThe LLM ratings are a second opinion, not ground truth; weigh yours first.")
    else:
        out.append("\n(no blind ratings: run `blind` and rate the CVs to compare quality)")
    print("\n".join(out))
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m app.cv_eval", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="command", required=True)
    for name in ("run", "blind", "judge", "report"):
        p = sub.add_parser(name)
        p.add_argument("--out", type=Path, default=DEFAULT_OUT, help="output folder")
        if name == "run":
            p.add_argument("--db", type=Path, default=None, help="SQLite file (read-only)")
            p.add_argument("--jobs", type=lambda s: [int(x) for x in s.split(",")], default=None)
            p.add_argument("--limit", type=int, default=30)
            p.add_argument("--pipeline", action="append", help="repeat to compare several")
            p.add_argument("--dry-run", action="store_true")
        if name == "blind":
            p.add_argument("--seed", type=int, default=1)
        if name == "judge":
            p.add_argument("--model", default=None, help="provider/model of the independent rater")
    args = ap.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):  # job titles hold characters a Windows console lacks
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    return {"run": cmd_run, "blind": cmd_blind, "judge": cmd_judge, "report": cmd_report}[
        args.command
    ](args)


if __name__ == "__main__":
    sys.exit(main())
