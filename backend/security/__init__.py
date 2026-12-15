"""
security/__init__.py
────────────────────
Paquete de endurecimiento de Info DNI.

Módulos:
  * admin_auth  — autorización administrativa centralizada (allowlist del backend)
  * totp        — segundo factor TOTP para operaciones que mueven créditos
  * secrets     — cifrado simétrico de secretos almacenados en PostgreSQL
  * audit       — bitácora administrativa inmutable
  * sessions    — registro y revocación de sesiones JWT

Todos son aditivos: no modifican módulos existentes salvo por el punto de
enganche explícito en `main.py` y `database.py`.
"""
