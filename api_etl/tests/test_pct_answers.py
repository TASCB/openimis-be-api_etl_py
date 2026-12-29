from django.test import SimpleTestCase

from api_etl.apps import DEFAULT_CONFIG
from api_etl.workflows.pct_answers import add_pct_answers


def member(key, **raw):
    return {"interview_key": key, "json_ext": {"raw": raw}}


class PctAnswersTest(SimpleTestCase):
    def _add(self, *rows):
        return [r["json_ext"] for r in add_pct_answers(list(rows), DEFAULT_CONFIG)]

    def test_pupils_are_counted_for_the_whole_household(self):
        levels = ["0", "1", "7", "8", "9", "12", "13", "14", "15", "16", "17"]
        rows = [member("A", edu_attend="1", edu_current_level=code) for code in levels]
        rows += [member("A", edu_attend="2", edu_current_level="3"), member("A", edu_attend="", edu_current_level="")]
        for extra in self._add(*rows):
            self.assertEqual((extra["primary"], extra["secondary"]), (2, 4))

    def test_households_are_kept_apart(self):
        first, second = self._add(member("A", edu_attend="1", edu_current_level="2"), member("B", edu_attend="2"))
        self.assertEqual((first["primary"], second["primary"]), (1, 0))

    def test_disability_from_boxes_and_from_yes_no(self):
        cases = [({"mb_disability__1": "0", "mb_disability__4": "1"}, 1), ({"mb_disability__1": "0"}, 0),
                 ({"mb_disability": "1"}, 1), ({"mb_disability": "2"}, 0)]
        for raw, expected in cases:
            with self.subTest(raw):
                self.assertEqual(self._add(member("A", **raw))[0]["household_has_disability"], expected)

    def test_other_questionnaires_are_left_alone(self):
        self.assertEqual(self._add(member("A", primary="2"))[0], {"raw": {"primary": "2"}})
