"""Pure policy for legacy claim compatibility."""
import json

def normalize_names(value):
    if not isinstance(value, list):
        return []
    return sorted({v.strip() for v in value if isinstance(v, str) and v.strip()})


def serialize_claims(claims):
    """Firebase Python accepts a JSON string. Send the exact bytes measured."""
    return json.dumps(claims, ensure_ascii=False, separators=(",", ":"))


def size(claims):
    return len(serialize_claims(claims).encode("utf-8"))


def legacy_projection(claims, requested):
    """Keep all legacy grants if they fit, otherwise retain only existing grants
    that are still authorized. The full list is stored separately.
    """
    candidate = {**claims, "projetosLiberados": requested}
    if size(candidate) <= 1000:
        return candidate
    previous = normalize_names(claims.get("projetosLiberados"))
    # If this is only an expansion, keep the existing legacy claims unchanged
    # and do not force another Firebase write just to reorder names.
    raw_previous = claims.get("projetosLiberados")
    if (isinstance(raw_previous, list)
            and all(isinstance(name, str) and name.strip() for name in raw_previous)
            and set(previous).issubset(requested)):
        return dict(claims)
    candidate["projetosLiberados"] = [name for name in previous if name in requested]
    if size(candidate) > 1000:
        raise ValueError("As permissões gerais excedem o limite do Firebase; revise-as antes de salvar.")
    return candidate


