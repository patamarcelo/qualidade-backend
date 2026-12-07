"""Adapt the map response for existing mobile clients without changing stored IDs."""


def normalize_map_rows(rows):
    result = []
    for source in rows:
        row = dict(source)
        row["projeto_id_farmbox_real"] = row["talhao__fazenda__id_farmbox"]
        row["plantio_id_farmbox_real"] = row["id_farmbox"]
        row["projeto_id_operacional"] = row["talhao__fazenda__id_farmbox"] if row["talhao__fazenda__id_farmbox"] is not None else row["talhao__fazenda_id"]
        row["plantio_id_operacional"] = row["id_farmbox"] if row["id_farmbox"] is not None else row["pk"]
        # Legacy Fetch-rn map screen consumes these keys as operational IDs.
        row["talhao__fazenda__id_farmbox"] = row["projeto_id_operacional"]
        row["id_farmbox"] = row["plantio_id_operacional"]
        base_points = row.pop("talhao__map_geo_points", None)
        base_center = row.pop("talhao__map_centro_id", None)
        row["map_geo_points"] = row.get("map_geo_points") or base_points or []
        row["map_centro_id"] = row.get("map_centro_id") or base_center
        result.append(row)
    return result
