"""Compare two generation runs of the same (model, slide, task): bytewise, token-level, and semantic-set level, reported separately.

Usage: python3 -I scripts/compare_runs.py RUN_A_DIR RUN_B_DIR OUT_CSV
For each pair: same input ids? same generated ids? if A stopped by token limit, is A's id sequence a prefix of B's?
same answer bytes? parse statuses; Jaccard distance of schema-valid item sets (empty-empty = 0, defined in spec §6).
"""
import csv
import glob
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
from slidechain_rev.metrics import concept_key, item_set, jaccard_distance, triple_key  # noqa: E402


def load(d):
    out = {}
    for f in glob.glob(os.path.join(d, "generations", "*", "L*.json")):
        r = json.load(open(f))
        out[(r["model"], r["lecture"], r["slide"], r["task"])] = r
    return out


def main(a_dir, b_dir, out_csv):
    A, B = load(a_dir), load(b_dir)
    rows = []
    for k in sorted(set(A) & set(B), key=str):
        a, b = A[k], B[k]
        if a.get("generation_status") == "generation_error" or b.get("generation_status") == "generation_error":
            rows.append({"model": k[0], "lecture": k[1], "slide": k[2], "task": k[3], "comparable": False})
            continue
        ia, ib = a["generated_ids"], b["generated_ids"]
        kf = concept_key if k[3] == "concepts" else triple_key
        sa = item_set([i for i in a["parse"]["items"] if i.get("schema_valid")], kf)[0]
        sb = item_set([i for i in b["parse"]["items"] if i.get("schema_valid")], kf)[0]
        rows.append({"model": k[0], "lecture": k[1], "slide": k[2], "task": k[3], "comparable": True,
                     "mnt_a": a["max_new_tokens"], "mnt_b": b["max_new_tokens"],
                     "stop_a": a["stop_reason"], "stop_b": b["stop_reason"],
                     "input_ids_equal": a["input_ids_sha256"] == b["input_ids_sha256"],
                     "generated_ids_equal": ia == ib,
                     "a_is_prefix_of_b": ib[:len(ia)] == ia,
                     "answer_bytes_equal": a["answer_sha256"] == b["answer_sha256"],
                     "parse_a": a["parse"]["status"], "parse_b": b["parse"]["status"],
                     "item_set_jaccard_distance": jaccard_distance(sa, sb)})
    with open(out_csv, "w", newline="") as f:
        cols = sorted({c for r in rows for c in r}, key=lambda c: list(rows[-1]).index(c) if c in rows[-1] else 99)
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)
    comp = [r for r in rows if r["comparable"]]
    print(f"pairs {len(rows)}, comparable {len(comp)}; generated ids equal {sum(r['generated_ids_equal'] for r in comp)}; "
          f"A prefix of B {sum(r['a_is_prefix_of_b'] for r in comp)}; answer bytes equal {sum(r['answer_bytes_equal'] for r in comp)}; "
          f"item-set distance 0: {sum(r['item_set_jaccard_distance'] == 0 for r in comp)}")


if __name__ == "__main__":
    main(*sys.argv[1:4])
