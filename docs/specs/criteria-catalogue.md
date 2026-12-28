# Criteria catalogue

Rule IDs, the announcement text they come from, and how each should be checked. Source documents: `Lecturer_Preparation_Program_Announcement_EN.docx`, `LECTURER_PREP_Criteria.txt`, `Internal_Vacancies_Ad_EN.docx`, `INTERNAL_REPLACEMENT_Criteria.txt`, all dated 31 August 2025. The English announcements are AI translations; the Arabic originals prevail where they differ.

**Decided on 28 December 2026 by the project owner:** `LP-EQV`, `IR-ACCRED` and `IR-ENG-EN` are full rules, and an English test must not be older than two years on the announcement date (both routes). The announcements do not state the age limit, so the rule files name the project owner as its source.

**Scope column.** `screen` means the criteria file lists it for screening. `screen?` means the announcement states it, it could be checked from documents, but the criteria file omits it: encode it as `advisory` until the committee confirms (see `docs/open-questions.md`). `not_assessed` means documents cannot establish it.

## Lecturer Preparation Programme (`LECTURER_PREP`, JobType "Lecturer Preparing")

Reference date: announcement date 2025-08-31.

| Rule ID | Criterion (announcement) | Scope | Check and params | Evidence |
|---|---|---|---|---|
| `LP-NAT` | Omani national | screen | nationality is Oman | `NATIONAL_ID` nationality or Omani civil ID card; register `Country` as cross-check only |
| `LP-AGE` | Age must not exceed 30 years as of the announcement date | screen | completed years on 2025-08-31 `<=` 30 (comparison is a param; confirm reading) | DOB from `NATIONAL_ID`, then `IELTS_TRF` |
| `LP-GPA` | Bachelor's with cumulative GPA of at least 3.0 out of 4.0, or equivalent | screen | bachelor's `gpa_4` `>=` 3.00 | Bachelor transcript, then certificate or graduation letter, then equivalency grade; other scales and degree classes via `gpa_scales.yaml` |
| `LP-DEG` | Holds a bachelor's degree | screen | a `BACHELOR` degree is evidenced | Certificate, graduation letter, or equivalency |
| `LP-ENG` | UKVI IELTS at least 6.5, or TOEFL at least 90; graduates of UK, USA, Canada, Ireland, Australia, New Zealand exempt if they graduated within the last two years | screen | PASS if (`IELTS_TRF` overall `>=` 6.5 and `is_ukvi`) or (`TOEFL` total `>=` 90) or (bachelor's country in exempt list and award date within 2 years before 2025-08-31). IELTS that meets the band but is not shown as UKVI: `UNKNOWN`. Test not older than 2 years on 2025-08-31 | `IELTS_TRF`, `TOEFL_REPORT`, bachelor's documents |
| `LP-EQV` | Qualifications obtained outside Oman must be attested and equated by the Ministry | screen | if bachelor's institution country is not Oman, an `EQUIVALENCY` document must be present; if none is found, `UNKNOWN`, never `FAIL` | `EQUIVALENCY` |
| `LP-CONDUCT` | Good conduct and reputation | not_assessed | | |
| `LP-MED` | Medically fit | not_assessed | | |
| `LP-CRIM` | No disqualifying conviction | not_assessed | | |
| `LP-RESIGN` | Resignation rule for state units after 1 January 2025 | not_assessed | | |
| `LP-EXAM` | Pass written exams and interviews | not_assessed | | |
| `LP-ADMIT`, `LP-CONTRACT`, `LP-ACCEPT` | Admission proof, contract, accepting vacancies | not_assessed | | |

Required documents for the inventory: `NATIONAL_ID`; `BACHELOR_CERT` or `GRADUATION_LETTER`; `BACHELOR_TRANSCRIPT`; one of `IELTS_TRF` or `TOEFL_REPORT` unless exempt.

## Internal Replacement (`INTERNAL_REPLACEMENT`, JobType "Lecturer" or "Assistant Professor")

Reference dates: announcement date 2025-08-31; application window 2025-08-17 to 2025-08-28. "At the time of application" uses the submission date if the system has it, otherwise the closing date 2025-08-28 (a param; confirm with the committee).

| Rule ID | Criterion (announcement) | Applies to | Scope | Check and params | Evidence |
|---|---|---|---|---|---|
| `IR-NAT` | Omani national | both | screen | nationality is Oman | `NATIONAL_ID` |
| `IR-BRANCH` | Belongs to the same branch (Rustaq College of Education) | both | screen? | `UNKNOWN` unless HR data is supplied; CV mention is weak support only | HR list if provided, CV |
| `IR-FIELD` | All qualifications in the same knowledge domain or specialization, or within specializations taught at the branch | both | screen | all degree majors map to the same field code, or to a code in the branch's list in `config/reference/branch_fields.yaml`; any unmapped major gives `UNKNOWN` | degree documents, register `Specialization` |
| `IR-DEG-L` | Bachelor's and master's (or equivalent) | Lecturer | screen | `BACHELOR` and `MASTER` evidenced | degree documents |
| `IR-GPA-L` | Cumulative GPA not less than 3 out of 4 (or equivalent) | Lecturer | screen | `gpa_4` `>=` 3.00; whether this applies to master's only or to both degrees is a param (`gpa_applies_to`), default both, flagged as an open question | transcripts |
| `IR-RANK-L` | Institution in top 50% internationally by QS, THE or Shanghai in the year of graduation | Lecturer | screen | for each degree, institution rank `<=` 0.5 × number of ranked institutions, in any one of the three rankings, in the edition named for the year and the one released in it; name and country must match; anything missing gives `UNKNOWN` (see `04-rules.md`, Rankings) | degree documents, `config/reference/rankings/` |
| `IR-DEG-AP` | Bachelor's, master's and PhD (or equivalent) | Assistant Professor | screen | all three levels evidenced | degree documents |
| `IR-RANK-AP` | Same ranking rule for all degrees | Assistant Professor | screen | as `IR-RANK-L` | as above |
| `IR-ACCRED` | Most recent qualification accredited by the Ministry | both | screen | `EQUIVALENCY` present for the highest degree if obtained outside Oman; if none is found, `UNKNOWN`, never `FAIL` | `EQUIVALENCY` |
| `IR-ENG-L` | IELTS at least 6.0 (or equivalent) | Lecturer | screen | overall band `>=` 6.0, or an equal score in `english_equivalents.yaml`; test not older than 2 years on 2025-08-31 | `IELTS_TRF`, `TOEFL_REPORT` |
| `IR-ENG-AP` | IELTS at least 6.5 (or equivalent) | Assistant Professor | screen | as `IR-ENG-L`, band 6.5 | as above |
| `IR-ENG-EN` | IELTS at least 7.0 if the specialization is related to English | both | screen | if register `Specialization` or `JobCode` matches the English-related list in config, as `IR-ENG-L`, band 7.0 | as above |
| `IR-AGE-L` | Not reached 40 at the time of application | Lecturer | screen | completed years on reference date `<` 40 | DOB |
| `IR-AGE-AP` | Not reached 50 at the time of application | Assistant Professor | screen | completed years on reference date `<` 50 | DOB |
| `IR-VACANCY` | Vacant position in the relevant department | both | not_assessed | | |
| `IR-RECOMMEND` | Supervisor recommendation and higher approval | both | not_assessed | | |
| `IR-TESTS` | Pass tests and interview | both | not_assessed | | |
| `IR-LEAVE` | Not on study leave or secondment | both | not_assessed | HR data needed; a CV mention may be shown as a note | |
| `IR-DEADLINE` | No documents after the deadline | both | not_assessed | upload timestamps not available in the sample | |

Required documents: `NATIONAL_ID`; bachelor's and master's certificate (or equivalency) and transcript; PhD documents for Assistant Professor; `IELTS_TRF` or accepted equivalent.

## Academic Faculty Positions (`ACADEMIC_FACULTY`)

Criteria not yet supplied. Create `config/announcements/academic_faculty_TEMPLATE.yaml` with the structure only and no rules.

## Reference tables the committee must supply

The pipeline must not fabricate these. Until they exist, dependent rules return `UNKNOWN`.

- `config/reference/rankings/`: QS editions 2017 to 2027 are supplied; THE and ARWU (Shanghai) are missing. Editions by year, with institution name, rank or rank band, and edition size. Rank bands (for example "801 to 1000") are compared using the band's worst position.
- `config/reference/gpa_scales.yaml`: approved conversions to 4.0, by country and scale. The table for the UK, Australia, Canada, Malaysia, India, Egypt and Jordan was approved on 28 December 2026.
- `config/reference/english_equivalents.yaml`: scores of TOEFL, PTE Academic and Cambridge that equal an IELTS band. Approved on 28 December 2026.
- `config/reference/field_taxonomy.yaml` and `branch_fields.yaml`: major-to-field mapping and the branch's taught fields.
- `config/reference/english_related.yaml`: specializations and job codes treated as English-related.
- `config/reference/english_exempt_countries.yaml`: UK, USA, Canada, Ireland, Australia, New Zealand (from the announcement).
