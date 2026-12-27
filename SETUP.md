# Setting up AutoScreen Option 4

The model trials are finished, and this folder now describes the final design. The next step is to build it with Claude Code.

| Step | What does it |
|---|---|
| 1. Turn each page upright | Tesseract detects orientation only; it reads no text |
| 2. First reading | `qwen3-vl:8b-instruct` reads the image. If the degree details are in Arabic, `nuqta-ocr` writes out the page and `gemma4:e2b` picks the fields from that text |
| 3. Second reading | `gemma4:e2b` reads every page image without seeing the first answer |
| 4. Check, compare, apply the rules | Python, with the Option 1 rules |

A value counts only when both readings agree and pass Python's checks. Anything else goes to manual review. In the trials, that was about a third of the values.

## 1. Start the project

### Create two folders, side by side

| Folder | Holds | Seen by Claude Code? |
|---|---|---|
| `autoscreen-llm` | The project: this package and the code | Yes |
| `autoscreen-data` | Applicant files, `applicants.xlsx`, trial results, reference values, run outputs | **No, never** |

Claude Code sends what it reads to its provider. Only your Ollama server should read the real pages, so nothing from `autoscreen-data` may be copied into `autoscreen-llm`.

1. Unzip this package and copy everything inside `claude-code-option4` into `autoscreen-llm`. Include the hidden `.claude` folder and `.gitignore`.
2. Copy the parts of Option 1 and Option 2 listed below.
3. Open `autoscreen-llm` in VS Code. In its terminal, run:
   ```
   git init
   git add .
   git status
   ```
   Read the list of files. If it shows an applicant's name or document, remove that file from the folder first and run `git add .` again. Then run `git commit -m "Start Option 4"`.

### From Option 1

**The instruction files:** copy nothing. This package already has the updated rules, criteria catalogue, announcements and criteria files. The one exception is `docs/open-questions.md`: if you or the committee wrote answers in it, copy yours over the one here.

**The code you built:** copy it into `reference/option1/`, not into `src`. Claude Code reads it there and carries over what still fits. Your folder names may differ slightly from these.

| Copy from your Option 1 project | To | Why |
|---|---|---|
| `src/autoscreen/rules/` | `reference/option1/src/autoscreen/rules/` | The eligibility rules, the most valuable part |
| `src/autoscreen/normalize/` | the same path under `reference/option1/` | Dates, digits, names, GPA scales |
| `src/autoscreen/ingest/` | the same | Reading folders, duplicates, matching to `applicants.xlsx` |
| `src/autoscreen/report/` | the same | Workbook and HTML reports |
| `src/autoscreen/models.py`, `cli.py` | the same | Needed to understand the code above |
| `tests/` | `reference/option1/tests/` | Tests for the rules and normalizers |
| `config/announcements/` | `reference/option1/config/announcements/` | The announcement settings |
| `config/reference/` tables that the committee supplied or approved | `config/reference/` (used directly) | Rankings, GPA conversions, fields |

Before copying `tests/`, make sure that it holds only made-up applicants. If you ever added a real document there to try something, leave it out.

| Leave behind | Why |
|---|---|
| `src/autoscreen/ocr/`, `classify/`, `extract/` and `config/lexicons/` | This is the Tesseract and keyword part that missed most of the data |
| `CLAUDE.md`, `docs/specs/`, `.claude/`, `config/settings.yaml`, `pyproject.toml` | They describe the old design and would conflict with this package |
| `data/`, `runs/`, `.cache/`, any `.xlsx` | They may hold applicant data |
| `.git/`, `.venv/` | The new project creates its own |

If you did not build any Option 1 code, skip this. Claude Code will write these parts from the specs.

### From Option 2

**Into the project:** copy nothing. This package already has the test scripts, and the models are installed on your server, not in a folder.

If you also used the Option 2 prompts to build code, copy only its `src` and `tests` folders into `reference/option2/`. The part that talks to Ollama could save some work.

**Into `autoscreen-data`:** these hold applicant data.

| Copy | To |
|---|---|
| The 24 applicant files you used in the trials | `autoscreen-data/trial/` |
| Your trial spreadsheets and the folders of saved page text (their names end in `_text`) | `autoscreen-data/old-trials/` |
| `allowed_marked.csv`, from `reference-results` in this project's Library | `autoscreen-data/` |
| The applicant folders and `applicants.xlsx` | `autoscreen-data/` |

### What you should have

```
autoscreen-llm/                    autoscreen-data/
  .claude/                           LECTURER_PREP/
  .gitignore                         INTERNAL_REPLACEMENT/
  CLAUDE.md                          applicants.xlsx
  SETUP.md, README.md                trial/
  config/                            old-trials/
  docs/                              allowed_marked.csv
  server/
  tools/
  reference/option1/   (if you built Option 1 code)
```

Claude Code creates `src/`, `tests/` and `pyproject.toml` in Phase 1.

**If you already put an earlier Option 4 version in a project** and want to keep using it, commit your work, delete `01-transcription.md`, `02-fields-from-text.md` and `06-model-trial.md` from `docs/specs/`, and copy this package over it.

## 2. Check the tools

1. **Tesseract** must be installed on the computer that runs AutoScreen. You may still have it from Option 1. Run `tesseract --list-langs`; the list must include `osd`, which is the orientation data.
2. **The three models** must be on the server. In the VS Code terminal, run:
   ```
   uv run tools/check_ollama.py --ocr-models nuqta-ocr --models qwen3-vl:8b-instruct gemma4:e2b
   ```
   This uses a made-up page only. If a model is missing, see appendix A.

`qwen3-vl:4b-instruct` is no longer needed. To free space, run `ollama rm qwen3-vl:4b-instruct` on the server.

## 3. Build with Claude Code: reading

Use plan mode for each phase. Review the plan, approve it, check the result, and commit. Use `/clear` between phases.

### Phase 1: Scaffold and test documents

> Read CLAUDE.md and every file in docs/specs/ and config/. If reference/option1/ or reference/option2/ exists, list which of its modules can be ported as they are, which need changes, and which to leave out. Port by copying into src/ and tests/, never by importing from reference/. If src/ already exists, compare it with the specs too. Then plan the project scaffold, the models in data-model.md, loading of config/settings.yaml, and a generator for made-up test documents: an English certificate, an Arabic certificate with dates in both calendars, the same Arabic certificate turned sideways, a bilingual graduation notice, a transcript with semester and cumulative GPAs and a student number, a page listing two degrees, a patterned background, a very small ID card, an ID card back with a valid machine-readable zone, an IELTS form with a candidate number and separate name boxes, a PDF with an oversized page, and an ICDL certificate in the IELTS slot. Do not write code until I approve the plan.

Check: tests pass, and every name and number in the test documents is invented.

### Phase 2: Upright pages and the model client

> Implement docs/specs/00-pages-and-images.md and docs/specs/llm-client.md, tests first, using a fake server for unit tests. Then run the tests marked ollama against the real server on the made-up documents and show me the time per page.

Check: the sideways certificate comes out upright, a public address and a cloud model are refused, and a second run makes no model calls.

### Phase 3: The two readings

> Implement docs/specs/01-first-reading.md and docs/specs/02-second-reading.md, tests first, using the prompts in config/prompts/ as they are. Include a test proving that the request to the second reader contains nothing from the first reading. Then build the autoscreen read command, and the part of autoscreen evaluate that scores a readings file, as described in docs/specs/06-evaluation.md. Run both on the made-up documents and show me the scores.

Check: only the pages with Arabic degree details went through `nuqta-ocr`.

## 4. Checkpoint: try the new prompts on real pages

The prompts have changed since the trials and have not been tested. Check them here, before building the rest. Run these yourself in a terminal, **not through Claude Code**. Replace `<data>` with the path to `autoscreen-data`.

1. Read the 24 trial files again:
   ```
   uv run autoscreen read --input <data>/trial --out <data>/readings1.csv
   ```
2. Read the Arabic pages once more, with qwen picking the fields from the text:
   ```
   uv run autoscreen read --input <data>/trial --only-arabic --arabic-field-reader qwen3-vl:8b-instruct --out <data>/readings2.csv
   ```
3. Score both. `allowed_marked.csv` holds the reference values:
   ```
   uv run autoscreen evaluate --run <data>/readings1.csv --truth <data>/allowed_marked.csv
   uv run autoscreen evaluate --run <data>/readings2.csv --truth <data>/allowed_marked.csv
   ```

| Look for | Then |
|---|---|
| Wrong and missed counts no higher than in the trials (table in `docs/specs/06-evaluation.md`) | Continue. If they are clearly higher, stop and correct the prompts first |
| On Arabic pages, qwen does at least as well as gemma4 at picking the fields | Set `arabic_field_reader: qwen3-vl:8b-instruct` in `config/settings.yaml`. The two readings then use different models throughout, which makes their agreement stronger evidence |
| On Arabic pages, qwen does worse | Keep gemma4. The extra checks for this case are in `docs/specs/03-cross-check.md`, step 3.5 |

The reference values were read by Claude and no second person has confirmed them, so check a few pages against the documents yourself.

## 5. Build with Claude Code: deciding

### Phase 4: Cross-check

> Implement docs/specs/03-cross-check.md, tests first. Then show me, for each made-up applicant, every deciding field with both readings, the checks and the confidence.

Check: a student number that both readers give as the civil number is dropped, an Arabic value and its English translation do not count as agreement, and a degree class gives no 4.0 GPA.

### Phase 5: Rules

> Implement docs/specs/04-rules.md and docs/specs/criteria-catalogue.md, porting from reference/option1/ where possible. Create one YAML file per announcement, quoting the criteria from docs/source/. Write boundary tests for every rule first. Then show me the result of each rule for each made-up applicant.

Check: only HIGH values lead to PASS or FAIL.

### Phase 6: Reports and evaluation

> Implement docs/specs/05-results.md and complete autoscreen evaluate as described in docs/specs/06-evaluation.md. Run the full pipeline on the made-up applicants twice and confirm that the second run makes no model calls and gives the same results.

Check: open one HTML report and confirm that each value sits beside its page image.

## 6. Acceptance test before real use

1. **Prepare reference values** for the four sample applicants who were not in the trials, in the same columns as `allowed_marked.csv`. A person should write or confirm them without looking at the tool's answers.
2. **Run the full tool** on all eight applicants, once for each route:
   ```
   uv run autoscreen screen --route LECTURER_PREP --input <data>/LECTURER_PREP --register <data>/applicants.xlsx --out <data>/runs
   uv run autoscreen screen --route INTERNAL_REPLACEMENT --input <data>/INTERNAL_REPLACEMENT --register <data>/applicants.xlsx --out <data>/runs
   ```
3. **Score each run** with `autoscreen evaluate`, giving it the run folder and both reference files.

**Use the tool for a real round only if no `HIGH` value is wrong.** If one is, find out which check should have caught it before continuing. Repeat this test whenever a model, a prompt or the Ollama version changes.

To report a problem to Claude Code, describe it without names or numbers.

## What this will not solve

- **Rankings, GPA conversion and approved fields** still need tables from the committee. Until then, those rules send applicants to review, however well the pages are read.
- **The list of accepted degree classes** in `config/reference/degree_classes.yaml` is my starting list. Ask the committee to confirm it.
- **Academic Faculty Positions** has no criteria yet.
- **Eight applicants** are enough to find faults, but too few to promise a level of accuracy.

## Appendix A: Server setup

You have already done most of this. It is here in case you need to repeat it.

**Models from the Ollama library:** `ollama pull qwen3-vl:8b-instruct` and `ollama pull gemma4:e2b`.

**Install the OCR model from its files.** Pulling it directly with `ollama pull hf.co/...` can stop with `http: no Location header in response`. This is an [open Ollama problem](https://github.com/ollama/ollama/issues/20912) with some Hugging Face downloads, not a fault on your server. On the server:

1. Download the two files, which are the language part (2.9 GB) and the image part (0.7 GB):
   ```
   mkdir -p ~/nuqta-ocr && cd ~/nuqta-ocr
   curl -L -O https://huggingface.co/SalahALHaismawi/Nuqta-Arabic-OCR-4B-GGUF/resolve/main/nuqta-ocr-4b-Q4_K_M.gguf
   curl -L -O https://huggingface.co/SalahALHaismawi/Nuqta-Arabic-OCR-4B-GGUF/resolve/main/nuqta-ocr-4b-mmproj-f16.gguf
   ```
2. In the same folder, create a file named `Modelfile` with these lines. A copy is in this package as `server/Modelfile`.
   ```
   FROM ./nuqta-ocr-4b-Q4_K_M.gguf
   FROM ./nuqta-ocr-4b-mmproj-f16.gguf
   RENDERER qwen3.5
   PARSER qwen3.5
   PARAMETER temperature 0
   PARAMETER repeat_penalty 1.0
   PARAMETER num_ctx 8192
   ```
3. Build the model and check it:
   ```
   ollama create nuqta-ocr -f Modelfile
   ollama show nuqta-ocr
   ```
   `vision` must appear under Capabilities. After that, you can delete the two downloaded files, because Ollama keeps its own copy.

**If the check script cannot reach Ollama,** it is accepting connections only from its own machine. On the server, run `sudo systemctl edit ollama.service` and add:

```
[Service]
Environment="OLLAMA_HOST=0.0.0.0:11434"
Environment="OLLAMA_NO_CLOUD=1"
```

Then run `sudo systemctl daemon-reload` and `sudo systemctl restart ollama`. Ollama has no password, so allow port 11434 only from the computers that need it, and never open it to the internet. `OLLAMA_NO_CLOUD=1` turns off Ollama's cloud models, so applicant pages cannot leave the server that way.
