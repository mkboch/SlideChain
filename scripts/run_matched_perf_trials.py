"""Matched performance trials (configs/matched_perf_trials_v1.json): B4 registry and B5 witnessed log, five fresh-process trials each,
interleaved. Samples the process tree (RSS sum, every 250 ms) and takes CPU seconds from os.wait4 of the root. Raw per-trial files go to
results/bench/matched_perf_v1/raw/; a trials table to results/bench/matched_perf_v1/trials.csv. Statistics are computed separately by
scripts/check_matched_perf.py. CPU only; local only.
Usage: source /scratch/manikm/tools/env.sh && python3 -I scripts/run_matched_perf_trials.py
"""
import csv
import hashlib
import json
import os
import subprocess
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CFG = json.load(open(os.path.join(ROOT, "configs/matched_perf_trials_v1.json")))
OUT = os.path.join(ROOT, "results/bench/matched_perf_v1")
RAW = os.path.join(OUT, "raw")
PAGE = os.sysconf("SC_PAGE_SIZE")


def utc():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def children_map():
    kids = {}
    for d in os.listdir("/proc"):
        if d.isdigit():
            try:
                ppid = int(open(f"/proc/{d}/stat").read().rsplit(")", 1)[1].split()[1])
            except (OSError, IndexError, ValueError):
                continue
            kids.setdefault(ppid, []).append(int(d))
    return kids


def tree(root):
    kids, out, todo = children_map(), [], [root]
    while todo:
        p = todo.pop()
        out.append(p)
        todo.extend(kids.get(p, []))
    return out


def rss(pid):
    try:
        return int(open(f"/proc/{pid}/statm").read().split()[1]) * PAGE
    except (OSError, IndexError, ValueError):
        return 0


def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def run_trial(backend, i):
    name = f"{backend}_{i}"
    res = os.path.join(RAW, f"{name}.json")
    env = dict(os.environ)
    if backend == "B4":
        cmd = ["npx", "hardhat", "run", "bench/registry_trial.js"]
        env["TRIAL_OUT"] = res
    else:
        cmd = ["node", "bench/tlog_perf.js"]
        env.update(TLOG_CONFIGS="lowlat_batch50", TLOG_TRIALS="1", TLOG_OUT=res)
    load1 = os.getloadavg()[0]
    start, t0 = utc(), time.monotonic()
    p = subprocess.Popen(cmd, cwd=os.path.join(ROOT, "chain"), env=env, stdout=open(os.path.join(RAW, f"{name}.log"), "w"), stderr=subprocess.STDOUT)
    peak, samples, stop = [0, 0], [], threading.Event()

    def sample():
        while not stop.is_set():
            pids = tree(p.pid)
            r = sum(rss(x) for x in pids)
            samples.append(r)
            if r > peak[0]:
                peak[0], peak[1] = r, len(pids)
            stop.wait(0.25)
    th = threading.Thread(target=sample, daemon=True)
    th.start()
    _, status, ru = os.wait4(p.pid, 0)
    stop.set()
    th.join()
    p.returncode = os.waitstatus_to_exitcode(status)
    wall = time.monotonic() - t0
    row = {"trial": name, "backend": backend, "index": i, "start_utc": start, "end_utc": utc(), "exit_code": p.returncode, "process_wall_s": wall,
           "load1_at_start": load1, "tree_peak_rss_bytes": peak[0], "tree_procs_at_peak": peak[1], "rss_samples": len(samples),
           "cpu_user_s": ru.ru_utime, "cpu_system_s": ru.ru_stime, "root_and_waited_children_maxrss_kb": ru.ru_maxrss}
    print(json.dumps(row), flush=True)
    return row


def main():
    os.makedirs(RAW, exist_ok=True)
    bins = {b: sha(os.path.join(ROOT, "tlog/bin", b)) for b in ("sctlog", "litewitness", "witnessctl")}
    node = subprocess.check_output(["node", "--version"], text=True).strip()
    rows = []
    for i in range(1, CFG["trials_per_backend"] + 1):
        for b in ("B4", "B5"):
            rows.append(run_trial(b, i))
            time.sleep(CFG["cooldown_seconds_between_trials"])
    with open(os.path.join(OUT, "process_trials.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    json.dump({"generated_utc": utc(), "config_sha256": sha(os.path.join(ROOT, "configs/matched_perf_trials_v1.json")), "node": node,
               "tlog_bin_sha256": bins, "cpu": open("/proc/cpuinfo").read().split("model name")[1].split(":")[1].split("\n")[0].strip(),
               "logical_cpus": os.cpu_count(), "scripts_sha256": {p: sha(os.path.join(ROOT, p)) for p in
               ("chain/bench/registry_trial.js", "chain/bench/tlog_perf.js", "chain/lib/verifier.js", "scripts/run_matched_perf_trials.py")}},
              open(os.path.join(OUT, "run_environment.json"), "w"), indent=1)


if __name__ == "__main__":
    main()
