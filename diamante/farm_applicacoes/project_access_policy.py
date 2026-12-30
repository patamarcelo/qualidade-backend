"""Pure policy for legacy claim compatibility."""
import json

def normalize_names(value):
    if not isinstance(value, list):
        return []
    return sorted({v.strip() for v in value if isinstance(v, str) and v.strip()})


def size(claims):
    return len(json.dumps(claims, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def legacy_projection(claims, requested):
    """Keep all legacy grants if they fit, otherwise retain only existing grants
    that are still authorized. The full list is stored separately.
    """
    candidate = {**claims, "projetosLiberados": requested}
    if size(candidate) <= 1000:
        return candidate
    previous = normalize_names(claims.get("projetosLiberados"))
    candidate["projetosLiberados"] = [name for name in previous if name in requested]
    if size(candidate) > 1000:
        raise ValueError("As permissões gerais excedem o limite do Firebase; revise-as antes de salvar.")
    return candidate


