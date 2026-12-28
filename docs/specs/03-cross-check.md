# Stage 3: Cross-check, confidence and applicant facts

Python only. No model is called in this stage.

In the trials, each reader gave about 150 values, of which 19 to 31 were wrong. The two image readers agreed on a wrong value five times. Four were student or other ID numbers given as the civil number, which `CHK-CIVIL-ID` removes. The fifth was a study type given as a degree class, which `CHK-CLASS` is meant to remove.

## Step 3.1: Normalize

Reuse the Option 1 normalizers: Arabic-Indic digits to ASCII, day-first dates to ISO, names, countries, degree levels, GPA scales. Remove diacritics from Arabic before comparing.

- When a date is printed in both calendars, compare the Gregorian date. A Hijri date alone is flagged and not converted.
- **Compare Arabic with Arabic and Latin with Latin.** If one reading is in Arabic and the other in Latin script, they do not confirm each other. Never ask a model to translate one of them.

## Step 3.2: Match the entries

Match degree entries between readings by degree level. If a level is missing, or a reading has two entries at one level, treat the values as single readings and flag `degree_match_unsure`.

## Step 3.3: Checks

| Check ID | Rule | If it fails |
|---|---|---|
| `CHK-CIVIL-ID` | A civil number equals the one on the applicant's ID card | Drop the value and flag it. Never use it, even if both readings agree |
| `CHK-GROUNDED` | A value read from text (Arabic route or text layer) appears in that text, after removing diacritics and extra spaces and normalizing digits | `LOW` |
| `CHK-LABEL` | On text routes, a returned `label` appears in the text. On every route, including images, the label of a `gpa`, `award_date` or `civil_id_number` must not name something else, such as a semester GPA, an issue date, a student number or a phone number | `LOW` |
| `CHK-GPA-LABEL` | At least one of the two readings gives a label for the GPA | `LOW` |
| `CHK-SCRIPT` | `holder_name_ar` contains Arabic letters, and `holder_name_en` contains Latin letters | Reject the value |
| `CHK-GPA` | Numeric and not above its scale | Reject the value |
| `CHK-CLASS` | In `config/reference/degree_classes.yaml` | Reject the value |
| `CHK-MRZ-DIGITS` | Check digits in the machine-readable zone on the back of the ID card (ICAO 9303) | Ignore the zone |
| `CHK-MRZ-MATCH` | Birth date and nationality in a valid zone equal the printed ones | `CONFLICT` |
| `CHK-IELTS-MEAN` | Overall band equals the mean of the four skills, rounded to the nearest half band | `LOW` |
| `CHK-RANGE` | Bands 0 to 9 in half steps, age 16 to 80, no future dates | Reject the value |
| `CHK-CROSS-DOC` | The same fact on two documents agrees, such as birth date on ID card and IELTS | `CONFLICT` |

`CHK-LABEL` covers images because on made-up transcripts without a cumulative GPA both image readers gave the same semester GPA, and one of them often labelled it "Semester 3 GPA". `CHK-GPA-LABEL` covers the case where neither gave a label. `CHK-SCRIPT` exists because `gemma4:e2b` often repeats the English name in the Arabic field. The words that mark a wrong label go in `config/`.

A rejected or dropped value is recorded as an issue with its reason. It is not turned into "absent". Confirm the ICAO and IELTS rounding rules against their published specifications and cite the source in the code.

The civil number on the ID card itself must be `HIGH` before it can be used in `CHK-CIVIL-ID`. If it is not, leave civil numbers elsewhere as `LOW`.

## Step 3.4: Confidence

| Level | Condition |
|---|---|
| `HIGH` | Both readings agree, in the same script, and no check fails. For birth date, civil number and nationality, a valid machine-readable zone that matches one reading is also enough |
| `MEDIUM` | Only one reading, with no failed check |
| `LOW` | A check says so, or the page is `low_resolution` and nothing else confirms the value |
| `CONFLICT` | The readings differ. Keep both. Never average, and never ask a model to choose |

Only `HIGH` may support a `PASS` or `FAIL`. Everything else on a deciding field gives `UNKNOWN`, and so `NEEDS_REVIEW`. If both readings are null, the field is absent. A `READ_FAILED` page is unknown, not absent.

Dates, numbers and scores must match exactly. Titles, majors and institutions may match when one contains the other in the same script. The report shows both.

## Step 3.5: Arabic pages, where one model takes part twice

With the default settings, `gemma4:e2b` picks the fields from the transcription and also gives the second reading. The two readings are therefore less independent than on other pages.

**What is still independent.** The letters and digits are read by different models: `nuqta-ocr` for the first reading and `gemma4:e2b` for the second. `CHK-GROUNDED` ensures that the first value comes from the transcription. A misread digit would have to be misread the same way by both models to pass.

**What is not.** gemma4 could pick the *wrong item* twice, for example a student number as the civil number, or an issue date as the award date. Its other trial results show that it does make this kind of error.

**How it is handled:**

1. `CHK-CIVIL-ID`, `CHK-LABEL`, `CHK-CLASS` and `CHK-GPA` target wrong-item errors.
2. The report marks these values "Arabic page: same model used in both readings" and also shows the first reader's own image reading. If that reading is in the same script and differs, flag `third_reading_differs`.
3. By default this flag does not lower the confidence. On the four Arabic trial pages, the first reader had 5 wrong values out of 16, so a veto would mostly send correct values to review. Setting `arabic_route.first_reader_can_veto: true` turns the flag into a `CONFLICT`.
4. At the checkpoint in SETUP.md, `qwen3-vl:8b-instruct` is compared as the `arabic_field_reader`. If it does at least as well, use it: the two readings then share no model.
5. `autoscreen evaluate` reports wrong `HIGH` values on Arabic pages separately.

## Step 3.6: Documents and inventory

- Use the first reading's `doc_type` when the second agrees. Otherwise flag `type_unconfirmed` and mark the document `present_low_confidence`.
- Combine `DEGREE_CERTIFICATE` or `TRANSCRIPT` with the degree level to get the route config's types, such as `BACHELOR_CERT` and `MASTER_TRANSCRIPT`. Without a `HIGH` level, the type is unconfirmed.
- Group consecutive pages of one type into a `Document`. Several types in one file: `multi_document_file`.
- Compare with the upload slot only now. The detected type wins; a disagreement is flagged `misfiled`.
- For each required type, report `present`, `missing`, `present_low_confidence` or `duplicate`. A missing document is not a rejection at this stage.

## Step 3.7: Applicant facts

Build one `ApplicantFacts` record, as in Option 1. The ID card is the reference for identity, conflicts stay visible, and register values are cross-checks only.

- A percentage or a UK degree class has no `gpa_4` until the committee approves a conversion table.
- Unmapped majors stay unmapped. A model may suggest a field code to the reviewer, but the suggestion never feeds a rule.

## Tests

- Agreement, disagreement, one null, both null, failed page.
- Both readings give a student number as the civil number: the value is dropped.
- "Regular", "Graduated" and a Dean's List entry are rejected as classifications. "امتياز" in `gpa` is rejected.
- First reading "Information Systems", transcription "نظم المعلومات": `CHK-GROUNDED` fails. Arabic against Latin is not agreement.
- Image page, both readings give the same semester GPA: `LOW` when either label says "Semester", and `LOW` when neither has a label.
- An English name in `holder_name_ar` is rejected and reported, not treated as absent.
- A diacritic or digit-script difference alone does not break grounding or agreement.
- Arabic page: `third_reading_differs` with the veto off and on.
- Machine-readable zone: valid lines, one altered digit, `O` read for `0`.
- An ICDL certificate in the IELTS slot is `OTHER_CERT` and `misfiled`.
