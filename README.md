# AutoScreen

AutoScreen helps a recruitment committee screen applicants for academic posts at UTAS. It reads each applicant's uploaded documents, checks them against the criteria in the announcement, and reports `ELIGIBLE`, `INELIGIBLE` or `NEEDS_REVIEW` with the evidence for each criterion.

**This is a prototype for decision support. The committee makes every decision.** Do not use it for a real recruitment round until a scored run on real documents shows `WRONG AT HIGH CONFIDENCE: 0` (see [Check the accuracy](#6-check-the-accuracy)).

- [1. Install](#1-install)
- [2. Set the address of the model server](#2-set-the-address-of-the-model-server)
- [3. Prepare the applicant files](#3-prepare-the-applicant-files)
- [4. Run a screening](#4-run-a-screening)
- [5. Read the results](#5-read-the-results)
- [6. Check the accuracy](#6-check-the-accuracy)
- [7. Solve common problems](#7-solve-common-problems)
- [8. Protect applicant data](#8-protect-applicant-data)
- [For developers](#for-developers)

## 1. Install

You need:

- Python 3.11 or later and [uv](https://docs.astral.sh/uv/)
- Tesseract, which finds out which way up a page is. On Ubuntu or WSL: `sudo apt install tesseract-ocr`
- A computer on the same network as the model server

In the project folder, run:

```
uv sync
tesseract --list-langs
uv run autoscreen check-config
```

The Tesseract list must include `osd`. The last command must end with `The configuration is valid.` It also lists reference tables that nobody has supplied yet.

Run every command in this file from the project folder.

**University rankings are not in the repository,** because of the QS licence. On a new computer, import them from the Excel file:

```
uv run autoscreen import-ranking --workbook qs_rankings_2017_2027.xlsx
```

## 2. Set the address of the model server

The models run on the university's own [Ollama](https://ollama.com) server. Its address is in `config/settings.yaml`:

```yaml
ollama:
  base_url: http://192.168.0.161:11434
```

To use another server:

1. Replace `192.168.0.161` with the new IP address. Keep `http://` and the port `:11434`, unless your server uses another port. If Ollama runs on the same computer as AutoScreen, use `http://127.0.0.1:11434`.
2. Check that the server answers. It must report version 0.34.1 or later:
   ```
   curl http://192.168.0.161:11434/api/version
   ```
3. Check the models with a made-up test page. This script does not read `settings.yaml`, so give it the address:
   ```
   uv run tools/check_ollama.py --url http://192.168.0.161:11434 --ocr-models nuqta-ocr --models qwen3-vl:8b-instruct gemma4:e2b
   ```

Only a local or private address works (`127.x`, `10.x`, `172.16.x` to `172.31.x`, `192.168.x`). AutoScreen refuses a public address and any Ollama cloud model, so that applicant documents stay on the university's network.

### Models the server needs

| Model | Job | How to install it on the server |
|---|---|---|
| `qwen3-vl:8b-instruct` | First reading of every page | `ollama pull qwen3-vl:8b-instruct` |
| `gemma4:e2b` | Second, independent reading, and picking fields from Arabic text | `ollama pull gemma4:e2b` |
| `nuqta-ocr` | Writing out Arabic pages | Built from files: see `SETUP.md`, appendix A |

The model names are also in `config/settings.yaml`, under `models`. Changing a model changes the accuracy, so score the tool again afterwards.

### If the server does not answer from another computer

Ollama may be accepting connections only from its own machine. On the server, run `sudo systemctl edit ollama.service` and add:

```
[Service]
Environment="OLLAMA_HOST=0.0.0.0:11434"
Environment="OLLAMA_NO_CLOUD=1"
```

Then run:

```
sudo systemctl daemon-reload
sudo systemctl restart ollama
```

Ollama has no password. Open port 11434 only to the computers that need it, and never to the internet.

## 3. Prepare the applicant files

Keep real applicant files **outside** the project folder, arranged like this:

```
autoscreen-data/
  applicants.xlsx
  LECTURER_PREP/
    <Applicant Name>/
      <the applicant's files>
  INTERNAL_REPLACEMENT/
    <Applicant Name>/
      <the applicant's files>
```

- **Files:** PDF, JPG or PNG. Keep the names the portal gave them, because they start with the application number.
- **Register:** `applicants.xlsx` needs these columns in the first row of its first sheet: `Sno`, `Candidate Name`, `ID`, `Country`, `English`, `JobCode`, `Specialization`, `JobType`, `Program Code`.
- **Folder names** are matched to `Candidate Name`, so the spelling should be close.

| Route | For |
|---|---|
| `LECTURER_PREP` | Lecturer Preparation Programme |
| `INTERNAL_REPLACEMENT` | Non-academic UTAS staff moving to Lecturer or Assistant Professor posts |
| `ACADEMIC_FACULTY` | External candidates. **Cannot be screened yet:** no criteria supplied |

## 4. Run a screening

Try it first on the made-up applicants that come with the project:

```
uv run autoscreen screen --route LECTURER_PREP --input tests/fixtures/applicants --register tests/fixtures/applicants.xlsx --out ../autoscreen-demo/lp
```

To screen real applicants, follow [Run on real data](#run-on-real-data) below.

| Option | Meaning |
|---|---|
| `--route` | The route to screen. Run the command once for each route |
| `--input` | The folder that contains the route folders |
| `--register` | The Excel register |
| `--out` | A **new** folder for the results. An earlier run is never overwritten |
| `--as-of` | Optional. The date to treat as today, such as `2026-12-28`. Use it to repeat an earlier run |

**Time:** about 20 seconds per page the first time. Finished pages are kept, so repeating a run takes seconds, and a run that stopped continues where it left off when you give the same command again. Do not start two runs at once, because they share one graphics card.

The screen shows progress and counts only, never names or values.

### Run on real data

Until the accuracy check in step 6 shows 0, treat a real run as a test. Do not base any decision on it.

**1. Put the files in place.** Arrange them as in [section 3](#3-prepare-the-applicant-files), in a folder beside the project, not inside it. These commands use `../autoscreen-data`. Close `applicants.xlsx` in Excel.

**2. Check the settings.** The last line must be `The configuration is valid.`

```
uv run autoscreen check-config
```

**3. Run one route at a time.** Wait for the first command to finish before you start the second. Leave out a route that has no applicants.

```
D=../autoscreen-data
uv run autoscreen screen --route LECTURER_PREP --input $D --register $D/applicants.xlsx --out $D/runs/lp1
uv run autoscreen screen --route INTERNAL_REPLACEMENT --input $D --register $D/applicants.xlsx --out $D/runs/ir1
```

`D` is a shortcut for the data folder. Set it again if you open a new terminal. For a later run, use new folder names, such as `lp2` and `ir2`.

Allow about 20 seconds per page: 100 pages take a little over half an hour. Keep the computer awake. If the run stops, give the same command again and it continues from the pages already read.

**4. Check the counts printed at the end.**

| Line | What to look for |
|---|---|
| `applicants`, `files` | They match what you put in the folder |
| `readings of a page that failed` | Should be 0. Otherwise, the affected pages are listed on the `Issues` sheet, and a person must read them |
| `required documents missing` | See `checklist.csv`. The document may be missing, or not recognized |

**5. Open `screening_summary.xlsx`** in the run folder and review it as described in [section 5](#5-read-the-results).

**6. Score each run** against values that a person read from the documents, as described in [section 6](#6-check-the-accuracy):

```
uv run autoscreen evaluate --run $D/runs/lp1 --truth <your file>.csv
```

**7. Protect the results.** The run folders and `.cache/` now hold real applicant data. See [section 8](#8-protect-applicant-data).

## 5. Read the results

Open `screening_summary.xlsx` in the run folder. Click an application number to open that applicant's page. Keep the run folder together, or these links stop working.

### What the classification means

| Classification | Meaning | What to do |
|---|---|---|
| `ELIGIBLE` | Every criterion that AutoScreen checks is met | Check the criteria under `NOT_ASSESSED`, and look over the evidence |
| `INELIGIBLE` | At least one required criterion is clearly not met | Open the page and confirm the failed criterion against the document |
| `NEEDS_REVIEW` | Something is missing, unclear or in conflict | Open the page and settle each `UNKNOWN`. This is **not** a rejection |

### What each criterion result means

| Result | Meaning |
|---|---|
| `PASS` | The documents show that the criterion is met |
| `FAIL` | The documents show that it is not met |
| `UNKNOWN` | The documents or the reference tables do not settle it. A person must look |
| `NOT_ASSESSED` | AutoScreen does not check it, such as interviews or medical fitness. The committee must |

### How sure a value is

Two models read each page separately, and the program compares their answers. Only `HIGH` values can give `PASS` or `FAIL`.

| Confidence | Meaning |
|---|---|
| `HIGH` | Both readings agree and no check fails, or the check digits on the ID card confirm the value |
| `MEDIUM` | Usually only one reading gave the value, or one is in Arabic and the other in English |
| `LOW` | A check raised a doubt, or the image is too small to trust |
| `CONFLICT` | The two readings, or two documents, disagree |

`HIGH` does not mean certain: both models can make the same mistake. Compare important values with the page image.

### The workbook

| Sheet | Contents |
|---|---|
| `Summary` | One row per applicant: classification, reason, every criterion, and three empty columns for the committee (`Committee decision`, `Reviewer`, `Reason`) |
| `Rule details` | The reason for each result, with the value, file, page and printed text |
| `Documents` | Every document found, what it was recognized as, and any flags |
| `Issues` | Problems met while reading and checking |
| `Not assessed` | The criteria the committee must check itself |
| `Run info` | The colours explained, and the settings of the run |

Save a copy of the workbook before you fill in decisions. AutoScreen cannot import them yet.

### The applicant's page

1. **Criteria:** each result with its reason. The link goes to the page it rests on.
2. **Documents that disagree,** if there are any.
3. **Evidence:** the page image beside both readings. Click the image to enlarge it.
4. **Pages that no criterion uses:** open these to look for something the models missed.
5. **Documents, issues, and criteria not assessed.**

### A quick way to review

1. Filter `Classification` to `NEEDS_REVIEW`. For each applicant, read `Summary reason`, open the page and settle the `UNKNOWN` results.
2. Go through `INELIGIBLE`, and compare each `FAIL` with the page image.
3. Go through `ELIGIBLE`, and check the criteria that were not assessed.
4. Record the decision, the reviewer and the reason.

### Known limits

- **No internal applicant can be `ELIGIBLE` yet.** The lists of approved fields, branch fields and English-related specializations are missing, so some results are always `UNKNOWN`.
- Only the QS ranking is supplied. A university that does not meet the QS limit goes to review, because the THE and Shanghai rankings could still meet it.
- A foreign degree without an equivalency decision goes to review, not rejection.

### Other files in the run folder

`rules.csv`, `screening.csv`, `fields.csv`, `documents.csv`, `checklist.csv` and `issues.csv` hold the same information for further analysis. `run.json` records the settings and counts, and `applicants/<number>.json` is the full record for one applicant.

## 6. Check the accuracy

To score a run, you need a CSV of correct values, read from the documents by a person. It needs the columns `file`, `page`, `field` and `correct_value`. `docs/specs/06-evaluation.md` describes it.

```
uv run autoscreen evaluate --run ../autoscreen-data/runs/lp1 --truth <your file>.csv
```

The key line is `WRONG AT HIGH CONFIDENCE`: values that the tool trusted but that are wrong. It must be 0 before real use. The printed counts hold no applicant data. The details file that the command writes into the run folder does.

## 7. Solve common problems

| Message | What to do |
|---|---|
| `cannot reach Ollama at …` | Check the address in `config/settings.yaml`, the network and the server (section 2). Then run the same command again |
| `… is not on the local network` | The address is public. Use the server's private address |
| `Ollama … is too old` | Update Ollama on the server |
| `model … is not installed on the server` | Install the model (section 2) |
| `the tesseract program is not installed` or `osd data … not installed` | Install Tesseract (section 1) |
| `The run folder already exists` | Give a new folder in `--out` |
| `route folder not found` | `--input` must be the folder that **contains** `LECTURER_PREP` or `INTERNAL_REPLACEMENT` |
| `register is missing column(s)` | Correct the headings in `applicants.xlsx` (section 3) |
| `the register cannot be opened …` | Save the register as an `.xlsx` file, and close it in Excel |
| `Not supplied yet: …` | Not an error. A reference table is missing, so the named criterion gives `UNKNOWN` |

## 8. Protect applicant data

- Run folders contain names, ID numbers and page images. Store and share them as you would the original documents.
- The `.cache/` folder inside the project also holds page images and what the models read. Delete it when a round is finished. The next run then has to read every page again.
- Never commit applicant files, registers or results to Git.
- For demonstrations, show only the made-up applicants.

## For developers

| File or folder | Contents |
|---|---|
| `SETUP.md` | How the project was set up, server setup and the acceptance test |
| `CLAUDE.md` | Project brief and constraints |
| `docs/specs/` | One specification per stage, the criteria catalogue and the data model |
| `docs/open-questions.md` | Points the announcements leave unclear, for the committee |
| `config/announcements/` | The criteria of each announcement |
| `config/reference/` | GPA conversions, English test equivalents, countries, rankings and other tables |
| `config/prompts/` | The prompts sent to the models |

Checks:

```
uv run pytest -q
uv run ruff check . && uv run ruff format --check . && uv run mypy src
```

`uv run pytest -q -m ollama` runs the tests that use the real server, on made-up documents only.

### Made-up test documents

`tests/fixtures/` holds sixteen invented applicants. `expected_screening.yaml` holds the result each rule must give for them. `labels.yaml` says, for every page, what is printed on it and which printed values are the wrong answer for a field. `make_truth.py` writes the labels as a truth file for `autoscreen evaluate`. To rebuild the documents after changing the generator:

```
uv run python tests/fixtures/generate.py
```

This needs the Noto Sans Arabic font. The files come out identical each time with the package versions in `uv.lock`; a newer PyMuPDF or Pillow may change them.
