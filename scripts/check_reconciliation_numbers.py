"""Independent recomputation of the numbers in docs/FINAL_NUMERICAL_AND_METHODS_RECONCILIATION.md from the source tables (read-only).
Each check prints the recomputed value next to the value stated in the document; any mismatch fails the run.
Writes results/final_audit/reconciliation_numbers_check.json.
Usage: python3 -I scripts/check_reconciliation_numbers.py
"""
import csv
import json
import os
import statistics
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
R = lambda p: os.path.join(ROOT, p)  # noqa: E731
checks = []


def check(name, got, stated, tol=0.0):
    ok = (abs(got - stated) <= tol) if isinstance(stated, (int, float)) and not isinstance(stated, bool) else got == stated
    checks.append({"check": name, "recomputed": got, "stated": stated, "tolerance": tol, "ok": bool(ok)})


def rows(p, **kw):
    return list(csv.DictReader(open(R(p)), **kw))


# 1. units and records
u = json.load(open(R("results/submission_evidence/v1/unit_ledger.json")))
check("units_total", u["n_units_total"], 92)
check("records_total", u["records_total"], 8936)
check("records_production_plus_qualification", u["records_production"] + u["records_qualification"], 8936)

# 4. truncation (all_final scope)
o = {(r["model"], r["task"]): r for r in rows("results/analysis/publication_v1/outcomes_by_model_task.csv") if r["scope"] == "all_final"}
q2c = o[("Qwen/Qwen2-VL-7B-Instruct", "concepts")]
check("qwen2_concepts_truncation_rate", int(q2c["truncated"]) / int(q2c["n_records"]), 0.2202, 5e-5)
check("qwen2_concepts_failure_rate", (int(q2c["truncated"]) + int(q2c["invalid_json"])) / int(q2c["n_records"]), 0.2292, 5e-5)
lc = o[("llava-hf/llava-onevision-qwen2-7b-ov-hf", "concepts")]
check("llava_concepts_truncation_rate", int(lc["truncated"]) / 1117, 0.0833, 5e-5)
check("truncated_total", sum(int(r["truncated"]) for r in o.values()), 418)
check("invalid_json_total", sum(int(r["invalid_json"]) for r in o.values()), 52)
check("truncated_equals_hit_token_limit", all(r["truncated"] == r["hit_token_limit"] for r in o.values()), True)
tr = json.load(open(R("results/truncation_rescue_v1/summary.json")))
check("rescue_pilot_still_hit_cap", sum(c["still_hit_cap"] for c in tr["cells"].values()) if isinstance(tr.get("cells"), dict)
      else sum(c["still_hit_cap"] for c in tr["cells"]), 23)

# 5. estimands
a = {(r["task"], r["identity"], r["itemset"], r["statistic"]): r for r in rows("results/analysis/publication_v1/agreement_summary.csv")}
for task, ident, stat, n, pt in (("concepts", "term", "slide_macro_dispersion_npairs6", 784, 0.701), ("triples", "spo", "slide_macro_dispersion_npairs6", 1023, 0.957),
                                 ("concepts", "term", "slide_macro_dispersion_npairs_ge1", 1114, 0.697), ("triples", "spo", "slide_macro_dispersion_npairs_ge1", 1117, 0.957),
                                 ("concepts", "term", "pair_weighted_dispersion", 5622, 0.699), ("triples", "spo", "pair_weighted_dispersion", 6418, 0.957),
                                 ("triples", "so", "slide_macro_dispersion_npairs6", 1023, 0.931), ("concepts", "term", "slide_macro_dispersion_npairs6", 784, 0.701),
                                 ("triples", "spo", "slide_macro_dispersion_npairs6", 1023, 0.957)):
    r = a[(task, ident, "primary", stat)]
    check(f"{task}_{ident}_{stat}_n", int(r["n_units"]), n)
    check(f"{task}_{ident}_{stat}_point", float(r["point"]), pt, 5e-4)
for task, ident, pt in (("concepts", "term", 0.646), ("triples", "spo", 0.866), ("triples", "so", 0.848)):
    check(f"{task}_{ident}_S2_npairs6_point", float(a[(task, ident, "S2", "slide_macro_dispersion_npairs6")]["point"]), pt, 5e-4)
pp = [r for r in rows("results/analysis/publication_v1/agreement_summary.csv") if r["statistic"].startswith("pair_distance") and r["itemset"] == "primary"
      and r["identity"] in ("term", "spo")]
check("per_pair_n_min", min(int(r["n_units"]) for r in pp), 795)
check("per_pair_n_max", max(int(r["n_units"]) for r in pp), 1116)

# 7. density (primary, distinct items) example
d = {(r["task"], r["itemset"], r["model"]): r for r in rows("results/analysis/publication_v1/density.csv")}
check("qwen2_triples_distinct_density", float(d[("triples", "primary", "Qwen/Qwen2-VL-7B-Instruct")]["mean_items"]), 4.75, 5e-3)
q2t = o[("Qwen/Qwen2-VL-7B-Instruct", "triples")]
check("qwen2_triples_items_duplicate", int(q2t["items_duplicate"]), 3130)

# 8. throughput
b = json.load(open(R("results/bench/local_full_v1_1_2026-10-29.json")))
b50 = [r["throughput_per_s"] for r in b["runs"] if r["mode"] == "batched_b50"]
check("bench_b50_mean_per_s", statistics.mean(b50), 541.0, 0.05)
e = json.load(open(R("results/e2e/e2e_registration_report.json")))
check("e2e_per_s", 4468 / (e["wall_ms"]["register_total"] / 1000), 755.0, 0.05)
h = json.load(open(R("results/provenance_v2/history_registration_report.json")))
check("history_9102_per_s", 9102 / (h["wall_ms"]["register_total"] / 1000), 703.9, 0.05)
t = json.load(open(R("results/bench/throughput_reconcile_v1.json")))["summary"]
check("reconcile_C5_median", t["C5_synthetic_1117_after_prior_work"]["median_per_s"] if "C5_synthetic_1117_after_prior_work" in t
      else [v for k, v in t.items() if k.startswith("C5")][0]["median_per_s"], 513.9, 0.05)

# 9. gas
check("e2e_gas_per_item", e["gas"]["total"] / 4468, 239604.7, 0.05)
gv = h["gas"]["per_item_mean_by_version"]
check("history_gas_v2", gv["2"], 265663.9, 0.05)
check("history_gas_v3", gv["3"], 265719.5, 0.05)
seq = [g for r in b["runs"] if r["mode"] == "sequential" for g in (r["gas"] if isinstance(r["gas"], list) else [])]
if seq:
    check("bench_sequential_gas_mean", statistics.mean(seq), 266314.7, 0.5)

# 10. cost arithmetic
bad = 0
for r in rows("results/chain_analysis/cost_scenarios_l1.csv"):
    v = float(r["gas_per_registration"]) * float(r["gas_price_gwei"]) * 1e-9 * float(r["eth_usd"]) * 1117
    bad += abs(v - float(r["usd_per_1117_registrations"])) > 0.01
check("cost_rows_arithmetic_mismatches", bad, 0)
c = {(r["mode"], r["gas_price_gwei"], r["eth_usd"]): float(r["usd_per_1117_registrations"]) for r in rows("results/chain_analysis/cost_scenarios_l1.csv")}
check("cost_seq_1gwei_3000", c[("sequential", "1", "3000")], 892.42, 0.01)
check("cost_seq_30gwei_3000", c[("sequential", "30", "3000")], 26772.61, 0.01)
check("cost_e2e_gas_1gwei_3000_usd_derived", e["gas"]["total"] * 1e-9 * 3000, 3211.66, 0.01)

check("cost_history_9102_gas_1gwei_3000_usd_derived", h["gas"]["total"] * 1e-9 * 3000, 6904.97, 0.01)
check("cost_history_9102_gas_30gwei_3000_usd_derived", h["gas"]["total"] * 30e-9 * 3000, 207148.99, 0.01)

# 3. sensitivity grid
g = rows("results/submission_evidence/v1/sensitivity_grid.csv")
check("grid_units", len(g), 26)
check("grid_complete", sum(r["status"] == "complete" for r in g), 22)
check("grid_complete_records", sum(int(r["records_ended"]) for r in g if r["status"] == "complete"), 2208)

# 5/12 extra estimands
check("triples_spo_S2_excl_both_empty", float(a[("triples", "spo", "S2", "slide_macro_dispersion_excl_both_empty_npairs6")]["point"]), 0.957, 5e-4)
check("triples_spo_S2_excl_both_empty_n", int(a[("triples", "spo", "S2", "slide_macro_dispersion_excl_both_empty_npairs6")]["n_units"]), 994)
v = {(r["task"], r["view"]): r for r in rows("results/analysis/complete_case_v1/dispersion_views.csv")}
exc = [r for (t, vw), r in v.items() if t == "concepts" and "exclu" in vw]
if exc:
    check("concepts_excluded_slides_n", int(exc[0]["n_slides"]), 330)
    check("concepts_excluded_slides_point", float(exc[0]["estimate"]), 0.688, 5e-4)

# 7. modality density
md = {(r["model"], r["condition"], r["task"]): r for r in rows("results/modality_ablation/v1/density.csv") if r["content_type"] == "all"}
for (m, cnd), (mean, n) in {("Qwen/Qwen2-VL-7B-Instruct", "M_combined"): (8.80, 115), ("Qwen/Qwen2-VL-7B-Instruct", "M_image_only"): (2.93, 154),
                             ("Qwen/Qwen3-VL-4B-Instruct", "M_combined"): (12.71, 157), ("llava-hf/llava-onevision-qwen2-7b-ov-hf", "M_blank_image"): (9.39, 143)}.items():
    r = md[(m, cnd, "concepts")]
    check(f"modality_density_{m.split('/')[1]}_{cnd}", float(r["mean_items"]), mean, 5e-3)
    check(f"modality_n_{m.split('/')[1]}_{cnd}", int(r["n_eligible"]), n)

out = {"n_checks": len(checks), "n_ok": sum(x["ok"] for x in checks), "checks": checks}
os.makedirs(R("results/final_audit"), exist_ok=True)
json.dump(out, open(R("results/final_audit/reconciliation_numbers_check.json"), "w"), indent=1)
for x in checks:
    if not x["ok"]:
        print("MISMATCH", x)
print(f"{out['n_ok']}/{out['n_checks']} reconciliation checks ok")
sys.exit(0 if out["n_ok"] == out["n_checks"] else 1)
