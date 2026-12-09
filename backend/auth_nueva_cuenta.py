"""
auth_nueva_cuenta.py
────────────────────
Inicia sesión con una cuenta de Telegram NUEVA y te imprime el
session_string para pegarlo en Admin → Cuentas.

POR QUÉ EXISTE
──────────────
El alta guiada del panel hace el login en el servidor (Render). Si Render
está dormido, se reinicia, o hay más de un worker, el paso 1 y el paso 2
caen en procesos distintos y el login se pierde: el panel dice que falló
o simplemente no guarda nada.

Este script hace el login en TU máquina, donde no hay ese problema, y te
da el session_string ya listo. Después lo pegas en el panel.

USO
───
    cd backend
    python auth_nueva_cuenta.py

Te va a pedir:
    1. API ID      (de my.telegram.org; puedes usar el mismo del .env)
    2. API HASH    (idem)
    3. Teléfono    (con código de país, ej. +51987654321)
    4. Código      (el que llega al Telegram de esa cuenta)
    5. Contraseña  (solo si la cuenta tiene verificación en dos pasos)

Al final imprime el session_string. Cópialo COMPLETO y pégalo en
Admin → Cuentas → "Pegar sesión".

SEGURIDAD
─────────
El session_string es una credencial completa: quien lo tenga puede usar
esa cuenta de Telegram. No lo compartas ni lo subas al repositorio.
"""

import asyncio
import os
import sys

from dotenv import load_dotenv
from telethon import TelegramClient
from telethon.errors import SessionPasswordNeededError
from telethon.sessions import StringSession


def _leer(prompt: str, default: str | None = None) -> str:
    valor = input(prompt).strip()
    if not valor and default:
        return default
    return valor


async def main() -> None:
    load_dotenv()

    print("=" * 62)
    print("  ALTA DE UNA CUENTA NUEVA DE TELEGRAM")
    print("=" * 62)

    # Los mismos api_id/api_hash del .env sirven: identifican la app, no la
    # cuenta. Solo el session_string es distinto por cuenta.
    api_id_default = os.getenv("TELEGRAM_API_ID")
    api_hash_default = os.getenv("TELEGRAM_API_HASH")

    if api_id_default and api_hash_default:
        print(f"\nEncontré credenciales en el .env (API ID {api_id_default}).")
        print("Pulsa Enter para usarlas, o escribe otras.\n")

    api_id_raw = _leer("API ID: ", api_id_default)
    api_hash = _leer("API HASH: ", api_hash_default)
    phone = _leer("Teléfono (con + y código de país, ej. +51987654321): ")

    if not api_id_raw or not api_hash or not phone:
        print("\n❌ Faltan datos. No se puede continuar.")
        return

    try:
        api_id = int(api_id_raw)
    except ValueError:
        print(f"\n❌ El API ID debe ser un número, llegó: {api_id_raw!r}")
        return

    if not phone.startswith("+"):
        print("\n❌ El teléfono debe empezar con + y el código de país.")
        return

    client = TelegramClient(StringSession(), api_id, api_hash)
    try:
        await client.connect()
        print("\n📨 Pidiendo el código a Telegram…")
        await client.send_code_request(phone)

        codigo = _leer("Código que llegó a Telegram: ")
        if not codigo:
            print("\n❌ Sin código no se puede continuar.")
            return

        try:
            await client.sign_in(phone=phone, code=codigo)
        except SessionPasswordNeededError:
            print("\n🔐 Esta cuenta tiene verificación en dos pasos.")
            password = _leer("Contraseña de Telegram: ")
            if not password:
                print("\n❌ Sin contraseña no se puede continuar.")
                return
            await client.sign_in(password=password)

        if not await client.is_user_authorized():
            print("\n❌ Telegram no autorizó la sesión.")
            return

        me = await client.get_me()
        nombre = " ".join(
            p for p in [getattr(me, "first_name", None), getattr(me, "last_name", None)] if p
        ).strip()
        usuario = getattr(me, "username", None)

        session_string = client.session.save()

        print("\n" + "=" * 62)
        print("  ✅ SESIÓN CREADA")
        print("=" * 62)
        if nombre:
            print(f"  Cuenta:   {nombre}")
        if usuario:
            print(f"  Usuario:  @{usuario}")
        print(f"  Teléfono: {getattr(me, 'phone', phone)}")
        print("\n  SESSION STRING (cópialo COMPLETO):\n")
        print(session_string)
        print("\n" + "=" * 62)
        print("  QUÉ HACER AHORA")
        print("=" * 62)
        print("  1. Copia el session_string de arriba.")
        print("  2. Abre Admin → Cuentas → 'Pegar sesión'.")
        print("  3. Pega el session_string, ponle nombre y elige 'Solo gratis'.")
        print("  4. Guarda. Aparecerá como cuenta nueva y recibirá las")
        print("     consultas gratuitas.")
        print("=" * 62)

    except Exception as e:
        print(f"\n❌ Error durante el login: {e}")
        sys.exit(1)
    finally:
        try:
            if client.is_connected():
                await client.disconnect()
        except Exception:
            pass


if __name__ == "__main__":
    asyncio.run(main())
