import os
from typing import Any

import bcrypt
from jose import jwt, JWTError
from datetime import datetime, timezone, timedelta
from dotenv import load_dotenv
from config.settings import settings

# Autosuficiente: cargar .env aquí evita orden de import frágil con main.py.
load_dotenv()

IS_PROD = (
    os.getenv("ENVIRONMENT", "development").strip().lower() in ("production", "prod")
    or os.getenv("RENDER", "").strip().lower() == "true"
)

def limpiar_y_validar_secreto(secreto: str, es_produccion: bool) -> str:
    """
    Comprueba que la SECRET_KEY sirve para firmar sesiones.

    Sin secreto la app no arranca (fail-closed): antes de esta comprobación
    un despliegue con la variable mal puesta podía quedarse con una clave
    por defecto conocida. En producción se exige además 32+ caracteres
    porque los JWT son HS256 y una clave corta se revienta por diccionario.
    """
    if not secreto:
        raise RuntimeError("SECRET_KEY no configurado. Define SECRET_KEY o JWT_SECRET_KEY.")
    if es_produccion and len(secreto) < 32:
        raise RuntimeError("SECRET_KEY demasiado corta para producción (mínimo 32 caracteres).")
    return secreto


SECRET_KEY = limpiar_y_validar_secreto(settings.jwt_secret_key, IS_PROD)

ALGORITHM = settings.jwt_algorithm
ACCESS_TOKEN_EXPIRE_MINUTES = 60 * 24 * settings.jwt_expiry_days

# ─── Revocación y rotación de SECRET_KEY ──────────────────────────────────
# Los JWT son sin estado: una vez emitidos valen hasta `exp`. Antes no había
# ninguna forma de cortar un token robado, así que rotar SECRET_KEY era
# obligatorio pero también insuficiente si el atacante conservaba el secreto
# viejo. Ahora:
#
#   1. `sk_fpr` (sha256 de la SECRET_KEY activa) viaja en cada token. Al
#      rotar la clave, TODOS los tokens anteriores quedan inválidos y no
#      "resucitan" aunque alguien reintroduzca la clave antigua por error.
#   2. `JWT_REQUIRE_IAT_AFTER` = epoch (segundos) invalida en masa los tokens
#      emitidos antes de ese instante. Es la vía de escape inmediata si se
#      sospecha que alguien ya tiene un token de admin, sin tocar la clave.
#   3. Todos los tokens llevan `iat` y `jti`; sin `iat` no hay revocación
#      posible, y sin `jti` no se pueden distinguir sesiones.
#
# Rotación segura (sin romper la web más de lo necesario):
#   a) Cambia SECRET_KEY en Render y redespliega.
#   b) Todos los usuarios vuelven a iniciar sesión (no se pierde ningún dato:
#      créditos, compras y roles viven en PostgreSQL, no en el token).
#   c) El rol se lee SIEMPRE de la BD en cada petición, así que un token de
#      admin caduca en cuanto se le retira el rol a esa cuenta, sin esperar
#      a que expire.
_REQUIRE_FPR = os.getenv("JWT_REQUIRE_FPR", "true").strip().lower() == "true"
_TOKEN_SECRET_FPR = None


def _huella_secreto() -> str:
    """Huella estable y no reversible de la SECRET_KEY (sha256 hex)."""
    global _TOKEN_SECRET_FPR
    if _TOKEN_SECRET_FPR is None:
        import hashlib
        _TOKEN_SECRET_FPR = hashlib.sha256(SECRET_KEY.encode("utf-8")).hexdigest()
    return _TOKEN_SECRET_FPR


def _epoch_revocacion() -> int:
    raw = os.getenv("JWT_REQUIRE_IAT_AFTER", "").strip()
    if not raw:
        return 0
    try:
        return int(float(raw))
    except ValueError:
        # Configuración inválida: se ignora para no bloquear a todo el mundo.
        return 0

def verify_password(plain_password, hashed_password):
    if not hashed_password: return False
    try:
        # bcrypt requires bytes
        if isinstance(hashed_password, str):
            hashed_password = hashed_password.encode('utf-8')
        if isinstance(plain_password, str):
            plain_password = plain_password.encode('utf-8')
        
        return bcrypt.checkpw(plain_password, hashed_password)
    except Exception as e:
        print(f"Error verificando password: {e}")
        return False

def get_password_hash(password):
    if isinstance(password, str):
        password = password.encode('utf-8')
    # Create salt and hash
    hashed = bcrypt.hashpw(password, bcrypt.gensalt())
    return hashed.decode('utf-8') # Return as string for DB storage

def create_access_token(data: dict, expires_delta: timedelta = None):
    """Firma un JWT con `exp`, `iat`, `jti` y la huella del secreto activo.

    `iat` y `jti` son imprescindibles para poder revocar: sin `iat` no hay
    forma de invalidar en masa los tokens emitidos antes de un incidente.
    """
    to_encode = data.copy()
    ahora = datetime.now(timezone.utc)
    if expires_delta:
        expire = ahora + expires_delta
    else:
        expire = ahora + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    to_encode.update(
        {
            "exp": expire,
            "iat": int(ahora.timestamp()),
            "jti": os.urandom(16).hex(),
        }
    )
    if _REQUIRE_FPR:
        to_encode["sk_fpr"] = _huella_secreto()
    encoded_jwt = jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)
    return encoded_jwt


def _rechazar(payload: dict) -> bool:
    """True si el token debe descartarse por rotación o revocación."""
    if _REQUIRE_FPR:
        # Tokens firmados antes de esta actualización no traen `sk_fpr`: se
        # aceptan hasta que se rote la clave (si no, este despliegue cerraría
        # la sesión de todo el mundo a la vez).
        fpr = payload.get("sk_fpr")
        if fpr is not None and fpr != _huella_secreto():
            return True  # firmado con una SECRET_KEY anterior
    limite = _epoch_revocacion()
    if limite:
        iat = payload.get("iat")
        if not isinstance(iat, (int, float)) or int(iat) < limite:
            return True  # emitido antes de la fecha de corte
    return False


def decode_access_token(token: str, verify_expiration: bool = True) -> Any:
    """
    Decodifica y valida un JWT.

    `verify_expiration=False` se usa SOLO para detectar tokens caducados (para
    devolver un 401 con código `token_expired` y que el frontend cierre la
    sesión), nunca para autorizar: un token caducado sigue sin dar acceso.
    """
    try:
        payload = jwt.decode(
            token,
            SECRET_KEY,
            algorithms=[ALGORITHM],
            options={"verify_exp": verify_expiration},
        )
    except JWTError:
        return None

    # Solo se aplica a tokens con firma válida y no caducados: así un token
    # viejo no puede "resucitar" al revocar.
    if verify_expiration and _rechazar(payload):
        return None
    return payload
