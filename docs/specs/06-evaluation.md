# Evaluation and acceptance test

## What the trials showed

Three trials on 38 pages (33 different ones) from four applicants, 13 fields that can affect eligibility:

| Reader | Right | Wrong | Missed |
|---|---|---|---|
| `qwen3-vl:8b-instruct` on the image | 129 | 19 | 24 |
| `nuqta-ocr`, then `gemma4:e2b` | 127 | 19 | 24 |
| `gemma4:e2b` on the image | 124 | 31 | 21 |

On the four Arabic pages, once upright, the Nuqta route was best: 17 right, 2 wrong and 2 missed, against 14, 2 and 4 for gemma4 and 11, 5 and 4 for qwen.

These results used older prompts. The new prompts, the checks, and the combined flow have not been run. About a third of the values are expected to need manual review.

## Commands

**`autoscreen read --input <folder or files> --out readings.csv`** runs Stages 0 to 2 only. It writes one row per file, page, role and field: `file, page, role, route, field, degree_index, raw, label, flags`. The options `--arabic-field-reader <model>` and `--only-arabic` support the checkpoint in SETUP.md. Console output shows counts only.

- `--input` may be repeated. Folders are searched at any depth. An existing `--out` is never overwritten.
- An empty `raw` is a null that the reader stated. A reading that failed has a single row with the field `READ_FAILED` and the reason in `flags`. So does a file or page that could not be opened.
- `degree_index` counts from 1 in the reader's order. Fields of the English test, equivalency and employment are written as `english_test.overall`, and so on.
- Copies of the same file each get their rows, with the flag `duplicate`. They cost no model calls.

**`autoscreen evaluate --run <folder> --truth <csv> [<csv> ...]`** scores a full run, or a readings file.

For a readings file it prints counts only, and writes the values and places to `<readings>_scored.csv` beside it. Each field is one of:

| Outcome | Meaning |
|---|---|
| `right` | Equal to the correct value. Case, spacing, digit script and Arabic diacritics are ignored; complete dates compare day first, and GPAs, scales and scores compare as numbers |
| `partial` | For a degree title, major or institution, one of the two contains all words of the other. A person must judge; it counts neither as right nor as wrong |
| `wrong` | Any other value, including a value for a field that the page does not print |
| `missed` | The page prints the value and the reading is null |
| `unread` | The page prints the value and the reading of the page failed |

The trials had no `partial`: the person marking decided. Compare their counts with this in mind.

## The truth file

Columns used: `file`, `page`, `field`, `correct_value`, `normalized_value`. Other columns are ignored, so a marked trial CSV that has these columns works as it is.

- Match on the file's base name and the page number. Accept `/` and `\` in paths.
- The same file, page and field may appear once per model. Use it once, and stop with an error if the correct values differ.
- An empty `correct_value` means that the page does not print the field.
- If a row has a `correct_value`, an empty `value` and an empty mark, the value is optional. Do not count it as missed.
- Truth files from the trials use flat names. Map `award_or_graduation_date`, `cumulative_gpa`, `degree_classification`, `english_test_*` and the other degree fields to the schema. They record the highest degree on each page, so compare with that entry.

An optional column `also_correct` holds a second correct form, for a page that prints a value in two scripts or two calendars.

Field names not found in the mapping stop the command with a clear message.

## What to report

1. **Wrong at `HIGH` confidence**, listed by file, page and field, with Arabic pages shown separately. This is the figure that decides acceptance.
2. Right, wrong and missed for each reading, and for `HIGH` values alone.
3. Share of deciding values, and of applicants, sent to review.
4. How often each check fired, and how often it was right to.
5. How often `third_reading_differs` was raised on a wrong `HIGH` value. This shows whether the veto is worth turning on.
6. False-ineligible rate, where the committee's decisions are known.

The report lists locations and counts. Values go only to a separate file in the run folder, because they are applicant data.

## Acceptance test before real use

Run the finished tool on the 38 trial pages **and** on the sample applicants whose pages were not used in the trials. The prompts and checks were designed around the trial pages, so the new applicants are the fairer test.

**Accept only if no `HIGH` value is wrong.** State the sample size in any report: eight applicants can reveal defects but cannot support a general claim about accuracy. Repeat the test after any change of model, prompt or Ollama version.
