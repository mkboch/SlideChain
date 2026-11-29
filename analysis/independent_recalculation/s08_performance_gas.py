"""Part 10: matched performance (5 fresh-process trials per backend) and gas/fee arithmetic.

Performance is recomputed from the RAW per-trial JSON files (results/bench/matched_perf_v1/raw/*.json), not from summary
tables; then compared with trials.csv and summary.json. The "+/-" of the matched-performance report is the SAMPLE standard
deviation (n-1) over the 5 trials (declared in configs/matched_perf_trials_v1.json); SE and a t-based 95% CI are added.
Gas: per-transaction receipts from the fresh in-process replay (s06a) and the preserved trial totals. Fees are PROJECTIONS:
cost_USD = gas x gwei x 1e-9 x USD/ETH, with illustrative prices; no fee was ever paid (local chain).
"""
from __future__ import annotations

import collections
import json
import math
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import OUT, ROOT, WORK, Master, read_csv, write_csv, write_json

PF = OUT / "performance"
RAW = ROOT / "results/bench/matched_perf_v1/raw"
T4 = 2.7764451051977987   # t_{0.975, 4}


def stats(v):
    m, sd = statistics.fmean(v), statistics.stdev(v)
    return {"n": len(v), "mean": m, "sd_sample": sd, "se": sd / math.sqrt(len(v)), "t95_low": m - T4 * sd / math.sqrt(len(v)),
            "t95_high": m + T4 * sd / math.sqrt(len(v)), "median": statistics.median(v), "min": min(v), "max": max(v), "cv": sd / m}


def main():
    M = Master("performance", "scripts/s08_performance_gas.py")
    trials_csv = {r["trial"]: r for r in read_csv(ROOT / "results/bench/matched_perf_v1/trials.csv")}
    rows, vb = [], []
    for i in range(1, 6):
        for b in ("B4", "B5"):
            d = json.loads((RAW / f"{b}_{i}.json").read_text())
            tc = trials_csv[f"{b}_{i}"]
            if b == "B4":
                reg_s = d["registration"]["ms"] / 1000
                n = d["input"]["versions"]
                ver_s = d["verification"]["ms"] / 1000
                rpc_s = d["verification"]["rpc_ms_sum"] / 1000
                ok = d["verification"]["ok"] and d["verification"]["complete"]
                extra = {"gas_total": d["registration"]["gas_total"], "deploy_gas": d["registration"]["deploy_gas"], "batches": d["registration"]["batches"],
                         "errors": d["registration"]["errors"], "retries": d["registration"]["retries"],
                         "audit_mismatches": sum(v for k, v in d["direct_audit"].items() if k.endswith("mismatch") or k == "registrar_other"),
                         "rpc_calls": d["verification"]["rpc_calls"], "batch_ms_median": statistics.median(d["registration"]["batch_ms"]),
                         "batch_ms_p95": sorted(d["registration"]["batch_ms"])[int(0.95 * (len(d["registration"]["batch_ms"]) - 1))],
                         "load_ms": d["load_ms"]}
                for meth, v in d["verification"]["rpc_by_method"].items():
                    vb.append({"backend": b, "trial": i, "component": f"JSON-RPC {meth}", "calls": v["calls"], "seconds": v["ms"] / 1000})
                vb.append({"backend": b, "trial": i, "component": "verifier computation and scheduling (total minus awaited RPC)", "seconds": ver_s - rpc_s})
            else:
                t = d["configs"]["lowlat_batch50"]["trials"][0]
                reg_s = t["wall_ms"] / 1000
                n = t["n"]
                reps = d["verification"]["repeats"]
                ver_s = statistics.median(r["process_ms"] for r in reps) / 1000   # declared: median of the 3 verifier repeats (B4: one run)
                rpc_s = None
                ok = all(r["ok"] and r["complete"] for r in reps)
                extra = {"verification_repeats_s": [r["process_ms"] / 1000 for r in reps], "published_p50_ms": t["published_ms"]["median"],
                         "published_p95_ms": t["published_ms"]["p95"], "sequenced_p50_ms": t["sequenced_ms"]["median"], "log_bytes": t["log_bytes"],
                         "checkpoints_published": d["storage"]["checkpoints_published"], "errors": 0 if t["error"] is None else 1}
                for ph, ms in reps[0]["timings_ms"].items():
                    vb.append({"backend": b, "trial": i, "component": f"sctlog phase {ph} (repeat 1)", "seconds": ms / 1000})
            thr = n / reg_s
            rows.append({"trial": f"{b}_{i}", "backend": b, "order_in_sequence": 2 * (i - 1) + (1 if b == "B4" else 2), "versions": n,
                         "registration_to_last_confirmation_s": reg_s, "throughput_versions_per_s_recomputed": thr,
                         "throughput_in_trials_csv": float(tc["throughput_per_s"]), "verification_s": ver_s, "verification_rpc_s": rpc_s,
                         "verification_rpc_share": (rpc_s / ver_s) if rpc_s else None, "verification_ok_and_complete": ok,
                         "process_wall_s": float(tc["process_wall_s"]), "cpu_s": float(tc["cpu_s"]), "tree_peak_rss_mb": float(tc["tree_peak_rss_mb"]),
                         "load1_at_start": float(tc["load1_at_start"]), "confirmation_definition": d["confirmation"] if b == "B4" else tc["confirmation"],
                         "verification_time_definition": "single verifier run" if b == "B4" else "median of 3 verifier repeats in the same trial",
                         "matches_trials_csv": abs(thr - float(tc["throughput_per_s"])) < 1e-6 and abs(reg_s - float(tc["registration_s"])) < 1e-6 and abs(ver_s - float(tc["verification_s"])) < 1e-6,
                         **{k: (json.dumps(v) if isinstance(v, list) else v) for k, v in extra.items()}})
    write_csv(PF / "performance_individual_trials.csv", rows)
    write_csv(PF / "performance_verification_breakdown.csv", vb)
    summ, var = [], []
    pub = json.loads((ROOT / "results/bench/matched_perf_v1/summary.json").read_text())
    for b in ("B4", "B5"):
        rb = [r for r in rows if r["backend"] == b]
        for meas, key, pkey in (("registration throughput (versions/s)", "throughput_versions_per_s_recomputed", "throughput_per_s"),
                                ("registration time to last confirmation (s)", "registration_to_last_confirmation_s", "registration_s"),
                                ("full verification time (s)", "verification_s", "verification_s"),
                                ("verification time inside awaited JSON-RPC calls (s)", "verification_rpc_s", "verification_rpc_s"),
                                ("process CPU (s)", "cpu_s", "cpu_s"), ("process-tree peak RSS (MB)", "tree_peak_rss_mb", "tree_peak_rss_mb")):
            v = [r[key] for r in rb if r[key] is not None]
            if not v:
                continue
            s = stats(v)
            p = pub[b].get(pkey, {})
            summ.append({"backend": b, "measure": meas, **s, "previous_mean": p.get("mean"), "previous_sd": p.get("sd"),
                         "matches_summary_json": bool(p) and abs(p["mean"] - s["mean"]) < 1e-6 and abs(p["sd"] - s["sd_sample"]) < 1e-6,
                         "plus_minus_meaning": "sample SD (n-1) over 5 fresh-process trials"})
            var.append({"backend": b, "measure": meas, "values_by_trial": json.dumps([round(x, 6) for x in v]), "cv": s["cv"], "range": s["max"] - s["min"]})
    write_csv(PF / "performance_summary.csv", summ)
    write_csv(PF / "performance_variability.csv", var)
    cfg = json.loads((ROOT / "configs/matched_perf_trials_v1.json").read_text())
    env = json.loads((ROOT / "results/bench/matched_perf_v1/run_environment.json").read_text())
    write_json(PF / "performance_workload_configuration.json", {"config": cfg, "run_environment": env,
               "workload_equivalence": "both backends register the same 9,102 versions of results/provenance_v2/histories/manifest.tsv in the same order, batch size 50, fresh OS process per trial, interleaved order",
               "not_equivalent": "implementations differ (JavaScript + in-process EVM + JSON-RPC vs Go + local files + loopback witness); confirmation semantics differ (receipt vs witness-cosigned checkpoint); differences are NOT attributable to the substrate",
               "time_semantics": "all times are wall-clock measurements inside the process (performance.now / process timers); block timestamps are never used"})

    # ---------------------------------------------------------------- gas
    txs = read_csv(WORK / "gas_ledger/gas_transactions.csv")
    reg = [t for t in txs if t["operation"] == "registerBatch"]
    gas_total = sum(int(t["gas_used"]) for t in reg)
    deploy = int(txs[0]["gas_used"])
    trial_totals = sorted({int(r["gas_total"]) for r in rows if r["backend"] == "B4"})
    hist_rep = json.loads((ROOT / "results/provenance_v2/history_registration_report.json").read_text())["gas"]["total"]
    tl, cum, c, nv = [], [], 0, 0
    for t in txs:
        g = int(t["gas_used"])
        n = int(t["n_versions"])
        c += g if t["operation"] == "registerBatch" else 0
        nv += n
        tl.append({"tx_index": int(t["tx_index"]), "operation": t["operation"], "version_level": t["version_level"], "n_versions": n, "kinds": t["kinds"],
                   "gas_used": g, "gas_per_version": g / n if n else None, "block_number_replay": int(t["block"]), "status": t["status"]})
        if t["operation"] == "registerBatch":
            cum.append({"figure_id": "Gas-cumulative", "tx_index": int(t["tx_index"]), "cumulative_versions": nv, "cumulative_gas_registration": c,
                        "cumulative_usd_at_1_gwei_3000": c * 1e-9 * 3000, "cumulative_usd_at_30_gwei_3000": c * 30e-9 * 3000})
    write_csv(PF / "gas_transaction_level.csv", tl)
    write_csv(PF / "gas_cumulative.csv", cum)
    byv = []
    for lvl in ("1", "2", "3"):
        bs = [t for t in reg if t["version_level"] == lvl]
        kinds = collections.Counter()
        for t in bs:
            kinds.update(json.loads(t["kinds"]))
        pure = collections.defaultdict(lambda: [0, 0])
        for t in bs:
            k = json.loads(t["kinds"])
            if len(k) == 1:
                kk = next(iter(k))
                pure[kk][0] += int(t["gas_used"]); pure[kk][1] += int(t["n_versions"])
        byv.append({"version_level": int(lvl), "kinds_in_level": json.dumps(dict(kinds)), "n_batches": len(bs), "n_versions": sum(int(t["n_versions"]) for t in bs),
                    "gas_total": sum(int(t["gas_used"]) for t in bs), "gas_per_version_mean": sum(int(t["gas_used"]) for t in bs) / sum(int(t["n_versions"]) for t in bs),
                    "pure_batches_gas_per_version_by_kind": json.dumps({k: v[0] / v[1] for k, v in pure.items()}),
                    "note": "batches of 50 in a single transaction; per-version gas is the batch gas / 50 (amortised, includes per-transaction overhead)"})
    write_csv(PF / "gas_by_version_type.csv", byv)
    pv = sorted(int(t["gas_used"]) / int(t["n_versions"]) for t in reg)
    dist = [{"statistic": k, "value": v} for k, v in (("n_batches", len(reg)), ("mean_gas_per_version_in_batch", statistics.fmean(pv)), ("median", statistics.median(pv)),
                                                      ("min", pv[0]), ("max", pv[-1]), ("sd", statistics.stdev(pv)), ("total_registration_gas", gas_total), ("deploy_gas", deploy),
                                                      ("gas_per_version_overall", gas_total / 9102))]
    edges = list(range(int(pv[0] // 1000) * 1000, int(pv[-1] // 1000) * 1000 + 2000, 1000))
    dist += [{"statistic": f"bin [{lo},{lo + 1000}) gas per version", "value": sum(1 for x in pv if lo <= x < lo + 1000)} for lo in edges[:-1]]
    write_csv(PF / "gas_distribution.csv", dist)
    sc = []
    for gwei in (0.1, 0.5, 1, 2, 5, 10, 20, 30, 50, 100):
        for usd in (2000, 3000, 4000):
            for scope, g in (("full 9,102-version history (registration only)", gas_total), ("full history incl. contract deployment", gas_total + deploy),
                             ("per version (mean)", gas_total / 9102), ("4,468 Initial versions (version level 1)", int(byv[0]["gas_total"]))):
                sc.append({"scope": scope, "gas": g, "gas_price_gwei": gwei, "eth_usd": usd, "eth": g * gwei * 1e-9, "usd": g * gwei * 1e-9 * usd,
                           "is_reference_price": usd == 3000, "evidence_class": "PROJECTION: hypothetical gas price and exchange rate; local chain, no fee paid; excludes L2/data-availability and RPC costs"})
    write_csv(PF / "gas_cost_scenarios.csv", sc)
    write_csv(OUT / "figure_data" / "fig_performance_trials.csv", [{"figure_id": "Perf-trials", **{k: r[k] for k in ("trial", "backend", "registration_to_last_confirmation_s", "throughput_versions_per_s_recomputed", "verification_s", "verification_rpc_s")}} for r in rows])
    write_csv(OUT / "figure_data" / "fig_gas_cumulative.csv", cum)
    write_csv(OUT / "figure_data" / "fig_gas_cost_scenarios.csv", [{"figure_id": "Gas-cost", **r} for r in sc if r["scope"].startswith("full 9,102")])
    write_csv(OUT / "figure_data" / "fig_verification_breakdown.csv", [{"figure_id": "Perf-verify-breakdown", **r} for r in vb])

    # ---------------------------------------------------------------- master
    for s in summ:
        if s["measure"].startswith(("registration", "full verification", "verification time inside")):
            M.add(f"PERF-{s['backend']}-{s['measure'].split(' (')[0].replace(' ', '_')}", s["measure"], s["mean"], s["measure"].split("(")[-1].rstrip(")"),
                  "RAW-RECOMPUTED" if s["matches_summary_json"] else "CONTRADICTED", n=s["n"], denom="fresh-process trials",
                  agg="mean over trials", lo=s["t95_low"], hi=s["t95_high"], unc=f"t-based 95% CI; sample SD {s['sd_sample']:.4f}; SE {s['se']:.4f}",
                  backend=s["backend"], source="results/bench/matched_perf_v1/summary.json", previous=f"{s['previous_mean']} +/- {s['previous_sd']}",
                  notes="implementation-level comparison on one host; not a substrate property")
    st = "RAW-RECOMPUTED" if gas_total in trial_totals and gas_total == hist_rep else "CONTRADICTED"
    M.add("GAS-total", "Gas used to register the 9,102-version history (184 batch receipts)", gas_total, "gas", st, n=len(reg),
          source="results/bench/matched_perf_v1/summary.json;results/provenance_v2/history_registration_report.json", previous=2301655416,
          notes=f"summed from per-transaction receipts of a fresh replay; equals all 5 trial totals {trial_totals} and the history report; deploy {deploy} gas excluded")
    M.add("GAS-per-version", "Mean gas per version (batches of 50)", gas_total / 9102, "gas/version", st, n=9102)
    for r in byv:
        M.add(f"GAS-level{r['version_level']}", f"Mean gas per version at version level {r['version_level']}", r["gas_per_version_mean"], "gas/version", st, n=r["n_versions"],
              notes=r["kinds_in_level"])
    for gwei in (1, 30):
        v = gas_total * gwei * 1e-9 * 3000
        M.add(f"COST-full-{gwei}gwei", f"PROJECTED fee for the full history at {gwei} gwei and illustrative $3,000/ETH", v, "USD", "RAW-RECOMPUTED", n=gas_total,
              agg="gas x gwei x 1e-9 x USD/ETH", previous={1: 6905, 30: 207149}[gwei], notes="projection; no fee paid; local chain")
    M.save()
    print(json.dumps({"summary": [(s["backend"], s["measure"], round(s["mean"], 4), round(s["sd_sample"], 4), s["matches_summary_json"]) for s in summ],
                      "trials_match": all(r["matches_trials_csv"] for r in rows), "gas_total": gas_total, "trial_totals": trial_totals, "hist_report": hist_rep,
                      "deploy": deploy, "byv": [(r["version_level"], r["n_versions"], r["gas_per_version_mean"], r["pure_batches_gas_per_version_by_kind"]) for r in byv],
                      "cost1": gas_total * 3e-6, "cost30": gas_total * 9e-5}, indent=1))


if __name__ == "__main__":
    main()
