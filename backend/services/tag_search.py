"""One scoped, tiered tag search. Dict keys are unique animal IDs."""
import re

from sqlalchemy import String, cast, func, literal, or_, select, union_all

from models import Animal, AnimalIdentifier


def normalize_tag(value):
    return re.sub(r"[\s-]+", "", value.strip().upper())


def normalized_tag_sql(column):
    value = func.upper(column)
    for character in (" ", "-", "\t", "\r", "\n"):
        value = func.replace(value, character, "")
    return value


def eid_forms(query):
    """Decimal EIDs have 15 digits; hex may have a 0x prefix or zero padding."""
    if re.fullmatch(r"[0-9]{15}", query):
        number = int(query)
    elif re.fullmatch(r"(?:0X)?[0-9A-F]+", query):
        number = int(query.removeprefix("0X"), 16)
        if not 0 <= number < 10**15:
            return set()
    else:
        return set()
    return {str(number), format(number, "X")}


async def tag_match(db, q, filters=(), *, identifier_type=None):
    """Return {animal_id: {id_type, id_value}} from ONLY the best nonempty tier.

    Apply eligibility before choosing a tier. Callers filter with id IN(result),
    including an empty result, so no match can never mean all animals.
    """
    query = normalize_tag(q)
    if not query:
        return {}
    eligible = select(Animal.id).where(*filters)
    tags = union_all(
        select(Animal.id.label("animal_id"), literal("TAG_NUMBER").label("id_type"),
               Animal.tag_number.label("id_value"), literal(0).label("priority"))
        .where(Animal.id.in_(eligible), literal(identifier_type is None)),
        select(AnimalIdentifier.animal_id, cast(AnimalIdentifier.id_type, String),
               AnimalIdentifier.id_value, AnimalIdentifier.id)
        .where(AnimalIdentifier.is_active.is_(True), AnimalIdentifier.animal_id.in_(eligible),
               AnimalIdentifier.id_type == identifier_type if identifier_type is not None else literal(True)),
    ).subquery()
    value = normalized_tag_sql(tags.c.id_value)
    exact = value == query
    forms = eid_forms(query)
    if forms:
        # Strip optional prefix/leading zeros only for EID equivalence, not visual tags.
        eid_value = func.coalesce(func.nullif(func.ltrim(func.replace(value, "0X", ""), "0"), ""), "0")
        exact = or_(exact, (func.upper(tags.c.id_type) == "EID") & eid_value.in_(forms))
    predicates = [exact]
    if len(query) >= 3:
        if db.bind.dialect.name == "postgresql":
            predicates.append(func.reverse(value).startswith(query[::-1], autoescape=True))
        else:
            predicates.append(func.substr(value, -len(query)) == query)
    predicates.append(value.startswith(query, autoescape=True))
    for predicate in predicates:
        rows = (await db.execute(select(tags).where(predicate).order_by(
            tags.c.priority, tags.c.animal_id, tags.c.id_value))).all()
        if rows:
            matched = {}
            for row in rows:
                matched.setdefault(row.animal_id, {
                    "id_type": row.id_type.upper(), "id_value": row.id_value,
                })
            return matched
    return {}
