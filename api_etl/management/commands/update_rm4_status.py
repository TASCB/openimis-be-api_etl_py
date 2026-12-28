import csv
import json
from collections import Counter
from datetime import datetime

from django.core.management.base import BaseCommand, CommandError

from api_etl.apps import ApiEtlConfig
from api_etl.services.survey_solution_service import SurveySolutionService


def _raw(row):
    extra = row.get("json_ext") or {}
    return (json.loads(extra) if isinstance(extra, str) else extra).get("raw") or {}


def _old_date(value):
    try:
        parsed = datetime.strptime(str(value).strip(), "%d-%b-%y").date()
    except ValueError:
        return None
    return parsed.replace(year=parsed.year - 100) if parsed > datetime.now().date() else parsed


def _code(value):
    try:
        return str(int(float(str(value).strip())))
    except ValueError:
        return ""


def survey_households(rows, config):
    field, labels = config["adapter_member_status_field"], config["rm4_member_status_labels"]
    households = {}
    for row in rows:
        raw = _raw(row)
        household = households.setdefault(row["interview_key"], {
            "key": row["interview_key"], "village": row["location_code"],
            "representative": raw.get("oldhhrep"), "people": [],
        })
        code = _code(raw.get(field))
        if code != str(config["adapter_new_member_code"]):
            household["people"].append({
                "name": f"{row.get('first_name') or ''} {row.get('last_name') or ''}".strip(),
                "old_dob": _old_date(raw.get("OLDDATEOFBIRTH")), "status": labels.get(code),
            })
    return list(households.values())


class Command(BaseCommand):
    help = "Mark RM4 registry members that a validation survey recorded as died, left or not a member"

    def add_arguments(self, parser):
        parser.add_argument("--qid", required=True, help="Questionnaire GUID$version")
        parser.add_argument("--user", default="Admin")
        parser.add_argument("--csv", help="Write the full list (personal data) to this path")
        parser.add_argument("--confirm", action="store_true", help="Save. Without it: preview only")

    def handle(self, *args, **opts):
        from core.models import User
        from legacy_individual import rm4_status

        user = User.objects.filter(username__iexact=opts["user"]).first()
        if user is None:
            raise CommandError(f"no user {opts['user']}")
        config = {**ApiEtlConfig.config, "adapter_departed_member_codes": []}
        out = SurveySolutionService(user=user, config=config).run(questionnaire_id=opts["qid"], dry_run=True)
        households = survey_households(out["rows"], config)
        rows = rm4_status.plan(households)
        self.stdout.write(f"survey households: {len(households)}, departed members: {len(rows)}")
        for (status, result), count in sorted(Counter((r["status"], r["result"]) for r in rows).items()):
            self.stdout.write(f"  {status}: {result} {count}")
        heads = sum(r["result"] == rm4_status.CLEAR and r["link"].role == "HEAD" for r in rows)
        self.stdout.write(f"  heads of household among CLEAR: {heads}")
        if opts["csv"]:
            self._write_csv(opts["csv"], rows)
        if not opts["confirm"]:
            self.stdout.write(self.style.WARNING("PREVIEW: nothing saved. Re-run with --confirm."))
            return
        saved = rm4_status.apply(rows, user, opts["qid"])
        self.stdout.write(self.style.SUCCESS(f"RM4 members set inactive: {saved}"))

    def _write_csv(self, path, rows):
        with open(path, "w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(["Result", "Status", "Village", "Interview", "Survey name", "Old birth date",
                             "RM4 household", "RM4 name", "RM4 birth date", "RM4 role"])
            for r in sorted(rows, key=lambda r: (r["result"], r["status"], r["village"])):
                link = r["link"]
                writer.writerow([r["result"], r["status"], r["village"], r["key"], r["name"], r["old_dob"]] + (
                    [link.group.code, f"{link.individual.first_name} {link.individual.last_name}",
                     link.individual.dob, link.role] if link else [""] * 4))
