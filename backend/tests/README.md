# Verificación end-to-end aislada

`e2e_verify.py` comprueba la app FastAPI real contra PostgreSQL (crea un schema
temporal, ejecuta las pruebas y lo elimina) y sustituye Telegram/WhatsApp por
dobles para no enviar mensajes reales.

Cubre: cuota anónima y registrada, errores que no descuentan, espera de 5 h y
renovación sin acumulación, búsqueda por nombre, geobloqueo, fallo del proveedor
de geolocalización, señal de proxy, bloqueo de DNI de prueba (también anónimo),
alta/activación OTP con QR y operación protegida, alta/edición de bots, selección
de cuentas, protección de la última cuenta y redacción de nombres de bots en
respuestas y alertas.

```powershell
# Desde la raíz del repositorio. Usa backend/.env (DATABASE_URL).
python backend/tests/e2e_verify.py
```

El usuario de base de datos debe poder crear y borrar schemas. No se toca ningún
dato del schema público.
