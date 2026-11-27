"""Unit tests for multimodal batch grading and structured output mode."""

import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image, ImageDraw
from openpyxl import load_workbook
from handwriting_grader.bedrock_ai import BedrockIncompleteResponse

from handwriting_grader.grading import (
    MetadataBatchResponse,
    QuestionBatchGradeResponse,
    StudentMetadataItem,
    StudentBatchGradeItem,
    batch_extract_metadata,
    check_student_ids,
    continue_grading,
    export_failed_review,
    inspect_failed_question_batches,
    retry_failed_question_batches,
    StudentIDCheckFailed,
)
from handwriting_grader.regions import atomic_json, file_hash
from handwriting_grader.telemetry import TelemetryTracker


class FakeBatchProvider:
    def __init__(self, models, endpoint, api_version):
        self.batch_calls = []
        self.item_calls = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        pass

    def ocr(self, image, field):
        return f"VAL_{field}"

    def grade_question_batch(self, question, script_items):
        self.batch_calls.append((question["question_number"], len(script_items)))
        return {
            item["script_index"]: {
                "script_index": item["script_index"],
                "answer": f"Answer for script {item['script_index']}",
                "mark": float(question["marks"]),
                "similarity_score": 0.95,
                "reasoning": f"Good answer for script {item['script_index']}",
                "moderator_flag": item["script_index"] == 1,
                "moderator_note": "Review script 1" if item["script_index"] == 1 else "",
            }
            for item in script_items
        }

    def grade(self, question, answer="", image=None):
        self.item_calls.append(question["question_number"])
        return {"answer": "Item answer", "mark": 1.0, "similarity_score": 0.5, "reasoning": "Item reasoning"}

    def moderate(self, question, entries):
        return {
            e["script_index"]: {
                "script_index": e["script_index"],
                "moderated_mark": e["mark"],
                "flag": False,
                "note": "",
            }
            for e in entries
        }


class FakeItemOnlyProvider:
    def __init__(self, models, endpoint, api_version):
        self.item_calls = []
        self.mod_calls = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        pass

    def ocr(self, image, field):
        return f"VAL_{field}"

    def grade(self, question, answer="", image=None):
        self.item_calls.append(question["question_number"])
        return {"answer": "Item answer", "mark": 1.0, "similarity_score": 0.5, "reasoning": "Item reasoning"}

    def moderate(self, question, entries):
        self.mod_calls.append(question["question_number"])
        return {
            e["script_index"]: {
                "script_index": e["script_index"],
                "moderated_mark": e["mark"],
                "flag": False,
                "note": "",
            }
            for e in entries
        }


class TestBatchGrading(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.images_dir = self.root / "images"
        self.images_dir.mkdir(parents=True)

        # Create 2 scripts (1 page each)
        for i in range(2):
            img = Image.new("RGB", (300, 300), "white")
            draw = ImageDraw.Draw(img)
            # Add handwriting inside Q1.1 (y: 50..100) and Q1.2 (y: 110..160)
            draw.line([(25, 75), (85, 75)], fill="black", width=5)
            draw.line([(25, 135), (85, 135)], fill="black", width=5)
            img.save(self.images_dir / f"{i}.jpg", "JPEG")

        self.questions = [
            {"question_number": "1.1", "question_text": "Q1", "marking_scheme": "Criteria 1", "marks": 2},
            {"question_number": "1.2", "question_text": "Q2", "marking_scheme": "Criteria 2", "marks": 3},
        ]
        self.boxes = {
            "ID": (0, {"x": 10, "y": 10, "width": 50, "height": 30, "label": "ID"}),
            "CLASS": (0, {"x": 70, "y": 10, "width": 50, "height": 30, "label": "CLASS"}),
            "NAME": (0, {"x": 130, "y": 10, "width": 50, "height": 30, "label": "NAME"}),
            "1.1": (0, {"x": 10, "y": 50, "width": 100, "height": 50, "label": "1.1"}),
            "1.2": (0, {"x": 10, "y": 110, "width": 100, "height": 50, "label": "1.2"}),
        }
        self.summary = {"students": 2}
        self.stride = 1
        self.models = {"ocr": "flash", "grading": "flash", "moderation": "argon", "batch_grading": "argon"}
        self.metadata_fields = ["ID", "CLASS", "NAME"]

    def test_qwen_batch_and_moderation_use_supported_output_bound_through_strands(self):
        import yaml
        from handwriting_grader.grading import BedrockGrader
        from bedrock_test_support import ENDPOINT, converse_response, image_bytes, manual_test_prices, sdk_boundary

        model = "qwen.qwen3-vl-235b-a22b"
        models = dict.fromkeys(("batch_grading", "grading", "moderation"), model)
        config = self.root / "prices.yaml"
        config.write_text(yaml.safe_dump(manual_test_prices({
            "amazon_bedrock": {"region": "us-east-1"}, "models": models,
        })))
        grade = {
            "script_index": 0, "answer": "Synthetic", "mark": 1, "similarity_score": 0.5,
            "reasoning": "Synthetic", "moderator_flag": False, "moderator_note": "",
        }
        responses = [
            converse_response(json.dumps({"grades": [grade]})),
            converse_response(json.dumps({"items": [{
                "script_index": 0, "moderated_mark": 1, "flag": False, "note": "",
            }]})),
        ]
        with sdk_boundary(responses) as boundary, \
                BedrockGrader(models, ENDPOINT, "converse", pricing_config=config) as provider:
            grades = provider.grade_question_batch(
                self.questions[0], [{"script_index": 0, "image": image_bytes()}],
            )
            result = provider.moderate(self.questions[0], [grade.model_dump() for grade in grades.grades])
            self.assertEqual(result[0]["moderated_mark"], 1)
            self.assertEqual([request["inferenceConfig"]["maxTokens"] for request in boundary.requests],
                             [8192, 8192])

    def test_all_native_metadata_chunks_finish_before_answers_and_invalid_last_chunk_blocks(self):
        expected = [f"{si:03d}" for si in range(18)]
        for invalid in (False, True):
            with self.subTest(invalid=invalid):
                extracted = []
                answer_crops = []

                class Provider(FakeBatchProvider):
                    def ocr_metadata_batch(self, items, fields, roster_list=None):
                        indices = [item["script_index"] for item in items]
                        extracted.append(indices)
                        return MetadataBatchResponse(students=[
                            StudentMetadataItem(
                                script_index=si, id_ocr="" if invalid and si == 17 else expected[17 - si],
                                class_ocr="A", name_ocr="Synthetic",
                            ) for si in indices
                        ])

                provider = Provider({}, "", "")
                results = {"version": 1, "checkpoint_version": 1, "completed": False,
                           "scripts": [], "marks": [], "moderated_questions": []}

                def crop(path, box):
                    if box["label"] not in self.metadata_fields:
                        self.assertEqual(extracted, [list(range(6)), list(range(6, 12)), list(range(12, 18))])
                        answer_crops.append(path.name)
                    return b"image"

                def run():
                    continue_grading(
                        self.root, results, self.questions, self.boxes, {"students": 18}, 1,
                        self.models, "endpoint", "v1", lambda *args: provider, [],
                        self.root / "cache", self.metadata_fields, lambda: None, expected_ids=expected,
                    )

                with patch("handwriting_grader.grading.crop_image", side_effect=crop), \
                     patch("handwriting_grader.local_filter.is_blank_cell", return_value=False):
                    if invalid:
                        with self.assertRaisesRegex(StudentIDCheckFailed, r"PDF page 18 \(Script #18\)"):
                            run()
                    else:
                        run()
                self.assertEqual(extracted, [list(range(6)), list(range(6, 12)), list(range(12, 18))])
                self.assertEqual(len(answer_crops), 0 if invalid else 36)
                self.assertEqual(len(provider.batch_calls), 0 if invalid else 2)

    def test_id_diagnostics_keep_exact_page_mapping_and_case_and_leading_zeroes(self):
        scripts = [{"script_index": 0, "id_ocr": " 00Ab "}, {"script_index": 1, "id_ocr": "00ab"}]
        boxes = {**self.boxes, "ID": (1, self.boxes["ID"][1])}
        with self.assertRaisesRegex(StudentIDCheckFailed, r"PDF page 5 \(Script #2\)"):
            check_student_ids(self.root, scripts, {"00Ab", "002"}, 2, boxes, 3)
        report = json.loads((self.root / "id-check.json").read_text())
        self.assertEqual([issue["pdf_page"] for issue in report["issues"]], [5])
        self.assertEqual(report["missing_roster_ids"], ["002"])
        scripts[1]["id_ocr"] = "002"
        check_student_ids(self.root, scripts, {"00Ab", "002"}, 2, boxes, 3)
        self.assertTrue(json.loads((self.root / "id-check.json").read_text())["passed"])

    def test_failed_batch_retry_recomputes_ids_before_provider_or_answer_crops(self):
        from unittest.mock import Mock
        target = self.root / "grading"
        target.mkdir()
        config = {"exam": {"output_dir": str(self.root)}, "layout": {"pages_per_student": 1}}
        manifest = {"grading_mode": "batch", "models": self.models, "endpoint": "endpoint", "api_version": "v1"}
        results = {
            "version": 1, "checkpoint_version": 1, "completed": False,
            "scripts": [{"script_index": 0, "id_ocr": "001"}, {"script_index": 1, "id_ocr": "001"}],
            "moderated_questions": ["1.1"],
            "marks": [{"script_index": si, "question": "1.1", "page_image": f"images/{si}.jpg",
                       "raw_mark": None, "grading_failed": True} for si in range(2)],
        }
        atomic_json(target / "results.json", results)
        atomic_json(target / "id-check.json", {"passed": True})
        factory = Mock(side_effect=AssertionError("No provider before current ID check"))
        with patch("handwriting_grader.grade_review.verify_grading_run",
                   return_value=(target, manifest, results, self.questions)), \
             patch("handwriting_grader.attendance.present_roster", return_value={"001", "002"}), \
             patch("handwriting_grader.grading.approved_inputs",
                   return_value=(self.questions, None, None, self.boxes)), \
             patch("handwriting_grader.grading.attendance_guard", return_value=lambda: None), \
             patch("handwriting_grader.grading.crop_image") as crop:
            with self.assertRaises(StudentIDCheckFailed):
                retry_failed_question_batches(
                    config, self.root, self.root / "exam.yaml", self.summary,
                    file_hash(target / "results.json"), factory,
                )
        factory.assert_not_called()
        crop.assert_not_called()
        self.assertFalse(json.loads((target / "id-check.json").read_text())["passed"])

    def test_metadata_batches_respect_image_limit_and_cover_all_scripts(self):
        class MetadataProvider:
            def __init__(self):
                self.batch_sizes = []

            def ocr_metadata_batch(self, items, **kwargs):
                self.batch_sizes.append(sum(len(item["crops"]) for item in items))
                return MetadataBatchResponse(students=[
                    StudentMetadataItem(script_index=item["script_index"])
                    for item in items
                ])

        provider = MetadataProvider()
        with patch("handwriting_grader.grading.crop_image", return_value=b"image"):
            result = batch_extract_metadata(
                provider, list(range(58)), self.metadata_fields, self.boxes, 2,
                self.images_dir, tracker=TelemetryTracker(),
            )
        self.assertEqual(provider.batch_sizes, [18] * 9 + [12])
        self.assertEqual(set(result), set(range(58)))

    def test_metadata_batch_failure_surfaces_without_extra_ocr_requests(self):
        class FailingProvider:
            def ocr_metadata_batch(self, items, **kwargs):
                raise ValueError("simulated provider failure")

            def ocr(self, *args, **kwargs):
                raise AssertionError("Unexpected fallback request")

        with patch("handwriting_grader.grading.crop_image", return_value=b"image"):
            with self.assertRaisesRegex(RuntimeError, "ValueError.*simulated provider failure"):
                batch_extract_metadata(
                    FailingProvider(), [0], self.metadata_fields, self.boxes, 2,
                    self.images_dir, tracker=TelemetryTracker(),
                )

    def test_metadata_resume_does_not_repeat_completed_batches(self):
        calls = []

        class MetadataProvider(FakeItemOnlyProvider):
            fail_last = True

            def ocr_metadata_batch(self, items, **kwargs):
                indices = [item["script_index"] for item in items]
                calls.append(indices)
                if self.fail_last and indices[0] == 12:
                    raise ValueError("synthetic metadata failure")
                return MetadataBatchResponse(students=[
                    StudentMetadataItem(script_index=index, id_ocr=str(index), class_ocr="A", name_ocr="Name")
                    for index in indices
                ])

        results = {"version": 1, "checkpoint_version": 1, "completed": False,
                   "scripts": [], "marks": [], "moderated_questions": []}
        atomic_json(self.root / "results.json", results)
        provider = MetadataProvider({}, "endpoint", "v1")

        def run(checkpoint):
            continue_grading(
                self.root, checkpoint, [], self.boxes, {"students": 18}, self.stride,
                self.models, "endpoint", "v1", lambda *args: provider,
                [], self.root / "cache", self.metadata_fields, lambda: None,
            )

        with patch("handwriting_grader.grading.crop_image", return_value=b"image"):
            with self.assertRaisesRegex(RuntimeError, "synthetic metadata failure"):
                run(results)
            saved = json.loads((self.root / "results.json").read_text())
            self.assertEqual([row["script_index"] for row in saved["scripts"]], list(range(12)))
            provider.fail_last = False
            run(saved)
        self.assertEqual(calls, [list(range(6)), list(range(6, 12)), list(range(12, 18)), list(range(12, 18))])
        saved = json.loads((self.root / "results.json").read_text())
        self.assertEqual([row["script_index"] for row in saved["scripts"]], list(range(18)))

    def test_metadata_resume_preserves_completed_single_script_fallback(self):
        class MetadataProvider(FakeItemOnlyProvider):
            def __init__(self):
                super().__init__({}, "endpoint", "v1")
                self.ocr_calls = []

            def ocr(self, image, field):
                self.ocr_calls.append((image, field))
                return field

        provider = MetadataProvider()
        results = {"version": 1, "checkpoint_version": 1, "completed": False,
                   "scripts": [], "marks": [], "moderated_questions": []}
        atomic_json(self.root / "results.json", results)
        fail = [True]

        def crop(path, box):
            if path.name == "1.jpg" and fail[0]:
                raise OSError("synthetic crop failure")
            return path.name.encode()

        def run(checkpoint):
            continue_grading(
                self.root, checkpoint, [], self.boxes, self.summary, self.stride,
                self.models, "endpoint", "v1", lambda *args: provider,
                [], self.root / "cache", self.metadata_fields, lambda: None,
            )

        with patch("handwriting_grader.grading.crop_image", side_effect=crop):
            with self.assertRaisesRegex(OSError, "synthetic crop failure"):
                run(results)
            saved = json.loads((self.root / "results.json").read_text())
            self.assertEqual([row["script_index"] for row in saved["scripts"]], [0])
            fail[0] = False
            run(saved)
        self.assertEqual([image for image, _ in provider.ocr_calls],
                         [b"0.jpg"] * 3 + [b"1.jpg"] * 3)

    def test_metadata_rejects_missing_or_duplicate_script_results(self):
        class IncompleteProvider:
            def ocr_metadata_batch(self, items, **kwargs):
                return MetadataBatchResponse(students=[
                    StudentMetadataItem(script_index=items[0]["script_index"]),
                    StudentMetadataItem(script_index=items[0]["script_index"]),
                ])

        with patch("handwriting_grader.grading.crop_image", return_value=b"image"):
            with self.assertRaisesRegex(ValueError, "exactly once"):
                batch_extract_metadata(
                    IncompleteProvider(), [0, 1], self.metadata_fields, self.boxes,
                    2, self.images_dir,
                )

    def test_batch_mode_grades_all_questions_and_sets_fields(self):
        results = {"version": 1, "checkpoint_version": 1, "completed": False, "scripts": [], "marks": [], "moderated_questions": []}
        atomic_json(self.root / "results.json", results)

        provider_inst = None
        def provider_factory(models, endpoint, api_version):
            nonlocal provider_inst
            provider_inst = FakeBatchProvider(models, endpoint, api_version)
            return provider_inst

        continue_grading(
            self.root, results, self.questions, self.boxes, self.summary, self.stride,
            self.models, "endpoint", "api_version", provider_factory,
            [], self.root / "cache", self.metadata_fields, lambda: None,
            mode="batch", batch_concurrency=2,
        )

        saved = json.loads((self.root / "results.json").read_text())
        self.assertEqual(len(saved["scripts"]), 2)
        self.assertEqual(len(saved["marks"]), 4)  # 2 questions * 2 scripts
        self.assertEqual(len(saved["moderated_questions"]), 2)

        # Batch provider was called once per question (2 questions = 2 batch calls)
        self.assertEqual(len(provider_inst.batch_calls), 2)
        self.assertEqual(len(provider_inst.item_calls), 0)

        # Verify mark contents
        m0 = next(m for m in saved["marks"] if m["question"] == "1.1" and m["script_index"] == 0)
        self.assertEqual(m0["raw_mark"], 2.0)
        self.assertEqual(m0["moderated_mark"], 2.0)
        self.assertFalse(m0["moderator_flag"])
        self.assertFalse(m0["grading_failed"])

        m1 = next(m for m in saved["marks"] if m["question"] == "1.1" and m["script_index"] == 1)
        self.assertTrue(m1["moderator_flag"])
        self.assertEqual(m1["moderator_note"], "Review script 1")

    def test_batch_mode_handles_blank_cell_locally_without_ai(self):
        # Make script 1's question 1.1 box pure white
        white_img = Image.new("RGB", (300, 300), "white")
        white_img.save(self.images_dir / "1.jpg", "JPEG")

        results = {"version": 1, "checkpoint_version": 1, "completed": False, "scripts": [], "marks": [], "moderated_questions": []}
        atomic_json(self.root / "results.json", results)

        provider_inst = None
        def provider_factory(models, endpoint, api_version):
            nonlocal provider_inst
            provider_inst = FakeBatchProvider(models, endpoint, api_version)
            return provider_inst

        continue_grading(
            self.root, results, self.questions, self.boxes, self.summary, self.stride,
            self.models, "endpoint", "api_version", provider_factory,
            [], self.root / "cache", self.metadata_fields, lambda: None,
            mode="batch", batch_concurrency=1,
        )

        saved = json.loads((self.root / "results.json").read_text())
        m1_blank = next(m for m in saved["marks"] if m["question"] == "1.1" and m["script_index"] == 1)
        self.assertEqual(m1_blank["raw_mark"], 0)
        self.assertEqual(m1_blank["moderated_mark"], 0)
        self.assertEqual(m1_blank["reasoning"], "Blank answer (local filter).")
        self.assertFalse(m1_blank["moderator_flag"])

        # Script 0 was non-blank, so batch_calls for Q1.1 had length 1 (script 1 omitted from AI call!)
        q1_batch = next(call for call in provider_inst.batch_calls if call[0] == "1.1")
        self.assertEqual(q1_batch[1], 1)

    def test_batch_failure_preserves_details_and_stops_later_questions(self):
        class FailingBatchProvider(FakeBatchProvider):
            def grade_question_batch(self, question, script_items):
                self.batch_calls.append(question["question_number"])
                raise ValueError("provider diagnostic")

        provider = FailingBatchProvider({}, "endpoint", "v1")
        results = {"version": 1, "checkpoint_version": 1, "completed": False,
                   "scripts": [], "marks": [], "moderated_questions": []}
        atomic_json(self.root / "results.json", results)
        with self.assertRaisesRegex(RuntimeError, r"1\.1.*ValueError.*provider diagnostic"):
            continue_grading(
                self.root, results, self.questions, self.boxes, self.summary, self.stride,
                self.models, "endpoint", "api_version", lambda *args: provider,
                [], self.root / "cache", self.metadata_fields, lambda: None,
                mode="batch", batch_concurrency=1,
            )
        saved = json.loads((self.root / "results.json").read_text())
        self.assertEqual(provider.batch_calls, ["1.1"])
        self.assertFalse(saved["completed"])
        self.assertEqual(len(saved["marks"]), 2)
        self.assertTrue(all(mark["grading_failed"] for mark in saved["marks"]))
        self.assertTrue(all(mark["grading_error_detail"] == "provider diagnostic" for mark in saved["marks"]))

    def test_opt_in_continues_after_image_policy_block_without_retrying(self):
        class PolicyBlockProvider(FakeBatchProvider):
            def grade_question_batch(self, question, items):
                if question["question_number"] == "1.1":
                    self.batch_calls.append(("1.1", len(items)))
                    raise BedrockIncompleteResponse("content_filtered", "content policy violation")
                return super().grade_question_batch(question, items)

        provider = PolicyBlockProvider({}, "", "")
        results = {"version": 1, "checkpoint_version": 1, "completed": False,
                   "scripts": [], "marks": [], "moderated_questions": []}
        atomic_json(self.root / "results.json", results)
        continue_grading(
            self.root, results, self.questions, self.boxes, self.summary, self.stride,
            self.models, "endpoint", "api_version", lambda *args: provider,
            [], self.root / "cache", self.metadata_fields, lambda: None,
            mode="batch", batch_concurrency=1, continue_on_image_policy_block=True,
        )
        self.assertEqual(provider.batch_calls, [("1.1", 2), ("1.2", 2)])
        blocked = [row for row in results["marks"] if row["question"] == "1.1"]
        self.assertTrue(all(row["grading_failed"] and row["image_policy_block"] for row in blocked))
        self.assertTrue(all(row["raw_mark"] is None and row["moderated_mark"] is None for row in blocked))
        self.assertTrue(all(row["moderator_flag"] and row["moderator_note"] == "image_policy_block" for row in blocked))
        self.assertTrue(all(not row["grading_failed"] for row in results["marks"] if row["question"] == "1.2"))

    def test_image_policy_block_stops_by_default(self):
        class PolicyBlockProvider(FakeBatchProvider):
            def grade_question_batch(self, question, items):
                self.batch_calls.append(question["question_number"])
                raise BedrockIncompleteResponse("content_filtered", "content policy violation")

        provider = PolicyBlockProvider({}, "", "")
        results = {"version": 1, "checkpoint_version": 1, "completed": False,
                   "scripts": [], "marks": [], "moderated_questions": []}
        atomic_json(self.root / "results.json", results)
        with self.assertRaisesRegex(RuntimeError, "content policy violation"):
            continue_grading(
                self.root, results, self.questions, self.boxes, self.summary, self.stride,
                self.models, "endpoint", "api_version", lambda *args: provider,
                [], self.root / "cache", self.metadata_fields, lambda: None,
                mode="batch", batch_concurrency=1,
            )
        self.assertEqual(provider.batch_calls, ["1.1"])
        self.assertTrue(all(row["grading_failed"] and row["raw_mark"] is None for row in results["marks"]))

    def test_opt_in_still_stops_on_other_bad_requests(self):
        class OtherBadRequest(FakeBatchProvider):
            def grade_question_batch(self, question, items):
                self.batch_calls.append(question["question_number"])
                raise ValueError("Invalid image format.")

        provider = OtherBadRequest({}, "", "")
        results = {"version": 1, "checkpoint_version": 1, "completed": False,
                   "scripts": [], "marks": [], "moderated_questions": []}
        atomic_json(self.root / "results.json", results)
        with self.assertRaisesRegex(RuntimeError, "Invalid image format"):
            continue_grading(
                self.root, results, self.questions, self.boxes, self.summary, self.stride,
                self.models, "endpoint", "api_version", lambda *args: provider,
                [], self.root / "cache", self.metadata_fields, lambda: None,
                mode="batch", batch_concurrency=1, continue_on_image_policy_block=True,
            )
        self.assertEqual(provider.batch_calls, ["1.1"])

    def test_opt_in_still_stops_on_other_errors(self):
        class OtherFailure(FakeBatchProvider):
            def grade_question_batch(self, question, items):
                self.batch_calls.append(question["question_number"])
                raise ValueError("response validation failed")

        provider = OtherFailure({}, "", "")
        results = {"version": 1, "checkpoint_version": 1, "completed": False,
                   "scripts": [], "marks": [], "moderated_questions": []}
        atomic_json(self.root / "results.json", results)
        with self.assertRaisesRegex(RuntimeError, "response validation failed"):
            continue_grading(
                self.root, results, self.questions, self.boxes, self.summary, self.stride,
                self.models, "endpoint", "api_version", lambda *args: provider,
                [], self.root / "cache", self.metadata_fields, lambda: None,
                mode="batch", batch_concurrency=1, continue_on_image_policy_block=True,
            )
        self.assertEqual(provider.batch_calls, ["1.1"])

    def test_fallback_to_item_when_provider_lacks_batch_method(self):
        results = {"version": 1, "checkpoint_version": 1, "completed": False, "scripts": [], "marks": [], "moderated_questions": []}
        atomic_json(self.root / "results.json", results)

        provider_inst = None
        def provider_factory(models, endpoint, api_version):
            nonlocal provider_inst
            provider_inst = FakeItemOnlyProvider(models, endpoint, api_version)
            return provider_inst

        continue_grading(
            self.root, results, self.questions, self.boxes, self.summary, self.stride,
            self.models, "endpoint", "api_version", provider_factory,
            [], self.root / "cache", self.metadata_fields, lambda: None,
            mode="batch", batch_concurrency=1,
        )

        saved = json.loads((self.root / "results.json").read_text())
        self.assertEqual(len(saved["marks"]), 4)
        # item provider was called for each script and question
        self.assertEqual(len(provider_inst.item_calls), 4)
        self.assertEqual(len(provider_inst.mod_calls), 2)

    def test_structured_output_schema_validation(self):
        valid_data = {
            "grades": [
                {
                    "script_index": 0,
                    "answer": "Answer 0",
                    "mark": 2.5,
                    "similarity_score": 0.8,
                    "reasoning": "Good",
                    "moderator_flag": False,
                    "moderator_note": "",
                }
            ]
        }
        resp = QuestionBatchGradeResponse.model_validate(valid_data)
        self.assertEqual(len(resp.grades), 1)
        self.assertEqual(resp.grades[0].mark, 2.5)

        # Missing required field
        invalid_data = {"grades": [{"script_index": 0}]}
        with self.assertRaises(Exception):
            QuestionBatchGradeResponse.model_validate(invalid_data)

    def test_failed_question_retry_preserves_checkpoint_and_stops_on_error(self):
        target = self.root / "grading"
        target.mkdir()
        config = {"exam": {"output_dir": str(self.root)}, "layout": {"pages_per_student": 1}}
        manifest = {"grading_mode": "batch", "models": self.models, "endpoint": "endpoint", "api_version": "v1"}
        results = {
            "version": 1, "checkpoint_version": 1, "completed": False,
            "scripts": [{"script_index": 0, "id_ocr": "001"}, {"script_index": 1, "id_ocr": "002"}],
            "moderated_questions": ["1.1", "1.2"],
            "marks": [
                {"script_index": si, "question": q["question_number"], "page_image": f"images/{si}.jpg",
                 "raw_mark": None if si == 0 else 1, "grading_failed": si == 0}
                for q in self.questions for si in range(2)
            ],
        }
        atomic_json(target / "results.json", results)

        def verify(*args, **kwargs):
            return target, manifest, json.loads((target / "results.json").read_text()), self.questions

        class FailFirst(FakeBatchProvider):
            def grade_question_batch(self, question, items):
                self.batch_calls.append(question["question_number"])
                raise ValueError("policy blocked")

        provider = FailFirst({}, "", "")
        with patch("handwriting_grader.grade_review.verify_grading_run", side_effect=verify), \
             patch("handwriting_grader.attendance.present_roster", return_value={"001", "002"}), \
             patch("handwriting_grader.grading.approved_inputs", return_value=(self.questions, None, None, self.boxes)), \
             patch("handwriting_grader.grading.attendance_guard", return_value=lambda: None), \
             patch("handwriting_grader.grading.crop_image", return_value=b"image"):
            info = inspect_failed_question_batches(config, self.root, self.root / "exam.yaml", self.summary)
            self.assertEqual(info["requests"], 2)
            with self.assertRaisesRegex(RuntimeError, r"1\.1.*policy blocked"):
                retry_failed_question_batches(config, self.root, self.root / "exam.yaml", self.summary,
                                              info["checkpoint_hash"], lambda *args: provider)
        self.assertEqual(provider.batch_calls, ["1.1"])
        self.assertEqual(json.loads((target / "results.json").read_text()), results)
        backup = next((target / "retry-history").iterdir())
        self.assertEqual(json.loads((backup / "results.json").read_text()), results)
        self.assertEqual(json.loads((backup / "failure.json").read_text())["question"], "1.1")
        provider = FakeBatchProvider({}, "", "")
        with patch("handwriting_grader.grade_review.verify_grading_run", side_effect=verify), \
             patch("handwriting_grader.attendance.present_roster", return_value={"001", "002"}), \
             patch("handwriting_grader.grading.approved_inputs", return_value=(self.questions, None, None, self.boxes)), \
             patch("handwriting_grader.grading.attendance_guard", return_value=lambda: None), \
             patch("handwriting_grader.grading.crop_image", return_value=b"image"):
            info = inspect_failed_question_batches(
                config, self.root, self.root / "exam.yaml", self.summary, exclude_questions=["1.1"],
            )
            self.assertEqual(info["requests"], 1)
            retry_failed_question_batches(
                config, self.root, self.root / "exam.yaml", self.summary,
                info["checkpoint_hash"], lambda *args: provider, exclude_questions=["1.1"],
            )
        saved = json.loads((target / "results.json").read_text())
        self.assertEqual(provider.batch_calls, [("1.2", 1)])
        self.assertEqual(saved["marks"][:2], results["marks"][:2])
        self.assertFalse(saved["marks"][2]["grading_failed"])
        self.assertFalse(saved["completed"])

    def test_failed_question_retry_updates_only_failures_without_completing_run(self):
        target = self.root / "grading"
        target.mkdir()
        config = {"exam": {"output_dir": str(self.root)}, "layout": {"pages_per_student": 1}}
        manifest = {"grading_mode": "batch", "models": self.models, "endpoint": "endpoint", "api_version": "v1"}
        results = {
            "version": 1, "checkpoint_version": 1, "completed": False,
            "scripts": [{"script_index": 0, "id_ocr": "001"}, {"script_index": 1, "id_ocr": "002"}],
            "moderated_questions": ["1.1"],
            "marks": [
                {"script_index": 0, "question": "1.1", "page_image": "images/0.jpg",
                 "raw_mark": None, "grading_failed": True, "grading_error_detail": "old"},
                {"script_index": 1, "question": "1.1", "page_image": "images/1.jpg",
                 "raw_mark": 1, "grading_failed": False, "answer": "preserve"},
            ],
        }
        atomic_json(target / "results.json", results)

        def verify(*args, **kwargs):
            return target, manifest, json.loads((target / "results.json").read_text()), self.questions

        provider = FakeBatchProvider({}, "", "")
        with patch("handwriting_grader.grade_review.verify_grading_run", side_effect=verify), \
             patch("handwriting_grader.attendance.present_roster", return_value={"001", "002"}), \
             patch("handwriting_grader.grading.approved_inputs", return_value=(self.questions, None, None, self.boxes)), \
             patch("handwriting_grader.grading.attendance_guard", return_value=lambda: None), \
             patch("handwriting_grader.grading.crop_image", return_value=b"image"):
            retry_failed_question_batches(config, self.root, self.root / "exam.yaml", self.summary,
                                          file_hash(target / "results.json"), lambda *args: provider)
        saved = json.loads((target / "results.json").read_text())
        self.assertEqual(provider.batch_calls, [("1.1", 1)])
        self.assertEqual(provider.item_calls, [])
        self.assertEqual(saved["marks"][1], results["marks"][1])
        self.assertEqual(saved["marks"][0]["raw_mark"], 2.0)
        self.assertFalse(saved["marks"][0]["grading_failed"])
        self.assertNotIn("grading_error_detail", saved["marks"][0])
        self.assertFalse(saved["completed"])

    def test_offline_failed_review_export_is_separate_and_grouped(self):
        target = self.root / "grading"
        target.mkdir()
        config = {"exam": {"output_dir": str(self.root)}, "layout": {"pages_per_student": 1}}
        manifest = {"grading_mode": "batch", "annotations_sha256": "annotations", "rubric_sha256": "rubric"}
        results = {
            "version": 1, "checkpoint_version": 1, "completed": False,
            "scripts": [{"script_index": 0}, {"script_index": 1}],
            "moderated_questions": ["1.1", "1.2"],
            "marks": [
                {"script_index": si, "question": q["question_number"], "page_image": f"images/{si}.jpg",
                 "raw_mark": None if si == 0 else 1, "grading_failed": si == 0}
                for q in reversed(self.questions) for si in range(2)
            ],
        }
        atomic_json(target / "results.json", results)
        digest = file_hash(target / "results.json")

        def verify(*args, **kwargs):
            return target, manifest, json.loads((target / "results.json").read_text()), self.questions

        output = self.root / "manual-review"
        with patch("handwriting_grader.grade_review.verify_grading_run", side_effect=verify), \
             patch("handwriting_grader.grading.approved_inputs", return_value=(self.questions, None, None, self.boxes)), \
             patch("handwriting_grader.grading.crop_image", return_value=b"synthetic crop"):
            export_failed_review(config, self.root, self.root / "exam.yaml", self.summary, output)
            with self.assertRaises(FileExistsError):
                export_failed_review(config, self.root, self.root / "exam.yaml", self.summary, output)
        self.assertEqual(file_hash(target / "results.json"), digest)
        self.assertEqual(len(list((output / "crops").glob("*.png"))), 2)
        workbook = load_workbook(output / "review.xlsx")
        try:
            sheet = workbook["Failed answers"]
            self.assertEqual(sheet["A2"].value, "1.1")
            self.assertEqual(sheet["A3"].value, "1.2")
            self.assertEqual(sheet["D2"].hyperlink.target, "crops\\crop-0001.png")
            self.assertIsNone(sheet["H2"].value)
        finally:
            workbook.close()
        self.assertEqual(json.loads((output / "manifest.json").read_text())["failed_answers"], 2)


if __name__ == "__main__":
    unittest.main()
