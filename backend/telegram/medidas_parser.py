"""
Parser del reporte SIDPOL MEDIDAS del bot (@Bitxdatabot).

Formato de entrada (el bot lo parte en varios mensajes cuando hay muchas
medidas, indicando el rango en el encabezado):

    ⟨ #BITX DATA BOT  ⟩ ➟ MEDIDAS DE PROTECCIÓN (1-3/4)

    • MEDIDA N.-1 ➮ 620714
    • AUTORIDAD ➮ JUEZ DE FAMILIA
    • COMISARÍA ➮ URB. PACHACAMAC
    • VÍCTIMAS ➮ ESTEFANY ANDREA CHAVEZ HERMOZA (74733022)
    [ 🚨 AGRESORES ]
      ├ AGRESOR ➮ MARILYN BEATRIZ HUAYANCA QUISPE
      ├ DNI ➮ 43378503
      ├ F. NAC. ➮ 01/12/1985
      └ GÉNERO ➮ FEMENINO

Lo importante: cada medida tiene datos propios y una lista de agresores, cada
uno con su DNI, fecha de nacimiento y género. Un parser plano (clave → valor)
perdería esa relación, así que aquí se devuelve una lista de medidas, cada una
con sus agresores.
"""
from __future__ import annotations

import re
from typing import Any

# "• MEDIDA N.-1 ➮ 620714" / "MEDIDA N° 1 ➮ ..."
_RE_MEDIDA = re.compile(r"MEDIDA\s*N[.\-°º:\s]*(\d+)\s*[➮➾➟➡:]\s*(.+)", re.I)
# "• AUTORIDAD ➮ JUEZ DE FAMILIA"
_RE_CAMPO = re.compile(r"^[•·\-\s├└│|]*\s*([A-ZÁÉÍÓÚÑÜ][A-ZÁÉÍÓÚÑÜ0-9.\s_\-]*?)\s*[➮➾➟➡:]\s*(.+)$")
# Encabezado con el rango: "(1-3/4)"
_RE_RANGO = re.compile(r"\((\d+)\s*-\s*(\d+)\s*/\s*(\d+)\)")

_ETIQUETAS = {
    "MEDIDA": "numero",
    "MEDIDA N": "numero",
    "AUTORIDAD": "autoridad",
    "JUZGADO": "autoridad",
    "COMISARÍA": "comisaria",
    "COMISARIA": "comisaria",
    "VÍCTIMAS": "victimas",
    "VICTIMAS": "victimas",
    "VÍCTIMA": "victimas",
    "VICTIMA": "victimas",
    "AGRESOR": "agresor_nombre",
    "NOMBRE": "agresor_nombre",
    "DNI": "agresor_dni",
    "F. NAC.": "agresor_nacimiento",
    "F. NAC": "agresor_nacimiento",
    "FECHA NAC.": "agresor_nacimiento",
    "GÉNERO": "agresor_genero",
    "GENERO": "agresor_genero",
    "ESTADO": "estado",
    "EXPEDIENTE": "expediente",
    "FECHA": "fecha_medida",
    "TIPO": "tipo_medida",
}

_RUIDO = ("CUENTA", "USUARIO", "CRÉDITO", "CREDITO", "ID:", "TOTAL", "BITX")


def _limpiar(valor: str) -> str:
    """Quita markdown, enlaces de Telegram y espacios sobrantes."""
    v = re.sub(r"\*\*|__|`", "", valor or "")
    v = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", v)
    return v.strip()


def _normalizar(texto: str) -> str:
    """
    Quita el markdown del bot antes de parsear.

    El bot envía negrita y código: ``• **MEDIDA N.-1** ➮ `620714` ``.
    Sin limpiarlo, el patrón de campo no reconoce la etiqueta porque empieza
    por "**" y no por una letra.
    """
    lineas = []
    for linea in (texto or "").split("\n"):
        limpia = re.sub(r"\*\*|__|`", "", linea)
        lineas.append(limpia)
    return "\n".join(lineas)


def _separar_victima(valor: str) -> tuple[str, str | None]:
    """"NOMBRE COMPLETO (74733022)" → ("NOMBRE COMPLETO", "74733022")."""
    m = re.match(r"^(.*?)\s*\((\d{6,12})\)\s*$", valor)
    if m:
        return _limpiar(m.group(1)), m.group(2)
    return _limpiar(valor), None


def parse_medidas(texto: str) -> dict[str, Any]:
    """
    Convierte el texto del bot en {medidas: [...], total, rangos}.

    Cada medida:
        {numero, autoridad, comisaria, victimas: [{nombre, dni}],
         agresores: [{nombre, dni, nacimiento, genero}], estado}

    Es tolerante: si el bot cambia el orden de las líneas o agrega campos,
    los desconocidos se guardan en `extra`.
    """
    if not texto:
        return {"medidas": [], "total": 0, "rangos": []}

    texto = _normalizar(texto)

    medidas: list[dict] = []
    rangos: list[list[int]] = []
    actual: dict | None = None
    agresor: dict | None = None

    for linea in texto.split("\n"):
        limpia = linea.strip()
        if not limpia:
            continue

        # Rango del encabezado: (1-3/4)
        for m in _RE_RANGO.finditer(limpia):
            rangos.append([int(m.group(1)), int(m.group(2)), int(m.group(3))])

        # Encabezado del bot
        if "BITX" in limpia.upper() and "➟" in limpia:
            continue

        # Línea de ruido (cuenta, usuario, id)
        if any(r in limpia.upper() for r in _RUIDO):
            continue

        # Marcador de sección de agresores
        if "AGRESOR" in limpia.upper() and "[" in limpia:
            agresor = None
            continue

        # Nueva medida
        m_med = _RE_MEDIDA.search(limpia)
        if m_med:
            if actual:
                medidas.append(actual)
            actual = {
                "numero": int(m_med.group(1)),
                "numero_expediente": _limpiar(m_med.group(2)),
                "autoridad": None,
                "comisaria": None,
                "victimas": [],
                "agresores": [],
                "estado": None,
                "extra": {},
            }
            agresor = None
            continue

        m = _RE_CAMPO.match(limpia)
        if not m:
            continue

        etiqueta = m.group(1).strip().upper()
        valor = _limpiar(m.group(2))
        if not valor:
            continue

        campo = _ETIQUETAS.get(etiqueta)

        # Si no está en el mapa, intentar por prefijo (ej. "F. NAC")
        if not campo:
            for clave, destino in _ETIQUETAS.items():
                if etiqueta.startswith(clave):
                    campo = destino
                    break

        if not campo:
            if actual:
                actual["extra"][etiqueta] = valor
            continue

        # Sin medida abierta, se ignora (no debería pasar)
        if not actual:
            continue

        if campo == "agresor_nombre":
            agresor = {
                "nombre": valor,
                "dni": None,
                "nacimiento": None,
                "genero": None,
            }
            actual["agresores"].append(agresor)
            continue

        if campo.startswith("agresor_"):
            if not agresor:
                # Datos de agresor sin nombre previo: se crea igual
                agresor = {"nombre": None, "dni": None, "nacimiento": None, "genero": None}
                actual["agresores"].append(agresor)
            agresor[campo.replace("agresor_", "")] = valor
            continue

        if campo == "victimas":
            nombre, dni = _separar_victima(valor)
            actual["victimas"].append({"nombre": nombre, "dni": dni})
            continue

        if campo == "numero":
            actual["numero_expediente"] = actual["numero_expediente"] or valor
            continue

        if campo in ("autoridad", "comisaria", "estado"):
            actual[campo] = valor
            continue

        actual["extra"][etiqueta] = valor

    if actual:
        medidas.append(actual)

    # Deduplicar: el bot repite medidas al paginar (la 1-3 y la 4-4 pueden
    # solaparse). Se usa (numero, numero_expediente) como identidad.
    vistas: set[tuple] = set()
    unicas: list[dict] = []
    for med in medidas:
        clave = (med["numero"], med["numero_expediente"])
        if clave in vistas:
            # Si la repetida trae agresores que la primera no tenía, se completan
            previa = next(m for m in unicas if (m["numero"], m["numero_expediente"]) == clave)
            for ag in med["agresores"]:
                if ag not in previa["agresores"]:
                    previa["agresores"].append(ag)
            continue
        vistas.add(clave)
        unicas.append(med)

    unicas.sort(key=lambda m: m["numero"])
    total = max((r[2] for r in rangos), default=len(unicas))

    return {"medidas": unicas, "total": total, "rangos": rangos}
