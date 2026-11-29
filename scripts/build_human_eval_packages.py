"""Four independent evaluation packages for the 48-slide pilot (configs/human_eval_four_rater_pilot_v1.json). Standard library only.

Builds identical row sets for P01-P04 from the pilot manifest, the model-blind item sheets (annotations/sheets/, gitignored) and the
Task C pair manifest (scripts/build_human_eval_pairs.py). By default the packages are TEMPLATE-ONLY: every content column is blank and
content_status = withheld_pending_permission. No label is created.
Writes:
  annotations/four_rater_pilot_v1/row_manifest.csv   the content-free template rows (committed)
  results/human_eval/four_rater_pilot_v1/packages.json   row counts, hashes, screen results (committed)
  with --zip-dir DIR: SlideChain_Evaluation_P0N.zip (instruction.md + outputN.csv), one .sha256 per ZIP, and SHA256SUMS
With --fill-content (only after annotations/oversight/content_release_authorization.json is complete): the same rows with item text
filled in, written to annotations/four_rater_pilot_v1/released/ (gitignored). Images and transcripts are never written by this script.
Usage:
  python3 -I scripts/build_human_eval_packages.py [--zip-dir DIR] [--fill-content]
"""
import argparse
import csv
import glob
import hashlib
import io
import json
import os
import re
import sys
import time
import zipfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
from slidechain_rev import human_eval as H  # noqa: E402
import build_release_candidate as RC  # noqa: E402  (transcript shingles and secret pattern)

CFG = json.load(open(os.path.join(ROOT, "configs/human_eval_four_rater_pilot_v1.json")))
DIR = os.path.join(ROOT, "annotations/four_rater_pilot_v1")
RESULTS = os.path.join(ROOT, "results/human_eval/four_rater_pilot_v1")
AUTH = os.path.join(ROOT, "annotations/oversight/content_release_authorization.json")
AUTH_REQUIRED = ["D2_research_use", "D3_show_to_participants", "D7_patient_identifier_screening", "H3_human_subjects_determination"]
ZIP_TIME = (2026, 11, 1, 0, 0, 0)


def sha(b):
    return hashlib.sha256(b).hexdigest()


def template_rows():
    wl = json.load(open(os.path.join(ROOT, "results/annotation/sheet_workload.json")))
    for n in ("concept_items.csv", "triple_items.csv"):
        if sha(open(os.path.join(ROOT, "annotations/sheets", n), "rb").read()) != wl["files_sha256"][n]:
            sys.exit(f"sheet changed since it was built: {n}")
    pilot = [f"L{r['lecture']}_S{r['slide']}" for r in csv.DictReader(open(os.path.join(ROOT, CFG["sample"]["manifest"])))]
    sheet = {"B_concept": [r for r in csv.DictReader(open(os.path.join(ROOT, "annotations/sheets/concept_items.csv"), encoding="utf-8"))],
             "B_triple": [r for r in csv.DictReader(open(os.path.join(ROOT, "annotations/sheets/triple_items.csv"), encoding="utf-8"))]}
    pairs = list(csv.DictReader(open(os.path.join(DIR, "pair_manifest.csv"), encoding="utf-8")))
    blank = dict.fromkeys(H.COLUMNS, "")
    base = {"handbook_version": CFG["handbook_version"]}
    rows = []
    for sk in pilot:
        rows += [{**blank, **base, "row_id": f"{sk}_A_C{i:02d}", "row_type": "A_concept", "slide_key": sk, "content_status": H.NA}
                 for i in range(1, CFG["task_a_slots"]["concept"] + 1)]
        rows += [{**blank, **base, "row_id": f"{sk}_A_R{i:02d}", "row_type": "A_relation", "slide_key": sk, "content_status": H.NA}
                 for i in range(1, CFG["task_a_slots"]["relation"] + 1)]
    content = {}
    for sk in pilot:
        for rt in ("B_concept", "B_triple"):
            for r in sheet[rt]:
                if r["slide_key"] == sk:
                    rows.append({**blank, **base, "row_id": r["item_id"], "row_type": rt, "slide_key": sk, "item_id": r["item_id"], "content_status": H.WITHHELD})
                    content[r["item_id"]] = ({"item": r["item"], "categories_proposed": r["categories_proposed"]} if rt == "B_concept"
                                             else {"s": r["s"], "p": r["p"], "o": r["o"]})
    text = {iid: c.get("item") or f"{c['s']} | {c['p']} | {c['o']}" for iid, c in content.items()}
    for sk in pilot:
        for p in pairs:
            if p["slide_key"] == sk:
                rt = "C_concept_pair" if p["task"] == "concepts" else "C_triple_pair"
                rows.append({**blank, **base, "row_id": p["pair_id"], "row_type": rt, "slide_key": sk, "item_a_id": p["item_a_id"],
                             "item_b_id": p["item_b_id"], "content_status": H.WITHHELD})
                content[p["pair_id"]] = {"item_a": text[p["item_a_id"]], "item_b": text[p["item_b_id"]]}
    return pilot, rows, content


def csv_bytes(rows):
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=H.COLUMNS, lineterminator="\r\n")   # CRLF: opens cleanly in spreadsheet software on Windows
    w.writeheader()
    w.writerows(rows)
    return buf.getvalue().encode("utf-8")


def counts(rows):
    c = {}
    for r in rows:
        c[r["row_type"]] = c.get(r["row_type"], 0) + 1
    return c


N_SLIDES = CFG["sample"]["n_slides"]
INSTRUCTION = open(os.path.join(ROOT, "annotations/four_rater_pilot_v1/instruction_template.md"), encoding="utf-8").read()


MATERIALS = {
    "template": "The slide images and transcripts are not included in this copy, and the item-text columns are empty.",
    "released": "Everything is in the `materials/` folder of this package:\n\n"
                "- `materials/index.html`: open it in a web browser to see every slide image next to its transcript, in the same order as the "
                "output file (works offline);\n"
                "- `materials/slides/<slide_key>.jpg`: the slide images at full resolution;\n"
                "- `materials/transcripts/<slide_key>.txt`: the transcripts.",
}


def instruction(pid, n, mode="template"):
    return INSTRUCTION.format(pid=pid, out=H.OUTPUT_NAME[pid], n_slides=N_SLIDES, n_rows=sum(n.values()),
                              n_bc=n["B_concept"], n_bt=n["B_triple"], n_cc=n["C_concept_pair"], n_ct=n["C_triple_pair"], n_ac=n["A_concept"],
                              n_ar=n["A_relation"], slots_c=CFG["task_a_slots"]["concept"], slots_r=CFG["task_a_slots"]["relation"], materials=MATERIALS[mode])


def screen(blobs, content):
    """Template packages must carry no lecture-derived text: content columns blank, no transcript 12-word window, no item string of
    >= 3 words, no secret pattern. 1-2 word item strings that occur in the instruction text are listed for inspection."""
    tx = set()
    for f in glob.glob(RC.TRANSCRIPTS):
        tx |= RC.shingles(open(f, errors="replace").read())
    long_items, short_items = set(), set()
    for c in content.values():
        for v in ([c["item"]] if "item" in c else [c["s"], c["o"]] if "s" in c else []):
            v = " ".join(re.sub(r"[^a-z0-9]+", " ", v.lower()).split())      # word-boundary form
            (long_items if len(v.split()) >= 3 else short_items).add(v)
    out = {"transcripts_screened": len(glob.glob(RC.TRANSCRIPTS)), "transcript_window_hits": [], "item_string_hits_3plus_words": [],
           "secret_hits": [], "short_item_strings_in_instruction": []}
    for name, b in blobs.items():
        t = b.decode("utf-8")
        low = " " + " ".join(re.sub(r"[^a-z0-9]+", " ", t.lower()).split()) + " "     # word-boundary matching
        if RC.shingles(t) & tx:
            out["transcript_window_hits"].append(name)
        if RC.SECRET_RE.search(t):
            out["secret_hits"].append(name)
        hits = sorted(x for x in long_items if x and f" {x} " in low)
        if hits:
            out["item_string_hits_3plus_words"].append({"file": name, "n": len(hits)})
        if name.endswith(".md"):
            out["short_item_strings_in_instruction"] = sorted({x for x in short_items if len(x) > 3 and f" {x} " in low})
        if name.endswith(".csv"):
            rows = list(csv.DictReader(io.StringIO(t)))
            if any(r[c] for r in rows for c in H.CONTENT):
                out.setdefault("content_cells_nonblank", []).append(name)
    out["ok"] = (not out["transcript_window_hits"] and not out["item_string_hits_3plus_words"] and not out["secret_hits"]
                 and not out.get("content_cells_nonblank") and out["transcripts_screened"] > 0)
    return out


def authorized():
    if not os.path.isfile(AUTH):
        return False, "annotations/oversight/content_release_authorization.json does not exist"
    a = json.load(open(AUTH))
    for k in AUTH_REQUIRED:
        e = a.get(k) or {}
        if not (e.get("evidence_file") and os.path.isfile(os.path.join(ROOT, e["evidence_file"])) and e.get("confirmed_by") and e.get("date")):
            return False, f"{k}: evidence_file (existing, under the repository), confirmed_by and date are required"
    if not (a.get("approved_by_pi") and a.get("approval_date")):
        return False, "approved_by_pi and approval_date are required"
    return True, "ok"


def author_instruction(path):
    """A release on the documented instruction of the study author, recorded as such: it never claims that a permission is on file."""
    a = json.load(open(path))
    need = ("instructed_by", "date", "instruction", "permissions_documented", "statement")
    if any(not a.get(k) for k in need if k != "permissions_documented") or "permissions_documented" not in a:
        return False, f"{path}: fields {need} are required"
    return True, "ok"


def materials(pilot):
    """Slide image and transcript of each pilot slide, checked against the input hashes recorded in the frozen primary records."""
    frozen = [r["relpath"] for r in csv.DictReader(open(os.path.join(ROOT, "results/production/freeze_v1/analysis_input_manifest.tsv")), delimiter="\t")
              if "/generations/" in r["relpath"]]
    rec = {}
    for rel in frozen:
        f = rel.rsplit("/", 1)[1]
        rec.setdefault("_".join(f.split("_")[:2]), rel)
    out, checked = {}, 0
    for sk in pilot:
        lec, sl = sk[1:].split("_S")
        g = json.load(open(os.path.join(ROOT, rec[sk])))
        for kind, src, dst in (("image_sha256", os.path.join(os.environ.get("SLIDECHAIN_DATA_ROOT", "data/course"), f"Lecture {lec}", "Images", f"Slide{sl}.JPG"), f"materials/slides/{sk}.jpg"),
                               ("transcript_sha256", os.path.join(os.environ.get("SLIDECHAIN_DATA_ROOT", "data/course"), f"Lecture {lec}", "Texts", f"Slide{sl}.txt"), f"materials/transcripts/{sk}.txt")):
            b = open(src, "rb").read()
            if sha(b) != g[kind]:
                sys.exit(f"{src} differs from the input recorded in {rec[sk]}")
            checked += 1
            out[dst] = b
    return out, checked


def viewer(pilot, mats):
    """Offline index.html: slide image beside its transcript, in file order. No scripts, no external resources."""
    import html
    parts = []
    for i, sk in enumerate(pilot, 1):
        t = html.escape(mats[f"materials/transcripts/{sk}.txt"].decode("utf-8", errors="replace"))
        parts.append(f'<section id="{sk}"><h2>{i}. {sk}</h2><div class="row"><a href="slides/{sk}.jpg"><img src="slides/{sk}.jpg" alt="Slide {sk}"></a>'
                     f'<pre>{t or "(no transcript for this slide)"}</pre></div></section>')
    nav = " ".join(f'<a href="#{sk}">{sk}</a>' for sk in pilot)
    return ("<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
            "<title>SlideChain evaluation slides</title><style>body{font:15px/1.45 system-ui,sans-serif;margin:16px;background:#fff;color:#111}"
            "nav{font-size:13px;line-height:1.9}nav a{margin-right:6px}section{border-top:1px solid #ccc;padding:12px 0}"
            ".row{display:flex;gap:16px;flex-wrap:wrap}img{max-width:min(760px,100%);border:1px solid #999}"
            "pre{flex:1 1 320px;white-space:pre-wrap;margin:0;background:#f6f6f6;padding:10px;max-height:600px;overflow:auto}"
            "@media (prefers-color-scheme:dark){body{background:#121212;color:#eee}pre{background:#1e1e1e}a{color:#8ab4f8}}</style>"
            "<h1>SlideChain evaluation: slides and transcripts</h1><p>Confidential: research evaluation only. Click an image to open it at full size.</p>"
            f"<nav>{nav}</nav>{''.join(parts)}</html>").encode("utf-8")


MODEL_NAMES = re.compile(r"qwen|llava|internvl|idefics|tinyllama|onevision", re.I)


def write_zips(zip_dir, members_by_pid, rep):
    os.makedirs(zip_dir, exist_ok=True)
    sums = []
    for pid, members in members_by_pid.items():
        zp = os.path.join(zip_dir, f"SlideChain_Evaluation_{pid}.zip")
        with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED) as z:
            for name, data in members.items():
                zi = zipfile.ZipInfo(name, ZIP_TIME)
                zi.compress_type, zi.external_attr = zipfile.ZIP_DEFLATED, 0o644 << 16
                z.writestr(zi, data)
        h = sha(open(zp, "rb").read())
        open(zp + ".sha256", "w").write(f"{h}  {os.path.basename(zp)}\n")
        sums.append(f"{h}  {os.path.basename(zp)}\n")
        rep["zips"][os.path.basename(zp)] = {"sha256": h, "bytes": os.path.getsize(zp), "members": len(members)}
    open(os.path.join(zip_dir, "SHA256SUMS"), "w").write("".join(sums))


def release(a, pilot, rows, content, n):
    ok, why = authorized()
    basis = "PI authorization with evidence (annotations/oversight/content_release_authorization.json)"
    if not ok and a.author_instruction:
        ok, why = author_instruction(a.author_instruction)
        basis = f"author instruction recorded in {os.path.relpath(a.author_instruction, ROOT)} (permission evidence NOT on file)"
    if not ok:
        sys.exit(f"content not released: {why}")
    mats, checked = materials(pilot)
    mats["materials/index.html"] = viewer(pilot, mats)
    rel = os.path.join(DIR, "released")
    os.makedirs(rel, exist_ok=True)
    members, rep = {}, {"generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "release_basis": basis, "slides": len(pilot),
                        "rows_per_participant": len(rows), "rows_by_type": n, "materials_checked_against_recorded_input_hashes": checked, "zips": {}}
    for pid in H.PARTICIPANTS:
        filled = [{**r, "participant_id": pid, **content.get(r["row_id"], {}),
                   **({"content_status": H.RELEASED} if r["row_id"] in content else {})} for r in rows]
        data = csv_bytes(filled)
        open(os.path.join(rel, H.OUTPUT_NAME[pid]), "wb").write(data)
        members[pid] = {"instruction.md": instruction(pid, n, "released").encode("utf-8"), H.OUTPUT_NAME[pid]: data, **mats}
    texts = {f"{pid}/{k}": v for pid, m in members.items() for k, v in m.items() if not k.endswith(".jpg") and not k.startswith("materials/transcripts/")}
    rep["screen"] = {"secret_hits": sorted(k for k, v in texts.items() if RC.SECRET_RE.search(v.decode("utf-8", "replace"))),
                     "model_name_hits": sorted(k for k, v in texts.items() if MODEL_NAMES.search(v.decode("utf-8", "replace"))),
                     "content_rows_released": sum(1 for r in rows if r["row_id"] in content)}
    if rep["screen"]["secret_hits"] or rep["screen"]["model_name_hits"]:
        sys.exit(f"release screen failed: {rep['screen']}")
    rep["files_sha256"] = {k: sha(v) for k, v in members["P01"].items() if not k.startswith("materials/")}
    rep["materials_sha256"] = {k: sha(v) for k, v in mats.items()}
    write_zips(a.release_zip_dir, members, rep)
    json.dump(rep, open(os.path.join(RESULTS, "released_packages.json"), "w"), indent=1)
    print(json.dumps({k: rep[k] for k in ("release_basis", "materials_checked_against_recorded_input_hashes", "screen", "zips")}, indent=1))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--zip-dir")
    ap.add_argument("--fill-content", action="store_true", help="write released CSVs only (no ZIPs)")
    ap.add_argument("--release-zip-dir", help="build the released packets (item text, slide images, transcripts) into this directory")
    ap.add_argument("--author-instruction", help="JSON record of the study author's instruction to release before the permission evidence is filed")
    a = ap.parse_args()
    pilot, rows, content = template_rows()
    n = counts(rows)
    os.makedirs(DIR, exist_ok=True)
    man = csv_bytes(rows)
    open(os.path.join(DIR, "row_manifest.csv"), "wb").write(man)
    blobs = {}
    for pid in H.PARTICIPANTS:
        blobs[f"{pid}/instruction.md"] = instruction(pid, n).encode("utf-8")
        blobs[f"{pid}/{H.OUTPUT_NAME[pid]}"] = csv_bytes([{**r, "participant_id": pid} for r in rows])
    scr = screen(blobs, content)
    if not scr["ok"]:
        sys.exit(f"screen failed: {json.dumps(scr)[:2000]}")
    # every participant file must differ only in participant_id
    norm = {pid: blobs[f"{pid}/{H.OUTPUT_NAME[pid]}"].replace(pid.encode(), b"PXX") for pid in H.PARTICIPANTS}
    assert len(set(norm.values())) == 1, "participant files differ beyond participant_id"
    rep = {"generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "config": "configs/human_eval_four_rater_pilot_v1.json",
           "content_status": "template-only (content withheld pending permission)", "slides": len(pilot), "rows_per_participant": len(rows),
           "rows_by_type": n, "row_manifest_sha256": sha(man), "files_sha256": {k: sha(v) for k, v in blobs.items()}, "screen": scr, "zips": {}}
    if a.zip_dir:
        os.makedirs(a.zip_dir, exist_ok=True)
        sums = []
        for pid in H.PARTICIPANTS:
            zp = os.path.join(a.zip_dir, f"SlideChain_Evaluation_{pid}.zip")
            with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED) as z:
                for member in ("instruction.md", H.OUTPUT_NAME[pid]):
                    zi = zipfile.ZipInfo(member, ZIP_TIME)
                    zi.compress_type, zi.external_attr = zipfile.ZIP_DEFLATED, 0o644 << 16
                    z.writestr(zi, blobs[f"{pid}/{member}"])
            h = sha(open(zp, "rb").read())
            open(zp + ".sha256", "w").write(f"{h}  {os.path.basename(zp)}\n")
            sums.append(f"{h}  {os.path.basename(zp)}\n")
            rep["zips"][os.path.basename(zp)] = {"sha256": h, "bytes": os.path.getsize(zp), "members": ["instruction.md", H.OUTPUT_NAME[pid]]}
        open(os.path.join(a.zip_dir, "SHA256SUMS"), "w").write("".join(sums))
    if a.release_zip_dir:
        os.makedirs(RESULTS, exist_ok=True)
        release(a, pilot, rows, content, n)
        return
    if a.fill_content:
        ok, why = authorized()
        if not ok:
            sys.exit(f"content not released: {why}")
        rel = os.path.join(DIR, "released")
        os.makedirs(rel, exist_ok=True)
        for pid in H.PARTICIPANTS:
            filled = [{**r, "participant_id": pid, **content.get(r["row_id"], {}),
                       **({"content_status": H.RELEASED} if r["row_id"] in content else {})} for r in rows]
            open(os.path.join(rel, H.OUTPUT_NAME[pid]), "wb").write(csv_bytes(filled))
        rep["released_dir"] = os.path.relpath(rel, ROOT)
    os.makedirs(RESULTS, exist_ok=True)
    json.dump(rep, open(os.path.join(RESULTS, "packages.json"), "w"), indent=1)
    print(json.dumps({k: rep[k] for k in ("slides", "rows_per_participant", "rows_by_type", "zips")} | {"screen_ok": scr["ok"]}, indent=1))


if __name__ == "__main__":
    main()
