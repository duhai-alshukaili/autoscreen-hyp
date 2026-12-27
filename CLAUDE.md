# AutoScreen (Option 4: local models read, Python decides)

## What this project is

AutoScreen screens applicants for academic posts at the University of Technology and Applied Sciences (UTAS). It reads each applicant's uploaded documents, works out what each document is, extracts the facts the eligibility rules need, applies the rules of the relevant announcement, and returns a classification with evidence for the recruitment committee.

This repository implements **Option 4**, in its final form after trials on real pages:

1. Tesseract detects the orientation of each page, and Python turns it upright. Tesseract reads no text.
2. **First reading.** `qwen3-vl:8b-instruct` reads the page image. If the degree details are in Arabic, `nuqta-ocr` transcribes the page and `gemma4:e2b` picks the fields from that text instead.
3. **Second reading.** `gemma4:e2b` reads every page image without seeing the first answer.
4. Python checks and compares the readings, then applies the Option 1 rules.

All models run on the university's own Ollama server. Option 1 read text with Tesseract and keyword patterns and lost most of the data on scanned documents, so do not bring that part back. Its rules, normalizers, register linking and reports are sound and should be reused.

**Models read. Python decides.** No model output may state or influence a verdict except through a checked field value.

AutoScreen is decision support. It never makes the final decision. The committee does.

## Hard constraints (do not break these)

1. **Local models only.** The only model service is the Ollama server in `config/settings.yaml`. Never add a cloud model, a cloud OCR service, or a hosted API, and never use an Ollama model whose name ends in `cloud`. All calls go through `src/autoscreen/llm/client.py`.
2. **Reproducible through the cache.** Model output can vary, so every raw response is cached. The same inputs, config and warm cache must give identical outputs apart from the run timestamp and folder name. Always sort; never rely on dict or filesystem order.
3. **Never read real applicant data.** Real files are kept outside this repository; inside it, `data/`, `runs/`, `trials/` and `.cache/` are denied in `.claude/settings.json`. Do not try to work around this (for example by printing file contents from a Python script). Develop and test only with the synthetic fixtures under `tests/fixtures/`. The human runs the pipeline on real data.
4. **Rules live in config, not code.** Thresholds, dates, country lists, prompts, model names, GPA conversions and ranking tables go in `config/`. Code reads them. A new announcement should need a new YAML file, not a code change.
5. **Uncertainty goes to review, never to rejection.** If evidence is missing, unreadable, conflicting or not confirmed, the rule result is `UNKNOWN` and the applicant goes to `NEEDS_REVIEW`. Only a clear, high-confidence failure on an authoritative document may produce `INELIGIBLE`.
6. **Every verdict cites its evidence**: the source file, page, the raw text, both readings, the checks applied, and the confidence level.
7. **Do not invent facts.** No made-up ranking positions, GPA conversion factors, or country lists. If a reference table is missing, leave a clearly named placeholder file and report the gap.
8. **Never trust a model's own confidence.** Confidence comes from agreement between independent readings and from checks in Python.
9. **A failed read is not an absent value.** Report it as an issue. Never turn it into `null`.
10. **Keep the cross-check blind.** Never pass the transcription or an earlier value to the second reader. Never ask a model to settle a disagreement, tidy OCR text or translate a value.

## Pipeline overview

```
files -> page images -> upright (Tesseract, orientation only)
      -> [qwen3-vl] first reading ---- Arabic degree details? ----> [nuqta-ocr] text -> [gemma4] fields
      -> [gemma4] blind second reading of every page image
      -> Python: normalize, check, compare, set confidence -> rules -> classification -> report
```

Each stage has its own spec. **Read the matching spec before you write or change code for that stage:**

| Stage | Spec | Package |
|---|---|---|
| 0. Files to upright page images | `docs/specs/00-pages-and-images.md` | `src/autoscreen/ingest/` |
| Model client (used by 1 and 2) | `docs/specs/llm-client.md` | `src/autoscreen/llm/` |
| 1. First reading | `docs/specs/01-first-reading.md` | `src/autoscreen/read/` |
| 2. Second reading | `docs/specs/02-second-reading.md` | `src/autoscreen/read/` |
| 3. Cross-check, confidence, facts | `docs/specs/03-cross-check.md` | `src/autoscreen/verify/`, `normalize/`, `classify/` |
| 4. Applying rules | `docs/specs/04-rules.md` and `docs/specs/criteria-catalogue.md` | `src/autoscreen/rules/` |
| 5. Returning results | `docs/specs/05-results.md` | `src/autoscreen/report/` |
| Evaluation | `docs/specs/06-evaluation.md` | `src/autoscreen/evaluate/` |

Data contracts shared by all stages (the Pydantic models) are described in `docs/specs/data-model.md`. Keep the models and that file in sync.

## Recruitment routes in scope

- `LECTURER_PREP`: Lecturer Preparation Programme (bachelor's holders, sponsored master's abroad).
- `INTERNAL_REPLACEMENT`: non-academic UTAS staff moving into Lecturer or Assistant Professor posts.
- `ACADEMIC_FACULTY`: external candidates. **Criteria not yet supplied.** Create the route skeleton only; do not guess its rules.

## Tech stack

- Python 3.11+, packaged with `pyproject.toml`, source in `src/autoscreen/`, managed with `uv` (or `venv` plus `pip` if `uv` is unavailable).
- PDF and page rendering: PyMuPDF. Images: Pillow.
- Orientation: the `tesseract` program with `--psm 0` only, called as a subprocess. No `pytesseract` text functions.
- Model server: Ollama at `http://192.168.0.161:11434`, one RTX 4060 with 8 GB. Only small models fit, one at a time, so expect misreadings and rely on the checks.
- Models: Ollama over its native HTTP API with `httpx`. No LangChain or other agent framework.
- Data: Pydantic v2 models, PyYAML for config, openpyxl for Excel in and out, python-docx to read announcements, python-dateutil, rapidfuzz for name matching.
- Reports: Jinja2 HTML templates, openpyxl workbook, JSON.
- CLI: Typer (or argparse). Tests: pytest, with coverage. Lint and format: ruff. Types: mypy on `src/`.

Ask before adding any dependency not listed here.

## Repository layout

```
CLAUDE.md                 this file
docs/specs/               stage specs, criteria catalogue, data model
docs/source/              announcements and criteria files (no personal data)
docs/open-questions.md    ambiguities for the committee
config/
  settings.yaml           server address, models, image size, thresholds, cache location
  announcements/          one YAML per announcement (criteria, dates, route)
  prompts/                supplied prompts; change the version when you change one
  reference/              GPA scales, country lists, field taxonomy, rankings
src/autoscreen/           package code, one subpackage per stage, plus cli.py
tests/unit/               one test module per rule, check and normalizer
tests/fixtures/           synthetic applicants and documents only
tools/                    server check and the scripts used in the trials, run by the human
reference/                earlier code (option1/, option2/), if any. Read only: copy what you need into src/ and tests/,
                          never import from it, and exclude it from pytest, ruff and mypy
data/                     never used for real data; denied to Claude as a safeguard
runs/                     run outputs (gitignored, denied to Claude)
.cache/                   page images and model responses (gitignored)
```

## Commands

- Install: `uv sync`
- Tests: `uv run pytest -q` (single test: `uv run pytest tests/unit/test_rules_age.py -q`)
- Lint and types: `uv run ruff check . && uv run ruff format --check . && uv run mypy src`
- Tests that use the real Ollama server, on synthetic fixtures only: `uv run pytest -q -m ollama`
- Run on fixtures: `uv run autoscreen screen --route LECTURER_PREP --input tests/fixtures/applicants --register tests/fixtures/applicants.xlsx --out /tmp/autoscreen-run`

Run the relevant tests after every change. Run the full suite plus lint and types before saying a stage is done.

## How to work in this repo

- Work one stage at a time, in pipeline order. Start each stage in plan mode, write the plan, and wait for approval before coding.
- Write tests first for rules and normalizers, including boundary cases (exact thresholds, exact dates).
- Keep functions pure where possible; isolate file I/O at the edges.
- Every rule, check and prompt has a stable ID (for example `LP-AGE`, `CHK-MRZ-DOB`, `PROMPT-IELTS`). IDs appear in outputs, so never renumber them; deprecate instead.
- Log with the standard `logging` module. Never log names, ID numbers or dates of birth at INFO level or above.
- When the spec and the announcement disagree, or a rule is ambiguous, do not pick silently. Add the question to `docs/open-questions.md` and make the behavior a config switch.
- Update the spec when you change behavior. Specs are the source of truth for the committee, not the code.

## Known data quirks (from the sample set)

- Folders: `<input>/<ROUTE>/<Applicant Name>/`. Names may contain double spaces.
- File names: `<application number>_<slot label><36-character UUID><original file name>`. Slot labels seen: `Bachelor`, `Bachelor_Tanscript_`, `Master`, `Master_Tanscript_`, `IELTS`, or none (ID, CV, other). Note the misspelling "Tanscript"; match it as is.
- Slot labels are unreliable: one IELTS slot holds an ICDL certificate; one file fills both the Bachelor and Bachelor transcript slots.
- Most PDFs are scans with no text layer. Many are readable to the eye but have patterned security backgrounds, stamps, or phone-photo lighting.
- Some PDFs declare a huge page size (about 2,229 by 3,313 points). Size images by pixels, never by DPI.
- Some certificates are scanned sideways.
- Transcripts and IELTS forms print student, candidate or passport numbers that models mistake for the civil number.
- Some pages print dates in both the Hijri and Gregorian calendars.
- Some ID card images are only about 340 to 400 pixels wide.
- Some ID card scans include the back, whose machine-readable zone has check digits. Use it to confirm the birth date.
- UK transcripts may give percentages or a degree class and no GPA.
- Formats: PDF, JPG, JPEG, PNG; extensions in mixed case (`.PDF`, `.JPG`).
- Some documents and original file names are in Arabic.
- Duplicate uploads (same bytes, different UUID) and missing documents occur.
- One scan is about 33 MB. Stream pages; never load a whole large PDF into memory at full resolution.
- `applicants.xlsx` columns: `Sno, Candidate Name, ID, Country, English, JobCode, Specialization, JobType, Program Code`. `English` is self-reported and sometimes empty; treat it as a claim to check, never as evidence.
