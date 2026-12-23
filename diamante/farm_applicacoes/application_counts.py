"""Aggregated open AP counts, scoped to the authenticated user's allowed projects."""

OPEN_STATUSES = ("sought", "active")


def count_open_applications(collection, projects):
    """Count documents, not plantations. Exclude mixed-project/malformed APs."""
    if not projects:
        return {}
    names = sorted({name for _, name in projects})
    pipeline = [
        {"$match": {
            "farmApplicacoes": True,
            "plantations": {"$type": "array"},
            "status": {"$in": list(OPEN_STATUSES)},
            "plantations.0.plantation.farm_name": {"$in": names},
        }},
        {"$project": {
            "project_names": {"$map": {
                "input": "$plantations",
                "as": "row",
                "in": {"$ifNull": ["$$row.plantation.farm_name", None]},
            }},
        }},
        # The first plantation is authorized. Require every other plantation
        # to belong to that same project, as in the regular application API.
        {"$match": {"$expr": {"$eq": [
            {"$size": {"$setUnion": ["$project_names", []]}}, 1
        ]}}},
        {"$group": {
            "_id": {"$arrayElemAt": ["$project_names", 0]},
            "count": {"$sum": 1},
        }},
    ]
    by_name = {row["_id"]: row["count"] for row in collection.aggregate(pipeline)}
    return {str(project_id): by_name.get(name, 0) for project_id, name in projects}
