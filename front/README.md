# StudyFlow AI: front

Interfaz web de StudyFlow AI hecha con React, TypeScript y Vite. Es la versión final del diseño (`docs/prototipo/studyflow_prototipo_v2.html`).

**Estado actual: conectado a la API.** Por defecto habla con FastAPI en `http://localhost:8000` (`src/api/real.ts`). Con `VITE_API_MODO=simulada` usa el cliente simulado (`src/api/simulada.ts`), útil para trabajar solo el diseño sin levantar el back.

## Requisitos

- Node.js 18 o superior y npm.

## Comandos

```bash
cd front
npm install
npm run dev        # servidor de desarrollo en http://localhost:5173
npm run build      # revisa los tipos y genera dist/
npm run preview    # sirve el build
```

El puerto 5173 es el que la API acepta por defecto en `STUDYFLOW_CORS`.

## Cómo correrlo con la API

En una terminal, desde la raíz del repo (el primer arranque tarda por TensorFlow):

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
    │   ├── Calificacion.tsx        # Ya quedó, estrellas y la pregunta de modificar si la calificación es mala
    │   ├── Tema.tsx                # interruptor de modo claro y oscuro
    │   └── Avisos.tsx              # avisos flotantes y ventana de confirmación
    └── utils/
        ├── fechas.ts             # fechas y horas
        ├── formulario.ts         # validación del formulario y conversión desde y hacia PlanEntrada
        ├── pendiente.ts          # confirmación pendiente guardada en el navegador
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

## Correspondencia con la API

| Acción en la interfaz | Ruta |
|---|---|
| Al abrir la página (si hay identificador guardado) | `GET /estado` |
| Generar mi horario | `POST /estudiantes` (solo la primera vez) y `POST /plan`; si responde `confirmar_reemplazo` se pide confirmación y se reenvía con `reemplazar: true` |
| Mensaje en el chat u opción de una decisión | `POST /mensaje` |
| Aplicar cambios o Descartar | `POST /confirmacion` |
| Arrastrar a un día y hora, o mover desde el menú | `POST /sesiones/mover` (con `hora_origen` y `hora_inicio`: solo se mueve ese bloque; al soltar sobre el encabezado del día se envía sin `hora_inicio` y va al inicio, a la mitad o al final del día según el tercio de la ventana de la actividad) |
| Botón *Eliminar horario* (abajo a la derecha del calendario, con confirmación) | `DELETE /plan`; después el formulario queda vacío y sin horario, con el mismo identificador |
| Soltar una sesión encima de otra | `POST /sesiones/intercambiar` |
| Botón "✕ No" o "No la hice" | `POST /sesiones/no-hecha`, una llamada por cada sesión del bloque que ya empezó |
| Elegir las estrellas después de *Ya quedó* | `POST /retroalimentacion` con `estrellas` de 1 a 5 |

## Cosas que la API define y la interfaz respeta

- **Identificador:** se crea la primera vez que se genera un plan y se guarda en `localStorage`. Un 404 lo borra y muestra un aviso.
- **Horas:** la API devuelve `HH:MM:SS`; `real.ts` las recorta a `HH:MM` al recibirlas.
- **No la hice:** la API solo lo acepta para sesiones que ya empezaron, así que el botón solo aparece en esas.
- **Primer plan que no cabe:** `/estado` no trae plan, solo la decisión. El asistente se abre con las opciones y el horario aparece al resolverla.
- **Confirmación pendiente:** `/estado` no la expone; el texto se guarda en el navegador por 30 minutos y se recupera al recargar.
- **`texto_horario`:** el horario narrado por el redactor se muestra en el chat al consultar, crear el plan o aplicar un cambio del chat. Se apaga con `MOSTRAR_TEXTO_HORARIO` en `App.tsx`.
- **Tolerancia:** si el plan no cabe por poco, la API lo crea igual y manda un aviso por cada actividad con horas sin asignar; el front no calcula nada, muestra el aviso y el recuadro *Sin asignar*. El botón *Ejemplo con margen* del paso 1 arma un caso así para probarlo.
- **Entregas urgentes:** una entrega con 1 o 2 días con tiempo de estudio se acepta con un aviso y queda en los primeros días. El front solo exige un día con disponibilidad antes de la entrega. El botón *Ejemplo urgente* del paso 1 arma un caso así.
- **Límites:** 10 cambios por minuto y por estudiante (429) y 20 identificadores nuevos por IP y hora.
