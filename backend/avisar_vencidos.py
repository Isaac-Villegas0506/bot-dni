"""
Avisa por correo a los usuarios cuyo paquete ilimitado ya venció.

Solo toma usuarios con:
  - unlimited_until en el pasado
  - unlimited_expired_notified = FALSE  (no avisados aún)

Cada envío marca el aviso, así que se puede ejecutar varias veces sin repetir.

Uso:
    python avisar_vencidos.py --dry-run      # ver a quién se enviaría
    python avisar_vencidos.py --solo EMAIL   # probar con uno
    python avisar_vencidos.py --enviar       # envío real
    python avisar_vencidos.py --enviar --limite 5
"""
from __future__ import annotations

import argparse
import os
import sys
import time

import psycopg2
from dotenv import load_dotenv

load_dotenv()

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import unlimited_expiry  # noqa: E402


def conectar():
    url = os.getenv("DATABASE_URL")
    if not url:
        raise RuntimeError("DATABASE_URL no configurada")
    return psycopg2.connect(url)


def listar(solo: str | None = None, limite: int = 0) -> list[tuple]:
    con = conectar()
    try:
        unlimited_expiry.asegurar_columna(con)
        with con.cursor() as cur:
            sql = """
                SELECT id, email, full_name, credits, unlimited_until
                FROM users
                WHERE unlimited_until IS NOT NULL
                  AND unlimited_until < NOW()
                  AND COALESCE(unlimited_expired_notified, FALSE) = FALSE
                  AND email IS NOT NULL AND email <> '' AND email LIKE '%%@%%'
            """
            params: list = []
            if solo:
                sql += " AND email = %s"
                params.append(solo)
            sql += " ORDER BY unlimited_until"
            if limite > 0:
                sql += f" LIMIT {int(limite)}"
            cur.execute(sql, tuple(params))
            return cur.fetchall()
    finally:
        con.close()


def marcar(user_id: int) -> None:
    unlimited_expiry.marcar_avisado(user_id)


def main() -> int:
    ap = argparse.ArgumentParser(description="Avisa a los paquetes ilimitados vencidos")
    ap.add_argument("--dry-run", action="store_true", help="Solo mostrar")
    ap.add_argument("--solo", metavar="EMAIL", help="Enviar solo a ese correo")
    ap.add_argument("--limite", type=int, default=0, help="Máximo de envíos")
    ap.add_argument("--pausa", type=float, default=3.0, help="Segundos entre envíos")
    ap.add_argument("--enviar", action="store_true", help="Envío real")
    args = ap.parse_args()

    if not args.dry_run and not args.enviar and not args.solo:
        print("Indica un modo: --dry-run, --solo EMAIL o --enviar")
        return 1

    filas = listar(args.solo, args.limite)
    if not filas:
        print("No hay usuarios pendientes de aviso.")
        return 0

    ok, medio = unlimited_expiry._enviar_smtp_directo.__module__, ""
    print(f"Avisos pendientes: {len(filas)}")
    print(f"Transporte: SMTP directo (con Brevo como respaldo)")
    print("-" * 68)

    for user_id, email, nombre, creditos, until in filas:
        estado = "premium" if creditos is None else f"{creditos} créd."
        print(f"  {email[:34]:<36} {until:%d/%m/%Y}  {estado}")

    if args.dry_run:
        print("\nSIMULACRO: no se envió ningún correo.")
        return 0

    print("-" * 68)
    enviados = fallidos = 0
    for user_id, email, nombre, creditos, until in filas:
        try:
            exito, detalle = unlimited_expiry.enviar_aviso(
                email, nombre or "", until.isoformat(), creditos or 0
            )
        except Exception as e:
            exito, detalle = False, str(e)

        if exito:
            marcar(user_id)
            enviados += 1
            print(f"  OK   {email}  ({detalle})")
        else:
            fallidos += 1
            print(f"  FALLO {email}  {detalle}")

        time.sleep(max(1.0, args.pausa))

    print("-" * 68)
    print(f"Enviados: {enviados}   Fallidos: {fallidos}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
