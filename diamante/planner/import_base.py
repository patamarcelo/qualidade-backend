"""Importação explícita de mapa base: KML para desenho, XLSX para área oficial.

Somente a geometria dos Plantios elegíveis sem contorno é preenchida.
A simulação é o padrão e não grava no banco.
"""
from decimal import Decimal, InvalidOperation
from pathlib import Path

from django.db import transaction
from django.utils import timezone
from openpyxl import load_workbook

from ..models import Projeto, Talhao
from ..services.talhao_kml import read_kml_candidates, polygon_geometry
from ..services.plantio_geometry import sync_missing_plantio_geometry
from .geometry import polygon, area_m2


def _name(value):
    return "" if value is None else str(value).strip()


def _area(value, row):
    try:
        area = Decimal(str(value).strip().replace(",", "."))
        if not area.is_finite() or area <= 0 or area > Decimal("9999.99"):
            raise InvalidOperation()
        rounded = area.quantize(Decimal("0.01"))
        if rounded != area:
            raise InvalidOperation()
        return rounded
    except (InvalidOperation, ValueError, TypeError):
        raise ValueError(f"Linha {row}: área oficial inválida: {value!r}.") from None


def read_official_areas(xlsx_path, project_name, sheet="Plantio"):
    workbook = load_workbook(xlsx_path, read_only=True, data_only=True)
    try:
        rows = workbook[sheet].iter_rows(values_only=True)
        header = [_name(value) for value in next(rows, ())]
        required = ("Projeto", "Talhao", "Area Planejada")
        if any(header.count(column) != 1 for column in required):
            raise ValueError(f"Cabeçalho deve conter exatamente uma coluna de cada: {required}.")
        project_idx, name_idx, area_idx = [header.index(c) for c in required]
        result = {}
        for number, row in enumerate(rows, start=2):
            if all(value is None or value == "" for value in row):
                continue
            if _name(row[project_idx]).casefold() != project_name.casefold():
                raise ValueError(f"Linha {number}: projeto diferente de {project_name}.")
            name = _name(row[name_idx])
            key = name.casefold()
            if not name or key in result:
                raise ValueError(f"Linha {number}: talhão ausente ou duplicado: {name!r}.")
            result[key] = (name, _area(row[area_idx], number))
        if not result:
            raise ValueError("Planilha sem talhões.")
        return result
    finally:
        workbook.close()


def read_base_geometries(kml_path):
    result = {}
    for candidate in read_kml_candidates(Path(kml_path).read_bytes()):
        name = _name(candidate[0])
        key = name.casefold()
        if not name or key in result:
            raise ValueError(f"KML: polígono sem nome ou duplicado: {name!r}.")
        try:
            points, center = polygon_geometry(candidate)
            geometric_area = Decimal(str(area_m2(polygon(points)) / 10000)).quantize(Decimal("0.01"))
        except Exception as exc:
            raise ValueError(f"KML: geometria inválida de {name}: {exc}") from exc
        result[key] = (points, center, geometric_area)
    return result


def importar_mapa_base(projeto_nome, kml_path, xlsx_path, *,
                       confirmar=False, id_d_esperado=None, sheet="Plantio"):
    """Valida correspondência 1:1 antes de escrever. Somente confirmar=True grava.

    A planilha/KML representam o mapa base completo de um único projeto.
    Registros fora dos arquivos preservam áreas e geometrias; apenas um eventual
    draw_default=True é desmarcado. Não cria, exclui nem renomeia registros.
    """
    if not isinstance(confirmar, bool):
        raise ValueError("confirmar deve ser True ou False.")
    projeto_nome = _name(projeto_nome)
    if not projeto_nome:
        raise ValueError("Informe o nome exato do projeto.")
    areas = read_official_areas(xlsx_path, projeto_nome, sheet)
    geometries = read_base_geometries(kml_path)
    if areas.keys() != geometries.keys():
        raise ValueError(
            f"Arquivos divergentes. Sem KML: {sorted(areas.keys() - geometries.keys())}; "
            f"sem área oficial: {sorted(geometries.keys() - areas.keys())}."
        )

    with transaction.atomic():
        project_qs = Projeto.objects
        if confirmar:
            project_qs = project_qs.select_for_update()
        projeto = project_qs.get(nome__iexact=projeto_nome)
        if not projeto.ativo:
            raise ValueError("Projeto inativo.")
        if id_d_esperado is not None and projeto.id_d != id_d_esperado:
            raise ValueError(f"ID_D inesperado: {projeto.id_d}.")
        qs = Talhao.objects.filter(fazenda=projeto).order_by("pk")
        if confirmar:
            qs = qs.select_for_update()
        records = list(qs)
        by_name = {}
        for t in records:
            key = _name(t.id_talhao).casefold()
            if key in areas:
                if key in by_name:
                    raise ValueError(f"Cadastro duplicado: {t.id_talhao}.")
                by_name[key] = t
        missing = areas.keys() - by_name.keys()
        if missing:
            raise ValueError(f"Talhões não cadastrados: {sorted(missing)}.")

        report = []
        updates = []
        for key in sorted(areas):
            t = by_name[key]
            _, official_area = areas[key]
            points, center, geometric_area = geometries[key]
            expected_id = f"{projeto.id_d}{t.id_talhao}"
            if t.id_unico != expected_id or len(expected_id) > 10:
                raise ValueError(f"ID único inconsistente: {t.id_unico} (esperado {expected_id}).")
            if not t.ativo or t.talhao_origem_id is not None:
                raise ValueError(f"Talhão inativo ou derivado: {t.id_talhao}.")
            changed = (
                t.area_total != official_area or not t.draw_default
                or t.map_geo_points != points or t.map_centro_id != center
            )
            report.append({
                "id": t.pk, "talhao": t.id_talhao, "id_unico": t.id_unico,
                "area_anterior": t.area_total, "area_oficial": official_area,
                "area_kml": geometric_area, "vertices": len(points),
                "base_anterior": t.draw_default, "alterar": changed,
            })
            if changed:
                t.area_total = official_area
                t.map_geo_points = points
                t.map_centro_id = center
                t.draw_default = True
                updates.append(t)

        base_ids = {t.pk for t in by_name.values()}
        nonbase = [t for t in records if t.pk not in base_ids]
        demote = [t for t in nonbase if t.draw_default]

        if confirmar:
            now = timezone.now()
            for t in updates:
                t.modificado = now
            if updates:
                Talhao.objects.bulk_update(updates, [
                    "area_total", "map_geo_points", "map_centro_id", "draw_default", "modificado",
                ])
            if demote:
                Talhao.objects.filter(pk__in=[t.pk for t in demote], fazenda=projeto).update(
                    draw_default=False, modificado=now,
                )

        # Importação também pode ser repetida sem alterar um KML já cadastrado:
        # ela só complementa plantios que ainda não tenham geometria.
        for item in report:
            t = by_name[_name(item["talhao"]).casefold()]
            count = sync_missing_plantio_geometry(t, confirmar=confirmar)
            item["plantios_a_sincronizar"] = count if not confirmar else 0
            item["plantios_sincronizados"] = count if confirmar else 0

        return {
            "simulacao": not confirmar,
            "projeto": projeto.nome,
            "id_d": projeto.id_d,
            "total_cadastrado": len(records),
            "total_base": len(report),
            "total_fora_base": len(nonbase),
            "area_oficial_total": sum((r["area_oficial"] for r in report), Decimal("0.00")),
            "area_kml_total": sum((r["area_kml"] for r in report), Decimal("0.00")),
            "bases_a_atualizar": len(updates),
            "plantios_a_sincronizar": sum(r["plantios_a_sincronizar"] for r in report),
            "plantios_sincronizados": sum(r["plantios_sincronizados"] for r in report),
            "bases_a_desmarcar": [t.id_talhao for t in demote],
            "talhoes": report,
        }
