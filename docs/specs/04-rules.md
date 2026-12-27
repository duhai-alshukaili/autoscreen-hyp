# Stage 4: Applying rules (your step 4)

These are the Option 1 rules, unchanged in substance. Only the definition of confidence differs.

## Purpose

Evaluate each applicant's reconciled facts against the criteria of the announcement they applied under, rule by rule, and derive an overall classification. The rule engine is the part of AutoScreen that must be easiest to audit, so it is deliberately simple. It is plain Python: no language model is called in this stage.

## Criteria as configuration

Each announcement has one YAML file in `config/announcements/`, for example `lecturer_prep_2025-08-31.yaml`. It holds:

- `announcement_id`, `route`, `announcement_date`, `application_open`, `application_close`, `version`, `source_document` (the announcement file name).
- `job_types`: which rule set applies to each `JobType` value in the register (`Lecturer Preparing`, `Lecturer`, `Assistant Professor`).
- `rules`: a list of rule entries, each with `id`, `title`, `criterion_text` (quoted from the announcement), `check` (the name of a registered check function), `params` (thresholds, dates, lists), `scope` (`screen` or `not_assessed`), and `severity` (`hard` or `advisory`).
- `required_documents` for the Stage 3 inventory.

The full list of rules to encode for the current announcements is in `criteria-catalogue.md`.

## Check functions

- Each `check` is a pure Python function registered by name. It receives the applicant's facts and the rule's params and returns a `RuleResult`.
- One function per kind of check (age limit, minimum GPA, minimum test score, required degree levels, equivalency present, ranking threshold, field alignment, nationality). Rules reuse functions with different params.
- A check function never reads files, never reads config directly, and never looks at other rules' results.

## RuleResult

`rule_id`, `status`, `reason` (one plain-English sentence the committee can read), `evidence` (list of `FieldValue` references used), `params_used`, `confidence`.

`status` is one of:

| Status | Meaning |
|---|---|
| `PASS` | The evidence shows the criterion is met. |
| `FAIL` | The evidence shows the criterion is not met. |
| `UNKNOWN` | Evidence is missing, unreadable, low-confidence, or conflicting, or a needed reference table has no entry. |
| `NOT_ASSESSED` | The criterion cannot be checked from documents (for example, medical fitness or supervisor recommendation). |

## Evidence rules

- Use the authority order from the catalogue: official documents (ID, certificates, transcripts, equivalency, test reports) first; CV only as weak support; register fields only as cross-checks.
- A `FAIL` must rest on at least one field from an authoritative document with confidence `HIGH` (defined in `03-cross-check.md`, step 3.4). The same holds for a `PASS`. Below that, the result is `UNKNOWN`.
- If facts conflict on a value that decides the rule (for example, two birth dates on either side of the age limit), the result is `UNKNOWN`.
- Dates: compute age in completed years on the reference date the rule names. Make the reference date and the comparison (`<`, `<=`) explicit params, because the announcements use different wording ("not exceed 30 years as of the date of publication" versus "not have reached the age of 40 at the time of application").

## Applicant classification

Apply in this order:

1. If any `hard` rule in scope `screen` is `FAIL`: **`INELIGIBLE`**.
2. Else if any `hard` rule in scope `screen` is `UNKNOWN`: **`NEEDS_REVIEW`**.
3. Else if every `hard` rule in scope `screen` is `PASS`: **`ELIGIBLE`** (pending the `NOT_ASSESSED` items, which are always listed for the committee).

Also force `NEEDS_REVIEW` if the applicant has any blocking issue from earlier stages: unlinked register row, route mismatch, `name_mismatch` on a deciding document, shared files with another applicant, or misfiled documents whose content was needed.

Advisory rules (for example, register English score disagrees with the certificate) never change the classification. They appear in the report.

Each classification carries a short `summary_reason` built from the deciding rule results, for example: "INELIGIBLE: LP-GPA failed, bachelor's cumulative GPA 2.71/4.00 on transcript page 3."

## Determinism and audit

- Evaluate rules in the order listed in the YAML. Sort applicants by register `Sno`, then folder name.
- Store the hash of each announcement YAML and reference table with every run.
- Never mutate facts inside the rule engine.

## Tests

For every rule, at least: a clear pass, a clear fail, an exact boundary on each side, missing evidence, low-confidence evidence, and conflicting evidence. Boundary examples:

- Age: birthday exactly 30 years before the announcement date; one day either side.
- GPA: 2.99, 3.00, 3.01 on a 4.0 scale; an unknown scale.
- IELTS: 5.5, 6.0, 6.5, 7.0 for each threshold; non-UKVI IELTS where UKVI is required.
- English exemption: graduation exactly two years before the announcement date; one day either side.
