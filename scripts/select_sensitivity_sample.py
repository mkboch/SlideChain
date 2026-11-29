"""Pre-registered slide sample for the sensitivity/reproducibility runs (docs/21). Chosen before any production result is analysed.
core: 3 slides per lecture (69), uniform random without replacement, seed 20261030. sampling_subset: the first sampled slide per lecture (23).
Usage: python3 -I scripts/select_sensitivity_sample.py configs/sensitivity_sample_v1.json
"""
import json
import os
import random
import re
import sys

SEED, PER_LECTURE = 20261030, 3
rng = random.Random(SEED)
core, sub = [], []
for lec in range(1, 24):
    d = os.path.join(os.environ.get("SLIDECHAIN_DATA_ROOT", "data/course"), f"Lecture {lec}", "Images")
    slides = sorted(int(m.group(1)) for f in os.listdir(d) if (m := re.match(r"^Slide(\d+)\.jpe?g$", f, re.I)))
    pick = rng.sample(slides, PER_LECTURE)
    core += [[lec, s] for s in sorted(pick)]
    sub.append([lec, pick[0]])
out = sys.argv[1]
if os.path.exists(out):
    sys.exit(f"refusing to overwrite {out}")
json.dump({"seed": SEED, "per_lecture": PER_LECTURE, "core": core, "sampling_subset": sub}, open(out, "w"), indent=0)
print(len(core), len(sub))
