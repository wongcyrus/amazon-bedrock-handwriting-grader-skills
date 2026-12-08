import base64
import io
import importlib.util
import json
import os
import re
import select
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import yaml
from openpyxl import Workbook, load_workbook
from PIL import Image
from pypdf import PdfReader, PdfWriter
from docx import Document
from pptx import Presentation
from matplotlib.axes import Axes

from handwriting_grader.advanced import create_analysis
from handwriting_grader.analytics import question_boxplots, question_passing_policy
from handwriting_grader.cli import check_exam, main
from handwriting_grader.grade_review import approve_grading, read_approved_grading, validate_review
from handwriting_grader.grading import BedrockGrader, approved_inputs, grade_exam, resume_grading, retry_grading, safe_append
from handwriting_grader.regions import atomic_json, file_hash, prepare_regions, verify_run
from handwriting_grader.reporting import passing_policy, passing_rows, report_rows, sample_rows, write_workbooks
from handwriting_grader.rubric import approve_rubric, import_rubric, write_rubric
from handwriting_grader.score_editor import ScoreServer


class FakeGrader:
    def __init__(self, models, endpoint, api_version):
        self.ids = iter(["001", "002"])

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        pass

    def ocr(self, image, field):
        if field == "ID":
            return next(self.ids)
        if field == "NAME":
            return "Example name"
        return "A" if field == "CLASS" else "Example answer"

    def grade(self, question, answer="", image=None):
        return {"answer": "Example answer", "mark": 1.0, "similarity_score": 0.5, "reasoning": "Example"}

    def moderate(self, question, entries):
        return {
            entry["script_index"]: {
                "script_index": entry["script_index"],
                "moderated_mark": entry["mark"],
                "flag": entry["script_index"] == 0,
                "note": "Check" if entry["script_index"] == 0 else "",
            }
            for entry in entries
        }


class GroupedAnswerOrderingTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "Node.js is required")
    def test_similarity_labels_describe_displayed_values(self):
        editor = Path(__file__).resolve().parents[1] / "src" / "handwriting_grader" / "score_editor.html"
        script = """
const fs = require("fs"), vm = require("vm"), assert = require("assert");
const source = fs.readFileSync(process.argv[1], "utf8");
const start = source.indexOf("function updateSimilarityLabels(");
const end = source.indexOf("\\nfunction moveBlankZeroAnswersLast(", start);
assert(start >= 0 && end > start);
const elements = {"similarity-label": {parentElement: {}}, "similarity-toggle": {}};
vm.runInNewContext(source.slice(start, end) + `
  updateSimilarityLabels(true);
  if (byId("similarity-label").textContent !== "Group Similarity") throw Error("group label");
  if (byId("similarity-toggle").textContent !== "Group Similarity") throw Error("group toggle");
  if (byId("similarity-label").parentElement.title !==
      "Click to sort by answer similarity and exit grouped view") throw Error("group sort title");
  updateSimilarityLabels(false);
`, {byId: id => elements[id]});
assert.strictEqual(elements["similarity-label"].textContent, "Answer Similarity");
assert.strictEqual(elements["similarity-toggle"].textContent, "Answer Similarity");
assert.strictEqual(elements["similarity-label"].parentElement.title, "Click to sort by answer similarity");
"""
        subprocess.run([shutil.which("node"), "-e", script, str(editor)], check=True, capture_output=True, text=True)

    @unittest.skipUnless(shutil.which("node"), "Node.js is required")
    def test_blank_zero_answers_move_last_without_hiding_unscored_items(self):
        editor = Path(__file__).resolve().parents[1] / "src" / "handwriting_grader" / "score_editor.html"
        script = """
const fs = require("fs"), vm = require("vm"), assert = require("assert");
const source = fs.readFileSync(process.argv[1], "utf8");
const start = source.indexOf("function moveBlankZeroAnswersLast(");
const end = source.indexOf("\\nlet allStatusIncompleteOnly", start);
assert(start >= 0 && end > start);
vm.runInThisContext(source.slice(start, end));
const item = (id, answer, score, hasScore = true, needsManual = false) =>
  ({id, answer, score, hasScore, needsManual});
for (const model of ["Word Overlap", "text-embedding-3-small"]) {
  const clusters = [
    {repText: "(empty)", model, items: [
      item("blank-zero", "", 0), item("unscored", "", 0, false),
      item("needs-manual", "", 0, true, true), item("blank-positive", "", 1)
    ]},
    {repText: "answer", model, items: [item("zero-answer", "incorrect", 0)]},
    {repText: "", model, items: [item("whitespace-zero", "  ", 0)]}
  ];
  const result = moveBlankZeroAnswersLast(clusters);
  assert.deepStrictEqual(result.map(c => c.items.map(i => i.id)),
    [["unscored", "needs-manual", "blank-positive"], ["zero-answer"],
     ["blank-zero", "whitespace-zero"]]);
  assert.strictEqual(result[1].ungrouped, true);
  assert.strictEqual(result[2].blankZero, true);
  assert.strictEqual(clusters[0].items.length, 4);
  const separated = moveBlankZeroAnswersLast([
    {items: [item("first", "one", 1)]},
    {items: [item("same-a", "same", 1), item("same-b", "same", 1)]},
    {items: [item("second", "two", 1)]},
    {items: [item("blank", "", 0)]}
  ]);
  assert.deepStrictEqual(separated.map(c => c.items.map(i => i.id)),
    [["same-a", "same-b"], ["first", "second"], ["blank"]]);
  assert.strictEqual(separated[1].ungrouped, true);
  assert.strictEqual(separated[2].blankZero, true);
}
"""
        subprocess.run([shutil.which("node"), "-e", script, str(editor)], check=True, capture_output=True, text=True)

    @unittest.skipUnless(shutil.which("node"), "Node.js is required")
    def test_confirm_question_blocks_invalid_marks_including_hidden_rows(self):
        editor = Path(__file__).resolve().parents[1] / "src" / "handwriting_grader" / "score_editor.html"
        script = """
const fs = require("fs"), vm = require("vm"), assert = require("assert");
const source = fs.readFileSync(process.argv[1], "utf8");
const start = source.indexOf('byId("mark-question-reviewed").onclick =');
const end = source.indexOf("\\nasync function loadTableImages()", start);
assert(start >= 0 && end > start);
let calls = 0, status = "";
const elements = {"mark-question-reviewed": {}, "inline-mark-0": {value: "1"},
  "review-workspace": {scrollTop: 500}};
const mark = value => ({manual_mark: null, moderated_mark: value, raw_mark: value,
  answer: "", reasoning: "", reviewed: false, grading_failed: false, moderator_flag: false});
const state = {revision: "test", questions: [{question_number: "Q1", marks: 2}],
  scripts: [{script_index: 0}, {script_index: 1}], marks: [[mark(1)], [mark(null)]]};
const context = {state, section: "0", byId: id => elements[id] || null,
  message: text => status = text, setBusy: () => {}, updateRevision: () => {},
  reload: async () => { state.marks.forEach(row => row[0].reviewed = true); },
  api: async () => { calls++; return {json: async () => ({revision: "new"})}; },
  document: {activeElement: null}, render: async () => {}};
vm.runInNewContext(source.slice(start, end), context);
(async () => {
  await elements["mark-question-reviewed"].onclick();
  assert.strictEqual(calls, 0);
  assert.match(status, /#2 \\(empty\\)/);
  assert.strictEqual(elements["review-workspace"].scrollTop, 500);
  state.marks[1][0].moderated_mark = 0;
  elements["inline-mark-0"].value = "  ";
  await elements["mark-question-reviewed"].onclick();
  assert.strictEqual(calls, 0);
  assert.match(status, /#1 \\(empty\\)/);
  for (const [value, reason] of [["abc", "not numeric"], ["-1", "outside"], ["3", "outside"]]) {
    elements["inline-mark-0"].value = value;
    await elements["mark-question-reviewed"].onclick();
    assert.strictEqual(calls, 0);
    assert(status.includes(reason));
  }
  elements["inline-mark-0"].value = "1";
  state.marks[1][0].moderated_mark = 3;
  await elements["mark-question-reviewed"].onclick();
  assert.strictEqual(calls, 0);
  assert.match(status, /#2 \\(outside/);
  state.marks[1][0].moderated_mark = 0;
  await elements["mark-question-reviewed"].onclick();
  assert.strictEqual(calls, 1);
  assert.strictEqual(elements["review-workspace"].scrollTop, 500);
  state.questions.push({question_number: "Q2", marks: 2});
  state.marks.forEach(row => { row[0].reviewed = false; row.push(mark(1)); });
  await elements["mark-question-reviewed"].onclick();
  assert.strictEqual(calls, 2);
  assert.strictEqual(context.section, "1");
  assert.strictEqual(elements["review-workspace"].scrollTop, 0);
})().catch(error => { console.error(error); process.exitCode = 1; });
"""
        subprocess.run([shutil.which("node"), "-e", script, str(editor)], check=True, capture_output=True, text=True)


class GradingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        book = Workbook()
        sheet = book.active
        sheet.title = "Roster"
        sheet.append(["ID", "NAME", "CLASS"])
        sheet.append(["001", "One", "A"])
        sheet.append(["002", "Two", "A"])
        book.save(self.root / "roster.xlsx")
        book.close()
        from PIL import Image, ImageDraw
        pages = []
        for idx in range(4):
            img = Image.new("RGB", (200, 300), "white")
            draw = ImageDraw.Draw(img)
            for box in ((5, 5, 90, 60), (110, 5, 195, 60),
                        (5, 230, 90, 295), (110, 230, 195, 295)):
                draw.rectangle(box, outline="black", width=2)
                draw.text((box[0] + 5, box[1] + 5), "Form", fill="black")
            for y_off in range(2, 100, 6):
                draw.line([(0, y_off), (200, y_off)], fill="black", width=2)
            draw.rectangle((15, 5, 23, 12), fill="white")
            draw.line((16, 6, 16 + idx * 2, 11), fill="black", width=2)
            if idx % 2 == 0:
                draw.rectangle([(20, 140), (180, 210)], fill="black")
            else:
                draw.ellipse([(40, 220), (160, 285)], fill="black")
            pages.append(img)
        pages[0].save(self.root / "scan.pdf", save_all=True, append_images=pages[1:], resolution=72.0)
        write_rubric(self.root / "source.xlsx", [{
            "question_number": "Q1", "question_text": "Question",
            "marking_scheme": "Award two marks", "marks": 2,
        }])
        self.config = {
            "exam": {
                "name": "Example", "roster": "roster.xlsx", "roster_sheet": "Roster",
                "scanned_pdf": "scan.pdf", "marking_scheme": "source.xlsx", "output_dir": "output",
            },
            "layout": {"pages_per_student": 2, "same_layout_for_all": True},
        }
        self.exam = self.root / "exam.yaml"
        self.exam.write_text(yaml.safe_dump(self.config))
        self.models = self.root / "models.yaml"
        self.models.write_text(yaml.safe_dump({
            "amazon_bedrock": {"region": "us-east-1"},
            "models": {"ocr": "qwen.qwen3-vl-235b-a22b", "grading": "qwen.qwen3-vl-235b-a22b", "moderation": "moonshotai.kimi-k2.5"},
        }))
        _, self.summary = check_exam(self.config, self.root)
        import_rubric(self.config, self.root, self.exam)
        approve_rubric(self.config, self.root, self.exam)
        regions = prepare_regions(self.config, self.root, 2)
        _, manifest = verify_run(self.config, self.root, self.exam)
        boxes = [
            {"x": i * 40, "y": 10, "width": 30, "height": 30, "label": label}
            for i, label in enumerate(["NAME", "ID", "CLASS", "1"])
        ]
        annotations = {"0": boxes, "1": []}
        atomic_json(regions / "draft.json", {"revision": 1, "annotations": annotations, "reviewed": [0, 1]})
        atomic_json(regions / "annotations.json", annotations)
        atomic_json(regions / "approval.json", {
            "annotations_sha256": file_hash(regions / "annotations.json"),
            "config_sha256": manifest["config_sha256"], "pdf_sha256": manifest["pdf_sha256"],
            "revision": 1,
        })

    def run_grading(self, provider=FakeGrader):
        return grade_exam(self.config, self.root, self.exam, self.models, "https://bedrock-runtime.us-east-1.amazonaws.com", "v1",
                          self.summary, provider_factory=provider)

    def test_scanner_size_correction_preserves_raw_evidence_and_source_pdf(self):
        images = self.root / "output" / "regions" / "images"
        scanned = self.root / "scanner-size.jpg"
        with Image.open(images / "0.jpg") as image:
            size = image.size
            image.resize((image.width + 1, image.height), Image.Resampling.LANCZOS).save(scanned, quality=95)
        original_pdf_hash = file_hash(self.root / "scan.pdf")
        pages = [images / "0.jpg", images / "1.jpg", scanned, images / "1.jpg"]
        with patch("handwriting_grader.grading.render_pdf_to_images", return_value=pages):
            target = self.run_grading()
        self.assertEqual((target / "original-images" / "2.jpg").read_bytes(), scanned.read_bytes())
        self.assertEqual(file_hash(self.root / "scan.pdf"), original_pdf_hash)
        with Image.open(target / "images" / "2.jpg") as corrected:
            self.assertEqual(corrected.size, size)
        report = json.loads((target / "scanner-alignment.json").read_text())
        self.assertTrue(report["pages"][2]["corrected"])
        self.assertEqual(report["pages"][2]["source_size"], [size[0] + 1, size[1]])
        self.assertTrue(json.loads((target / "results.json").read_text())["completed"])

    def test_uncertain_scanner_correction_stops_before_model_calls(self):
        images = self.root / "output" / "regions" / "images"
        blank = self.root / "unrecognizable.jpg"
        with Image.open(images / "1.jpg") as image:
            Image.new("RGB", image.size, "white").save(blank)
        pages = [images / "0.jpg", images / "1.jpg", images / "0.jpg", blank]
        provider = unittest.mock.Mock()
        with patch("handwriting_grader.grading.render_pdf_to_images", return_value=pages):
            with self.assertRaisesRegex(ValueError, r"uncertain at PDF page 4 \(Script #2\)"):
                self.run_grading(provider)
        provider.assert_not_called()
        self.assertFalse((self.root / "output" / "grading").exists())

    def test_scanner_without_landmarks_stops_before_model_calls(self):
        from PIL import ImageDraw

        regions = self.root / "output" / "regions"
        images = regions / "images"
        with Image.open(images / "1.jpg") as image:
            size = image.size
        Image.new("RGB", size, "white").save(images / "1.jpg")
        manifest_path = regions / "manifest.json"
        manifest = json.loads(manifest_path.read_text())
        manifest["pages"][1]["sha256"] = file_hash(images / "1.jpg")
        atomic_json(manifest_path, manifest)
        scan = Image.new("RGB", (size[0] + 1, size[1]), "white")
        ImageDraw.Draw(scan).rectangle((40, 100, 200, 300), fill=(230, 230, 230))
        faint = self.root / "faint-scan.jpg"
        scan.save(faint, quality=100)
        pages = [images / "0.jpg", faint, images / "0.jpg", images / "1.jpg"]
        provider = unittest.mock.Mock()
        with patch("handwriting_grader.grading.render_pdf_to_images", return_value=pages):
            with self.assertRaisesRegex(ValueError, r"uncertain at PDF page 2 \(Script #1\).*fewer than three"):
                self.run_grading(provider)
        provider.assert_not_called()
        self.assertFalse((self.root / "output" / "grading").exists())

    def test_scanner_evidence_must_match_images_before_model_calls(self):
        from handwriting_grader.grading import render_scripts

        def change_registered_page(*args):
            pages = render_scripts(*args)
            pages[-1].write_bytes(b"changed after registration")
            return pages

        provider = unittest.mock.Mock()
        with patch("handwriting_grader.grading.render_scripts", side_effect=change_registered_page):
            with self.assertRaisesRegex(ValueError, "Scanner alignment evidence does not match"):
                self.run_grading(provider)
        provider.assert_not_called()
        self.assertFalse((self.root / "output" / "grading").exists())

    def test_scanner_evidence_changes_block_review_and_recovery(self):
        from handwriting_grader.grade_review import verify_grading_run

        target = self.run_grading()
        original = target / "original-images" / "0.jpg"
        saved = original.read_bytes()
        original.write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "original scanner image changed"):
            verify_grading_run(self.config, self.root, self.exam)
        provider = unittest.mock.Mock()
        with self.assertRaisesRegex(ValueError, "original scanner image changed"):
            retry_grading(self.config, self.root, self.exam, self.summary,
                          provider_factory=provider, re_ocr_fields=["ID"])
        provider.assert_not_called()
        original.write_bytes(saved)
        report = target / "scanner-alignment.json"
        report_saved = report.read_bytes()
        report.write_text("{}")
        with self.assertRaisesRegex(ValueError, "Scanner alignment evidence changed"):
            verify_grading_run(self.config, self.root, self.exam)
        report.write_bytes(report_saved)
        retry_grading(self.config, self.root, self.exam, self.summary,
                      provider_factory=FakeGrader, re_ocr_fields=["ID"])

    def test_batch_cache_aliases_reach_preview_and_grading_manifest(self):
        settings = yaml.safe_load(self.models.read_text())
        settings["caching"] = {"enabled": True, "agents": {
            "one_pass_grading": True, "one_pass_metadata_ocr": True}}
        self.models.write_text(yaml.safe_dump(settings))
        with redirect_stdout(io.StringIO()) as preview:
            self.assertEqual(main(["grade", "--exam", str(self.exam), "--model-config", str(self.models)]), 1)
        self.assertIn("Cache: ['batch_grading', 'batch_metadata_ocr']", preview.getvalue())
        root = self.run_grading()
        self.assertEqual(json.loads((root / "manifest.json").read_text())["cache_agents"],
                         ["batch_grading", "batch_metadata_ocr"])

    def test_invalid_ids_checkpoint_all_metadata_before_any_answer_crop(self):
        from handwriting_grader.grading import StudentIDCheckFailed, crop_image
        for ids, pages in ((["", "002"], [1]), (["001", "999"], [3]), (["001", "001"], [1, 3])):
            for mode in ("batch", "item"):
                with self.subTest(ids=ids, mode=mode):
                    class InvalidIDs(FakeGrader):
                        fields = []

                        def __init__(self, *args):
                            self.ids = iter(ids)

                        def ocr(self, image, field):
                            self.fields.append(field)
                            return super().ocr(image, field)

                        def grade(self, *args, **kwargs):
                            raise AssertionError("Answers must not be sent")

                    root = self.root / "output" / "grading"
                    if root.exists():
                        shutil.rmtree(root)
                    with patch("handwriting_grader.grading.crop_image", wraps=crop_image) as crop:
                        with self.assertRaises(StudentIDCheckFailed) as exc:
                            grade_exam(self.config, self.root, self.exam, self.models, "endpoint", "v1",
                                       self.summary, provider_factory=InvalidIDs, mode=mode)
                    self.assertEqual(len(crop.call_args_list), 6)
                    self.assertEqual(InvalidIDs.fields, ["ID", "CLASS", "NAME"] * 2)
                    saved = json.loads((root / "results.json").read_text())
                    self.assertEqual(len(saved["scripts"]), 2)
                    self.assertEqual(saved["marks"], [])
                    self.assertFalse(saved["completed"])
                    self.assertFalse((root / "review.xlsx").exists())
                    report = json.loads((root / "id-check.json").read_text())
                    self.assertEqual([issue["pdf_page"] for issue in report["issues"]], pages)
                    for page in pages:
                        self.assertIn(f"PDF page {page}", str(exc.exception))
                    self.assertEqual((root / "id-check.json").stat().st_mode & 0o077, 0)

    def test_valid_ids_can_follow_scan_order_not_roster_order(self):
        class Reordered(FakeGrader):
            def __init__(self, *args):
                self.ids = iter([" 002 ", "001"])

        root = self.run_grading(Reordered)
        saved = json.loads((root / "results.json").read_text())
        self.assertEqual([row["id_ocr"].strip() for row in saved["scripts"]], ["002", "001"])
        self.assertTrue(saved["completed"])
        self.assertTrue(json.loads((root / "id-check.json").read_text())["passed"])

    def enable_metadata_cache(self):
        settings = yaml.safe_load(self.models.read_text())
        settings["caching"] = {"enabled": True, "agents": {"ocr": True}}
        self.models.write_text(yaml.safe_dump(settings))

    def test_resume_reextracts_only_rejected_saved_metadata_bypassing_cache(self):
        from handwriting_grader.grading import StudentIDCheckFailed
        self.enable_metadata_cache()

        class BadID(FakeGrader):
            def __init__(self, *args):
                self.ids = iter(["001", "rejected"])

        with self.assertRaises(StudentIDCheckFailed):
            self.run_grading(BadID)
        root = self.root / "output" / "grading"
        image_hashes = [file_hash(root / "images" / f"{index}.jpg") for index in range(4)]
        preview = io.StringIO()
        with patch("handwriting_grader.grading.resume_grading") as resume, redirect_stdout(preview):
            self.assertEqual(main(["resume-grading", "--exam", str(self.exam)]), 1)
            resume.assert_not_called()
        self.assertIn("1 metadata request(s)", preview.getvalue())
        self.assertIn("Script #2, PDF page 3", preview.getvalue())
        self.assertIn("Rejected metadata cache is bypassed", preview.getvalue())

        class Corrected(FakeGrader):
            fields = []

            def __init__(self, *args):
                self.ids = iter(["002"])

            def ocr(self, image, field):
                self.fields.append(field)
                return super().ocr(image, field)

        with patch("handwriting_grader.grading.render_scripts", side_effect=AssertionError("Use saved pages")):
            resume_grading(self.config, self.root, self.exam, self.summary, provider_factory=Corrected)
        self.assertEqual([field for field in Corrected.fields if field != "answer"], ["ID", "CLASS", "NAME"])
        self.assertEqual([file_hash(root / "images" / f"{index}.jpg") for index in range(4)], image_hashes)
        self.assertTrue(json.loads((root / "results.json").read_text())["completed"])

    def test_resume_rejects_edited_source_before_provider_creation(self):
        from handwriting_grader.grading import StudentIDCheckFailed
        from unittest.mock import Mock

        class BadID(FakeGrader):
            def __init__(self, *args):
                self.ids = iter(["001", "rejected"])

        with self.assertRaises(StudentIDCheckFailed):
            self.run_grading(BadID)
        with (self.root / "scan.pdf").open("ab") as source:
            source.write(b"\nchanged")
        factory = Mock(side_effect=AssertionError("No provider"))
        with self.assertRaisesRegex(ValueError, "changed"):
            resume_grading(self.config, self.root, self.exam, self.summary, provider_factory=factory)
        factory.assert_not_called()

    def test_explicit_id_retry_bypasses_rejected_cache_rechecks_and_does_not_finish_missing_answers(self):
        from handwriting_grader.grading import StudentIDCheckFailed, crop_image
        self.enable_metadata_cache()

        class BadID(FakeGrader):
            def __init__(self, *args):
                self.ids = iter(["001", "rejected"])

        with self.assertRaises(StudentIDCheckFailed):
            self.run_grading(BadID)
        root = self.root / "output" / "grading"
        results = json.loads((root / "results.json").read_text())
        results["scripts"][1]["errors"] = [{"field": "ID", "type": "Old"}, {"field": "NAME", "type": "Keep"}]
        atomic_json(root / "results.json", results)
        for provider, success in ((BadID, False), (FakeGrader, True)):
            with self.subTest(success=success), patch("handwriting_grader.grading.crop_image", wraps=crop_image) as crop:
                if success:
                    retry_grading(self.config, self.root, self.exam, self.summary,
                                  provider_factory=provider, re_ocr_fields=["ID"])
                else:
                    with self.assertRaises(StudentIDCheckFailed):
                        retry_grading(self.config, self.root, self.exam, self.summary,
                                      provider_factory=provider, re_ocr_fields=["ID"])
                self.assertEqual(len(crop.call_args_list), 2)
            saved = json.loads((root / "results.json").read_text())
            self.assertFalse(saved["completed"])
            self.assertEqual(saved["marks"], [])
            self.assertFalse((root / "review.xlsx").exists())
            self.assertEqual(saved["scripts"][1]["errors"], [{"field": "NAME", "type": "Keep"}])
        self.assertTrue(json.loads((root / "id-check.json").read_text())["passed"])
        resume_grading(self.config, self.root, self.exam, self.summary, provider_factory=FakeGrader)
        self.assertTrue(json.loads((root / "results.json").read_text())["completed"])

    def test_explicit_id_retry_preserves_valid_metadata_cache(self):
        self.enable_metadata_cache()
        root = self.run_grading()

        class NoMetadataCalls(FakeGrader):
            def ocr(self, *args, **kwargs):
                raise AssertionError("Valid cached metadata should be preserved")

        retry_grading(self.config, self.root, self.exam, self.summary,
                      provider_factory=NoMetadataCalls, re_ocr_fields=["ID"])
        self.assertTrue(json.loads((root / "id-check.json").read_text())["passed"])

    def test_explicit_full_metadata_retry_bypasses_rejected_cache(self):
        from handwriting_grader.grading import StudentIDCheckFailed, crop_image
        self.enable_metadata_cache()

        class BadID(FakeGrader):
            def __init__(self, *args):
                self.ids = iter(["001", "rejected"])

        with self.assertRaises(StudentIDCheckFailed):
            self.run_grading(BadID)
        with patch("handwriting_grader.grading.crop_image", wraps=crop_image) as crop:
            root = retry_grading(
                self.config, self.root, self.exam, self.summary, provider_factory=FakeGrader,
                re_ocr_fields=["ID", "CLASS", "NAME"],
            )
        self.assertEqual(len(crop.call_args_list), 6)
        results = json.loads((root / "results.json").read_text())
        self.assertEqual([row["id_ocr"] for row in results["scripts"]], ["001", "002"])
        self.assertEqual(results["marks"], [])
        self.assertFalse(results["completed"])
        self.assertFalse((root / "review.xlsx").exists())

    def test_bad_rendered_page_count_or_layout_dimensions_stop_before_provider(self):
        from unittest.mock import Mock
        wrong_size = self.root / "wrong-size.jpg"
        Image.new("RGB", (10, 10), "white").save(wrong_size)
        factory = Mock(side_effect=AssertionError("No provider"))
        for pages, message in (([], "page count"), ([wrong_size] * 4, "different dimensions")):
            with self.subTest(message=message), \
                 patch("handwriting_grader.grading.render_pdf_to_images", return_value=pages):
                with self.assertRaisesRegex(ValueError, message):
                    self.run_grading(factory)
        factory.assert_not_called()
        self.assertFalse((self.root / "output" / "grading").exists())

    def fill_review(self, path, *, flagged_override=1):
        book = load_workbook(path)
        scripts = book["Scripts"]
        for index, student in enumerate(("001", "002"), start=2):
            scripts.cell(index, 4, student)
            scripts.cell(index, 5, "yes")
        marks = book["Marks"]
        for row in range(2, 4):
            marks.cell(row, 12, "yes")
            if flagged_override is not None and marks.cell(row, 1).value == 0:
                marks.cell(row, 11, flagged_override)
            elif flagged_override is None and marks.cell(row, 1).value == 0:
                marks.cell(row, 11, None)
        book.save(path)
        book.close()

    def start_score_editor(self):
        self.score_server = ScoreServer(self.config, self.root, config_path=self.exam)
        thread = threading.Thread(target=self.score_server.serve_forever, daemon=True)
        thread.start()

        def cleanup():
            self.score_server.shutdown()
            thread.join(timeout=5)
            self.score_server.server_close()

        self.addCleanup(cleanup)

    def score_request(self, path, body=None, *, token=True, origin=True, host=None):
        headers = {}
        if token:
            headers["Authorization"] = f"Bearer {self.score_server.token}"
        if host is not None:
            headers["Host"] = host
        if body is not None:
            headers["Content-Type"] = "application/json"
            if origin:
                headers["Origin"] = self.score_server.origin
            body = json.dumps(body).encode()
        request = urllib.request.Request(self.score_server.origin + path, data=body, headers=headers)
        try:
            response = urllib.request.urlopen(request, timeout=15)
        except urllib.error.HTTPError as error:
            response = error
        with response:
            return response.status, response.read()

    def test_saved_grading_images_are_byte_for_byte_rendered_originals(self):
        from handwriting_grader.grading import render_scripts
        originals = []

        def capture(*args, **kwargs):
            pages = render_scripts(*args, **kwargs)
            originals.extend(page.read_bytes() for page in pages)
            return pages

        with patch("handwriting_grader.grading.render_scripts", side_effect=capture):
            root = self.run_grading()
        self.assertEqual([path.read_bytes() for path in sorted((root / "images").glob("*.jpg"))], originals)

    def test_write_review_never_regenerates_an_existing_workbook(self):
        from handwriting_grader.grading import write_review

        root = self.run_grading()
        results = json.loads((root / "results.json").read_text())
        book = load_workbook(root / "review.xlsx")
        try:
            book["Marks"]["K2"] = 0
            book.save(root / "review.xlsx")
        finally:
            book.close()
        original = (root / "review.xlsx").read_bytes()
        with self.assertRaisesRegex(ValueError, "cannot be regenerated"):
            write_review(root / "review.xlsx", results, overwrite=True)
        self.assertEqual((root / "review.xlsx").read_bytes(), original)
        invalid = root / "invalid.xlsx"
        invalid.write_bytes(b"not a workbook")
        with self.assertRaisesRegex(ValueError, "cannot be regenerated"):
            write_review(invalid, results, overwrite=True)
        self.assertEqual(invalid.read_bytes(), b"not a workbook")

    def test_failed_review_creation_can_resume_without_more_model_calls(self):
        root = self.run_grading()
        (root / "review.xlsx").unlink()

        def partial_save(book, destination):
            destination.write(b"partial workbook")
            raise OSError("synthetic workbook write failure")

        with patch("openpyxl.workbook.workbook.Workbook.save", autospec=True, side_effect=partial_save):
            with self.assertRaisesRegex(OSError, "synthetic workbook write failure"):
                resume_grading(self.config, self.root, self.exam, self.summary, provider_factory=FakeGrader)
        self.assertFalse((root / "review.xlsx").exists())
        with patch("handwriting_grader.grading.continue_grading",
                   side_effect=AssertionError("Completed grading must not call a model")):
            resume_grading(self.config, self.root, self.exam, self.summary, provider_factory=FakeGrader)
        self.assertTrue((root / "review.xlsx").is_file())

    def test_retry_preserves_teacher_edits_and_reopens_changed_question(self):
        class RetryProvider(FakeGrader):
            def grade(self, question, answer="", image=None):
                return {"answer": "New answer", "mark": 2, "similarity_score": 0.9,
                        "reasoning": "New reasoning"}

        root = self.run_grading()
        self.fill_review(root / "review.xlsx")
        book = load_workbook(root / "review.xlsx")
        try:
            book["Marks"]["D2"] = "Teacher correction"
            book["Marks"]["G2"] = "Teacher explanation"
            book["Marks"]["K2"] = 0
            book["Marks"]["N1"] = "teacher note"
            book["Marks"]["N2"] = "Keep this"
            book.save(root / "review.xlsx")
        finally:
            book.close()
        old_hash = file_hash(root / "review.xlsx")
        with patch("handwriting_grader.local_filter.is_blank_cell", return_value=False):
            retry_grading(self.config, self.root, self.exam, self.summary,
                          provider_factory=RetryProvider, question="Q1")
        book = load_workbook(root / "review.xlsx")
        try:
            self.assertEqual(book["Marks"]["D2"].value, "Teacher correction")
            self.assertEqual(book["Marks"]["G2"].value, "Teacher explanation")
            self.assertEqual(book["Marks"]["K2"].value, 0)
            self.assertEqual(book["Marks"]["N2"].value, "Keep this")
            self.assertEqual(book["Marks"]["D3"].value, "New answer")
            self.assertEqual(book["Marks"]["G3"].value, "New reasoning")
            self.assertIsNone(book["Marks"]["L2"].value)
            self.assertIsNone(book["Marks"]["L3"].value)
            self.assertEqual(book["Scripts"]["E2"].value, "yes")
        finally:
            book.close()
        self.assertEqual(file_hash(root / "review-history" / f"{old_hash}.xlsx"), old_hash)
        with self.assertRaisesRegex(ValueError, "Every mark needs explicit human review"):
            validate_review(self.config, self.root, self.exam)

    def test_interrupted_retry_keeps_edits_but_invalidates_affected_review(self):
        class FailingProvider(FakeGrader):
            def grade(self, question, answer="", image=None):
                raise RuntimeError("synthetic provider failure")

        root = self.run_grading()
        self.fill_review(root / "review.xlsx")
        book = load_workbook(root / "review.xlsx")
        try:
            book["Marks"]["D2"] = "Teacher correction"
            book.save(root / "review.xlsx")
        finally:
            book.close()
        with patch("handwriting_grader.local_filter.is_blank_cell", return_value=False):
            with self.assertRaisesRegex(RuntimeError, "synthetic provider failure"):
                retry_grading(self.config, self.root, self.exam, self.summary,
                              provider_factory=FailingProvider, question="Q1")
        book = load_workbook(root / "review.xlsx")
        try:
            self.assertEqual(book["Marks"]["D2"].value, "Teacher correction")
            self.assertIsNone(book["Marks"]["L2"].value)
            self.assertIsNone(book["Marks"]["L3"].value)
        finally:
            book.close()

    def test_partial_retry_checkpoint_cannot_reuse_old_review(self):
        class PartiallyFailingProvider(FakeGrader):
            def __init__(self, *args):
                super().__init__(*args)
                self.calls = 0

            def grade(self, question, answer="", image=None):
                self.calls += 1
                if self.calls == 2:
                    raise RuntimeError("synthetic second request failure")
                return {"answer": "Recovered answer", "mark": 1, "similarity_score": 0.8,
                        "reasoning": "Recovered reasoning"}

        root = self.run_grading()
        self.fill_review(root / "review.xlsx")
        results = json.loads((root / "results.json").read_text())
        for mark in results["marks"]:
            mark.update(raw_mark=None, moderated_mark=None, grading_failed=True)
        atomic_json(root / "results.json", results)
        with patch("handwriting_grader.local_filter.is_blank_cell", return_value=False):
            with self.assertRaisesRegex(RuntimeError, "second request failure"):
                retry_grading(self.config, self.root, self.exam, self.summary,
                              provider_factory=PartiallyFailingProvider)
        persisted = json.loads((root / "results.json").read_text())
        self.assertEqual(persisted["marks"][0]["answer"], "Recovered answer")
        self.assertTrue(persisted["marks"][1]["grading_failed"])
        book = load_workbook(root / "review.xlsx")
        try:
            self.assertIsNone(book["Marks"]["L2"].value)
            self.assertIsNone(book["Marks"]["L3"].value)
        finally:
            book.close()
        with self.assertRaisesRegex(ValueError, "Every mark needs explicit human review"):
            validate_review(self.config, self.root, self.exam)

    def test_retry_reopens_only_identities_for_metadata_ocr(self):
        root = self.run_grading()
        self.fill_review(root / "review.xlsx")
        retry_grading(self.config, self.root, self.exam, self.summary,
                      provider_factory=FakeGrader, re_ocr_fields=["ID"])
        book = load_workbook(root / "review.xlsx")
        try:
            self.assertEqual(book["Scripts"]["D2"].value, "001")
            self.assertIsNone(book["Scripts"]["E2"].value)
            self.assertIsNone(book["Scripts"]["E3"].value)
            self.assertEqual(book["Marks"]["L2"].value, "yes")
            self.assertEqual(book["Marks"]["L3"].value, "yes")
        finally:
            book.close()

    def test_retry_keeps_unaffected_questions_reviewed(self):
        from handwriting_grader.grading import _update_retry_review

        root = self.run_grading()
        self.fill_review(root / "review.xlsx")
        results = json.loads((root / "results.json").read_text())
        book = load_workbook(root / "review.xlsx")
        try:
            for row in list(book["Marks"].iter_rows(min_row=2, values_only=True)):
                new_row = list(row)
                new_row[1] = "Q2"
                book["Marks"].append(new_row)
            book.save(root / "review.xlsx")
        finally:
            book.close()
        results["marks"].extend([{**row, "question": "Q2"} for row in results["marks"]])
        _update_retry_review(root / "review.xlsx", results, results, set(), {"1"},
                             file_hash(root / "review.xlsx"), prepare=True)
        book = load_workbook(root / "review.xlsx")
        try:
            self.assertIsNone(book["Marks"]["L2"].value)
            self.assertIsNone(book["Marks"]["L3"].value)
            self.assertEqual(book["Marks"]["L4"].value, "yes")
            self.assertEqual(book["Marks"]["L5"].value, "yes")
        finally:
            book.close()

    def test_retry_stops_if_workbook_changes_during_provider_call(self):
        root = self.run_grading()
        self.fill_review(root / "review.xlsx")

        class ConcurrentEditProvider(FakeGrader):
            def moderate(self, question, entries):
                book = load_workbook(root / "review.xlsx")
                try:
                    book["Marks"]["D2"] = "Concurrent edit"
                    book.save(root / "review.xlsx")
                finally:
                    book.close()
                return super().moderate(question, entries)

        with patch("handwriting_grader.local_filter.is_blank_cell", return_value=False):
            with self.assertRaisesRegex(ValueError, "changed during retry"):
                retry_grading(self.config, self.root, self.exam, self.summary,
                              provider_factory=ConcurrentEditProvider, question="Q1")
        book = load_workbook(root / "review.xlsx")
        try:
            self.assertEqual(book["Marks"]["D2"].value, "Concurrent edit")
            self.assertIsNone(book["Marks"]["L2"].value)
        finally:
            book.close()

    def test_retry_preview_includes_possible_answer_ocr_calls(self):
        from handwriting_grader.grading import inspect_retry_grading

        self.run_grading()
        info = inspect_retry_grading(self.config, self.root, self.exam, question="Q1")
        self.assertEqual(info["estimated_requests"], 5)

    def test_retry_rejects_malformed_review_before_provider(self):
        from unittest.mock import Mock

        root = self.run_grading()
        book = load_workbook(root / "review.xlsx")
        try:
            book["Marks"]["K2"] = "=1+1"
            book.save(root / "review.xlsx")
        finally:
            book.close()
        original = (root / "review.xlsx").read_bytes()
        provider = Mock()
        with self.assertRaisesRegex(ValueError, "cannot contain formulas"):
            retry_grading(self.config, self.root, self.exam, self.summary,
                          provider_factory=provider, question="Q1")
        provider.assert_not_called()
        self.assertEqual((root / "review.xlsx").read_bytes(), original)

    def test_score_editor_security_concurrency_and_review_invalidation(self):
        root = self.run_grading()
        self.fill_review(root / "review.xlsx")
        approve_grading(self.config, self.root, self.exam)
        with patch("handwriting_grader.score_editor.shared_embedding_cache_path",
                   return_value=self.root / "shared_embed_cache.json"):
            self.start_score_editor()
        self.assertEqual(self.score_request("/api/state", token=False)[0], 403)
        self.assertEqual(self.score_request("/api/state", host="evil.example")[0], 403)
        self.assertEqual(self.score_request("/api/save", {}, origin=False)[0], 403)
        status, content = self.score_request("/api/state")
        self.assertEqual(status, 200)
        state = json.loads(content)
        revision = state["revision"]
        self.assertEqual(state["marks"][0][0]["similarity_score"], 0.5)
        workbook_hash = file_hash(root / "review.xlsx")
        suggestion = {"revision": revision, "script_index": 0, "question_index": 0,
                      "threshold": ".8", "step": ".3"}
        status, content = self.score_request("/api/suggest", suggestion)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(content)["suggestion"], "0.9")
        self.assertEqual(file_hash(root / "review.xlsx"), workbook_hash)
        self.assertEqual(self.score_request("/api/suggest", {**suggestion, "step": "0"})[0], 400)
        self.assertEqual(self.score_request("/api/suggest", {**suggestion, "step": "1e-999999"})[0], 400)
        status, image = self.score_request("/api/image/0/0")
        self.assertEqual(status, 200)
        self.assertEqual(image[:8], b"\x89PNG\r\n\x1a\n")
        self.assertEqual(self.score_request("/api/image/0/full-0")[1][:3], b"\xff\xd8\xff")
        self.assertEqual(self.score_request("/api/image/0/../../review.xlsx")[0], 404)
        change = {
            "revision": revision, "kind": "mark", "script_index": 0, "question_index": 0,
            "answer": "=1+1", "reasoning": "Reviewed", "manual_mark": "", "reviewed": True,
        }
        original_results = (root / "results.json").read_bytes()
        altered = json.loads(original_results)
        altered["marks"][0]["answer"] = "Changed outside the editor"
        (root / "results.json").write_text(json.dumps(altered))
        self.assertEqual(self.score_request("/api/save", change)[0], 409)
        (root / "results.json").write_bytes(original_results)
        self.assertEqual(self.score_request("/api/save", change)[0], 400)
        lock = root / ".score-review.lock"
        lock.write_text("test")
        self.assertEqual(self.score_request("/api/save", change)[0], 409)
        lock.unlink()
        change["manual_mark"] = "2"
        status, content = self.score_request("/api/save", change)
        self.assertEqual(status, 200, content)
        self.assertEqual(self.score_request("/api/save", change)[0], 409)
        self.assertEqual(file_hash(root / "review-history" / f"{workbook_hash}.xlsx"), workbook_hash)
        with self.assertRaisesRegex(ValueError, "changed since approval"):
            read_approved_grading(self.config, self.root, self.exam)
        book = load_workbook(root / "review.xlsx", data_only=False)
        try:
            self.assertEqual(book["Marks"]["D2"].value, "=1+1")
            self.assertEqual(book["Marks"]["D2"].data_type, "s")
        finally:
            book.close()
        state = json.loads(self.score_request("/api/state")[1])
        self.assertIn("has_clusters", state)
        self.assertFalse(state["has_clusters"])
        self.assertEqual(self.score_request("/api/suggest", {**suggestion, "revision": state["revision"]})[0], 400)
        self.assertEqual(self.score_request("/api/approve", {"revision": state["revision"]})[0], 400)
        self.assertEqual(self.score_request("/api/approve", {
            "revision": state["revision"], "confirmed": True,
        })[0], 200)
        self.assertEqual(read_approved_grading(self.config, self.root, self.exam)[2]["marks"][0]["answer"], "=1+1")

    def test_score_editor_save_batch_applies_multiple_items_atomically(self):
        self.run_grading()
        self.start_score_editor()
        state = json.loads(self.score_request("/api/state")[1])
        batch_items = [
            {"script_index": 0, "kind": "script", "reviewed_id": "001", "reviewed": True},
            {"script_index": 1, "kind": "script", "reviewed_id": "002", "reviewed": True},
            {"script_index": 0, "kind": "mark", "question_index": 0, "answer": "A1", "reasoning": "R1", "manual_mark": "2", "reviewed": True},
            {"script_index": 1, "kind": "mark", "question_index": 0, "answer": "A2", "reasoning": "R2", "manual_mark": "1", "reviewed": True},
        ]
        status, body = self.score_request("/api/save-batch", {"revision": state["revision"], "items": batch_items})
        self.assertEqual(status, 200)
        self.assertIn("revision", json.loads(body))
        updated = json.loads(self.score_request("/api/state")[1])
        self.assertTrue(updated["scripts"][0]["reviewed"])
        self.assertTrue(updated["scripts"][1]["reviewed"])
        self.assertEqual(updated["scripts"][0]["reviewed_id"], "001")
        self.assertEqual(updated["marks"][0][0]["manual_mark"], 2)
        self.assertTrue(updated["marks"][0][0]["reviewed"])

    def test_score_editor_reset_review_backs_up_and_restores_fresh_state(self):
        root = self.run_grading()
        self.fill_review(root / "review.xlsx")
        approve_grading(self.config, self.root, self.exam)
        self.assertTrue((root / "approval.json").is_file())
        self.start_score_editor()
        state = json.loads(self.score_request("/api/state")[1])
        self.assertTrue(all(s["reviewed"] for s in state["scripts"]))
        self.assertEqual(self.score_request("/api/reset", {"revision": state["revision"], "confirmed": False})[0], 400)
        status, body = self.score_request("/api/reset", {"revision": state["revision"], "confirmed": True})
        self.assertEqual(status, 200)
        self.assertIn("revision", json.loads(body))
        self.assertFalse((root / "approval.json").exists())
        self.assertTrue(any((root / "review-history").glob("*.xlsx")))
        fresh = json.loads(self.score_request("/api/state")[1])
        self.assertTrue(all(not s["reviewed"] for s in fresh["scripts"]))
        self.assertTrue(all(not fresh["marks"][s["script_index"]][0]["reviewed"] for s in fresh["scripts"]))

    def test_score_editor_reset_does_not_overwrite_concurrent_review(self):
        from handwriting_grader.grading import write_review

        root = self.run_grading()
        self.fill_review(root / "review.xlsx")
        approve_grading(self.config, self.root, self.exam)
        self.start_score_editor()
        state = json.loads(self.score_request("/api/state")[1])

        def change_during_reset(*args, **kwargs):
            write_review(*args, **kwargs)
            book = load_workbook(root / "review.xlsx")
            try:
                book["Marks"]["D2"] = "Concurrent teacher edit"
                book.save(root / "review.xlsx")
            finally:
                book.close()

        with patch("handwriting_grader.grading.write_review", side_effect=change_during_reset):
            status, body = self.score_request("/api/reset", {"revision": state["revision"], "confirmed": True})
        self.assertEqual(status, 409, body)
        self.assertTrue((root / "approval.json").exists())
        book = load_workbook(root / "review.xlsx")
        try:
            self.assertEqual(book["Marks"]["D2"].value, "Concurrent teacher edit")
        finally:
            book.close()

    def test_score_editor_cli_starts_and_serves_review(self):
        self.run_grading()
        command = [sys.executable, "-c", "from handwriting_grader.cli import main; raise SystemExit(main())",
                   "review-grading", "--exam", str(self.exam)]
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            if os.name == "nt":
                line = process.stdout.readline().strip()
            else:
                ready, _, _ = select.select([process.stdout], [], [], 15)
                self.assertTrue(ready, "CLI editor did not become ready")
                line = process.stdout.readline().strip()
            self.assertTrue(line.startswith("Open http://127.0.0.1:"), line)
            url, token = line.removeprefix("Open ").split("#", 1)
            request = urllib.request.Request(url + "api/state", headers={"Authorization": "Bearer " + token})
            with urllib.request.urlopen(request, timeout=15) as response:
                self.assertEqual(response.status, 200)
                self.assertEqual(len(json.load(response)["scripts"]), 2)
        finally:
            if process.poll() is None:
                process.terminate()
            process.communicate(timeout=10)

    def test_score_editor_handles_older_results_without_similarity(self):
        root = self.run_grading()
        results = json.loads((root / "results.json").read_text())
        for mark in results["marks"]:
            del mark["similarity_score"]
        (root / "results.json").write_text(json.dumps(results))
        with patch("handwriting_grader.score_editor.shared_embedding_cache_path",
                   return_value=self.root / "shared_embed_cache.json"):
            self.start_score_editor()
        state = json.loads(self.score_request("/api/state")[1])
        self.assertIsNone(state["marks"][0][0]["similarity_score"])
        status, content = self.score_request("/api/suggest", {
            "revision": state["revision"], "script_index": 0, "question_index": 0,
            "threshold": ".8", "step": ".25",
        })
        self.assertEqual(status, 400)
        self.assertIn("Similarity is unavailable", json.loads(content)["error"])

    def test_bulk_similarity_preview_and_explicit_unreviewed_drafts(self):
        root = self.run_grading()
        self.fill_review(root / "review.xlsx")
        approve_grading(self.config, self.root, self.exam)
        with patch("handwriting_grader.score_editor.shared_embedding_cache_path",
                   return_value=self.root / "shared_embed_cache.json"):
            self.start_score_editor()
        state = json.loads(self.score_request("/api/state")[1])
        request = {"revision": state["revision"], "question_index": 0, "threshold": ".8", "step": ".25"}
        original_hash = file_hash(root / "review.xlsx")
        self.assertEqual(self.score_request("/api/bulk-apply", {**request, "confirmed": True})[0], 400)
        status, response = self.score_request("/api/bulk-preview", request)
        self.assertEqual(status, 200)
        preview = json.loads(response)
        self.assertEqual([x["suggestion"] for x in preview["suggestions"]], ["1.00", "1.00"])
        self.assertEqual(file_hash(root / "review.xlsx"), original_hash)
        selected = [{"script_index": 0, "suggestion": "1.00"}]
        apply = {**request, "preview_token": preview["preview_token"], "selected": selected, "confirmed": True}
        self.assertEqual(self.score_request("/api/bulk-apply", {**apply, "confirmed": False})[0], 400)
        self.assertEqual(self.score_request("/api/bulk-apply", {**apply, "selected": [
            {"script_index": 0, "suggestion": "2"}]})[0], 400)
        self.assertEqual(self.score_request("/api/bulk-apply", apply)[0], 200)
        self.assertEqual(file_hash(root / "review-history" / f"{original_hash}.xlsx"), original_hash)
        workbook = load_workbook(root / "review.xlsx")
        try:
            self.assertEqual(workbook["Marks"]["K2"].value, 1)
            self.assertIsNone(workbook["Marks"]["L2"].value)
            self.assertEqual(workbook["Marks"]["L3"].value, "yes")
        finally:
            workbook.close()
        with self.assertRaises(ValueError):
            read_approved_grading(self.config, self.root, self.exam)
        self.assertEqual(self.score_request("/api/bulk-apply", apply)[0], 400)
        new_state = json.loads(self.score_request("/api/state")[1])
        stale = {**request, "revision": new_state["revision"]}
        self.assertEqual(self.score_request("/api/bulk-preview", request)[0], 409)
        status, response = self.score_request("/api/bulk-preview", stale)
        self.assertEqual(status, 200)

    def test_bulk_similarity_excludes_corrected_answers(self):
        root = self.run_grading()
        self.fill_review(root / "review.xlsx")
        workbook = load_workbook(root / "review.xlsx")
        workbook["Marks"]["D3"] = "Corrected"
        workbook.save(root / "review.xlsx")
        workbook.close()
        with patch("handwriting_grader.score_editor.shared_embedding_cache_path",
                   return_value=self.root / "shared_embed_cache.json"):
            self.start_score_editor()
        state = json.loads(self.score_request("/api/state")[1])
        request = {"revision": state["revision"], "question_index": 0, "threshold": ".8", "step": ".25"}
        status, response = self.score_request("/api/bulk-preview", request)
        self.assertEqual(status, 200)
        preview = json.loads(response)
        self.assertIsNone(preview["suggestions"][1]["suggestion"])
        self.assertIn("original OCR", preview["suggestions"][1]["error"])
        before = file_hash(root / "review.xlsx")
        status, _ = self.score_request("/api/bulk-apply", {
            **request, "preview_token": preview["preview_token"], "confirmed": True,
            "selected": [{"script_index": 1, "suggestion": "1.00"}],
        })
        self.assertEqual(status, 400)
        self.assertEqual(file_hash(root / "review.xlsx"), before)

    def test_adjusted_crop_preview_is_bounded_and_read_only(self):
        root = self.run_grading()
        with patch("handwriting_grader.score_editor.shared_embedding_cache_path",
                   return_value=self.root / "shared_embed_cache.json"):
            self.start_score_editor()
        state = json.loads(self.score_request("/api/state")[1])
        before = {name: file_hash(root / name) for name in ("review.xlsx", "results.json", "manifest.json")}
        request = {"revision": state["revision"], "script_index": 0, "question_index": 0,
                   "x": 1, "y": 2, "width": 15, "height": 20}
        status, content = self.score_request("/api/preview-crop", request)
        self.assertEqual(status, 200)
        with Image.open(io.BytesIO(content)) as image:
            self.assertEqual(image.size, (15, 20))
        for invalid in ({"x": -1}, {"width": 0}, {"x": 999999}, {"height": 1.5}):
            self.assertEqual(self.score_request("/api/preview-crop", {**request, **invalid})[0], 400)
        self.assertEqual(self.score_request("/api/preview-crop", {**request, "revision": "stale"})[0], 409)
        self.assertEqual(before, {name: file_hash(root / name) for name in before})
        self.assertFalse((root / "approval.json").exists())

    @unittest.skipUnless(
        importlib.util.find_spec("playwright") and shutil.which("google-chrome"),
        "Playwright and Google Chrome are required",
    )
    def test_score_editor_browser_reviews_and_approves(self):
        from playwright.sync_api import expect, sync_playwright

        self.run_grading()
        with patch("handwriting_grader.score_editor.shared_embedding_cache_path",
                   return_value=self.root / "shared_embed_cache.json"):
            self.start_score_editor()
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=shutil.which("google-chrome"), headless=True)
            try:
                page = browser.new_page()
                page.on("dialog", lambda dialog: dialog.accept())
                page.goto(f"{self.score_server.origin}/#{self.score_server.token}")
                expect(page.locator("#section")).to_be_enabled()
                self.assertNotIn(self.score_server.token, page.url)
                for index, student in enumerate(("001", "002")):
                    page.locator("#section").select_option("id")
                    page.locator("#marksheet-tbody select").nth(index).select_option(student)
                    page.get_by_text(f"Script #{index + 1} identity saved and reviewed.").wait_for()
                page.get_by_role("button", name="Q1").click()
                page.locator("#inline-mark-0").fill("2")
                page.locator("#inline-mark-0").press("Enter")
                page.get_by_text("Script #1 saved and reviewed.").wait_for()
                page.locator("#inline-ans-0").fill("Corrected answer")
                page.locator("#inline-rev-0").click()
                page.get_by_text("Script #1 saved and reviewed.").wait_for()
                page.locator("#inline-rev-1").click()
                page.get_by_text("Script #2 saved and reviewed.").wait_for()
                page.locator("#review-menu > summary").click()
                page.locator("#approve").click()
                page.locator("#kb-confirm-ok").click()
                page.get_by_text("Approved 2 students and 2 marks.").wait_for()
                reviewed = read_approved_grading(self.config, self.root, self.exam)
                self.assertEqual(reviewed[2]["marks"][0]["answer"], "Corrected answer")
                self.assertEqual(reviewed[6][(0, "1")], 2)
            finally:
                browser.close()

    @unittest.skipUnless(
        importlib.util.find_spec("playwright") and shutil.which("google-chrome"),
        "Playwright and Google Chrome are required",
    )
    def test_score_editor_keyboard_navigation_and_group_mark(self):
        from playwright.sync_api import expect, sync_playwright

        self.run_grading()
        self.start_score_editor()
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=shutil.which("google-chrome"), headless=True)
            try:
                page = browser.new_page()
                page.goto(f"{self.score_server.origin}/#{self.score_server.token}")
                expect(page.locator("#section")).to_be_enabled()
                page.get_by_role("button", name="Q1").click()
                self.assertEqual(page.locator("#similarity-label").inner_text(), "Answer Similarity")
                page.evaluate("""() => {
                    state.has_clusters = true;
                    const select = document.getElementById("marksheet-cluster-mode");
                    select.querySelector('[value="embedding"]').disabled = false;
                    select.value = "embedding";
                    qClusterCache.set(0, {method: "embedding", model: "test", clusters: [
                        {id: 1, rep_text: "Example answer", scripts: [
                            {script_index: 0, similarity: 1}, {script_index: 1, similarity: 0.9}
                        ]}
                    ]});
                    renderMarksheetTable();
                }""")
                self.assertEqual(page.locator("#similarity-label").inner_text(), "Group Similarity")
                self.assertIn("Avg Group Similarity:", page.locator(".group-divider").first.inner_text())
                page.select_option("#marksheet-cluster-mode", "words")
                self.assertEqual(page.locator("#similarity-label").inner_text(), "Answer Similarity")
                self.assertIn("Avg Answer Similarity:", page.locator(".group-divider").first.inner_text())
                self.assertFalse(page.locator("#status").is_visible())
                page.evaluate("""() => {
                    document.getElementById("q-banner-title").textContent = "Long question ".repeat(100);
                }""")
                title = page.locator("#q-banner-title")
                self.assertTrue(page.locator("#q-banner-scheme").is_visible())
                self.assertGreater(title.bounding_box()["height"], 20)
                page.locator("#q-banner > summary").click()
                self.assertTrue(title.evaluate("(el) => el.scrollWidth > el.clientWidth"))
                self.assertFalse(page.locator("#q-banner-scheme").is_visible())
                page.locator("#q-banner > summary").click()
                self.assertTrue(page.locator("#q-banner-scheme").is_visible())
                page.locator("#q-banner > summary").click()
                self.assertFalse(page.locator("#review-menu").evaluate("(el) => el.open"))
                page.locator("#review-menu > summary").click()
                self.assertTrue(page.locator("#approve").is_visible())
                page.locator("#review-menu > summary").click()
                page.locator("#inline-mark-0").fill("2")
                page.locator("#inline-mark-0").press("Enter")
                page.get_by_text("Script #1 saved and reviewed.").wait_for()
                expect(page.locator("#inline-mark-1")).to_be_focused()
                page.locator("#inline-mark-1").fill("0")
                page.locator("#inline-mark-1").press("ArrowUp")
                page.get_by_text("Script #2 saved and reviewed.").wait_for()
                expect(page.locator("#inline-mark-0")).to_be_focused()
                page.locator("#inline-mark-0").fill("3")
                page.locator("#inline-mark-0").press("ArrowDown")
                page.get_by_text("Manual mark is outside the question's range").wait_for()
                expect(page.locator("#inline-mark-0")).to_be_focused()
                self.assertEqual(page.locator("#inline-mark-0").input_value(), "3")

                page.locator("#inline-mark-0").fill("2")
                page.locator("#inline-mark-0").press("Enter")
                page.get_by_text("Script #1 saved and reviewed.").wait_for()
                group_mark = page.get_by_label("Mark for Similar Group 1")
                group_mark.fill("1")
                page.get_by_role("button", name="Apply group mark").click()
                self.assertIn("2 reviewed answer(s) will become unreviewed", page.locator("#kb-confirm-text").inner_text())
                page.locator("#kb-confirm-ok").click()
                page.get_by_text("Saved 2 group marks. Review each affected answer.").wait_for()
                state = json.loads(self.score_request("/api/state")[1])
                self.assertEqual([state["marks"][i][0]["manual_mark"] for i in range(2)], [1, 1])
                self.assertTrue(all(not state["marks"][i][0]["reviewed"] for i in range(2)))

                page.get_by_label("Mark for Similar Group 1").fill("0")
                page.get_by_role("button", name="Apply group mark").click()
                page.locator("#kb-confirm-cancel").click()
                self.assertEqual(json.loads(self.score_request("/api/state")[1])["revision"], state["revision"])

                page.evaluate("""() => {
                    state.scripts.push({...state.scripts[0], script_index: 2});
                    state.marks[2] = [{...state.marks[0][0], answer: "Unrelated"}];
                    renderMarksheetTable();
                }""")
                rows = page.locator("#marksheet-tbody > tr")
                self.assertEqual(rows.count(), 5)
                self.assertIn("Similar Group 1", rows.nth(0).inner_text())
                self.assertIn("Ungrouped answers", rows.nth(3).inner_text())
                self.assertEqual(rows.nth(3).locator("input").count(), 0)

                page.evaluate("""() => {
                    const tbody = document.getElementById("marksheet-tbody");
                    for (let i = 0; i < 15; i++) {
                        const row = document.createElement("tr");
                        const cell = document.createElement("td");
                        cell.colSpan = 7;
                        cell.style.height = "150px";
                        row.append(cell);
                        tbody.append(row);
                    }
                }""")
                page.locator("#review-workspace").scroll_into_view_if_needed()
                before = page.locator("#review-pinned").bounding_box()
                page.locator("#review-workspace").evaluate("(el) => { el.scrollTop = 1000; }")
                self.assertGreater(page.locator("#review-workspace").evaluate("(el) => el.scrollTop"), 0)
                after = page.locator("#review-pinned").bounding_box()
                header = page.locator("#marksheet th").first.bounding_box()
                self.assertAlmostEqual(before["y"], after["y"], delta=1)
                self.assertAlmostEqual(after["y"] + after["height"], header["y"], delta=2)
                self.assertTrue(page.locator("#mark-question-reviewed").is_visible())
            finally:
                browser.close()

    @unittest.skipUnless(
        importlib.util.find_spec("playwright") and shutil.which("google-chrome"),
        "Playwright and Google Chrome are required",
    )
    def test_marksheet_table_escapes_html_and_navigates_review(self):
        from playwright.sync_api import expect, sync_playwright

        root = self.run_grading()
        self.fill_review(root / "review.xlsx", flagged_override=2)
        workbook = load_workbook(root / "review.xlsx")
        malicious_answer = '<img src=x onerror="window.injected=true">'
        workbook["Marks"]["D3"] = malicious_answer
        workbook.save(root / "review.xlsx")
        workbook.close()
        before = file_hash(root / "review.xlsx")
        with patch("handwriting_grader.score_editor.shared_embedding_cache_path",
                   return_value=self.root / "shared_embed_cache.json"):
            self.start_score_editor()
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=shutil.which("google-chrome"), headless=True)
            try:
                page = browser.new_page()
                page.goto(f"{self.score_server.origin}/#{self.score_server.token}")
                expect(page.locator("#section")).to_be_enabled()
                page.get_by_role("button", name="Q1").click()
                rows = page.locator("#marksheet-tbody > tr:has(textarea.inline-ans)")
                expect(rows).to_have_count(2)
                expect(rows.locator("td:first-child strong")).to_have_text(["#1", "#2"])
                expect(page.locator("#inline-ans-1")).to_have_value(malicious_answer)
                expect(page.locator("#marksheet-tbody img[src=x], #marksheet-tbody [onerror]")).to_have_count(0)
                selected_row = rows.filter(has=page.locator("#inline-ans-1"))
                selected_row.locator("td strong", has_text="#2").click()
                expect(page.locator("#script")).to_have_value("1")
                expect(page.locator("#section")).to_have_value("0")
                expect(selected_row).to_have_class(re.compile(r"\brow-selected\b"))
                expect(page.locator("#inline-mark-1")).to_be_focused()
                self.assertIsNone(page.evaluate("window.injected"))
            finally:
                browser.close()
        self.assertEqual(file_hash(root / "review.xlsx"), before)
        self.assertFalse((root / "approval.json").exists())

    @unittest.skipUnless(
        importlib.util.find_spec("playwright") and shutil.which("google-chrome"),
        "Playwright and Google Chrome are required",
    )
    def test_browser_crop_adjustment_is_only_a_visual_preview(self):
        from playwright.sync_api import expect, sync_playwright

        root = self.run_grading()
        before = {name: file_hash(root / name) for name in ("review.xlsx", "results.json", "manifest.json")}
        with patch("handwriting_grader.score_editor.shared_embedding_cache_path",
                   return_value=self.root / "shared_embed_cache.json"):
            self.start_score_editor()
        original_state = json.loads(self.score_request("/api/state")[1])
        mutations = []
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=shutil.which("google-chrome"), headless=True)
            try:
                page = browser.new_page()
                page.on("request", lambda request: mutations.append(request.url)
                        if request.method not in ("GET", "HEAD") else None)
                page.goto(f"{self.score_server.origin}/#{self.score_server.token}")
                expect(page.locator("#section")).to_be_enabled()
                page.get_by_role("button", name="Q1").click()
                crop = page.locator("#marksheet-tbody img.answer-crop-img").first
                expect(crop).to_have_attribute("src", re.compile(r"^blob:"))
                expect(crop).to_have_js_property("complete", True)
                original_width = crop.evaluate("(img) => img.naturalWidth")
                self.assertGreater(original_width, 0)
                original_src = crop.get_attribute("src")
                with page.expect_response(lambda response: "/api/image/0/0?pad=20" in response.url) as preview:
                    page.locator("#box-pad").press("ArrowRight")
                self.assertEqual(preview.value.status, 200)
                expect(page.locator("#currentBoxPad")).to_have_text("+20px")
                expect(crop).not_to_have_attribute("src", original_src)
                expect(crop).to_have_js_property("complete", True)
                self.assertGreater(crop.evaluate("(img) => img.naturalWidth"), original_width)
                crop.click()
                page.locator("#image-modal[open]").wait_for()
                image = page.locator("#modal-img")
                expect(image).to_have_attribute("src", re.compile(r"^blob:"))
                expect(image).to_have_js_property("complete", True)
                self.assertGreater(image.evaluate("(img) => img.naturalWidth"), 0)
                page.locator("#zoom-100").click()
                expect(page.locator("#zoom-label")).to_have_text("100%")
                page.locator("#zoom-fit").click()
                expect(page.locator("#zoom-label")).to_have_text("Fit")
                page.locator("#modal-close").click()
                expect(page.locator("#image-modal")).not_to_be_visible()
                self.assertEqual(mutations, [])
            finally:
                browser.close()
        self.assertEqual(before, {name: file_hash(root / name) for name in before})
        self.assertEqual(json.loads(self.score_request("/api/state")[1]), original_state)
        self.assertFalse((root / "approval.json").exists())

    def test_preview_requires_consent_and_real_prerequisites(self):
        models = yaml.safe_load(self.models.read_text())
        models["caching"] = {"enabled": True, "scope": "shared", "agents": {"annotation": True}}
        self.models.write_text(yaml.safe_dump(models))
        arguments = [
            "grade", "--exam", str(self.exam), "--model-config", str(self.models),
            "--endpoint", "https://bedrock-runtime.us-east-1.amazonaws.com", "--api-version", "v1",
        ]
        output = io.StringIO()
        with patch("handwriting_grader.grading.grade_exam") as run, redirect_stdout(output):
            self.assertEqual(main(arguments), 1)
            run.assert_not_called()
        self.assertIn("Cache: disabled; directory=none", output.getvalue())
        self.assertIn("Up to 10 requests", output.getvalue())
        self.assertFalse((self.root / "output" / "grading").exists())
        output = io.StringIO()
        with patch("handwriting_grader.grading.grade_exam") as run, redirect_stdout(output):
            self.assertEqual(main(arguments + ["--mode", "item"]), 1)
            run.assert_not_called()
        self.assertIn("Up to 11 requests", output.getvalue())

    def test_review_diagnostics_reports_multiple_issues_without_approval(self):
        root = self.run_grading()
        self.fill_review(root / "review.xlsx")
        workbook = load_workbook(root / "review.xlsx")
        workbook["Scripts"]["D3"] = "001"
        workbook["Marks"]["K2"] = None
        workbook["Marks"]["L3"] = None
        workbook.save(root / "review.xlsx")
        workbook.close()
        before = {name: file_hash(root / name) for name in ("review.xlsx", "results.json", "manifest.json")}
        output = io.StringIO()
        with redirect_stdout(output):
            result = main(["check-grading-review", "--exam", str(self.exam)])
        self.assertEqual(result, 1)
        self.assertIn("duplicate roster ID", output.getvalue())
        self.assertIn("1 present roster ID(s) not assigned", output.getvalue())
        self.assertIn("manual mark required", output.getvalue())
        self.assertIn("mark not reviewed", output.getvalue())
        self.assertEqual(before, {name: file_hash(root / name) for name in before})
        self.assertFalse((root / "approval.json").exists())
        self.fill_review(root / "review.xlsx")
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(main(["check-grading-review", "--exam", str(self.exam)]), 0)
        self.assertIn("explicit approval", output.getvalue())
        self.assertFalse((root / "approval.json").exists())

    def test_review_diagnostics_fails_closed_for_invalid_review_and_stale_inputs(self):
        root = self.run_grading()
        self.fill_review(root / "review.xlsx")
        workbook = load_workbook(root / "review.xlsx")
        workbook["Scripts"]["D2"] = "=1+1"
        workbook.save(root / "review.xlsx")
        workbook.close()
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(main(["check-grading-review", "--exam", str(self.exam)]), 1)
        self.assertIn("cannot contain formulas", output.getvalue())
        self.assertFalse((root / "approval.json").exists())
        self.models.write_text(self.models.read_text() + "\n# changed\n")
        with redirect_stdout(io.StringIO()):
            self.assertEqual(main(["check-grading-review", "--exam", str(self.exam)]), 1)

    def test_review_diagnostics_finds_missing_rows_and_out_of_range_marks(self):
        root = self.run_grading()
        self.fill_review(root / "review.xlsx")
        workbook = load_workbook(root / "review.xlsx")
        workbook["Scripts"]["D3"] = "unknown"
        workbook["Marks"]["K2"] = 3
        workbook["Marks"].delete_rows(3)
        workbook.save(root / "review.xlsx")
        workbook.close()
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(main(["check-grading-review", "--exam", str(self.exam)]), 1)
        self.assertIn("missing or unknown roster ID", output.getvalue())
        self.assertIn("mark missing or outside allowed range", output.getvalue())
        self.assertIn("missing mark row", output.getvalue())

    def test_grading_review_approval_and_input_invalidation(self):
        root = self.run_grading()
        results = json.loads((root / "results.json").read_text())
        self.assertTrue(results["completed"])
        self.assertEqual(len(results["scripts"]), 2)
        self.assertTrue(all(script["name_ocr"] == "Example name" for script in results["scripts"]))
        self.assertEqual(json.loads((root / "manifest.json").read_text())["metadata_fields"], ["ID", "CLASS", "NAME"])
        self.assertEqual(len(results["marks"]), 2)
        self.assertTrue(all(mark["similarity_score"] == 0.5 for mark in results["marks"]))
        workbook = load_workbook(root / "review.xlsx")
        try:
            self.assertEqual(workbook["Scripts"]["F2"].value, "Example name")
            self.assertEqual(workbook["Marks"]["M2"].value, 0.5)
        finally:
            workbook.close()
        self.assertTrue(next(m for m in results["marks"] if m["script_index"] == 0)["moderator_flag"])
        with self.assertRaisesRegex(ValueError, "explicit human review"):
            validate_review(self.config, self.root, self.exam)
        self.fill_review(root / "review.xlsx", flagged_override=None)
        with self.assertRaisesRegex(ValueError, "manual mark"):
            validate_review(self.config, self.root, self.exam)
        self.fill_review(root / "review.xlsx", flagged_override=3)
        with self.assertRaisesRegex(ValueError, "outside"):
            validate_review(self.config, self.root, self.exam)
        self.fill_review(root / "review.xlsx")
        self.assertEqual(approve_grading(self.config, self.root, self.exam), (2, 2))
        validated = read_approved_grading(self.config, self.root, self.exam)
        self.assertEqual(validated[6][(0, "1")], 1)
        self.models.write_text("changed")
        with self.assertRaisesRegex(ValueError, "inputs or approvals changed"):
            read_approved_grading(self.config, self.root, self.exam)

    def test_approved_grading_remains_valid_after_default_cleanup(self):
        from handwriting_grader.cleanup import archive_and_clean

        root = self.run_grading()
        self.fill_review(root / "review.xlsx")
        approve_grading(self.config, self.root, self.exam)
        archive_and_clean(self.config, self.root)
        self.assertTrue((root / "images").is_dir())
        self.assertTrue((root.parent / "regions" / "images").is_dir())
        self.assertEqual(read_approved_grading(self.config, self.root, self.exam)[6][(0, "1")], 1)

    def test_corrected_answers_require_manual_marks_and_flow_into_reports_and_analysis(self):
        root = self.run_grading()
        self.fill_review(root / "review.xlsx")
        workbook = load_workbook(root / "review.xlsx")
        marks = workbook["Marks"]
        marks["D3"] = "Corrected answer"
        marks["G3"] = "Teacher reasoning"
        workbook.save(root / "review.xlsx")
        workbook.close()
        with self.assertRaisesRegex(ValueError, "corrected answer requires a manual mark"):
            approve_grading(self.config, self.root, self.exam)
        workbook = load_workbook(root / "review.xlsx")
        workbook["Marks"]["K3"] = 2
        workbook.save(root / "review.xlsx")
        workbook.close()
        approve_grading(self.config, self.root, self.exam)
        self.assertEqual(main(["report", "--exam", str(self.exam)]), 0)
        workbook = load_workbook(root.parent / "reports" / "details_score_report.xlsx", read_only=True)
        try:
            self.assertEqual(workbook["Answers"]["D3"].value, "Corrected answer")
            self.assertEqual(workbook["Reasoning"]["D3"].value, "Teacher reasoning")
            self.assertEqual(workbook["AnswersRaw"]["C3"].value, "Example answer")
            self.assertEqual(workbook["ReasoningRaw"]["C3"].value, "Example")
            self.assertEqual(workbook["ReasoningRaw"]["F3"].value, 0.5)
            self.assertEqual(workbook["Marks"]["D3"].value, 2)
        finally:
            workbook.close()
        raw = json.loads((root / "results.json").read_text())
        self.assertEqual(raw["marks"][1]["answer"], "Example answer")
        self.assertEqual(raw["marks"][1]["reasoning"], "Example")

        model = self.root / "analysis-models.yaml"
        model.write_text(yaml.safe_dump({"amazon_bedrock": {"region": "us-east-1"}, "models": {"analytics": "moonshotai.kimi-k2.5"}}))

        class FakeAnalyst:
            calls = []

            def __init__(self, *args):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *args):
                pass

            def analyze(self, task, data):
                self.calls.append((task, data))
                return "Feedback"

        create_analysis(self.config, self.root, self.exam, model, "https://bedrock-runtime.us-east-1.amazonaws.com", "v1",
                        provider_factory=FakeAnalyst)
        details = FakeAnalyst.calls[1][1]["questions"][0]
        self.assertEqual(details["answer"], "Corrected answer")
        self.assertEqual(details["reviewed_reasoning"], "Teacher reasoning")
        self.assertEqual(details["reviewed_mark"], 2)

    def test_cleared_answer_requires_manual_mark(self):
        root = self.run_grading()
        self.fill_review(root / "review.xlsx")
        workbook = load_workbook(root / "review.xlsx")
        workbook["Marks"]["D3"] = None
        workbook.save(root / "review.xlsx")
        workbook.close()
        with self.assertRaisesRegex(ValueError, "corrected answer requires a manual mark"):
            validate_review(self.config, self.root, self.exam)
        workbook = load_workbook(root / "review.xlsx")
        workbook["Marks"]["K3"] = 0
        workbook.save(root / "review.xlsx")
        workbook.close()
        result = validate_review(self.config, self.root, self.exam)
        self.assertEqual(result[2]["marks"][1]["answer"], "")

    def test_excel_review_rejects_text_that_would_be_truncated(self):
        workbook = Workbook()
        try:
            with self.assertRaisesRegex(ValueError, "32,767-character"):
                safe_append(workbook.active, ["a" * 32768])
        finally:
            workbook.close()

    def test_failed_grading_is_not_accepted_as_zero(self):
        class FailingGrader(FakeGrader):
            def grade(self, question, answer):
                raise RuntimeError("Model unavailable")
        root = self.run_grading(FailingGrader)
        rows = json.loads((root / "results.json").read_text())["marks"]
        self.assertTrue(all(row["grading_failed"] and row["raw_mark"] is None for row in rows))
        self.fill_review(root / "review.xlsx")
        with self.assertRaisesRegex(ValueError, "manual mark"):
            validate_review(self.config, self.root, self.exam)

    def test_batch_recovery_bisects_and_preserves_review(self):
        from types import SimpleNamespace
        from handwriting_grader.bedrock_ai import BedrockIncompleteResponse
        from handwriting_grader.batch_recovery import inspect_batch_recovery, recover_question_batches
        from handwriting_grader.grading import QuestionBatchGradeResponse, StudentBatchGradeItem
        from handwriting_grader.score_editor import load_state, save_review

        root = self.run_grading()
        results = json.loads((root / "results.json").read_text())
        for row in results["marks"]:
            row.update(answer="", reasoning="", raw_mark=None, moderated_mark=None,
                       moderator_flag=True, grading_failed=True)
        atomic_json(root / "results.json", results)
        book = load_workbook(root / "review.xlsx")
        for row in list(book["Marks"].iter_rows())[1:]:
            row[3].value = ""
            row[6].value = ""
        book.save(root / "review.xlsx")
        book.close()
        info = inspect_batch_recovery(self.config, self.root, self.exam, "Q1")
        self.assertEqual(info["max_requests"], 3)
        calls = []

        class FilterOne(FakeGrader):
            def grade_question_batch(self, question, items):
                indices = [item["script_index"] for item in items]
                calls.append(indices)
                if 0 in indices:
                    raise BedrockIncompleteResponse("content_filtered", "content_filtered", "request-id")
                return QuestionBatchGradeResponse(grades=[
                    StudentBatchGradeItem(script_index=indices[0], answer="Recovered answer", mark=1,
                                          similarity_score=0.5, reasoning="Recovered reason")
                ])

        outcome = recover_question_batches(self.config, self.root, self.exam, "Q1", info["revision"], 3,
                                            provider_factory=FilterOne)
        self.assertEqual(calls, [[0, 1], [0], [1]])
        self.assertEqual((outcome["recovered"], outcome["blocked"], outcome["pending"]), (1, 1, 0))
        server = SimpleNamespace(config=self.config, config_dir=self.root, config_path=self.exam, run_id=None)
        _, revision, _, _, _, marks = load_state(server)
        self.assertTrue(marks[(0, "1")]["grading_failed"])
        self.assertEqual(marks[(1, "1")]["answer"], "Recovered answer")
        self.assertFalse(marks[(1, "1")]["reviewed"])
        save_review(server, {"revision": revision, "kind": "mark", "script_index": 1,
                             "question_index": 0, "answer": "", "reasoning": "",
                             "manual_mark": "", "reviewed": False})
        _, _, _, _, _, marks = load_state(server)
        self.assertEqual(marks[(1, "1")]["answer"], "")

    def test_invalid_embedding_configuration_fails_closed_and_offline_grouping_remains_available(self):
        root = self.run_grading()
        embedding_config = self.root / "embedding.yaml"
        embedding_config.write_text(yaml.safe_dump({
            "amazon_bedrock": {"region": "us-east-1", "endpoint": "https://bedrock-runtime.us-east-1.amazonaws.com", "api_version": "v1"},
            "models": {"embedding": "unsupported"},
        }))
        output = io.StringIO()
        args = ["cluster-answers", "--exam", str(self.exam), "--model-config", str(embedding_config)]
        with patch("handwriting_grader.bedrock_ai.BedrockClient") as constructor, \
                redirect_stdout(output):
            self.assertEqual(main(args + ["--preview-embedding"]), 1)
            self.assertEqual(main(["cluster-answers", "--exam", str(self.exam)]), 0)
            self.assertEqual(main(args + ["--confirm-cost", "--revision", "stale"]), 1)
            self.assertEqual(main(["review-grading", "--exam", str(self.exam),
                                   "--model-config", str(embedding_config), "--confirm-cost"]), 1)
            with self.assertRaises(ValueError):
                ScoreServer(self.config, self.root, 0, self.exam, allow_ai=True,
                            embedding_model_config=embedding_config)
            constructor.assert_not_called()
        self.assertIn("Word-overlap grouping", output.getvalue())
        self.assertFalse((root / "clusters.json").exists())
        self.assertFalse((root / ".embedding_cache.json").exists())

    def test_embedding_cli_preview_binds_private_config_and_preserves_grading(self):
        from handwriting_grader.bedrock_ai import AIResponse, Usage
        from handwriting_grader.bedrock_embeddings import BedrockEmbeddingClient, EMBEDDING_MODEL, Embedding
        from bedrock_test_support import manual_test_prices

        root = self.run_grading()
        original_results = file_hash(root / "results.json")
        model = self.root / "embedding.config.yaml"
        model.write_text(yaml.safe_dump(manual_test_prices({
            "amazon_bedrock": {"region": "us-east-1"}, "models": {"embedding": EMBEDDING_MODEL},
            "embedding_options": {"dimensions": 256, "max_requests": 10},
        })))
        args = ["cluster-answers", "--exam", str(self.exam), "--model-config", str(model)]

        def preview():
            output = io.StringIO()
            with redirect_stdout(output):
                self.assertEqual(main(args + ["--preview-embedding"]), 0)
            return output.getvalue().split("Review and grading revision: ", 1)[1].splitlines()[0]

        response = AIResponse(embeddings=[Embedding([1.0] + [0.0] * 255)],
                              usage_metadata=Usage(3, 0, 3))
        with patch("boto3.Session") as session, \
                patch.object(BedrockEmbeddingClient, "embed_content", return_value=response) as embed:
            stale = preview()
            embed.assert_not_called()
            self.assertFalse((root / "clustering-cost").exists())
            model.write_text(model.read_text() + "\n# new reviewed context\n")
            self.assertEqual(main(args + ["--confirm-cost", "--revision", stale]), 1)
            embed.assert_not_called()
            revision = preview()
            self.assertEqual(main(args + ["--confirm-cost", "--revision", revision]), 0)
            self.assertEqual(embed.call_count, 1)
            self.assertEqual(main(args + ["--confirm-cost", "--revision", revision]), 1)
            self.assertEqual(embed.call_count, 1)
            session.assert_not_called()
        self.assertEqual(file_hash(root / "results.json"), original_results)
        saved = json.loads((root / "clusters.json").read_text())
        self.assertEqual(saved["Q1"]["method"], "embedding")
        self.assertEqual(saved["Q1"]["model"], EMBEDDING_MODEL)
        self.assertFalse((root / "approval.json").exists())
        self.assertTrue((root / "clustering-cost" / "telemetry" / "bedrock_usage.jsonl").is_file())
        self.assertGreater(json.loads((root / "clustering-cost" / "cost_summary.json").read_text())["total_cost_usd"], 0)
        costs = io.StringIO()
        with redirect_stdout(costs):
            self.assertEqual(main(["cost-report", "--exam", str(self.exam)]), 0)
        self.assertIn("embedding", costs.getvalue())
        self.assertNotIn("AZURE", costs.getvalue())

    def test_embedding_cli_failures_are_unpriced_audited_and_do_not_leak_answers(self):
        from contextlib import redirect_stderr
        from handwriting_grader.bedrock_embeddings import BedrockEmbeddingClient, EMBEDDING_MODEL
        from bedrock_test_support import manual_test_prices

        root = self.run_grading()
        model = self.root / "embedding.config.yaml"
        model.write_text(yaml.safe_dump(manual_test_prices({
            "amazon_bedrock": {"region": "us-east-1"}, "models": {"embedding": EMBEDDING_MODEL},
        })))
        args = ["cluster-answers", "--exam", str(self.exam), "--model-config", str(model)]
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(main(args + ["--preview-embedding"]), 0)
        revision = output.getvalue().split("Review and grading revision: ", 1)[1].splitlines()[0]
        errors = io.StringIO()
        with patch.object(BedrockEmbeddingClient, "embed_content", side_effect=RuntimeError("private-answer")), \
                patch("boto3.Session") as session, redirect_stderr(errors):
            self.assertEqual(main(args + ["--confirm-cost", "--revision", revision]), 1)
            session.assert_not_called()
        self.assertNotIn("private-answer", errors.getvalue())
        self.assertFalse((root / "clusters.json").exists())
        summary = json.loads((root / "clustering-cost" / "cost_summary.json").read_text())
        self.assertIsNone(summary["total_cost_usd"])
        self.assertGreater(summary["unpriced_calls"], 0)

    def test_infographic_cli_requires_consent_and_binds_the_inspected_revision(self):
        from handwriting_grader.discovery import IMAGE_MODEL

        model = self.root / "image.config.yaml"
        target = self.root / "reports"
        info = {"model": IMAGE_MODEL, "endpoint": "https://bedrock-runtime.us-west-2.amazonaws.com",
                "request_count": 2, "config_path": model, "report_path": target,
                "revision_token": "inspected-source-and-model-configuration"}
        args = ["advanced-report", "--exam", str(self.exam), "--infographics",
                "--image-model-config", str(model)]
        with patch("handwriting_grader.advanced.inspect_image_report", return_value=info), \
                patch("handwriting_grader.advanced.create_advanced_report", return_value=target) as create, \
                patch("boto3.Session") as session, redirect_stdout(io.StringIO()):
            self.assertEqual(main(args), 1)
            create.assert_not_called()
            self.assertEqual(main(args + ["--confirm-cost"]), 0)
            self.assertEqual(create.call_args.kwargs["image_revision"], info["revision_token"])
            session.assert_not_called()
        self.assertFalse(target.exists())

    def test_batch_recovery_does_not_overwrite_concurrent_review(self):
        from handwriting_grader.batch_recovery import inspect_batch_recovery, recover_question_batches
        from handwriting_grader.grading import QuestionBatchGradeResponse, StudentBatchGradeItem

        root = self.run_grading()
        results = json.loads((root / "results.json").read_text())
        for row in results["marks"]:
            row.update(answer="", reasoning="", raw_mark=None, moderated_mark=None,
                       moderator_flag=True, grading_failed=True)
        atomic_json(root / "results.json", results)
        book = load_workbook(root / "review.xlsx")
        for row in list(book["Marks"].iter_rows())[1:]:
            row[3].value = ""
            row[6].value = ""
        book.save(root / "review.xlsx")
        book.close()
        before = (root / "results.json").read_bytes()
        info = inspect_batch_recovery(self.config, self.root, self.exam, "Q1")

        class ConcurrentEdit(FakeGrader):
            def grade_question_batch(self, question, items):
                book = load_workbook(root / "review.xlsx")
                book["Marks"]["K2"] = 0
                book.save(root / "review.xlsx")
                book.close()
                return QuestionBatchGradeResponse(grades=[
                    StudentBatchGradeItem(script_index=item["script_index"], answer="Recovered",
                                          mark=1, similarity_score=0.5, reasoning="Reason")
                    for item in items
                ])

        with self.assertRaisesRegex(ValueError, "Review or grading changed"):
            recover_question_batches(self.config, self.root, self.exam, "Q1", info["revision"], 3,
                                     provider_factory=ConcurrentEdit)
        self.assertEqual((root / "results.json").read_bytes(), before)
        book = load_workbook(root / "review.xlsx")
        self.assertEqual(book["Marks"]["K2"].value, 0)
        book.close()

    def test_batch_recovery_finds_multiple_filtered_answers_and_obeys_limit(self):
        from handwriting_grader.bedrock_ai import BedrockIncompleteResponse
        from handwriting_grader.batch_recovery import inspect_batch_recovery, recover_question_batches

        root = self.run_grading()
        results = json.loads((root / "results.json").read_text())
        for row in results["marks"]:
            row.update(answer="", reasoning="", raw_mark=None, moderated_mark=None,
                       moderator_flag=True, grading_failed=True)
        atomic_json(root / "results.json", results)
        book = load_workbook(root / "review.xlsx")
        for row in list(book["Marks"].iter_rows())[1:]:
            row[3].value = ""
            row[6].value = ""
        book.save(root / "review.xlsx")
        book.close()

        class FilterAll(FakeGrader):
            def grade_question_batch(self, question, items):
                raise BedrockIncompleteResponse("content_filtered", "content_filtered", "request-id")

        info = inspect_batch_recovery(self.config, self.root, self.exam, "Q1")
        limited = recover_question_batches(self.config, self.root, self.exam, "Q1", info["revision"], 2,
                                           provider_factory=FilterAll)
        self.assertEqual((limited["requests"], limited["blocked"], limited["pending"]), (2, 1, 1))
        info = inspect_batch_recovery(self.config, self.root, self.exam, "Q1")
        full = recover_question_batches(self.config, self.root, self.exam, "Q1", info["revision"], 3,
                                        provider_factory=FilterAll)
        self.assertEqual((full["requests"], full["blocked"], full["pending"]), (3, 2, 0))

    def test_batch_recovery_keeps_successes_when_later_request_errors(self):
        from handwriting_grader.bedrock_ai import BedrockIncompleteResponse
        from handwriting_grader.batch_recovery import inspect_batch_recovery, recover_question_batches
        from handwriting_grader.grading import QuestionBatchGradeResponse, StudentBatchGradeItem

        root = self.run_grading()
        results = json.loads((root / "results.json").read_text())
        for row in results["marks"]:
            row.update(answer="", reasoning="", raw_mark=None, moderated_mark=None,
                       moderator_flag=True, grading_failed=True)
        atomic_json(root / "results.json", results)
        book = load_workbook(root / "review.xlsx")
        for row in list(book["Marks"].iter_rows())[1:]:
            row[3].value = ""
            row[6].value = ""
        book.save(root / "review.xlsx")
        book.close()
        calls = []

        class FailAfterSuccess(FakeGrader):
            def grade_question_batch(self, question, items):
                indices = [item["script_index"] for item in items]
                calls.append(indices)
                if len(indices) > 1:
                    raise BedrockIncompleteResponse("guardrail_intervened", "guardrail_intervened", "request-id")
                if indices == [1]:
                    raise ValueError("invalid response")
                return QuestionBatchGradeResponse(grades=[
                    StudentBatchGradeItem(script_index=0, answer="Recovered", mark=1,
                                          similarity_score=0.5, reasoning="Reason")
                ])

        info = inspect_batch_recovery(self.config, self.root, self.exam, "Q1")
        with self.assertRaisesRegex(ValueError, "changed after preview"):
            recover_question_batches(self.config, self.root, self.exam, "Q1", "stale", 3,
                                     provider_factory=FailAfterSuccess)
        self.assertEqual(calls, [])
        outcome = recover_question_batches(self.config, self.root, self.exam, "Q1", info["revision"], 3,
                                            provider_factory=FailAfterSuccess)
        self.assertEqual(calls, [[0, 1], [0], [1]])
        self.assertEqual((outcome["recovered"], outcome["pending"]), (1, 1))
        self.assertIn("invalid response", outcome["error"])
        rows = json.loads((root / "results.json").read_text())["marks"]
        self.assertEqual(rows[0]["answer"], "Recovered")
        self.assertTrue(rows[1]["grading_failed"])

    def test_interrupted_grading_resumes_without_repeating_checkpointed_marks(self):
        class InterruptedGrader(FakeGrader):
            calls = 0

            def grade(self, question, answer):
                type(self).calls += 1
                if self.calls == 2:
                    raise KeyboardInterrupt()
                return super().grade(question, answer)

        with self.assertRaises(KeyboardInterrupt):
            self.run_grading(InterruptedGrader)
        root = self.root / "output" / "grading"
        partial = json.loads((root / "results.json").read_text())
        self.assertEqual(len(partial["scripts"]), 2)
        self.assertEqual(len(partial["marks"]), 1)
        self.assertFalse((root / "processing.lock").exists())
        preview = io.StringIO()
        with patch("handwriting_grader.grading.resume_grading") as resume, redirect_stdout(preview):
            self.assertEqual(main(["resume-grading", "--exam", str(self.exam),
                                   "--continue-on-image-policy-block"]), 1)
            resume.assert_not_called()
        self.assertIn("0 metadata request(s) and 1 question request(s)", preview.getvalue())
        self.assertIn("flagged for manual review", preview.getvalue())
        preview = io.StringIO()
        with patch("handwriting_grader.grading.resume_grading") as resume, redirect_stdout(preview):
            self.assertEqual(main(["resume-grading", "--exam", str(self.exam), "--mode", "item"]), 1)
            resume.assert_not_called()
        self.assertIn("0 metadata request(s) and up to 3 item-mode", preview.getvalue())

        def fail_after_recording_usage(*args, **kwargs):
            self.assertTrue(kwargs["continue_on_image_policy_block"])
            from handwriting_grader.bedrock_ai import Usage
            from handwriting_grader.telemetry import get_active_tracker
            tracker = get_active_tracker()
            self.assertIsNotNone(tracker)
            tracker.record_call("ocr", "resume test", "test-model", Usage(10, 5, 15), 0.1)
            raise RuntimeError("simulated failure")

        with patch("handwriting_grader.grading.resume_grading", side_effect=fail_after_recording_usage):
            self.assertEqual(main(["resume-grading", "--exam", str(self.exam), "--confirm-cost",
                                   "--continue-on-image-policy-block"]), 1)
        usage = root / "telemetry" / "bedrock_usage.jsonl"
        self.assertEqual(len(usage.read_text(encoding="utf-8").splitlines()), 1)
        self.assertEqual(json.loads((root / "cost_summary.json").read_text())["total_calls"], 1)

        class ResumingGrader(FakeGrader):
            calls = 0

            def grade(self, question, answer):
                type(self).calls += 1
                return super().grade(question, answer)

        resume_grading(self.config, self.root, self.exam, self.summary, provider_factory=ResumingGrader)
        self.assertEqual(ResumingGrader.calls, 1)
        self.assertTrue(json.loads((root / "results.json").read_text())["completed"])
        self.assertTrue((root / "review.xlsx").is_file())
        with self.assertRaisesRegex(ValueError, "already exists"):
            resume_grading(self.config, self.root, self.exam, self.summary, provider_factory=ResumingGrader)

    def test_interrupted_grading_refuses_changed_inputs_and_stale_lock(self):
        class InterruptedGrader(FakeGrader):
            def grade(self, question, answer):
                raise KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt):
            self.run_grading(InterruptedGrader)
        root = self.root / "output" / "grading"
        (root / "processing.lock").write_text("stale")
        with self.assertRaisesRegex(ValueError, "lock"):
            resume_grading(self.config, self.root, self.exam, self.summary, provider_factory=FakeGrader)
        (root / "processing.lock").unlink()
        self.models.write_text("changed")
        with self.assertRaisesRegex(ValueError, "inputs or approvals changed"):
            resume_grading(self.config, self.root, self.exam, self.summary, provider_factory=FakeGrader)

    def test_legacy_checkpoint_resume_does_not_add_name_ocr_calls(self):
        class InterruptedGrader(FakeGrader):
            def grade(self, question, answer):
                raise KeyboardInterrupt()

        with self.assertRaises(KeyboardInterrupt):
            self.run_grading(InterruptedGrader)
        root = self.root / "output" / "grading"
        manifest = json.loads((root / "manifest.json").read_text())
        del manifest["metadata_fields"]
        atomic_json(root / "manifest.json", manifest)
        results = json.loads((root / "results.json").read_text())
        for script in results["scripts"]:
            script.pop("name_ocr", None)
        atomic_json(root / "results.json", results)

        class ResumingGrader(FakeGrader):
            fields = []

            def ocr(self, image, field):
                type(self).fields.append(field)
                return super().ocr(image, field)

        resume_grading(self.config, self.root, self.exam, self.summary, provider_factory=ResumingGrader)
        self.assertNotIn("NAME", ResumingGrader.fields)
        with patch("handwriting_grader.score_editor.shared_embedding_cache_path",
                   return_value=self.root / "shared_embed_cache.json"):
            self.start_score_editor()
        state = json.loads(self.score_request("/api/state")[1])
        self.assertTrue(all(script["name_ocr"] is None for script in state["scripts"]))

    def test_rubric_and_regions_must_match(self):
        region_dir = self.root / "output" / "regions"
        draft = json.loads((region_dir / "draft.json").read_text())
        draft["annotations"]["0"][-1]["label"] = "2"
        atomic_json(region_dir / "draft.json", draft)
        atomic_json(region_dir / "annotations.json", draft["annotations"])
        approval = json.loads((region_dir / "approval.json").read_text())
        approval["annotations_sha256"] = file_hash(region_dir / "annotations.json")
        atomic_json(region_dir / "approval.json", approval)
        with self.assertRaisesRegex(ValueError, "do not match"):
            approved_inputs(self.config, self.root, self.exam)

    def test_reports_require_approval_and_use_reviewed_marks(self):
        from handwriting_grader.moodle import export_moodle

        root = self.run_grading()
        self.fill_review(root / "review.xlsx", flagged_override=2)
        arguments = ["report", "--exam", str(self.exam)]
        self.assertEqual(main(arguments), 1)
        self.assertFalse((root.parent / "reports").exists())
        approve_grading(self.config, self.root, self.exam)
        image_hash = file_hash(root / "images" / "0.jpg")
        self.assertEqual(main(arguments), 0)
        reports = root.parent / "reports"
        book = load_workbook(reports / "score_report.xlsx", read_only=True)
        try:
            rows = list(book["Marks"].values)
            self.assertEqual(rows[1], ("001", "One", "A", 2, "pdfs/001_One_script-00001.pdf"))
            self.assertEqual(rows[2][3], 1)
        finally:
            book.close()
        book = load_workbook(reports / "details_score_report.xlsx", read_only=True)
        try:
            self.assertEqual(book.sheetnames, ["Marks", "Answers", "Reasoning", "AnswersRaw", "ReasoningRaw"])
            self.assertEqual(book["Marks"]["D2"].value, 2)
            self.assertEqual(book["Marks"]["F2"].value, "pdfs/001_One_script-00001.pdf")
            self.assertEqual(book["Answers"]["D2"].value, "Example answer")
        finally:
            book.close()
        self.assertEqual(len(PdfReader(reports / "pdfs" / "001_One_script-00001.pdf").pages), 2)
        self.assertEqual(len(PdfReader(reports / "all.pdf").pages), 4)
        self.assertEqual(file_hash(root / "images" / "0.jpg"), image_hash)
        manifest = json.loads((reports / "manifest.json").read_text())
        self.assertTrue(manifest["completed"])
        self.assertEqual(manifest["version"], 2)
        self.assertIn("pdfs/001_One_script-00001.pdf", manifest["script_pdf_sha256"])
        export_moodle(self.config, self.root, self.exam)
        self.assertEqual(
            (root.parent / "moodle" / "student_pdfs" / "001_One.pdf").read_bytes(),
            (reports / "pdfs" / "001_One_script-00001.pdf").read_bytes(),
        )
        self.assertEqual(main(arguments), 1)

    def test_moodle_uses_approved_rubric_and_never_overwrites_export(self):
        from handwriting_grader.moodle import export_moodle, _render_feedback_cover_pdf

        root = self.run_grading()
        self.fill_review(root / "review.xlsx")
        approve_grading(self.config, self.root, self.exam)
        self.assertEqual(main(["report", "--exam", str(self.exam)]), 0)
        analysis = root.parent / "ai-analysis"
        analysis.mkdir()
        (analysis / "approval.json").write_text("{}")
        with patch("handwriting_grader.advanced.read_approved_analysis",
                   return_value=(None, None, {0: "Reviewed feedback"}, None, None, None)), \
             patch("handwriting_grader.moodle._render_feedback_cover_pdf",
                   wraps=_render_feedback_cover_pdf) as cover:
            output = export_moodle(self.config, self.root, self.exam)
        self.assertEqual(cover.call_args.args[5], 2)
        existing = (output / "student_pdfs" / "001_One.pdf").read_bytes()
        with patch("handwriting_grader.advanced.read_approved_analysis",
                   return_value=(None, None, {0: "Reviewed feedback"}, None, None, None)):
            with self.assertRaisesRegex(ValueError, "already exists"):
                export_moodle(self.config, self.root, self.exam)
        self.assertEqual((output / "student_pdfs" / "001_One.pdf").read_bytes(), existing)

    def test_moodle_rejects_stale_feedback_and_supports_child_selection(self):
        from handwriting_grader.moodle import export_moodle

        root = self.run_grading()
        self.fill_review(root / "review.xlsx")
        approve_grading(self.config, self.root, self.exam)
        self.assertEqual(main(["report", "--exam", str(self.exam)]), 0)
        analysis = root.parent / "ai-analysis"
        analysis.mkdir()
        (analysis / "approval.json").write_text("{}")
        with patch("handwriting_grader.advanced.read_approved_analysis",
                   side_effect=ValueError("stale analysis")):
            with self.assertRaisesRegex(ValueError, "stale analysis"):
                export_moodle(self.config, self.root, self.exam)
        self.assertFalse((root.parent / "moodle").exists())
        with patch("handwriting_grader.moodle.export_moodle", return_value=root / "child-moodle") as export:
            self.assertEqual(main(["moodle-export", "--exam", str(self.exam), "--run", "revision-1"]), 0)
        self.assertEqual(export.call_args.kwargs["run_id"], "revision-1")

    def test_moodle_safe_names_and_fractional_worksheet_grades(self):
        import csv
        import zipfile
        from handwriting_grader.distribution import approved_report
        from handwriting_grader.moodle import export_moodle

        root = self.run_grading()
        self.fill_review(root / "review.xlsx", flagged_override=0.125)
        approve_grading(self.config, self.root, self.exam)
        self.assertEqual(main(["report", "--exam", str(self.exam)]), 0)
        validated, rows, reports = approved_report(self.config, self.root, self.exam)
        collision_rows = [{**rows[0], "id": "0/01"}, {**rows[1], "id": "0\\01", "name": rows[0]["name"]}]
        with patch("handwriting_grader.moodle.approved_report", return_value=(validated, collision_rows, reports)):
            with self.assertRaisesRegex(ValueError, "duplicate Moodle filenames"):
                export_moodle(self.config, self.root, self.exam)
        self.assertFalse((root.parent / "moodle").exists())

        worksheet = self.root / "worksheet.csv"
        unsafe_rows = [{**rows[0], "id": "../001"}, rows[1]]
        worksheet.write_text("ID number,Identifier,Full name,Grade\n../001,Participant 1,../../One,\n",
                             encoding="utf-8")
        with patch("handwriting_grader.moodle.approved_report", return_value=(validated, unsafe_rows, reports)):
            output = export_moodle(self.config, self.root, self.exam, worksheet=worksheet)
        with (output / "grading_worksheet_filled.csv").open(encoding="utf-8-sig", newline="") as stream:
            self.assertEqual(next(csv.DictReader(stream))["Grade"], "0.125")
        with zipfile.ZipFile(output / "feedback_files.zip") as archive:
            self.assertTrue(all(".." not in name.split("/") for name in archive.namelist()))
        self.assertEqual(len(list((output / "student_pdfs").glob("*.pdf"))), 2)

    def test_moodle_rejects_ambiguous_or_incomplete_input_before_export(self):
        from handwriting_grader.moodle import export_moodle

        root = self.run_grading()
        self.fill_review(root / "review.xlsx")
        approve_grading(self.config, self.root, self.exam)
        self.assertEqual(main(["report", "--exam", str(self.exam)]), 0)
        worksheet = self.root / "worksheet.csv"
        participants = self.root / "participants.csv"
        for contents, error in (
            ("ID number,Identifier\n001,Participant 1\n", "Grade"),
            ("ID number,Identifier,Grade\n001,,\n", "no participant identifier"),
            ("ID number,Identifier,Grade\n001,Participant 1,\n002,Participant 1,\n", "duplicate"),
            ("ID number,Identifier,Grade\n001,Participant 1,\n001,Participant 2,\n", "duplicate"),
        ):
            worksheet.write_text(contents, encoding="utf-8")
            with self.subTest(contents=contents), self.assertRaisesRegex(ValueError, error):
                export_moodle(self.config, self.root, self.exam, worksheet=worksheet)
            self.assertFalse((root.parent / "moodle").exists())
        for contents, error in (
            ("Name,Email address\nOne,one@example.com\n", "ID and email"),
            ("ID,EMAIL\n001,one@example.com\n001,other@example.com\n", "duplicate"),
        ):
            participants.write_text(contents, encoding="utf-8")
            with self.subTest(contents=contents), self.assertRaisesRegex(ValueError, error):
                export_moodle(self.config, self.root, self.exam, participants=participants)
            self.assertFalse((root.parent / "moodle").exists())

    def test_report_paths_include_safe_unicode_identity_and_remain_unique(self):
        from handwriting_grader.rubric import question_key

        ids = ["00/1", "00:1", "003"]
        name = "Zo\u00eb \u674e\u5c0f\u660e / .."
        roster = {
            sid: {"name": name if index < 2 else "\u674e" * 100, "class": "A"}
            for index, sid in enumerate(ids)
        }
        identities = dict(enumerate(ids))
        results = {"marks": [{"script_index": index, "question": "Q1"} for index in identities]}
        marks = {(index, question_key("Q1")): 1 for index in identities}
        rows, _ = report_rows((None, None, results, [{"question_number": "Q1"}], roster, identities, marks))
        self.assertEqual(rows[0]["pdf"], "pdfs/00_1_Zo\u00eb_\u674e\u5c0f\u660e_script-00001.pdf")
        self.assertEqual(rows[1]["pdf"], "pdfs/00_1_Zo\u00eb_\u674e\u5c0f\u660e_script-00002.pdf")
        self.assertEqual(len({row["pdf"].casefold() for row in rows}), 3)
        for row in rows:
            path = Path(row["pdf"])
            self.assertEqual(path.parent, Path("pdfs"))
            self.assertLessEqual(len(path.name.encode("utf-8")), 255)
            self.assertEqual(row["name"], roster[row["id"]]["name"])

    def test_stale_review_cannot_generate_reports(self):
        root = self.run_grading()
        self.fill_review(root / "review.xlsx")
        approve_grading(self.config, self.root, self.exam)
        self.fill_review(root / "review.xlsx", flagged_override=2)
        self.assertEqual(main(["report", "--exam", str(self.exam)]), 1)
        self.assertFalse((root.parent / "reports").exists())

    def test_analytics_uses_only_approved_reviewed_scores(self):
        root = self.run_grading()
        self.fill_review(root / "review.xlsx", flagged_override=2)
        self.assertEqual(main(["analytics", "--exam", str(self.exam)]), 1)
        self.assertFalse((root.parent / "analytics").exists())
        approve_grading(self.config, self.root, self.exam)
        values = []
        boxplot = Axes.boxplot

        def capture(axis, data, **kwargs):
            values.append(data)
            return boxplot(axis, data, **kwargs)

        with patch.object(Axes, "boxplot", autospec=True, side_effect=capture):
            self.assertEqual(main(["analytics", "--exam", str(self.exam)]), 0)
        self.assertEqual(values, [[[2, 1]]])
        output = root.parent / "analytics"
        book = load_workbook(output / "statistics.xlsx", read_only=True)
        try:
            overall = list(book["Overall"].values)[1]
            self.assertEqual(overall[:3], (2, 1.5, 1.5))
            distribution = list(book["Distribution"].values)
            self.assertEqual(distribution[6][1], 1)
            self.assertEqual(distribution[10][1], 1)
            self.assertEqual(overall[6], 2)
            self.assertEqual(overall[7:], (0.8, True, 2, 100))
            question = list(book["Questions"].values)[1]
            self.assertEqual((question[0], question[2], question[7], question[8]), ("Q1", 1.5, 2, 75))
            self.assertEqual(question[9:], (None, None, None, None))
            cohort = list(book["Classes"].values)[1]
            self.assertEqual(cohort[:3], ("A", 2, 1.5))
            self.assertEqual(cohort[7:], (2, 100))
        finally:
            book.close()
        book = load_workbook(output / "statistics.xlsx")
        try:
            self.assertEqual(len(book["Questions"]._charts), 1)
            self.assertEqual(len(book["Distribution"]._charts), 1)
        finally:
            book.close()
        manifest = json.loads((output / "manifest.json").read_text())
        self.assertTrue(manifest["completed"])
        chart = manifest["question_boxplots"][0]
        self.assertEqual(chart["sha256"], file_hash(output / chart["path"]))
        with Image.open(output / chart["path"]) as image:
            self.assertEqual(image.format, "PNG")
            self.assertGreater(image.width, 100)
        self.assertEqual(main(["analytics", "--exam", str(self.exam)]), 1)

    def test_question_boxplots_handle_single_student_and_multiple_pages(self):
        questions = [{"question_number": f"Q{i}"} for i in range(21)]
        rows = [{"marks": list(range(21))}]
        paths = question_boxplots(self.root, rows, questions)
        self.assertEqual(paths, ["question-boxplots-001.png", "question-boxplots-002.png"])
        for path in paths:
            with Image.open(self.root / path) as image:
                self.assertEqual(image.format, "PNG")
                image.verify()

    def test_question_pass_thresholds_are_explicit_and_unambiguous(self):
        questions = [{"question_number": "Q1", "marks": 2}, {"question_number": "Q2", "marks": 3}]
        self.assertEqual(question_passing_policy({}, questions), ({}, None))
        config = {"reporting": {"question_pass_marks": {"Q1": 1.0}, "question_passing_includes_equal": True}}
        self.assertEqual(question_passing_policy(config, questions), ({"1": 1.0}, True))
        for invalid in (
            {"question_pass_marks": {"Q1": 1}},
            {"question_pass_marks": {"Q3": 1}, "question_passing_includes_equal": True},
            {"question_pass_marks": {"Q1": 3}, "question_passing_includes_equal": True},
            {"question_pass_marks": {"Q1": 1, "1": 1}, "question_passing_includes_equal": True},
        ):
            with self.assertRaises(ValueError):
                question_passing_policy({"reporting": invalid}, questions)

    def test_question_pass_rates_use_approved_marks_and_explicit_equality(self):
        self.config["reporting"] = {"question_pass_marks": {"Q1": 1},
                                    "question_passing_includes_equal": False}
        self.config["exam"]["output_dir"] = "policy-output"
        self.exam.write_text(yaml.safe_dump(self.config))
        import_rubric(self.config, self.root, self.exam)
        approve_rubric(self.config, self.root, self.exam)
        regions = prepare_regions(self.config, self.root, 2)
        _, manifest = verify_run(self.config, self.root, self.exam)
        draft = json.loads((self.root / "output" / "regions" / "draft.json").read_text())
        atomic_json(regions / "draft.json", draft)
        atomic_json(regions / "annotations.json", draft["annotations"])
        atomic_json(regions / "approval.json", {
            "annotations_sha256": file_hash(regions / "annotations.json"),
            "config_sha256": manifest["config_sha256"], "pdf_sha256": manifest["pdf_sha256"],
            "revision": draft["revision"],
        })
        root = self.run_grading()
        self.fill_review(root / "review.xlsx", flagged_override=2)
        approve_grading(self.config, self.root, self.exam)
        self.assertEqual(main(["analytics", "--exam", str(self.exam)]), 0)
        book = load_workbook(root.parent / "analytics" / "statistics.xlsx", read_only=True)
        try:
            question = list(book["Questions"].values)[1]
            self.assertEqual(question[9:], (1, False, 1, 50))
        finally:
            book.close()

    def test_analysis_cache_reuses_reviewed_inputs(self):
        root = self.run_grading()
        self.fill_review(root / "review.xlsx")
        approve_grading(self.config, self.root, self.exam)
        model = self.root / "analysis-models.yaml"
        model.write_text(yaml.safe_dump({
            "amazon_bedrock": {"region": "us-east-1"}, "models": {"analytics": "moonshotai.kimi-k2.5"},
            "caching": {"enabled": True, "scope": "shared", "directory": "shared",
                        "agents": {"analytics": True}},
        }))

        class FakeAnalyst:
            calls = []

            def __init__(self, *args):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *args):
                pass

            def analyze(self, task, data):
                self.calls.append((task, data))
                return "Feedback"

        output = create_analysis(self.config, self.root, self.exam, model, "https://bedrock-runtime.us-east-1.amazonaws.com", "v1",
                                 provider_factory=FakeAnalyst)
        calls = len(FakeAnalyst.calls)
        self.assertGreater(calls, 0)
        output.rename(root.parent / "previous-analysis")
        create_analysis(self.config, self.root, self.exam, model, "https://bedrock-runtime.us-east-1.amazonaws.com", "v1",
                        provider_factory=FakeAnalyst)
        self.assertEqual(len(FakeAnalyst.calls), calls)

    def test_default_pass_policy_is_40_percent_inclusive_without_rounding_up(self):
        for maxima, threshold in (([10], 4), ([3], 1.2), ([2.5, 2.5], 2), ([0.1, 0.2], 0.12)):
            questions = [{"marks": marks} for marks in maxima]
            for config in ({}, {"reporting": {}}, {"reporting": None},
                           {"reporting": {"pass_mark": None, "passing_includes_equal": None}}):
                with self.subTest(maxima=maxima, config=config):
                    policy = passing_policy(config, questions)
                    self.assertEqual(policy, (threshold, True))
                    rows = [{"total": threshold - 0.001}, {"total": threshold}, {"total": threshold + 0.001}]
                    self.assertEqual(passing_rows(rows, *policy), rows[1:])

    def test_sampling_and_explicit_passing_policy(self):
        rows = [{"script_index": i, "total": i} for i in range(10)]
        selected = sample_rows(rows, 3)
        self.assertEqual([row["total"] for row in selected], [9, 8, 7, 6, 5, 4, 2, 1, 0])
        self.assertEqual(sample_rows(rows[:2], 3), [])
        questions = [{"marks": 10}]
        self.assertEqual(passing_policy({}, questions), (4, True))
        self.assertEqual(passing_policy({"reporting": {"pass_mark": 5, "passing_includes_equal": True}}, questions),
                         (5, True))
        self.assertEqual([row["total"] for row in passing_rows(rows, 5, True)], [5, 6, 7, 8, 9])
        self.assertEqual([row["total"] for row in passing_rows(rows, 5, False)], [6, 7, 8, 9])
        custom = passing_policy({"reporting": {"pass_mark": 5, "passing_includes_equal": False}}, questions)
        self.assertEqual(custom, (5, False))
        self.assertEqual([row["total"] for row in passing_rows(rows, *custom)], [6, 7, 8, 9])
        with self.assertRaisesRegex(ValueError, "pass_mark"):
            passing_policy({"reporting": {"pass_mark": 5}}, questions)

    def test_report_text_is_not_written_as_formulas(self):
        rows = [{"script_index": 0, "id": "=1+1", "name": "=2+2", "class": "A",
                 "marks": [1], "total": 1, "pdf": "pdfs/script-00001.pdf"}]
        questions = [{"question_number": "=Q", "marks": 2}]
        baselines = {(0, "=Q"): {"answer": "=3+3", "reasoning": "=4+4",
                                 "moderator_flag": False, "moderator_note": ""}}
        write_workbooks(self.root, rows, baselines, questions)
        workbook = load_workbook(self.root / "details_score_report.xlsx", data_only=False)
        try:
            for sheet, cell in [("Marks", "D1"), ("Marks", "A2"), ("Answers", "D2"),
                                ("Reasoning", "D2")]:
                self.assertEqual(workbook[sheet][cell].data_type, "s")
        finally:
            workbook.close()

    def test_complete_item_grading_uses_real_strands_and_metadata_first(self):
        from bedrock_test_support import converse_response, manual_test_prices, sdk_boundary

        self.models.write_text(yaml.safe_dump(manual_test_prices(yaml.safe_load(self.models.read_text()))))
        metadata = converse_response(json.dumps({"students": [
            {"script_index": i, "id_ocr": f"00{i + 1}", "class_ocr": "A", "name_ocr": "Example"}
            for i in range(2)
        ]}))
        grade = converse_response(json.dumps({
            "answer": "Example answer", "mark": 1, "similarity_score": 0.5, "reasoning": "Example",
        }))
        moderation = converse_response(json.dumps({"items": [
            {"script_index": i, "moderated_mark": 1, "flag": False, "note": ""} for i in range(2)
        ]}))
        with sdk_boundary([metadata, grade, grade, moderation]) as boundary:
            self.assertEqual(main([
                "grade", "--exam", str(self.exam), "--model-config", str(self.models),
                "--region", "us-east-1", "--mode", "item", "--confirm-cost",
            ]), 0)
            self.assertEqual(len(boundary.requests), 4)
            metadata_request = boundary.requests[0]
            self.assertEqual(sum("image" in part for part in metadata_request["messages"][0]["content"]), 6)
            self.assertIn("MetadataBatchResponse", metadata_request["messages"][0]["content"][-1]["text"])
            self.assertIn("GradeResponse", boundary.requests[1]["messages"][0]["content"][-1]["text"])
            self.assertEqual(boundary.requests[-1]["outputConfig"]["textFormat"]["structure"]["jsonSchema"]["name"],
                             "ModerationResponse")
        root = self.root / "output" / "grading"
        results = json.loads((root / "results.json").read_text())
        self.assertTrue(results["completed"])
        self.assertTrue(all(not row["grading_failed"] for row in results["marks"]))
        self.assertTrue(all(script["name_ocr"] == "Example" for script in results["scripts"]))

    def prepare_email(self):
        root = self.run_grading()
        self.fill_review(root / "review.xlsx")
        approve_grading(self.config, self.root, self.exam)
        self.assertEqual(main(["report", "--exam", str(self.exam)]), 0)
        settings = self.root / "email-settings.yaml"
        settings.write_text(yaml.safe_dump({
            "sender": "teacher@example.test", "smtp_host": "smtp.example.test", "smtp_port": 587,
            "smtp_username": "teacher", "subject": "{exam} result",
            "body": "Dear {name}, your score is {marks}.",
        }))
        recipients = self.root / "recipients.csv"
        recipients.write_text("ID,EMAIL\n001,one@example.test\n002,two@example.test\n")
        return root, settings, recipients

    def test_email_preview_approval_and_single_send(self):
        root, settings, recipients = self.prepare_email()
        preview = ["preview-email", "--exam", str(self.exam), "--settings", str(settings),
                   "--recipients", str(recipients)]
        approve = ["approve-email", "--exam", str(self.exam)]
        send = ["send-email", "--exam", str(self.exam)]
        with patch("handwriting_grader.distribution.smtplib.SMTP") as smtp, \
             patch.dict(os.environ, {"HANDWRITING_SMTP_PASSWORD": "fake-secret"}):
            server = smtp.return_value.__enter__.return_value
            server.sendmail.return_value = {}
            self.assertEqual(main(preview), 0)
            self.assertEqual(main(approve), 1)
            self.assertEqual(main(send), 1)
            self.assertEqual(main(send + ["--confirm-send"]), 1)
            smtp.assert_not_called()
            self.assertEqual(main(approve + ["--confirm-reviewed"]), 0)
            self.assertEqual(main(send + ["--confirm-send"]), 0)
            self.assertEqual(server.sendmail.call_count, 2)
            self.assertEqual(server.sendmail.call_args_list[0].args[1], ["one@example.test"])
            self.assertIn(b"application/pdf", server.sendmail.call_args_list[0].args[2])
            self.assertIn(b"001_One_script-00001.pdf", server.sendmail.call_args_list[0].args[2])
            self.assertEqual(main(send + ["--confirm-send"]), 1)
            self.assertEqual(server.sendmail.call_count, 2)
        delivery = json.loads((root.parent / "email" / "delivery.json").read_text())
        self.assertEqual(delivery["status"], "completed")
        self.assertEqual(len(delivery["sent"]), 2)

    def test_legacy_report_paths_remain_usable_and_integrity_checked(self):
        from handwriting_grader.distribution import approved_report
        from handwriting_grader.moodle import export_moodle

        root, settings, recipients = self.prepare_email()
        _, rows, reports = approved_report(self.config, self.root, self.exam)
        manifest = json.loads((reports / "manifest.json").read_text())
        hashes = {}
        for row in rows:
            legacy = f"pdfs/script-{row['script_index'] + 1:05d}.pdf"
            (reports / row["pdf"]).rename(reports / legacy)
            hashes[legacy] = manifest["script_pdf_sha256"][row["pdf"]]
        manifest.update(version=1, script_pdf_sha256=hashes)
        atomic_json(reports / "manifest.json", manifest)
        _, legacy_rows, _ = approved_report(self.config, self.root, self.exam)
        self.assertEqual(legacy_rows[0]["pdf"], "pdfs/script-00001.pdf")
        self.assertEqual(main(["preview-email", "--exam", str(self.exam), "--settings", str(settings),
                               "--recipients", str(recipients)]), 0)
        export_moodle(self.config, self.root, self.exam)
        self.assertEqual(
            (root.parent / "moodle" / "student_pdfs" / "001_One.pdf").read_bytes(),
            (reports / "pdfs" / "script-00001.pdf").read_bytes(),
        )
        (reports / "pdfs" / "script-00001.pdf").write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "changed"):
            approved_report(self.config, self.root, self.exam)

    def test_email_refuses_changed_recipients_or_attachment(self):
        root, settings, recipients = self.prepare_email()
        self.assertEqual(main(["preview-email", "--exam", str(self.exam), "--settings", str(settings),
                               "--recipients", str(recipients)]), 0)
        recipients.write_text("ID,EMAIL\n001,wrong@example.test\n002,two@example.test\n")
        self.assertEqual(main(["approve-email", "--exam", str(self.exam), "--confirm-reviewed"]), 1)
        self.assertFalse((root.parent / "email" / "approval.json").exists())
        recipients.write_text("ID,EMAIL\n001,one@example.test\n002,two@example.test\n")
        (root.parent / "reports" / "pdfs" / "001_One_script-00001.pdf").write_bytes(b"changed")
        self.assertEqual(main(["approve-email", "--exam", str(self.exam), "--confirm-reviewed"]), 1)

    def test_email_delivery_failure_is_not_retried_automatically(self):
        root, settings, recipients = self.prepare_email()
        self.assertEqual(main(["preview-email", "--exam", str(self.exam), "--settings", str(settings),
                               "--recipients", str(recipients)]), 0)
        self.assertEqual(main(["approve-email", "--exam", str(self.exam), "--confirm-reviewed"]), 0)
        with patch("handwriting_grader.distribution.smtplib.SMTP") as smtp, \
             patch.dict(os.environ, {"HANDWRITING_SMTP_PASSWORD": "fake-secret"}):
            server = smtp.return_value.__enter__.return_value
            server.sendmail.side_effect = OSError("ambiguous response")
            args = ["send-email", "--exam", str(self.exam), "--confirm-send"]
            self.assertEqual(main(args), 1)
            self.assertEqual(main(args), 1)
            self.assertEqual(server.sendmail.call_count, 1)
        journal = json.loads((root.parent / "email" / "delivery.json").read_text())
        self.assertEqual(journal["in_flight"], "message-00001.eml")

    def test_ai_analysis_requires_review_and_generates_office_reports(self):
        root = self.run_grading()
        self.fill_review(root / "review.xlsx")
        approve_grading(self.config, self.root, self.exam)
        settings = yaml.safe_load(self.models.read_text())
        settings["models"]["analytics"] = "moonshotai.kimi-k2.5"
        # Model configuration is bound to the grading run, so provide separate settings for analytics.
        analytics_models = self.root / "analytics-models.yaml"
        analytics_models.write_text(yaml.safe_dump(settings))
        arguments = ["ai-analysis", "--exam", str(self.exam), "--model-config", str(analytics_models),
                     "--endpoint", "https://bedrock-runtime.us-east-1.amazonaws.com", "--api-version", "v1"]
        with patch("handwriting_grader.advanced.create_analysis") as create:
            self.assertEqual(main(arguments), 1)
            create.assert_not_called()

        class FakeAnalyst:
            calls = []

            def __init__(self, model, endpoint, api_version):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                pass

            def analyze(self, task, data):
                self.calls.append((task, data))
                return "Reviewed feedback."

        output = create_analysis(self.config, self.root, self.exam, analytics_models, "https://bedrock-runtime.us-east-1.amazonaws.com", "v1",
                                 provider_factory=FakeAnalyst)
        self.assertEqual(len(FakeAnalyst.calls), 4)
        self.assertEqual(main(["report", "--exam", str(self.exam)]), 0)
        email_settings = self.root / "email-settings.yaml"
        email_settings.write_text(yaml.safe_dump({
            "sender": "teacher@example.test", "smtp_host": "smtp.example.test", "smtp_port": 587,
            "smtp_username": "teacher", "subject": "{exam} result", "body": "Hello {name}\n{feedback}",
        }))
        recipients = self.root / "recipients.csv"
        recipients.write_text("ID,EMAIL\n001,one@example.test\n002,two@example.test\n")
        preview = ["preview-email", "--exam", str(self.exam), "--settings", str(email_settings),
                   "--recipients", str(recipients)]
        self.assertEqual(main(preview), 1)
        self.assertEqual(main(["approve-analysis", "--exam", str(self.exam), "--confirm-reviewed"]), 1)
        book = load_workbook(output / "review.xlsx")
        for sheet in ("Students", "Questions", "Class"):
            for row in book[sheet].iter_rows(min_row=2):
                row[-1].value = "yes"
        book.save(output / "review.xlsx")
        book.close()
        self.assertEqual(main(["approve-analysis", "--exam", str(self.exam), "--confirm-reviewed"]), 0)
        self.assertEqual(main(preview), 0)
        mail = json.loads((root.parent / "email" / "preview.json").read_text())
        self.assertIn("Reviewed feedback.", mail["messages"][0]["body"])
        self.assertEqual(main(["approve-email", "--exam", str(self.exam), "--confirm-reviewed"]), 0)
        self.assertEqual(main(["advanced-report", "--exam", str(self.exam)]), 0)
        report = output / "reports"
        self.assertTrue(any("Reviewed feedback." in p.text for p in Document(report / "teacher-report.docx").paragraphs))
        self.assertEqual(len(Presentation(report / "class-presentation.pptx").slides), 3)
        self.assertTrue(json.loads((report / "manifest.json").read_text())["completed"])
        book = load_workbook(output / "review.xlsx")
        book["Class"]["A2"] = "Changed"
        book.save(output / "review.xlsx")
        book.close()
        self.assertEqual(main(["advanced-report", "--exam", str(self.exam)]), 1)
        self.assertEqual(main(["send-email", "--exam", str(self.exam), "--confirm-send"]), 1)

    def prepare_image_analysis(self):
        from handwriting_grader.advanced import approve_analysis
        from handwriting_grader.bedrock_images import IMAGE_ENDPOINT, IMAGE_MODEL
        from bedrock_test_support import manual_test_prices

        root = self.run_grading()
        self.fill_review(root / "review.xlsx")
        approve_grading(self.config, self.root, self.exam)

        class FakeAnalyst:
            def __init__(self, *args):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *args):
                pass

            def analyze(self, task, data):
                return "Private name Alice; private ID 001; reviewed freeform analysis."

        analysis_models = self.root / "private-analysis-models.yaml"
        settings = yaml.safe_load(self.models.read_text())
        settings["models"]["analytics"] = "moonshotai.kimi-k2.5"
        analysis_models.write_text(yaml.safe_dump(settings))
        output = create_analysis(self.config, self.root, self.exam, analysis_models,
                                 "https://bedrock-runtime.us-east-1.amazonaws.com", "converse",
                                 provider_factory=FakeAnalyst)
        book = load_workbook(output / "review.xlsx")
        for sheet in ("Students", "Questions", "Class"):
            for row in book[sheet].iter_rows(min_row=2):
                row[-1].value = "yes"
        book.save(output / "review.xlsx")
        book.close()
        approve_analysis(self.config, self.root, self.exam)
        (output / "infographic-content.yaml").write_text(yaml.safe_dump({
            "version": 1, "analysis_approval_sha256": file_hash(output / "approval.json"),
            "sections": [
                {"label": label, "heading": "Explain the connection, not only the keyword",
                 "misconception": "Naming a concept without explaining it.",
                 "concept": "Connect the concept to the required outcome.",
                 "action": "Practise a complete answer using a because sentence.",
                 "visual": {"kind": "process", "tip": "Explain the connection, not only the keyword.",
                            "nodes": [{"icon": "search", "label": "Read"},
                                      {"icon": "book", "label": "Explain"},
                                      {"icon": "checklist", "label": "Check"}]}}
                for label in ("Class overview", "Question 1")
            ],
        }))
        images = self.root / "private-image-models.yaml"
        images.write_text(yaml.safe_dump(manual_test_prices({
            "amazon_bedrock": {"region": "us-west-2"},
            "models": {"analytics_image": IMAGE_MODEL},
            "image_options": {"max_requests": 2},
        }, endpoint=IMAGE_ENDPOINT)))
        return root, output, images

    def test_image_report_offline_preflight_and_real_tool_images_preserve_approvals(self):
        from handwriting_grader.advanced import (
            _image_report_plan, create_advanced_report, inspect_image_report, read_approved_analysis,
        )
        from test_bedrock_images import image_boundary, response

        grading, analysis, images = self.prepare_image_analysis()
        protected = [directory / name for directory in (grading, analysis)
                     for name in ("review.xlsx", "manifest.json", "approval.json")]
        hashes = {path: file_hash(path) for path in protected}
        with patch("boto3.Session") as session:
            preview = inspect_image_report(self.config, self.root, self.exam, image_model_config=images)
            session.assert_not_called()
        self.assertEqual(preview["request_count"], 2)
        self.assertEqual(preview["report_path"], analysis / "reports")
        self.assertFalse(preview["report_path"].exists())
        self.assertFalse((analysis / "telemetry").exists())
        self.assertAlmostEqual(preview["estimated_cost_usd"], 0.246)
        with image_boundary([response(), response()]) as boundary:
            report = create_advanced_report(
                self.config, self.root, self.exam, infographics=True, image_model_config=images,
                image_revision=preview["revision_token"])
        self.assertEqual(len(boundary.requests), 2)
        for request in boundary.requests:
            prompt = json.loads(request["body"])["prompt"]
            self.assertNotIn("Alice", prompt)
            self.assertNotIn("001", prompt)
            self.assertNotIn("freeform analysis", prompt)
            self.assertIn("Do not draw letters, words, numbers", prompt)
        manifest = json.loads((report / "manifest.json").read_text())
        self.assertTrue(manifest["completed"])
        self.assertEqual(manifest["infographics_count"], 2)
        self.assertTrue(manifest["ai_generated_images_review_required"])
        self.assertEqual(len(Document(report / "teacher-report.docx").inline_shapes), 2)
        presentation = Presentation(report / "class-presentation.pptx")
        self.assertEqual(len(presentation.slides), 2)
        for slide, item in zip(presentation.slides, manifest["presentation_images"]):
            self.assertEqual(len(slide.shapes), 1)
            picture = slide.shapes[0]
            self.assertEqual((picture.left, picture.top), (0, 0))
            self.assertEqual((picture.width, picture.height),
                             (presentation.slide_width, presentation.slide_height))
            self.assertEqual(picture.image.size, (1440, 810))
            self.assertEqual(picture.image.blob, (report / item["path"]).read_bytes())
            self.assertIn("review required", slide.notes_slide.notes_text_frame.text.lower())
            self.assertIn("reviewed freeform analysis", slide.notes_slide.notes_text_frame.text)
            self.assertNotEqual(file_hash(report / item["path"]), file_hash(report / item["original_image"]))
        self.assertEqual([item["aggregate"] for item in manifest["presentation_images"]],
                         [item["aggregate"] for item in _image_report_plan(
                             read_approved_analysis(self.config, self.root, self.exam)[1])])
        self.assertEqual({path: file_hash(path) for path in protected}, hashes)
        with patch("boto3.Session") as session, self.assertRaisesRegex(ValueError, "already exist"):
            create_advanced_report(self.config, self.root, self.exam, infographics=True, image_model_config=images)
        session.assert_not_called()

    def test_image_report_offline_reuse_preserves_originals_without_aws(self):
        from handwriting_grader.advanced import create_advanced_report
        from test_bedrock_images import image_boundary, response

        grading, analysis, images = self.prepare_image_analysis()
        with image_boundary([response(), response()]):
            original = create_advanced_report(
                self.config, self.root, self.exam, infographics=True, image_model_config=images)
        protected = [directory / name for directory in (grading, analysis)
                     for name in ("review.xlsx", "manifest.json", "approval.json")]
        protected.extend(original.iterdir())
        protected = [path for path in protected if path.is_file()]
        hashes = {path: file_hash(path) for path in protected}
        with patch("boto3.Session") as session:
            for flags in (["--confirm-cost"], ["--image-model-config", str(images)]):
                self.assertEqual(main([
                    "advanced-report", "--exam", str(self.exam), "--reuse-infographics", str(original),
                    "--report-name", "readable", *flags,
                ]), 1)
                self.assertFalse((analysis / "readable").exists())
            self.assertEqual(main([
                "advanced-report", "--exam", str(self.exam), "--reuse-infographics", str(original),
                "--report-name", "readable",
            ]), 0)
            session.assert_not_called()
        rebuilt = analysis / "readable"
        manifest = json.loads((rebuilt / "manifest.json").read_text())
        self.assertTrue(manifest["completed"])
        self.assertEqual(manifest["image_reuse"]["new_model_requests"], 0)
        self.assertEqual(len(Presentation(rebuilt / "class-presentation.pptx").slides), 2)
        for image in manifest["images"]:
            self.assertEqual((rebuilt / image["path"]).read_bytes(), (original / image["path"]).read_bytes())
        self.assertEqual({path: file_hash(path) for path in protected}, hashes)
        self.assertFalse((rebuilt / "telemetry").exists())

    def test_image_report_reuse_rejects_incomplete_stale_or_modified_sources_before_writes(self):
        from handwriting_grader.advanced import create_advanced_report
        from test_bedrock_images import image_boundary, response

        _, analysis, images = self.prepare_image_analysis()
        with image_boundary([response(), response()]):
            original = create_advanced_report(
                self.config, self.root, self.exam, infographics=True, image_model_config=images)
        source_manifest = original / "manifest.json"
        saved_manifest = source_manifest.read_bytes()
        manifest = json.loads(saved_manifest)
        for change in ({"completed": False}, {"analysis_approval_sha256": "stale"},
                       {"images": [{**manifest["images"][0], "path": "../outside.png"},
                                   manifest["images"][1]]}):
            source_manifest.write_text(json.dumps({**manifest, **change}))
            with patch("boto3.Session") as session, self.assertRaises(ValueError):
                create_advanced_report(self.config, self.root, self.exam,
                                       reuse_infographics=original, report_name="readable")
            session.assert_not_called()
            self.assertFalse((analysis / "readable").exists())
        source_manifest.write_bytes(saved_manifest)
        (original / manifest["images"][0]["path"]).write_bytes(b"changed")
        with patch("boto3.Session") as session, self.assertRaisesRegex(ValueError, "hash changed"):
            create_advanced_report(self.config, self.root, self.exam,
                                   reuse_infographics=original, report_name="readable")
        session.assert_not_called()
        self.assertFalse((analysis / "readable").exists())

    def test_local_infographic_content_changes_with_visual_content_not_mean_score(self):
        from PIL import Image
        from handwriting_grader.advanced import _presentation_infographic

        original = self.root / "original.png"
        Image.new("RGB", (960, 640), "red").save(original)
        item = {"label": "Class overview", "aggregate": {"mean": 0, "maximum": 10, "students": 30},
                "diagram": {"heading": "Explain the connection",
                            "misconception": "Naming the concept without explaining it.",
                            "concept": "Connect the concept to the required outcome.",
                            "action": "Practise a complete answer using because.",
                            "visual": {"kind": "process", "tip": "Explain the connection.",
                                       "nodes": [{"icon": "search", "label": "Read"},
                                                 {"icon": "book", "label": "Explain"},
                                                 {"icon": "checklist", "label": "Check"}]}}}
        first = self.root / "first.png"
        second = self.root / "second.png"
        third = self.root / "third.png"
        _presentation_infographic(item, original, first)
        item["aggregate"]["mean"] = 10
        _presentation_infographic(item, original, second)
        self.assertEqual(first.read_bytes(), second.read_bytes())
        item["diagram"]["visual"]["nodes"][2]["label"] = "Review every part"
        _presentation_infographic(item, original, third)
        self.assertNotEqual(first.read_bytes(), third.read_bytes())

    def test_local_infographic_renders_distinct_visual_relationships(self):
        import io
        from PIL import Image, ImageDraw
        from handwriting_grader.infographic_layout import render_teaching_infographic

        original = io.BytesIO()
        Image.new("RGB", (960, 640), "white").save(original, format="PNG")
        nodes = [{"icon": "book", "label": "Theory"}, {"icon": "tools", "label": "Practice"},
                 {"icon": "lightbulb", "label": "Problem solving"}, {"icon": "briefcase", "label": "Work"}]
        layouts = []
        original_text = ImageDraw.ImageDraw.text

        def bounded_text(draw, position, text, *args, **kwargs):
            left, top, right, bottom = draw.textbbox(
                position, text, font_size=kwargs["font_size"], anchor=kwargs.get("anchor"))
            self.assertGreaterEqual(left, 0)
            self.assertGreaterEqual(top, 0)
            self.assertLessEqual(right, 1440)
            self.assertLessEqual(bottom, 810)
            return original_text(draw, position, text, *args, **kwargs)

        with patch.object(ImageDraw.ImageDraw, "text", autospec=True, side_effect=bounded_text):
            for kind, count in (("process", 3), ("combine", 3), ("comparison", 2), ("pathway", 2), ("hub", 4)):
                image = render_teaching_infographic(
                    {"section_label": "Question 1", "heading": "Connect ideas visually",
                     "visual": {"kind": kind, "nodes": nodes[:count], "tip": "Explain the connection.",
                                "relation": "Successful completion"}}, original.getvalue())
                self.assertEqual(image.size, (1440, 810))
                layouts.append(image.tobytes())
        self.assertEqual(len(set(layouts)), len(layouts))

    def test_image_report_requires_source_bound_readable_teaching_content_before_aws_or_writes(self):
        from handwriting_grader.advanced import inspect_image_report

        _, analysis, images = self.prepare_image_analysis()
        path = analysis / "infographic-content.yaml"
        saved = path.read_bytes()
        path.unlink()
        with patch("boto3.Session") as session, self.assertRaisesRegex(ValueError, "Useful infographics"):
            inspect_image_report(self.config, self.root, self.exam, image_model_config=images)
        session.assert_not_called()
        content = yaml.safe_load(saved)
        for change in ("stale", "dense", "missing_visual", "unsupported_icon"):
            invalid = yaml.safe_load(saved)
            if change == "stale":
                invalid["analysis_approval_sha256"] = "old"
            elif change == "dense":
                invalid["sections"][0]["action"] = "Very long instructional content. " * 4
            elif change == "missing_visual":
                invalid["sections"][0].pop("visual")
            else:
                invalid["sections"][0]["visual"]["nodes"][0]["icon"] = "portrait"
            path.write_text(yaml.safe_dump(invalid))
            with patch("boto3.Session") as session, self.assertRaises(ValueError):
                inspect_image_report(self.config, self.root, self.exam, image_model_config=images)
            session.assert_not_called()
            self.assertFalse((analysis / "reports").exists())
        path.write_bytes(saved)
        preview = inspect_image_report(self.config, self.root, self.exam, image_model_config=images)
        content["sections"][0]["action"] = "Teach using a labelled worked example."
        path.write_text(yaml.safe_dump(content))
        changed = inspect_image_report(self.config, self.root, self.exam, image_model_config=images)
        self.assertNotEqual(preview["revision_token"], changed["revision_token"])

    def test_image_report_budget_and_consent_revision_reject_before_writes_or_aws(self):
        from handwriting_grader.advanced import create_advanced_report, inspect_image_report

        _, analysis, images = self.prepare_image_analysis()
        config = yaml.safe_load(images.read_text())
        config["image_options"]["max_requests"] = 1
        images.write_text(yaml.safe_dump(config))
        with patch("boto3.Session") as session, self.assertRaisesRegex(ValueError, "budget"):
            inspect_image_report(self.config, self.root, self.exam, image_model_config=images)
        session.assert_not_called()
        self.assertFalse((analysis / "reports").exists())
        config["image_options"]["max_requests"] = 2
        images.write_text(yaml.safe_dump(config))
        preview = inspect_image_report(self.config, self.root, self.exam, image_model_config=images)
        images.write_text(images.read_text() + "\n# reviewed configuration changed\n")
        with patch("boto3.Session") as session, self.assertRaisesRegex(ValueError, "consent preview changed"):
            create_advanced_report(self.config, self.root, self.exam, infographics=True, image_model_config=images,
                                   image_revision=preview["revision_token"])
        session.assert_not_called()
        self.assertFalse((analysis / "reports").exists())
        with self.assertRaisesRegex(ValueError, "separate private"):
            inspect_image_report(self.config, self.root, self.exam)
        (analysis / "approval.json").unlink()
        with patch("boto3.Session") as session, self.assertRaises(OSError):
            inspect_image_report(self.config, self.root, self.exam, image_model_config=images)
        session.assert_not_called()
        self.assertFalse((analysis / "reports").exists())

    def test_active_sketch_reports_bind_only_local_aggregate_references(self):
        from handwriting_grader.advanced import create_advanced_report, inspect_image_report
        from test_bedrock_images import image_boundary, response, sketch_settings
        from handwriting_grader.image_profiles import SKETCH_MODEL

        grading, analysis, images = self.prepare_image_analysis()
        images.write_text(yaml.safe_dump(sketch_settings(2)))
        protected = {directory / name: file_hash(directory / name)
                     for directory in (grading, analysis)
                     for name in ("review.xlsx", "manifest.json", "approval.json")}
        with patch("boto3.Session") as session:
            preview = inspect_image_report(self.config, self.root, self.exam, image_model_config=images)
            session.assert_not_called()
        self.assertEqual(preview["model"], SKETCH_MODEL)
        self.assertEqual(len(preview["reference_sha256"]), 2)
        with image_boundary([response(), response()], sketch=True) as boundary:
            report = create_advanced_report(
                self.config, self.root, self.exam, infographics=True, image_model_config=images,
                image_revision=preview["revision_token"])
        manifest = json.loads((report / "manifest.json").read_text())
        self.assertTrue(manifest["completed"])
        for index, reference in enumerate(manifest["references"]):
            self.assertEqual(file_hash(report / reference["path"]), preview["reference_sha256"][index])
            body = json.loads(boundary.requests[index]["body"])
            self.assertEqual(base64.b64decode(body["image"]), (report / reference["path"]).read_bytes())
            self.assertNotIn("Alice", body["prompt"])
            self.assertNotIn("001", body["prompt"])
        self.assertEqual(len(Document(report / "teacher-report.docx").inline_shapes), 2)
        self.assertEqual({path: file_hash(path) for path in protected}, protected)

    def test_image_report_mutation_aborts_before_next_call_preserving_incomplete_manifest(self):
        from handwriting_grader.advanced import create_advanced_report
        from test_bedrock_images import image_boundary, response

        _, analysis, images = self.prepare_image_analysis()
        with image_boundary([response()]) as boundary:
            runtime = boundary.session.client.return_value
            original = runtime.invoke_model

            def mutate(**kwargs):
                result = original(**kwargs)
                path = analysis / "approval.json"
                path.write_text(path.read_text() + "\n")
                return result

            with patch.object(runtime, "invoke_model", side_effect=mutate), self.assertRaisesRegex(ValueError, "changed"):
                create_advanced_report(self.config, self.root, self.exam, infographics=True, image_model_config=images)
        self.assertEqual(len(boundary.requests), 1)
        report = analysis / "reports"
        manifest = json.loads((report / "manifest.json").read_text())
        self.assertFalse(manifest["completed"])
        self.assertEqual(manifest["infographics_count"], 1)
        self.assertFalse((report / "teacher-report.docx").exists())
        self.assertFalse((report / "class-presentation.pptx").exists())

    def test_image_report_provider_failure_never_publishes_office_reports(self):
        from handwriting_grader.advanced import create_advanced_report
        from test_bedrock_images import image_boundary

        _, analysis, images = self.prepare_image_analysis()
        with image_boundary([RuntimeError("throttled")]) as boundary, self.assertRaises(Exception):
            create_advanced_report(self.config, self.root, self.exam, infographics=True, image_model_config=images)
        self.assertEqual(len(boundary.requests), 1)
        report = analysis / "reports"
        manifest = json.loads((report / "manifest.json").read_text())
        self.assertFalse(manifest["completed"])
        self.assertEqual(manifest["failed_infographics"], ["infographic-001.png"])
        self.assertFalse((report / "teacher-report.docx").exists())
        failure = json.loads((report / "failure.json").read_text())
        self.assertIn("synthetic failure", failure["message"])
        self.assertFalse(failure["retry_or_fallback"])

    def test_ai_analysis_uses_real_strands_and_records_reported_usage(self):
        from bedrock_test_support import converse_response, manual_test_prices, sdk_boundary

        root = self.run_grading()
        self.fill_review(root / "review.xlsx")
        approve_grading(self.config, self.root, self.exam)
        settings = yaml.safe_load(self.models.read_text())
        settings["models"]["analytics"] = "moonshotai.kimi-k2.5"
        settings["models"]["grading"] = "qwen.qwen3-vl-235b-a22b"
        settings["pricing"] = {
            name: {"input": 2, "output": 8}
            for name in ("moonshotai.kimi-k2.5", "qwen.qwen3-vl-235b-a22b")
        }
        model = self.root / "analytics-models.yaml"
        model.write_text(yaml.safe_dump(manual_test_prices(settings)))
        with sdk_boundary([converse_response("Feedback.")] * 4) as boundary:
            self.assertEqual(main([
                "ai-analysis", "--exam", str(self.exam), "--model-config", str(model),
                "--region", "us-east-1", "--confirm-cost",
            ]), 0)
            self.assertEqual(len(boundary.requests), 4)
            self.assertEqual(sorted(call["modelId"] for call in boundary.requests),
                             ["moonshotai.kimi-k2.5"] * 2 + ["qwen.qwen3-vl-235b-a22b"] * 2)
            self.assertIn("Example answer", json.dumps(boundary.requests[0]))
        output = root.parent / "ai-analysis"
        self.assertTrue((output / "review.xlsx").is_file())
        traces = [json.loads(line) for line in (output / "telemetry" / "bedrock_usage.jsonl").read_text().splitlines()]
        self.assertEqual(len(traces), 4)
        self.assertTrue(all(trace["cost_known"] and trace["cost_usd"] == 0.000056 for trace in traces))
        self.assertAlmostEqual(json.loads((output / "cost_summary.json").read_text())["total_cost_usd"], 0.000224)


if __name__ == "__main__":
    unittest.main()
