from django.test import SimpleTestCase

from api_etl.apps import DEFAULT_CONFIG
from api_etl.workflows.pct_answers import add_pct_answers


def member(key, **raw):
    return {"interview_key": key, "json_ext": {"raw": raw}}


class PctAnswersTest(SimpleTestCase):
    def _add(self, *rows):
        return [r["json_ext"] for r in add_pct_answers(list(rows), DEFAULT_CONFIG)]

    def test_each_member_keeps_their_own_school_answer(self):
        cases = {"0": (0, 0), "1": (1, 0), "7": (1, 0), "8": (0, 0), "9": (0, 1), "12": (0, 1), "13": (0, 0),
                 "14": (0, 1), "15": (0, 1), "16": (0, 0), "17": (0, 0), "": (0, 0)}
        rows = self._add(*(member("A", edu_attend="1", edu_current_level=code) for code in cases))
        self.assertEqual([(r["in_primary"], r["in_secondary"]) for r in rows], list(cases.values()))

    def test_a_member_not_attending_is_not_a_pupil(self):
        for attend in ("2", ""):
            extra = self._add(member("A", edu_attend=attend, edu_current_level="3"))[0]
            self.assertEqual((extra["in_primary"], extra["in_secondary"]), (0, 0))

    def test_disability_is_shared_inside_one_household_only(self):
        rows = self._add(member("A", mb_disability="1"), member("A"), member("B", mb_disability="2"))
        self.assertEqual([r["household_has_disability"] for r in rows], [1, 1, 0])

    def test_disability_from_boxes_and_from_yes_no(self):
        cases = [({"mb_disability__1": "0", "mb_disability__4": "1"}, 1), ({"mb_disability__1": "0"}, 0),
                 ({"mb_disability": "1"}, 1), ({"mb_disability": "2"}, 0)]
        for raw, expected in cases:
            with self.subTest(raw):
                self.assertEqual(self._add(member("A", **raw))[0]["household_has_disability"], expected)

    def test_other_questionnaires_are_left_alone(self):
        self.assertEqual(self._add(member("A", primary="2"))[0], {"raw": {"primary": "2"}})
