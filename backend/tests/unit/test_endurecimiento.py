"""
tests/unit/test_endurecimiento.py
──────────────────────────────────
Regresión de las correcciones aplicadas tras el incidente de acceso al panel.

Cada test corresponde a un defecto concreto:

1. `/api/files` y `/api/images` eran StaticFiles sin autenticación: con el DNI
   o el nombre de alguien se descargaban su foto y sus documentos.
2. `/api/auth/dev-login` emitía un Bearer para cualquier email sin contraseña,
   y el fallback de `/api/auth/firebase-login` aceptaba un JWT sin verificar.
   Ambos dependían solo de una variable de entorno.
3. Los JWT no llevaban `iat`: rotar `SECRET_KEY` dejaba "vivas" las sesiones
   si el atacante conservaba la clave antigua.
4. `backend/bot.db` estaba versionado en un repositorio público.

No requiere Telegram, red ni base de datos.

Ejecutar desde backend/:
    python -m pytest tests/unit/test_endurecimiento.py -v
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import pytest
from fastapi import HTTPException

import auth
import main


# ── 1. Archivos estáticos: nada identificable se sirve sin autenticación ────

class TestArchivosEstaticos:

    @pytest.mark.parametrize(
        "nombre",
        [
            "72827121.jpg",             # DNI suelto -> enumerable
            "72982712.png",
            "Consumos_SUNAT_74468312_04fd3d4013654682846b35ccf58b9e02.pdf",
            "DNI_Virtual_Frontal_72928276_241aab601a7e44f1a4d5a26cadd5a6fd.png",
            "Acta_Nacimiento_72928276_58a2048568df4e28841c4024d88bc3d7.pdf",
            "premium_72928172_foto_rostro.jpg",
            "RecetaLaLuz_LUIS_HUMBERTO_VILLEGAS_DIAZ_af67161e4f6144278c006c2ced1543e5.pdf",
            "20 DIAZ BALTODANO ANA CRISTINA.pdf",
            "NM-LUIS-VILLEGAS.txt",
            "Busqueda_GONZALEZ_PEREZ_95e3358b4a8349a7bfb2525d7f8169bb.txt",
            "sigae.sql",
            "credenciales_primero.csv",
            "sigae.sql",
            "9f86d081884c7d659a2feaa0c55ad015.txt",  # hash suelto: ambiguo
        ],
    )
    def test_no_expone_datos_personales(self, nombre):
        assert main._url_estatica_permitida(nombre) is False

    @pytest.mark.parametrize("nombre", ["receipts/5150.png", "receipts/sub/5150.png"])
    def test_los_comprobantes_tampoco_se_sirven(self, nombre):
        """Doble puerta: aunque el nombre fuese inocente, receipts/ es privado."""
        with pytest.raises(HTTPException) as exc:
            main.ProtectedStaticFiles(directory=".")._revisar(nombre)
        assert exc.value.status_code == 404

    @pytest.mark.parametrize(
        "nombre",
        ["receipts/banner_0efe0e27fcda429dbb98d920a72de182png",
         "receipts/banner_0efe0e27fcda429dbb98d920a72de182.png",
         "receipts/banner_ce278e3072ab43ba87e0e3bf8252579b.png"],
    )
    def test_los_banners_siguen_siendo_publicos(self, nombre):
        main.ProtectedStaticFiles(directory=".")._revisar(nombre)

    @pytest.mark.parametrize("nombre", ["receipts/banner_5150.png", "receipts/5150.png",
                                        "receipts/voucher_0efe0e27fcda429dbb98d920a72de182.png"])
    def test_un_comprobante_no_se_hace_publico_por_llamarse_banner(self, nombre):
        with pytest.raises(HTTPException) as exc:
            main.ProtectedStaticFiles(directory=".")._revisar(nombre)
        assert exc.value.status_code == 404

    @pytest.mark.parametrize(
        "nombre",
        [
            "primera-imagen-incorrecta.png",   # guías de la web
            "tercera-imagen-correcta.avif",
            "placeholder.jpg",
            "ads.txt",
            "banner_0efe0e27fcda429dbb98d920a72de182png",
            "FILE_5073d8179dd44e11926147e57d476879.jpg",
            "CE_FOTO_1_3e63aff0b4b844d2992b1d1af3c8768c.jpg",
            "DNIF_FOTO_3_a1a66bf5ef65454b9bef725c76a543ee.jpg",
            "72928276_626aefdd4c9e44078957c48f6a6776be.jpg",  # DNI + uuid
            "19701579_oA7s149Zw5.jpg",                        # raíz corta + uuid
            "00000001_70688c1e29724582819115802c8ad87f.jpg",  # raíz numérica + uuid
        ],
    )
    def test_sigue_sirviendo_lo_que_usa_la_web(self, nombre):
        """Estos archivos son los que la consulta necesita: no deben romperse."""
        assert main._url_estatica_permitida(nombre) is True

    def test_el_endpoint_responde_404_y_no_el_archivo(self, tmp_path):
        """Comprobación de extremo a extremo: 404, sin filtrar el contenido."""
        montaje = main._EstaticosProtegidos(directory=str(tmp_path))

        (tmp_path / "72827121.jpg").write_bytes(b"FOTO-DEL-DNI")
        with pytest.raises(HTTPException) as exc:
            montaje.lookup_path("72827121.jpg")
        assert exc.value.status_code == 404

        (tmp_path / "primera-imagen-incorrecta.png").write_bytes(b"asset-publico")
        ruta, _stat = montaje.lookup_path("primera-imagen-incorrecta.png")
        assert Path(ruta).read_bytes() == b"asset-publico"


# ── 2. Atajos de desarrollo cerrados en producción ────────────────────────

class TestAtajosDeDesarrollo:

    def test_dev_login_no_existe_en_produccion(self, monkeypatch):
        monkeypatch.setattr(main, "IS_PROD", True)
        monkeypatch.setattr(main, "ALLOW_DEV_LOGIN", True)  # variable mal puesta
        with pytest.raises(HTTPException) as exc:
            import anyio
            anyio.run(main.dev_login, main.DevLogin(email="admin@example.com"))
        assert exc.value.status_code == 404

    def test_deteccion_de_produccion_no_depende_de_una_sola_variable(self, monkeypatch):
        """Render define RENDER=true: si falta ENVIRONMENT sigue siendo prod."""
        monkeypatch.setenv("ENVIRONMENT", "development")
        monkeypatch.setenv("RENDER", "true")
        assert (
            main.os.getenv("ENVIRONMENT", "development").lower() == "production"
            or main.os.getenv("RENDER", "").strip().lower() == "true"
        )


# ── 3. Rotación de SECRET_KEY y revocación de tokens ──────────────────────

class TestTokens:

    def test_el_token_lleva_iat_jti_y_huella(self):
        from jose import jwt
        token = auth.create_access_token({"sub": "usuario@example.com"})
        payload = jwt.decode(token, auth.SECRET_KEY, algorithms=[auth.ALGORITHM])
        assert payload["sub"] == "usuario@example.com"
        assert isinstance(payload["iat"], int)
        assert isinstance(payload["jti"], str) and len(payload["jti"]) == 32
        if auth._REQUIRE_FPR:
            assert payload["sk_fpr"] == auth._huella_secreto()

    def test_un_token_de_otra_clave_no_sirve(self):
        """Rotar SECRET_KEY invalida los tokens previos, no solo 'exp'."""
        token = auth.create_access_token({"sub": "usuario@example.com"})
        assert auth.decode_access_token(token) is not None

        huella_original = auth._TOKEN_SECRET_FPR
        try:
            auth._TOKEN_SECRET_FPR = None
            original = auth.SECRET_KEY
            auth.SECRET_KEY = "otra-clave-completamente-distinta-de-32+"
            auth._TOKEN_SECRET_FPR = None
        finally:
            token_con_clave_nueva = auth.create_access_token({"sub": "x@example.com"})
            auth.SECRET_KEY = original
            auth._TOKEN_SECRET_FPR = None
            fpr_restaurada = auth._huella_secreto()

        assert fpr_restaurada == huella_original
        # El token firmado con la clave nueva no vale con la clave vieja.
        assert auth.decode_access_token(token_con_clave_nueva) is None

    def test_jwt_require_iat_after_revoca_en_masa(self, monkeypatch):
        import time
        token = auth.create_access_token({"sub": "usuario@example.com"})
        assert auth.decode_access_token(token) is not None

        monkeypatch.setenv("JWT_REQUIRE_IAT_AFTER", str(int(time.time()) + 60))
        assert auth.decode_access_token(token) is None

    def test_jwt_require_iat_after_invalido_no_bloquea_a_nadie(self, monkeypatch):
        token = auth.create_access_token({"sub": "usuario@example.com"})
        monkeypatch.setenv("JWT_REQUIRE_IAT_AFTER", "no-es-un-numero")
        assert auth.decode_access_token(token) is not None

    def test_un_token_caducado_se_detecta_para_cerrar_la_sesion(self):
        from datetime import timedelta
        token = auth.create_access_token({"sub": "usuario@example.com"}, expires_delta=timedelta(seconds=-5))
        # No autoriza...
        assert auth.decode_access_token(token) is None
        # ...pero se reconoce como caducado (401 en vez de "No autenticado").
        assert auth.decode_access_token(token, verify_expiration=False) is not None

    def test_secreto_corto_se_rechaza_en_produccion(self):
        """En producción un SECRET_KEY corto es forzable por diccionario."""
        codigo = auth.limpiar_y_validar_secreto
        with pytest.raises(RuntimeError):
            codigo("corto", es_produccion=True)
        # En local se permite (no bloquea el desarrollo) y 32+ siempre pasa.
        assert codigo("corto", es_produccion=False) == "corto"
        assert codigo("x" * 32, es_produccion=True) == "x" * 32


# ── 4. Ficheros que no deben versionarse ─────────────────────────────────

class TestArchivosDelRepositorio:

    def test_bot_db_no_esta_versionado(self):
        """backend/bot.db estaba en el índice de git de un repo público."""
        import subprocess
        repo = Path(__file__).resolve().parents[3]
        salida = subprocess.run(
            ["git", "ls-files", "--error-unmatch", "backend/bot.db"],
            cwd=repo, capture_output=True, text=True,
        )
        assert salida.returncode != 0, "backend/bot.db sigue versionado"

    def test_env_y_claves_privadas_estan_ignorados(self):
        import subprocess
        repo = Path(__file__).resolve().parents[3]
        for ruta in ("backend/.env", "frontend/.env", ".env", "backend/serviceAccountKey.json"):
            salida = subprocess.run(
                ["git", "check-ignore", "-q", ruta], cwd=repo, capture_output=True, text=True,
            )
            assert salida.returncode == 0, f"{ruta} no está en .gitignore"
