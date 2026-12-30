"""Database-backed routing and outstanding Farmbox requirements for Pré-ST."""
from decimal import Decimal, InvalidOperation
import re
import unicodedata

from .models import EmailAberturaST, Projeto


def normalize(value):
    value = "".join(c for c in unicodedata.normalize("NFKD", str(value or "")) if not unicodedata.combining(c))
    return " ".join(value.lower().split())


def project_alias(value):
    return re.sub(r"^(fazenda|projeto)\s+", "", normalize(value))


def project_catalog():
    return list(Projeto.objects.select_related("fazenda").order_by("nome"))


def project_config(project):
    return {
        "id": project.pk,
        "id_d": project.id_d,
        "id_farmbox": project.id_farmbox,
        "nome": project.nome,
        "fazenda_id": project.fazenda_id,
        "fazenda_nome": project.fazenda.nome,
        "protheus_enabled": project.protheus_enabled,
        "protheus_filial": project.protheus_filial,
        "protheus_armazem": project.protheus_armazem,
    }


def resolve_project(catalog, name, farmbox_id=None):
    if farmbox_id is not None:
        matches = [p for p in catalog if p.id_farmbox is not None and str(p.id_farmbox) == str(farmbox_id)]
        if len(matches) == 1:
            return matches[0]
    key = normalize(name)
    if not key:
        return None
    exact = [p for p in catalog if normalize(p.nome) == key]
    if len(exact) == 1:
        return exact[0]
    aliases = [p for p in catalog if project_alias(p.nome) == project_alias(name)]
    return aliases[0] if len(aliases) == 1 else None


def pre_st_email_recipients(catalog, names):
    """Select active opening-notification recipients by actual project IDs."""
    selected = [resolve_project(catalog, name) for name in names]
    if any(project is None for project in selected):
        raise ValueError("Projeto não identificado para os e-mails da Pré-ST.")
    project_ids = {project.pk for project in selected}
    return list(
        EmailAberturaST.objects.filter(
            ativo=True,
            atividade__tipo="Abertura St",
            projetos__pk__in=project_ids,
        ).order_by("email").values_list("email", flat=True).distinct()
    )


def destination(project):
    if project is None or not project.protheus_enabled:
        return None
    filial, armazem = project.protheus_filial.strip(), project.protheus_armazem.strip()
    if not re.fullmatch(r"[0-9]{4}", filial) or not re.fullmatch(r"[0-9]{2}", armazem):
        return None
    return project.fazenda_id, filial, armazem


def resolve_destination(catalog, names):
    if not isinstance(names, list) or not names:
        raise ValueError("Selecione pelo menos um projeto.")
    selected = [resolve_project(catalog, name) for name in names]
    if any(destination(p) is None for p in selected):
        raise ValueError("Projeto não identificado ou sem filial/armazém habilitados para Pré-ST.")
    routes = {destination(p)[1:] for p in selected}
    if len(routes) != 1:
        raise ValueError("Selecione apenas projetos com a mesma filial e armazém de destino.")
    filial, armazem = routes.pop()
    # A Pré-ST has exactly one fiscal destination. Its general requirements
    # include projects at that destination within each explicitly selected farm,
    # preserving the old single-farm scope without including unrelated farms.
    return frozenset(p.fazenda_id for p in selected), filial, armazem


def resolve_request_route(catalog, names):
    """Internal requests have no fiscal destination; scope to selected projects."""
    if not isinstance(names, list) or not names:
        raise ValueError("Selecione pelo menos um projeto.")
    selected = [resolve_project(catalog, name) for name in names]
    if any(p is None for p in selected):
        raise ValueError("Projeto não identificado.")
    modes = {p.protheus_enabled for p in selected}
    if len(modes) != 1:
        raise ValueError("Não misture projetos com e sem integração Protheus na mesma solicitação.")
    if modes == {True}:
        return "protheus", resolve_destination(catalog, names)
    if len({p.fazenda_id for p in selected}) != 1:
        raise ValueError("Selecione apenas projetos da mesma fazenda para a solicitação interna.")
    return "internal", ("internal", frozenset(normalize(p.nome) for p in selected))


def number(value):
    try:
        result = Decimal(str(value if value is not None else 0))
    except (InvalidOperation, ValueError, TypeError):
        raise ValueError("Quantidade ou área inválida em uma aplicação Farmbox.")
    if not result.is_finite():
        raise ValueError("Quantidade ou área inválida em uma aplicação Farmbox.")
    return result


def consolidate_open_apps(apps, catalog, route):
    grouped = {}
    if route is None:
        return []
    for app in apps:
        if app.get("status") != "sought":
            continue
        area = Decimal(0)
        for entry in app.get("plantations") or []:
            plantation = entry.get("plantation") or {}
            farm = plantation.get("farm") or {}
            project = resolve_project(catalog, plantation.get("farm_name"), farm.get("id"))
            if route[0] == "internal":
                matches = project is not None and not project.protheus_enabled and normalize(project.nome) in route[1]
            else:
                project_route = destination(project)
                matches = (project_route is not None and project_route[0] in route[0]
                           and project_route[1:] == route[1:])
            if matches:
                area += max(Decimal(0), number(entry.get("sought_area")) - number(entry.get("applied_area")))
        if area <= 0:
            continue
        for entry in app.get("inputs") or []:
            product = entry.get("input") or {}
            if normalize(product.get("input_type_name")) == "operacao":
                continue
            input_id = product.get("id")
            if input_id is None:
                raise ValueError("Insumo sem ID em uma aplicação em aberto.")
            quantity = area * number(entry.get("sought_dosage_value"))
            if quantity <= 0:
                continue
            item = grouped.setdefault(str(input_id), {
                "inputId": input_id, "inputName": product.get("name") or "",
                "inputType": product.get("input_type_name") or "", "totalQuantityOpen": Decimal(0),
            })
            item["totalQuantityOpen"] += quantity
    return sorted(
        [{**item, "totalQuantityOpen": float(item["totalQuantityOpen"])} for item in grouped.values()],
        key=lambda item: item["inputName"].casefold(),
    )


def current_requirements(catalog, route):
    # Same Farmbox collection used by the web application. Query only open APs.
    from qualidade_project.mongo_api import conect_mongo_db
    collection = conect_mongo_db()[0]
    try:
        apps = collection.find({"status": "sought"}, {
            "status": 1, "plantations.plantation.farm_name": 1,
            "plantations.plantation.farm.id": 1,
            "plantations.sought_area": 1, "plantations.applied_area": 1,
            "inputs.input": 1, "inputs.sought_dosage_value": 1,
        })
        return consolidate_open_apps(apps, catalog, route)
    finally:
        collection.database.client.close()
