# Cross-Platform Architecture & Technical Design

This document details the technical design and runtime architecture of Amazon Bedrock Handwriting Grader Skills across operating systems (Linux, Windows, macOS) and local agent environments.

## 1. Design Goals

1. **Self-Contained Portability**: Every exam or assignment directory must be 100% self-contained and operable without needing to run inside the repository root.
2. **Zero System Dependencies for PDF Rasterization**: PDF page rendering must run purely in Python without requiring OS-level package managers (`apt-get install poppler-utils`, `brew install poppler`, or `winget install poppler`).
3. **Bounded Registration**: Approved reference dimensions define crop coordinates; compatible scans are registered offline before grading.
4. **Standard Cross-Platform Archival**: Backups must use standard ZIP compression compatible natively with Windows File Explorer, macOS Finder, and Linux without third-party tools.

---

## 2. Component Architecture

```
+-------------------------------------------------------------------------------+
|                                AI Agent Layer                                 |
|      (Antigravity / GitHub Copilot / Amazon Q / Cursor / Claude Code)         |
+-------------------------------------------------------------------------------+
                                      |
                                      v
+-------------------------------------------------------------------------------+
|                            CLI Layer (cli.py)                                 |
|           Resolves --exam /path/to/exam.yaml to config_dir Anchor             |
+-------------------------------------------------------------------------------+
       |                         |                           |
       v                         v                           v
+--------------------+   +-------------------+   +----------------------------+
|    PDF Engine      |   |  Usage Telemetry    |   |      Cleanup Engine        |
|  (pdf_renderer.py) |   |  (telemetry.py)   |   |        (cleanup.py)        |
+--------------------+   +-------------------+   +----------------------------+
       |                         |                           |
       +--> pypdfium2 (Primary)  +--> CallTrace journal      +--> Cross-platform .zip
       +--> pdftoppm (Fallback)  +--> cost_report.xlsx       +--> Report preservation
                                 +--> cost_summary.json      +--> Explicit safety gate
```

---

## 3. Pure-Python PDF Rendering (`pdf_renderer.py`)

### 3.1 Why `pypdfium2`?
Historically, PDF-to-image conversion required calling Poppler's external `pdftoppm` binary via `subprocess.run()`. This introduced major friction on Windows and Mac developer setups where Poppler is not installed by default.

`pypdfium2` packages Google's production C++ PDFium rendering engine inside pre-compiled binary wheels for:
- Linux (`x86_64`, `aarch64`)
- Windows (`x86_64`, `arm64`)
- macOS (`x86_64`, Apple Silicon `arm64`)

### 3.2 Dimension Parity Verification
Approved references must match their recorded dimensions. Before provider calls,
compatible scans are normalized and registered to that canvas within bounded size,
shift, rotation and scale limits. Insufficient landmarks or agreement stops grading.
Raw and registered pages and their hash-bound evidence are preserved.
At 200 DPI (`scale = 200 / 72.0`), dimensions depend on page geometry and renderer.
Verify rendered dimensions against approved layouts; do not infer identical
output from a prior provider's sample PDF. Original student/example documents
were intentionally not copied into this checkout; tests use synthetic pages.

### 3.4 Runtime and provider boundary
Python 3.11+ is required. Prefer `uv sync --frozen`; `strands-agents==1.67.0`
provides actual Strands `BedrockModel` integration for generative text/image input.
Titan embeddings use boto3 `InvokeModel` inside actual deterministic bounded
Strands tool execution; optional Stability Core images use bounded Strands
`@tool.stream` execution of `InvokeModel`, and native Web Answer uses actual
Strands `MCPClient`.
Deterministic Python wrappers retain approval gates; there is no direct SDK
inference fallback or separate model-driven orchestration request.
The CLI/browser/files remain local, with authorized inference in Amazon Bedrock;
no AWS infrastructure deployment is performed. Optional fact-checking requires a
pre-existing IAM-authenticated AgentCore Gateway WebAnswer target in us-east-1;
processing uses geographic cross-region inference within the supported geography,
not a strictly in-region guarantee. Image generation supports only exact Stability
Core in us-west-2; ordinary Word/PPT reports remain offline without model config.
Credentials use the default AWS
chain with role/Identity Center authentication, never keys in YAML/history.

### 3.3 Transparent Fallback Engine
[`src/handwriting_grader/pdf_renderer.py`](../src/handwriting_grader/pdf_renderer.py) implements dual-mode execution:
1. If `pypdfium2` is installed, it is used directly in-process with memory buffers.
2. If `pypdfium2` is absent, it automatically delegates to `pdftoppm` via system `PATH`.
3. If neither is available, it provides a clear user-facing error message instructing `pip install pypdfium2`.

---

## 4. Cross-Platform Archival (`cleanup.py`)

### 4.1 Native ZIP Archiving
Instead of POSIX-specific `.tar.gz`, [`src/handwriting_grader/cleanup.py`](../src/handwriting_grader/cleanup.py) uses Python's standard `zipfile.ZipFile` with `ZIP_DEFLATED`:
- Produces: `output_root.parent / f"grading_archive_{run_id}_{timestamp}.zip"`
- Can be inspected and extracted natively on Windows, macOS, and Linux without command-line tools.

### 4.2 Gated Safety Principles
1. **Preview First**: Running `handwriting-grader clean --exam exam.yaml` previews target directories, file counts, and total byte sizes without deleting anything.
2. **Explicit Confirmation**: Files are only deleted when `--confirm-delete` is passed.
3. **Preservation**: Approval-bound grading and region images, reviews and reports are preserved in both root and child runs by default. `--purge-reports` deletes all selected output, including an entire selected child run.
