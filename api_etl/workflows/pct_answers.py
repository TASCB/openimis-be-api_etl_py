from collections import defaultdict
from typing import Any, Dict, List

from api_etl.workflows.pmt import _answer_code, survey_answers

YES = 1


def _school(answers: Dict[str, Any], config: Dict[str, Any]) -> Dict[str, int]:
    if config["pct_school_attend_field"] not in answers:
        return {}
    attends = _answer_code(answers[config["pct_school_attend_field"]]) == YES
    level = _answer_code(answers.get(config["pct_school_level_field"]))
    return {"in_primary": int(attends and level in config["pct_primary_codes"]),
            "in_secondary": int(attends and level in config["pct_secondary_codes"])}


def _disability(members: List[Dict[str, Any]], config: Dict[str, Any]) -> Dict[str, int]:
    # The survey asks this once for the household and never says which member it is.
    field = config["pct_disability_field"]
    boxes = [value for answers in members for key, value in answers.items()
             if key == field or key.startswith(f"{field}__")]
    return {"household_has_disability": int(any(_answer_code(value) == YES for value in boxes))} if boxes else {}


def add_pct_answers(rows: List[Dict[str, Any]], config: Dict[str, Any]) -> List[Dict[str, Any]]:
    households = defaultdict(list)
    for row in rows:
        households[row.get("interview_key") or row.get("group_code")].append(row)
    for key, members in households.items():
        answers = [survey_answers(member) for member in members]
        shared = _disability(answers, config) if key else {}
        for row, own in zip(members, answers):
            row["json_ext"] = {**(row.get("json_ext") or {}), **shared, **_school(own, config)}
    return rows
