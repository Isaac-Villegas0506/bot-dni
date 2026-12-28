"""
config/bots.py
──────────────
Lista centralizada de bots de Telegram utilizados por el sistema.

ANTES (disperso en bot_client.py):
    bots = ['@OlimpoDataBot', '@SeleneSearch_Bot', ...]  # repetido 20+ veces

DESPUÉS (un solo lugar):
    from config.bots import FREE_BOTS, PREMIUM_BOTS

COMPATIBILIDAD: bot_client.py sigue funcionando sin cambios.
Este módulo es puramente aditivo. La migración se hace de forma
incremental cuando se refactorizan los métodos individuales.
"""

# ── Bots gratuitos ────────────────────────────────────────────────────────────
# Verificados el 2026-11-26 con AMBAS cuentas (ver diagnosticar_bots.py):
#
#   OK      @SeleneSearch_Bot   C1+C2   menú de consultas
#   OK      @DEALERDATABOT      C1+C2   menú de consultas
#   OK      @HexDataBOT         C1+C2   menú de consultas
#   OK      @ImperialData_bot   C1+C2   menú de consultas
#   OK      @olimpodataxbot     C1+C2   reemplazo de @OlimpoDataBot
#   OK      @InsightDataBot     C1+C2   responde /dnix (RENIEC BASE - GRATIS)
#   OK      @SectaData_Bot      C1+C2   responde /dnix (RENIEC BASE - GRATIS)
#   OK      @OKANEE_D0X_BOT     C1+C2   responde /dnix (RENIEC BASE - GRATIS)
#
#   MUERTO  @OlimpoDataBot      C1+C2   "ha dejado de prestar servicios",
#                                        migró a @olimpodataxbot
#   TIENDA  @Infordata1_bot     C1+C2   ahora es mitienda_luffyventas
#                                        (tienda de ropa, no hace consultas)
#
# DNI gratis usa @InferNal_Node_bot con /dnix como principal y @SINGDATA_BOT
# con /dni como respaldo. El orden real del pool DNI NO lo decide esta lista:
# lo marca `bot_commands` (prioridad 10 y 20, editable desde el panel). Aquí se
# mantiene a SINGDATA primero porque otros módulos gratuitos usan FREE_BOTS[0]
# como destino (récord vehicular / telefonía) y no deben cambiar de bot.
#
# Los bots dados de alta desde el panel se añaden desde la tabla `bots`; esta
# lista es el respaldo cuando la tabla está vacía o la BD no responde.
FREE_BOTS: list[str] = [
    "@SINGDATA_BOT",
    "@InferNal_Node_bot",
]

# Orden de respaldo para DNI gratis cuando el pool no tiene comandos cargados
# (p. ej. arranque degradado sin BD): principal InferNal, respaldo SINGDATA.
DNI_FREE_BOTS: list[str] = [
    "@InferNal_Node_bot",
    "@SINGDATA_BOT",
]

# ── Bot PREMIUM (todas las consultas de pago) ────────────────────────────────
# @Bitxdatabot sustituye a @Infordata1_bot para TODA la operación premium:
# RENIEC full, C4, DNI virtuales, familiares, telefonía, denuncias, facial
# y el reporte Seeker. La configuración de comandos está en
# telegram/bitx_client.py (BOT_COMMANDS_BITX).
PREMIUM_BOT: str = "@InfOrDAtaa1_BoT"

# ── Bot de búsqueda por nombre ────────────────────────────────────────────────
NAME_SEARCH_BOT: str = "@SINGDATA_BOT"

# ── Bot de Fiscalía ───────────────────────────────────────────────────────────
# Fiscalía sigue usando el pool gratuito mientras no haya comando en BitxData.
FISCALIA_BOT: str = "@SINGDATA_BOT"

# ── Comandos por tipo de consulta ─────────────────────────────────────────────
# Mapeo de tipo de consulta → comando genérico que se envía al bot.
# OJO: el DNI gratuito ya NO usa esta entrada. Su comando sale de la tabla
# `bot_commands` (por bot, editable en el panel): InferNal /dnix {dni},
# SINGDATA /dni {dni}. Esta clave se conserva por compatibilidad con el resto
# de consultas gratuitas.
BOT_COMMANDS: dict[str, str] = {
    "dni":                "/dni",
    "operadora":          "/op",
    "telx":               "/telp",    # teléfonos por DNI (v1)
    "cel":                "/cel",     # titular por celular
    "record":             "/record",  # récord vehicular
    "c4_azul":            "/c4az",
    "c4_inscripcion":     "/c4in",
    "dni_electronico":    "/dnie",
    "dni_azul":           "/dniaz",
    "dni_amarillo":       "/dniam",
    "familiares_pdf":     "/fampdf",
    "familiares_texto":   "/famtxt",
    "antpen":             "/antpen",
    "antjud":             "/antjud",
    "antpol":             "/antpol",
    "arbol_visual":       "/arbol",
}

# ── Tiempos de espera por tipo de consulta (segundos) ─────────────────────────
# Espera inicial antes de comenzar el polling
INITIAL_WAIT: dict[str, int] = {
    "default":          2,
    "fiscalia":         8,
    "telx":             5,
    "operadora":        3,
    "familiares_pdf":   5,
    "facial":           5,
}

# Espera entre cada intento de polling
POLL_INTERVAL: int = 2  # segundos

# Número máximo de intentos de polling antes de asumir timeout
MAX_POLL_ATTEMPTS: dict[str, int] = {
    "default":    10,
    "fiscalia":   12,
    "telx":       12,
    "record":     10,
}
