# StudyFlow AI: front

Interfaz web de StudyFlow AI hecha con React, TypeScript y Vite. Es la versión final del diseño (`docs/prototipo/studyflow_prototipo_v2.html`).

**Estado actual: conectado a la API.** Por defecto habla con FastAPI en `http://localhost:8000` (`src/api/real.ts`). Con `VITE_API_MODO=simulada` usa el cliente simulado (`src/api/simulada.ts`), útil para trabajar solo el diseño sin levantar el back. En Docker se compila con `VITE_API_URL=/`: la API sirve la página y el front le habla en la misma dirección (ver *Con Docker* en el README principal).

## Requisitos

- Node.js 18 o superior y npm.

## Comandos

```bash
cd front
npm install
npm run dev        # servidor de desarrollo en http://localhost:5173
npm run build      # revisa los tipos y genera dist/
npm run preview    # sirve el build
npm run test:e2e   # prueba de humo con Playwright (la primera vez: npx playwright install chromium)
```

El puerto 5173 es el que la API acepta por defecto en `STUDYFLOW_CORS`.

## Cómo correrlo con la API

En una terminal, desde la raíz del repo:

```bash
uv run uvicorn studyflow.api:app --reload
```

En otra, desde `front/`:

```bash
npm install
npm run dev
```

Abre `http://localhost:5173`. Para cambiar la dirección de la API o usar el modo simulado, copia `.env.example` como `.env.local`.

## Estructura

```
front/
├── index.html
├── playwright.config.ts          # prueba de humo: levanta Vite con el cliente simulado en el puerto 5174
├── e2e/humo.spec.ts              # las 7 pruebas de humo
├── public/logo.png               # ícono de la pestaña
└── src/
    ├── main.tsx                  # punto de entrada
    ├── App.tsx                   # estado de la página y llamadas a la API
    ├── styles.css                # estilos del prototipo; colores en variables, con su versión oscura
    ├── assets/logo.png           # logo del proyecto
    ├── api/
    │   ├── tipos.ts              # tipos que reflejan los modelos de la API y el contrato ClienteApi
    │   ├── real.ts               # cliente real: fetch, X-Estudiante-Id y errores 404, 422 y 429
    │   ├── simulada.ts           # cliente simulado (solo diseño)
    │   └── index.ts              # elige el cliente según VITE_API_MODO
    ├── components/
    │   ├── PasoDisponibilidad.tsx  # paso 1: rango de fechas, días y franjas
    │   ├── PasoActividades.tsx     # paso 2: actividades y botón de generar
    │   ├── PasoHorario.tsx         # paso 3: avisos, indicadores, calendario y menú de cada sesión
    │   ├── Asistente.tsx           # chat a la derecha y botón flotante
    │   ├── Avance.tsx              # tarjeta Tu avance: horas hechas por actividad, por confirmar, entrega y racha
    │   ├── OtroDispositivo.tsx     # enlace para seguir el horario en otro dispositivo, con Copiar
    │   ├── Calificacion.tsx        # Ya quedó, estrellas y la pregunta de modificar si la calificación es mala
    │   ├── HorarioImprimible.tsx   # el horario con el diseño de la página para guardarlo como PDF
    │   ├── AvisoPrivacidad.tsx     # banner de privacidad con "Estoy de acuerdo" y el texto completo
    │   ├── Tema.tsx                # interruptor de modo claro y oscuro
    │   └── Avisos.tsx              # avisos flotantes y ventana de confirmación
    └── utils/
        ├── fechas.ts             # fechas y horas
        ├── formulario.ts         # validación del formulario y conversión desde y hacia PlanEntrada
        ├── pendiente.ts          # confirmación pendiente guardada en el navegador
        ├── enlace.ts             # enlace ?id= de otro dispositivo: armarlo, leerlo y quitarlo de la dirección
        ├── ics.ts                # archivo de calendario (.ics) con las sesiones y las entregas
        └── horario.ts            # huecos libres y reglas del calendario (la API valida de nuevo)
```

## Modo claro y oscuro

La página arranca en modo claro. El interruptor de arriba a la izquierda, junto al logo, la pasa a oscuro y de vuelta.

- **Cómo funciona:** todos los colores de `styles.css` son variables definidas en `:root`. El modo oscuro solo las redefine en `:root[data-tema="oscuro"]`; las reglas de cada componente no cambian. Para agregar un color nuevo, se declara en los dos bloques.
- **Qué cambia:** fondos, superficies (tarjetas, campos, botones y ventanas), bordes, textos y los tonos suaves (celeste, crema y durazno), que pasan a una versión oscura del mismo color para que el texto claro se lea. El azul y el coral son iguales en los dos modos.
- **Calendario:** el tiempo libre tiene su propia variable (`--disp`): blanco sobre gris en claro y gris claro sobre casi negro en oscuro, para que se vea dónde hay disponibilidad. No es azul, para no confundirlo con las sesiones celestes.
- **Se recuerda:** la elección se guarda en el navegador (`localStorage`, clave `studyflow-tema`) y se aplica en `main.tsx` antes de pintar, así que al recargar no parpadea en claro. Si el navegador no deja guardar, el tema dura hasta recargar.
- **Controles del navegador:** con `color-scheme`, los selectores de fecha y los desplegables también se ven oscuros.

## Calificación del horario

Debajo del calendario hay una tarjeta con cinco pasos (`Calificacion.tsx`), que se reinicia con cada plan nuevo:

| Paso | Qué muestra |
|---|---|
| Inicio | *¿Terminaste de ajustar tu horario?* y el botón **Ya quedó** |
| Estrellas | Cinco estrellas vacías: se rellenan hasta donde está el mouse (o el foco del teclado) y un clic guarda la calificación al instante. Solo enteros |
| Modificar | Con 1 o 2 estrellas (`MALA = 2`): *¿Deseas modificar algo?* con *No* y *Sí, modificar* |
| Ajustando | Con *Sí*, se abre el asistente y la tarjeta pide pulsar **Ya quedó** al terminar; entonces vuelven las estrellas |
| Gracias | La calificación dada, en estrellas pequeñas, y *Cambiar calificación* |

La calificación se guarda apenas se elige, así no se pierde si el estudiante se va sin responder. Como es una por plan, la que da después de modificar reemplaza a la anterior. Al recargar, `GET /estado` trae `calificacion` y la tarjeta empieza en *Gracias*. El color de las estrellas es la variable `--estrella`, con su versión oscura.

No se usan carpetas llamadas `lib`, `build` ni `dist` dentro de `src`, porque el `.gitignore` de la raíz las ignora.

## Sesiones hechas y avance

- **En el calendario:** una sesión que ya empezó muestra **✓ Sí** y **✕ No**. *Sí* la marca como hecha de una vez (no hay ventana de confirmación porque no cambia el horario). Un bloque hecho queda atenuado con un check verde (clase `hecha`) y **↺** lo desmarca. Las sesiones cortas no tienen espacio para los botones: se marcan desde su menú (*✓ La hice* o *Desmarcar como hecha*).
- **Bloques y sesiones:** la API marca sesiones, y un bloque del calendario puede tener varias. El front marca, una por una, las sesiones del bloque que ya empezaron; el bloque cuenta como hecho cuando todas ellas lo están (`bloqueHecho` en `utils/horario.ts`).
- **Tu avance** (`Avance.tsx`, debajo del calendario): por actividad, las horas hechas sobre las del plan (*3 h / 4 h hechas*, en verde con *✓ Completa* al llegar), cuántas sesiones ya empezaron sin confirmar, la entrega (*en 3 días*) y la racha *🔥 N días seguidos* con al menos una sesión hecha. La racha cuenta hacia atrás desde hoy, o desde ayer si hoy todavía no marca nada, así no se rompe en la mañana. No sale en el PDF.

## Deshacer el último cambio

Después de cualquier cambio aplicado (del chat o del calendario), `GET /estado` trae `deshacer` con el mensaje de ese cambio. Mientras lo traiga, arriba a la izquierda del calendario, debajo de las indicaciones, aparece un botón cuadrado azul con la flecha circular (un SVG dentro del botón, así no depende de ninguna fuente). Al pasar el mouse dice qué cambio deshace; al pulsarlo, una ventana lo muestra y pide confirmar, y `POST /deshacer` vuelve exactamente a como estaba. Solo un nivel: después de deshacer el botón desaparece. Si había una confirmación esperando en el chat, se descarta (la API también la borra). El cliente simulado guarda la misma copia antes de cada cambio para que el botón se pueda probar sin el back.

## La conversación del asistente

Cada mensaje del chat viaja con los últimos 7 mensajes que hay en pantalla (`MAX_HISTORIAL` en `App.tsx`, cortados en 500 caracteres): los del estudiante como `estudiante` y los del asistente como `asistente`. Así el asistente entiende correcciones (*miércoles 9 perdón*) y respuestas a lo que preguntó (*3 horas*). La conversación es el mismo estado de React que pinta el chat: no se guarda en el navegador ni en el servidor, y se pierde al recargar o salir.

## Seguir en otro dispositivo

El botón *Seguir en otro dispositivo* (bajo el calendario) abre una ventana con el enlace `<dirección de la página>?id=<identificador>`, un botón *Copiar* y la advertencia de que quien tenga el enlace puede ver y cambiar el horario. Al abrir la página con `?id=` (`utils/enlace.ts`):

- El parámetro se quita de la dirección con `history.replaceState`, para que no quede a la vista ni se copie sin querer.
- Si no tiene la forma de un identificador (32 caracteres hexadecimales), se avisa y se sigue con el que había.
- Si el navegador no tenía identificador, o es el mismo, se adopta y se carga el horario.
- Si tenía otro, se pregunta: *Abrir el del enlace* (lo adopta y recarga) o *Quedarme con el actual*.

Con el cliente simulado el botón no aparece, porque no hay identificador. En local se puede probar abriendo el enlace en otro navegador del mismo computador. En la versión desplegada se probó del computador al celular.

## Aviso de privacidad

Al entrar, un banner abajo (`AvisoPrivacidad.tsx`) resume qué se guarda y por cuánto tiempo, con *Ver más* (el detalle) y **Estoy de acuerdo**. Mientras no se acepte, *Generar mi horario* no envía nada: resalta el banner y avisa. La aceptación se guarda en el navegador (`localStorage`, clave `studyflow-privacidad`, con versión: si el texto cambia, se sube la versión y se vuelve a pedir). El pie de página tiene el enlace *Aviso de privacidad* para releerlo.

## Llevarse el horario

Dos botones bajo el calendario, junto a *Eliminar horario*. Ninguno pide cuenta ni pasa por la API: usan el estado que ya tiene el front.

- **Descargar PDF** (`HorarioImprimible.tsx`): un componente que se monta fuera de `#root` con un portal, oculto en pantalla y lo único visible al imprimir (`@media print` en `styles.css`). El botón llama a `window.print()` y el estudiante elige *Guardar como PDF*; el título de la página pasa a `Horario StudyFlow <fecha>`, que es el nombre del archivo. Lleva una portada (logo, rango del plan, indicadores, una tarjeta por actividad y lo sin asignar) y una hoja A4 por semana con el mismo calendario de la página. Cada semana muestra solo las horas con sesiones, reemplaza por una franja rayada los tramos de 2 h o más sin sesiones y ajusta la escala para caber en una hoja; las semanas sin sesiones no salen. La hoja no tiene margen de página (así el navegador no agrega fecha, título ni dirección) y siempre usa los colores claros.
- **Agregar a mi calendario** (`utils/ics.ts`): arma un archivo iCalendar (RFC 5545) y lo descarga como `Horario StudyFlow <fecha>.ics`. Trae una cita por sesión desde hoy (*Estudiar: actividad*, en hora de Bogotá, con aviso 15 minutos antes) y un evento de todo el día por entrega. Cada evento tiene un identificador fijo, para que un calendario que lo reconozca lo actualice en vez de duplicarlo. Al descargarlo, una ventana explica cómo importarlo en iPhone o Mac, Google Calendar y Outlook, y recomienda un calendario aparte porque es una copia del momento.

## Correspondencia con la API

| Acción en la interfaz | Ruta |
|---|---|
| Al abrir la página (si hay identificador guardado) | `GET /estado` |
| Generar mi horario | `POST /estudiantes` (solo la primera vez) y `POST /plan`; si responde `confirmar_reemplazo` se pide confirmación y se reenvía con `reemplazar: true` |
| Mensaje en el chat u opción de una decisión | `POST /mensaje` con `texto` y `historial` (los últimos 7 mensajes del chat) |
| Aplicar cambios o Descartar | `POST /confirmacion` |
| Arrastrar a un día y hora, o mover desde el menú | `POST /sesiones/mover` (con `hora_origen` y `hora_inicio`: solo se mueve ese bloque; al soltar sobre el encabezado del día se envía sin `hora_inicio` y va al inicio, a la mitad o al final del día según el tercio de la ventana de la actividad) |
| Botón *Eliminar horario* (abajo a la derecha del calendario, con confirmación) | `DELETE /plan`; después el formulario queda vacío y sin horario, con el mismo identificador |
| Soltar una sesión encima de otra | `POST /sesiones/intercambiar` |
| Botón "✕ No" o "No la hice" | `POST /sesiones/no-hecha`, una llamada por cada sesión del bloque que ya empezó |
| Elegir las estrellas después de *Ya quedó* | `POST /retroalimentacion` con `estrellas` de 1 a 5 |
| Botón "✓ Sí" o "✓ La hice", y "↺" o "Desmarcar como hecha" | `POST /sesiones/hecha` (con `hecha: true` o `false`), una llamada por cada sesión del bloque que ya empezó |
| Abrir la página con `?id=` | Ninguna nueva: se adopta el identificador y se llama `GET /estado` |
| Botón azul de la flecha (deshacer), con confirmación | `POST /deshacer` |

## Cosas que la API define y la interfaz respeta

- **Identificador:** se crea la primera vez que se genera un plan y se guarda en `localStorage`. Un 404 lo borra y muestra un aviso.
- **Horas:** la API devuelve `HH:MM:SS`; `real.ts` las recorta a `HH:MM` al recibirlas.
- **Hecha y no la hice:** la API solo los acepta para sesiones que ya empezaron, así que los botones solo aparecen en esas. Si una sesión marcada como hecha se declara no hecha, pierde la marca.
- **Primer plan que no cabe:** `/estado` no trae plan, solo la decisión. El asistente se abre con las opciones y el horario aparece al resolverla.
- **Confirmación pendiente:** `/estado` no la expone; el texto se guarda en el navegador por 30 minutos y se recupera al recargar.
- **`texto_horario`:** en una consulta es el horario narrado por el redactor; al crear el plan o aplicar un cambio, el mensaje corto de cierre (*Este es tu horario final…*). Se muestra en el chat y se apaga con `MOSTRAR_TEXTO_HORARIO` en `App.tsx`.
- **Inactividad:** la API borra a quien no usa la página en 7 días. Si al abrir responde 404, el front avisa que el horario se eliminó por inactividad y empieza de nuevo.
- **Tolerancia:** si el plan no cabe por poco, la API lo crea igual y manda un aviso por cada actividad con horas sin asignar; el front no calcula nada, muestra el aviso y el recuadro *Sin asignar*. El botón *Ejemplo con margen* del paso 1 arma un caso así para probarlo.
- **Entregas urgentes:** una entrega con 1 o 2 días con tiempo de estudio se acepta con un aviso y queda en los primeros días. El front solo exige un día con disponibilidad antes de la entrega. El botón *Ejemplo urgente* del paso 1 arma un caso así.
- **Deshacer:** solo el último cambio; crear el plan no se deshace. El botón se muestra solo si `/estado` trae `deshacer`.
- **Límites:** 10 cambios por minuto y por estudiante (429) y 20 identificadores nuevos por IP y hora.
