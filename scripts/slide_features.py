"""Model-independent per-slide features for pilot selection (stdlib only; reads .pptx as ZIP/XML, read-only).

Slide order follows presentation.xml <p:sldIdLst> (presentation order, hidden slides included and flagged), which is the order
PowerPoint uses when exporting SlideN.JPG. The mapping is accepted for a lecture only if the deck's slide count equals the
number of exported images; otherwise pptx features are NA for that lecture (logged, never guessed).

Usage: python -I scripts/slide_features.py $SLIDECHAIN_DATA_ROOT results/pilot/slide_features.csv
Output contains counts only (no lecture text).
"""
import csv
import glob
import os
import re
import sys
import zipfile
import xml.etree.ElementTree as ET

NS = {"p": "http://schemas.openxmlformats.org/presentationml/2006/main",
      "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
      "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
      "rel": "http://schemas.openxmlformats.org/package/2006/relationships"}
OMATH = "{http://schemas.openxmlformats.org/officeDocument/2006/math}oMath"
MATH_CHARS = re.compile(r"[=+−×÷∑∫∂√α-ωΑ-Ω≤≥≈∞^]")


def deck_slides(pptx):
    z = zipfile.ZipFile(pptx)
    pres = ET.fromstring(z.read("ppt/presentation.xml"))
    size = pres.find("p:sldSz", NS)
    slide_area = int(size.get("cx")) * int(size.get("cy"))
    rels = ET.fromstring(z.read("ppt/_rels/presentation.xml.rels"))
    target = {r.get("Id"): r.get("Target") for r in rels.findall("rel:Relationship", NS)}
    out = []
    for sid in pres.find("p:sldIdLst", NS).findall("p:sldId", NS):
        path = "ppt/" + target[sid.get(f"{{{NS['r']}}}id")].lstrip("/").removeprefix("ppt/")
        root = ET.fromstring(z.read(path))
        text = "".join(t.text or "" for t in root.iter(f"{{{NS['a']}}}t"))
        pic_area = 0
        for pic in root.iter(f"{{{NS['p']}}}pic"):
            ext = pic.find(".//a:xfrm/a:ext", NS)
            if ext is not None:
                pic_area += int(ext.get("cx")) * int(ext.get("cy"))
        out.append({
            "hidden": root.get("show") == "0",
            "onslide_text_chars": len(text.strip()),
            "n_pictures": sum(1 for _ in root.iter(f"{{{NS['p']}}}pic")),
            "picture_area_frac": round(min(pic_area / slide_area, 1.0), 4),
            "n_graphic_frames": sum(1 for _ in root.iter(f"{{{NS['p']}}}graphicFrame")),
            "n_omath": sum(1 for _ in root.iter(OMATH)),
            "onslide_math_chars": len(MATH_CHARS.findall(text)),
        })
    return out


def main(root, out_csv):
    os.makedirs(os.path.dirname(out_csv), exist_ok=True)
    rows, log = [], []
    for lec in range(1, 24):
        L = os.path.join(root, f"Lecture {lec}")
        imgs = sorted(int(m.group(1)) for f in os.listdir(os.path.join(L, "Images"))
                      if (m := re.match(r"Slide(\d+)\.jpe?g$", f, re.I)))
        decks = glob.glob(os.path.join(L, "Final", "*.pptx"))
        feats = None
        if len(decks) != 1:
            log.append(f"Lecture {lec}: {len(decks)} decks -> pptx features NA")
        else:
            feats = deck_slides(decks[0])
            if len(feats) != len(imgs) or imgs != list(range(1, len(imgs) + 1)):
                log.append(f"Lecture {lec}: deck has {len(feats)} slides, {len(imgs)} images -> pptx features NA")
                feats = None
        for s in imgs:
            txt = open(os.path.join(L, "Texts", f"Slide{s}.txt"), encoding="utf-8", errors="replace").read()
            row = {"lecture": lec, "slide": s, "transcript_chars": len(txt.strip()),
                   "transcript_words": len(txt.split()), "transcript_math_chars": len(MATH_CHARS.findall(txt))}
            f = feats[s - 1] if feats else {}
            for k in ("hidden", "onslide_text_chars", "n_pictures", "picture_area_frac", "n_graphic_frames", "n_omath",
                      "onslide_math_chars"):
                row[k] = f.get(k, "NA")
            rows.append(row)
    with open(out_csv, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f"{len(rows)} slides; mapping log:", *(log or ["all 23 decks map 1:1 to images"]), sep="\n  ")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
