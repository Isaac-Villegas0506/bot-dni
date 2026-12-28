# Prompt para crear campañas de correo de Info DNI

Copia este bloque completo cuando le pidas a una IA que te haga el HTML de una
campaña. El resultado (HTML) va en **Admin → Campañas de correo → HTML del
correo**, junto con el **Asunto**. Los dos son obligatorios si usas HTML propio
(si los dejas vacíos se envía la plantilla elegida).

---

## Contexto del sistema

- Producto: **Info DNI** — consultas de documentos, vehículos, telefonía,
  denuncias, familia y estudios para Perú.
- Web y panel: https://www.infodni.online
- El correo sale desde **PromosInfodni@gmail.com** con Google Apps Script +
  MailApp. Tope real: **100 destinatarios/día** (el panel corta en 90).
- Cada correo lleva ya la cabecera `List-Unsubscribe`; no hace falta inventar
  un enlace de baja: usa la variable `{baja_url}`.

## Variables disponibles (se sustituyen por destinatario)

Escribe las variables **tal cual**, con llaves, dentro del HTML y del asunto:

| Variable | Qué devuelve | Ejemplo |
|---|---|---|
| `{nombre}` | Nombre completo del usuario (escapado) | `Juan Carlos Pérez` |
| `{primer_nombre}` | Solo el primer nombre, capitalizado | `Juan` |
| `{email}` | Su correo | `juan@example.com` |
| `{creditos}` | Créditos que tiene ahora | `3` |
| `{premium}` | `true` / `false` | `false` |
| `{premium_texto}` | `Premium` o `Gratis` | `Gratis` |
| `{app_url}` | URL de la web | `https://www.infodni.online` |
| `{baja_url}` | Enlace de baja con token firmado | `https://.../api/promo/unsubscribe?...` |
| `{anio}` | Año actual | `2026` |

Reglas:

- **No** uses otras llaves como variables: `{desconocida}` se queda literal.
- Puedes usar llaves de CSS sin problema; solo se reemplazan los nombres de la
  tabla (el sustituidor no toca el resto de llaves).
- Si el usuario no tiene nombre, `{nombre}` vale `amigo`.
- Los valores se **escapan para HTML**: no metas HTML por tu cuenta en ellos.
- En el **Asunto** también funcionan las variables (máx. 200 caracteres).

## Datos reales de la app que puedes usar en el texto

- **Precio**: todas las consultas cuestan **1 crédito**. Son gratuitas:
  búsqueda por DNI, búsqueda por nombres y verificador de operadora.
- **Cuota gratuita sin registro**: 2 consultas al día por IP.
- **Usuario registrado**: 4 consultas gratuitas cada 5 horas.
- **Bono diario**: 5 créditos cada 24 h (tope configurable, máx. 50).
- **Categorías de consultas**: RENIEC (C4, DNI virtuales, premium),
  Familiares, Teléfonos, Denuncias/Fiscalía, Vehículos (SOAT, récord, SUNARP),
  Facial IA, Certificados (policiales, penales, judiciales), Actas, SUNAT (RUC,
  ficha), Recetas (EsSalud/MINSA/La Luz), Pagos reales (vouchers), Venezolanos,
  Estudios (MINEDU/SUNEDU), Gastos, Descansos médicos.
- **Plantillas existentes** (si no quieres HTML propio): visual, novedades,
  reactivacion.

## Cómo debe ser el HTML (para que Gmail no lo rompa)

- Un solo archivo HTML completo o un fragmento `<div>`; el panel lo envía tal cual.
- **CSS en línea** (`style="..."`) dentro de `<table>`/`<td>`: Gmail ignora
  `<style>` en la cabecera en muchos clientes.
- Ancho máximo ~600 px, centrado, `role="presentation"` en las tablas.
- Sin `<script>`, sin formularios, sin `@import`, sin fuentes externas raras.
- Imágenes solo por URL absoluta (https://); no hay adjuntos.
- Texto legible en móvil: fuente base 15–16 px.
- Incluye siempre al final un enlace de baja con `{baja_url}`.

## Qué pedirle a la IA

Ejemplo de instrucción:

> Crea una campaña de correo HTML para Info DNI con el contexto de
> `PROMPT_CAMPANAS.md`. Tema: "los servicios de pagos y SUNAT ya están
> activos". Tono: cercano, corto, en español de Perú. Devuelve:
> 1) ASUNTO (una línea, máx. 90 caracteres, con `{primer_nombre}`),
> 2) HTML completo listo para pegar en el panel.
> No inventes precios ni cupos: usa los datos del archivo.

Después: pega el asunto y el HTML en **Admin → Campañas de correo**, elige
destinatarios (segmento o marcados a mano), prueba con "Enviar prueba" a tu
correo y pulsa **Iniciar**. El envío corre solo, por lotes, y se detiene al
llegar al tope diario.
