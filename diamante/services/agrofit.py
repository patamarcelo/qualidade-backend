"""Read-only client for the official Embrapa Agrofit API."""
import hashlib
import gzip
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
import os
import re
import unicodedata

import requests
from django.core.cache import cache, caches

TOKEN_URL = "https://api.cnptia.embrapa.br/token"
CATALOG_URL = "https://api.cnptia.embrapa.br/agrofit/v1/produtos-formulados"
CATALOG_KEY = "agrofit:catalog:v2"
catalog_cache = caches["agrofit"]
UNIT_MAP = {"liquido": "l_ha", "solido": "kg_ha", "unidade": "un_ha"}
CATALOG_TTL = 86400
STALE_TTL = 7 * CATALOG_TTL
MAX_PAGES = 200
_catalog_lock = threading.Lock()
_catalog_memory = None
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
                "unidade_medida": UNIT_MAP.get(formulation),
            })
    return sorted(results, key=lambda x: (
        not _normalize(x["produto"]).startswith(normalized_term),
        _normalize(x["produto"]), x["registro_mapa"],
    ))[:40]


def _catalog_page(page, token):
    response = requests.get(
        CATALOG_URL, params={"page": page},
        headers={"Authorization": "Bearer " + token, "Accept": "application/json"},
        timeout=TIMEOUT, allow_redirects=False,
    )
    if response.status_code == 401:
        token = _token(force=True)
        response = requests.get(
            CATALOG_URL, params={"page": page},
            headers={"Authorization": "Bearer " + token, "Accept": "application/json"},
            timeout=TIMEOUT, allow_redirects=False,
        )
    data = _check_response(response)
    if not isinstance(data, list) or not data:
        raise AgrofitError("Página inválida ou vazia no catálogo Agrofit.")
    return data, response.headers.get("X-Pages")


def _compact(rows):
    fields = ("numero_registro", "marca_comercial", "titular_registro",
              "classe_categoria_agronomica", "formulacao", "ingrediente_ativo")
    return [{key: row.get(key) for key in fields} for row in rows
            if isinstance(row, dict)]


def _download_catalog():
    try:
        first, total = _catalog_page(1, _token())
        try:
            pages = int(total)
        except (ValueError, TypeError) as exc:
            raise AgrofitError("O Agrofit não informou a paginação do catálogo.") from exc
        if not 1 <= pages <= MAX_PAGES:
            raise AgrofitError("Quantidade de páginas inesperada no Agrofit.")
        rows = _compact(first)
        if pages > 1:
            token = _token()
            with ThreadPoolExecutor(max_workers=6) as executor:
                for data, reported_pages in executor.map(
                    lambda page: _catalog_page(page, token), range(2, pages + 1)
                ):
                    if reported_pages is not None and str(reported_pages) != str(pages):
                        raise AgrofitError("A paginação do Agrofit mudou durante a consulta.")
                    rows.extend(_compact(data))
        if not rows:
            raise AgrofitError("O catálogo Agrofit está vazio.")
        return rows
    except requests.RequestException as exc:
        raise AgrofitError("Não foi possível carregar o catálogo Agrofit. Tente novamente ou cadastre manualmente.") from exc


def _read_catalog_cache():
    global _catalog_memory
    if _catalog_memory is not None and time.time() < _catalog_memory["updated_at"] + CATALOG_TTL:
        return _catalog_memory
    payload = catalog_cache.get(CATALOG_KEY)
    if payload is not None:
        try:
            snapshot = json.loads(gzip.decompress(payload))
            if isinstance(snapshot, dict) and isinstance(snapshot.get("rows"), list) and isinstance(snapshot.get("updated_at"), (int, float)):
                if _catalog_memory is None or snapshot["updated_at"] > _catalog_memory["updated_at"]:
                    _catalog_memory = snapshot
        except (OSError, ValueError, TypeError):
            pass
    return _catalog_memory


def get_catalog():
    """Refresh on demand, never replace a complete snapshot with partial data."""
    global _catalog_memory
    snapshot = _read_catalog_cache()
    if snapshot and time.time() < snapshot["updated_at"] + CATALOG_TTL:
        return snapshot["rows"]
    with _catalog_lock:
        snapshot = _read_catalog_cache()
        if snapshot and time.time() < snapshot["updated_at"] + CATALOG_TTL:
            return snapshot["rows"]
        try:
            rows = _download_catalog()
        except AgrofitError:
            if snapshot and time.time() < snapshot["updated_at"] + STALE_TTL:
                return snapshot["rows"]
            raise
        snapshot = {"updated_at": time.time(), "rows": rows}
        _catalog_memory = snapshot
        catalog_cache.set(CATALOG_KEY, gzip.compress(json.dumps(
            snapshot, ensure_ascii=False, separators=(",", ":")
        ).encode("utf-8")), STALE_TTL)
        return rows


def search_products(term):
    term = term.strip()
    if len(term) < 3 or len(term) > 100:
        return []
    return _suggestions(get_catalog(), term)
