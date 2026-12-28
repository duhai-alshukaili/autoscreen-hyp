"""Small reference tables for tests, so they do not depend on the committee's files."""

from autoscreen.reference import Reference

CERT, LETTER, TRANSCRIPT = "DEGREE_CERTIFICATE", "GRADUATION_LETTER", "TRANSCRIPT"
OFFICIAL = [CERT, LETTER, TRANSCRIPT, "EQUIVALENCY"]

REFERENCE = Reference.model_validate(
    {
        "label_words": {
            "gpa": ["semester", "term", "فصل"],
            "award_date": ["issue", "issued", "اصدار"],
            "civil_id_number": ["student", "phone", "candidate", "جامعي"],
            "date_of_birth": ["graduation", "expiry", "تخرج"],
        },
        "countries": [
            {
                "code": "OM",
                "code3": "OMN",
                "forms": ["Oman", "Omani", "Sultanate of Oman", "عماني", "سلطنة عمان"],
            },
            {"code": "GB", "code3": "GBR", "forms": ["United Kingdom"]},
            {"code": "AU", "code3": "AUS", "forms": ["Australia"]},
            {"code": "CA", "code3": "CAN", "forms": ["Canada"]},
        ],
        "sources": {
            "person": {
                "civil_id_number": ["NATIONAL_ID"],
                "date_of_birth": ["NATIONAL_ID", "IELTS_TRF"],
                "nationality": ["NATIONAL_ID"],
            },
            "degree": {
                "default": OFFICIAL,
                "gpa": [TRANSCRIPT, CERT, LETTER, "EQUIVALENCY"],
                "gpa_scale": [TRANSCRIPT, CERT, LETTER, "EQUIVALENCY"],
            },
            "english_test": ["IELTS_TRF", "TOEFL_REPORT"],
            "award": [CERT, LETTER, "EQUIVALENCY"],
            "employment": ["CV"],
            "name_checked": ["NATIONAL_ID", *OFFICIAL, "IELTS_TRF"],
        },
        "slot_types": {
            "Bachelor": ["BACHELOR_CERT", CERT, LETTER],
            "Bachelor_Tanscript_": ["BACHELOR_TRANSCRIPT", TRANSCRIPT],
            "IELTS": ["IELTS_TRF"],
        },
        "english_names": {
            "PTE": ["PTE", "Pearson Test of English"],
            "CAMBRIDGE": ["C1 Advanced"],
        },
        "degree_classes": [
            "very good",
            "first class honours",
            "upper second class honours",
            "جيد جدا",
            "امتياز",
        ],
    }
)
