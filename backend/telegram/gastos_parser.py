"""
gastos_parser.py — Estructura los reportes de gastos de BitxData.

/consu manda un PDF de SUNAT (datos del contribuyente, indicadores, top de
emisores y detalle de comprobantes) y /trabajos un .txt con todo el historial
laboral. El bot no envía JSON: aquí se convierte el texto en datos que la web
puede pintar y con los que se genera el PDF propio.
"""

import re
from datetime import datetime

_ESPACIOS = re.compile(r"[ \t]+")

# Etiquetas del PDF de consumos → clave interna. Se usan solo dentro del
# bloque "INFORMACIÓN DEL CONTRIBUYENTE" para no confundirlas con la cabecera
# de la tabla de comprobantes ("RUC Emisor Razón Social...").
_CAMPOS_TITULAR = (
    ("RAZÓN SOCIAL", "razon_social"),
    ("NOMBRE COMPLETO", "nombre"),
    ("RUC", "ruc"),
    ("DNI", "dni"),
    ("DIRECCIÓN", "direccion"),
    ("DEPARTAMENTO", "departamento"),
    ("PROVINCIA", "provincia"),
    ("DISTRITO", "distrito"),
)

# El PDF recorta la columna "Tipo de Gasto" a ~18 caracteres. Se expanden las
# categorías que aparecen en los reportes reales; el resto se deja tal cual.
_CATEGORIAS = {
    "FARMACIAS": "Farmacias",
    "TELECOMUNICACIO": "Telecomunicaciones",
    "SUPERMERCADO": "Supermercado",
    "TIENDAS POR DEP": "Tiendas por departamento",
    "ENTRETENIMIENTO": "Entretenimiento",
    "HOTEL O RESTAUR": "Hotel o restaurante",
    "RESTAURANTE": "Restaurante",
    "SERVICIOS PROFES": "Servicios profesionales",
    "TRANSPORTE": "Transporte",
    "COMBUSTIBLE": "Combustible",
    "EDUCACION": "Educación",
    "SALUD": "Salud",
    "SEGUROS": "Seguros",
    "VESTIMENTA": "Vestimenta",
    "HOGAR": "Hogar",
    "OTROS": "Otros",
}

_RE_EMISOR = re.compile(
    r"^(?P<ruc>N/A|\d{11})\s+(?P<nombre>.+?)\s+(?P<comprobantes>\d+)\s+"
    r"S/\s*(?P<monto>[\d.,]+)\s+(?P<pct>[\d.]+)%$"
)
_RE_COMPROBANTE = re.compile(
    r"^(?P<fecha>\d{2}/\d{2}/\d{4})\s+(?P<razon>.+?)\s+"
    r"(?P<ruc>N/A|\d{11})\s+(?P<tipo>[A-ZÁÉÍÓÚÑ ]+?)\s+"
    r"(?P<categoria>.+?)\s+S/\s*(?P<monto>[\d.,]+)$"
)
_RE_TRABAJO = re.compile(r"^\[(?P<numero>\d+)\]\s*-\s*(?P<empresa>.*)$")
_RE_CAMPO_TRABAJO = re.compile(r"^(?P<clave>[A-ZÁÉÍÓÚÑ ]+):\s*(?P<valor>.*)$")


def _num(valor: str) -> float:
    """'3,694.73' → 3694.73 (el PDF usa coma de miles y punto decimal)."""
    limpio = re.sub(r"[^\d.]", "", str(valor or ""))
    try:
        return float(limpio)
    except ValueError:
        return 0.0


def _entero(valor: str) -> int:
    limpio = re.sub(r"[^\d]", "", str(valor or ""))
    return int(limpio) if limpio else 0


def _categoria(valor: str) -> str:
    clave = _ESPACIOS.sub(" ", str(valor or "").strip()).upper()
    if clave in _CATEGORIAS:
        return _CATEGORIAS[clave]
    return clave.title() if clave else "Otros"


def _periodo(valor: str) -> tuple[int, int]:
    """'06/2013' → (2013, 6). Devuelve (0, 0) si no se puede leer."""
    match = re.match(r"^(\d{1,2})/(\d{4})$", str(valor or "").strip())
    if not match:
        return 0, 0
    return int(match.group(2)), int(match.group(1))


def parse_consumos_pdf(texto: str) -> dict:
    """
    Extrae el reporte de consumos SUNAT (/consu).

    Devuelve titular, indicadores, top de emisores y el detalle de
    comprobantes ordenado del más reciente al más antiguo (el PDF los manda
    del más nuevo al más viejo, pero se ordena igual por si cambia).
    """
    lineas = [l.strip() for l in str(texto or "").replace("\xa0", " ").splitlines()]
    lineas = [l for l in lineas if l]

    def indice(etiqueta: str, desde: int = 0) -> int:
        for i in range(desde, len(lineas)):
            if lineas[i].startswith(etiqueta):
                return i
        return -1

    def valor_despues(etiqueta: str) -> str:
        i = indice(etiqueta)
        return lineas[i + 1] if 0 <= i < len(lineas) - 1 else ""

    titular: dict = {}
    ini_titular = indice("INFORMACIÓN DEL CONTRIBUYENTE")
    fin_titular = indice("INDICADORES TÉCNICOS")
    if ini_titular >= 0 and fin_titular > ini_titular:
        for linea in lineas[ini_titular + 1:fin_titular]:
            for etiqueta, clave in _CAMPOS_TITULAR:
                if linea.startswith(etiqueta + " "):
                    valor = linea[len(etiqueta):].strip()
                    if valor and clave not in titular:
                        titular[clave] = valor
                    break

    anios_actividad: list[str] = []
    i_anios = indice("AÑOS CON ACTIVIDAD")
    if 0 <= i_anios < len(lineas) - 2:
        anios_actividad = [a.strip() for a in lineas[i_anios + 2].split(",") if a.strip().isdigit()]

    resumen = {
        "total_consumos": _num(valor_despues("TOTAL CONSUMOS")),
        "promedio": _num(valor_despues("PROMEDIO POR COMPROBANTE")),
        "monto_maximo": _num(valor_despues("MONTO MÁXIMO")),
        "monto_minimo": _num(valor_despues("MONTO MÍNIMO")),
        "mediana": _num(valor_despues("MEDIANA")),
        "anios_actividad": _entero(valor_despues("AÑOS CON ACTIVIDAD")),
        "meses_activos": _entero(valor_despues("MESES ACTIVOS")),
        "concentracion_top3": valor_despues("CONCENTRACIÓN TOP-3"),
        "anios": anios_actividad,
    }

    emisores = []
    ini_emisores = indice("TOP 10 EMISORES")
    fin_emisores = indice("DETALLE DE COMPROBANTES")
    if ini_emisores >= 0:
        tope = fin_emisores if fin_emisores > ini_emisores else len(lineas)
        for linea in lineas[ini_emisores + 1:tope]:
            match = _RE_EMISOR.match(linea)
            if not match:
                continue
            emisores.append({
                "ruc": match.group("ruc"),
                "nombre": match.group("nombre").strip(),
                "comprobantes": int(match.group("comprobantes")),
                "monto": _num(match.group("monto")),
                "porcentaje": float(match.group("pct")),
            })

    comprobantes = []
    ini_detalle = indice("DETALLE DE COMPROBANTES")
    if ini_detalle >= 0:
        for linea in lineas[ini_detalle + 1:]:
            if linea.startswith("Generado:"):
                continue
            match = _RE_COMPROBANTE.match(linea)
            if not match:
                continue
            fecha = match.group("fecha")
            try:
                orden = datetime.strptime(fecha, "%d/%m/%Y")
            except ValueError:
                orden = datetime.min
            comprobantes.append({
                "fecha": fecha,
                "anio": fecha[-4:],
                "razon_social": match.group("razon").strip(),
                "ruc": match.group("ruc"),
                "tipo_doc": match.group("tipo").strip().title(),
                "categoria": _categoria(match.group("categoria")),
                "monto": _num(match.group("monto")),
                "_orden": orden,
            })

    comprobantes.sort(key=lambda c: c["_orden"], reverse=True)
    for item in comprobantes:
        item.pop("_orden", None)

    resumen["comprobantes"] = len(comprobantes)
    resumen["suma_detalle"] = round(sum(c["monto"] for c in comprobantes), 2)

    return {
        "titular": titular,
        "resumen": resumen,
        "emisores": emisores,
        "comprobantes": comprobantes,
    }


def parse_historial_txt(texto: str) -> dict:
    """
    Extrae el historial laboral del .txt de /trabajos.

    El bot lista los registros del más antiguo al más reciente; se devuelven
    del más reciente al más antiguo para que la web y el PDF empiecen por el
    trabajo actual.
    """
    lineas = [l.rstrip() for l in str(texto or "").splitlines()]
    titular: dict = {}
    resumen: dict = {}
    trabajos: list[dict] = []
    actual: dict | None = None

    for linea in lineas:
        limpia = linea.strip()
        if not limpia:
            continue
        if limpia.startswith("DNI:"):
            titular["dni"] = limpia.split(":", 1)[1].strip()
            continue
        if limpia.startswith("NOMBRE:"):
            titular["nombre"] = limpia.split(":", 1)[1].strip()
            continue
        if limpia.startswith("TOTAL MESES APORTADOS:"):
            resumen["total_meses"] = _entero(limpia.split(":", 1)[1])
            continue
        if limpia.startswith("TOTAL TRABAJOS REGISTRADOS:"):
            resumen["total_trabajos"] = _entero(limpia.split(":", 1)[1])
            continue

        match = _RE_TRABAJO.match(limpia)
        if match:
            actual = {
                "numero": int(match.group("numero")),
                "empresa": match.group("empresa").strip(),
            }
            trabajos.append(actual)
            continue

        if actual is None:
            continue
        campos = _RE_CAMPO_TRABAJO.match(limpia)
        if not campos:
            continue
        clave = campos.group("clave").strip().upper()
        valor = campos.group("valor").strip()
        if clave == "RUC":
            actual["ruc"] = valor
        elif clave == "ESTADO":
            actual["estado"] = valor
        elif clave == "FECHA":
            actual["periodo"] = valor
            anio, mes = _periodo(valor)
            actual["anio"] = anio
            actual["mes"] = mes
        elif clave == "PLAN":
            actual["plan"] = valor
        elif clave == "FUENTE":
            actual["fuente"] = valor
        elif clave == "COD SEGURO":
            actual["cod_seguro"] = valor

    trabajos.sort(key=lambda t: (t.get("anio", 0), t.get("mes", 0)), reverse=True)
    for item in trabajos:
        item.pop("anio", None)
        item.pop("mes", None)

    empresas = {t.get("ruc") for t in trabajos if t.get("ruc")}
    activos = [t for t in trabajos if str(t.get("estado", "")).upper().startswith("ACTIVO")]
    periodos = [t["periodo"] for t in trabajos if t.get("periodo")]
    resumen.update({
        "empresas": len(empresas),
        "activos": len(activos),
        "total_trabajos": resumen.get("total_trabajos") or len(trabajos),
        "desde": periodos[-1] if periodos else "",
        "hasta": periodos[0] if periodos else "",
    })

    return {
        "titular": titular,
        "resumen": resumen,
        "trabajos": trabajos,
    }
