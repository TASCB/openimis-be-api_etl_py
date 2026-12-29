from collections import defaultdict
from typing import Any, Dict, List

from api_etl.workflows.pmt import _answer_code, survey_answers

YES = 1


def _household_answers(members: List[Dict[str, Any]], config: Dict[str, Any]) -> Dict[str, Any]:
    answers = [survey_answers(member) for member in members]
    found: Dict[str, Any] = {}

    attends, level = config["pct_school_attend_field"], config["pct_school_level_field"]
    if any(attends in a for a in answers):
        levels = [_answer_code(a.get(level)) for a in answers if _answer_code(a.get(attends)) == YES]
        found["primary"] = sum(code in config["pct_primary_codes"] for code in levels)
        found["secondary"] = sum(code in config["pct_secondary_codes"] for code in levels)

    field = config["pct_disability_field"]
    boxes = [value for a in answers for key, value in a.items() if key == field or key.startswith(f"{field}__")]
    if boxes:
        found["household_has_disability"] = int(any(_answer_code(value) == YES for value in boxes))
    return found


def add_pct_answers(rows: List[Dict[str, Any]], config: Dict[str, Any]) -> List[Dict[str, Any]]:
    households = defaultdict(list)
    for row in rows:
        households[row.get("interview_key") or row.get("group_code")].append(row)
    for key, members in households.items():
        found = _household_answers(members, config) if key else {}
        for row in members:
            row["json_ext"] = {**(row.get("json_ext") or {}), **found}
    return rows
