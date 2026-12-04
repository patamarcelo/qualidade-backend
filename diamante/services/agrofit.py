"""Read-only client for the official Embrapa Agrofit API."""
import hashlib
from concurrent.futures import ThreadPoolExecutor
import os
import re
import unicodedata

import requests
from django.core.cache import cache
from django.db import connection, transaction
from django.db.models import Max
from django.utils import timezone
from datetime import timedelta

from diamante.models import AgrofitProduto

TOKEN_URL = "https://api.cnptia.embrapa.br/token"
CATALOG_URL = "https://api.cnptia.embrapa.br/agrofit/v1/produtos-formulados"
UNIT_MAP = {"liquido": "l_ha", "solido": "kg_ha", "unidade": "un_ha"}
SYNC_INTERVAL = timedelta(days=10)
SYNC_LOCK_ID = 777103
VERSION_URL = "https://api.cnptia.embrapa.br/agrofit/v1/versao"
MAX_PAGES = 200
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


def _version(token):
    response = requests.get(
        VERSION_URL,
        headers={"Authorization": "Bearer " + token, "Accept": "application/json"},
        timeout=TIMEOUT, allow_redirects=False,
    )
    if response.status_code == 401:
        response = requests.get(
            VERSION_URL,
            headers={"Authorization": "Bearer " + _token(force=True), "Accept": "application/json"},
            timeout=TIMEOUT, allow_redirects=False,
        )
    data = _check_response(response)
    try:
        version = data[0]
        count = int(version["total_produtos_formulados"])
        if count <= 0:
            raise ValueError("empty catalog")
        return version.get("data_ultima_atualizacao"), count
    except (TypeError, KeyError, IndexError, ValueError) as exc:
        raise AgrofitError("Metadados inválidos do catálogo Agrofit.") from exc


def _download_catalog():
    """Download all pages and verify count and version before saving anything."""
    try:
        token = _token()
        version = _version(token)
        first, total = _catalog_page(1, token)
        try:
            pages = int(total)
        except (ValueError, TypeError) as exc:
            raise AgrofitError("O Agrofit não informou a paginação do catálogo.") from exc
        if not 1 <= pages <= MAX_PAGES:
            raise AgrofitError("Quantidade de páginas inesperada no Agrofit.")
        rows = list(first)
        if pages > 1:
            with ThreadPoolExecutor(max_workers=6) as executor:
                for data, reported_pages in executor.map(
                    lambda page: _catalog_page(page, token), range(2, pages + 1)
                ):
                    if str(reported_pages) != str(pages):
                        raise AgrofitError("A paginação do Agrofit mudou durante a consulta.")
                    rows.extend(data)
        if len(rows) != version[1] or _version(_token()) != version:
            raise AgrofitError("O catálogo Agrofit está incompleto ou mudou durante a sincronização.")
        return rows
    except requests.RequestException as exc:
        raise AgrofitError("Não foi possível carregar o catálogo Agrofit.") from exc


def _build_products(rows, synced_at):
    products = []
    seen = set()
    for row in rows:
        if not isinstance(row, dict):
            raise AgrofitError("Registro inválido no catálogo Agrofit.")
        registration = str(row.get("numero_registro") or "").strip()
        names = _strings(row.get("marca_comercial"))
        if not registration or len(registration) > 40 or registration in seen:
            raise AgrofitError("Registro MAPA ausente, inválido ou duplicado no catálogo.")
        seen.add(registration)
        products.append(AgrofitProduto(
            registro_mapa=registration,
            marcas_comerciais=names,
            busca_normalizada="\\n".join(_normalize(name) for name in names),
            dados_completos=row,
            ativo=True,
            sincronizado_em=synced_at,
        ))
    if not products:
        raise AgrofitError("O catálogo Agrofit está vazio.")
    return products


def _sync_due(last, now):
    """Compare local calendar dates so the daily 04:00 job does not slip a day."""
    return last is None or (
        timezone.localdate(now) - timezone.localdate(last) >= SYNC_INTERVAL
    )


def sync_catalog(force=False):
    """Synchronize at most every ten days unless explicitly forced.

    PostgreSQL session advisory lock prevents overlapping manual/cron downloads.
    All external calls finish before the atomic database replacement.
    """
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_try_advisory_lock(%s)", [SYNC_LOCK_ID])
        acquired = cursor.fetchone()[0]
    if not acquired:
        return {"status": "busy"}
    try:
        last = AgrofitProduto.objects.filter(ativo=True).aggregate(
            latest=Max("sincronizado_em")
        )["latest"]
        if not force and not _sync_due(last, timezone.now()):
            return {"status": "skipped", "last_sync": last.isoformat()}

        rows = _download_catalog()
        synced_at = timezone.now()
        products = _build_products(rows, synced_at)
        registrations = [item.registro_mapa for item in products]

        with transaction.atomic():
            AgrofitProduto.objects.bulk_create(
                products, batch_size=250, update_conflicts=True,
                unique_fields=["registro_mapa"],
                update_fields=["marcas_comerciais", "busca_normalizada",
                               "dados_completos", "ativo", "sincronizado_em"],
            )
            inactive = AgrofitProduto.objects.filter(ativo=True).exclude(
                registro_mapa__in=registrations
            ).update(ativo=False)
        return {"status": "synced", "total": len(products),
                "inactivated": inactive, "last_sync": synced_at.isoformat()}
    finally:
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_unlock(%s)", [SYNC_LOCK_ID])


def search_products(term):
    """The autocomplete never contacts the external API."""
    term = term.strip()
    if len(term) < 3 or len(term) > 100:
        return []
    active = AgrofitProduto.objects.filter(ativo=True)
    rows = list(active.filter(busca_normalizada__contains=_normalize(term))
                .values_list("dados_completos", flat=True))
    if not rows and not active.exists():
        raise AgrofitError("Catálogo Agrofit ainda não sincronizado. Cadastro manual disponível.", 503)
    return _suggestions(rows, term)
