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

## Prompts version 2

On the 38 trial pages, version 1 gave 38 wrong deciding values in the first reading and 83 in the second. 23 and 51 of them were for fields that the page does not print. Both readings gave the same wrong value 8 times.

Layouts were then compared on 20 made-up pages, and the best one checked on 36 others. Counts are deciding fields, both readers on the page image:

| Layout | Pages | Right | Partial | Wrong | Missed | Both agree on a wrong value |
|---|---|---|---|---|---|---|
| Version 1 | 20 | 158 | 27 | 31 | 6 | 1 |
| The trials' prompt and flat schema | 20 | 152 | 22 | 33 | 12 | 11 |
| **Version 2: descriptive field names, no developer notes in the schema** | 20 | 165 | 26 | 24 | 3 | 1 |
| Version 2, with the label before the value and other numbers before the civil number | 20 | 140 | 30 | 40 | 15 | 1 |
| The same, with descriptions in the schema and shorter rules | 20 | 130 | 33 | 58 | 15 | 4 |
| Version 1 | other 36 | 263 | 56 | 61 | 5 | 3 |
| **Version 2** | other 36 | 275 | 54 | 49 | 3 | 3 |

Most of the remaining wrong values are other numbers that `gemma4:e2b` gives as the civil number. The checks of Stage 3 are meant to catch these. Version 2 has not been run on real pages; this happens once Stage 3 exists, so that wrong values at `HIGH` can be counted.

## Cross-check on made-up pages

`autoscreen inventory` on the eight made-up applicants (56 pages), prompts version 2, deciding fields:

| Confidence | Right | Partial | Wrong |
|---|---|---|---|
| **`HIGH`** | 214 | 33 | **0** |
| `MEDIUM` | 5 | 0 | 6 |
| `LOW` | 3 | 0 | 44 |
| `CONFLICT` | 11 | 3 | 3 |

`autoscreen screen` on the fourteen made-up applicants of Phase 5 (85 pages) gave 381 deciding values at `HIGH`: 334 right, 47 partly right, 0 wrong. It gave no rule result on the wrong side: 100 of 103 were as expected with perfect readings, and 3 were `UNKNOWN` instead of `PASS`. The first run called a PTE report a TOEFL report. That was corrected (see `03-cross-check.md`, step 3.7), so these pages no longer test it independently.

**Prompts version 3** add one sentence: when a page prints the final result both as a percentage and out of 4, give the figure out of 4 (decided 28 December 2026). On two made-up Omani transcripts with both results, the readers then gave the GPA out of 4, and pages with a percentage alone were still read as a percentage. All sixteen made-up applicants (93 pages) were read again, with the approved conversion tables and the QS rankings: 403 deciding values at `HIGH`, 357 right, 46 partly right, 0 wrong. Of 115 rule results, 113 were as expected with perfect readings and 2 were `UNKNOWN` instead of `PASS`. The scorer first counted the correct year "(2019)" as wrong because of the brackets; it now compares the year.

The checks were designed around these pages, so this shows that they work as intended, not how accurate they are on real documents.

## Commands

**`autoscreen read --input <folder or files> --out readings.csv`** runs Stages 0 to 2 only. It writes one row per file, page, role and field: `file, page, role, route, field, degree_index, raw, label, flags`. The options `--arabic-field-reader <model>` and `--only-arabic` support the checkpoint in SETUP.md. Console output shows counts only.

- `--input` may be repeated. Folders are searched at any depth. An existing `--out` is never overwritten.
- An empty `raw` is a null that the reader stated. A reading that failed has a single row with the field `READ_FAILED` and the reason in `flags`. So does a file or page that could not be opened.
- `degree_index` counts from 1 in the reader's order. Fields of the English test, equivalency and employment are written as `english_test.overall`, and so on.
- Copies of the same file each get their rows, with the flag `duplicate`. They cost no model calls.

**`autoscreen evaluate --run <folder> --truth <csv>`** scores a run folder, or a readings file. `--truth` may be repeated.

For a run folder it prints counts only, and writes the values and places to `scored.csv` in that folder:

- Wrong at `HIGH`, how many of them are on Arabic pages, and how many became a fact.
- Right, partial, invented and misread at each confidence level, for deciding fields, for those on Arabic pages, and for the other fields.
- How often each check failed on a right value and on a wrong one.
- Where there is no single value (`CONFLICT`, or rejected by a check), the better of the two readings is counted. This shows whether a right value was held back.

Rule verdicts, the share sent to review, and `third_reading_differs` on wrong values follow in Phase 6.

For a readings file it prints counts only, and writes the values and places to `<readings>_scored.csv` beside it. Each field is one of:

| Outcome | Meaning |
|---|---|
| `right` | Equal to the correct value. Case, spacing, digit script and Arabic diacritics are ignored; complete dates compare day first, and GPAs, scales and scores compare as numbers. See the notes below |
| `partial` | For a degree title, major, institution, holder name or English test name, one of the two contains all words of the other. A person must judge; it counts neither as right nor as wrong |
| `wrong` | Any other value, including a value for a field that the page does not print |
| `missed` | The page prints the value and the reading is null |
| `unread` | The page prints the value and the reading of the page failed |

Notes on comparing:

- **Dates:** Arabic month names, a calendar mark such as `م`, and surrounding words are ignored. The text must hold exactly one complete Gregorian date; a Hijri date beside it is skipped, and a Hijri date alone is not converted. A year-first date is always year, month, day.
- **GPA:** the scale may be printed beside it, as in "3.10 out of 4.00" or "3.10 / 4.00". If both sides give a scale, the scales must be equal too.
- **Names:** the forms of alef (`أ إ آ ا`) count as one letter. A title or an extra name gives `partial`.
- **English test:** the full names of IELTS and TOEFL equal their abbreviations. Extra words such as "Academic" or "for UKVI" give `partial`, because `LP-ENG` depends on the kind of IELTS.

The report splits `wrong` into `invented` (the reference has no value, so the page does not print the field) and `misread` (the page prints another value). It also counts the deciding fields where the first and second reading give the same value, by outcome. A wrong value there could reach `HIGH`, so this count matters most before Stage 3 exists. It is taken before any check, and uses the agreement rule of step 3.4: titles, majors and institutions also agree when one contains the other. If the two outcomes differ, the worse one counts. The scored file marks these in `wrong_kind` and `both_agree`.

This affects scoring only. `raw` in the readings file stays exactly as the model gave it.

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
