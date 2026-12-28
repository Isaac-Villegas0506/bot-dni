"""Interpretación de las respuestas de los bots de Telegram.

Las respuestas de los proveedores NO comparten formato: uno devuelve
secciones («Identidad», «Nacimiento», «Padres», «Ubicación», «Ubigeo») y otro
una lista plana («Documento», «Nombres», «Estado de cuenta»...). El parser
anterior descartaba líneas enteras por palabras genéricas ( «consulta»,
«información», «datos», «estado de cuenta») y exigía un separador concreto,
así que fichas válidas terminaban como «sin resultados».

Aquí se reconoce la línea como «CAMPO <separador> VALOR» aunque el campo lleve
tildes, espacios, puntos o números (p. ej. «N° Documento», «Estado de cuenta»),
y la lista de frases publicitarias solo se aplica a las líneas que NO son un
campo: nunca se tira un dato por traer la palabra «información».
"""
from __future__ import annotations

import re
import unicodedata

try:  # emoji es dependencia declarada; si falta no se rompe el parser
    import emoji as _emoji
except Exception:  # pragma: no cover
    _emoji = None

# Separadores que usan los proveedores entre campo y valor.
#   ➾ ➜ ➺ ❯ ➟ ➣ > : = - → • (y el «-» de «CAMPO - VALOR»)
_SEPARADORES = "➾➜➺❯➟➣>:=\\-→•"

_LINEA_CAMPO = re.compile(
    rf"^\s*[•·\-\*]?\s*"
    rf"(?P<clave>[^:=\n]{{2,48}}?)"
    rf"\s*[{_SEPARADORES}]{{1,3}}\s+"
    rf"(?P<valor>.+?)\s*$"
)

# Líneas que son ruido de marketing/publicidad. Solo se aplican cuando la línea
# no se reconoce como campo.
_FRASES_RUIDO = (
    "powered by", "desarrollado", "by @", "t.me/", "únete", "unete",
    "suscríbete", "suscribete", "canal oficial", "síguenos", "siguenos",
    "comprar", "adquiere", "adquiere", "necesitas más", "necesitas mas",
    "utiliza el comando /", "usa el comando /", "reniec base", "#secta",
    "#olimpo", "#sirius", "#sitex", "#c4", "#sitexdata", "c4azul",
    "generada con", "---", "===", "***",
)

# Campos que la aplicación entiende. La clave se normaliza (sin tildes,
# minúsculas, espacios → _) y se busca la coincidencia más larga.
_CLAVES = {
    "documento": "documento",
    "dni": "documento",
    "numero de documento": "documento",
    "nro documento": "documento",
    "n documento": "documento",
    "nombres": "nombres",
    "nombre": "nombres",
    "titular": "nombres",
    "apellidos": "apellidos",
    "apellido paterno": "apellido_paterno",
    "apellido materno": "apellido_materno",
    "ap paterno": "apellido_paterno",
    "ap materno": "apellido_materno",
    "sexo": "genero",
    "genero": "genero",
    "fecha de nacimiento": "fecha_nacimiento",
    "f nacimiento": "fecha_nacimiento",
    "fec nacimiento": "fecha_nacimiento",
    "nacimiento": "fecha_nacimiento",
    "edad": "edad",
    "estado civil": "estado_civil",
    "grado de instruccion": "grado_instruccion",
    "grado instruccion": "grado_instruccion",
    "instruccion": "grado_instruccion",
    "estatura": "estatura",
    "fecha de emision": "fecha_emision",
    "emision": "fecha_emision",
    "fecha de caducidad": "fecha_caducidad",
    "caducidad": "fecha_caducidad",
    "fecha de inscripcion": "fecha_inscripcion",
    "inscripcion": "fecha_inscripcion",
    "departamento": "departamento",
    "provincia": "provincia",
    "distrito": "distrito",
    "domicilio": "direccion",
    "direccion": "direccion",
    "ubicacion": "direccion",
    "ubigeo": "ubigeo",
    "ubigeo reniec": "ubigeo_reniec",
    "ubigeo inei": "ubigeo_inei",
    "ubigeo sunat": "ubigeo_sunat",
    "codigo postal": "codigo_postal",
    "nombres del padre": "padre",
    "nombre del padre": "padre",
    "padre": "padre",
    "documento del padre": "dni_padre",
    "dni del padre": "dni_padre",
    "dni padre": "dni_padre",
    "nombres de la madre": "madre",
    "nombre de la madre": "madre",
    "madre": "madre",
    "documento de la madre": "dni_madre",
    "dni de la madre": "dni_madre",
    "dni madre": "dni_madre",
    "estado de cuenta": "estado_cuenta",
    "restricciones": "restricciones",
    "multas electorales": "multas_electorales",
    "donacion de organos": "donacion_organos",
    "fecha de fallecimiento": "fecha_fallecimiento",
}

# Secciones que cambian el destino de «departamento/provincia/distrito».
_SECCIONES = (
    ("NACIMIENTO", "nacimiento"),
    ("DOMICILIO", "domicilio"),
    ("UBICACION", "domicilio"),
    ("DIRECCION", "domicilio"),
    ("PADRES", "padres"),
    ("FILIACION", "padres"),
    ("UBIGEO", "ubigeo"),
    ("IDENTIDAD", "identidad"),
    ("INFORMACION ADICIONAL", "adicional"),
)

# Claves que solo existen en un bloque y no deben sobrescribirse.
_CAMPOS_NACIMIENTO = {"departamento": "nacimiento_departamento",
                      "provincia": "nacimiento_provincia",
                      "distrito": "nacimiento_distrito"}

# «Fecha» a secas solo tiene sentido dentro de la sección de nacimiento.
_CLAVES_POR_SECCION = {
    "nacimiento": {"fecha": "fecha_nacimiento"},
    "ubigeo": {"reniec": "ubigeo_reniec", "inei": "ubigeo_inei", "sunat": "ubigeo_sunat"},
}


def _sin_tildes(texto: str) -> str:
    normal = unicodedata.normalize("NFKD", texto or "")
    return "".join(c for c in normal if not unicodedata.combining(c))


def _limpiar(texto: str) -> str:
    valor = texto or ""
    if _emoji is not None:
        try:
            valor = _emoji.replace_emoji(valor, replace="")
        except Exception:  # pragma: no cover
            pass
    # Markdown habitual de Telegram: **negrita**, `código`, __subrayado__
    valor = valor.replace("**", "").replace("`", "").replace("__", "")
    # Corchetes decorativos cortos tipo [🎂]
    valor = re.sub(r"\[.{1,3}\]", "", valor)
    # Espacios duros y ornamentos finales
    valor = valor.replace("\u00a0", " ").replace("•", " ")
    return valor


def _clave_normalizada(clave: str) -> str:
    base = _sin_tildes(clave).lower()
    base = re.sub(r"[^a-z0-9\s]", " ", base)
    return re.sub(r"\s+", " ", base).strip()


def _mapear_clave(clave: str, seccion: str | None = None) -> str | None:
    norm = _clave_normalizada(clave)
    if not norm:
        return None
    extra = (_CLAVES_POR_SECCION.get(seccion) or {}) if seccion else {}
    if norm in extra:
        return extra[norm]
    if norm in _CLAVES:
        return _CLAVES[norm]
    for candidata in sorted(extra, key=len, reverse=True):
        if candidata in norm:
            return extra[candidata]
    # Coincidencia por contención, de la clave más larga a la más corta, para
    # que «nombres del padre» gane a «nombres» y «estado de cuenta» a «estado».
    for candidata in sorted(_CLAVES, key=len, reverse=True):
        if candidata in norm:
            return _CLAVES[candidata]
    return None


def _seccion_de(linea: str) -> str | None:
    """Detecta un encabezado de sección («Nacimiento», «Padres»...)."""
    texto = _sin_tildes(linea).upper().strip(" :-•*")
    if not texto or len(texto) > 40:
        return None
    for marcador, seccion in _SECCIONES:
        if texto.startswith(marcador):
            return seccion
    return None


def parse_bot_response(text: str) -> dict:
    """Extrae los campos reconocibles de una respuesta de bot.

    Devuelve un dict con las claves normalizadas y `raw_text`. Un dict vacío
    significa «no se reconoció ningún campo», nunca «no hay resultados»: esa
    decisión la toma el guardián (`is_sin_resultados`).
    """
    data: dict[str, str] = {}
    limpio = _limpiar(text or "")
    seccion: str | None = None

    for linea in limpio.split("\n"):
        linea = linea.strip().strip("|").strip()
        if not linea:
            continue

        # 1) ¿Encabezado de sección? («Nacimiento», «Padres»...)
        cabecera = _seccion_de(linea)
        coincidencia = _LINEA_CAMPO.match(linea)
        if cabecera and not (coincidencia and coincidencia.group("valor").strip()):
            seccion = cabecera
            continue

        # 2) ¿CAMPO <sep> VALOR?
        if coincidencia:
            clave_original = coincidencia.group("clave")
            valor = coincidencia.group("valor")
            destino = _mapear_clave(clave_original, seccion)
            if destino:
                valor = valor.strip().replace("|", "").strip()
                # Un valor de relleno no aporta: «—», «N/A», «NO REGISTRADO»
                if not valor or valor in ("-", "—", "–") or valor.upper() in (
                    "N/A", "NA", "NONE", "NO REGISTRADO", "NO ESPECIFICADO",
                ):
                    continue
                # «72928277 - 0» → «72928277» (documento y dígito verificador)
                m_doc = re.match(r"^(\d{6,12})\s*-\s*\d$", valor)
                if m_doc:
                    valor = m_doc.group(1)
                if seccion == "nacimiento" and destino in _CAMPOS_NACIMIENTO:
                    destino = _CAMPOS_NACIMIENTO[destino]
                # La primera aparición gana: no se sobrescribe un dato ya fijado.
                if destino not in data:
                    data[destino] = valor
                continue

        # 3) Línea sin separador (o sin campo conocido): ruido de marketing.
        baja = linea.lower()
        if any(frase in baja for frase in _FRASES_RUIDO):
            continue

    if "apellidos" not in data:
        partes = [data.get("apellido_paterno"), data.get("apellido_materno")]
        if any(partes):
            data["apellidos"] = " ".join(p for p in partes if p).strip()

    if "edad" in data:
        data["edad"] = re.sub(r"(?i)\b(años?|anos?)\b", "", data["edad"]).strip()

    data["raw_text"] = text or ""
    return data


def campos_reconocidos(text: str) -> int:
    """Cuántos campos de identidad se reconocieron (para validar la ficha)."""
    parsed = parse_bot_response(text or "")
    return sum(1 for k in parsed if k != "raw_text")
