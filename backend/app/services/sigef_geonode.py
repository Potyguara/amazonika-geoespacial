"""Consulta ao vivo do SIGEF Brasil (GeoNode do INCRA) para a análise de sobreposição.

Portado da produção (sync_sigef_geonode_bbox), com duas mudanças: a área é
dividida em blocos de até 0,10° e as feições ficam só em memória (não grava
versões a cada consulta). Só os atributos usados na análise são mantidos;
campos de profissional (rt) e de cartório são descartados.
"""
from __future__ import annotations

import json
import math
import ssl
from typing import Callable
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, HTTPSHandler, Request, build_opener

ENDPOINT = "https://geonodeincra.serpro.gov.br/geoserver/geonode/sigef_geo/ows"
UF_CODES = {
    "ro": 11, "ac": 12, "am": 13, "rr": 14, "pa": 15, "ap": 16, "to": 17,
    "ma": 21, "pi": 22, "ce": 23, "rn": 24, "pb": 25, "pe": 26, "al": 27,
    "se": 28, "ba": 29, "mg": 31, "es": 32, "rj": 33, "sp": 35, "pr": 41,
    "sc": 42, "rs": 43, "ms": 50, "mt": 51, "go": 52, "df": 53,
}
TILE_DEG = 0.10
MAX_TILES = 25
LIMIT = 200
MAX_BYTES = 8 * 1024 * 1024
TIMEOUT_S = 25
KEEP = ("status", "parcela_codigo", "codigo_imovel", "natureza", "nome_area",
        "situacao_informada", "area_hectares", "data_aprovacao", "uf_id", "municipio_id")


def tiles(bounds: tuple[float, float, float, float]) -> list[tuple[float, float, float, float]]:
    west, south, east, north = bounds
    nx = max(1, math.ceil((east - west) / TILE_DEG - 1e-9))
    ny = max(1, math.ceil((north - south) / TILE_DEG - 1e-9))
    if nx * ny > MAX_TILES:
        raise ValueError("Área grande demais para consultar o SIGEF Brasil ao vivo; divida a peça.")
    dx, dy = (east - west) / nx, (north - south) / ny
    return [(west + i * dx, south + j * dy, west + (i + 1) * dx, south + (j + 1) * dy)
            for i in range(nx) for j in range(ny)]


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError("Redirecionamento WFS não permitido.")


def _http_get(url: str) -> bytes:
    opener = build_opener(_NoRedirect(), HTTPSHandler(context=ssl.create_default_context()))
    request = Request(url, headers={"User-Agent": "Amazonika-Geoespacial/1.0", "Accept": "application/json"})
    with opener.open(request, timeout=TIMEOUT_S) as response:
        return response.read(MAX_BYTES + 1)


def fetch_tile(uf: str, bbox: tuple[float, float, float, float],
               http_get: Callable[[str], bytes] = _http_get) -> list[dict]:
    west, south, east, north = bbox
    params = {
        "SERVICE": "WFS", "VERSION": "1.1.0", "REQUEST": "GetFeature",
        "TYPENAME": "geonode:sigef_geo", "OUTPUTFORMAT": "application/json",
        "SRSNAME": "EPSG:4326", "MAXFEATURES": str(LIMIT),
        "CQL_FILTER": f"BBOX(geometry,{west},{south},{east},{north},'EPSG:4326') AND uf_id={UF_CODES[uf]}",
    }
    raw = http_get(ENDPOINT + "?" + urlencode(params))
    if len(raw) > MAX_BYTES:
        raise ValueError("Resposta do SIGEF Brasil excedeu 8 MB.")
    try:
        payload = json.loads(raw)
    except (ValueError, UnicodeDecodeError) as exc:
        raise ValueError("SIGEF Brasil não retornou JSON válido.") from exc
    if not isinstance(payload, dict) or payload.get("type") != "FeatureCollection" \
            or not isinstance(payload.get("features"), list):
        raise ValueError("Resposta do SIGEF Brasil não é uma FeatureCollection.")
    features = payload["features"]
    try:
        announced = int(payload.get("totalFeatures", payload.get("numberMatched")))
    except (TypeError, ValueError):
        announced = None
    if len(features) >= LIMIT or (announced is not None and announced > len(features)):
        raise ValueError("Consulta ao SIGEF Brasil possivelmente truncada; reduza a área.")
    output = []
    for feature in features:
        if not isinstance(feature, dict) or not isinstance(feature.get("geometry"), dict) \
                or not isinstance(feature.get("properties"), dict) or not str(feature.get("id") or "").strip():
            raise ValueError("Feição do SIGEF Brasil malformada.")
        props = feature["properties"]
        output.append({"id": str(feature["id"]).strip(), "geometry": feature["geometry"],
                       "properties": {k: props.get(k) for k in KEEP if props.get(k) is not None}})
    return output


def fetch_bbox(uf: str, bounds: tuple[float, float, float, float],
               http_get: Callable[[str], bytes] = _http_get) -> list[dict]:
    """Todas as parcelas do SIGEF Brasil que tocam o retângulo; erro se incompleto."""
    uf = str(uf or "").lower().strip()
    if uf not in UF_CODES:
        raise ValueError("Informe a UF para consultar o SIGEF Brasil.")
    west, south, east, north = bounds
    if not (-75 <= west < east <= -30 and -35 <= south < north <= 7):
        raise ValueError("Área fora do Brasil para o SIGEF Brasil.")
    merged: dict[str, dict] = {}
    for tile in tiles(bounds):
        for feature in fetch_tile(uf, tile, http_get):
            merged.setdefault(feature["id"], feature)
    return list(merged.values())
