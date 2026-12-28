# api_etl/tests/test_pmt.py
from __future__ import annotations

import unittest
from api_etl.workflows.pmt import PSSN3_FORMULA, answers_fit_formula, household_result, pmt_result_fields


class Pssn3FormulaTests(unittest.TestCase):
    HOUSEHOLD = {
        "interview_date": "2026-03-01T10:00:00",
        "floor_material": "7", "cooking_energy": "11", "house_owneship": "1", "hh_bedroom": "2",
        **{f"hh_asset__{c}": 0 for c in range(1, 24)},
        **{f"hh_livestock__{c}": 0 for c in range(1, 6)},
        "hh_asset__6": 1, "hh_livestock__5": 1,
    }
    PEOPLE = [("1991-01-15", "1", "1", "7"), ("1993-06-01", "2", "2", "9"), ("2025-01-01", "1", "3", None),
              ("2021-12-01", "2", "3", None), ("2016-05-05", "1", "3", "3")]

    def _members(self, extra=None):
        out = []
        for dob, sex, rel, edu in self.PEOPLE:
            raw = {**self.HOUSEHOLD, "sex": sex, "rel_to_hhh": rel}
            if edu is not None:
                raw["hhh_Edu_level"] = edu
            raw.update(extra or {})
            out.append({"interview_key": "K", "dob": dob, "json_ext": {"raw": raw}})
        return out

    def test_note_example_household(self):
        members = self._members()
        result = household_result(members[0], members, PSSN3_FORMULA)
        self.assertEqual(result["missing"], [])
        self.assertEqual(result["inputs"]["adult_equivalents"], 3.52)
        self.assertEqual(result["score"], 11.060)
        self.assertEqual(result["score_100"], 25)

    def test_phone_and_smartphone_count_once(self):
        members = self._members({"hh_asset__7": 1})
        result = household_result(members[0], members, PSSN3_FORMULA)
        self.assertEqual(result["inputs"]["mobile_phone"], 1)
        self.assertEqual(result["score"], 11.060)

    def test_members_who_left_are_not_counted(self):
        members = self._members({"HHMEMBERSTATUS": "4"})
        members[4]["json_ext"]["raw"]["HHMEMBERSTATUS"] = "2"
        result = household_result(members[0], members, PSSN3_FORMULA)
        self.assertEqual(result["inputs"]["adult_equivalents"], 2.76)
        self.assertEqual(result["inputs"]["persons_per_sleeping_room"], 2.0)

    def test_age_counted_at_interview_date(self):
        members = self._members()
        members[4]["dob"] = "2011-06-01"
        result = household_result(members[0], members, PSSN3_FORMULA)
        self.assertEqual(result["inputs"]["adult_equivalents"], 3.76)

    def test_missing_answer_leaves_household_unscored(self):
        members = self._members()
        del members[0]["json_ext"]["raw"]["hhh_Edu_level"]
        for m in members:
            m["json_ext"]["raw"] = {k: v for k, v in m["json_ext"]["raw"].items() if not k.startswith("hh_livestock")}
        result = household_result(members[0], members, PSSN3_FORMULA)
        self.assertIsNone(result["score"])
        self.assertIn("head_edu_primary", result["missing"])
        self.assertIn("poultry", result["missing"])
        self.assertEqual(pmt_result_fields(result)["pmt_status"], "INCOMPLETE")

    def test_import_rows_get_score_and_breakdown(self):
        from unittest import mock
        from api_etl.workflows import pmt
        with mock.patch.object(pmt, "get_active_coeffs", return_value=pmt.PSSN3_FORMULA):
            rows = pmt.enrich_rows_with_pmt(self._members(), hh_key="interview_key")
        self.assertEqual({r["pmt_score"] for r in rows}, {11.060})
        self.assertEqual(rows[0]["json_ext"]["pmt_score_100"], 25)
        self.assertEqual(rows[0]["json_ext"]["pmt_class"], "NON_POOR")

    def test_only_the_accepted_questionnaires_are_scored(self):
        formula = {**PSSN3_FORMULA, "questionnaires": ["dodoso$3"]}
        members = self._members()
        members[0]["json_ext"]["ss_questionnaire"] = "dodoso$3"
        self.assertEqual(household_result(members[0], members, formula)["score"], 11.060)
        members[0]["json_ext"]["ss_questionnaire"] = "dodoso$2"
        self.assertFalse(answers_fit_formula(members[0], formula))
        self.assertEqual(household_result(members[0], members, formula)["missing"], ["questionnaire"])

    def test_older_questionnaire_does_not_fit(self):
        members = self._members()
        self.assertTrue(answers_fit_formula(members[0], PSSN3_FORMULA))
        raw = members[0]["json_ext"]["raw"]
        members[0]["json_ext"]["raw"] = {k: v for k, v in raw.items() if not k.startswith("hh_livestock")}
        self.assertFalse(answers_fit_formula(members[0], PSSN3_FORMULA))
        self.assertFalse(answers_fit_formula({}, PSSN3_FORMULA))

    def test_unanswered_asset_list_is_missing_not_no(self):
        members = self._members({f"hh_asset__{c}": "-999999999" for c in range(1, 24)})
        result = household_result(members[0], members, PSSN3_FORMULA)
        self.assertIsNone(result["score"])
        self.assertIn("car", result["missing"])
