# Data model

Pydantic v2 models shared across stages, in `src/autoscreen/models.py`. Field lists below are the contract; keep this file and the code in sync.

| Model | Key fields | Produced by |
|---|---|---|
| `RegisterRow` | sno, candidate_name, register_id, country, english_self_reported, job_code, specialization, job_type, program_code | Stage 0 |
| `SourceFile` | file_id, applicant_folder, rel_path, sha256, size, ext, real_format, application_number, slot_label, upload_uuid, original_name, duplicate_of, flags | Stage 0 |
| `PageImage` | file_id, page, png_paths (reader, transcriber), image_size, source_size, rotation, orientation_confidence, flags, text_layer | Stage 0 |
| `ModelCall` | model, digest, prompt_id, prompt_version, options, cache_key, outcome (ok, read_failed), raw_response, seconds | Model client |
| `PageValues` | the schema in `01-first-reading.md`, step 1.1: doc_type, person fields, degrees, english_test, equivalency, employment | Stages 1 and 2 |
| `Transcription` | file_id, page, model, text, flags, seconds | Stage 1 |
| `PageReading` | file_id, page, role (first, image_reading_1, second), route (image, text_layer, arabic), models, prompt_versions, values, outcome (ok, read_failed) | Stages 1 and 2 |
| `Applicant` | applicant_id (application number), route, folder_name, register_row, files, link_score, issues | Stage 0 |
| `IngestResult` | route, applicants, pages (file_id to `PageImage` list), skipped_files, register_rows_without_folder, issues | Stage 0 |
| `TextRead`, `FieldsRead` | text or values, calls (every attempt) | Model client |
| `ReadFailure` | kind (cut_off, schema_ignored, empty, model_error), detail, calls | Model client |
| `Document` | doc_id, file_id, pages, doc_type, degree_level, slot_label, flags | Stage 3 |
| `Inventory` | applicant_id, required (type to status), extras, unknowns, issues | Stage 3 |
| `FieldValue` | field, degree_level, value, scale, doc_id, page, first (raw, label), second (raw, label), third (raw), checks (id, passed), confidence, flags, notes | Stage 3 |
| `DegreeFacts` | level, level_evidence, title, major, field_code, institution, country, award_date, gpa_raw, gpa_scale, gpa_4, classification, award_evidence, equivalency_evidence, has_equivalency, supporting_docs | Stage 3 |
| `EnglishFacts` | test, overall, sections, test_date, is_ukvi, module, doc_id | Stage 3 |
| `ApplicantFacts` | identity (names, civil_id, dob, nationality), degrees, english, employment, register_checks, conflicts | Stage 3 |
| `PageCheck` | file_id, doc_id, page, route, first_type, second_type, flags | Stage 3 |
| `ApplicantCheck` | applicant, documents, inventory, pages, values (every value on every page), facts, issues, screening (empty after `inventory`) | Stages 3 and 4 |
| `RuleResult` | rule_id, status, reason, evidence refs, params_used, confidence | Stage 4 |
| `Screening` | applicant_id, classification, summary_reason, rule_results, blocking_issues | Stage 4 |
| `Issue` | applicant_id (empty for the whole run), stage (0 to 5), code, message, severity (info, warn, block) | All |
| `RunManifest` | see Stage 5 | Stage 5 |

Enums: `PageType`, `DocType`, `DegreeLevel`, `Confidence` (HIGH, MEDIUM, LOW, CONFLICT), `RuleStatus` (PASS, FAIL, UNKNOWN, NOT_ASSESSED), `Classification` (ELIGIBLE, INELIGIBLE, NEEDS_REVIEW), `Route`, `JobType`.

All models are immutable (`frozen=True`), reject unknown fields, and serialize with sorted keys.

## Rules the models enforce

- **Two type lists.** `PageType` holds the 12 values a reader may return for a page. `DocType` is the type of a whole document, set in Stage 3. It has the same 12, plus the types with a level (`BACHELOR_CERT`, `BACHELOR_TRANSCRIPT`, and the same for `MASTER` and `PHD`) and `UNREADABLE`. A document stays `DEGREE_CERTIFICATE` or `TRANSCRIPT` when its degree level is not `HIGH`.
- **A failed read is not an empty page.** A `PageReading` with outcome `read_failed` cannot hold values, and one with outcome `ok` must hold them.
- **Null must be stated.** Every key in `PageValues` and its parts is required. A value is always an object, and its `raw` is null when the page does not show it. If a model leaves a key out, validation fails and the client treats it as "schema ignored". It is not read as "the page does not show this".
- **Printed values are text.** `raw` is a string or null, never a number, including for GPAs and bands. `is_ukvi` holds the printed UKVI wording. `degree_level` and `doc_type` are categories with no `raw` or `label`, and `mrz_lines` is a list of strings.
- **A checked value is text or empty.** `FieldValue.value` is a string: a date is `YYYY-MM-DD`, or a year alone. It is empty when the readings differ or a check rejected them; both readings stay in `first` and `second`.
- **Unsure is not "no".** `has_equivalency` is empty when a page may be an equivalency decision but its type is unsure.
- **Confidence is a level, never a number.** `RuleResult.confidence` is empty when no value was available or the rule is not assessed.
