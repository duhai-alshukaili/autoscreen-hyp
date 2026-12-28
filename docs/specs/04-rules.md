# Stage 4: Applying rules (your step 4)

These are the Option 1 rules, with the decisions of 28 December 2026 added. Code: `src/autoscreen/rules/` (`checks.py` the check functions, `engine.py` running and classifying, `tables.py` the reference tables).

## Purpose

Evaluate each applicant's reconciled facts against the criteria of the announcement they applied under, rule by rule, and derive an overall classification. The rule engine is the part of AutoScreen that must be easiest to audit, so it is deliberately simple. It is plain Python: no language model is called in this stage.

## Criteria as configuration

Each announcement has one YAML file in `config/announcements/`, for example `lecturer_prep_2025-08-31.yaml`. It holds:

- `announcement_id`, `route`, `announcement_date`, `application_open`, `application_close`, `version`, `source_document` (the announcement file name).
- `job_types`: which rule set applies to each `JobType` value in the register (`Lecturer Preparing`, `Lecturer`, `Assistant Professor`).
- `rules`: a list of rule entries, each with `id`, `title`, `criterion_text` (quoted from the announcement), `check` (the name of a registered check function), `params` (thresholds, dates, lists), `job_types` (empty means all), `note` (where a rule or limit does not come from the announcement), `scope` (`screen` or `not_assessed`), and `severity` (`hard` or `advisory`).
- `required_documents` for the Stage 3 inventory.

An unknown check or parameter is an error, found by `autoscreen check-config`. Files with `TEMPLATE` in the name are not loaded.

The full list of rules to encode for the current announcements is in `criteria-catalogue.md`.

## Check functions

- Each `check` is a pure Python function registered by name. It receives the applicant's facts and the rule's params and returns a `RuleResult`.
- One function per kind of check (age limit, minimum GPA, minimum test score, required degree levels, equivalency present, ranking threshold, field alignment, nationality). Rules reuse functions with different params.
- A check function never reads files, never reads config directly, and never looks at other rules' results. Reference tables are passed in.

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

- **A missing document is never a `FAIL`.** It does not prove that the degree, test or decision does not exist.
- When a rule covers several degrees, one clear failure fails it; otherwise one unknown makes it `UNKNOWN`.

## Conversion tables

"Or equivalent" is applied through two tables that the committee approves. **No official conversion exists for any country**, and published ones differ, so each entry names its source.

- **Status.** `PROPOSED`: the reason shows what the table would give, and the result stays `UNKNOWN`. `APPROVED`: the table decides, and must name `approved_by` and `approved_on`. `NOT_SUPPLIED`: a placeholder.
- **Grades** (`config/reference/gpa_scales.yaml`, rules `LP-GPA` and `IR-GPA-L`). The conversion is chosen by the **country** of the degree and the **scale**, because 65% means different things in different countries. Between two points it is `linear` or by `steps`. A degree class is used only when the documents print no GPA. The result, scale and country must all be `HIGH`. A result outside the points, or a country or scale not in the table, is `UNKNOWN`. A GPA printed out of 4 is used as it is, also when the page or another document of that degree prints a percentage (decided 28 December 2026). If only one reading gives the GPA out of 4, the result is `UNKNOWN`: the percentage does not take its place.
- **English tests** (`config/reference/english_equivalents.yaml`, rules `IR-ENG-L`, `IR-ENG-AP`, `IR-ENG-EN`). For each test it gives the lowest score that equals an IELTS band. The **test date** chooses the row, because TOEFL and PTE have changed their scoring. A score outside the limits of the row is `UNKNOWN`. Lecturer Preparation does not use this table: its announcement names UKVI IELTS and TOEFL only (`accept_equivalents` is off).

## Rankings

One file per edition in `config/reference/rankings/`, written by `autoscreen import-ranking` from a workbook. The QS editions 2017 to 2027 come from the workbook the project owner supplied on 28 December 2026. QS asks for written consent before its data is redistributed, so Git ignores the QS files.

- **Name.** Names must be equal after removing case, accents, punctuation, bracketed text and a leading "the". A similar name is often another institution or a campus abroad, so it does not count. Arabic names are not in the workbook.
- **Country** must match as well (`country_must_match`), because institutions in different countries share names. If the country is not `HIGH`, the result is `UNKNOWN`.
- **Year.** The QS edition named 2020 came out in June 2019, and the announcement says "in the year of graduation". `edition_by` says which edition counts: `named` for that year, `released` in it, or both. The project owner chose `named` on 28 December 2026: QS 2020 for a 2020 graduate. With both, they must agree, otherwise the result is `UNKNOWN`.
- **Limit.** Half of the number of institutions the edition ranks. A band passes when its worst position is within the limit, fails when its best position is outside it, and is `UNKNOWN` when it crosses the limit.
- **Which rankings.** Any one of QS, THE and Shanghai is enough to pass. A `FAIL` needs all three, so with QS alone a low rank gives `UNKNOWN`.

## How the main checks decide

| Check | `PASS` | `FAIL` | Otherwise `UNKNOWN`, for example |
|---|---|---|---|
| `english_proof` | One accepted test, or the graduate exemption, is clearly met | Every test found is clearly too low or too old, the exemption is clearly ruled out, and no file is unreadable | No test; UKVI not shown by both readings; score or date unsure; score on another scale |
| `equivalency_present` | The degree is from Oman, or a decision for that level was found | Never | Foreign or unsure country without a decision |
| `degrees_held` | A certificate, graduation letter or decision proves each level | Never | Only a transcript |
| `min_gpa` | GPA out of 4, or an approved conversion, reaches the minimum | It is clearly below | No scale; no approved conversion |
| `institution_ranked` | Any one ranking places it in the top share in the award year | All named rankings place it below | Not listed; country unsure; a rank band that crosses the limit; one ranking is missing |
| `same_field` | One field, or all fields taught at the branch | Different fields, and the branch does not teach all | A major that is not in the table |

`english_proof` reads test age as: not older than `max_test_age_years` on the reference date. A test taken exactly two years before still counts.

## Applicant classification

Apply in this order:

1. If there is a blocking issue: **`NEEDS_REVIEW`**, even if a rule failed, because the facts may belong to someone else. The summary still names the failed rules.
2. Else if any `hard` rule in scope `screen` is `FAIL`: **`INELIGIBLE`**.
3. Else if any `hard` rule in scope `screen` is `UNKNOWN`: **`NEEDS_REVIEW`**.
4. Else if every `hard` rule in scope `screen` is `PASS`: **`ELIGIBLE`** (pending the `NOT_ASSESSED` items, which are always listed for the committee).

Blocking issues are: a job type for which the announcement has no rules (`job_type_without_rules`), unlinked register row, route mismatch, `name_mismatch` on a deciding document, shared files with another applicant, or misfiled documents whose content was needed.

Advisory rules (for example, register English score disagrees with the certificate) never change the classification. They appear in the report.

Each classification carries a short `summary_reason` built from the deciding rule results, for example: "INELIGIBLE: LP-GPA failed, bachelor's cumulative GPA 2.71/4.00 on transcript page 3."

## Determinism and audit

- Evaluate rules in the order listed in the YAML. Sort applicants by register `Sno`, then folder name.
- Store the hash of each announcement YAML and reference table with every run.
- Never mutate facts inside the rule engine.

## Tests

`tests/fixtures/expected_screening.yaml` holds the result of every rule for every made-up applicant, written by hand. A property test checks that no value below `HIGH` leads to `PASS` or `FAIL`.

For every rule, at least: a clear pass, a clear fail, an exact boundary on each side, missing evidence, low-confidence evidence, and conflicting evidence. Boundary examples:

- Age: birthday exactly 30 years before the announcement date; one day either side.
- GPA: 2.99, 3.00, 3.01 on a 4.0 scale; an unknown scale.
- IELTS: 5.5, 6.0, 6.5, 7.0 for each threshold; non-UKVI IELTS where UKVI is required.
- English exemption: graduation exactly two years before the announcement date; one day either side.
