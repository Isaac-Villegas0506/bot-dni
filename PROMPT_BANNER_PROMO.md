# PROMPTS — Banner "15 créditos por S/ 1" (PC y celular)

Dos imágenes distintas (el modal usa `<picture>` con media queries), cada una
diseñada para su proporción real.

| Versión | Proporción | Tamaño | Se muestra en |
|---|---|---|---|
| **Celular** | 4:5 vertical | 1080 × 1350 px | < 768 px |
| **PC** | 16:9 apaisado | 1920 × 1080 px | ≥ 768 px |

**Datos reales (no inventar otros):** 15 créditos por S/ 1 · el pack normal
cuesta S/ 5 · ahorro de S/ 4 · oferta única por cuenta · pago con Yape.

**Colores de marca** (para que el banner combine con la web):
azul `#0071E3`, azul profundo `#0B1220`, ámbar `#F59E0B`.

---

## La regla que evita el mareo

Un banner rico **no** es un banner con más cosas. Es el mismo mensaje con
mejor **profundidad y acabado**:

| Sí enriquece | No enriquece (marea) |
|---|---|
| Degradados suaves y capas | Muchos elementos sueltos |
| Luz y sombra (volumen) | Brillos por todas partes |
| Una textura sutil de fondo | Patrones geométricos repetidos |
| Un elemento gráfico protagonista | Diez iconos decorativos |
| Tipografía con personalidad | Cinco tipografías distintas |
| Profundidad (3 capas: fondo, medio, frente) | Todo en el mismo plano |

**Presupuesto visual: 3 elementos + 1 textura.** Nada más.

---

# PROMPT 1 — CELULAR (vertical 4:5)

```
Banner promocional VERTICAL 4:5 para una app peruana de consultas de datos.
Formato final: 1080 x 1350 px, PNG de alta calidad.
Se verá en celular, dentro de un modal, ocupando casi toda la pantalla.

OFERTA (exacta): 15 créditos por S/ 1. El pack normal cuesta S/ 5 por los
mismos 15 créditos. Oferta única por cuenta. Pago con Yape.

DIRECCIÓN DE ARTE:
Premium y tecnológico, con profundidad. Piensa en una tarjeta oscura de
producto Apple mezclada con un cupón de descuento bien diseñado. Elegante,
no gritón. Debe sentirse caro, aunque cueste un sol.

ESTRUCTURA EN 3 CAPAS (esto da riqueza sin saturar):

CAPA 1 — FONDO (profundidad):
- Base azul marino casi negro (#0B1220)
- Degradado diagonal sutil hacia azul (#0F1E38) en la esquina superior derecha
- Un halo radial ámbar muy amplio y difuso detrás del número, al 18% de
  opacidad, sin bordes visibles
- Textura finísima de grano (ruido al 4%) para que no se vea plano digital
- Dos o tres líneas curvas muy tenues (al 6% de blanco) que insinúen movimiento,
  solo en la mitad inferior. Nada de formas geométricas cerradas.

CAPA 2 — ELEMENTO PROTAGONISTA:
- El número "15" enorme, ocupando el 55% del ancho, centrado
- Relleno: degradado ámbar (#F59E0B → #FBBF24)
- Con un bisel sutil y sombra interior para dar volumen, como si estuviera
  grabado en relieve. Sin efectos 3D exagerados ni brillos metálicos falsos.
- Detrás del "15", un resplandor ámbar difuso que lo separe del fondo

CAPA 3 — INFORMACIÓN:
- Arriba del "15": una etiqueta pequeña tipo píldora con borde ámbar al 30%
  y texto "OFERTA ÚNICA" (28 px, mayúsculas, tracking amplio)
- Debajo del "15", en una sola línea: "créditos por S/ 1" (60 px, blanco,
  weight 600)
- Debajo, más pequeño y en gris (#94A3B8): "Antes S/ 5  ·  Ahorras S/ 4"
- Al pie, una píldora sólida ámbar con "Aprovechar ahora" en azul marino oscuro

TIPOGRAFÍA:
- Una sola familia geométrica moderna (Inter, Poppins, Manrope o Satoshi)
- "15": 420 px de alto, weight 800, tracking -4%
- "créditos por S/ 1": 60 px, weight 600
- Resto: 28–34 px

REGLAS:
- 20% de margen interno a los lados; el contenido no toca los bordes
- El "15" debe leerse perfectamente si la imagen se ve en miniatura
- Máximo 4 bloques de texto en total

EVITAR: estrellas, rayos, confeti, fuegos artificiales, varias cintas de
oferta, emojis grandes, arcoíris, monedas, personas, más de 2 colores de
acento, insignias tipo "HOT SALE", efectos 3D exagerados, neón.
```

**Negative prompt:**
```
texto ilegible, muchas palabras, saturación, arcoíris, estrellas, rayos,
confeti, insignias múltiples, marcas de agua, borroso, 3D exagerado, neón,
personas, rostros, monedas, dinero volando, casino, ruido visual, plano,
sin profundidad, cinco tipografías
```

---

# PROMPT 2 — PC (apaisado 16:9)

```
Banner promocional APAISADO 16:9 para una app peruana de consultas de datos.
Formato final: 1920 x 1080 px, PNG de alta calidad.
Se verá en computadora, dentro de un modal ancho.

OFERTA (exacta): 15 créditos por S/ 1. El pack normal cuesta S/ 5 por los
mismos 15 créditos. Oferta única por cuenta. Pago con Yape.

DIRECCIÓN DE ARTE:
Premium y tecnológico, con profundidad y asimetría. Una tarjeta de producto
oscura con un elemento gráfico que sangra al borde. Elegante, no gritón.

COMPOSICIÓN ASIMÉTRICA EN 3 CAPAS:

CAPA 1 — FONDO (profundidad):
- Base azul marino casi negro (#0B1220)
- Degradado amplio hacia azul (#0F1E38) en el tercio derecho
- Halo radial ámbar difuso detrás del número, al 20%, sin bordes
- Grano fino al 4%
- Tres o cuatro curvas muy tenues (6% blanco) que crucen la mitad derecha,
  sugiriendo ondas de datos. Solo insinuadas.

CAPA 2 — PROTAGONISTA A LA DERECHA:
- El "15" gigante ocupando el 45% derecho del lienzo, con sangrado: cortado
  por el borde derecho, como si la imagen continuara fuera del marco
- Relleno degradado ámbar (#F59E0B → #FBBF24)
- Bisel y sombra interior sutil para dar volumen
- Altura: 75% del alto del lienzo

CAPA 3 — MENSAJE A LA IZQUIERDA (alineado a la izquierda, centrado vertical):
- Píldora de borde ámbar: "OFERTA ÚNICA"
- Titular grande en blanco: "15 por S/ 1" (una sola línea, 100 px)
- Línea secundaria gris: "Antes S/ 5  ·  Ahorras S/ 4"
- Botón sólido ámbar con "Aprovechar ahora" en azul marino

MÁRGENES:
- 110 px a la izquierda, 96 px arriba y abajo
- El bloque de texto ocupa el 55% izquierdo, sin acercarse al número

TIPOGRAFÍA:
- Una sola familia geométrica (Inter, Poppins, Manrope o Satoshi)
- "15" derecha: 680 px de alto, weight 800, tracking -5%
- "15 por S/ 1" izquierda: 100 px, weight 700
- Resto: 30–36 px

REGLAS:
- Nunca centrar el texto en 16:9: deja los lados vacíos y se ve pobre
- La asimetría es lo que hace que se vea diseñado y no plantilla
- Máximo 4 bloques de texto

EVITAR: estrellas, rayos, confeti, cintas de oferta, emojis grandes, arcoíris,
monedas, personas, más de 2 acentos, sellos "HOT SALE", texto centrado,
composición simétrica vacía.
```

**Negative prompt:**
```
texto ilegible, muchas palabras, saturación, arcoíris, estrellas, rayos,
confeti, insignias múltiples, marcas de agua, borroso, 3D exagerado, neón,
personas, rostros, monedas, dinero volando, casino, ruido visual, texto
centrado, composición vacía, plano, sin profundidad
```

---

## Si quieres aún más presencia (opcional)

Añade al final del prompt que uses:

> *"diseño editorial de alta gama, iluminación de estudio desde la esquina
> superior izquierda, sombra suave proyectada bajo el número, acabado de
> impresión mate con relieve"*

Eso añade calidad percibida **sin** añadir elementos nuevos — la clave es
subir el acabado, no la cantidad.

---

## Cómo subir cada imagen

Panel admin → **Banners** → Nuevo banner:

| Campo | Imagen |
|---|---|
| Imagen escritorio | la **16:9** |
| Imagen móvil | la **4:5** |
| Título | "Promo 15 créditos por S/ 1" |

---

## Cómo validar el resultado

| Criterio | Comprobación |
|---|---|
| **Prueba del segundo** | Tápalo, mira 1 s → solo debes recordar "15" y "S/ 1" |
| **Riqueza** | ¿Tiene profundidad (fondo con luz, número destacado, texto separado)? |
| **3+1** | Máximo 3 elementos y 1 textura. ¿Hay algo decorativo suelto? Sobra |
| **Legible en miniatura** | Al 25% el "15" debe seguir leyéndose |
| **No parece plantilla** | ¿Tiene asimetría, luz o acabado propio? |
| **2 acentos** | Solo ámbar. Si hay un tercer color, sobra |

Si falla 2 o más, pide otra versión.
