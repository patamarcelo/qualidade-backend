"""Read-only client for the official Embrapa Agrofit API."""
import hashlib
import os
import re
import unicodedata

import requests
from django.core.cache import cache

TOKEN_URL = "https://api.cnptia.embrapa.br/token"
SEARCH_URL = "https://api.cnptia.embrapa.br/agrofit/v1/search/produtos-formulados"
TIMEOUT = (3, 8)
TYPE_MAP = {name: name for name in (
    "acaricida", "adjuvante", "fertilizante", "fungicida", "herbicida",
    "inseticida", "protetor", "regulador",
)}
FORM_MAP = {
    "SL": "liquido", "SC": "liquido", "EC": "liquido", "EW": "liquido",
    "SE": "liquido", "OD": "liquido", "CS": "liquido",
    "WG": "solido", "WP": "solido", "SG": "solido", "SP": "solido",
    "GR": "solido", "DP": "solido",
}


class AgrofitError(Exception):
    def __init__(self, message, status=502):
        super().__init__(message)
        self.status = status


def _normalize(value):
    return "".join(c for c in unicodedata.normalize("NFKD", str(value))
                   if not unicodedata.combining(c)).casefold().strip()


def _strings(value):
    if isinstance(value, str):
        return [value.strip()] if value.strip() else []
    if isinstance(value, list):
        return [v.strip() for v in value if isinstance(v, str) and v.strip()]
    return []


def _check_response(response):
    if response.status_code == 429:
        raise AgrofitError("Limite de consultas Agrofit atingido. Tente mais tarde.", 429)
    if response.status_code in (401, 403):
        raise AgrofitError("Acesso ao Agrofit não autorizado. Verifique as credenciais e a assinatura.", 503)
    if not response.ok:
        raise AgrofitError("O Agrofit está indisponível. Tente novamente ou cadastre manualmente.")
    try:
        return response.json()
    except ValueError as exc:
        raise AgrofitError("Resposta inválida do Agrofit.") from exc


def _token(force=False):
    client = os.environ.get("AGROFIT_CLIENT_ID", "").strip()
    secret = os.environ.get("AGROFIT_CLIENT_SECRET", "").strip()
    if not client or not secret:
        raise AgrofitError("Credenciais Agrofit não configuradas no servidor.", 503)
    key = "agrofit:token:" + hashlib.sha256(client.encode()).hexdigest()
    if not force:
        cached = cache.get(key)
        if cached:
            return cached
    response = requests.post(
        TOKEN_URL, auth=(client, secret),
        data={"grant_type": "client_credentials"},
        timeout=TIMEOUT, allow_redirects=False,
    )
    data = _check_response(response)
    if not isinstance(data, dict) or not isinstance(data.get("access_token"), str) or not data["access_token"]:
        raise AgrofitError("O Agrofit não retornou um token válido.")
    try:
        ttl = int(data.get("expires_in", 3600))
    except (ValueError, TypeError):
        ttl = 3600
    if ttl > 60:
        cache.set(key, data["access_token"], min(ttl - 60, 86400))
    return data["access_token"]


def _suggestions(rows, term):
    results = []
    seen = set()
    normalized_term = _normalize(term)
    for row in rows:
        if not isinstance(row, dict):
            continue
        classes = _strings(row.get("classe_categoria_agronomica"))
        mapped = [TYPE_MAP.get(_normalize(c)) for c in classes]
        kind = mapped[0] if mapped and all(v == mapped[0] for v in mapped) else None
        formula = str(row.get("formulacao") or "")
        code = re.match(r"^([A-Za-z]{2})(?:\s|-|$)", formula)
        formulation = FORM_MAP.get(code.group(1).upper()) if code else None
        registration = str(row.get("numero_registro") or "")
        for name in _strings(row.get("marca_comercial")):
            if normalized_term not in _normalize(name) or len(name) > 140:
                continue
            key = (_normalize(name), registration)
            if key in seen:
                continue
            seen.add(key)
            results.append({
                "produto": name,
                "registro_mapa": registration,
                "titular_registro": str(row.get("titular_registro") or ""),
                "ingredientes": _strings(row.get("ingrediente_ativo")),
                "classes": classes,
                "formulacao_agrofit": formula,
                "tipo": kind,
                "formulacao": formulation,
            })
    return sorted(results, key=lambda x: (
        not _normalize(x["produto"]).startswith(normalized_term),
        _normalize(x["produto"]), x["registro_mapa"],
    ))[:40]


def search_products(term):
    term = term.strip()
    if len(term) < 3 or len(term) > 100:
        return []
    key = "agrofit:search:v1:" + hashlib.sha256(term.casefold().encode()).hexdigest()
    cached = cache.get(key)
    if cached is not None:
        return cached
    try:
        token = _token()
        for attempt in range(2):
            response = requests.get(
                SEARCH_URL, params={"marca_comercial": term, "page": 1},
                headers={"Authorization": "Bearer " + token, "Accept": "application/json"},
                timeout=TIMEOUT, allow_redirects=False,
            )
            if response.status_code == 401 and attempt == 0:
                token = _token(force=True)
                continue
            break
        data = _check_response(response)
    except requests.RequestException as exc:
        raise AgrofitError("Não foi possível consultar o Agrofit. Tente novamente ou cadastre manualmente.") from exc
    if not isinstance(data, list):
        raise AgrofitError("Formato inesperado na resposta do Agrofit.")
    results = _suggestions(data, term)
    cache.set(key, results, 3600)
    return results
