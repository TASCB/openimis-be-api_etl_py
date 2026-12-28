from datetime import date
from types import SimpleNamespace
from uuid import uuid4

import graphene
from core.models import User
from django.test import TestCase
from individual.models import Group, GroupIndividual, Individual
from location.models import Location

from api_etl.schema import Query
from api_etl.services import import_checks


class ImportChecksTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.filter(username__iexact="Admin").first() or User.objects.order_by("id").first()
        cls.village = Location.objects.filter(
            type="V", validity_to__isnull=True, parent__parent__parent__isnull=False).order_by("id").first()

    def _household(self, code, people, consent="1"):
        group = Group(code=code, location=self.village)
        group.save(user=self.user)
        for first, last, dob, role, primary in people:
            person = Individual(first_name=first, last_name=last, dob=dob, location=self.village,
                                json_ext={"consent_res": consent})
            person.save(user=self.user)
            GroupIndividual.objects.bulk_create([GroupIndividual(
                id=uuid4(),
                group=group, individual=person, role=role, recipient_type="PRIMARY" if primary else None,
                user_created=self.user, user_updated=self.user)])
        return group

    def _codes(self, check):
        queryset = import_checks.records(check, self.user, str(self.village.uuid), 3)
        return {row.code for row in import_checks.Rows(check, queryset)[0:100]}

    def test_each_problem_is_listed_and_a_good_household_is_not(self):
        born = date(1980, 2, 3)
        self._household("T-GOOD", [("Asha", "Juma", born, "HEAD", True), ("Ali", "Juma", born, "SON", False)])
        self._household("T-NOHEAD", [("Neema", "Komba", born, "SON", True)])
        self._household("T-TWO", [("Neema", "Komba", born, "HEAD", True), ("Ali", "Juma", born, "HEAD", False)])
        self._household("T-NOPRIM", [("Neema", "Komba", born, "HEAD", False)])
        self._household("T-DOB", [("Neema", "Komba", date(1900, 7, 1), "HEAD", True)])
        self._household("T-NAME", [(".neema", "Komba", born, "HEAD", True)])
        self._household("T-REFUSED", [("Head1", "", date(1900, 7, 1), "HEAD", False)], consent="2")
        expected = {"NO_HEAD": "T-NOHEAD", "MANY_HEADS": "T-TWO", "NO_PRIMARY": "T-NOPRIM",
                    "NO_BIRTH_DATE": "T-DOB", "BAD_NAME": "T-NAME"}
        for check, code in expected.items():
            with self.subTest(check):
                self.assertEqual({c for c in self._codes(check) if c and c.startswith("T-")}, {code})

    def _execute(self, query, user):
        return graphene.Schema(query=Query).execute(query, context_value=SimpleNamespace(user=user))

    def test_query_pages_and_counts_agree(self):
        for index in range(3):
            self._household(f"T-NOHEAD{index}", [("Neema", "Komba", date(1980, 2, 3), "SON", True)])
        area = f'parentLocation: "{self.village.uuid}", parentLocationLevel: 3'
        result = self._execute(f'''{{ importChecks({area}) {{ code count }}
            importCheckRecords(check: "NO_HEAD", first: 2, {area}) {{
                totalCount pageInfo {{ hasNextPage }} edges {{ node {{ code openType openId }} }} }} }}''', self.user)
        self.assertIsNone(result.errors)
        records = result.data["importCheckRecords"]
        counts = {c["code"]: c["count"] for c in result.data["importChecks"]}
        self.assertGreaterEqual(records["totalCount"], 3)
        self.assertEqual(counts["NO_HEAD"], records["totalCount"])
        self.assertEqual(len(records["edges"]), 2)
        self.assertTrue(records["pageInfo"]["hasNextPage"])
        self.assertEqual(records["edges"][0]["node"]["openType"], "HOUSEHOLD")

    def test_refused_without_the_import_right_or_the_page_right(self):
        nobody = SimpleNamespace(has_perms=lambda perms: False)
        self.assertTrue(self._execute("{ importChecks { code } }", nobody).errors)
        importer = SimpleNamespace(has_perms=lambda perms: perms == ["953001"])
        self.assertEqual(import_checks.available(importer), [])
        self.assertTrue(self._execute('{ importCheckRecords(check: "NO_HEAD") { totalCount } }', importer).errors)
