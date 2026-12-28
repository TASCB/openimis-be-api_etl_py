from __future__ import annotations

from datetime import date, datetime
from typing import Any, Dict, List
import json
import logging
import math

from api_etl.apps import ApiEtlConfig as C

LOG = logging.getLogger(__name__)

# ---- Config knobs (read from ModuleConfiguration('api_etl')) ----
DEFAULT_HH_KEY: str = str(getattr(C, "pmt_household_key", "interview_key") or "interview_key")

def _ind_spec(key, field, codes, coef, source="household"):
    return {"key": key, "source": source, "field": field, "codes": codes, "coef": coef}


PSSN3_FORMULA: Dict[str, Any] = {
    "name": "PSSN III (HBS 2017/18)",
    "cutoff": 10.926,
    "questionnaires": [],
    "intercept": 11.564,
    "size": {
        "coef": -0.513,
        "scale": [
            [0, 2, 0.40, 0.40], [3, 4, 0.48, 0.48], [5, 6, 0.56, 0.56], [7, 8, 0.64, 0.64],
            [9, 10, 0.76, 0.76], [11, 12, 0.80, 0.88], [13, 14, 1.00, 1.00], [15, 18, 1.20, 1.00],
            [19, 59, 1.00, 0.88], [60, 150, 0.88, 0.72],
        ],
    },
    "crowding": {"coef": -0.012, "rooms_field": "hh_bedroom"},
    "members": {"status_field": "HHMEMBERSTATUS", "count_codes": ["4", "5"]},
    "indicators": [
        _ind_spec("head_edu_primary", "hhh_Edu_level", ["7", "8"], 0.055, "head"),
        _ind_spec("head_edu_lower_secondary", "hhh_Edu_level", ["9", "10", "11", "12"], 0.154, "head"),
        _ind_spec("head_edu_upper_secondary", "hhh_Edu_level", ["14", "15"], 0.229, "head"),
        _ind_spec("head_edu_higher", "hhh_Edu_level", ["17", "18"], 0.272, "head"),
        _ind_spec("floor_not_improved", "floor_material", ["6", "7", "8"], -0.144),
        _ind_spec("cooking_fuel_improved", "cooking_energy", ["1", "2", "3", "4", "5", "6", "8"], 0.078),
        _ind_spec("dwelling_rented", "house_owneship", ["3", "4"], 0.079),
        _ind_spec("car", "hh_asset", ["1"], 0.455),
        _ind_spec("motorcycle", "hh_asset", ["2"], 0.217),
        _ind_spec("mobile_phone", "hh_asset", ["6", "7"], 0.185),
        _ind_spec("refrigerator", "hh_asset", ["8"], 0.145),
        _ind_spec("computer", "hh_asset", ["9"], 0.192),
        _ind_spec("television", "hh_asset", ["10"], 0.084),
        _ind_spec("fan", "hh_asset", ["11"], 0.134),
        _ind_spec("iron", "hh_asset", ["12"], 0.101),
        _ind_spec("books", "hh_asset", ["13"], 0.102),
        _ind_spec("electric_or_gas_cooker", "hh_asset", ["14"], 0.149),
        _ind_spec("sofa", "hh_asset", ["15"], 0.093),
        _ind_spec("table", "hh_asset", ["16"], 0.070),
        _ind_spec("ox_plough", "hh_asset", ["23"], 0.104),
        _ind_spec("cattle", "hh_livestock", ["1"], 0.060),
        _ind_spec("sheep", "hh_livestock", ["3"], 0.118),
        _ind_spec("poultry", "hh_livestock", ["5"], 0.076),
    ],
    "score_1_100": {"low": 10.428, "high": 13.024},
}


def get_active_coeffs() -> Dict[str, Any]:
    try:
        from individual.models import PmtGlobalFormula
    except ImportError:
        return PSSN3_FORMULA
    active = PmtGlobalFormula.get_active()
    return active.as_coeffs() if active is not None else PSSN3_FORMULA


def _parse_date(d: Any) -> date | None:
    if isinstance(d, datetime):
        return d.date()
    if isinstance(d, date):
        return d
    try:
        return datetime.strptime(str(d)[:10], "%Y-%m-%d").date()
    except Exception:
        return None


def classify_pmt(score: float | None, coeffs: Dict[str, Any] | None = None) -> str | None:
    if score is None:
        return None
    coeffs = coeffs if coeffs is not None else get_active_coeffs()
    return "POOR" if float(score) <= float(coeffs["cutoff"]) else "NON_POOR"


def survey_answers(source: Dict[str, Any]) -> Dict[str, Any]:
    raw = source.get("raw")
    if isinstance(raw, dict):
        return raw
    nested = source.get("json_ext")
    if isinstance(nested, str):
        try:
            nested = json.loads(nested)
        except Exception:
            nested = None
    if isinstance(nested, dict) and isinstance(nested.get("raw"), dict):
        return nested["raw"]
    return {}


def _answer_code(value: Any) -> int | None:
    try:
        code = int(float(str(value).strip()))
    except (TypeError, ValueError):
        return None
    return code if code >= 0 else None


def _json(value: Any) -> Dict[str, Any]:
    if isinstance(value, str):
        try:
            value = json.loads(value) if value.strip() else {}
        except ValueError:
            value = {}
    return value if isinstance(value, dict) else {}


def _sex(*values: Any) -> str | None:
    for value in values:
        s = str(value or "").strip().upper()
        if s in ("M", "MALE", "1", "01"):
            return "M"
        if s in ("F", "FEMALE", "2", "02"):
            return "F"
    return None


def _age_at(dob: Any, when: date) -> int | None:
    born = _parse_date(dob)
    if born is None or born > when:
        return None
    return when.year - born.year - ((when.month, when.day) < (born.month, born.day))


def _member_view(member: Dict[str, Any]) -> Dict[str, Any]:
    jx = _json(member.get("json_ext"))
    raw = survey_answers(member)
    rel = member.get("individual_role_code") or jx.get("individual_role_code") \
        or raw.get("rel_to_hhh") or raw.get("RELATIONSHIPTOHEAD")
    is_head = member["is_head"] if "is_head" in member else _answer_code(rel) == 1
    return {
        "raw": raw,
        "dob": member.get("dob") or jx.get("dob") or raw.get("dob") or raw.get("DATEOFBIRTH"),
        "sex": _sex(member.get("gender"), jx.get("gender"), raw.get("sex"), raw.get("SEX")),
        "is_head": bool(is_head),
    }


def _adult_equivalent(scale: List[List[float]], age: int | None, sex: str | None) -> float | None:
    if age is None or sex is None:
        return None
    for low, high, male, female in scale or []:
        if low <= age <= high:
            return float(male if sex == "M" else female)
    return None


def _indicator(answers: Dict[str, Any], field: str, codes: List[Any]) -> int | None:
    wanted = {_answer_code(c) for c in codes or []} - {None}
    if field in answers:
        value = _answer_code(answers.get(field))
        return None if value is None else int(value in wanted)
    prefix = f"{field}__"
    ticked = {
        _answer_code(key[len(prefix):]): _answer_code(value)
        for key, value in answers.items() if str(key).startswith(prefix)
    }
    if not any(v is not None for v in ticked.values()):
        return None
    return int(any(ticked.get(code) == 1 for code in wanted))


def score_100(score: float | None, coeffs: Dict[str, Any]) -> int | None:
    anchors = coeffs.get("score_1_100") or {}
    try:
        low, high = float(anchors["low"]), float(anchors["high"])
    except (KeyError, TypeError, ValueError):
        return None
    if score is None or high <= low:
        return None
    return max(1, min(100, int(round(1 + 99 * (float(score) - low) / (high - low)))))


def _questionnaire(hh: Dict[str, Any]) -> str | None:
    return hh.get("ss_questionnaire") or _json(hh.get("json_ext")).get("ss_questionnaire")


def answers_fit_formula(hh: Dict[str, Any], coeffs: Dict[str, Any]) -> bool:
    accepted = coeffs.get("questionnaires") or []
    if accepted and _questionnaire(hh) not in accepted:
        return False
    answers = survey_answers(hh)
    fields = {spec.get("field") for spec in coeffs.get("indicators") or []}
    fields.add((coeffs.get("crowding") or {}).get("rooms_field"))
    asked = set(answers) | {str(key).split("__")[0] for key in answers}
    return fields <= asked


def household_result(
    hh: Dict[str, Any],
    members: List[Dict[str, Any]],
    coeffs: Dict[str, Any],
) -> Dict[str, Any]:
    answers = survey_answers(hh)
    people = [_member_view(m) for m in members or []]
    status = coeffs.get("members") or {}
    status_field = status.get("status_field")
    if status_field:
        counted = {_answer_code(c) for c in status.get("count_codes") or []}
        people = [
            p for p in people
            if status_field not in p["raw"] or _answer_code(p["raw"][status_field]) in counted
        ]
    when = _parse_date(answers.get("interview_date")) or date.today()
    missing: List[str] = []
    inputs: Dict[str, Any] = {}
    accepted = coeffs.get("questionnaires") or []
    if accepted and _questionnaire(hh) not in accepted:
        missing.append("questionnaire")

    size = coeffs.get("size") or {}
    adult_equivalents = 0.0
    for person in people:
        weight = _adult_equivalent(size.get("scale"), _age_at(person["dob"], when), person["sex"])
        if weight is None:
            missing.append("member_age_or_sex")
        else:
            adult_equivalents += weight
    if not people:
        missing.append("members")

    crowding = coeffs.get("crowding") or {}
    rooms = _answer_code(answers.get(crowding.get("rooms_field") or "hh_bedroom"))
    if not rooms:
        missing.append("sleeping_rooms")

    head = next((p for p in people if p["is_head"]), None)
    for spec in coeffs.get("indicators") or []:
        source = head["raw"] if spec.get("source") == "head" and head else answers
        if spec.get("source") == "head" and head is None:
            value = None
        else:
            value = _indicator(source, spec.get("field"), spec.get("codes"))
        if value is None:
            missing.append(spec.get("key"))
        else:
            inputs[spec.get("key")] = value

    result = {
        "formula": coeffs.get("name"), "score": None, "score_100": None,
        "inputs": inputs, "missing": sorted(set(missing)),
    }
    if missing:
        return result

    persons_per_room = len(people) / rooms
    inputs["adult_equivalents"] = round(adult_equivalents, 2)
    inputs["persons_per_sleeping_room"] = round(persons_per_room, 2)
    score = float(coeffs.get("intercept") or 0.0)
    score += float(size.get("coef") or 0.0) * math.log(adult_equivalents)
    score += float(crowding.get("coef") or 0.0) * persons_per_room
    for spec in coeffs.get("indicators") or []:
        score += float(spec.get("coef") or 0.0) * inputs[spec.get("key")]
    result["score"] = round(score, 3)
    result["score_100"] = score_100(score, coeffs)
    return result


def pmt_result_fields(result: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "pmt_formula": result.get("formula"),
        "pmt_score_100": result.get("score_100"),
        "pmt_inputs": result.get("inputs"),
        "pmt_missing": result.get("missing") or None,
        "pmt_status": "INCOMPLETE" if result.get("missing") else "SCORED",
    }


def enrich_rows_with_pmt(
    rows: List[Dict[str, Any]],
    * ,
    hh_key: str | None = None,
) -> List[Dict[str, Any]]:
    """
    Group by household key (default: 'interview_key'), compute a single PMT per household,
    and attach to EVERY member:
      - json_ext['pmt_score'] (float)
      - json_ext['pmt_class'] ('POOR' / 'NON_POOR')
      - ALSO emit top-level columns 'pmt_score' / 'pmt_class' for CSV (these go into Json_ext automatically)
    """
    if not rows:
        return rows

    key_name = (hh_key or DEFAULT_HH_KEY or "interview_key")
    # Resolve the active formula once for the whole batch (avoids a query per household).
    coeffs = get_active_coeffs()
    cutoff = float(coeffs["cutoff"])

    groups: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        k = None
        for nm in (key_name, "interview_key", "group_code"):
            v = r.get(nm)
            if v:
                s = str(v).strip()
                if s:
                    k = s
                    break
        if not k:
            continue
        groups.setdefault(k, []).append(r)

    for _, members in groups.items():
        if not members:
            continue
        hh_row = members[0]
        result = household_result(hh_row, members, coeffs)
        score = result["score"]
        cls = classify_pmt(score, coeffs=coeffs)
        extra = pmt_result_fields(result)

        for r in members:
            jx = r.get("json_ext")
            if isinstance(jx, str):
                try:
                    jx = json.loads(jx) if jx.strip() else {}
                except Exception:
                    jx = {}
            if not isinstance(jx, dict):
                jx = {}

            jx["pmt_score"] = score
            jx.update(extra)
            if cls is not None:
                jx["pmt_class"] = cls
            jx["pmt_cutoff_used"] = cutoff
            r["json_ext"] = jx

            # Emit top-level too (preferred for CSV → Json_ext ingestion)
            r["pmt_score"] = score
            if cls is not None:
                r["pmt_class"] = cls
            r["pmt_cutoff_used"] = cutoff

    return rows
