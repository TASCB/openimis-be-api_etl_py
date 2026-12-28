import graphene
from location.gql_queries import LocationGQLType


class ImportCheckGQLType(graphene.ObjectType):
    code = graphene.String()
    count = graphene.Int()


class ImportCheckRecordGQLType(graphene.ObjectType):
    id = graphene.String()
    open_type = graphene.String(description="HOUSEHOLD, MEMBER, RM4_HOUSEHOLD, or empty when there is no page to open")
    open_id = graphene.String()
    code = graphene.String()
    name = graphene.String()
    reason = graphene.String(description="Survey status of the departed member: DIED, LEFT or NOT_A_MEMBER")
    new_head = graphene.String(description="Head of the same household in the live registry")
    location = graphene.Field(LocationGQLType)


class ImportCheckRecordConnection(graphene.relay.Connection):
    class Meta:
        node = ImportCheckRecordGQLType

    total_count = graphene.Int()

    def resolve_total_count(root, info):
        return len(root.iterable)
