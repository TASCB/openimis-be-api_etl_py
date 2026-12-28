from django.apps import apps
from django.db.models import Count, Exists, OuterRef, Q
from individual.apps import IndividualConfig
from individual.gql_queries import non_consented_household_q, non_consented_marker_q
from individual.models import Group, GroupIndividual, Individual
from location.apps import LocationConfig

from api_etl.sinks.individual_import_sink import DEFAULT_DOB_SENTINEL

MAX_PAGE = 100
HEAD = GroupIndividual.Role.HEAD
VILLAGE = ("location__parent__parent__parent",)


def _live_links(**kwargs):
    return GroupIndividual.objects.filter(is_deleted=False, **kwargs)


def _no_head():
    return ~Exists(_live_links(group_id=OuterRef("pk"), role=HEAD))


def _many_heads():
    counted = _live_links(role=HEAD).values("group_id").annotate(n=Count("id"))
    return Q(pk__in=counted.filter(n__gt=1).values("group_id"))


def _no_primary():
    return ~Exists(_live_links(group_id=OuterRef("pk"), recipient_type=GroupIndividual.RecipientType.PRIMARY))


def _no_village():
    return Q(location__isnull=True)


def _no_birth_date():
    return Q(dob=DEFAULT_DOB_SENTINEL)


def _bad_name():
    return (Q(first_name__regex=r"^\s*$|^\s*[^[:alpha:][:space:]]|[0-9]")
            | Q(last_name__regex=r"^\s*$|^\s*[^[:alpha:][:space:]]|[0-9]"))


HOUSEHOLD_CHECKS = {
    "NO_HEAD": _no_head, "MANY_HEADS": _many_heads, "NO_PRIMARY": _no_primary, "NO_VILLAGE": _no_village,
}
MEMBER_CHECKS = {"NO_BIRTH_DATE": _no_birth_date, "BAD_NAME": _bad_name}
RM4_CHECKS = ("RM4_NO_ACTIVE_HEAD", "RM4_REVIEW", "RM4_NOT_FOUND")


def available(user):
    codes = []
    if user.has_perms(IndividualConfig.gql_group_search_perms):
        codes += HOUSEHOLD_CHECKS
    if user.has_perms(IndividualConfig.gql_individual_search_perms):
        codes += MEMBER_CHECKS
    if apps.is_installed("legacy_individual"):
        from legacy_individual.apps import LegacyIndividualConfig
        if user.has_perms(LegacyIndividualConfig.gql_rm4_group_search_perms):
            codes += RM4_CHECKS
    return codes


def records(code, user, parent_location=None, parent_location_level=None):
    if code in HOUSEHOLD_CHECKS:
        queryset = (Group.get_queryset(None, user).filter(HOUSEHOLD_CHECKS[code](), is_deleted=False)
                    .filter(~non_consented_household_q()).order_by("code"))
    elif code in MEMBER_CHECKS:
        refused = Individual.objects.filter(non_consented_marker_q(), pk=OuterRef("pk"))
        queryset = (Individual.get_queryset(None, user).filter(MEMBER_CHECKS[code](), is_deleted=False)
                    .filter(~Exists(refused)).order_by("last_name", "first_name", "id"))
    else:
        queryset = _rm4_records(code, user)
    if parent_location and parent_location_level is not None:
        steps = len(LocationConfig.location_types) - parent_location_level - 1
        queryset = queryset.filter(**{"location__" + "parent__" * steps + "uuid": parent_location})
    return queryset


def _rm4_records(code, user):
    from legacy_individual.models import Rm4Group, Rm4GroupIndividual, Rm4StatusReview

    if code != "RM4_NO_ACTIVE_HEAD":
        return (Rm4StatusReview.get_queryset(None, user).filter(result=code.replace("RM4_", ""))
                .order_by("interview_key", "name", "id"))
    heads = Rm4GroupIndividual.objects.filter(is_deleted=False, role=HEAD, group_id=OuterRef("pk"))
    return (Rm4Group.get_queryset(None, user)
            .filter(Exists(heads.filter(is_active=False)), ~Exists(heads.filter(is_active=True)), is_deleted=False)
            .order_by("code"))


class Rows:
    def __init__(self, code, queryset):
        self.code, self.queryset, self._count = code, queryset, None

    def __len__(self):
        if self._count is None:
            self._count = self.queryset.count()
        return self._count

    def __iter__(self):
        return iter(self[0:])

    def __getitem__(self, part):
        start = part.start or 0
        stop = min(len(self) if part.stop is None else part.stop, start + MAX_PAGE)
        page = list(self.queryset.select_related(*VILLAGE)[start:stop])
        if self.code in HOUSEHOLD_CHECKS:
            return [self._row(g, "HOUSEHOLD", g.id, code=g.code, name=(g.json_ext or {}).get("head")) for g in page]
        if self.code in MEMBER_CHECKS:
            return self._members(page)
        if self.code == "RM4_NO_ACTIVE_HEAD":
            return self._rm4_households(page)
        return self._reviews(page)

    @staticmethod
    def _row(record, open_type, open_id, **values):
        from api_etl.gql_import_checks import ImportCheckRecordGQLType
        return ImportCheckRecordGQLType(
            id=str(record.id), open_type=open_type, open_id=open_id and str(open_id),
            location=record.location, **values)

    def _members(self, page):
        codes = dict(_live_links(individual__in=page).values_list("individual_id", "group__code"))
        return [self._row(p, "MEMBER", p.id, code=codes.get(p.id), name=_full_name(p)) for p in page]

    def _rm4_households(self, page):
        from legacy_individual.models import Rm4GroupIndividual

        old = {link.group_id: link for link in Rm4GroupIndividual.objects.filter(
            group__in=page, role=HEAD, is_active=False, is_deleted=False).select_related("individual")}
        live = {}
        for group in page:
            key = _validation(old[group.id]).get("interview_key")
            if key and group.location:
                live[group.id] = f"P3-{group.location.code}-{key.replace('-', '')}"
        heads = {link.group.code: _full_name(link.individual) for link in _live_links(
            group__code__in=live.values(), role=HEAD).select_related("group", "individual")}
        return [self._row(
            g, "RM4_HOUSEHOLD", g.id, code=g.code, name=_full_name(old[g.id].individual),
            reason=_validation(old[g.id]).get("status"), new_head=heads.get(live.get(g.id))) for g in page]

    def _reviews(self, page):
        from legacy_individual.models import Rm4GroupIndividual

        links = {link.id: link.group for link in Rm4GroupIndividual.objects.filter(
            id__in=[r.link_id for r in page if r.link_id]).select_related("group")}
        rows = []
        for review in page:
            group = links.get(review.link_id)
            rows.append(self._row(
                review, "RM4_HOUSEHOLD" if group else None, group and group.id,
                code=group.code if group else review.interview_key, name=review.name, reason=review.status))
        return rows


def _full_name(person):
    return " ".join(filter(None, (person.first_name, person.last_name)))


def _validation(link):
    return (link.json_ext or {}).get("validation_status") or {}
