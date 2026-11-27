"""Deterministic approval gates around Strands-backed model stages."""

from pathlib import Path

from .grading import approved_inputs, grade_exam


def run_grading_workflow(config, config_dir, config_path, model_config_path,
                         endpoint, api_version, summary, *, mode="batch",
                         batch_concurrency=3, grade_function=grade_exam,
                         continue_on_image_policy_block=False):
    approved_inputs(config, config_dir, config_path)
    return Path(grade_function(
        config, config_dir, config_path, model_config_path, endpoint, api_version, summary,
        mode=mode, batch_concurrency=batch_concurrency,
        continue_on_image_policy_block=continue_on_image_policy_block,
    ))


def run_batch_recovery_workflow(config, config_dir, config_path, question, revision, max_requests):
    from .batch_recovery import inspect_batch_recovery, recover_question_batches

    info = inspect_batch_recovery(config, config_dir, config_path, question)
    if info["revision"] != revision:
        raise ValueError("Grading or review changed after preview")
    result = recover_question_batches(
        config, config_dir, config_path, question, revision, max_requests,
    )
    return {**result, "history": str(result["history"])}


def run_marker_workflow(config, config_dir, model_config_path, endpoint, api_version,
                        language="eng"):
    from .scan_markers import discover_markers, inspect_marker_discovery

    inspect_marker_discovery(config, config_dir, model_config_path, language)
    return discover_markers(
        config, config_dir, model_config_path, endpoint, api_version, language,
    )
