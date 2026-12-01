"""Pré-validação conservadora de processamento GNSS Topcon Tools.

Lê relatório nativo HTML/HTM, PDF textual ou tabela XLSX da Amazonika.
NÃO converte pontos de controle em vértices de limite e NÃO atribui
altura elipsoidal, código SIGEF ou confrontação sem validação técnica.
"""
from __future__ import annotations

import io
import math
import re
import unicodedata
from html.parser import HTMLParser
import codecs

from pyproj import Transformer
from pypdf import PdfReader

MAX_BYTES = 12 * 1024 * 1024
LIMIT_POINTS = 5000


class TopconHTMLParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.in_cell = False

    def handle_starttag(self, tag, attrs):
        if tag.lower() in ("tr", "p", "div", "h1", "h2", "h3", "br"):
            self.parts.append("\n")
        if tag.lower() in ("td", "th"):
            self.parts.append("\t")
            self.in_cell = True

    def handle_endtag(self, tag):
        if tag.lower() in ("td", "th"):
            self.parts.append("\t")
            self.in_cell = False
        if tag.lower() in ("tr", "p", "div", "h1", "h2", "h3"):
            self.parts.append("\n")

    def handle_data(self, data):
        self.parts.append(data)

    def text(self):
        return "".join(self.parts)


def _norm(value: str) -> str:
    result = unicodedata.normalize("NFKD", value)
    return "".join(c for c in result if not unicodedata.combining(c)).casefold().strip()


def _number(value: str) -> float:
    raw = str(value).replace("\u00a0", "").replace(" ", "").strip()
    if "," in raw:
        raw = raw.replace(".", "").replace(",", ".")
    result = float(raw)
    if not math.isfinite(result):
        raise ValueError("Valor não finito.")
    return result


def _rows_from_xlsx(raw: bytes) -> str:
    from openpyxl import load_workbook
    workbook = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
    lines = []
    try:
        for sheet in workbook:
            lines.append(f"\n{sheet.title}\n")
            for row in sheet.iter_rows(max_row=min(sheet.max_row or 0, 10000),
                                       max_col=min(sheet.max_column or 0, 35),
                                       values_only=True):
                values = [str(cell).strip() if cell is not None else ""
                          for cell in row]
                if any(values):
                    lines.append("\t".join(values))
    finally:
        workbook.close()
    return "\n".join(lines)


def _decode_html(raw: bytes) -> str:
    if raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return raw.decode("utf-16")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace")


class NativeTableParser(HTMLParser):
    """Preserve blank cells and HTML row boundaries, independent of formatting."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tables = []
        self.table = None
        self.row = None
        self.parts = None
        self.tag = None

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self.table = {"caption": "", "rows": []}
        elif self.table is not None and tag == "tr":
            self.row = []
        elif self.table is not None and tag in ("td", "th", "caption"):
            self.parts = []
            self.tag = tag

    def handle_data(self, data):
        if self.parts is not None:
            self.parts.append(data)

    def handle_endtag(self, tag):
        if self.table is None:
            return
        if tag == self.tag and self.parts is not None:
            value = " ".join("".join(self.parts).split())
            if tag == "caption":
                self.table["caption"] = value
            elif self.row is not None:
                self.row.append(value)
            self.parts = None
            self.tag = None
        elif tag == "tr" and self.row is not None:
            self.table["rows"].append(self.row)
            self.row = None
        elif tag == "table":
            self.tables.append(self.table)
            self.table = None


def _native_html_tables(raw: bytes) -> dict | None:
    parser = NativeTableParser()
    parser.feed(_decode_html(raw))
    table = next((t for t in parser.tables if _norm(t["caption"]) == "point summary"), None)
    if table is None:
        return None
    rows = table["rows"]
    if not rows:
        raise ValueError("Point Summary sem linhas.")
    headers = [re.sub(r"\s*\(m\)$", "", _norm(c)) for c in rows[0]]
    def index(*aliases):
        for alias in aliases:
            if alias in headers:
                return headers.index(alias)
        return None
    columns = {key: index(*aliases) for key, aliases in {
        "name": ("nome", "name"), "northing": ("malha norte", "grid northing"),
        "easting": ("malha este", "grid easting"), "elevation": ("elevacao", "elevation"),
        "latitude": ("latitude", "latitude wgs84"), "longitude": ("longitude", "longitude wgs84"),
        "ellip_reported": ("alt elip", "alt elip wgs84", "ell height", "ellipsoidal height"),
        "control": ("controle", "control"),
        "n": ("desv padrao n", "desvio padrao n", "std dev n"),
        "e": ("desv padrao e", "desvio padrao e", "std dev e"),
        "hz": ("desv padrao hz", "desvio padrao hz", "std dev hz"),
        "u": ("desv padrao u", "desvio padrao u", "std dev u"),
    }.items()}
    if any(columns[k] is None for k in ("name","northing","easting","elevation","latitude","longitude","ellip_reported")):
        return None  # Preserve legacy report support.
    points = {}
    for row in rows[1:]:
        def get(key):
            i = columns[key]
            return row[i] if i is not None and i < len(row) else ""
        if not any(row):
            continue
        name = _native_point_id(get("name"))
        if not _point_name(name) or name in points:
            raise ValueError("Identificador de ponto inválido ou duplicado: " + name)
        try:
            point = {k:_number(get(k)) for k in ("northing","easting","elevation","ellip_reported")}
            point.update(latitude=_geo_coord(get("latitude"),True), longitude=_geo_coord(get("longitude"),False))
        except ValueError as exc:
            raise ValueError(f"{name}: coordenadas ou altura inválidas no Point Summary.") from exc
        point["sigma_point"] = {}
        for key in ("n","e","hz","u"):
            if get(key):
                val = _number(get(key))
                if val < 0:
                    raise ValueError(f"{name}: desvio padrão negativo.")
                point["sigma_point"][key] = val
        point["original_name"] = get("name").strip()
        point["control"] = _norm(get("control"))
        point["project_geographic"] = headers[columns["latitude"]] == "latitude" and headers[columns["longitude"]] == "longitude"
        points[name] = point
        if len(points) > LIMIT_POINTS:
            raise ValueError("Relatório excede 5.000 pontos.")
    if not points:
        raise ValueError("Point Summary sem pontos válidos.")
    # Parse observations directly, retaining Cartesian sigmas as vector evidence only.
    observations, occupations = [], []
    for t in parser.tables:
        title = _norm(t["caption"])
        for row in t["rows"][1:]:
            if title == "observacoes gps" and len(row) >= 10:
                try:
                    nums = [_number(v) for v in row[1:9]]
                except ValueError:
                    continue
                observations.append(dict(zip(("dn_m","de_m","dz_m","horizontal_rms_m","vertical_rms_m","sigma_x_m","sigma_y_m","sigma_z_m"), nums), baseline=row[0], solution_type=row[9]))
            elif title == "ocupacoes gps" and len(row) >= 6:
                name = _native_point_id(row[0])
                occupations.append(dict(point=name, original_name=row[0], started_at_reported=row[1], ended_at_reported=row[2], duration=row[3], method="", interval_ms=row[5], antenna=row[4]))
    return {"points":points,"observations":observations[:LIMIT_POINTS],"occupations":occupations[:LIMIT_POINTS]}


VECTOR_SIGMA_FLOOR_M = 0.001


def _vector_sigmas(observations: list[dict], names) -> dict[str, tuple[float, float, list[str]]]:
    """σ horizontal e vertical de cada ponto a partir dos vetores que chegam nele.

    Sem ajustamento em rede, o Point Summary do TOPCON deixa o desvio padrão em
    branco; a precisão do ponto irradiado é a do vetor (Horz RMS / Vert RMS).
    No relatório do Elmer, o ponto que tem os dois valores confirma: σHz = Horz
    RMS e σu = Vert RMS do vetor. Com mais de um vetor, vale o pior.
    """
    known = sorted(names, key=len, reverse=True)
    result: dict[str, tuple[float, float, list[str]]] = {}
    for obs in observations:
        baseline = str(obs.get("baseline") or "")
        target = None
        if "\u2212" in baseline:
            target = _native_point_id(baseline.split("\u2212", 1)[1])
        else:
            canon = _native_point_id(baseline)
            target = next((n for n in known if canon.endswith("-" + n) and len(canon) > len(n) + 1), None)
        if target not in names:
            continue
        try:
            hz, u = float(obs["horizontal_rms_m"]), float(obs["vertical_rms_m"])
        except (KeyError, TypeError, ValueError):
            continue
        if hz < 0 or u < 0:
            continue
        old = result.get(target)
        result[target] = ((max(hz, old[0]), max(u, old[1]), old[2] + [baseline]) if old
                          else (hz, u, [baseline]))
    return result


def _text(raw: bytes, extension: str) -> str:
    if extension in (".html", ".htm"):
        parser = TopconHTMLParser()
        parser.feed(_decode_html(raw))
        return parser.text()
    if extension == ".pdf":
        try:
            reader = PdfReader(io.BytesIO(raw), strict=False)
            if len(reader.pages) > 25:
                raise ValueError("Relatório PDF acima de 25 páginas.")
            return "\n".join(page.extract_text(extraction_mode="layout") or ""
                             for page in reader.pages)
        except ValueError:
            raise
        except Exception as exc:
            raise ValueError("PDF inválido ou sem texto estruturado.") from exc
    if extension == ".xlsx":
        try:
            return _rows_from_xlsx(raw)
        except Exception as exc:
            raise ValueError("Arquivo XLSX inválido.") from exc
    raise ValueError("Formatos aceitos: HTML, HTM, XLSX e PDF textual.")


# Seções por título permitem evitar confundir linhas do quadro de
# coordenadas com vetores, precisão, fator de escala ou controle.
SECTION_KEYS = [
    ("utm", ("coordenadas utm",)),
    ("geo", ("coordenadas geograficas", "coordenadas geodesicas")),
    ("sigma", ("desvio padrao",)),
    ("scale", ("fator de escala",)),
    ("vectors", ("precisao",)),
    ("solution", ("distancia, solucao, orbita e pdop", "distancia solucao orbita e pdop")),
    ("sessions", ("duracao e intervalo",)),
    ("controls", ("pontos de controle",)),
]


def _section(line: str):
    normalized = _norm(line)
    normalized = re.sub(r"\s+", " ", normalized)
    if len(normalized) > 95:
        return None
    for key, names in SECTION_KEYS:
        if normalized in names:
            return key
    return None


def _cells(line: str) -> list[str]:
    # Tabulação é prioritária. HTML do Topcon também usa células separadas
    # por múltiplos espaços.
    cells = [p.strip() for p in re.split(r"\t+| {2,}", line.strip())]
    return [x for x in cells if x]


def _native_point_cells(line: str) -> list[str]:
    """Lê o quadro Point Summary, mesmo com colunas PDF separadas por 1 espaço.

    Limita a correção às linhas de coordenadas; outras tabelas preservam
    a tabulação original. Não separam espaços internos de graus/minutos.
    """
    cells = _cells(line)
    if len(cells) >= 7:
        return cells
    # O PDF por vezes junta 'longitude W' e 'altura elipsoidal'
    # em uma só célula ao deixar apenas um espaço entre elas.
    if len(cells) == 6:
        last = re.fullmatch(
            r'(.+?[EWLO])\s+([-+]?\d+(?:[.,]\d+)?)',
            cells[-1], re.I,
        )
        if last:
            return cells[:-1] + [last.group(1), last.group(2)]
    return cells


def _value_after_label(text: str, label: str) -> str | None:
    regex = re.compile(r"(?im)^\s*" + re.escape(label) +
                       r"\s*:\s*([^\n\r]+)")
    found = regex.search(text)
    return found.group(1).strip() if found else None


def _canonical_point_id(value: str) -> str:
    """Uniformiza hífens tipográficos que o PDF usa nos nomes M−0223.

    Apenas identificadores; nunca altera os sinais das coordenadas.
    """
    return re.sub(r"[\u2010-\u2015\u2212\ufe58\ufe63\uff0d]", "-", value.strip())


def _native_point_id(value: str) -> str:
    """Identificador da tabela HTML nativa: nomes como "BASE 1" viram "BASE_1".

    O Topcon Tools aceita espaços no nome do ponto; o restante do fluxo usa
    identificadores sem espaço. O nome original é preservado em original_name.
    """
    return re.sub(r"\s+", "_", _canonical_point_id(value))


def _point_name(value: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z0-9_-]{1,32}", value)) and bool(
        re.search(r"[A-Za-z0-9]", value)
    )


def _point_fields(rows: list[list[str]], count: int) -> dict:
    result = {}
    for cells in rows:
        if len(cells) < count + 1 or not _point_name(cells[0]):
            continue
        try:
            nums = [_number(value) for value in cells[1:count + 1]]
        except (ValueError, TypeError):
            continue
        result[cells[0]] = nums
        if len(result) > LIMIT_POINTS:
            raise ValueError("Relatório excede 5.000 pontos.")
    return result


def _geo_coord(text: str, latitude: bool) -> float:
    match = re.fullmatch(
        r"\s*(\d{1,3})[°º]\s*(\d{1,2})['′]\s*"
        r"(\d{1,2}(?:[.,]\d+)?)[\"″]?\s*([NSEWLO])\s*",
        text, re.I
    )
    if not match:
        raise ValueError("Coordenada geográfica inválida: " + text[:50])
    degree, minute, sec = [_number(x) for x in match.groups()[:3]]
    hem = match.group(4).upper()
    if minute >= 60 or sec >= 60:
        raise ValueError("Minutos ou segundos inválidos.")
    if latitude and hem not in ("N", "S"):
        raise ValueError("Hemisfério da latitude inválido.")
    if not latitude and hem not in ("E", "W", "L", "O"):
        raise ValueError("Hemisfério da longitude inválido.")
    value = degree + minute / 60 + sec / 3600
    if value > (90 if latitude else 180):
        raise ValueError("Coordenada geográfica fora de faixa.")
    return -value if hem in ("S", "W", "O") else value


def _parse_geo_rows(rows: list[list[str]]) -> dict:
    points = {}
    for cells in rows:
        if len(cells) < 4 or not _point_name(cells[0]):
            continue
        try:
            lat = _geo_coord(cells[1], latitude=True)
            lon = _geo_coord(cells[2], latitude=False)
            elev = _number(cells[3])
        except ValueError:
            continue
        points[cells[0]] = [lat, lon, elev]
    return points


def _solution_rows(rows: list[list[str]]) -> list[dict]:
    results = []
    for cells in rows:
        if len(cells) < 7 or not re.fullmatch(r"[A-Za-z0-9_-]{1,32}[−–-][A-Za-z0-9_-]{1,32}", cells[0]):
            continue
        try:
            distance = _number(cells[1])
            pdop, hdop, vdop = (_number(cells[-3]), _number(cells[-2]),
                                _number(cells[-1]))
        except (ValueError, TypeError):
            continue
        results.append({
            "baseline": cells[0], "distance_m": distance,
            "solution_type": cells[2], "orbit": cells[3],
            "pdop": pdop, "hdop": hdop, "vdop": vdop,
        })
    return results[:LIMIT_POINTS]


def _sessions(rows: list[list[str]]) -> list[dict]:
    results = []
    for cells in rows:
        if len(cells) < 8 or not _point_name(cells[0]):
            continue
        # Data/hora são mantidas exatamente como constam no arquivo.
        # Não inferir UTC a partir do horário local do receptor.
        if not re.search(r"\d{2}/\d{2}/\d{4}", cells[2]):
            continue
        results.append({
            "point": cells[0], "original_name": cells[1],
            "started_at_reported": cells[2], "ended_at_reported": cells[3],
            "duration": cells[4], "method": cells[5],
            "interval_ms": cells[6], "antenna": cells[7],
        })
    return results[:LIMIT_POINTS]



def _native_topcon_tables(text: str) -> dict | None:
    """Quadros do relatório padrão TOPCON Tools Point Summary/Observações GPS.

    Preserva separadamente as precisões dos vetores, que NÃO são os desvios
    padrão das coordenadas ajustadas dos pontos.
    """
    titles = {
        "point summary": "points",
        "observacoes gps": "observations",
        "ocupacoes gps": "occupations",
        "ajustamento": "other",
        "adjustment": "other",
    }
    state = None
    point_rows = {}
    observations = []
    occupations = []
    seen_points = False
    point_sigma_indices: dict[str, int] = {}
    for line in text.splitlines():
        key = re.sub(r"\s+", " ", _norm(line))
        if key in titles:
            state = titles[key]
            if state == "points":
                seen_points = True
            continue
        cells = _native_point_cells(line) if state == "points" else _cells(line)
        if not cells:
            continue
        if state == "points" and any("desv padrao" in _norm(cell) for cell in cells):
            for index, cell in enumerate(cells):
                normalized = re.sub(r"\s+", " ", _norm(cell))
                for coordinate, aliases in {
                    "n": ("desv padrao n", "desvio padrao n"),
                    "e": ("desv padrao e", "desvio padrao e"),
                    "u": ("desv padrao u", "desvio padrao u"),
                }.items():
                    if normalized in aliases:
                        point_sigma_indices[coordinate] = index
            continue
        if state == "points" and len(cells) >= 7 and _point_name(_canonical_point_id(cells[0])):
            point_id = _canonical_point_id(cells[0])
            try:
                northing, easting, elevation = map(_number, cells[1:4])
                lat = _geo_coord(cells[4], True)
                lon = _geo_coord(cells[5], False)
                ellip_reported = _number(cells[6])
            except (ValueError, TypeError):
                continue
            sigma_point = {}
            for coord, index in point_sigma_indices.items():
                if index < len(cells):
                    try:
                        value = _number(cells[index])
                        if value >= 0:
                            sigma_point[coord] = value
                    except (ValueError, TypeError):
                        pass
            point_rows[point_id] = {
                "sigma_point": sigma_point,
                "northing": northing, "easting": easting,
                "elevation": elevation, "latitude": lat,
                "longitude": lon, "ellip_reported": ellip_reported,
            }
            if len(point_rows) > LIMIT_POINTS:
                raise ValueError("Relatório excede 5.000 pontos.")
        elif state == "observations" and len(cells) >= 10:
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,32}[−–-][A-Za-z0-9_-]{1,32}", cells[0]):
                continue
            try:
                nums = [_number(v) for v in cells[1:9]]
            except (ValueError, TypeError):
                continue
            observations.append({
                "baseline": cells[0],
                "dn_m": nums[0], "de_m": nums[1], "dz_m": nums[2],
                "horizontal_rms_m": nums[3], "vertical_rms_m": nums[4],
                "sigma_x_m": nums[5], "sigma_y_m": nums[6],
                "sigma_z_m": nums[7], "solution_type": cells[9],
            })
        elif state == "occupations" and len(cells) >= 6 and _point_name(cells[0]):
            if not re.match(r"\d{2}/\d{2}/\d{4}\s+\d{2}:\d{2}", cells[1]):
                continue
            occupations.append({
                "point": cells[0], "original_name": cells[0],
                "started_at_reported": cells[1], "ended_at_reported": cells[2],
                "duration": cells[3], "method": "",
                "interval_ms": cells[5], "antenna": cells[4],
            })
    if not seen_points:
        return None
    if not point_rows:
        raise ValueError(
            "O quadro Point Summary foi identificado, mas nenhuma coordenada "
            "válida foi extraída. Confira a disposição das colunas."
        )
    return {
        "points": point_rows,
        "observations": observations[:LIMIT_POINTS],
        "occupations": occupations[:LIMIT_POINTS],
    }


def parse_topcon_report(raw: bytes, filename: str) -> dict:
    if not raw or len(raw) > MAX_BYTES:
        raise ValueError("Relatório vazio ou maior que 12 MB.")
    ext = "." + filename.rsplit(".", 1)[-1].lower()
    text = _text(raw, ext)
    if len(text.strip()) < 120:
        raise ValueError("Não foi possível extrair tabelas do relatório.")
    sections = {key: [] for key, _ in SECTION_KEYS}
    current = None
    for line in text.splitlines():
        marker = _section(line)
        if marker:
            current = marker
            continue
        if current and line.strip():
            sections[current].append(_cells(line))

    native = _native_html_tables(raw) if ext in (".html", ".htm") else None
    if native is None:
        native = _native_topcon_tables(text)
    utm = _point_fields(sections["utm"], 3)
    geographic = _parse_geo_rows(sections["geo"])
    sigma = _point_fields(sections["sigma"], 4)
    scale = _point_fields(sections["scale"], 1)
    solution = _solution_rows(sections["solution"])
    sessions = _sessions(sections["sessions"])
    observations = []
    vector_estimates: dict[str, dict] = {}
    if native is not None:
        utm = {name: [p["northing"], p["easting"], p["elevation"]]
               for name, p in native["points"].items()}
        geographic = {name: [p["latitude"], p["longitude"], p["elevation"]]
                      for name, p in native["points"].items()}
        observations = native["observations"]
        sessions = native["occupations"]
        for name, row in native["points"].items():
            values = row.get("sigma_point", {})
            if all(k in values for k in ("n", "e", "u")):
                sigma[name] = [
                    values["n"], values["e"],
                    values.get("hz", math.hypot(values["n"], values["e"])), values["u"],
                ]
        controls = {name for name, row in native["points"].items()
                    if row.get("control") in ("ambos", "both", "horizontal", "vertical", "plano", "altura")}
        for name, (hz, u, baselines) in _vector_sigmas(observations, set(native["points"])).items():
            if name in sigma or name in controls:
                continue
            # Só sugestão: o RT confirma na tela. σ Latitude = σ Longitude = Horz RMS
            # (conservador, cada componente <= σHz); σh = Vert RMS. O relatório
            # arredonda ao milímetro: 0,000 vira 0,001 (o SIGEF exige σ > 0).
            hz, u = max(hz, VECTOR_SIGMA_FLOOR_M), max(u, VECTOR_SIGMA_FLOOR_M)
            vector_estimates[name] = {"sigma_lat_m": hz, "sigma_lon_m": hz, "sigma_h_m": u,
                                      "baselines": baselines,
                                      "method": "HORZ_RMS_VERT_RMS_DO_VETOR"}
    if not utm or not geographic:
        raise ValueError(
            "Não foram identificadas as tabelas de coordenadas UTM e geográficas. "
            "Exporte o relatório original do TOPCON com os dois quadros habilitados."
        )

    projection = (_value_after_label(text, "Projeção") or _value_after_label(text, "Projection") or "")
    datum = _value_after_label(text, "Datum") or ""
    zone_match = re.search(r"(?:zone[_ -]?|zona\s*)(\d{1,2})", projection, re.I)
    zone = int(zone_match.group(1)) if zone_match else None
    north = "north" in projection.casefold() or "norte" in projection.casefold()
    south = "south" in projection.casefold() or "sul" in projection.casefold()
    if not north and not south and geographic:
        north = next(iter(geographic.values()))[0] >= 0
        south = not north

    errors = []
    warnings = []
    if not re.search(r"sirgas", datum, re.I):
        errors.append("Datum não identificado como SIRGAS: confirmar referencial e época.")
    elif "2000" not in datum:
        warnings.append("TOPCON informa apenas SIRGAS: confirmar SIRGAS 2000 e época das coordenadas antes de gerar SIGEF.")
    if not zone or not 1 <= zone <= 60:
        errors.append("Zona UTM não identificada com segurança.")
    if len(utm) != len(geographic) or set(utm) != set(geographic):
        errors.append("Divergência entre os identificadores UTM e geográficos.")
    points = []
    # Sistemas SIRGAS2000/UTM em uso no Brasil (IBGE):
    # 18N..22N = EPSG 31972..31976; 18S..25S = 31978..31985.
    epsg = None
    if "sirgas" in datum.casefold() and zone:
        if north and 18 <= zone <= 22:
            epsg = 31954 + zone
        elif south and 18 <= zone <= 25:
            epsg = 31960 + zone
    transformer = Transformer.from_crs(
        f"EPSG:{epsg}", "EPSG:4674", always_xy=True,
    ) if epsg else None
    # Para o Brasil, transformar usando diretamente os códigos SIRGAS2000
    # EPSG:31960...31985; em zonas fora da cobertura, bloquear conferência
    # automática em vez de etiquetar outro datum como SIRGAS.
    if transformer is None:
        warnings.append("Conferência cruzada de coordenadas indisponível: CRS/UTM SIRGAS2000 não confirmado.")
    for name, coords in utm.items():
        easting, northing, elevation = coords[1], coords[0], coords[2]
        if not (100000 <= easting <= 900000 and 0 <= northing <= 10000000):
            errors.append(f"{name}: coordenadas UTM fora da faixa esperada.")
        geo = geographic.get(name)
        point = {
            "name": name, "northing_m": northing, "easting_m": easting,
            "elevation_reported_m": elevation,
            "latitude": geo[0] if geo else None,
            "longitude": geo[1] if geo else None,
            "sigma_n_m": sigma[name][0] if name in sigma else None,
            "sigma_e_m": sigma[name][1] if name in sigma else None,
            "sigma_hz_m": sigma[name][2] if name in sigma else None,
            "sigma_u_m": sigma[name][3] if name in sigma else None,
            "scale_combined": scale[name][0] if name in scale else None,
            "point_role": "CONTROL" if name.casefold() in ("base", "estacao base", "b1")
                          else "UNCLASSIFIED",
            "sigef_vertex_code": None, "sigef_method": None,
            "ellipsoidal_height_m": None, "vertex_order": None,
            "sigma_source": "POINT_SUMMARY" if name in sigma else None,
            "sigma_vector_estimate": vector_estimates.get(name),
        }
        if native is not None and name in native["points"]:
            # Campo explicitamente WGS84 no relatório; requer comprovação
            # de referencial/época antes de reutilizar como SIRGAS 2000.
            source = native["points"][name]
            point["ellipsoidal_height_reported_m"] = source["ellip_reported"]
            if source.get("control") in ("ambos","both","horizontal","vertical","plano","altura"):
                point["point_role"] = "CONTROL"
        if geo and transformer:
            try:
                lon2, lat2 = transformer.transform(easting, northing)
                delta = max(abs(lon2-geo[1]), abs(lat2-geo[0]))
                point["utm_geographic_delta_deg"] = round(delta, 9)
                if delta > 0.00001:
                    errors.append(f"{name}: UTM e geográfica divergem mais de ~1 m.")
            except Exception:
                warnings.append(f"{name}: transformação UTM não pôde ser conferida.")
        points.append(point)
    if native is not None:
        available_individual = sum(
            1 for p in points if p["sigma_e_m"] is not None and p["sigma_n_m"] is not None
        )
        if vector_estimates:
            warnings.append(
                f"{len(vector_estimates)} ponto(s) sem desvio padrão no Point Summary (ajustamento ausente). "
                "Há estimativa pelos vetores GNSS (σ Latitude = σ Longitude = Horz RMS; σh = Vert RMS, "
                "pior vetor de cada ponto), que só é usada se o RT confirmar. A precisão da base não está somada."
            )
        if available_individual:
            warnings.append(
                f"Precisões individuais ajustadas extraídas de Point Summary: {available_individual} ponto(s). "
                "Conferir referencial, época e qualidade do ajustamento antes de confirmar."
            )
        if not available_individual and not vector_estimates:
            warnings.append(
                "O relatório nativo apresenta RMS dos vetores, não precisões "
            "individuais das coordenadas; preencher σ Longitude/Latitude/h "
            "somente após conferência dos resultados ajustados."
        )
        if not all(p.get("project_geographic") for p in native["points"].values()):
            warnings.append(
                "Latitude, longitude e altura elipsoidal estão rotuladas WGS84 "
            "no TOPCON; confirmar SIRGAS2000 e época, sem conversão automática."
        )
    if any(p["sigma_hz_m"] is None for p in points if p["point_role"] != "CONTROL"):
        warnings.append("Precisão horizontal faltante em um ou mais pontos.")
    warnings += [
        "Elevação do TOPCON não é assumida como altura elipsoidal: conferir tipo vertical/geóide.",
        "Os pontos não representam automaticamente vértices do perímetro; "
        "classifique limites, ordem e confrontações antes de gerar ODS ou memorial.",
        "A planilha SIGEF final exige identificações e métodos de posicionamento "
        "confirmados pelo responsável técnico.",
    ]
    return {
        "source": "TOPCON_TOOLS", "filename": filename,
        "project": {
            "name": _value_after_label(text, "Nome do Projeto") or _value_after_label(text, "Project name"),
            "created": _value_after_label(text, "Hora da Criação do Projeto") or _value_after_label(text, "Creation time"),
            "datum": datum, "projection": projection, "utm_zone": zone,
            "hemisphere": "N" if north else "S",
            "geoid": _value_after_label(text, "Geóide") or _value_after_label(text, "Geoid"),
            "adjustment": _value_after_label(text, "Tipo de Ajustamento") or _value_after_label(text, "Adjustment type"),
        },
        "points": points, "point_count": len(points),
        "solution": solution, "sessions": sessions,
        "observations": observations,
        "checks": {"errors": list(dict.fromkeys(errors)),
                   "warnings": list(dict.fromkeys(warnings))},
        "ready_for_sigef": False,
    }
