"""Exportação preliminar de ODS SIGEF a partir de vértices confirmados.

Preserva a estrutura e os estilos do modelo ODS instalado. A certificação
oficial e a análise de conflitos permanecem sob responsabilidade do SIGEF.
"""
from __future__ import annotations

from app.services.sigef_document import format_sigef_document
import io
import math
from copy import deepcopy
from xml.etree import ElementTree as ET
from zipfile import ZipFile, ZipInfo, ZIP_STORED, ZIP_DEFLATED

from shapely.geometry import shape

from app.services.sigef_ods import (
    TABLE, _template_path, _sheet, _expand_row_cells, _set_identification_value,
    _set_number, _set_string, _decimal_to_dms, serialize_ods_content, compact_row,
)
from app.services.sigef_parcel_review import review_sigef_parcels
from app.services.topcon_perimeter_review import review_topcon_perimeter
from app.services.ps1_persistence import same_vertex


def _required_text(value, field: str) -> str:
    value = str(value or "").strip()
    if not value:
        raise ValueError(f"Preenchimento obrigatório: {field}.")
    if len(value) > 500:
        raise ValueError(f"Campo excessivamente longo: {field}.")
    return value


def _required_number(value, field: str, *, nonnegative: bool = True, strictly_positive: bool = False) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{field}: valor numérico inválido.")
    try:
        number = float(str(value).strip().replace(",", "."))
    except (ValueError, TypeError) as exc:
        raise ValueError(f"{field}: número ausente ou inválido.") from exc
    if not math.isfinite(number) or (nonnegative and number < 0) or (strictly_positive and number <= 0):
        raise ValueError(f"{field}: precisão/altura inválida.")
    return number


def _write_identification(sheet, identity: dict) -> None:
    doc = "".join(c for c in str(identity.get("holder_document") or "") if c.isdigit())
    kind = "Jurídica" if len(doc) == 14 else "Física"
    values = {
        2: str(identity.get("service_nature") or "Particular"),
        5: kind,
        6: _required_text(identity.get("holder_name"), "titular"),
        7: format_sigef_document(doc),
        10: _required_text(identity.get("property_name"), "denominação"),
        11: _required_text(identity.get("situation"), "situação"),
        12: str(identity.get("area_nature") or "Particular"),
        13: str(identity.get("sncr") or ""),
        14: str(identity.get("cns") or ""),
        15: str(identity.get("registration") or ""),
    }
    for row_number, value in values.items():
        _set_identification_value(sheet, row_number, 2, value)
    rows = sheet.findall(TABLE + "table-row")
    if len(rows) < 17:
        raise ValueError("Modelo SIGEF sem linha de municípios.")
    row = rows[16]
    cells = _expand_row_cells(row)
    municipalities = [str(m).strip() for m in (identity.get("municipalities") or []) if str(m).strip()]
    # Como a macro do modelo: A17 é a caixa de seleção (1º município) e a lista
    # lida pelo SIGEF começa em B17 (B17, C17, ...).
    values = municipalities[:1] + municipalities
    while len(cells) < len(values):
        fresh = deepcopy(cells[-1])
        row.append(fresh)
        cells.append(fresh)
    for index, cell in enumerate(cells):
        _set_string(cell, values[index] if index < len(values) else "")
    compact_row(row)


def _write_perimeter(sheet, parcel: dict) -> None:
    vertices = parcel["vertices"]
    if len(vertices) < 3 or len(vertices) > 5000:
        raise ValueError("Perímetro exige de 3 a 5000 vértices.")
    # A geometria e a ordem são derivadas somente destes mesmos vértices.
    checked = review_topcon_perimeter(vertices)
    if not checked["ready_for_ods"]:
        raise ValueError("Perímetro: " + "; ".join((checked["errors"] + checked.get("ods_errors", []) + ["Sigmas individuais ausentes: " + ", ".join(checked.get("missing_sigmas", [])[:10])])[:6]))
    sheet.set(TABLE + "name", str(parcel["_sheet_name"]))
    _set_identification_value(sheet, 3, 2, _required_text(parcel["name"], "parcela"))
    _set_identification_value(sheet, 4, 2, str(parcel["number"]))
    _set_identification_value(sheet, 9, 2, "Geográfica")
    rows = sheet.findall(TABLE + "table-row")
    if len(rows) < 12:
        raise ValueError("Modelo SIGEF sem linha de dados.")
    template_row = rows[11]
    # A linha-modelo da ODS oficial pode representar várias linhas repetidas.
    # Uma linha por vértice: remover a repetição herdada antes de cloná-la.
    template_row.attrib.pop(TABLE + "number-rows-repeated", None)
    template_index = list(sheet).index(template_row)
    sheet.remove(template_row)
    for index, vertex in enumerate(vertices):
        row = deepcopy(template_row)
        cells = _expand_row_cells(row)
        if len(cells) < 12:
            raise ValueError("Modelo SIGEF exige 12 colunas por vértice.")
        name = _required_text(vertex.get("sigef_vertex_code"), "código do vértice")
        if vertex.get("sigef_method") == "PS4":
            calculation = vertex.get("derived_calculation") or {}
            if calculation.get("accuracy_verified") is not True:
                raise ValueError(
                    f"{name}: PS4 sem acurácia horizontal conferida; ODS preenchida bloqueada."
                )
        longitude = float(vertex["longitude"])
        latitude = float(vertex["latitude"])
        # Sigma horizontal única não substitui incertezas individuais por eixo.
        sigma_lon = _required_number(vertex.get("sigma_lon_m"), "sigma longitude", strictly_positive=True)
        sigma_lat = _required_number(vertex.get("sigma_lat_m"), "sigma latitude", strictly_positive=True)
        if vertex.get("height_reference_confirmed") is not True:
            raise ValueError(f"{name}: confirme o referencial elipsoidal da altura h antes de exportar.")
        height = _required_number(vertex.get("ellipsoidal_height_m"), "altura elipsoidal", nonnegative=False)
        sigma_h = _required_number(vertex.get("sigma_h_m"), "sigma altura", strictly_positive=True)
        values = [
            name,
            _decimal_to_dms(longitude, "lon"),
            sigma_lon,
            _decimal_to_dms(latitude, "lat"),
            sigma_lat,
            height,
            sigma_h,
            _required_text(vertex.get("sigef_method"), "método"),
            _required_text(vertex.get("boundary_type"), "tipo de limite"),
            str(vertex.get("confrontant_cns") or ""),
            str(vertex.get("confrontant_registration") or ""),
            _required_text(vertex.get("confrontant"), "confrontante"),
        ]
        for col, value in enumerate(values):
            if col in (2, 4, 5, 6):
                _set_number(cells[col], value)
            else:
                _set_string(cells[col], value)
        sheet.insert(template_index + index, row)


def build_reviewed_sigef_ods(payload: dict, *, approved_ps1_vertices: list[dict] | None = None, approved_pb1_vertices: list[dict] | None = None,
                             ignore_precision: bool = False, ignored: list[str] | None = None) -> bytes:
    """Exportação estruturada, sem validar certificação nem obter dados faltantes."""
    identity = payload.get("identification") or {}
    parcels = payload.get("parcels") or []
    if not isinstance(identity, dict) or not isinstance(parcels, list):
        raise ValueError("Identificação ou parcelas inválidas.")
    if not 1 <= len(parcels) <= 50:
        raise ValueError("Informe de 1 a 50 parcelas.")
    validated_parcels = []
    for index, parcel in enumerate(parcels, 1):
        if not isinstance(parcel, dict):
            raise ValueError(f"Parcela {index}: dados inválidos.")
        vertices = parcel.get("vertices") or []
        for vertex in vertices:
            if vertex.get("sigef_method") == "PB1":
                if not any(
                    saved.get("height_reference_confirmed") is True
                    and (saved.get("derived_calculation") or {}).get("accuracy_verified") is True
                    and same_vertex(saved, vertex)
                    for saved in (approved_pb1_vertices or [])
                ):
                    raise ValueError("PB1 sem aprovação técnica persistida ou com dados alterados; ODS bloqueada.")
            if vertex.get("sigef_method") == "PS1":
                # Only the authenticated route may supply server-persisted approvals.
                # Never accept an approval flag sent in a parcel payload.
                if not any(
                    saved.get("height_reference_confirmed") is True
                    and (saved.get("derived_calculation") or {}).get("accuracy_verified") is True
                    and same_vertex(saved, vertex)
                    for saved in (approved_ps1_vertices or [])
                ):
                    raise ValueError("PS1 sem aprovação técnica persistida ou com dados alterados; ODS bloqueada.")
            if vertex.get("sigef_method") == "PS4" and (
                (vertex.get("derived_calculation") or {}).get("accuracy_verified") is not True
            ):
                raise ValueError(
                    f"Parcela {index}: vértice {vertex.get('sigef_vertex_code') or vertex.get('name')} "
                    "PS4 sem comprovação de acurácia horizontal; ODS bloqueada."
                )
        checked = review_topcon_perimeter(vertices)
        if not checked["ready_for_ods"]:
            raise ValueError(f"Parcela {index}: " + "; ".join((checked["errors"] + checked.get("ods_errors", []) + ["Sigmas individuais ausentes: " + ", ".join(checked.get("missing_sigmas", [])[:10])])[:6]))
        # Furo/encravada demanda modelo específico com anéis e associação correta.
        if len(shape(checked["geometry"]).interiors):
            raise ValueError("Perímetros encravados requerem integração específica.")
        validated_parcels.append({
            **parcel,
            "number": str(parcel.get("number") or index),
            "name": _required_text(parcel.get("name"), f"parcela {index}"),
            "geometry": checked["geometry"],
            "_sheet_name": f"perimetro_{index}",
        })
    check = review_sigef_parcels({
        "identification": identity,
        "parcels": validated_parcels,
        "neighbors": payload.get("neighbors") or [],
    })
    errors = check["errors"]
    if ignore_precision:
        # Só ODS simulada (coordenadas deslocadas para remedição): precisão σP acima do padrão não trava.
        skipped = [e for e in errors if "acima do padrão de" in e]
        if ignored is not None:
            ignored.extend(skipped)
        errors = [e for e in errors if e not in skipped]
    if errors:
        raise ValueError("Pré-validação SIGEF: " + "; ".join(errors[:8]))

    template = _template_path()
    if not template.is_file():
        raise ValueError("Modelo ODS SIGEF não disponível no backend.")
    with ZipFile(template) as source:
        original_xml = source.read("content.xml")
        root = ET.fromstring(original_xml)
        _write_identification(_sheet(root, "identificacao"), identity)
        first = _sheet(root, "perimetro_1")
        parent = next((p for p in root.iter() if first in list(p)), None)
        if parent is None:
            raise ValueError("Perímetro do modelo não está vinculado à planilha.")
        index = list(parent).index(first)
        pristine = deepcopy(first)
        for pos, parcel in enumerate(validated_parcels):
            current = first if pos == 0 else deepcopy(pristine)
            # Clone antes de alterar o modelo original para preservar o layout.
            if pos > 0:
                parent.insert(index + pos, current)
            _write_perimeter(current, parcel)
        data = serialize_ods_content(root, original_xml)
        result = io.BytesIO()
        with ZipFile(result, "w") as target:
            for entry in source.infolist():
                content = data if entry.filename == "content.xml" else source.read(entry.filename)
                info = ZipInfo(entry.filename, date_time=entry.date_time)
                info.comment = entry.comment
                info.extra = entry.extra
                info.internal_attr = entry.internal_attr
                info.external_attr = entry.external_attr
                info.create_system = entry.create_system
                info.compress_type = ZIP_STORED if entry.filename == "mimetype" else ZIP_DEFLATED
                target.writestr(info, content)
    return result.getvalue()
