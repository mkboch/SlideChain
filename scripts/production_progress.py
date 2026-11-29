"""Read-only progress report for the production queue (docs/18 §5). Never writes under results/runs/.

Scans results/runs/prod_v2/L*/ (closed ledger events + output records), the scheduler event log and nvidia-smi, and writes
results/production/progress/{progress.json, progress.md}. Counts include the reused L18 qualification run for the dataset totals.
Remaining-time estimate: observed wall seconds per slide per model (dispatch -> unit_checked, includes model load) applied to the
remaining slides, with the scheduler's lane structure (InternVL on GPUs 0-2; single-GPU models share GPU 3 until InternVL is done,
then at most one process per model). It is an estimate from observed data, labelled as such.

Usage: python3 -I scripts/production_progress.py [--watch SECONDS]
"""
import argparse
import collections
import datetime as dt
import glob
import json
import os
import subprocess
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
CFG = json.load(open(os.path.join(ROOT, "configs/production_v2.json")))
RUN = os.path.join(ROOT, CFG["production_run_root"])
QUAL = os.path.join(ROOT, CFG["qualification"]["run"])
OUT = os.path.join(ROOT, "results/production/progress")
MODELS = list(CFG["models"])
MULTI = "OpenGVLab/InternVL3-14B"


def ts(s):
    return dt.datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)


def records(run_dir):
    for f in glob.glob(os.path.join(run_dir, "generations", "*", "L*.json")):
        try:
            yield json.load(open(f))
        except ValueError:
            yield {"_unreadable": f}


def tally(run_dirs):
    c = collections.defaultdict(collections.Counter)  # model -> counter
    slides = collections.defaultdict(set)  # model -> {(lec, slide)}
    lectures = collections.defaultdict(set)
    for d in run_dirs:
        for r in records(d):
            if "_unreadable" in r:
                c["_infra"]["unreadable_record"] += 1
                continue
            m, t = r["model"], r["task"]
            p = r.get("parse") or {}
            k = c[m]
            k["attempts"] += 1
            k[f"{t}:attempts"] += 1
            k["first_attempt"] += r.get("attempt_number") == 1
            k[f"gen:{r['generation_status']}"] += 1
            k[f"parse:{p.get('status')}"] += 1
            k[f"{t}:parse:{p.get('status')}"] += 1
            k["predicate_violations"] += p.get("n_predicate_violations") or 0
            if t == "triples":
                k["triples_schema_valid"] += p.get("n_items_schema_valid") or 0
            k["generate_seconds"] += r.get("generate_seconds") or 0
            slides[m].add((r["lecture"], r["slide"]))
            lectures[m].add(r["lecture"])
    return c, slides, lectures


def scheduler_events():
    p = os.path.join(RUN, "scheduler.jsonl")
    return [json.loads(l) for l in open(p)] if os.path.isfile(p) else []


def unit_rates(events):
    """Observed wall seconds per slide per model from completed units."""
    disp, rates = {}, collections.defaultdict(list)
    for e in events:
        if e["event"] == "dispatch":
            disp[(e["model"], e["lecture"])] = ts(e["utc"])
        elif e["event"] == "unit_checked" and (e["model"], e["lecture"]) in disp:
            n = CFG["slides_per_lecture"][str(e["lecture"])]
            rates[e["model"]].append((ts(e["utc"]) - disp[(e["model"], e["lecture"])]).total_seconds() / n)
    return {m: sum(v) / len(v) for m, v in rates.items()}, disp


def gpu():
    try:
        q = subprocess.run(["nvidia-smi", "--query-gpu=index,memory.used,memory.total,utilization.gpu", "--format=csv,noheader,nounits"],
                           capture_output=True, text=True, timeout=20).stdout
        return [dict(zip(("index", "mem_used_mib", "mem_total_mib", "util_pct"), map(int, l.split(", ")))) for l in q.splitlines() if l]
    except Exception as e:  # monitoring must never fail the report
        return [{"error": str(e)}]


def report():
    now = dt.datetime.now(dt.timezone.utc)
    lec_dirs = sorted(glob.glob(os.path.join(RUN, "L*")))
    prod, prod_slides, _ = tally(lec_dirs)
    qual, _, _ = tally([QUAL])
    ev = scheduler_events()
    rates, disp = unit_rates(ev)
    checked = {(e["model"], e["lecture"]): e for e in ev if e["event"] == "unit_checked"}
    closed = sorted({e["lecture"] for e in ev if e["event"] == "lecture_closed" and e.get("ok")})
    running = sorted(f"{m.split('/')[-1]} L{l}" for (m, l) in disp if (m, l) not in checked)
    halt = os.path.join(RUN, "HALT")
    total_slides = sum(CFG["slides_per_lecture"][str(l)] for l in CFG["production_lectures"])

    per_model = {}
    remaining_s = {}
    for m in MODELS:
        k = prod[m]
        done_slides = len(prod_slides[m])
        att = k["attempts"]
        valid = k["parse:ok_nonempty"] + k["parse:ok_empty"]
        per_model[m] = {
            "attempts_done": att, "attempts_expected": 2 * total_slides, "slides_done": done_slides,
            "first_attempt_rate": f"{k['first_attempt']}/{att}",
            "harness_errors": k["gen:generation_error"], "hit_token_limit": f"{k['gen:hit_token_limit']}/{att}",
            "schema_valid_records": f"{valid}/{att}", "json_invalid": f"{k['parse:json_invalid']}/{att}",
            "parse_status": {s.split(':', 1)[1]: n for s, n in k.items() if s.startswith("parse:")},
            "triples_predicate_violations": f"{k['predicate_violations']}/{k['triples_schema_valid'] + k['predicate_violations']} raw triple items",
            "observed_wall_s_per_slide": round(rates[m], 1) if m in rates else None,
        }
        if m in rates:
            remaining_s[m] = rates[m] * (total_slides - done_slides)
    # lane-structured estimate (see module docstring)
    eta = None
    if MULTI in remaining_s and all(m in remaining_s for m in MODELS):
        t_i = remaining_s[MULTI]
        singles = {m: v for m, v in remaining_s.items() if m != MULTI}
        work = sum(singles.values())
        frac_done_in_phase1 = min(1.0, t_i / work) if work else 1.0
        eta = t_i + max(v * (1 - frac_done_in_phase1) for v in singles.values()) if singles else t_i
    rep = {
        "generated_utc": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "config_digest_expected": open(os.path.join(ROOT, "configs/production_v2.json.sha256")).read().split()[0],
        "halted": os.path.exists(halt), "halt_reasons": open(halt).read().splitlines() if os.path.exists(halt) else [],
        "queue_events": collections.Counter(e["event"] for e in ev),
        "queue_ended": [e for e in ev if e["event"] == "queue_end"][-1:] or None,
        "production": {"lectures_closed": f"{len(closed)}/{len(CFG['production_lectures'])}", "lectures_closed_list": closed,
                       "units_passed": f"{sum(1 for e in checked.values() if e['ok'])}/{4 * len(CFG['production_lectures'])}",
                       "units_failed_check": [f"{m} L{l}" for (m, l), e in checked.items() if not e["ok"]],
                       "running_units": running,
                       "attempts_done": sum(prod[m]["attempts"] for m in MODELS), "attempts_expected": CFG["production_attempts"],
                       "unreadable_records": prod["_infra"]["unreadable_record"]},
        "dataset_including_L18": {"attempts_done": sum(prod[m]["attempts"] + qual[m]["attempts"] for m in MODELS),
                                  "attempts_expected": CFG["dataset_attempts"]},
        "per_model": per_model,
        "estimated_remaining_hours": round(eta / 3600, 1) if eta is not None else "insufficient observed units",
        "gpus": gpu(),
    }
    os.makedirs(OUT, exist_ok=True)
    json.dump(rep, open(os.path.join(OUT, "progress.json"), "w"), indent=1, default=str)
    P = rep["production"]
    lines = [f"# Production progress ({rep['generated_utc']})", "",
             f"- HALT: **{rep['halted']}** {rep['halt_reasons'][-1:] or ''}",
             f"- Lectures closed: {P['lectures_closed']}; units passed: {P['units_passed']}; failed checks: {P['units_failed_check'] or 'none'}",
             f"- Running: {', '.join(running) or 'none'}",
             f"- Production attempts: {P['attempts_done']}/{P['attempts_expected']}; dataset incl. L18: "
             f"{rep['dataset_including_L18']['attempts_done']}/{rep['dataset_including_L18']['attempts_expected']}",
             f"- Estimated remaining (from observed unit wall times): {rep['estimated_remaining_hours']} h", "",
             "| model | attempts | slides | first attempt | harness err | hit limit | schema-valid | json-invalid | pred. violations | s/slide |",
             "|---|---|---|---|---|---|---|---|---|---|"]
    for m, v in per_model.items():
        lines.append(f"| {m.split('/')[-1]} | {v['attempts_done']}/{v['attempts_expected']} | {v['slides_done']} | {v['first_attempt_rate']} | "
                     f"{v['harness_errors']} | {v['hit_token_limit']} | {v['schema_valid_records']} | {v['json_invalid']} | "
                     f"{v['triples_predicate_violations']} | {v['observed_wall_s_per_slide']} |")
    lines += ["", "GPUs: " + "; ".join(f"{g.get('index')}: {g.get('mem_used_mib')} MiB, {g.get('util_pct')}%" for g in rep["gpus"])]
    open(os.path.join(OUT, "progress.md"), "w").write("\n".join(lines) + "\n")
    return rep


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--watch", type=int, default=0)
    a = ap.parse_args()
    while True:
        r = report()
        print(open(os.path.join(OUT, "progress.md")).read(), flush=True)
        if not a.watch or (r["queue_ended"] and not r["production"]["running_units"]):
            break
        time.sleep(a.watch)


if __name__ == "__main__":
    main()
