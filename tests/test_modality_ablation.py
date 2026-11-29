"""scripts/run_modality_ablation.py (pre-registered modality ablation v1): the three prompt specs share the v1.1 task/rules/schema byte
for byte; only the image-only spec lacks the transcript slot; the runtime guard rejects a leaked transcript, a leaked image and a
missing image; the blank-image shim yields a white image of the slide's own size; the sample is the 161 analysis slides."""
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import run_modality_ablation as M  # noqa: E402

try:
    import PIL  # noqa: F401
    HAVE_PIL = True
except ImportError:  # base interpreter without Pillow
    HAVE_PIL = False


def spec(name):
    return json.load(open(os.path.join(ROOT, M.SPEC.format(name))))


class FakeEnc(dict):
    pass


class TestModalitySpecs(unittest.TestCase):
    def test_common_task_specification(self):
        v11 = json.load(open(os.path.join(ROOT, "configs/prompt_spec_v1_1.json")))
        specs = {n: spec(n) for n in ("combined", "image_only", "transcript_only")}
        self.assertEqual(len({s["system"] for s in specs.values()}), 1)
        for task, txt in v11["tasks"].items():
            rest = txt.split("\n\nTask:", 1)[1]
            for n, s in specs.items():
                self.assertEqual(s["tasks"][task].split("\n\nTask:", 1)[1], rest, (n, task))
                self.assertTrue(s["tasks"][task].startswith(s["input_preamble"]))
        for task in v11["tasks"]:
            self.assertEqual(specs["combined"]["tasks"][task], v11["tasks"][task])
            self.assertEqual(specs["combined"]["tasks"][task].count("<<SLIDE_TEXT>>"), 1)
            self.assertEqual(specs["transcript_only"]["tasks"][task].count("<<SLIDE_TEXT>>"), 1)
            self.assertNotIn("<<SLIDE_TEXT>>", specs["image_only"]["tasks"][task])

    def test_blank_condition_uses_combined_text(self):
        self.assertEqual(M.CONDITIONS["M_blank_image"]["spec"], M.CONDITIONS["M_combined"]["spec"])


class TestGuard(unittest.TestCase):
    T = "the lecturer explains filtered back projection in detail"

    def test_image_only_rejects_transcript(self):
        enc = FakeEnc(pixel_values=1)
        with self.assertRaises(RuntimeError):
            M.guard("M_image_only", "prompt " + self.T, enc, {"image_tokens": 5}, self.T)
        self.assertFalse(M.guard("M_image_only", "prompt without it", enc, {"image_tokens": 5}, self.T)["transcript_in_prompt"])

    def test_transcript_only_rejects_any_image_input(self):
        with self.assertRaises(RuntimeError):
            M.guard("M_transcript_only", self.T, FakeEnc(pixel_values=1), {"image_tokens": 0}, self.T)
        with self.assertRaises(RuntimeError):
            M.guard("M_transcript_only", self.T, FakeEnc(), {"image_tokens": 3}, self.T)
        self.assertEqual(M.guard("M_transcript_only", self.T, FakeEnc(), {"image_tokens": 0}, self.T)["pixel_inputs"], [])

    def test_image_conditions_require_image_and_transcript(self):
        for c in ("M_combined", "M_blank_image"):
            with self.assertRaises(RuntimeError):
                M.guard(c, self.T, FakeEnc(), {"image_tokens": 0}, self.T)
            with self.assertRaises(RuntimeError):
                M.guard(c, "no transcript", FakeEnc(pixel_values=1), {"image_tokens": 9}, self.T)


class TestBlankImageAndSample(unittest.TestCase):
    @unittest.skipUnless(HAVE_PIL, "Pillow not installed")
    def test_blank_shim_is_white_and_same_size(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "s.jpg")
            Image.new("RGB", (64, 48), (10, 120, 200)).save(p)
            shim = M.BlankImageModule(Image)
            img = shim.open(p).convert("RGB")
            self.assertEqual(img.size, (64, 48))
            self.assertEqual(img.getextrema(), ((255, 255), (255, 255), (255, 255)))

    def test_sample_is_161_analysis_slides(self):
        pairs = M.sample_pairs()
        self.assertEqual(len(pairs), 161)
        self.assertEqual(len(set(pairs)), 161)

    def test_internvl_not_in_scope(self):
        self.assertNotIn("OpenGVLab/InternVL3-14B", M.MODELS)


if __name__ == "__main__":
    unittest.main()
