"""Exam preflight and local region review."""

import argparse
import json
import subprocess
import sys
from pathlib import Path

import yaml
from openpyxl import load_workbook
from pypdf import PdfReader


from .telemetry import TelemetryTracker, set_active_tracker, get_active_tracker


def _failure_detail(exc):
    from .grading import StudentIDCheckFailed
    if isinstance(exc, StudentIDCheckFailed):
        return str(exc)
    return " ".join(str(exc).split())[:2000] or "No provider error detail was available"


def _report_failed_marks(target):
    with (target / "results.json").open(encoding="utf-8") as file:
        results = json.load(file)
    failures = [row for row in results["marks"] if row.get("grading_failed")]
    if failures:
        questions = sorted({str(row["question"]) for row in failures})
        print(f"Manual review required: {len(failures)} failed answers across "
              f"{', '.join(questions)}; these are not zero marks.", file=sys.stderr)


def load_config(path):
    with path.open(encoding="utf-8") as file:
        config = yaml.safe_load(file)
    if not isinstance(config, dict):
        raise ValueError("Exam configuration must be a YAML mapping")
    return config


def check_exam(config, config_dir):
    errors = []
    summary = {}
    exam = config.get("exam")
    layout = config.get("layout")
    if not isinstance(exam, dict) or not isinstance(layout, dict):
        return ["exam and layout must be mappings"], summary

    def required_text(section, key):
        value = section.get(key)
        if not isinstance(value, str) or not value.strip():
            errors.append(f"{key} must be provided")
            return None
        return value.strip()

    name = required_text(exam, "name")
    sheet = required_text(exam, "roster_sheet")
    paths = {}
    for key in ("roster", "scanned_pdf", "marking_scheme", "output_dir"):
        value = required_text(exam, key)
        if value:
            path = Path(value).expanduser()
            paths[key] = (config_dir / path).resolve()
            if key != "output_dir" and not paths[key].is_file():
                errors.append(f"{key} is not a readable file")
    output = paths.get("output_dir")
    if output and output.exists() and not output.is_dir():
        errors.append("output_dir exists but is not a directory")
    if output and any(
        p == output or output in p.parents for key, p in paths.items() if key != "output_dir"
    ):
        errors.append("output_dir contains an input file; choose a separate output directory")

    pages = layout.get("pages_per_student")
    if isinstance(pages, bool) or not isinstance(pages, int) or pages <= 0:
        errors.append("pages_per_student must be a positive integer")
        pages = None
    if layout.get("same_layout_for_all") is not True:
        errors.append("same_layout_for_all must be confirmed true; mixed layouts are not supported")

    roster_count = None
    roster = paths.get("roster")
    if roster and roster.is_file() and sheet:
        try:
            workbook = load_workbook(roster, read_only=True, data_only=True)
            try:
                if sheet not in workbook.sheetnames:
                    errors.append("roster_sheet does not exist in the workbook")
                else:
                    rows = workbook[sheet].iter_rows(values_only=True)
                    header = next(rows, ())
                    names = [str(x).strip().upper() if x is not None else "" for x in header]
                    required = ("ID", "NAME", "CLASS")
                    if any(names.count(column) != 1 for column in required):
                        errors.append("roster must contain exactly one ID, NAME and CLASS column")
                    else:
                        columns = [names.index(column) for column in required]
                        ids = set()
                        roster_count = 0
                        for row in rows:
                            if not any(value is not None and str(value).strip() for value in row):
                                continue
                            values = [row[index] if index < len(row) else None for index in columns]
                            if any(value is None or not str(value).strip() for value in values):
                                errors.append("roster contains a row with an empty ID, NAME or CLASS")
                                continue
                            student_id = str(values[0]).strip()
                            if student_id in ids:
                                errors.append("roster contains duplicate IDs")
                            ids.add(student_id)
                            roster_count += 1
                        if not roster_count:
                            errors.append("roster contains no complete student rows")
            finally:
                workbook.close()
        except Exception as exc:
            errors.append(f"cannot read roster: {type(exc).__name__}")

    absent_count = 0
    if exam.get("attendance") is not None:
        try:
            from .attendance import attendance_rows

            _, statuses = attendance_rows(config, config_dir)
            roster_count = sum(status == "present" for status in statuses.values())
            absent_count = sum(status == "absent" for status in statuses.values())
        except (OSError, ValueError, KeyError) as exc:
            errors.append(f"attendance: {exc}")
            roster_count = None

    pdf_count = None
    pdf = paths.get("scanned_pdf")
    if pdf and pdf.is_file():
        try:
            pdf_count = len(PdfReader(pdf).pages)
            if not pdf_count:
                errors.append("scanned_pdf contains no pages")
        except Exception as exc:
            errors.append(f"cannot read scanned_pdf: {type(exc).__name__}")
    if roster_count and pdf_count is not None and pages and pdf_count != roster_count * pages:
        errors.append("PDF page count does not equal roster count times pages_per_student")
    summary.update(exam=name, students=roster_count, absent=absent_count,
                   pdf_pages=pdf_count, pages_per_student=pages)
    return errors, summary


def check_rubric_inputs(config, config_dir):
    exam = config.get("exam")
    if not isinstance(exam, dict):
        return ["exam must be a mapping"], {}
    errors = []
    paths = {}
    for key in ("name", "marking_scheme", "output_dir"):
        value = exam.get(key)
        if not isinstance(value, str) or not value.strip():
            errors.append(f"{key} must be provided")
        elif key != "name":
            paths[key] = (config_dir / Path(value.strip()).expanduser()).resolve()
    source = paths.get("marking_scheme")
    output = paths.get("output_dir")
    if source and not source.is_file():
        errors.append("marking_scheme is not a readable file")
    if output and output.exists() and not output.is_dir():
        errors.append("output_dir exists but is not a directory")
    if source and output and (source == output or output in source.parents):
        errors.append("output_dir contains the marking scheme; choose a separate output directory")
    return errors, paths


def build_parser():
    parser = argparse.ArgumentParser(description="Prepare a handwriting grading run.")
    commands = parser.add_subparsers(dest="command", required=True)
    preflight = commands.add_parser("preflight", help="Check exam inputs without making changes")
    preflight.add_argument("--exam", required=True, type=Path, help="Path to exam YAML")
    capabilities = commands.add_parser("capabilities", help="Describe actual CLI commands and required flags without executing them")
    capabilities.add_argument("--json", action="store_true")
    guard = commands.add_parser("guard-tool", help="Read a Copilot hook event on stdin; opt-in skill-execution policy")
    guard.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[2])
    lookup = commands.add_parser("lookup-prices", help="Read official AWS pricing with boto3 into new private evidence; never approve rates")
    lookup.add_argument("--model-config", type=Path, required=True)
    lookup.add_argument("--output", type=Path, required=True)
    plan = commands.add_parser("workflow-plan", help="Inspect current gates, explicit choices and supported next steps offline")
    plan.add_argument("--exam", type=Path, required=True)
    plan.add_argument("--run")
    plan.add_argument("--json", action="store_true")
    choice = commands.add_parser("record-choice", help="Record an explicitly confirmed option decision, not approval or paid consent")
    choice.add_argument("--exam", type=Path, required=True)
    choice.add_argument("--run")
    choice.add_argument("--option", required=True)
    choice.add_argument("--selection", required=True)
    choice.add_argument("--reason", required=True)
    choice.add_argument("--confirm-choice", action="store_true")
    index = commands.add_parser("build-index", help="Refresh only the private managed index section from current evidence and recorded choices")
    index.add_argument("--exam", type=Path, required=True)
    index.add_argument("--run")
    content = commands.add_parser("prepare-infographic-content", help="Create an incomplete, approval-bound teaching-content scaffold offline")
    content.add_argument("--exam", type=Path, required=True)
    content.add_argument("--run")
    content.add_argument("--output", type=Path, required=True)
    attendance_prepare = commands.add_parser("prepare-attendance", help="Prepare a private attendance review")
    attendance_prepare.add_argument("--exam", required=True, type=Path, help="Path to exam YAML")
    attendance_approve = commands.add_parser("approve-attendance", help="Approve the reviewed attendance list")
    attendance_approve.add_argument("--exam", required=True, type=Path, help="Path to exam YAML")
    attendance_approve.add_argument("--confirm-reviewed", action="store_true", help="Confirm attendance review")
    answer_sheets = commands.add_parser("answer-sheets", help="Generate personalized printable answer sheets")
    answer_sheets.add_argument("--exam", required=True, type=Path, help="Path to exam YAML")
    prepare = commands.add_parser("prepare-regions", help="Render page layouts for manual review")
    prepare.add_argument("--exam", required=True, type=Path, help="Path to exam YAML")
    review = commands.add_parser("review-regions", help="Start a local browser-based region editor")
    review.add_argument("--exam", required=True, type=Path, help="Path to exam YAML")
    review.add_argument("--port", type=int, default=0, help="Local port (default: automatically selected)")
    regions_approve = commands.add_parser("approve-regions", help="Validate and explicitly approve page-layout regions")
    regions_approve.add_argument("--exam", required=True, type=Path, help="Path to exam YAML")
    regions_approve.add_argument("--confirm-reviewed", action="store_true", help="Confirm human region review")
    marker_suggest = commands.add_parser("suggest-scan-markers", help="Propose printed page markers from the first script using Amazon Bedrock")
    marker_suggest.add_argument("--exam", required=True, type=Path)
    marker_suggest.add_argument("--model-config", required=True, type=Path)
    marker_suggest.add_argument("--endpoint", default=None)
    marker_suggest.add_argument("--api-version", default="converse", help=argparse.SUPPRESS)
    marker_suggest.add_argument("--ocr-language", default="eng", help="Legacy marker-language label (default: eng); no local OCR check")
    marker_suggest.add_argument("--confirm-cost", action="store_true")
    marker_approve = commands.add_parser("approve-scan-markers", help="Approve reviewed printed markers and first-script order")
    marker_approve.add_argument("--exam", required=True, type=Path)
    marker_approve.add_argument("--confirm-reviewed", action="store_true")
    suggest = commands.add_parser("suggest-regions", help="Request optional Amazon Bedrock region proposals")
    suggest.add_argument("--exam", required=True, type=Path, help="Path to exam YAML")
    suggest.add_argument("--model-config", required=True, type=Path, help="Path to existing AI config.yaml")
    suggest.add_argument("--endpoint", default=None, help="Explicit Amazon Bedrock endpoint")
    suggest.add_argument("--api-version", default="converse", help=argparse.SUPPRESS)
    suggest.add_argument("--confirm-cost", action="store_true", help="Confirm sending pages to Amazon Bedrock")
    rubric_import = commands.add_parser("import-rubric", help="Import an existing structured XLSX rubric")
    rubric_import.add_argument("--exam", required=True, type=Path, help="Path to exam YAML")
    rubric_extract = commands.add_parser("extract-rubric", help="Extract a DOCX rubric using Amazon Bedrock")
    rubric_extract.add_argument("--exam", required=True, type=Path, help="Path to exam YAML")
    rubric_extract.add_argument("--model-config", required=True, type=Path, help="Path to existing AI config.yaml")
    rubric_extract.add_argument("--endpoint", default=None, help="Explicit Amazon Bedrock endpoint")
    rubric_extract.add_argument("--api-version", default="converse", help=argparse.SUPPRESS)
    rubric_extract.add_argument("--confirm-cost", action="store_true", help="Confirm sending rubric to Amazon Bedrock")
    rubric_verify = commands.add_parser("verify-rubric", help="Request optional search-grounded rubric review")
    rubric_verify.add_argument("--exam", required=True, type=Path, help="Path to exam YAML")
    rubric_verify.add_argument("--model-config", required=True, type=Path, help="Path to existing AI config.yaml")
    rubric_verify.add_argument("--endpoint", default=None, help="Explicit Amazon Bedrock endpoint")
    rubric_verify.add_argument("--api-version", default="converse", help=argparse.SUPPRESS)
    rubric_verify.add_argument("--confirm-cost", action="store_true", help="Confirm Amazon Bedrock and search requests")
    rubric_approve = commands.add_parser("approve-rubric", help="Validate and explicitly approve a reviewed rubric")
    rubric_approve.add_argument("--exam", required=True, type=Path, help="Path to exam YAML")
    rubric_approve.add_argument("--confirm-reviewed", action="store_true", help="Confirm human review")
    grade = commands.add_parser("grade", aliases=["workflow-grade"], help="OCR, grade and moderate approved regions with Amazon Bedrock")
    grade.add_argument("--exam", required=True, type=Path, help="Path to exam YAML")
    grade.add_argument("--model-config", required=True, type=Path, help="Path to existing AI config.yaml")
    grade.add_argument("--endpoint", default=None, help="Explicit Amazon Bedrock endpoint")
    grade.add_argument("--api-version", default="converse", help=argparse.SUPPRESS)
    grade.add_argument("--confirm-cost", action="store_true", help="Confirm sending student work to Amazon Bedrock")
    grade.add_argument("--mode", choices=["batch", "item"], default="batch",
                       help="Grading mode: 'batch' (fast one-pass structured output per question) or 'item' (student-by-student with moderation)")
    grade.add_argument("--concurrency", type=int, default=3, help="Concurrent questions for batch grading (default: 3)")
    grade.add_argument("--continue-on-image-policy-block", action="store_true",
                       help="Flag image-policy-blocked batches for manual review and continue with other questions")
    grade.add_argument("--orchestrator", choices=["strands"], default="strands",
                       help="AI execution always uses Strands Agents")
    resume = commands.add_parser("resume-grading", help="Resume a supported interrupted grading checkpoint")
    resume.add_argument("--exam", required=True, type=Path, help="Path to exam YAML")
    resume.add_argument("--confirm-cost", action="store_true", help="Confirm resumed paid calls")
    resume.add_argument("--mode", choices=["batch", "item"], default=None,
                        help="Override grading mode (default: from manifest or batch)")
    resume.add_argument("--concurrency", type=int, default=None, help="Concurrent questions for original batch grading (default: 3)")
    resume.add_argument("--continue-on-image-policy-block", action="store_true",
                        help="Flag image-policy-blocked batches for manual review and continue with other questions")
    batch_retry = commands.add_parser(
        "retry-failed-batches", help="Retry failed answers by question in an incomplete batch run",
    )
    batch_retry.add_argument("--exam", required=True, type=Path, help="Path to exam YAML")
    batch_retry.add_argument("--exclude-question", action="append", default=[],
                             help="Leave a failed question unchanged; may be supplied more than once")
    batch_retry.add_argument("--checkpoint-sha256", help="Checkpoint hash from the approved retry preview")
    batch_retry.add_argument("--confirm-cost", action="store_true", help="Confirm sending failed answer crops to Amazon Bedrock")
    bisect_retry = commands.add_parser(
        "bisect-failed-batch", help="Recover one question's unreviewed failed answers using bounded bisection",
    )
    bisect_retry.add_argument("--exam", required=True, type=Path)
    bisect_retry.add_argument("--question", required=True)
    bisect_retry.add_argument("--max-requests", required=True, type=int)
    bisect_retry.add_argument("--revision", help="Review and grading revision from the preview")
    bisect_retry.add_argument("--confirm-cost", action="store_true")
    manual_export = commands.add_parser(
        "export-failed-review", help="Export failed answer crops and a separate offline manual-review worksheet",
    )
    manual_export.add_argument("--exam", required=True, type=Path, help="Path to exam YAML")
    manual_export.add_argument("--output", required=True, type=Path, help="New, private output directory")
    retry_cmd = commands.add_parser("retry-grading", help="Retry failed marks and unmoderated questions in a grading run")
    retry_cmd.add_argument("--exam", required=True, type=Path, help="Path to exam YAML")
    retry_cmd.add_argument("--run", help="Target child run ID (default: original run)")
    retry_cmd.add_argument("--re-ocr-id", action="store_true", help="Re-run ID OCR for all scripts using current approved box")
    retry_cmd.add_argument("--re-ocr-metadata", action="store_true", help="Re-run ID, CLASS and NAME OCR for all scripts using current approved boxes")
    retry_cmd.add_argument("--question", help="Re-grade and re-moderate a specific question using current approved box")
    retry_cmd.add_argument("--confirm-cost", action="store_true", help="Confirm sending student work to Amazon Bedrock")
    regrade_rubric = commands.add_parser("prepare-regrade-rubric", help="Prepare a replacement rubric for review")
    regrade_rubric.add_argument("--exam", required=True, type=Path, help="Path to exam YAML")
    regrade_rubric.add_argument("--proposal", required=True, help="New rubric proposal ID")
    regrade_rubric.add_argument("--parent", help="Parent run ID (default: original run)")
    regrade_rubric.add_argument("--question", required=True, help="Question to rerun")
    regrade_rubric.add_argument("--rubric", required=True, type=Path, help="Replacement XLSX rubric")
    regrade_approve = commands.add_parser("approve-regrade-rubric", help="Approve a reviewed replacement rubric")
    regrade_approve.add_argument("--exam", required=True, type=Path, help="Path to exam YAML")
    regrade_approve.add_argument("--proposal", required=True, help="Rubric proposal ID")
    regrade_approve.add_argument("--confirm-reviewed", action="store_true", help="Confirm human rubric review")
    crop_prepare = commands.add_parser("prepare-regrade-crops", help="Prepare shared and per-script crops for review")
    crop_prepare.add_argument("--exam", required=True, type=Path, help="Path to exam YAML")
    crop_prepare.add_argument("--proposal", required=True, help="New crop proposal ID")
    crop_prepare.add_argument("--parent", help="Parent run ID (default: original run)")
    crop_prepare.add_argument("--question", required=True, help="Question to rerun")
    crop_prepare.add_argument("--crops", required=True, type=Path, help="Private crop JSON outside output")
    crop_approve = commands.add_parser("approve-regrade-crops", help="Approve reviewed crop proposal")
    crop_approve.add_argument("--exam", required=True, type=Path, help="Path to exam YAML")
    crop_approve.add_argument("--proposal", required=True, help="Crop proposal ID")
    crop_approve.add_argument("--confirm-reviewed", action="store_true", help="Confirm human crop review")
    regrade = commands.add_parser("regrade", help="Rerun one question in an isolated child run")
    regrade.add_argument("--exam", required=True, type=Path, help="Path to exam YAML")
    regrade.add_argument("--run", required=True, help="New child run ID")
    regrade.add_argument("--parent", help="Parent run ID (default: original run)")
    regrade.add_argument("--question", required=True, help="Question to rerun for all present students")
    regrade.add_argument("--rubric-proposal", help="Approved replacement rubric proposal ID")
    regrade.add_argument("--crop-proposal", help="Approved shared and per-script crop proposal ID")
    regrade.add_argument("--reuse-parent-cache", action="store_true",
                         help="Reuse enabled parent cache; results may not be independently regenerated")
    regrade.add_argument("--model-config", required=True, type=Path, help="Path to existing AI config.yaml")
    regrade.add_argument("--endpoint", default=None, help="Explicit Amazon Bedrock endpoint")
    regrade.add_argument("--api-version", default="converse", help=argparse.SUPPRESS)
    regrade.add_argument("--confirm-cost", action="store_true", help="Confirm sending student work to Amazon Bedrock")
    cluster_cmd = commands.add_parser("cluster-answers", help="Pre-compute semantic embedding clusters of student answers after grading and before review")
    cluster_cmd.add_argument("--exam", required=True, type=Path, help="Path to exam YAML")
    cluster_cmd.add_argument("--threshold", type=float, default=0.82, help="Cosine similarity threshold (default: 0.82)")
    cluster_cmd.add_argument("--run", help="Optional run ID (default: current run)")
    cluster_cmd.add_argument("--model-config", type=Path, help="Separate embedding model configuration")
    cluster_cmd.add_argument("--preview-embedding", action="store_true", help="Preview the embedding target, request bound and review revision without calling AWS")
    cluster_cmd.add_argument("--revision", help="Exact review revision from the embedding preview")
    cluster_cmd.add_argument("--confirm-cost", action="store_true", help="Allow bounded Titan embeddings through Strands; requires the preview revision")
    grade_review = commands.add_parser("review-grading", help="Start a local browser-based grading editor")
    grade_review.add_argument("--exam", required=True, type=Path, help="Path to exam YAML")
    grade_review.add_argument("--port", type=int, default=0, help="Local port (default: automatically selected)")
    grade_review.add_argument("--model-config", type=Path, help="Separate embedding model configuration")
    grade_review.add_argument("--confirm-cost", action="store_true", help="Enable lazy paid embedding tools; opening the editor sends no requests")
    grade_check = commands.add_parser("check-grading-review", help="Diagnose review discrepancies without approval")
    grade_check.add_argument("--exam", required=True, type=Path, help="Path to exam YAML")
    grade_approve = commands.add_parser("approve-grading", help="Validate and approve human-reviewed scores")
    grade_approve.add_argument("--exam", required=True, type=Path, help="Path to exam YAML")
    grade_approve.add_argument("--confirm-reviewed", action="store_true", help="Confirm human review")
    report = commands.add_parser("report", help="Generate reports from approved grading")
    report.add_argument("--exam", required=True, type=Path, help="Path to exam YAML")
    analytics = commands.add_parser("analytics", help="Calculate offline statistics from approved grading")
    analytics.add_argument("--exam", required=True, type=Path, help="Path to exam YAML")
    ai_analysis = commands.add_parser("ai-analysis", help="Generate reviewable Amazon Bedrock performance analyses")
    ai_analysis.add_argument("--exam", required=True, type=Path, help="Path to exam YAML")
    ai_analysis.add_argument("--model-config", required=True, type=Path, help="Path to existing AI config.yaml")
    ai_analysis.add_argument("--endpoint", default=None, help="Explicit Amazon Bedrock endpoint")
    ai_analysis.add_argument("--api-version", default="converse", help=argparse.SUPPRESS)
    ai_analysis.add_argument("--confirm-cost", action="store_true", help="Confirm sending student answers")
    analysis_approve = commands.add_parser("approve-analysis", help="Approve human-reviewed AI feedback")
    analysis_approve.add_argument("--exam", required=True, type=Path, help="Path to exam YAML")
    analysis_approve.add_argument("--confirm-reviewed", action="store_true", help="Confirm all feedback reviewed")
    advanced_report = commands.add_parser("advanced-report", help="Generate reviewed Word and PowerPoint reports")
    advanced_report.add_argument("--exam", required=True, type=Path, help="Path to exam YAML")
    image_mode = advanced_report.add_mutually_exclusive_group()
    image_mode.add_argument("--infographics", action="store_true",
                            help="Generate optional Stability AI visuals through Strands, with local readable teaching diagrams")
    image_mode.add_argument("--reuse-infographics", type=Path,
                            help="Offline rebuild using hash-verified originals from a completed report in this analysis run")
    advanced_report.add_argument("--confirm-cost", action="store_true", help="Confirm paid infographic generation")
    advanced_report.add_argument("--image-model", default=None,
                                 help="Exact Stability model ID; must match the private image configuration")
    advanced_report.add_argument("--image-model-config", type=Path,
                                 help="Separate private image configuration with region, exact model and reviewed pricing")
    advanced_report.add_argument("--report-name", default="reports",
                                 help="New report folder under ai-analysis (default: reports; refuses overwrite)")
    advanced_report.add_argument("--infographic-content", type=Path,
                                 help="Source-bound teaching-diagram YAML (default: ai-analysis/infographic-content.yaml)")
    cost_report = commands.add_parser("cost-report", help="Generate or display token, model and cost breakdown")
    cost_report.add_argument("--exam", required=True, type=Path, help="Path to exam YAML")
    clean = commands.add_parser("clean", help="Safely archive (.zip) or purge output runs after human confirmation")
    clean.add_argument("--exam", required=True, type=Path, help="Path to exam YAML")
    clean.add_argument("--no-archive", action="store_true", help="Skip creating backup .zip archive before cleaning")
    clean.add_argument("--full-archive", action="store_true",
                       help="Include temporary grading directories and model-cache in the backup .zip")
    clean.add_argument("--purge-reports", action="store_true",
                       help="Delete all selected outputs, including reports and reviews (default: preserved)")
    clean.add_argument("--confirm-delete", action="store_true", help="Explicit human confirmation to delete files")
    email_preview = commands.add_parser("preview-email", help="Create a private recipient and attachment preview")
    email_preview.add_argument("--exam", required=True, type=Path, help="Path to exam YAML")
    email_preview.add_argument("--settings", required=True, type=Path, help="Path to email settings YAML")
    email_preview.add_argument("--recipients", required=True, type=Path, help="Path to ID,EMAIL CSV")
    email_approve = commands.add_parser("approve-email", help="Approve the exact email preview")
    email_approve.add_argument("--exam", required=True, type=Path, help="Path to exam YAML")
    email_approve.add_argument("--confirm-reviewed", action="store_true", help="Confirm recipient and attachment review")
    email_send = commands.add_parser("send-email", help="Send individually approved emails using SMTP STARTTLS")
    email_send.add_argument("--exam", required=True, type=Path, help="Path to exam YAML")
    email_send.add_argument("--confirm-send", action="store_true", help="Explicitly confirm dispatch")
    moodle_exp = commands.add_parser("moodle-export",
                                     help="Export per-student feedback PDFs, Moodle CSV/ZIP, and email recipients")
    moodle_exp.add_argument("--exam", required=True, type=Path, help="Path to exam YAML")
    moodle_exp.add_argument("--worksheet", type=Path, default=None,
                            help="Optional Moodle Assignment grading worksheet CSV")
    moodle_exp.add_argument("--participants", type=Path, default=None,
                            help="Optional Moodle course participants CSV (to build recipients.csv)")
    discover_models = commands.add_parser("discover-models", help="List supported model candidates and optionally create an offline configuration (no inference)")
    discover_models.add_argument("--region", default="us-east-1", help="AWS Region")
    discover_models.add_argument("--write-config", type=Path, help="Create model configuration YAML at this path (refuses overwrite)")
    discover_bedrock = commands.add_parser(
        "discover-bedrock", help="Read the regional Amazon Bedrock model catalog (no inference)")
    discover_bedrock.add_argument("--region", default="us-east-1", help="AWS Region")
    discover_bedrock.add_argument("--profile", help="Existing AWS credential profile")
    for selected in (marker_suggest, suggest, rubric_extract, rubric_verify, grade, regrade, ai_analysis):
        selected.add_argument("--region", help="AWS Region; must match the private model configuration")
    for selected in (resume, grade_review, grade_check, grade_approve, report, analytics, ai_analysis, analysis_approve,
                     advanced_report, cost_report, clean, email_preview, email_approve, email_send, moodle_exp):
        selected.add_argument("--run", help="Child run ID (default: original run)")
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "capabilities":
        from .skill_guard import capabilities
        print(json.dumps(capabilities(parser), indent=2))
        return 0
    if args.command == "guard-tool":
        from .skill_guard import hook_response
        try:
            print(json.dumps(hook_response(json.load(sys.stdin), parser, args.repo)))
            return 0
        except (ValueError, TypeError, KeyError) as exc:
            print(json.dumps({"permissionDecision": "deny", "permissionDecisionReason": str(exc)}))
            return 0
    if args.command == "lookup-prices":
        from .pricing import lookup_pricing
        try:
            print(json.dumps(lookup_pricing(args.model_config, args.output), indent=2))
            return 0
        except (OSError, ValueError, TypeError) as exc:
            print(f"Pricing lookup failed: {exc}", file=sys.stderr)
            return 1
    if args.command in ("workflow-plan", "record-choice", "build-index", "prepare-infographic-content"):
        from .guidance import build_index, prepare_infographic_content, record_choice, workflow_plan
        try:
            path = args.exam.expanduser().resolve()
            config = load_config(path)
            if args.command == "workflow-plan":
                print(json.dumps(workflow_plan(config, path.parent, path, run_id=args.run), indent=2))
            elif args.command == "record-choice":
                if not args.confirm_choice:
                    raise ValueError("Obtain an explicit user decision before --confirm-choice; no choice recorded")
                record_choice(config, path.parent, path, args.option, args.selection, args.reason, run_id=args.run)
                print(f"Choice recorded; index: {build_index(config, path.parent, path, run_id=args.run)}")
            elif args.command == "build-index":
                print(build_index(config, path.parent, path, run_id=args.run).resolve().as_uri())
            else:
                print(prepare_infographic_content(config, path.parent, path, args.output, run_id=args.run))
            return 0
        except (OSError, ValueError, KeyError, TypeError, yaml.YAMLError) as exc:
            print(f"Workflow guidance failed: {exc}", file=sys.stderr)
            return 1
    if args.command == "workflow-grade":
        args.command = "grade"
        args.orchestrator = "strands"
    if args.command == "advanced-report" and not args.infographics and (
            args.image_model is not None or args.image_model_config is not None):
        print("Image options require --infographics; no request sent.", file=sys.stderr)
        return 1
    if hasattr(args, "endpoint"):
        from .bedrock_ai import load_target, validate_endpoint
        try:
            with args.model_config.expanduser().open(encoding="utf-8") as file:
                model_settings = yaml.safe_load(file)
            endpoint, api_version = load_target(model_settings)
            if args.endpoint is not None and validate_endpoint(args.endpoint) != endpoint:
                raise ValueError("Endpoint differs from the private model configuration")
            if args.region is not None and args.region != model_settings["amazon_bedrock"]["region"]:
                raise ValueError("Region differs from the private model configuration")
            if args.api_version not in ("converse", "v1"):
                raise ValueError("Only the Strands Amazon Bedrock Converse transport is supported")
            args.endpoint, args.api_version = endpoint, api_version
        except (OSError, KeyError, TypeError, ValueError, yaml.YAMLError) as exc:
            print(f"Invalid Amazon Bedrock target: {exc}", file=sys.stderr)
            return 1
    if args.command == "discover-bedrock":
        from .bedrock_discovery import report_bedrock
        try:
            report_bedrock(args.region, profile=args.profile)
            return 0
        except Exception as exc:
            print(f"Amazon Bedrock discovery failed: {exc}", file=sys.stderr)
            return 1
    if args.command == "discover-models":
        from .discovery import discover_and_report
        try:
            discover_and_report(args.region, write_config=args.write_config)
            return 0
        except Exception as exc:
            print(f"Model discovery failed: {exc}", file=sys.stderr)
            return 1
    try:
        path = args.exam.expanduser().resolve()
        config = load_config(path)
        if args.command == "answer-sheets":
            errors, summary = [], {}
        elif args.command in {"import-rubric", "extract-rubric", "verify-rubric", "approve-rubric"}:
            errors, summary = check_rubric_inputs(config, path.parent)
        else:
            errors, summary = check_exam(config, path.parent)
    except (OSError, ValueError, yaml.YAMLError) as exc:
        print(f"Preflight failed: {exc}", file=sys.stderr)
        return 1
    for error in errors:
        print(f"ERROR: {error}", file=sys.stderr)
    if errors:
        return 1
    if args.command == "prepare-attendance":
        from .attendance import prepare_attendance

        try:
            output = prepare_attendance(config, path.parent, path)
        except (OSError, ValueError, KeyError, yaml.YAMLError) as exc:
            print(f"Attendance preparation failed: {exc}", file=sys.stderr)
            return 1
        print(f"Attendance review saved to {output}. Review every student and status before approval.")
        return 0
    if args.command == "approve-attendance":
        from .attendance import approve_attendance, current_review

        try:
            target, review, _, _ = current_review(config, path.parent, path)
            print(f"Review {target / 'attendance_review.xlsx'}: {summary['students']} present, {summary['absent']} absent.")
            if not args.confirm_reviewed:
                print("No approval recorded. Review each student and rerun with --confirm-reviewed.", file=sys.stderr)
                return 1
            approve_attendance(config, path.parent, path)
        except (OSError, ValueError, KeyError, yaml.YAMLError) as exc:
            print(f"Attendance approval failed: {exc}", file=sys.stderr)
            return 1
        print("Attendance approved; changes invalidate the approval.")
        return 0
    if args.command == "answer-sheets":
        from .answer_sheets import generate_answer_sheets

        try:
            output = generate_answer_sheets(config, path.parent, path)
        except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
            print(f"Answer sheet generation failed: {exc}", file=sys.stderr)
            return 1
        print(f"Answer sheets saved to {output}. Review them before printing.")
        return 0
    if args.command == "import-rubric":
        from .rubric import import_rubric

        try:
            output = import_rubric(config, path.parent, path)
        except (OSError, ValueError, yaml.YAMLError) as exc:
            print(f"Rubric import failed: {exc}", file=sys.stderr)
            return 1
        print(f"Imported rubric to {output}. Review it before approval.")
        return 0
    if args.command == "extract-rubric":
        from .rubric import extract_rubric, rubric_root
        from .suggestions import load_model_settings

        if (not args.endpoint.strip() or not args.api_version.strip()
                or any(char.isspace() for char in args.endpoint)
                or any(char.isspace() for char in args.api_version)):
            print("Amazon Bedrock endpoint and api_version must be provided", file=sys.stderr)
            return 1
        try:
            model = load_model_settings(args.model_config, "marking_scheme")
            if summary["marking_scheme"].suffix.lower() != ".docx":
                raise ValueError("AI extraction requires a DOCX marking scheme")
            if rubric_root(config, path.parent).exists():
                raise ValueError("A rubric run already exists; choose a different output directory")
        except (OSError, ValueError, yaml.YAMLError) as exc:
            print(f"Cannot prepare rubric extraction: {exc}", file=sys.stderr)
            return 1
        print(f"Amazon Bedrock target: endpoint={args.endpoint}, api_version={args.api_version}, model={model}. "
              "This sends the marking scheme and can incur charges.")
        if not args.confirm_cost:
            print("No request sent. Obtain user approval and rerun with --confirm-cost.", file=sys.stderr)
            return 1
        tracker = TelemetryTracker(log_dir=None, config_path=args.model_config)
        set_active_tracker(tracker)
        try:
            output = extract_rubric(
                config, path.parent, path, args.model_config, args.endpoint.strip(), args.api_version.strip()
            )
            tracker.flush_jsonl(output.parent / "telemetry")
            tracker.write_cost_report(output.parent)
        except Exception as exc:
            print(f"Rubric extraction failed ({type(exc).__name__}); requests may have incurred charges.",
                  file=sys.stderr)
            return 1
        finally:
            set_active_tracker(None)
        print(f"Extracted rubric to {output}. Review it before approval.")
        return 0
    if args.command == "approve-rubric":
        from .rubric import approve_rubric, read_rubric, verify_rubric_source

        try:
            root, _ = verify_rubric_source(config, path.parent, path)
            questions = read_rubric(root / "rubric.xlsx")
            print(f"Rubric contains {len(questions)} questions worth {sum(q['marks'] for q in questions):g} marks.")
            if not args.confirm_reviewed:
                print("No approval recorded. Review the workbook and rerun with --confirm-reviewed.",
                      file=sys.stderr)
                return 1
            approve_rubric(config, path.parent, path)
        except (OSError, ValueError, yaml.YAMLError) as exc:
            print(f"Rubric approval failed: {exc}", file=sys.stderr)
            return 1
        print("Rubric approved; later changes invalidate the approval.")
        return 0
    if args.command == "verify-rubric":
        from .verification import inspect_verification, verify_rubric
        try:
            info = inspect_verification(config, path.parent, path, args.model_config, args.endpoint, args.api_version)
        except (OSError, ValueError, KeyError, TypeError, yaml.YAMLError) as exc:
            print(f"Cannot prepare verification: {exc}", file=sys.stderr)
            return 1
        print(f"AgentCore Gateway: {info['gateway_url']}; tool={info['tool_name']}. "
              f"Up to {info['answer_requests']} managed Web Answer calls send rubric content "
              f"and can incur charges; request budget={info['max_queries']}. "
              "The service uses geographic cross-region inference and returns cited answers; "
              "there is no separate application synthesis call. Gateway charges are additional.")
        if not args.confirm_cost:
            print("No request sent. Obtain user approval and rerun with --confirm-cost.", file=sys.stderr)
            return 1
        tracker = TelemetryTracker(log_dir=None, config_path=args.model_config)
        set_active_tracker(tracker)
        try:
            output = verify_rubric(config, path.parent, path, args.model_config, args.endpoint, args.api_version)
            tracker.flush_jsonl(output / "telemetry")
            tracker.write_cost_report(output)
        except Exception as exc:
            print(f"Rubric verification failed ({type(exc).__name__}); requests may have incurred charges.",
                  file=sys.stderr)
            if tracker.traces:
                from tempfile import mkdtemp
                from .regions import atomic_json
                from .rubric import rubric_root

                try:
                    audit = Path(mkdtemp(prefix="verification-attempt-", dir=rubric_root(config, path.parent)))
                    atomic_json(audit / "failure.json", {"status": "incomplete", "error_type": type(exc).__name__,
                                                        "may_have_incurred_charges": True})
                    tracker.flush_jsonl(audit / "telemetry")
                    tracker.write_cost_report(audit)
                    print(f"Private usage audit saved to {audit}.", file=sys.stderr)
                except OSError:
                    print("Could not persist the usage audit; check AWS billing before retrying.", file=sys.stderr)
            return 1
        finally:
            set_active_tracker(None)
        print(f"Verification saved to {output}. Review claims and sources; this is not rubric approval.")
        return 0
    if args.command == "prepare-regrade-rubric":
        from .regrading import prepare_rubric_proposal

        try:
            output = prepare_rubric_proposal(config, path.parent, path, args.proposal, args.parent,
                                              args.question, args.rubric)
        except (OSError, ValueError, KeyError, yaml.YAMLError) as exc:
            print(f"Cannot prepare replacement rubric: {exc}", file=sys.stderr)
            return 1
        print(f"Replacement rubric saved to {output / 'rubric.xlsx'}. Review it before approval.")
        return 0
    if args.command == "approve-regrade-rubric":
        from .regrading import approve_rubric_proposal, validate_proposal

        try:
            root, manifest, _ = validate_proposal(config, path.parent, path, args.proposal,
                                                  require_approval=False)
            print(f"Review {root / 'rubric.xlsx'}; selected question: {manifest['question_key']}.")
            if not args.confirm_reviewed:
                print("No approval recorded. Review the rubric and rerun with --confirm-reviewed.", file=sys.stderr)
                return 1
            approve_rubric_proposal(config, path.parent, path, args.proposal)
        except (OSError, ValueError, KeyError, yaml.YAMLError) as exc:
            print(f"Replacement rubric approval failed: {exc}", file=sys.stderr)
            return 1
        print("Replacement rubric approved; later changes invalidate the approval.")
        return 0
    if args.command == "prepare-regrade-crops":
        from .crop_proposals import prepare_crop_proposal

        try:
            output = prepare_crop_proposal(config, path.parent, path, args.proposal, args.parent,
                                           args.question, args.crops)
        except (OSError, ValueError, KeyError, yaml.YAMLError) as exc:
            print(f"Cannot prepare crop proposal: {exc}", file=sys.stderr)
            return 1
        print(f"Crop proposal saved to {output}. Review every resolved crop against its script.")
        return 0
    if args.command == "approve-regrade-crops":
        from .crop_proposals import approve_crop_proposal, validate_crop_proposal

        try:
            root, manifest, crops = validate_crop_proposal(config, path.parent, path, args.proposal,
                                                            require_approval=False)
            print(f"Review {root / 'manifest.json'}; question {manifest['question_key']}, {len(crops)} scripts.")
            if not args.confirm_reviewed:
                print("No approval recorded. Review every crop and rerun with --confirm-reviewed.", file=sys.stderr)
                return 1
            approve_crop_proposal(config, path.parent, path, args.proposal)
        except (OSError, ValueError, KeyError, yaml.YAMLError) as exc:
            print(f"Crop proposal approval failed: {exc}", file=sys.stderr)
            return 1
        print("Crop proposal approved; later changes invalidate the approval.")
        return 0
    if args.command == "regrade":
        from .regrading import inspect_regrade, regrade
        from .rubric import question_key

        try:
            info = inspect_regrade(config, path.parent, path, args.run, args.parent, args.question,
                                   args.model_config, args.endpoint, args.api_version, args.rubric_proposal,
                                   args.crop_proposal, args.reuse_parent_cache)
        except (OSError, ValueError, KeyError, yaml.YAMLError) as exc:
            print(f"Cannot prepare regrading: {exc}", file=sys.stderr)
            return 1
        count = len(info["parent"][5])
        selected = next(q for q in info["questions"] if question_key(q["question_number"]) == info["question_key"])
        from .grading import MAX_IMAGES_PER_REQUEST
        requests = (count + MAX_IMAGES_PER_REQUEST - 1) // MAX_IMAGES_PER_REQUEST
        print(f"Parent: {args.parent or 'original'}; child: {args.run}; question: {info['question_key']}; "
              f"rubric: {args.rubric_proposal or 'parent'}; crops: {args.crop_proposal or 'parent'}; students: {count}. "
              f"Amazon Bedrock target: endpoint={args.endpoint}, api_version={args.api_version}, models={info['models']}. "
              f"Up to {requests} batch request(s) send student work and may incur charges, excluding SDK retries. "
              f"Cache: {info['cache_agents'] or 'disabled'}; directory={info['cache_root'] or 'none'}.")
        if info["reuse_parent_cache"]:
            print("Parent cache reuse is enabled: matching model responses may be reused rather than regenerated.")
        print(f"Selected question: {selected['question_text']}\n"
              f"Maximum marks: {selected['marks']:g}\nMarking criteria: {selected['marking_scheme']}")
        if not args.confirm_cost:
            print("No request sent. Obtain user approval and rerun with --confirm-cost.", file=sys.stderr)
            return 1
        tracker = TelemetryTracker(log_dir=info["target"] / "grading" / "telemetry",
                                   config_path=args.model_config)
        set_active_tracker(tracker)
        try:
            output = regrade(config, path.parent, path, args.run, args.parent, args.question,
                             args.model_config, args.endpoint, args.api_version, args.rubric_proposal,
                             args.crop_proposal, args.reuse_parent_cache)
            tracker.write_cost_report(output)
        except Exception as exc:
            print(f"Regrading failed ({type(exc).__name__}); requests may have incurred charges. "
                  "Preserve and inspect the child run.", file=sys.stderr)
            return 1
        finally:
            set_active_tracker(None)
        print(f"Child run saved to {output}. Fresh human review is required.")
        return 0
    if args.command == "grade":
        from .cache import cache_directory, enabled_agents
        from .grading import approved_inputs, grade_exam, grading_models, grading_run_exists
        from .regions import resolve_path
        from .reporting import question_passing_policy

        if (not args.endpoint.strip() or not args.api_version.strip()
                or any(char.isspace() for char in args.endpoint)
                or any(char.isspace() for char in args.api_version)):
            print("Amazon Bedrock endpoint and api_version must be provided", file=sys.stderr)
            return 1
        try:
            questions, _, _, _ = approved_inputs(config, path.parent, path)
            question_passing_policy(config, questions)
            models, _ = grading_models(args.model_config)
            cache_agents = [agent for agent in enabled_agents(args.model_config)
                            if agent in {"ocr", "grading", "moderation", "batch_grading", "batch_metadata_ocr"}]
            cache_path = (cache_directory(args.model_config, resolve_path(path.parent, config["exam"]["output_dir"]) / "grading")
                          if cache_agents else None)
            if grading_run_exists(
                resolve_path(path.parent, config["exam"]["output_dir"]) / "grading"
            ):
                raise ValueError("A grading run already exists; choose a different output directory")
        except (OSError, ValueError, KeyError, yaml.YAMLError) as exc:
            print(f"Cannot prepare grading: {exc}", file=sys.stderr)
            return 1
        mode = getattr(args, "mode", "batch")
        concurrency = getattr(args, "concurrency", 3)
        if args.continue_on_image_policy_block and mode != "batch":
            print("Continuing after an image policy block requires batch mode.", file=sys.stderr)
            return 1
        if mode == "batch":
            # Payload-heavy scripts can need one request each; include OCR fallback.
            request_count = summary["students"] * 4 + len(questions) * summary["students"]
            print(f"Mode: BATCH (multimodal structured output, {concurrency} questions concurrent).")
        else:
            request_count = summary["students"] * (3 + 2 * len(questions)) + len(questions)
            print("Mode: ITEM (sequential student-by-student grading + moderation).")
        print(f"Amazon Bedrock target: endpoint={args.endpoint}, api_version={args.api_version}, models={models}. "
              f"Up to {request_count} requests will send student work or answers and incur charges "
              "(excluding bounded SDK retries). "
              f"Cache: {cache_agents or 'disabled'}; directory={cache_path if cache_agents else 'none'}.")
        if args.continue_on_image_policy_block:
            print("Image-policy-blocked answers will be flagged for manual review; other questions will still incur requests.")
        if not args.confirm_cost:
            print("No request sent. Obtain user approval and rerun with --confirm-cost.", file=sys.stderr)
            return 1
        output_dir = resolve_path(path.parent, config["exam"]["output_dir"]) / "grading"
        tracker = TelemetryTracker(log_dir=output_dir / "telemetry", config_path=args.model_config)
        set_active_tracker(tracker)
        try:
            execute = grade_exam
            options = {}
            if args.continue_on_image_policy_block:
                options["continue_on_image_policy_block"] = True
            from .workflow import run_grading_workflow
            execute = run_grading_workflow
            options["grade_function"] = grade_exam
            output = execute(
                config, path.parent, path, args.model_config, args.endpoint.strip(),
                args.api_version.strip(), summary, mode=mode, batch_concurrency=concurrency, **options,
            )
            tracker.write_cost_report(output)
        except Exception as exc:
            tracker.write_cost_report(output_dir)
            detail = _failure_detail(exc)
            print(
                f"Grading failed ({type(exc).__name__}): {detail}; requests may have "
                "incurred charges. Inspect the partial run before retrying.",
                file=sys.stderr,
            )
            return 1
        finally:
            set_active_tracker(None)
        print(f"Grading results and review workbook saved to {output}. Human review is required.")
        if args.continue_on_image_policy_block:
            _report_failed_marks(output)
        return 0
    if args.command == "cluster-answers":
        from .bedrock_ai import load_target
        from .pricing import RunPricingVerifier
        from .regions import atomic_json, file_hash
        from .score_editor import ScoreServer, load_state, writer_lock
        from .suggestions import load_model_settings

        try:
            if not 0 <= args.threshold <= 1:
                raise ValueError("Clustering threshold must be between 0 and 1")
            if args.preview_embedding and args.confirm_cost:
                raise ValueError("Embedding preview cannot be combined with --confirm-cost")
            server = ScoreServer(config, path.parent, 0, path, run_id=args.run, allow_ai=False,
                                 embedding_model_config=args.model_config)
            if not args.preview_embedding and not args.confirm_cost:
                print("Word-overlap grouping is available in review-grading; no embeddings or output created.")
                return 0
            with server.embedding_model_config.open(encoding="utf-8") as file:
                settings = yaml.safe_load(file)
            endpoint, _ = load_target(settings)
            model = load_model_settings(server.embedding_model_config, "embedding")
            options = settings.get("embedding_options", {})
            if not isinstance(options, dict) or set(options) - {"max_requests", "dimensions"}:
                raise ValueError("embedding_options accepts only max_requests and dimensions")
            maximum = options.get("max_requests", 1000)
            dimensions = options.get("dimensions", 1024)
            if type(maximum) is not int or not 1 <= maximum <= 1000:
                raise ValueError("Embedding max_requests must be between 1 and 1000")
            if type(dimensions) is not int or dimensions not in (256, 512, 1024):
                raise ValueError("Embedding dimensions must be 256, 512 or 1024")
            verifier = RunPricingVerifier(server.embedding_model_config)
            verifier.verify(endpoint, model, kind="embedding")
            _, revision, _, _, _, marks = load_state(server)
            answers = [str(item["answer"]) for item in marks.values()
                       if item.get("answer") and str(item["answer"]).strip()]
            if any(len(answer.encode("utf-8")) > 8192 for answer in answers):
                raise ValueError("An answer exceeds the conservative 8192-byte embedding input bound")
            if len(answers) > maximum:
                raise ValueError("The uncached request upper bound exceeds embedding_options.max_requests")
            if (server.root / "clusters.json").exists():
                raise ValueError("clusters.json already exists; preserve it before a new clustering run")
            print(f"Embedding target: endpoint={endpoint}, model={model}, dimensions={dimensions}. "
                  f"Up to {len(answers)} single-attempt requests send transcribed nonempty answers, not images; "
                  f"request budget={maximum}.")
            preview_revision = f"{revision}:{file_hash(server.embedding_model_config)}:{args.threshold}"
            print(f"Review and grading revision: {preview_revision}")
            if args.preview_embedding:
                print("No request sent. Obtain data and cost approval, then use --confirm-cost --revision EXACT_REVISION.")
                return 0
            if args.revision != preview_revision:
                raise ValueError("Embedding preview revision is missing or changed; no request sent")
            server.allow_ai = True
            server.expected_revision = revision
            server.embedding_pricing_verifier = verifier
            server.get_embedding_client()
            clusters = {}
            for index, question in enumerate(server.questions):
                clusters[question["question_number"]] = server.cluster_question(index, threshold=args.threshold)
            with writer_lock(server):
                if load_state(server)[1] != revision:
                    raise ValueError("Grading or review changed; clustering results were not saved")
                if (server.root / "clusters.json").exists():
                    raise ValueError("clusters.json appeared during clustering; it was not overwritten")
                atomic_json(server.root / "clusters.json", clusters)
            print(f"Semantic clusters saved to {server.root / 'clusters.json'}. Human review remains required.")
            return 0
        except Exception as exc:
            if args.confirm_cost:
                print(f"Semantic clustering failed ({type(exc).__name__}); requests may have incurred charges. "
                      "Preserve the run and inspect clustering-cost.", file=sys.stderr)
            else:
                print(f"Cannot prepare grouping: {exc}", file=sys.stderr)
            return 1
        finally:
            if "server" in locals():
                server.server_close()
    if args.command == "review-grading":
        from .score_editor import ScoreServer

        if not 0 <= args.port <= 65535:
            print("Port must be between 0 and 65535", file=sys.stderr)
            return 1
        try:
            server = ScoreServer(config, path.parent, args.port, path, run_id=args.run, allow_ai=args.confirm_cost,
                                 embedding_model_config=args.model_config)
        except (OSError, ValueError, KeyError) as exc:
            print(f"Cannot start grading editor: {exc}", file=sys.stderr)
            return 1
        print(f"Open {server.origin}/#{server.token}", flush=True)
        print("Press Ctrl+C to stop the local editor.", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.server_close()
        return 0
    if args.command == "check-grading-review":
        from .review_diagnostics import diagnose_review

        try:
            issues = diagnose_review(config, path.parent, path, run_id=args.run)
        except (OSError, ValueError, KeyError, yaml.YAMLError) as exc:
            print(f"Review diagnostics failed: {exc}", file=sys.stderr)
            return 1
        if issues:
            print("Review discrepancies (private; script indices start at zero):")
            for issue in issues:
                print(f"- {issue}")
            print("No approval recorded. Correct the review and check again.")
            return 1
        print("No review discrepancies found. Human review and explicit approval are still required.")
        return 0
    if args.command == "approve-grading":
        from .grade_review import approve_grading, validate_review

        try:
            validated = validate_review(config, path.parent, path, run_id=args.run)
            print(f"Review covers {len(validated[5])} students and {len(validated[6])} marks.")
            if not args.confirm_reviewed:
                print("No approval recorded. Review the workbook and rerun with --confirm-reviewed.",
                      file=sys.stderr)
                return 1
            approve_grading(config, path.parent, path, run_id=args.run)
        except (OSError, ValueError, KeyError, yaml.YAMLError) as exc:
            print(f"Grading approval failed: {exc}", file=sys.stderr)
            return 1
        print("Grading approved; later changes invalidate the approval.")
        return 0
    if args.command == "resume-grading":
        from .grade_review import verify_grading_run
        from .grading import resume_grading

        try:
            root, manifest, results, questions = verify_grading_run(config, path.parent, path,
                                                                   require_completed=False, run_id=args.run)
            if results.get("checkpoint_version") != 1:
                raise ValueError("This partial run predates resumable checkpoints")
            if (root / "review.xlsx").exists() or (root / "approval.json").exists():
                raise ValueError("A review or approval already exists; do not overwrite it")
            if (root / "processing.lock").exists():
                raise ValueError("Another grading process or a stale lock exists")
            if args.run is not None and (args.mode is not None or args.concurrency is not None):
                raise ValueError("--mode and --concurrency are not supported for child runs")
            if args.concurrency is not None and args.concurrency < 1:
                raise ValueError("Concurrency must be a positive integer")
            if args.continue_on_image_policy_block and (args.run is not None
                    or (args.mode or manifest.get("grading_mode", "batch")) != "batch"):
                raise ValueError("Continuing after an image policy block requires an original batch run")
            fields = manifest.get("metadata_fields", ["ID", "CLASS"])
            if fields not in (["ID", "CLASS"], ["ID", "CLASS", "NAME"]):
                raise ValueError(f"Unsupported metadata fields in checkpoint: {fields!r}")
        except (OSError, ValueError, KeyError) as exc:
            print(f"Cannot resume grading: {exc}", file=sys.stderr)
            return 1
        print(f"Resume target: endpoint={manifest['endpoint']}, api_version={manifest['api_version']}, "
              f"models={manifest['models']}; run={args.run or 'original'}"
              f"{'; question=' + manifest['question_key'] if args.run else ''}. "
              "In-flight requests can be repeated and billed.")
        if not results.get("completed"):
            from math import ceil
            from .rubric import question_key

            keys = {question_key(q["question_number"]) for q in questions}
            finished = set(results.get("moderated_questions", []))
            pairs = {(row["script_index"], question_key(row["question"])) for row in results["marks"]}
            from .attendance import present_roster
            from .grading import MAX_IMAGES_PER_REQUEST, approved_inputs, student_id_issues
            invalid = []
            if args.run is None:
                _, _, _, boxes = approved_inputs(config, path.parent, path)
                invalid, _ = student_id_issues(
                    results["scripts"], present_roster(config, path.parent, path),
                    summary["students"], boxes["ID"][0], config["layout"]["pages_per_student"],
                )
            retry_scripts = (
                set(range(summary["students"])) - {row["script_index"] for row in results["scripts"]}
            ) | {issue["script_index"] for issue in invalid}
            metadata_requests = ceil(len(retry_scripts) / min(35, MAX_IMAGES_PER_REQUEST // len(fields)))
            if invalid:
                print("Saved metadata will be re-extracted for invalid/missing scripts before the ID gate: "
                      + "; ".join(
                          f"Script #{issue['script_index'] + 1}, PDF page {issue['pdf_page']}: "
                          + ", ".join(issue["reasons"]) for issue in invalid
                      ) + ". Rejected metadata cache is bypassed; saved page images are used.")
            mode = "batch" if args.run is not None else (args.mode or manifest.get("grading_mode", "batch"))
            pending = [sum((si, key) not in pairs for si in range(summary["students"]))
                       for key in keys - finished]
            if mode == "batch":
                requests = sum(ceil(count / MAX_IMAGES_PER_REQUEST) for count in pending)
                print(f"Remaining batch preview: up to {metadata_requests} metadata request(s) and "
                      f"{requests} question request(s), excluding SDK retries. Previously failed answers are not retried.")
            else:
                requests = 2 * sum(pending) + len(pending)
                print(f"Remaining item preview: up to {metadata_requests} metadata request(s) and "
                      f"up to {requests} item-mode request(s), including possible answer OCR and moderation; "
                      "excluding SDK retries. Previously failed answers are not retried.")
        else:
            print("The checkpoint is complete; finalizing the review requires no model requests.")
        if manifest.get("reuse_parent_cache"):
            print(f"Parent cache reuse remains enabled: {manifest['cache_root']}. "
                  "Matching responses may be reused rather than regenerated.")
        if args.continue_on_image_policy_block:
            print("Image-policy-blocked answers will be flagged for manual review; other questions will still incur requests.")
        if not args.confirm_cost:
            print("No request sent. Obtain user approval and rerun with --confirm-cost.", file=sys.stderr)
            return 1
        tracker = TelemetryTracker(log_dir=root / "telemetry", config_path=manifest["model_config_path"])
        tracker.load_existing_log(root / "telemetry" / "bedrock_usage.jsonl")
        set_active_tracker(tracker)
        try:
            if args.run is None:
                options = {"continue_on_image_policy_block": True} if args.continue_on_image_policy_block else {}
                output = resume_grading(config, path.parent, path, summary, mode=args.mode,
                                        batch_concurrency=args.concurrency if args.concurrency is not None else 3, **options)
            else:
                from .regrading import resume_regrade
                output = resume_regrade(config, path.parent, path, args.run)
            tracker.write_cost_report(output)
        except Exception as exc:
            tracker.write_cost_report(root)
            detail = _failure_detail(exc)
            print(f"Resume failed ({type(exc).__name__}): {detail}; requests may have incurred charges.",
                  file=sys.stderr)
            return 1
        finally:
            set_active_tracker(None)
        print(f"Grading review saved to {output}. Human review is required.")
        if args.continue_on_image_policy_block:
            _report_failed_marks(output)
        return 0
    if args.command == "export-failed-review":
        from .grading import export_failed_review

        try:
            output = export_failed_review(config, path.parent, path, summary, args.output)
        except (OSError, ValueError, KeyError) as exc:
            print(f"Offline review export failed: {exc}; any partial export is not ready for use.",
                  file=sys.stderr)
            return 1
        print(f"Offline manual-review worksheet and crops saved to {output}. "
              "Marks are not imported into the grading run; no approval was recorded.")
        return 0
    if args.command == "bisect-failed-batch":
        from .batch_recovery import inspect_batch_recovery

        try:
            if args.max_requests < 1:
                raise ValueError("Request limit must be positive")
            info = inspect_batch_recovery(config, path.parent, path, args.question)
        except (OSError, ValueError, KeyError) as exc:
            print(f"Cannot preview batch recovery: {exc}", file=sys.stderr)
            return 1
        if not info["rows"]:
            print("No unreviewed failed answers are eligible.")
            return 0
        manifest = info["manifest"]
        print(f"Recovery target: endpoint={manifest['endpoint']}, api_version={manifest['api_version']}, "
              f"model={manifest['models'].get('one_pass_grading', manifest['models']['grading'])}.")
        print(f"Question {info['question']['question_number']}: {len(info['rows'])} failed answer crops; "
              f"at most {min(args.max_requests, info['max_requests'])} requests, excluding SDK retries. "
              "Each request includes the question and rubric. Filtered single answers remain for manual review.")
        print(f"Review and grading revision: {info['revision']}")
        if not args.confirm_cost:
            print("No request sent. Obtain data and cost approval before retrying.", file=sys.stderr)
            return 1
        if args.revision != info["revision"]:
            print("Revision changed since preview; no request sent.", file=sys.stderr)
            return 1
        tracker = TelemetryTracker(log_dir=info["root"] / "telemetry", config_path=manifest["model_config_path"])
        set_active_tracker(tracker)
        try:
            from .workflow import run_batch_recovery_workflow
            result = run_batch_recovery_workflow(config, path.parent, path, args.question, args.revision,
                                                 args.max_requests)
        except (OSError, ValueError, RuntimeError, KeyError) as exc:
            print(f"Batch recovery stopped: {exc}; requests may have incurred charges.", file=sys.stderr)
            return 1
        finally:
            set_active_tracker(None)
        print(f"Recovery: {result['recovered']} recovered, {result['blocked']} filtered single answers, "
              f"{result['pending']} pending; {result['requests']} calls. "
              f"History: {result['history']}. Human review remains required.")
        if result["error"]:
            print(f"Batch recovery stopped on error: {result['error']}", file=sys.stderr)
            return 1
        if result["pending"]:
            print("Request limit reached; remaining answers were not retried.", file=sys.stderr)
            return 1
        return 0
    if args.command == "retry-failed-batches":
        from .grading import inspect_failed_question_batches, retry_failed_question_batches
        from .rubric import question_key

        try:
            info = inspect_failed_question_batches(
                config, path.parent, path, summary, exclude_questions=args.exclude_question,
            )
        except (OSError, ValueError, KeyError) as exc:
            print(f"Cannot inspect batch retry: {exc}", file=sys.stderr)
            return 1
        if not info["failed"]:
            print("No failed answers to retry.")
            return 0
        manifest = info["manifest"]
        counts = [
            f"{q['question_number']}: {sum(question_key(row['question']) == question_key(q['question_number']) for row in info['failed'])}"
            for q in info["questions"] if question_key(q["question_number"]) in info["failed_keys"]
        ]
        print(
            f"Batch retry target: endpoint={manifest['endpoint']}, api_version={manifest['api_version']}, "
            f"model={manifest['models'].get('one_pass_grading', manifest['models']['grading'])}.\n"
            f"Failed answer crops by question: {', '.join(counts)}. "
            f"Up to {info['requests']} sequential requests, excluding SDK retries; "
            "each includes the question and rubric. Stops at the first error. "
            "Previously successful marks are preserved; the remaining questions require a separate resume.\n"
            f"Checkpoint SHA-256: {info['checkpoint_hash']}"
        )
        if args.exclude_question:
            print(f"Excluded questions remain unchanged: {', '.join(args.exclude_question)}.")
        if not args.confirm_cost:
            print("No request sent. Obtain user approval and rerun with --confirm-cost.", file=sys.stderr)
            return 1
        if args.checkpoint_sha256 != info["checkpoint_hash"]:
            print("Checkpoint hash does not match the approved preview; no request sent.", file=sys.stderr)
            return 1
        tracker = TelemetryTracker(log_dir=info["target"] / "telemetry", config_path=manifest["model_config_path"])
        set_active_tracker(tracker)
        try:
            retry_failed_question_batches(
                config, path.parent, path, summary, info["checkpoint_hash"],
                exclude_questions=args.exclude_question,
            )
        except Exception as exc:
            detail = _failure_detail(exc)
            print(f"Batch retry failed ({type(exc).__name__}): {detail}; requests may have incurred charges.",
                  file=sys.stderr)
            return 1
        finally:
            set_active_tracker(None)
        print("Failed question batches retried; preview resume-grading to process the remaining questions.")
        return 0
    if args.command == "retry-grading":
        from .grading import inspect_retry_grading, retry_grading

        fields = None
        if args.re_ocr_metadata:
            fields = ["ID", "CLASS", "NAME"]
        elif args.re_ocr_id:
            fields = ["ID"]

        try:
            info = inspect_retry_grading(
                config, path.parent, path, run_id=args.run,
                re_ocr_fields=fields, question=args.question,
            )
            failed_marks = info["failed_marks"]
            unmoderated_questions = info["unmoderated_questions"]
            manifest = info["manifest"]
            regions_updated = info["regions_updated"]
            target_question = info["target_question"]
            est_requests = info["estimated_requests"]
        except (OSError, ValueError, KeyError) as exc:
            print(f"Cannot inspect retry: {exc}", file=sys.stderr)
            return 1

        if (not failed_marks and not unmoderated_questions and not fields
                and not target_question and not regions_updated):
            print("All marks, moderations, and metadata are complete; no items to retry.")
            return 0

        details = []
        if regions_updated:
            details.append("approved regions updated")
        if fields:
            details.append(f"re-OCR {', '.join(fields)} ({info['num_scripts']} scripts)")
        if target_question:
            details.append(f"regrade Q{target_question['question_number']} ({info['num_scripts']} scripts + moderation)")
        if failed_marks:
            details.append(f"{len(failed_marks)} failed mark(s)")
        if unmoderated_questions:
            details.append(f"{len(unmoderated_questions)} question(s) to moderate")

        print(f"Retry target: endpoint={manifest['endpoint']}, api_version={manifest['api_version']}, "
              f"models={manifest['models']}; run={args.run or 'original'}.\n"
              f"Action plan: {'; '.join(details)}.\n"
              f"Estimated application requests: up to {est_requests}, excluding SDK retries. "
              + ("In-flight requests may incur charges." if est_requests > 0 else "No AI requests needed."))
        if info.get("id_issues"):
            print("Current saved IDs require correction before answers: " + "; ".join(
                f"Script #{issue['script_index'] + 1}, PDF page {issue['pdf_page']}: "
                + ", ".join(issue["reasons"]) for issue in info["id_issues"]
            ) + ". An explicit ID/metadata retry bypasses rejected metadata cache; "
                "saved page images are used. Incomplete answers still require resume-grading.")
        print("Affected identities and marks require review again, even if retry is interrupted; "
              "existing teacher edits are preserved.")

        if est_requests > 0 and not args.confirm_cost:
            print("No request sent. Obtain user approval and rerun with --confirm-cost.", file=sys.stderr)
            return 1

        target_dir = info["target"]
        tracker = TelemetryTracker(log_dir=target_dir / "telemetry",
                                   config_path=manifest["model_config_path"])
        set_active_tracker(tracker)
        try:
            output = retry_grading(
                config, path.parent, path, summary, run_id=args.run,
                re_ocr_fields=fields, question=args.question,
            )
            if est_requests > 0:
                tracker.write_cost_report(output)
        except Exception as exc:
            tracker.write_cost_report(target_dir)
            print(f"Retry failed ({type(exc).__name__}): {_failure_detail(exc)}; "
                  "requests may have incurred charges.", file=sys.stderr)
            return 1
        finally:
            set_active_tracker(None)

        print(f"Grading review updated at {output}. Human review is required.")
        return 0
    if args.command == "report":
        from .reporting import create_reports

        try:
            output = create_reports(config, path.parent, path, run_id=args.run)
        except (OSError, ValueError, KeyError) as exc:
            print(f"Report generation failed: {exc}", file=sys.stderr)
            return 1
        print(f"Reports saved to {output}. Review them before sharing.")
        return 0
    if args.command == "analytics":
        from .analytics import create_analytics

        try:
            output = create_analytics(config, path.parent, path, run_id=args.run)
        except (OSError, ValueError, KeyError) as exc:
            print(f"Analytics failed: {exc}", file=sys.stderr)
            return 1
        print(f"Offline statistics saved to {output}. Review them before sharing.")
        return 0
    if args.command == "ai-analysis":
        from .advanced import create_analysis
        from .grade_review import read_approved_grading
        from .suggestions import load_model_settings

        if (not args.endpoint.strip() or not args.api_version.strip()
                or any(char.isspace() for char in args.endpoint)
                or any(char.isspace() for char in args.api_version)):
            print("Amazon Bedrock endpoint and api_version must be provided", file=sys.stderr)
            return 1
        try:
            validated = read_approved_grading(config, path.parent, path, run_id=args.run)
            model = load_model_settings(args.model_config, "analytics")
            if (validated[0].parent / "ai-analysis").exists():
                raise ValueError("AI analysis already exists; preserve the existing run")
        except (OSError, ValueError, KeyError, yaml.YAMLError) as exc:
            print(f"Cannot prepare AI analysis: {exc}", file=sys.stderr)
            return 1
        print(f"Amazon Bedrock target: endpoint={args.endpoint}, api_version={args.api_version}, model={model}. "
              f"Up to {len(validated[5]) + len(validated[3]) + 1} requests send student answers and may incur charges.")
        if not args.confirm_cost:
            print("No request sent. Obtain user approval and rerun with --confirm-cost.", file=sys.stderr)
            return 1
        analysis_dir = validated[0].parent / "ai-analysis"
        tracker = TelemetryTracker(log_dir=analysis_dir / "telemetry", config_path=args.model_config)
        set_active_tracker(tracker)
        try:
            output = create_analysis(config, path.parent, path, args.model_config, args.endpoint, args.api_version,
                                     run_id=args.run)
            tracker.write_cost_report(output)
        except Exception as exc:
            tracker.write_cost_report(analysis_dir)
            print(f"AI analysis failed ({type(exc).__name__}); requests may have incurred charges.", file=sys.stderr)
            return 1
        finally:
            set_active_tracker(None)
        print(f"AI analyses saved to {output}. Human review is required.")
        return 0
    if args.command == "approve-analysis":
        from .advanced import approve_analysis, validate_analysis

        try:
            _, validated, students, questions, _ = validate_analysis(config, path.parent, path, run_id=args.run)
            print(f"Review covers {len(students)} students and {len(questions)} questions.")
            if not args.confirm_reviewed:
                print("No approval recorded. Review all feedback and rerun with --confirm-reviewed.", file=sys.stderr)
                return 1
            approve_analysis(config, path.parent, path, run_id=args.run)
        except (OSError, ValueError, KeyError) as exc:
            print(f"Analysis approval failed: {exc}", file=sys.stderr)
            return 1
        print("AI analysis approved; later changes invalidate the approval.")
        return 0
    if args.command == "advanced-report":
        from .advanced import create_advanced_report, inspect_image_report
        tracker = None
        image_info = None
        try:
            if args.reuse_infographics is not None and args.confirm_cost:
                raise ValueError("Offline --reuse-infographics cannot be combined with --confirm-cost")
            if args.infographics:
                image_info = inspect_image_report(
                    config, path.parent, path, run_id=args.run, image_model=args.image_model,
                    image_model_config=args.image_model_config, report_name=args.report_name,
                    infographic_content=args.infographic_content)
                print(f"Stability image target: {image_info['endpoint']}; model={image_info['model']}. "
                      f"Up to {image_info['request_count']} paid image requests transmit aggregate statistics "
                      "only. Generated images require human review.")
                if image_info.get("reference_required"):
                    print("ACTIVE Control Sketch: locally rendered aggregate-chart PNG references; "
                          "us-east-1 entry, reviewed US destinations us-east-1/us-east-2/us-west-2. "
                          "The live profile, lifecycle and access are checked before every request.")
                else:
                    print("This opt-in model is LEGACY and scheduled for AWS retirement on 2027-05-09. "
                          "AWS may block accounts without model usage in the preceding 30 days; "
                          "AVAILABLE metadata does not establish legacy eligibility.")
                if "estimated_cost_usd" in image_info:
                    print(f"Reviewed price: ${image_info['rates']['image']:.6f}/image; "
                          f"estimated stage cost ${image_info['estimated_cost_usd']:.6f} USD.")
                print("Review regional access and third-party terms before use. The CLI does not call "
                      "agreement/subscription APIs; model use can still bind you to provider terms. "
                      "No automatic retry or fallback is performed.")
                if not args.confirm_cost:
                    print("No request sent. Obtain approval and rerun with --confirm-cost.", file=sys.stderr)
                    return 1
                tracker = TelemetryTracker(config_path=image_info["config_path"])
                set_active_tracker(tracker)
            output = create_advanced_report(config, path.parent, path, run_id=args.run,
                                            report_name=args.report_name, infographics=args.infographics,
                                            image_model=args.image_model, image_model_config=args.image_model_config,
                                            image_revision=image_info["revision_token"] if image_info else None,
                                            reuse_infographics=args.reuse_infographics,
                                            infographic_content=args.infographic_content)
        except Exception as exc:
            if args.infographics:
                print(f"Image reporting failed ({type(exc).__name__}); attempted requests may incur charges.",
                      file=sys.stderr)
            else:
                print(f"Advanced reporting failed: {exc}", file=sys.stderr)
            return 1
        finally:
            if tracker is not None:
                set_active_tracker(None)
                if tracker.traces:
                    target = Path(image_info["report_path"])
                    if not target.is_dir():
                        from tempfile import mkdtemp
                        target = Path(mkdtemp(prefix="image-attempt-", dir=target.parent))
                    tracker.flush_jsonl(target / "telemetry")
                    tracker.write_cost_report(target)
        print(f"Advanced reports saved to {output}. Review them before sharing.")
        return 0
    if args.command == "cost-report":
        from .grading import grading_run_exists
        from .run_context import run_directory

        try:
            run_dir = run_directory(config, path.parent, args.run)
            grading_dir = run_dir / "grading"
            report_dir = grading_dir if grading_run_exists(grading_dir) else run_dir / "cost-reports"
            telemetry_files = [
                run_dir / "scan-markers" / "telemetry" / "bedrock_usage.jsonl",
                run_dir / "rubric" / "telemetry" / "bedrock_usage.jsonl",
                run_dir / "rubric" / "verification" / "telemetry" / "bedrock_usage.jsonl",
                run_dir / "regions" / "telemetry" / "bedrock_usage.jsonl",
                grading_dir / "telemetry" / "bedrock_usage.jsonl",
                grading_dir / "clustering-cost" / "telemetry" / "bedrock_usage.jsonl",
                run_dir / "ai-analysis" / "telemetry" / "bedrock_usage.jsonl",
            ]
            telemetry_files.extend(sorted((run_dir / "ai-analysis").glob("*/telemetry/bedrock_usage.jsonl")))
            telemetry_files.extend(sorted((run_dir / "rubric").glob(
                "verification-attempt-*/telemetry/bedrock_usage.jsonl")))

            tracker = TelemetryTracker(log_dir=report_dir / "telemetry")
            for tf in telemetry_files:
                if tf.exists():
                    tracker.load_existing_log(tf)

            if not tracker.traces:
                print(f"No telemetry logs found in {run_dir}.")
                return 0

            summary = tracker.get_summary()
            cost_file = tracker.write_cost_report(report_dir)
            print("============================================================")
            print("             AMAZON BEDROCK USAGE & COST REPORT             ")
            print("============================================================")
            print(f"Total API Calls:    {summary['total_calls']}")
            print(f"Total Input Tokens: {summary['total_input_tokens']:,}")
            print(f"Total Output Tokens:{summary['total_output_tokens']:,}")
            print(f"Cached Tokens:      {summary['total_cached_tokens']:,}")
            print(f"Images Generated:   {summary['total_images']}")
            cost = summary["total_cost_usd"]
            print(f"Estimated Cost:     ${cost:.4f} USD" if cost is not None else
                  f"Estimated Cost:     UNPRICED ({summary['unpriced_calls']} calls lack verified rates/usage)")
            print("------------------------------------------------------------")
            print("By Phase Breakdown:")
            for phase, p_stat in summary.get("by_phase", {}).items():
                cost = p_stat["cost_usd"]
                label = f"${cost:.4f}" if cost is not None else "UNPRICED"
                print(f"  - {phase:15}: {p_stat['calls']} calls, {p_stat['total_tokens']:,} tokens, {label}")
            print("------------------------------------------------------------")
            print("By Model Breakdown:")
            for model, m_stat in summary.get("by_model", {}).items():
                cost = m_stat["cost_usd"]
                label = f"${cost:.4f}" if cost is not None else "UNPRICED"
                print(f"  - {model:20}: {m_stat['calls']} calls, {m_stat['total_tokens']:,} tokens, {label}")
            print("============================================================")
            print(f"Detailed Excel and JSON reports written to: {cost_file.parent}")
        except Exception as exc:
            print(f"Failed to generate cost report: {exc}", file=sys.stderr)
            return 1
        return 0
    if args.command == "clean":
        from .cleanup import inspect_cleanup_targets, archive_and_clean

        try:
            info = inspect_cleanup_targets(config, path.parent, run_id=args.run,
                                           preserve_reports=not args.purge_reports)
            print(f"Target directory: {info['output_dir']} (run: {info['run_id']})")
            if not info["items"] and not info["deletion_targets"]:
                print("Output directory is empty or does not exist. Nothing to clean.")
                return 0
            print("Target contents:")
            for item in info["items"]:
                print(f"  - {item['name']} ({item['type']}, {item['size']:,} bytes, {item['files']} files)")
            print(f"Total size: {info['total_bytes']:,} bytes")
            targets = info["deletion_targets"]
            print(f"Items to delete: {', '.join(targets) if targets else '(none)'}")
            if args.run and args.purge_reports:
                print("WARNING: '.' means the entire selected child run, including reviews and reports.")
            if not args.purge_reports:
                print("Grading and region images, reviews and reports will be preserved.")
            if not args.confirm_delete:
                archive_note = "A cross-platform archive (.zip) will be created first." if not args.no_archive else "NO ARCHIVE will be created (--no-archive)."
                preserve_note = "Final reports and analytics will be preserved." if not args.purge_reports else "ALL selected outputs, reviews and reports will be deleted."
                print(f"\nSafety gate: {archive_note} {preserve_note}")
                print("No files were deleted. Obtain explicit user confirmation and rerun with --confirm-delete.", file=sys.stderr)
                return 1
            result = archive_and_clean(
                config, path.parent, run_id=args.run,
                archive=not args.no_archive,
                preserve_reports=not args.purge_reports,
                full_archive=getattr(args, "full_archive", False),
            )
            if result.get("archive_path"):
                print(f"Backup archive created: {result['archive_path']}")
            print(f"Cleaned items: {', '.join(result['deleted_items']) or '(none)'}")
            if result.get("preserved_reports"):
                print("HIL reviews, AI outputs, and final deliverables (reports/, analytics/, ai-analysis/, moodle/) were preserved.")
        except Exception as exc:
            print(f"Cleanup failed: {exc}", file=sys.stderr)
            return 1
        return 0
    if args.command == "preview-email":
        from .distribution import preview_email

        try:
            output = preview_email(config, path.parent, path, args.settings, args.recipients, run_id=args.run)
        except (OSError, ValueError, KeyError, yaml.YAMLError) as exc:
            print(f"Email preview failed: {exc}", file=sys.stderr)
            return 1
        print(f"Email preview saved to {output}. No email was sent; inspect each message and attachment.")
        return 0
    if args.command == "approve-email":
        from .distribution import approve_email, validate_preview

        try:
            _, preview, _ = validate_preview(config, path.parent, path, run_id=args.run)
            print(f"Preview contains {len(preview['messages'])} individual messages.")
            if not args.confirm_reviewed:
                print("No approval recorded. Review every message, then rerun with --confirm-reviewed.",
                      file=sys.stderr)
                return 1
            approve_email(config, path.parent, path, run_id=args.run)
        except (OSError, ValueError, KeyError, yaml.YAMLError) as exc:
            print(f"Email approval failed: {exc}", file=sys.stderr)
            return 1
        print("Email preview approved. Sending still requires separate confirmation.")
        return 0
    if args.command == "send-email":
        from .distribution import send_email, validate_preview

        try:
            _, preview, _ = validate_preview(config, path.parent, path, run_id=args.run)
            print(f"Dispatch would send {len(preview['messages'])} messages.")
            if not args.confirm_send:
                print("No email sent. Obtain explicit approval, then rerun with --confirm-send.", file=sys.stderr)
                return 1
            count = send_email(config, path.parent, path, run_id=args.run)
        except Exception as exc:
            print(f"Email sending failed ({type(exc).__name__}); inspect the delivery journal before retrying.",
                  file=sys.stderr)
            return 1
        print(f"SMTP accepted {count} messages; acceptance does not guarantee delivery.")
        return 0
    if args.command == "moodle-export":
        from .moodle import export_moodle

        try:
            output = export_moodle(config, path.parent, path, worksheet=args.worksheet,
                                   participants=args.participants, run_id=getattr(args, "run", None))
        except (OSError, ValueError, KeyError) as exc:
            print(f"Moodle export failed: {exc}", file=sys.stderr)
            return 1
        print(f"Moodle & student feedback package saved to {output}.")
        return 0
    if args.command == "prepare-regions":
        from .regions import prepare_regions

        try:
            target = prepare_regions(config, path.parent, summary["pages_per_student"])
        except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
            print(f"Region preparation failed: {exc}", file=sys.stderr)
            return 1
        print(f"Prepared {summary['pages_per_student']} page layouts in {target}")
        print("Review the layouts before grading; no AI suggestions were generated.")
        return 0
    if args.command == "review-regions":
        from .editor import RegionServer

        if not 0 <= args.port <= 65535:
            print("Port must be between 0 and 65535", file=sys.stderr)
            return 1
        try:
            server = RegionServer(config, path.parent, args.port, config_path=path)
        except (OSError, ValueError, KeyError) as exc:
            print(f"Cannot start region editor: {exc}", file=sys.stderr)
            return 1
        print(f"Open {server.origin}/#{server.token}", flush=True)
        print("Press Ctrl+C to stop the local editor.", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.server_close()
        return 0
    if args.command == "approve-regions":
        from .regions import approve_regions, verify_run

        try:
            root, manifest = verify_run(config, path.parent, path)
            print(f"Regions cover {len(manifest['pages'])} pages.")
            if not args.confirm_reviewed:
                print("No approval recorded. Review the regions and rerun with --confirm-reviewed.",
                      file=sys.stderr)
                return 1
            approve_regions(config, path.parent, path)
        except (OSError, ValueError, yaml.YAMLError) as exc:
            print(f"Region approval failed: {exc}", file=sys.stderr)
            return 1
        print("Regions approved; later changes invalidate the approval.")
        return 0
    if args.command == "suggest-scan-markers":
        from .scan_markers import inspect_marker_discovery, marker_root
        from .workflow import run_marker_workflow

        try:
            model = inspect_marker_discovery(config, path.parent, args.model_config, args.ocr_language)
        except (OSError, ValueError, yaml.YAMLError, subprocess.SubprocessError) as exc:
            print(f"Cannot prepare scan markers: {exc}", file=sys.stderr)
            return 1
        print(
            f"Amazon Bedrock target: endpoint={args.endpoint}, api_version={args.api_version}, model={model}. "
            f"One request sends {summary['pages_per_student']} images from the first student's script "
            "for printed marker discovery and can incur charges; retries may cost more. "
            "All subsequent scan OCR is local."
        )
        if not args.confirm_cost:
            print("No request sent. Obtain user approval and rerun with --confirm-cost.", file=sys.stderr)
            return 1
        root = marker_root(config, path.parent)
        tracker = TelemetryTracker(log_dir=root / "telemetry", config_path=args.model_config)
        set_active_tracker(tracker)
        try:
            output = run_marker_workflow(
                config, path.parent, args.model_config, args.endpoint, args.api_version, args.ocr_language,
            )
            tracker.write_cost_report(root)
        except Exception as exc:
            print(
                f"Scan marker discovery failed ({type(exc).__name__}): {exc}. "
                "Requests already sent may have incurred charges; preserve partial output.",
                file=sys.stderr,
            )
            return 1
        finally:
            set_active_tracker(None)
        print(f"Review {output / 'markers.json'} against {output / 'images'} and confirm first-script page order.")
        print("Edit marker text/boxes if needed, then run approve-scan-markers --confirm-reviewed.")
        return 0
    if args.command == "approve-scan-markers":
        from .scan_markers import approve_markers, load_markers

        try:
            root, _, _ = load_markers(config, path.parent, approved=False)
            if not args.confirm_reviewed:
                print(f"Review {root / 'markers.json'} and the first-script images. No approval recorded.",
                      file=sys.stderr)
                return 1
            approve_markers(config, path.parent)
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            print(f"Scan marker approval failed: {exc}", file=sys.stderr)
            return 1
        print("Printed markers and first-script order approved; changes invalidate approval.")
        return 0
    if args.command == "suggest-regions":
        from .regions import resolve_path, verify_run
        from .suggestions import generate_suggestions, load_model_settings

        if (
            not args.endpoint.strip() or not args.api_version.strip()
            or any(char.isspace() for char in args.endpoint)
            or any(char.isspace() for char in args.api_version)
        ):
            print("Amazon Bedrock endpoint and api_version must be provided", file=sys.stderr)
            return 1
        try:
            model = load_model_settings(args.model_config)
            regions_root, manifest = verify_run(config, path.parent, path)
            from .profiles import KIMI_DESTINATIONS, KIMI_PROFILE
            if model == KIMI_PROFILE:
                from .pricing import RunPricingVerifier
                rates = RunPricingVerifier(args.model_config).verify(
                    args.endpoint, model, prompt_caching=False)
                print(
                    f"US-only Kimi K3.1 Pro - Highspeed: entry=us-east-1; "
                    f"destinations={', '.join(KIMI_DESTINATIONS)}. "
                    f"Standard USD/million tokens: {rates}. Implicit caching remains enabled. "
                    f"At most {len(manifest['pages'])} requests, 8192 output tokens each; "
                    "default max reasoning, image-first single-turn Converse through Strands. "
                    "Temperature is unsupported and omitted; service-default sampling applies. "
                    "No automatic retries, repairs or fallback; incomplete/cache-usage omissions stay unpriced."
                )
        except (OSError, ValueError, yaml.YAMLError) as exc:
            print(f"Cannot prepare Amazon Bedrock suggestions: {exc}", file=sys.stderr)
            return 1
        print(
            f"Amazon Bedrock target: endpoint={args.endpoint}, api_version={args.api_version}, model={model}. "
            f"This sends {len(manifest['pages'])} page images and can incur charges; retries may cost more."
        )
        if not args.confirm_cost:
            print("No request sent. Obtain user approval and rerun with --confirm-cost.", file=sys.stderr)
            return 1
        tracker = TelemetryTracker(log_dir=regions_root / "telemetry", config_path=args.model_config)
        set_active_tracker(tracker)
        try:
            output = generate_suggestions(
                config, path.parent, path, args.model_config, args.endpoint.strip(), args.api_version.strip()
            )
            tracker.write_cost_report(regions_root)
        except Exception as exc:
            print(
                f"Amazon Bedrock suggestion generation failed ({type(exc).__name__}); "
                "requests already sent may have incurred charges.",
                file=sys.stderr,
            )
            diagnostics = regions_root / "telemetry" / "bedrock_failures.jsonl"
            if diagnostics.is_file():
                print(f"Private error details and request IDs: {diagnostics}", file=sys.stderr)
            if tracker.traces:
                tracker.write_cost_report(regions_root)
            return 1
        finally:
            set_active_tracker(None)
        print(f"Saved suggestions to {output}; human review is still required.")
        return 0
    print(
        f"Preflight passed: {summary['students']} students, {summary['absent']} absent, "
        f"{summary['pdf_pages']} pages, {summary['pages_per_student']} pages per script."
    )
    print("Human confirmation of scan order and layout is still required.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
