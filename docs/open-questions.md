# Open questions for the committee

Claude Code adds to this list whenever a criterion is ambiguous. Each item names the config switch that holds the current default.

1. **Lecturer Prep age.** Does "must not exceed 30 years as of the date of publication" allow an applicant who is 30 years and some months old (completed years 30)? Default: yes (`<= 30`). Switch: `LP-AGE.params.comparison`.
2. **Internal Replacement GPA.** Does the 3.0/4.0 minimum apply to the master's only, or to both bachelor's and master's? Default: both. Switch: `IR-GPA-L.params.gpa_applies_to`.
3. **"At the time of application."** Use the submission date (if the portal can export it) or the closing date, 28 August 2025? Default: closing date.
4. **Criteria file versus announcement.** The Internal Replacement criteria file omits several announcement conditions (same branch, Ministry accreditation, IELTS 7.0 for English-related posts). Should they be screened? Default: advisory only.
5. **UKVI requirement.** For Lecturer Prep, is an Academic IELTS that is not UKVI acceptable? Default: `UNKNOWN`, sent to review.
6. **IELTS validity.** Should an expired test (older than two years at the announcement date) count? Default: not checked.
7. **TOEFL and other equivalents** for Internal Replacement ("or equivalent"): which tests and which scores?
8. **Ranking edition.** When QS, THE and Shanghai disagree, does passing any one suffice? Default: any one.
9. **GPA conversions** for non-4.0 scales (percentages, 5.0 scales, UK classes): which conversion table is approved?
10. **Field alignment.** Which taxonomy defines "same knowledge domain", and which fields are taught at Rustaq College of Education?
11. **Academic Faculty Positions** criteria are still to be supplied.
12. **GPA without a printed scale.** May a GPA of 4.00 or less be taken as "out of 4.00" when the document prints no scale? On the trial pages few documents seemed to print one, so most applicants could go to review on `LP-GPA`. Default: no, sent to review. Switch: `checks.assume_gpa_scale_4` in `config/settings.yaml`.
