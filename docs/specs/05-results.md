# Stage 5: Returning results

## Purpose

Present the screening outcome so the committee can check every verdict against its source quickly, record their own decision, and keep an audit trail. The output should make it harder, not easier, to accept a machine verdict without looking.

## Run folder

Every run writes to a new folder `runs/<YYYYMMDD-HHMMSS>_<route>/` (or the `--out` path). Never overwrite an earlier run.

```
manifest.json
screening_summary.xlsx
applicants/<application number>.json
applicants/<application number>.html
issues.csv
run.log
```

### Run folder of `autoscreen inventory`

This command stops after Stage 3 and writes these files. All of them hold applicant data.

| File | Contents |
|---|---|
| `applicants/<application number>.json` | The full Stage 3 record (`ApplicantCheck`) |
| `fields.csv` | One row per value and page, and one for each page type: both readings with their labels, the third reading, checks failed and passed, confidence, flags, and whether a fact rests on it |
| `documents.csv` | One row per document: pages, type, level, slot, flags |
| `checklist.csv` | One row per applicant and required document, with its status |
| `issues.csv` | One row per issue |
| `run.json` | Route, announcement, the date used as today, and counts. No timestamp, so a rerun with a warm cache gives identical files |

### Run folder of `autoscreen screen`

The same files, with the screening result inside each applicant's JSON, plus those below. A rerun with a warm cache gives identical files, the workbook included. Not built yet: `manifest.json`, `import-review`, and scoring of rules and applicants.

| File | Contents |
|---|---|
| `screening_summary.xlsx` | The workbook for the committee, described below |
| `applicants/<application number>.html` | The page for one applicant, described below |
| `screening.csv` | One row per applicant: classification and summary reason |
| `rules.csv` | One row per rule and value it rests on: status, reason, confidence, value, printed text, file and page |

`run.json` also holds the announcement version, the hash of every config and reference file (`config_hashes`), and counts by classification.

`autoscreen check-config` validates the announcement and reference files. It lists the tables that are missing and those that are only proposed.

`--as-of <date>` sets the date used as today. Give the same date to repeat an earlier run exactly. `--reference <folder>` uses other reference tables.

## manifest.json

Run id and timestamp, route, announcement id and version, SHA-256 of every config and reference file used, AutoScreen version and git commit, Python version, Ollama version, model names and digests, prompt versions, model options, input folder fingerprint (sorted list of file hashes), counts by classification.

## Per-applicant JSON

The full record: register row, document inventory, every `Document` with type, confidence and evidence, every `FieldValue`, reconciled `ApplicantFacts`, every `RuleResult`, the classification, `summary_reason`, and issues. This is the machine-readable source of truth; the workbook and HTML are views of it. Validate it against the Pydantic schema before writing.

## screening_summary.xlsx

| Sheet | Contents |
|---|---|
| `Summary` | One row per applicant, with a link to the HTML page: Sno, application number, name, route, job type, specialization, classification, summary reason, one column per rule ID showing `PASS`, `FAIL`, `UNKNOWN` or `NOT_ASSESSED`, count of issues. Then three empty columns for the committee: `Committee decision`, `Reviewer`, `Reason`. The criteria that were checked come first. Color coding by status; the legend is on `Run info`. Freeze header row and name column. |
| `Rule details` | One row per applicant per rule: status, reason, the value used, source file, page, raw text, confidence. |
| `Documents` | One row per document: applicant, file name, slot label, detected type, confidence, flags (misfiled, duplicate, multi-document, low quality). |
| `Issues` | One row per issue: applicant, stage, code, description, severity. |
| `Not assessed` | The criteria AutoScreen does not check, per route, so the committee does not assume they were checked. |
| `Run info` | Key manifest values. |

## Per-applicant HTML report

A single self-contained file (inline CSS, no external links) with:

1. Header: name, application number, route, job type, classification and summary reason.
2. Criteria table: each rule with status, reason, value, and a link to its evidence.
3. Evidence panel: for each cited value, the full page image, as turned upright, beside both readings, the transcription with the value highlighted on Arabic pages, any `third_reading_differs` note, and the checks that passed or failed, so the reviewer sees the source, not just the reading. Downscale pages to about 1,200 pixels and embed each page once.
4. Document inventory with flags.
5. Criteria not assessed.
6. Footer: run id, announcement version, and the statement that this is decision support and the committee decides.

Pages that no criterion uses are listed as well, closed, so that the reviewer can look for what the readers missed. Files that share a name also show their upload slot. Text from a document is escaped in the HTML and never becomes a formula in the workbook.

Embed page images as base64. Because these files contain personal data, they stay inside `runs/` and are never committed.

## Committee review loop

Provide `autoscreen import-review --run <run folder> --workbook <reviewed xlsx>`:

- Reads the committee columns from the `Summary` sheet.
- Writes `review.json` to the run folder: for each applicant, machine classification, committee decision, reviewer, reason, and whether it is an override.
- Refuses to import if the workbook's run id does not match the folder.

## Evaluation against ground truth

See also `06-evaluation.md`, which adds the model-specific measures.

Provide `autoscreen evaluate --run <run folder> --truth <truth.csv>`, where the truth file holds the committee's independent field values and per-rule verdicts. Report:

- Field-level exact-match accuracy (date of birth, GPA, IELTS band, degree level, institution).
- Per-rule accuracy and a confusion table of `PASS`, `FAIL`, `UNKNOWN` against truth.
- Applicant-level precision and recall for `ELIGIBLE`, and the false-ineligible rate (the main safety metric).
- Share of applicants routed to `NEEDS_REVIEW`.
- Accuracy split by document language and by file format, to show uneven performance.

Write results as `evaluation.json` and a short `evaluation.md`.

## CLI summary

| Command | Purpose |
|---|---|
| `autoscreen inventory` | Stages 0 to 3, without rules: list documents, types, duplicates, misfiles, missing items |
| `autoscreen read` | Stages 0 to 2 only: write both readings to a CSV (see `06-evaluation.md`) |
| `autoscreen screen` | Full pipeline |
| `autoscreen import-review` | Record committee decisions |
| `autoscreen evaluate` | Score a run against ground truth |
| `autoscreen import-ranking` | Turn a workbook of ranking editions into reference files |
| `autoscreen check-config` | Validate announcement and reference files, list missing reference data |

Console output during a run shows progress and counts only, never personal data.

## Tests

- Snapshot test: workbook and JSON for the fixture set match a stored golden copy (ignoring timestamps).
- Determinism test: two runs on the same fixtures with a warm model cache give identical outputs apart from run id and timestamps.
- HTML report opens without network access and contains no external URLs.
