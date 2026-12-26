r"""
Alta gráfica de una cuenta de Telegram para Info DNI.

Uso (desde la carpeta backend o con doble clic):
    ..\venv\Scripts\python.exe alta_cuenta_telegram_gui.py

La ventana pide los datos y hace todo el proceso con la API de Telegram:
1) Envía el código de acceso al número indicado.
2) Verifica el código (y la contraseña 2FA si la cuenta la tiene).
3) Guarda la cuenta en `telegram_accounts` con `api_hash` y `session_string`
   cifrados con TELEGRAM_ENCRYPTION_KEY (los mismos métodos del backend).

Al terminar hay que reiniciar el backend de Render para que cargue la cuenta
nueva. La sesión recién creada NO debe usarse en dos procesos a la vez
(Telegram la invalida con AuthKeyDuplicated); por eso el backend local debe
estar detenido mientras se hace este alta.
"""

from __future__ import annotations

import asyncio
import datetime
import os
import sys
import threading
from pathlib import Path

import psycopg2
import tkinter as tk
from tkinter import messagebox, ttk
from dotenv import load_dotenv
from telethon import TelegramClient
from telethon.errors import SessionPasswordNeededError
from telethon.sessions import StringSession

# El script vive en backend/. Carga SIEMPRE ese .env, sin importar desde
# dónde se ejecute.
BASE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE_DIR))
load_dotenv(BASE_DIR / ".env", override=False)

try:
    from security import secrets as secretos
except Exception as exc:  # pragma: no cover
    raise SystemExit(f"No se pudo cargar security.secrets: {exc}")

DATABASE_URL = (os.getenv("DATABASE_URL") or "").strip()
LOG_PATH = BASE_DIR / "_alta_cuenta_telegram.log"
ROLES = ("premium", "both", "free")
ROLE_AYUDA = {
    "premium": "solo consultas de pago (bot premium)",
    "both": "consultas gratis y premium",
    "free": "solo consultas gratuitas",
}


class AltaTelegram:
    def __init__(self, root: tk.Tk):
        self.root = root
        root.title("Alta de cuenta Telegram — Info DNI")
        root.geometry("640x620")
        root.minsize(600, 580)
        self.client: TelegramClient | None = None
        self.phone_code_hash: str | None = None
        self.phone: str = ""
        self.api_id: int | None = None
        self.api_hash: str = ""
        self.needs_password = False
        self.busy = False

        self._construir()

    # ── Interfaz ─────────────────────────────────────────────────────────

    def _construir(self) -> None:
        marco = ttk.Frame(self.root, padding=18)
        marco.pack(fill="both", expand=True)

        ttk.Label(
            marco,
            text="Alta de cuenta de Telegram",
            font=("Segoe UI", 15, "bold"),
        ).pack(anchor="w")
        ttk.Label(
            marco,
            text=(
                "1) Pulsa «Enviar código».\n"
                "2) Escribe el código que llega al chat de Telegram (o por SMS).\n"
                "3) Si la cuenta tiene contraseña 2FA, escríbela.\n"
                "4) Pulsa «Verificar y guardar»."
            ),
            justify="left",
        ).pack(anchor="w", pady=(4, 12))

        self.api_id_var = tk.StringVar(value=(os.getenv("TELEGRAM_API_ID") or ""))
        self.api_hash_var = tk.StringVar(value=(os.getenv("TELEGRAM_API_HASH") or ""))
        self.phone_var = tk.StringVar(value="")
        self.label_var = tk.StringVar(value="")
        self.role_var = tk.StringVar(value="premium")
        self.priority_var = tk.StringVar(value="10")
        self.code_var = tk.StringVar(value="")
        self.password_var = tk.StringVar(value="")

        campos = ttk.Frame(marco)
        campos.pack(fill="x")
        campos.columnconfigure(1, weight=1)

        def fila(r: int, etiqueta: str, variable: tk.StringVar, *, show: str = "") -> ttk.Entry:
            ttk.Label(campos, text=etiqueta).grid(
                row=r, column=0, sticky="w", padx=(0, 10), pady=5
            )
            entry = ttk.Entry(campos, textvariable=variable, show=show)
            entry.grid(row=r, column=1, sticky="ew", pady=5)
            return entry

        self.api_id_entry = fila(0, "API ID", self.api_id_var)
        self.api_hash_entry = fila(1, "API HASH", self.api_hash_var, show="•")
        self.phone_entry = fila(2, "Teléfono (con +51…)", self.phone_var)
        self.label_entry = fila(
            3, "Nombre en el panel (opcional)", self.label_var
        )

        ttk.Label(campos, text="Rol").grid(
            row=4, column=0, sticky="w", padx=(0, 10), pady=5
        )
        self.role_combo = ttk.Combobox(
            campos,
            textvariable=self.role_var,
            values=ROLES,
            state="readonly",
        )
        self.role_combo.grid(row=4, column=1, sticky="ew", pady=5)
        ttk.Label(
            campos,
            text="premium = pagos · both = gratis y premium · free = solo gratis",
            foreground="#555",
        ).grid(row=5, column=1, sticky="w", pady=(0, 4))

        ttk.Label(campos, text="Prioridad").grid(
            row=6, column=0, sticky="w", padx=(0, 10), pady=5
        )
        self.priority_entry = ttk.Entry(campos, textvariable=self.priority_var)
        self.priority_entry.grid(row=6, column=1, sticky="ew", pady=5)

        self.btn_enviar = ttk.Button(
            marco, text="1. Enviar código", command=self.enviar_codigo
        )
        self.btn_enviar.pack(anchor="w", pady=(14, 8))

        ttk.Separator(marco).pack(fill="x", pady=6)

        ttk.Label(marco, text="Código recibido").pack(anchor="w")
        self.code_entry = ttk.Entry(marco, textvariable=self.code_var)
        self.code_entry.pack(fill="x", pady=(2, 8))
        self.code_entry.state(["disabled"])

        ttk.Label(
            marco, text="Contraseña 2FA (déjala vacía si no tiene)"
        ).pack(anchor="w")
        self.password_entry = ttk.Entry(
            marco, textvariable=self.password_var, show="•"
        )
        self.password_entry.pack(fill="x", pady=(2, 8))

        self.btn_verificar = ttk.Button(
            marco, text="2. Verificar y guardar", command=self.verificar_guardar
        )
        self.btn_verificar.pack(anchor="w", pady=(0, 10))
        self.btn_verificar.state(["disabled"])

        self.estado = tk.Text(
            marco, height=8, wrap="word", state="disabled", relief="solid", borderwidth=1
        )
        self.estado.pack(fill="both", expand=True)

        self._log(
            "Listo. API ID y API HASH se cargan del .env; puedes cambiarlos.\n"
            "IMPORTANTE: no tengas abierto el backend local mientras haces el alta; "
            "Render se reiniciará automáticamente al guardar la cuenta.\n"
        )
        self.root.protocol("WM_DELETE_WINDOW", self._cerrar)

    def _cerrar(self) -> None:
        self._log("Ventana cerrada por el usuario.")
        self.root.destroy()

    def _log(self, texto: str) -> None:
        try:
            with open(LOG_PATH, "a", encoding="utf-8") as fh:
                fh.write(
                    f"{datetime.datetime.now().isoformat(timespec='seconds')} "
                    f"{texto.rstrip()}\n"
                )
        except Exception:
            pass

        def _hacer() -> None:
            self.estado.configure(state="normal")
            self.estado.insert("end", texto.rstrip() + "\n")
            self.estado.see("end")
            self.estado.configure(state="disabled")

        if threading.current_thread() is threading.main_thread():
            _hacer()
        else:
            self.root.after(0, _hacer)

    def _set_busy(self, busy: bool) -> None:
        self.busy = busy
        estado = ["disabled"] if busy else ["!disabled"]
        self.btn_enviar.state(estado)
        self.api_id_entry.state(estado)
        self.api_hash_entry.state(estado)
        self.phone_entry.state(estado)
        self.label_entry.state(estado)
        self.priority_entry.state(estado)
        self.role_combo.state(["disabled"] if busy else ["readonly"])
        if not busy:
            if self.client is not None:
                self.btn_verificar.state(["!disabled"])
                self.code_entry.state(["!disabled"])
                self.password_entry.state(["!disabled"])
            else:
                self.btn_verificar.state(["disabled"])
                self.code_entry.state(["disabled"])

    # ── Paso 1: enviar código ────────────────────────────────────────────

    def enviar_codigo(self) -> None:
        if self.busy:
            return
        try:
            api_id = int(self.api_id_var.get().strip())
        except ValueError:
            messagebox.showerror("Dato inválido", "El API ID debe ser numérico.")
            return
        api_hash = self.api_hash_var.get().strip()
        phone = self.phone_var.get().strip().replace(" ", "")
        if not api_hash:
            messagebox.showerror("Dato inválido", "Falta el API HASH.")
            return
        if not phone.startswith("+") or not phone[1:].isdigit():
            messagebox.showerror(
                "Dato inválido",
                "El teléfono debe incluir el código de país, por ejemplo +51987654321.",
            )
            return

        self._set_busy(True)
        self.needs_password = False
        self._log(f"Enviando código a {phone}…")
        threading.Thread(
            target=self._hilo_enviar,
            args=(api_id, api_hash, phone),
            daemon=True,
        ).start()

    def _hilo_enviar(self, api_id: int, api_hash: str, phone: str) -> None:
        async def ejecutar():
            client = TelegramClient(StringSession(), api_id, api_hash)
            await client.connect()
            sent = await client.send_code_request(phone)
            return client, sent.phone_code_hash

        try:
            client, phone_code_hash = asyncio.run(ejecutar())
        except Exception as exc:
            self.root.after(
                0,
                lambda: self._error_enviar(self._mensaje_error(exc)),
            )
            return
        self.root.after(
            0,
            lambda: self._exito_enviar(api_id, api_hash, phone, client, phone_code_hash),
        )

    def _exito_enviar(self, api_id, api_hash, phone, client, phone_code_hash) -> None:
        self.client = client
        self.api_id = api_id
        self.api_hash = api_hash
        self.phone = phone
        self.phone_code_hash = phone_code_hash
        self._set_busy(False)
        self.code_entry.focus_set()
        self._log(
            "Código enviado. Revísalo en el chat de Telegram o por SMS y escríbelo abajo."
        )

    def _error_enviar(self, mensaje: str) -> None:
        self._set_busy(False)
        self._log(f"ERROR al enviar el código: {mensaje}")
        messagebox.showerror("No se pudo enviar el código", mensaje)

    # ── Paso 2: verificar y guardar ──────────────────────────────────────

    def verificar_guardar(self) -> None:
        if self.busy or self.client is None:
            return
        codigo = self.code_var.get().strip()
        if not self.needs_password and not codigo:
            messagebox.showerror("Falta el código", "Escribe el código que llegó a Telegram.")
            return
        self._set_busy(True)
        if self.needs_password:
            self._log("Verificando contraseña 2FA con Telegram…")
        else:
            self._log("Verificando código con Telegram…")
        threading.Thread(
            target=self._hilo_verificar,
            args=(codigo, self.password_var.get().strip()),
            daemon=True,
        ).start()

    def _hilo_verificar(self, codigo: str, password: str) -> None:
        async def verificar():
            client = self.client
            assert client is not None
            if self.needs_password:
                if not password:
                    raise RuntimeError(
                        "La cuenta tiene verificación en dos pasos: escribe la contraseña y vuelve a pulsar Verificar y guardar."
                    )
                await client.sign_in(password=password)
            else:
                try:
                    await client.sign_in(
                        phone=self.phone,
                        code=codigo,
                        phone_code_hash=self.phone_code_hash,
                    )
                except SessionPasswordNeededError:
                    # El código YA fue aceptado por Telegram; a partir de aquí
                    # solo falta la contraseña. Si el usuario reintenta, no se
                    # debe reenviar el código (Telegram lo daría por consumido
                    # y respondería PhoneCodeInvalidError).
                    self.needs_password = True
                    if not password:
                        raise RuntimeError(
                            "La cuenta tiene verificación en dos pasos: escribe la contraseña y vuelve a pulsar Verificar y guardar."
                        )
                    await client.sign_in(password=password)
            if not await client.is_user_authorized():
                raise RuntimeError("Telegram no autorizó la sesión.")
            self.needs_password = False
            me = await client.get_me()
            session_string = client.session.save()
            return me, session_string

        try:
            me, session_string = asyncio.run(verificar())
        except Exception as exc:
            detalle = self._mensaje_error(exc)
            self.root.after(0, lambda: self._error_verificar(detalle))
            return

        try:
            account_id, etiqueta = self._guardar(me, session_string)
        except Exception as exc:
            self.root.after(
                0,
                lambda: self._error_verificar(
                    f"Error guardando en la base: {type(exc).__name__}: {exc}"
                ),
            )
            return

        # La sesión ya está guardada; cerrar el cliente de este proceso para
        # que la use únicamente el backend cuando se reinicie.
        try:
            asyncio.run(self._desconectar())
        except Exception:
            pass
        self.client = None
        self.needs_password = False
        self.root.after(0, lambda: self._exito_verificar(account_id, etiqueta, me))

    @staticmethod
    def _mensaje_error(exc: Exception) -> str:
        """Traduce los errores de Telegram y de PostgreSQL a un texto útil."""
        if isinstance(exc, RuntimeError):
            return str(exc)
        nombre = type(exc).__name__
        if nombre == "PhoneCodeInvalidError":
            return "Código incorrecto. Revisa el código que llegó a Telegram e inténtalo otra vez."
        if nombre == "PhoneCodeExpiredError":
            return "El código ya expiró. Pulsa «1. Enviar código» para pedir uno nuevo."
        if nombre in ("SessionPasswordNeededError", "PasswordRequiredError"):
            return "La cuenta tiene verificación en dos pasos: escribe la contraseña 2FA y vuelve a pulsar Verificar y guardar."
        if nombre == "PasswordHashInvalidError":
            return "La contraseña 2FA es incorrecta. Escríbela de nuevo y pulsa Verificar y guardar."
        if nombre == "FloodWaitError":
            segundos = getattr(exc, "seconds", None) or getattr(exc, "wait", None)
            return f"Telegram pidió esperar {segundos or 'unos'} segundos antes de intentar de nuevo."
        if nombre == "PhoneNumberInvalidError":
            return "El número de teléfono no es válido. Debe incluir el código de país, por ejemplo +51987654321."
        if nombre == "PhoneNumberBannedError":
            return "Telegram indica que ese número está bloqueado."
        if nombre == "PhoneNumberFloodError":
            return "Telegram bloqueó temporalmente el envío de códigos a ese número. Espera un tiempo antes de reintentar."
        if nombre == "AuthKeyDuplicatedError":
            return "La sesión de Telegram se usó en dos sitios a la vez. Cierra otras instancias y vuelve a intentarlo."
        if nombre == "ApiIdInvalidError":
            return "El API ID o el API HASH no son válidos. Revisa los datos de my.telegram.org."
        return f"{nombre}: {exc}"

    async def _desconectar(self) -> None:
        if self.client is not None:
            await self.client.disconnect()

    def _guardar(self, me, session_string: str) -> tuple[int, str]:
        if not DATABASE_URL:
            raise RuntimeError("DATABASE_URL no está configurada en backend/.env.")
        if not secretos.configurado():
            raise RuntimeError(
                "TELEGRAM_ENCRYPTION_KEY no está configurada (mínimo 32 caracteres)."
            )
        rol = self.role_var.get().strip().lower()
        if rol not in ROLES:
            rol = "premium"
        try:
            prioridad = int(self.priority_var.get().strip() or "10")
        except ValueError:
            prioridad = 10

        nombre = " ".join(
            p
            for p in (
                getattr(me, "first_name", None),
                getattr(me, "last_name", None),
            )
            if p
        ).strip()
        etiqueta = (
            self.label_var.get().strip()
            or nombre
            or (f"@{me.username}" if getattr(me, "username", None) else "")
            or f"Cuenta {self.phone}"
        )[:160]

        api_hash_cifrado = secretos.cifrar(self.api_hash)
        sesion_cifrada = secretos.cifrar(session_string)
        if not api_hash_cifrado or not sesion_cifrada:
            raise RuntimeError("No se pudo cifrar la credencial.")

        conn = psycopg2.connect(DATABASE_URL)
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO telegram_accounts "
                    "(label, api_id, api_hash, session_string, role, enabled, priority) "
                    "VALUES (%s, %s, %s, %s, %s, TRUE, %s) "
                    "RETURNING id",
                    (
                        etiqueta,
                        int(self.api_id),
                        api_hash_cifrado,
                        sesion_cifrada,
                        rol,
                        prioridad,
                    ),
                )
                account_id = cur.fetchone()[0]
            conn.commit()
        finally:
            conn.close()
        return int(account_id), etiqueta

    def _exito_verificar(self, account_id: int, etiqueta: str, me) -> None:
        self._set_busy(False)
        usuario = f"@{me.username}" if getattr(me, "username", None) else f"id {me.id}"
        self._log(
            f"LISTO: cuenta «{etiqueta}» guardada con id {account_id} ({usuario}). "
            "Sesión cifrada correctamente. Render se reiniciará para cargarla."
        )
        messagebox.showinfo(
            "Cuenta guardada",
            (
                f"Cuenta «{etiqueta}» guardada (id {account_id}).\n\n"
                "Ya puedes cerrar esta ventana.\n"
                "Render se reiniciará en unos segundos para usar la cuenta nueva."
            ),
        )
        self.code_var.set("")
        self.password_var.set("")
        self.client = None

    def _error_verificar(self, mensaje: str) -> None:
        self._set_busy(False)
        self._log(f"ERROR al verificar/guardar: {mensaje}")
        messagebox.showerror("No se pudo guardar", mensaje)


def main() -> None:
    if not DATABASE_URL:
        raise SystemExit("Falta DATABASE_URL en backend/.env")
    root = tk.Tk()
    try:
        ttk.Style().theme_use("vista" if os.name == "nt" else "clam")
    except Exception:
        pass
    AltaTelegram(root)
    root.mainloop()


if __name__ == "__main__":
    main()
