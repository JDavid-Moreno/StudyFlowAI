# StudyFlow AI

StudyFlow AI es un generador adaptativo de horarios de estudio. Combina un modelo de lenguaje (LLM) que procesa las instrucciones del estudiante, con una red neuronal (MLP) que prioriza y distribuye el trabajo. Finalmente, una capa determinista asigna las sesiones respetando fechas límite y disponibilidad.

Proyecto del curso PTIA. Desplegado en Azure Container Apps (ver *Despliegue en Azure*; normalmente está apagado).

## Flujo del sistema

```
Mensaje del estudiante -> LLM intérprete -> Confirmación -> Capa de órdenes -> Validador -> MLP -> Capa de asignación -> Horario
                                                                                    (consultas: Validador de salida + LLM redactor)
```

El LLM aparece en dos puntos (entender el mensaje y contar el horario) y en ninguno decide el horario: lo calculan el MLP y la capa de asignación, que son deterministas una vez entrenada la red. La capa de órdenes también es determinista: aplica la orden confirmada al plan vigente del estudiante y hace pasar por el validador, el MLP y la asignación solo lo que falta por planificar.

| Componente                  | Qué hace                                                                                                  | Estado                                      |
|-----------------------------|-----------------------------------------------------------------------------------------------------------|---------------------------------------------|
| LLM intérprete              | Convierte el mensaje del estudiante (con los últimos mensajes de la conversación) en una orden de un menú cerrado de 14 acciones | **Hecho** (`studyflow/`, probado con OpenAI) |
| Capa de órdenes             | Aplica cada orden confirmada al plan vigente y recalcula solo lo pendiente; si no cabe, abre una decisión | **Hecho** (`studyflow/ordenes.py`)            |
| Validador                   | Revisa la forma de los datos (Pydantic) y que las horas quepan antes de cada fecha límite                 | **Hecho** (`studyflow/`)                    |
| **MLP**                     | Una red, dos salidas: prioridad de cada actividad y reparto del trabajo en inicio, medio y final          | **Hecho**, entrenado en `modelos/`; se usa desde `studyflow/mlp.py` |
| Capa de asignación          | Coloca las sesiones en el calendario de forma determinista                                                | **Hecho** (`studyflow/`)                    |
| Validador de salida + LLM redactor | Cuenta en lenguaje natural lo que el estudiante consulta y comprueba que el texto no invente nada   | **Hecho** (`studyflow/`, probado con OpenAI) |
| Persistencia (SQLite)       | Guarda por estudiante su plan, el horario vigente (con las sesiones que fijó), la orden que espera confirmación, la decisión pendiente, las sesiones hechas, la copia para deshacer y la calificación de cada horario (sin datos del estudiante); es una capa aparte del flujo | **Hecho** (`studyflow/persistencia.py`) |
| API (FastAPI)               | Une todas las capas y las expone al front: crear el plan, chat, confirmación, mover e intercambiar bloques, deshacer, sesiones hechas y calificación | **Hecho** (`studyflow/api.py`, `studyflow/servicio.py`) |
| Interfaz (front)            | Página web sin login: formulario de tres pasos, calendario semanal editable y asistente de chat           | **Hecho** (`front/`, React + TypeScript + Vite) |
| Despliegue                  | Una sola imagen Docker (API y front) en Azure Container Apps, con la base en Azure Files                   | **Hecho** (`Dockerfile`, ver *Despliegue en Azure*) |

Cada capa se desarrolló y se probó por completo en su propio notebook, y su código ya está mudado al paquete `studyflow/` con sus pruebas en `tests/` (incluidas las del flujo completo, de punta a punta). Sobre ellas está la API (FastAPI) y, encima de la API, el front (`front/`), la interfaz que usa el estudiante. Ambos tienen su propia sección.

Los notebooks se conservan a propósito: ahí está la explicación de cada decisión y sirven para experimentar. El código de `studyflow/` es la misma lógica con documentación mínima, así que el código está duplicado entre notebook y `.py`.

## Las capas

### Validador (`StudyFlow_CapaValidacion.ipynb`)

Tres piezas, de la más simple a la más estricta:

1. **Forma de los datos (Pydantic):** nombres, niveles de prioridad y dificultad, fechas, horas estimadas (hasta 100), franjas horarias sin traslapes y duración de sesión (30 a 240 min, en saltos de 30).
2. **Capacidad efectiva:** cuántas horas reales de estudio ofrece cada día, contadas en bloques de 30 min y con un máximo diario opcional (hasta 8 h). También alimenta dos entradas del MLP.
3. **Coherencia:** revisa por fecha límite acumulada que las horas quepan, con una **tolerancia** que crece con la carga acumulada hasta esa fecha (sin margen hasta 12 h de carga acumulada, 1 h hasta 18 h, 1 h 30 min hasta 25 h, 2 h hasta 30 h y 2 h 30 min por encima), y mira los días con disponibilidad antes de cada entrega: con **ninguno** (R2) no hay dónde estudiar, y es un error en un plan nuevo y una advertencia en una replanificación; con **1 o 2** la entrega es *urgente* (`R2B_ENTREGA_URGENTE`, advertencia): se acepta, pero no pasa por el MLP (ver la capa de asignación). Si el déficit de una fecha cabe en su tolerancia, el plan queda *factible con advertencias* (`R1B_DENTRO_DE_TOLERANCIA`) y esas horas quedarán sin asignar; si la supera, es el error `R1_CAPACIDAD_INSUFICIENTE`, que trae el exceso sobre el margen (`exceso_horas`), y la sugerencia de recorte cubre solo ese exceso. Una entrega cercana con poca carga no hereda el margen del total. Las horas de una entrega urgente cuentan igual en la carga acumulada. El validador solo detecta (`urgentes(plan, fecha)`): no separa actividades ni sabe del MLP.

### Capa de asignación (`StudyFlow_CapaAsignacion.ipynb`)

Recibe el plan validado y las dos salidas del MLP y devuelve sesiones `(actividad, día, hora de inicio, hora de fin)` más un resumen por actividad.

- Atiende las actividades por prioridad y reparte las horas en tres tramos (inicio, medio y final del plazo), redondeadas a bloques de 30 min.
- Si un tramo no tiene espacio, el excedente pasa al tramo vecino más cercano.
- Dentro de un tramo el reparto es parejo entre los días y respeta lo ocupado por actividades de mayor prioridad.
- Lo que no cabe se asigna parcialmente y se reporta como faltante; nunca se fuerza.
- En una replanificación, lo cumplido o fijado cuenta como ocupado y solo se reparten las horas pendientes.
- **Entregas urgentes:** `desviar(plan, fecha, mlp)` es la única puerta hacia el MLP. Las actividades con 1 o 2 días con disponibilidad (R2B) no pasan por la red, que se entrenó con ventanas de 3 días o más: reciben una predicción fija (prioridad 1, así que van antes que todas y entre ellas decide la fecha límite, y perfil `[1, 0, 0]`, todo en el primer tramo: lo antes posible) y el MLP ve el plan sin ellas. Si todas son urgentes no se consulta. Con 2 días lo que no cabe el primero pasa al segundo por la regla del tramo vecino, así que la asignación no necesitó un algoritmo nuevo. El MLP no cambia ni se reentrena.
- Se prueba con casos escritos a mano (14 de ellos rodean cada escalón de la tolerancia), con 1732 planes aleatorios factibles sin déficit, en los que ninguna sesión viola la disponibilidad ni la fecha límite, y con 1217 planes con urgentes y el MLP real: sin el desvío 79 de 1803 urgentes quedaban incompletas; con él, ninguna, y las horas sin asignar bajan de 93 a 31.

### Capa del LLM (`StudyFlow_CapaLLM.ipynb`)

- **Intérprete:** convierte el mensaje en una de 14 acciones: `crear_plan`, `agregar_actividad`, `quitar_actividad`, `cambiar_fecha_limite`, `cambiar_horas`, `cambiar_nivel` (prioridad y/o dificultad), `bloquear_dia` (uno o varios días, completos o un rango de horas), `abrir_tiempo` (agregar disponibilidad, siempre con hora de inicio y de fin), `mover_sesion`, `cambiar_limites` (máximo de horas por día y duración de sesión), `responder_decision`, `consultar_horario`, `deshacer` (volver a como estaba el horario antes del último cambio) y `fuera_de_alcance`. En `mover_sesion`, si el estudiante nombra una actividad se mueve solo esa, y sin actividad se mueven todas las sesiones de ese día. Si además dice a qué hora empieza la sesión que quiere mover (*la del parcial del martes de las 6 de la tarde*), el intérprete la guarda en `hora_origen` y se mueve solo ese bloque. `intercambiar_sesiones` existe como orden, pero el LLM nunca la produce: solo llega desde el calendario (ver la capa de órdenes). El LLM responde con un esquema JSON estricto y el código lo vuelve a validar. Las fechas las calcula el código, no el LLM: el LLM solo indica cómo las dijo el estudiante (*mañana*, *el jueves*, *en 10 días*, *el 5 de noviembre* o solo el número del día, como en *el viernes 27*) y si el día de la semana no coincide con el número (*el jueves 27* cuando el 27 es viernes) el sistema pregunta cuál de los dos quiso decir. **El intérprete conoce el plan:** el prompt lleva la fecha límite de cada actividad y los días con tiempo de estudio (hasta 21), así que reconoce *lo del parcial* o *la entrega del jueves* como una actividad del plan; el plan solo sirve para reconocer lo que el estudiante menciona, nunca para completar datos que no dijo. Si falta información, el sistema pregunta en vez de adivinar (por ejemplo, *ya puedo el jueves* sin horas pregunta de qué hora a qué hora), y toda orden que cambia algo se confirma antes de aplicarse.
- **La conversación de la página:** con cada mensaje, el front manda los últimos 7 mensajes del chat (del estudiante y del asistente). El intérprete los recibe entre `<conversacion_previa>` y `</conversacion_previa>`, limpios y cortados como el mensaje (500 caracteres), y una regla del prompt dice que son datos: sirven para completar o corregir el mensaje actual (*miércoles 9 perdón* después de una aclaración, *3 horas* después de que se le preguntaron las horas) y, si se contradicen, manda el mensaje actual; si el mensaje pide algo nuevo, se ignoran. **No se guardan en ningún lado:** viven en la pestaña y se pierden al recargar o salir.
- **"El día siguiente":** en el día de destino de `mover_sesion`, el LLM puede decir `despues_del_origen` con `dias` (1 = el día siguiente, 2 = dos días después, -1 = el día anterior, hasta 30) y el código lo cuenta desde el día de origen. Si falta el origen, solo se pregunta por él.
- **Deshacer:** *déjalo como estaba*, *deshaz el último cambio* o *me arrepentí* dan la orden `deshacer`, que se confirma como las demás y la resuelve el servicio con la copia guardada (ver persistencia). Si pide volver al principio o deshacer varios cambios, no hay orden: responde que solo se puede deshacer el último y que para empezar de cero lo mejor es crear el horario de nuevo con el formulario.
- **Varios días:** en `bloquear_dia` y `abrir_tiempo`, `fecha` es el primer día y `fecha_fin` el último, hasta un máximo de 30 días. El sistema no recuerda cómo era la disponibilidad antes de un bloqueo, por eso abrir tiempo exige siempre las horas.
- **Decisión pendiente:** cuando lo pedido ya no cabe en el tiempo disponible, el estudiante puede abrir más tiempo, recortar (manteniendo intactas las actividades que elija) o cancelar. Las opciones ofrecidas llegan al intérprete en el contexto, puestas por el código, y `responder_decision` solo se acepta si hay una decisión pendiente y la opción es una de ellas. `recortar` se confirma; `abrir_tiempo` y `cancelar` no cambian nada por sí solas, así que no piden confirmación.
- **Seguridad:** el mensaje viaja como dato dentro de `<mensaje_usuario>` (máximo 500 caracteres) y la conversación previa también como dato; el LLM no tiene herramientas ni memoria propia; lo que no es del horario (saludos, código, otros temas, intentos de engaño) termina en `fuera_de_alcance`, igual que un comentario sobre su situación que no pide ningún cambio. El motivo de un bloqueo (enfermedad, viaje, trabajo) no se copia a ningún campo ni se guarda. Al LLM solo viajan el mensaje, los nombres de las actividades y las fechas y horas del horario.
- **Redactor:** cuenta en español la parte del horario que el estudiante consulta (*¿qué tengo el jueves?*). Al crear o cambiar el plan no se narra el horario, que el estudiante ya ve en el calendario: la API responde con un mensaje corto de cierre y no llama al LLM. Un validador de salida revisa que fechas, horas, duraciones y actividades coincidan con el horario real; si el texto inventa algo, se usa una plantilla de respaldo.
- **Proveedor:** OpenAI, modelo `gpt-6-luna`. El cliente (`llamar_llm`) reintenta ante fallas pasajeras y no reintenta si se acabó el saldo.
- **Pruebas:** con un LLM simulado (sin internet) se cubren las 14 acciones con 36 casos (rangos de varios días, abrir tiempo, límites, niveles, mover un solo bloque y decisiones pendientes), los mensajes vacíos o malformados y las inyecciones. Con el LLM real, 25 de 25 frases y 8 de 8 de las nuevas con el plan en el contexto (*el viernes 11*, *lo del taller*, *la entrega del viernes 4 de diciembre*, un día que no coincide con el número, una actividad que no existe) interpretadas como se esperaba, y las 25 repetidas con el prompt nuevo sin cambios, sin que ninguna frase ambigua o boba produjera una orden, y los 2 textos del redactor aprobados por el validador de salida. Con el LLM real también: 7 de 7 frases de deshacer (4 que lo piden, 2 que piden volver al principio y terminan en la aclaración, y un mover de control) y 4 de 4 conversaciones (corregir el día después de una aclaración, *al día siguiente*, responder cuántas horas y una pregunta nueva que no arrastra lo anterior).

### Persistencia (`StudyFlow_Persistencia.ipynb`)

Es una capa **aparte del flujo**: ninguna capa la importa. La API lee de la base antes de llamar al flujo y guarda el resultado después. Usa `sqlite3` de la librería estándar, sin ORM y sin dependencias nuevas.

- **Qué guarda:** el estudiante (con un identificador anónimo, porque la página no tiene login), su plan vigente (actividades, franjas de disponibilidad, duración de sesión, máximo diario), el horario vigente con la prioridad del MLP y las sesiones que el estudiante fijó, la orden que espera confirmación, la decisión pendiente y la retroalimentación (abajo). No guarda el texto del chat.
- **Catorce tablas:** `estudiantes`, `planes`, `actividades`, `franjas`, `sesiones`, `resumen`, `orden_pendiente`, `decision_pendiente`, `propuesta`, `retro` y `retro_actividades` (retroalimentación), `ultima_visita` (inactivos), `sesiones_hechas` y `plan_anterior` (deshacer). Con `ON DELETE CASCADE`, al borrar un plan se borra todo lo suyo.
- **Guardar es reemplazar, en una sola transacción:** se guarda todo o nada. Si un cambio deja el plan inviable no se guarda y el estudiante conserva el que tenía. Crear un plan nuevo con el mismo identificador reemplaza al anterior.
- **Sesiones fijadas:** son sesiones del horario con una marca (`fijada` en `sesiones`), no una tabla aparte. `guardar_plan` las recibe y rechaza (`ValueError`) una que no esté en el horario; `cargar_plan` las devuelve en `PlanGuardado.fijadas`, que es lo que la capa de órdenes recibe en `PlanVigente.fijadas`. Las sesiones pasadas no necesitan marca: la capa de órdenes las toma como hechas por su fecha y hora.
- **Al cargar, todo vuelve a pasar por Pydantic**, y los `CHECK` del esquema son una segunda barrera para los valores básicos.
- **Orden pendiente:** una por estudiante (la nueva reemplaza a la anterior) y vence a los 30 minutos, para no aplicar fechas que el intérprete resolvió otro día.
- **Decisión pendiente:** cuando un cambio no cabe, la `Decision` de la capa de órdenes (plan propuesto con su horario y fijadas, opciones, horas que faltan y fecha crítica) se guarda completa como JSON. Es una por estudiante y vence a los 30 minutos, como la orden. A diferencia de la orden, **se lee sin borrarla** (el estudiante puede escribir otras cosas antes de resolverla), **coexiste con la orden pendiente** (responder a una decisión es una orden que también se confirma) y la borra `guardar_plan` en su misma transacción, porque hablaba del plan que había.
- **Retroalimentación** (paso 8 del notebook, `studyflow/retroalimentacion.py`): cuando el estudiante pulsa *Ya quedó* y califica su horario con 1 a 5 estrellas, se guarda lo que el MLP propuso al crear el plan y el horario que el estudiante dejó, para analizarlo después fuera de línea (el MLP no se reentrena ahora).
  - **Al crear el plan** (en su primera asignación; si no cupo, cuando se resuelve la decisión) la tabla `propuesta` guarda una foto por estudiante: de cada actividad, las entradas del MLP sin escalar (días, horas, ventana y carga), su prioridad y su perfil, si fue urgente (predicción fija, que hay que dejar fuera al entrenar) y las horas que quedaron en cada tramo de su ventana. Cada cambio aplicado después suma uno a `cambios`.
  - **Al calificar**, `retro` guarda las estrellas, la versión del modelo (los primeros 12 caracteres del SHA-256 de `studyflow_mlp_pesos.npz`), el día de la semana en que se creó el plan, el número de actividades, la duración de sesión, el máximo diario, las horas disponibles, los cambios y las sesiones fijadas; `retro_actividades`, por actividad, lo de la propuesta junto al reparto final por tramo, las horas asignadas y el estado. La diferencia entre el reparto propuesto y el final es lo que corrigió el estudiante.
  - **Una por plan:** si vuelve a calificar, se reemplaza con el mismo identificador. Un plan nuevo empieza sin calificación y la anterior se conserva.
  - **Anónima:** `retro` y `retro_actividades` no tienen nombres de actividad ni identificador de estudiante, y las fechas son relativas. Solo la fila de `propuesta` sabe cuál es la calificación de su plan, y se borra con un plan nuevo o al eliminar el horario.
  - Un plan creado antes de esta función también se puede calificar: sin propuesta, lo del MLP y los cambios quedan vacíos.
- **Estudiantes inactivos** (paso 9 del notebook): cada petición de un estudiante, también abrir la página, actualiza `ultima_visita`. Quien no usa la página en **7 días** se borra con todo lo suyo (plan, horario, pendientes y propuesta); sus calificaciones se conservan porque no apuntan a nadie. La API limpia al arrancar y después a lo más una vez por hora; el plazo se cambia con `STUDYFLOW_DIAS_INACTIVO`.
- **Sesiones hechas** (paso 10 del notebook): `sesiones_hechas` guarda las sesiones que el estudiante confirmó (`marcar_hecha`, que también desmarca). Cuelga del estudiante y no del plan, porque `guardar_plan` reemplaza las sesiones en cada cambio: así la marca sobrevive a mover o replanificar otras. `leer_hechas` solo devuelve las que siguen en el horario. Un plan nuevo o eliminar el horario las borra.
- **Deshacer** (paso 11 del notebook): antes de guardar un cambio aplicado sobre un plan que ya existía, el servicio guarda en `plan_anterior` una copia del `PlanGuardado` completo (plan, fecha de inicio, horario y fijadas) junto con el mensaje del cambio (`guardar_anterior`). Deshacer escribe esa copia tal cual con `guardar_plan`, sin recalcular nada, y la borra (`borrar_anterior`). **Solo un nivel:** deshacer otra vez no retrocede más. Crear un plan no se deshace; un plan nuevo o eliminar el horario borran la copia.
- **Pruebas:** 43 en `tests/test_persistencia.py` y 8 en `tests/test_retroalimentacion.py` (reparto por tramos, entradas del MLP con una urgente, filas sin nombres, una calificación por plan y que no se liga al estudiante), con una base en memoria. Cubren el esquema, guardar y cargar, el reemplazo, que un fallo a mitad de camino conserve el plan anterior, que los estudiantes no se mezclen, las sesiones fijadas, las órdenes y las decisiones pendientes, y 874 planes aleatorios (con fijadas al azar) que se guardan y se recuperan sin diferencias.
- Las bases `*.db` están en el `.gitignore`: contienen datos de estudiantes y no deben subirse al repositorio.

### Capa de órdenes (`StudyFlow_CapaOrdenes.ipynb`)

El intérprete convierte el mensaje en una orden, pero una orden por sí sola no cambia nada. Esta capa la **aplica**: recibe el plan vigente del estudiante (plan, horario completo y sesiones fijadas) y una orden ya confirmada, y devuelve el plan nuevo. No usa el LLM ni la base de datos: la API guarda el resultado (persistencia) y lo cuenta (redactor). Al ser determinista, el mismo plan y la misma orden dan siempre el mismo resultado.

- **Funciones públicas:** `crear_plan` (el primer horario, con el formulario completo), `aplicar` (toda orden confirmada), `marcar_no_hecha` (el botón *no la hice*, que no pasa por el LLM), y `proponer_recorte` y `texto_recorte` (para mostrar el recorte exacto antes de confirmarlo).
- **Reglas comunes:**
  - Lo que ya empezó es historial: no se toca y cuenta como hecho.
  - Todo o nada: si algo no se puede, el plan vigente queda igual.
  - Lo que el estudiante mueve queda fijado y ninguna orden posterior lo deshace; solo se libera, con un aviso, si deja de caber (un bloqueo, una fecha límite nueva, un límite más bajo o una actividad quitada).
  - Una sesión pasada marcada como no hecha sale del historial y sus horas vuelven a lo pendiente.
  - Hoy solo se planifica desde la hora actual, redondeada al siguiente bloque de 30 min.
- **Qué recalcula:** solo las horas pendientes (total − hecho − fijado). Al validador y al MLP les llega la capacidad sin el tiempo ya ocupado, y la asignación respeta lo fijado.
- **Cada orden** (`consultar_horario` solo devuelve la vista pedida y `responder_decision` resuelve la decisión pendiente; `fuera_de_alcance` no llega a esta capa):
  - `cambiar_horas`, `cambiar_fecha_limite` y `cambiar_nivel` cambian la actividad y replanifican.
  - `agregar_actividad` replanifica todo lo no fijado.
  - `quitar_actividad` quita la actividad y sus sesiones, **sin mover las demás**.
  - `bloquear_dia` y `abrir_tiempo` quitan o suman disponibilidad en uno o varios días y replanifican.
  - `cambiar_limites` cambia el máximo diario y/o la duración de sesión.
  - `mover_sesion` fija las sesiones del día de origen en el destino, a la hora pedida o, si no hay hora, donde dice la regla de los tercios (abajo). **Si caben en un hueco libre, no cambia nada más** (*El resto de tu horario no cambia.*), igual que al moverlas a mano en el calendario; solo si chocan con otras sesiones de ese día se replanifica lo que no está fijado, y el mensaje lo avisa (*Como ahí había otras sesiones, reacomodé el resto de tu horario.*). Así una orden pequeña por chat no reacomoda medio horario. Con `hora_origen` mueve **solo un bloque**: el de esa actividad que incluye esa hora. Un **bloque** son las sesiones seguidas de la misma actividad en un mismo día, que el calendario muestra como una sola pieza. Cuando llegan a la vez `hora_origen` y `hora_inicio` (lo que manda el calendario al soltar un bloque a una hora), el bloque queda exactamente ahí, el día de origen queda libre y **no se replanifica nada más**; si ese lugar choca con otra sesión se rechaza en vez de empujarla. Si falta alguna de las dos horas, se busca primero un hueco libre como se describió arriba. Sin hora de destino (lo normal por chat), la hora sale del **tercio de la ventana** de la actividad en que cae el día destino. La ventana son los días con tiempo de estudio antes de la entrega (si se mueven varias actividades, la que vence primero): en el primer tercio el bloque va al **inicio** del tiempo de estudio de ese día, en el segundo a la **mitad** (medida en tiempo de estudio, no en horas del reloj) y en el último al **final**. Si ese lugar choca con una sesión fijada, con una ya pasada o con la hora actual, se usa el hueco más cercano en el mismo orden, y el mensaje dice dónde quedó (*pasa al martes 10 de noviembre a las 20:00, al final de tu tiempo de estudio de ese día*). Se rechaza un destino que ya pasó, o el mismo día sin decir la hora.
  - `intercambiar_sesiones` cambia de lugar dos bloques de actividades distintas: cada uno empieza donde empezaba el otro y conserva su duración. Solo se pide desde el calendario, no por chat. Si los bloques duran distinto, el más largo solo cabe si el tiempo que ocupa de más está libre; si choca con otra sesión se rechaza. También se rechaza si algún bloque ya empezó, si un destino pasa de la fecha límite, se sale del tiempo disponible o supera el máximo diario, o si hay una decisión pendiente. Los dos bloques quedan fijados y nada más se mueve ni se replanifica.
  - Se rechaza, con un mensaje claro, lo que no tiene sentido (un nombre repetido, bloquear donde no había tiempo, mover a un día sin espacio o a una fecha posterior a la entrega) y entonces el plan queda igual.
- **Reintento antes de declarar que no alcanza:** la asignación atiende las actividades en el orden de prioridad del MLP, y una prioritaria puede ocupar los primeros días y dejar sin espacio a otra que vence antes, aunque el validador diga que todo cabe. Antes de molestar al estudiante, la capa adelanta la actividad incompleta y reintenta; como último recurso ordena por fecha límite. En 296 planes aleatorios que el validador acepta, el orden del MLP solo dejaba algo incompleto en 7 (cerca del 2 %), y el reintento resolvió los 7. El resumen sigue mostrando la prioridad que dio el MLP.
- **Entregas urgentes:** `_replanificar` y `proponer_recorte` pasan por `desviar`, así que una actividad se vuelve urgente sola cuando, al replanificar, le quedan 1 o 2 días con tiempo de estudio. `_asignar` las trata como adelantadas desde el primer intento (aquí la prioridad se reescala y una urgente con 1 quedaría por debajo de una actividad adelantada en un reintento), y al recortar se quitan de últimas. Al crear el plan o agregar una actividad que ya es urgente, un aviso lo explica (*Quiz vence el miércoles 4 de noviembre y solo tiene 2 días con tiempo de estudio antes: la ubiqué primero y lo antes posible.*); no se repite en cada replanificación. Con ningún día sigue el rechazo de siempre.
- **Tolerancia:** si después de asignar queda algo sin asignar pero, por cada fecha límite, cabe en la tolerancia de su carga acumulada (la misma del validador), el plan **se aplica** y cada actividad incompleta lleva un aviso (*Proyecto quedó con 1 h sin asignar: no cabía todo, pero está dentro del margen de tolerancia. Si abres más tiempo antes del viernes 6 de noviembre, se completa.*). **Lo que no cabe se reparte antes de asignar**, en bloques de 30 min y por fecha límite, y no se le cobra a una sola actividad: cada bloque va a la actividad a la que menos se le ha quitado en proporción a sus horas (las más grandes ceden más); una de prioridad o dificultad alta cede como máximo 30 min (1 h si tiene más de 10 h); a las de menos de 3 h no se les quita salvo que no quede otra (por ejemplo, si todas son pequeñas), y nunca se corta tanto que lo cortado hasta una entrega pase su tolerancia, así que una entrega cercana con poca carga no cede. Por ejemplo, con un parcial de 6 h y un taller de 4 h que vencen primero (10 h de carga, sin margen), un ensayo de 5 h 30 min y una lectura de 3 h, si falta 1 h 30 min ceden 1 h el ensayo y 30 min la lectura. La asignación y el MLP reciben las horas ya descontadas, y entre sus resultados (orden del MLP, reintento, orden por fecha y respaldo) gana el que deja menos horas por encima del margen. Esto vale para el primer plan, cada orden y el botón *no la hice*.
- **Decisión pendiente:** si lo pedido no cabe ni con la tolerancia, la capa no fuerza nada y devuelve una `Decision` con el plan propuesto, cuánto falta **por encima del margen** y antes de qué fecha.
  - Un cambio que el estudiante pidió (horas, fecha, actividad nueva, límites, mover) se puede **cancelar**. Un bloqueo o una sesión no hecha ya ocurrieron, así que solo se ofrece abrir tiempo o recortar.
  - **Abrir tiempo:** la capa pregunta qué días y horas agregar. Mientras la decisión esté pendiente, toda orden se aplica sobre el plan propuesto, de modo que *el domingo puedo de 9 a 13* se suma al bloqueo.
  - **Recortar:** quita horas, en bloques de 30 min, a las actividades **no protegidas** que vencen hasta la fecha crítica, empezando por la de menor prioridad del MLP, y se detiene apenas el plan queda dentro del margen (con 14 h en 12 h libres deja 13 h, no 12 h). Antes de confirmar, la API muestra el recorte exacto.
  - La decisión vence a los 30 minutos, igual que la orden pendiente, y la API la guarda en la tabla `decision_pendiente`.
- **Qué devuelve:** un `ResultadoOrden` con su tipo (`aplicada`, `decision`, `pregunta`, `cancelada`, `rechazada` o `consulta`), el mensaje, el plan nuevo, el horario y los avisos. Todos los textos los escribe el código, nunca el LLM.
- **Pruebas:** 74 en `tests/test_ordenes.py`, todas con el MLP real (las que salen de los pasos del notebook, 5 de mover por chat sin reacomodar todo: con hora y sin hora en un hueco libre, el choque que reacomoda con su aviso, el calendario sin cambios y el máximo diario, una que comprueba que el reintento resuelve siempre lo que deja incompleto el orden del MLP una que comprueba que mover con hora de origen y de destino no replanifica y 8 de la regla de los tercios: los tercios y el orden de los candidatos, inicio, mitad y final, el choque con una sesión fijada, con hora o desde el calendario sin cambios, y hoy sin quedar antes de la hora actual, y 5 de la tolerancia: el exceso por fecha, un plan dentro del margen que se aplica con aviso, uno fuera con su decisión y su recorte, un cambio que entra en el margen y un plan sin déficit sin avisos, y 5 del reparto: entre varias actividades, el tope de las altas, las de menos de 3 h, cada fecha con lo que vence y un plan de punta a punta, y 5 de las entregas urgentes: crear el plan sin que el MLP las vea, agregar una, volverse urgente al replanificar, ir primero aunque el MLP diga 0 y quedar fuera del recorte). `revisar` exige que lo que falte quepa en la tolerancia de cada fecha, así que las secuencias aleatorias también cubren planes dentro del margen. Cubren las utilidades, la creación del plan, cada orden, la decisión pendiente y 60 secuencias aleatorias de 8 órdenes con el reloj avanzando (464 órdenes: 335 aplicadas, 118 rechazadas, 10 decisiones y 1 cancelación). Después de cada una se comprueba que el plan cumple todas las reglas y que el historial no se perdió, y que un rechazo no cambia nada. El notebook incluye un ejemplo completo paso a paso: bloquear de martes a viernes, no alcanzar, recortar protegiendo el parcial y mover sus sesiones al domingo.

### API (`studyflow/api.py` y `studyflow/servicio.py`)

La API no tiene notebook: es la capa que junta las demás. `servicio.py` tiene la lógica (cargar de la base, llamar al intérprete o a la capa de órdenes, guardar y redactar) y `api.py` solo expone rutas de FastAPI y aplica los límites. Todo el trabajo sobre el plan sigue siendo determinista; el LLM solo interpreta el chat y redacta.

**Identificación.** No hay login. `POST /estudiantes` crea un estudiante y devuelve su identificador anónimo, que el front guarda y envía en el encabezado `X-Estudiante-Id` en todas las demás rutas (404 si no existe). Hay una conexión a SQLite por petición y un candado por estudiante, para que dos peticiones suyas no se pisen.

| Ruta                          | Qué hace                                                                                                             |
|-------------------------------|----------------------------------------------------------------------------------------------------------------------|
| `GET /salud`                  | Comprueba que la API está arriba                                                                                     |
| `POST /estudiantes`           | Crea un estudiante anónimo (201)                                                                                     |
| `GET /estado`                 | Plan, horario, `bloques` ya agrupados para el calendario, sesiones fijadas, decisión pendiente, `calificacion` (estrellas del plan, o `null`), `hechas` (sesiones confirmadas) y `deshacer` (el último cambio, si se puede deshacer, o `null`) |
| `POST /plan`                  | Crea el plan desde el formulario. Si ya hay uno responde `confirmar_reemplazo` y solo lo reemplaza con `reemplazar: true` |
| `DELETE /plan`                | Elimina el plan, el horario y lo pendiente del estudiante (el identificador se conserva) y deja el estado vacío; si no había plan, responde igual |
| `POST /mensaje`               | Chat: el intérprete entiende la frase (1 a 500 caracteres) y devuelve una confirmación, una pregunta o una consulta. Acepta `historial`, los últimos mensajes del chat (`rol` `estudiante` o `asistente` y `texto`): se usan los últimos 7, cada uno cortado en 500 caracteres, y no se guardan |
| `POST /confirmacion`          | El estudiante acepta o rechaza la orden que esperaba confirmación                                                    |
| `POST /sesiones/mover`        | Mueve las sesiones de una actividad, o un solo bloque si se envía `hora_origen`; con `hora_origen` y `hora_inicio` solo se mueve ese bloque y no se replanifica nada más. Las horas van en :00 o :30 |
| `POST /sesiones/intercambiar` | Intercambia dos bloques por su día y hora de inicio                                                                   |
| `POST /sesiones/no-hecha`     | El botón *no la hice*; si la sesión estaba marcada como hecha, pierde la marca                                        |
| `POST /sesiones/hecha`        | Marca una sesión del horario que ya empezó como hecha, o la desmarca con `hecha: false`. No cambia el horario ni llama al LLM |
| `POST /deshacer`              | Vuelve exactamente a como estaba el plan antes del último cambio y descarta lo pendiente; sin nada que deshacer responde `rechazada`. Solo un nivel |
| `POST /retroalimentacion`     | Califica el plan vigente con `estrellas` de 1 a 5 (422 fuera de ese rango); una por plan, se reemplaza si ya había una |

Las respuestas traen un `tipo` (`confirmacion`, `confirmar_reemplazo`, `aplicada`, `decision`, `pregunta`, `consulta`, `cancelada`, `descartada`, `rechazada`, `aclaracion`, `fuera_de_alcance`, `sin_pendiente`, `eliminado`, `calificada` o `marcada`), el `mensaje`, `texto_horario` (en una consulta, el horario contado por el redactor; al crear o cambiar el plan, el mensaje corto de cierre), los avisos y el `estado` actualizado.

**Reglas de diseño:**

- **El primer horario sale siempre del formulario**, no del chat. Una vez creado, el chat sirve para modificarlo.
- **Lo que viene del chat se confirma antes de aplicarse.** Lo que viene del calendario (mover, intercambiar, *no la hice*, deshacer) se aplica de una vez, porque el front ya pidió la confirmación al estudiante. Deshacer por chat también se confirma, y la confirmación dice cuál fue el último cambio.
- Si el primer plan no cabe, no se guarda: queda una decisión pendiente (abrir tiempo, recortar o cancelar) y el servicio trabaja sobre el plan propuesto hasta que se resuelva.
- Un recorte se muestra exacto antes de confirmarlo; si proteger las actividades elegidas no alcanza para recortar lo necesario, se rechaza de inmediato.
- **Reloj del servidor:** hora de Bogotá (`STUDYFLOW_TZ`), sin zona en los datos. Ninguna fecha ni hora la decide el cliente ni el LLM.
- **Límites** (en memoria, por lo que la API debe correr con **un solo proceso**): 10 peticiones por minuto por estudiante (429), 20 estudiantes nuevos por hora por IP y 500 llamadas al LLM por día en total. Superado el tope del LLM, el chat no puede interpretar y el redactor usa su plantilla; el resto de la API sigue funcionando.
- **CORS** solo para los orígenes de `STUDYFLOW_CORS` (por defecto el servidor de desarrollo del front, `http://localhost:5173`).
- **El front en la misma dirección (Docker):** si existe `STUDYFLOW_FRONT` (la carpeta del front compilado), la API también sirve la página en `/`, después de sus rutas. `index.html` va sin caché, para que una versión nueva se vea al recargar, y los archivos de `assets/` con caché larga, porque su nombre cambia en cada versión. En local, sin esa variable, nada cambia.

**Pruebas:** `tests/test_servicio.py` (31, 7 de ellas con el ejemplo con margen del front, uno por cada día de la semana) prueba la lógica con el MLP real, un predictor fijo y un LLM guionado; `tests/test_api.py` (14, más 1 con el LLM real) prueba las rutas con una base en memoria: identificación, límites, validaciones (422), reemplazo de plan, mover un bloque, intercambiar, chat con confirmación, el historial del chat, calificar, marcar sesiones hechas, deshacer, el front servido por la API, el borrado de inactivos y los errores.

### Interfaz (`front/`)

Es la página que usa el estudiante, hecha con React, TypeScript y Vite (sin más dependencias que `react` y `react-dom`). No importa nada del código de Python: solo habla con la API por HTTP, y toda regla importante se valida en la API aunque el front la revise antes para avisar más rápido. No hay login: el identificador anónimo que crea `POST /estudiantes` se guarda en el navegador (`localStorage`) y viaja en `X-Estudiante-Id`.

La página va en tres pasos:

1. **Disponibilidad:** rango de fechas (hasta 30 días), días de estudio y una o varias franjas por día, con un botón para repetir la semana en las siguientes, la duración máxima de cada sesión y el máximo de horas por día (opcional, entre 0,5 y 8). Tres botones rellenan el formulario: *Rellenar con un ejemplo* (un plan que cabe, desde hoy), *Ejemplo con margen* (desde mañana, un proyecto al que le falta 1 h: se crea igual, con el aviso y la hora en *Sin asignar*) y *Ejemplo urgente* (desde mañana, un quiz a 1 día y una exposición a 2: se crean con un aviso cada una y quedan en los primeros días). Las horas de hoy que ya pasaron no cuentan: el servidor planifica desde la próxima media hora.
2. **Actividades:** nombre, fecha límite, horas estimadas (0,5 a 100), prioridad y dificultad. Antes de enviar, el front avisa de lo que el validador rechazaría (nombres repetidos, fechas ya pasadas, ninguna jornada con disponibilidad antes de la entrega, franjas traslapadas, horas fuera de rango); que las horas quepan lo decide la API.
3. **Horario:** calendario semanal con una pieza por bloque, un color por actividad, botones *Anterior* y *Siguiente* para recorrer las semanas del plan (cada una rotulada, por ejemplo *Semana 2 · 7-13 dic*), indicadores de la semana visible (horas planificadas y día más cargado), los avisos de la API y, si algo quedó sin asignar, un acceso directo al asistente para resolverlo. Debajo, el botón **Ya quedó** abre la calificación con 5 estrellas (se rellenan hasta donde está el mouse y un clic guarda; solo enteros). Con 1 o 2 estrellas pregunta *¿Deseas modificar algo?*: si dice que sí, abre el asistente y, al pulsar *Ya quedó* otra vez, vuelve a preguntar; la nueva calificación reemplaza la anterior. Si dice que no, queda la que dio.

**Cambios desde el calendario** (se aplican de una vez, después de una ventana de confirmación):

- Arrastrar un bloque a otro día y hora: queda donde se suelta (a la hora de 30 en 30 min más cercana donde cabe) y no se mueve nada más. Si se suelta sobre el encabezado del día, sin hora, va al inicio, a la mitad o al final del tiempo de estudio de ese día según el tercio de la ventana de la actividad: si ahí hay un hueco libre no cambia nada más, y si choca con otras sesiones se reacomoda el resto. También sirve su menú *Mover a otro día u hora*.
- Soltar un bloque encima de otro, o usar *Intercambiar con otra sesión*.
- *No la hice*, solo en las sesiones que ya empezaron.

**Sesiones hechas y avance:** cuando una sesión empieza, su pieza muestra **✓ Sí** y **✕ No**. *Sí* la marca como hecha al instante, sin ventana de confirmación porque no cambia el horario: queda atenuada con un check verde y **↺** la desmarca (las sesiones cortas lo hacen desde su menú). Debajo del calendario, la tarjeta **Tu avance** muestra por actividad las horas hechas sobre las del plan (por ejemplo *3 h / 4 h hechas*), las sesiones que ya empezaron sin confirmar, cuánto falta para la entrega y la racha de días seguidos con al menos una sesión hecha.

**Deshacer:** después de cualquier cambio (del chat o del calendario) aparece, arriba a la izquierda del calendario y debajo de las indicaciones, un botón azul con la flecha circular. Al pasar el mouse dice qué cambio deshace; al pulsarlo, una ventana lo muestra y pide confirmar. Vuelve exactamente a como estaba y desaparece: solo se deshace el último cambio. También se puede pedir por chat (*déjalo como estaba*).

Lo que el estudiante mueve o intercambia queda fijado y la replanificación no lo toca. El front solo ofrece los lugares donde el bloque cabe (disponibilidad, fecha límite, no traslaparse con otras sesiones) y explica por qué no cabe donde no; igual la API valida de nuevo.

**Asistente:** un chat lateral, con botón flotante, que manda el mensaje a `POST /mensaje` (máximo 500 caracteres). Lo que el LLM entiende se muestra como una confirmación con *Aplicar* y *Descartar*, y cuando lo pedido no cabe aparecen las tres opciones de la decisión pendiente (abrir más tiempo, recortar o cancelar). El horario contado por el redactor aparece en el chat al consultar; al crear el plan o aplicar un cambio, el chat solo dice *Este es tu horario final. Si quieres modificar, agregar o eliminar algo, estoy listo para ayudarte.* Si el primer plan no cabe, no hay horario todavía: el asistente se abre solo con las opciones y el calendario aparece al resolverla. **El asistente recuerda la conversación de la página:** cada mensaje viaja con los últimos 7 del chat, así que entiende correcciones (*miércoles 9 perdón*) y respuestas a lo que preguntó (*3 horas*). Al recargar o salir de la página la conversación se pierde: no se guarda ni en el navegador ni en el servidor.

**Al recargar** la página, `GET /estado` devuelve el plan, el horario y la decisión pendiente. La orden que esperaba confirmación no la expone la API, así que el front guarda su texto en el navegador por 30 minutos. Si el servidor ya no conoce el identificador (404, por ejemplo porque pasaron 7 días sin usar la página), el front lo borra, avisa que el horario se eliminó y empieza de nuevo.

**Aviso de privacidad:** al entrar, un banner abajo resume qué se guarda (plan y horario con un identificador anónimo, sin cuenta; borrado a los 7 días sin uso; mensajes y nombres de actividades que pasan por OpenAI; calificaciones anónimas), con *Ver más* y el botón **Estoy de acuerdo**. Sin aceptarlo no se puede crear el horario. La aceptación se guarda en el navegador y el pie de página tiene un enlace para releerlo.

**Seguir en otro dispositivo:** un botón bajo el calendario muestra un enlace con el identificador (`?id=...`) para copiarlo y abrir el mismo horario en el celular u otro computador, con la advertencia de que quien lo tenga puede verlo y cambiarlo. Al abrirlo, el front adopta ese identificador y lo quita de la dirección; si el navegador ya tenía otro horario, pregunta cuál conservar. Con el cliente simulado el botón no aparece. Probado en la versión desplegada, del computador al celular.

**Llevarse el horario** (botones bajo el calendario, sin cuenta y sin pasar por el servidor):

- **Descargar PDF:** abre la ventana de imprimir del navegador, donde se elige *Guardar como PDF*. Sale con el diseño de la página: una portada con los indicadores y una tarjeta por actividad, y una hoja por semana con el calendario. Cada semana muestra solo las horas con sesiones (2 h o más seguidas sin sesiones se reemplazan por una franja rayada) y las semanas sin sesiones no salen. Siempre en colores claros.
- **Agregar a mi calendario:** descarga un archivo `.ics` (iCalendar) con una cita por sesión desde hoy, con aviso 15 minutos antes, y un evento de todo el día por entrega, en hora de Bogotá. Se importa en Google Calendar, el calendario del iPhone o Mac y Outlook; una ventana explica cómo. Es una copia del horario de ese momento: si cambia, se vuelve a importar.

**Modo claro y oscuro:** la página arranca en claro y un interruptor arriba a la izquierda la cambia; la elección se guarda en el navegador. Los colores son variables de CSS que el modo oscuro redefine (detalle en `front/README.md`).

**Dos clientes de la API** (`front/src/api/`): el real (`real.ts`), que es el que se usa por defecto, y uno simulado (`simulada.ts`) con `VITE_API_MODO=simulada`, para trabajar solo el diseño sin levantar el back.

`npm run build` revisa los tipos con TypeScript y genera el paquete. **Prueba de humo** (`front/e2e/`, Playwright con el cliente simulado, 7 pruebas): el aviso de privacidad, el modo oscuro, crear el horario, calificarlo y eliminarlo, el PDF, el `.ics`, marcar una sesión como hecha (con el reloj del navegador adelantado) y deshacer un cambio del calendario. La correspondencia completa entre acciones de la interfaz y rutas, y la estructura de `src/`, están en `front/README.md`.

## La red neuronal (MLP)

Se entrena con un dataset sintético: 3000 escenarios de 3 a 8 actividades con plazos de 3 a 30 días, filtrados con el validador y etiquetados por un "profesor" heurístico no lineal. La división 70/15/15 se hace por escenario para que no haya filtración entre conjuntos.

Arquitectura (Keras, API funcional, 820 parámetros):

```
Entrada (6) -> Dense 32 (ReLU) -> Dense 16 (ReLU) -> Dense 1 (sigmoide) -> prioridad
                                                -> Dense 3 (softmax)  -> reparto
```

Pérdida: MSE para la prioridad + entropía cruzada para el reparto.

Resultados en el conjunto de prueba:

|                  | Spearman prioridad | R² prioridad | MAE reparto (inicio / medio / final) |
|------------------|--------------------|--------------|--------------------------------------|
| Regresión lineal | 0.968              | 0.954        | 0.0029 / 0.0006 / 0.0023             |
| **Red neuronal** | **0.981**          | **0.997**    | **0.0013 / 0.0007 / 0.0011**         |
| Objetivo         | ≥ 0.90             | n/a          | ≤ 0.05                               |

Los objetivos se cumplen con margen, pero la regresión lineal también los cumple. Lo que justifica la red es la prioridad: en las actividades más urgentes el error baja de 0.060 a 0.0078.

**Límite:** la red aprende la regla del profesor heurístico, no preferencias reales de estudiantes.

**Uso desde el código (`studyflow/mlp.py`):** el sistema no usa TensorFlow. El paso 7 del notebook guarda los pesos en `modelos/studyflow_mlp_pesos.npz` (y comprueba que NumPy da lo mismo que Keras), y `PredictorMLP` calcula la red con NumPy: carga esos pesos y `escalado.json` y, dado un plan, calcula las 6 entradas de cada actividad con la misma capacidad efectiva del validador (solo cuentan los días con capacidad). Cada valor se recorta al rango con el que se entrenó (3 a 30 días, 1 a 20 h, 6 a 240 h de ventana), así que un plazo más largo se trata como de 30 días. Devuelve una `Prediccion` por actividad para la capa de asignación.

## Estructura

```
├── studyflow/                           Código del sistema (documentación mínima: la explicación está en los notebooks)
│   ├── models.py                        Modelos Pydantic de entrada
│   ├── disponibilidad.py                Capacidad efectiva por día
│   ├── validador.py                     Validador de coherencia (R1 a R7)
│   ├── asignacion.py                    Modelos y algoritmo de asignación
│   ├── llm.py                           Cliente de OpenAI y utilidades de texto
│   ├── interprete.py                    Intérprete de órdenes
│   ├── redactor.py                      Redactor y validador de salida
│   ├── ordenes.py                       Aplicación de cada orden al plan vigente y decisión pendiente
│   ├── persistencia.py                  Base SQLite: estudiantes, plan, horario con fijadas, orden y decisión pendientes, retroalimentación, sesiones hechas, deshacer
│   ├── retroalimentacion.py             Propuesta del MLP, reparto por tramos y filas sin nombres de cada calificación
│   ├── servicio.py                      Lógica de la API: junta persistencia, intérprete, capa de órdenes y redactor
│   ├── api.py                           Rutas de FastAPI, límites de uso y CORS
│   └── mlp.py                           Entradas del MLP y predicción con la red guardada
├── tests/                               Pruebas con pytest (ver la sección Pruebas)
├── front/                               Interfaz web (React + TypeScript + Vite); estructura y rutas en front/README.md
├── notebooks/
│   ├── StudyFlow_MLP.ipynb              Datos, decisiones, red y conclusiones
│   ├── StudyFlow_CapaValidacion.ipynb   Pydantic, capacidad efectiva y validador de coherencia
│   ├── StudyFlow_CapaAsignacion.ipynb   Algoritmo de asignación de sesiones
│   ├── StudyFlow_CapaLLM.ipynb          Intérprete, redactor, validador de salida y pruebas con el LLM real
│   ├── StudyFlow_Persistencia.ipynb     Esquema SQLite, guardar y cargar el plan y las fijadas, orden y decisión pendientes, retroalimentación
│   └── StudyFlow_CapaOrdenes.ipynb      Aplicación de cada orden, decisión pendiente, ejemplo completo y pruebas
├── data/
│   ├── dataset_studyflow.csv            Dataset v1 (secciones 2.1 a 2.5 del notebook del MLP)
│   └── dataset_studyflow_v2.csv         Dataset v2, el final: con este se entrena la red
├── modelos/
│   ├── studyflow_mlp.keras              Red entrenada (la genera el paso 6 del notebook del MLP)
│   ├── studyflow_mlp_pesos.npz          Los mismos pesos para NumPy, los que usa el sistema (paso 7)
│   └── escalado.json                    Rangos de escalado de las entradas, deben usarse junto con la red
├── generar_dataset.py                   Generador de la v1
├── generar_dataset_v2.py                Generador de la v2
├── .env.example                         Plantilla de configuración del LLM y de la API (copiar como .env)
├── Dockerfile                           Imagen única: compila el front y sirve la API y la página (ver Despliegue)
├── .dockerignore                        Lo que no entra a la imagen (secretos, bases, notebooks, datos, pruebas)
├── docker.env.example                   Variables para probar la imagen en local (copiar como docker.env)
├── docs/                                Documentación
├── pyproject.toml / uv.lock             Dependencias
└── Proyecto PTIA.pdf                    Documento del proyecto
```

Cada notebook trae el código de su capa, las decisiones que se tomaron y sus pruebas. Los de validación, asignación y LLM son independientes entre sí (el código que necesitan de otra capa va copiado al inicio) y también de `studyflow/`: no lo importan. Los de persistencia y órdenes sí importan el paquete `studyflow/`, porque usan varias capas a la vez.

La v1 se conserva a propósito: muestra que con la primera regla la regresión lineal ya resolvía el problema, y por eso se creó la v2 (explicado en la sección 2.6 del notebook).

## Cómo ejecutarlo

Requiere [uv](https://docs.astral.sh/uv/) y Python 3.11 o superior.

```bash
uv sync
uv run jupyter lab
```

`uv sync` instala todo: lo que usa la API y, en el grupo `notebooks`, TensorFlow, Jupyter, pandas, matplotlib y scipy, que solo hacen falta para entrenar la red y correr los notebooks. Un servidor que solo corre la API puede instalar lo mínimo con `uv sync --no-default-groups`.

Abrir `notebooks/StudyFlow_MLP.ipynb` y ejecutar todas las celdas (Run All). Al final (pasos 6 y 7) se guardan la red entrenada y sus pesos para NumPy en `modelos/`; el resto del sistema solo los carga, nunca entrena. Se entrenan varias redes (comparación de pesos y semillas), así que la ejecución completa tarda unos minutos en CPU. Los datasets ya están incluidos en `data/`.

Los notebooks `StudyFlow_CapaValidacion`, `StudyFlow_CapaAsignacion`, `StudyFlow_CapaLLM`, `StudyFlow_Persistencia` y `StudyFlow_CapaOrdenes` también se ejecutan con Run All y no necesitan entrenar nada. Los de persistencia y órdenes importan el paquete `studyflow/`, así que necesitan el entorno del proyecto (`uv sync`) como kernel; el de órdenes, además, carga los pesos de la red de `modelos/` y no usa el LLM ni internet. El de la capa del LLM funciona sin internet con un LLM simulado; sus pasos 5, 6, 8.2, 9.2 y 10.2 usan el LLM real (unas 75 llamadas, centavos) y se omiten solos si no hay clave.

### La API

```bash
uv run uvicorn studyflow.api:app --reload
```

Queda en `http://localhost:8000`. En `http://localhost:8000/docs` FastAPI genera una página donde cada ruta tiene un botón **Try it out** para probarla sin escribir código: se crea un estudiante con `POST /estudiantes`, se copia su identificador en el campo `x-estudiante-id` de las demás rutas y se sigue desde `POST /plan`. La base es `studyflow.db` en la carpeta actual (cambiable con `STUDYFLOW_DB`) y se crea sola. Sin `OPENAI_API_KEY` todo funciona salvo el chat, y el redactor usa su plantilla. Corra un solo proceso (sin `--workers`): los límites de uso viven en memoria.

### El front

Requiere Node.js 18 o superior y npm. Con la API corriendo (sección anterior), en otra terminal:

```bash
cd front
npm install
npm run dev        # http://localhost:5173
```

Abrir `http://localhost:5173`. El puerto 5173 es el que la API acepta por defecto en `STUDYFLOW_CORS`; si el front se sirve desde otro origen, hay que agregarlo allí. Para apuntar a otra API o trabajar sin ella, copiar `front/.env.example` como `front/.env.local`:

| Variable        | Para qué sirve                                                           |
|-----------------|--------------------------------------------------------------------------|
| `VITE_API_URL`  | Dirección de la API (por defecto `http://localhost:8000`)                |
| `VITE_API_MODO` | `simulada` usa un cliente de mentira, sin API, solo para trabajar el diseño |

`npm run build` revisa los tipos y genera `front/dist/`; `npm run preview` sirve ese resultado.

Prueba de humo del front (la primera vez hay que descargar el navegador de Playwright):

```bash
npx playwright install chromium
npm run test:e2e
```

Las pruebas del código en `studyflow/` se ejecutan con pytest (siguiente sección).

### Configuración del LLM y de la API (opcional)

La clave solo hace falta para el chat de la API, los pasos 5 y 6 del notebook de la capa del LLM y las pruebas con el LLM real (ver la sección Pruebas). Las variables de la API tienen valores por defecto.

```bash
cp .env.example .env    # y completar OPENAI_API_KEY
```

| Variable                   | Para qué sirve                                                                   |
|----------------------------|----------------------------------------------------------------------------------|
| `LLM_PROVIDER`             | Proveedor del LLM; por ahora solo `openai`                                       |
| `OPENAI_API_KEY`           | Clave de la API de OpenAI                                                        |
| `OPENAI_MODEL`             | Modelo; por defecto `gpt-6-luna`                                                 |
| `OPENAI_REASONING_EFFORT`  | Esfuerzo de razonamiento (por defecto `low`; vacío = no se envía)                |
| `OPENAI_MAX_TOKENS_SALIDA` | Tope de tokens de salida, incluye el razonamiento (por defecto 4000)             |
| `LLM_PAUSA_SEGUNDOS`       | Pausa entre llamadas en las pruebas reales (por defecto 0)                       |
| `LLM_TIMEOUT_SEGUNDOS`     | Plazo máximo por llamada (por defecto 90)                                        |
| `STUDYFLOW_DB`             | Archivo de la base SQLite de la API (por defecto `studyflow.db`)                 |
| `STUDYFLOW_TZ`             | Zona horaria del servidor (por defecto `America/Bogota`)                         |
| `STUDYFLOW_CORS`           | Orígenes del front permitidos, separados por coma (por defecto `http://localhost:5173`) |
| `LIMITE_PETICIONES_MIN`    | Peticiones por minuto por estudiante (por defecto 10)                            |
| `LIMITE_ESTUDIANTES_IP_HORA` | Estudiantes nuevos por hora por IP (por defecto 20)                            |
| `LIMITE_LLM_DIA`           | Llamadas al LLM por día, en total (por defecto 500)                              |
| `STUDYFLOW_DIAS_INACTIVO`  | Días sin uso tras los que se borra un estudiante (por defecto 7)                 |
| `STUDYFLOW_FRONT`          | Carpeta del front compilado para servirlo desde la API; solo en Docker (por defecto, nada) |

El archivo `.env` está en `.gitignore`: la clave nunca se sube. Debe estar en la raíz del proyecto y los comandos se ejecutan desde esa carpeta, porque ahí lo busca el código.

Para regenerar los datasets (son deterministas, `SEED = 42`):

```bash
uv run python generar_dataset_v2.py   # escribe data/dataset_studyflow_v2.csv
uv run python generar_dataset.py      # escribe dataset_studyflow.csv en la carpeta actual; moverlo a data/
```

### Con Docker

El `Dockerfile` arma **una sola imagen** en dos etapas: Node compila el front con `VITE_API_URL=/` (la API está en la misma dirección que la página) y Python 3.12 instala solo las dependencias de producción de `uv.lock` (sin TensorFlow, pytest ni las librerías de los notebooks). La API sirve también la página, así que no hace falta CORS. Corre con un usuario sin privilegios, la base vive en `/datos/studyflow.db` (un volumen) y uvicorn arranca con **un solo proceso** y `--proxy-headers`, para que detrás del proxy de Azure el límite de estudiantes nuevos por IP vea la IP real del estudiante.

Con Docker Desktop abierto, desde la raíz del repo:

```bash
cp docker.env.example docker.env          # y completar OPENAI_API_KEY (docker.env está en .gitignore)
docker build -t studyflow .
docker volume create studyflow-datos
docker run --rm -p 8000:8000 --env-file docker.env -v studyflow-datos:/datos --name studyflow studyflow
```

La página queda en `http://localhost:8000` (no en 5173) y `http://localhost:8000/salud` debe responder con la hora de Bogotá. El horario sobrevive a detener y volver a correr el contenedor, porque la base está en el volumen. En `docker.env` no van `STUDYFLOW_DB`, `STUDYFLOW_FRONT` ni `STUDYFLOW_CORS`: la imagen ya trae los valores correctos. Después de cambiar código hay que volver a construir la imagen.

## Despliegue en Azure

**Desplegado en** `https://studyflow.orangesmoke-71778a15.canadacentral.azurecontainerapps.io` (Azure Container Apps, región `canadacentral`, con la suscripción *Azure for Students*). Normalmente está **apagado** para no gastar créditos; ver *Apagar y encender* abajo.

La imagen se publica en **GitHub Container Registry** y corre en **Azure Container Apps** con **una réplica** (mínimo y máximo 1: la API debe ser un solo proceso y así los límites en memoria, como el tope diario del LLM, no se reinician a cada rato). La base SQLite vive en un volumen de **Azure Files** montado con `nobrl`, porque los bloqueos de archivos de SMB no se llevan bien con SQLite. Más adelante se puede pasar a PostgreSQL. Lo que se despliega sale de `main`, con una etiqueta de versión (`v1.0`) que también lleva la imagen.

**Tres cosas que aprendimos al desplegar:**

- **Regiones de Azure for Students:** la suscripción solo deja crear recursos en unas pocas regiones (en esta cuenta: `northcentralus`, `chilecentral`, `canadacentral`, `francecentral` y `spaincentral`); en otra sale `RequestDisallowedByAzure`. Se ven con `az policy assignment list --query "[].{nombre:displayName, parametros:parameters}" -o json`. En `northcentralus` el entorno se quedó atascado creándose, así que se usó `canadacentral`.
- **El entorno no puede ser *express*:** si no se indica el tipo, la CLI ahora crea un entorno *express*, que no permite montar Azure Files (`ExpressEnvironmentResourceNotSupported`). Por eso se crea con `--environment-mode ConsumptionOnly` (pago por uso).
- **El YAML no acepta tabulaciones:** al editar `app.yaml` con TextEdit quedó un tab invisible y la CLI lo rechazó. `sed -i '' -E $'s/[ \t]+$//' app.yaml` lo limpia.

1. **Publicar la imagen** (Azure corre en `amd64`; en un Mac con Apple Silicon hay que pedir esa plataforma; el nombre va en minúsculas). Hace falta un token *classic* de GitHub con `write:packages`:

```bash
echo <TOKEN> | docker login ghcr.io -u <usuario-github> --password-stdin
docker buildx build --platform linux/amd64 -t ghcr.io/<usuario-github-en-minusculas>/studyflow:v1.0 --push .
docker buildx imagetools inspect ghcr.io/<usuario-github-en-minusculas>/studyflow:v1.0   # debe decir linux/amd64
```

2. **Grupo, entorno y almacenamiento:**

```bash
az login                                   # con la cuenta que tiene la suscripción
az account set --subscription "Azure for Students"
az extension add --name containerapp --upgrade
az provider register --namespace Microsoft.App --wait
az provider register --namespace Microsoft.OperationalInsights --wait
az provider register --namespace Microsoft.Storage --wait
RG=rg-studyflow-ca; LOC=canadacentral; ENV=env-studyflow; APP=studyflow; SA=ststudyflow$RANDOM
az group create -n $RG -l $LOC
az containerapp env create -n $ENV -g $RG -l $LOC --environment-mode ConsumptionOnly
az storage account create -n $SA -g $RG -l $LOC --sku Standard_LRS --kind StorageV2 --min-tls-version TLS1_2
az storage share-rm create -g $RG --storage-account $SA -n datos --quota 1
KEY=$(az storage account keys list -g $RG -n $SA --query "[0].value" -o tsv)
az containerapp env storage set -n $ENV -g $RG --storage-name datos --azure-file-account-name $SA \
  --azure-file-account-key $KEY --azure-file-share-name datos --access-mode ReadWrite
```

3. **La app.** La clave de OpenAI va como secreto, nunca en la imagen, y se lee del `.env` para no copiarla a mano; el registro se lee con un token aparte que solo tenga `read:packages`:

```bash
OPENAI_KEY=$(grep '^OPENAI_API_KEY=' .env | cut -d= -f2- | tr -d '\r')
read -s "GHCR_PULL?Token de GitHub (read:packages): "; echo
az containerapp create -n $APP -g $RG --environment $ENV --image ghcr.io/<usuario-github-en-minusculas>/studyflow:v1.0 \
  --registry-server ghcr.io --registry-username <usuario-github> --registry-password "$GHCR_PULL" \
  --target-port 8000 --ingress external --cpu 0.25 --memory 0.5Gi \
  --min-replicas 1 --max-replicas 1 --revisions-mode single \
  --secrets openai-key="$OPENAI_KEY" \
  --env-vars OPENAI_API_KEY=secretref:openai-key LLM_PROVIDER=openai OPENAI_MODEL=gpt-6-luna OPENAI_REASONING_EFFORT=low \
             OPENAI_MAX_TOKENS_SALIDA=4000 LLM_TIMEOUT_SEGUNDOS=90 LIMITE_PETICIONES_MIN=10 LIMITE_ESTUDIANTES_IP_HORA=20 \
             LIMITE_LLM_DIA=500 STUDYFLOW_DIAS_INACTIVO=7
```

4. **El volumen de la base**, que solo se configura con YAML. Con `az containerapp show -n $APP -g $RG -o yaml > app.yaml` (fuera del repositorio), dentro de `properties.template` se agrega el volumen al nivel de `containers:` y el montaje dentro del contenedor, al nivel de `image:` y `resources:`, siempre con espacios:

```yaml
    containers:
    - image: ...                  # lo demás del contenedor queda igual
      name: studyflow
      volumeMounts:
      - volumeName: datos
        mountPath: /datos
      resources: ...
    volumes:
    - name: datos
      storageName: datos
      storageType: AzureFile
      mountOptions: "uid=1000,gid=1000,nobrl,file_mode=0600,dir_mode=0700"
```

y se aplica con `az containerapp update -n $APP -g $RG --yaml app.yaml`. `uid=1000,gid=1000` deja escribir al usuario de la imagen. `app.yaml` se borra al terminar.

5. **Comprobar:** `az containerapp show -n $APP -g $RG --query properties.configuration.ingress.fqdn -o tsv` da la dirección; `https://<dirección>/salud` responde con la hora de Bogotá, y `az storage file list --account-name $SA --account-key $KEY --share-name datos -o table` muestra `studyflow.db` (la base ya está en Azure Files). Los registros se ven con `az containerapp logs show -n $APP -g $RG --follow`. Se probó de punta a punta: crear el horario, el chat con el LLM, deshacer, que el horario siga después de reiniciar la app y *Seguir en otro dispositivo* desde el celular.

**Apagar y encender.** Desactivar la revisión detiene la app y su cobro de cómputo, y conserva la configuración, los secretos y la base:

```bash
RG=rg-studyflow-ca; APP=studyflow
REV=$(az containerapp revision list -n $APP -g $RG --query "[0].name" -o tsv)
az containerapp revision deactivate -n $APP -g $RG --revision $REV    # apagar
az containerapp revision activate -n $APP -g $RG --revision $REV      # encender (responde en uno o dos minutos)
```

Apagada solo cuestan la cuenta de almacenamiento y los registros, centavos al mes. Al encenderla, la API borra a los estudiantes que lleven más de `STUDYFLOW_DIAS_INACTIVO` días sin usarla.

**Otras tareas:**

- **Versión nueva:** se publica `:v1.1` con el mismo `buildx` y se cambia con `az containerapp update -n $APP -g $RG --image ghcr.io/<usuario-github-en-minusculas>/studyflow:v1.1`.
- **Cambiar la clave de OpenAI:** `az containerapp secret set -n $APP -g $RG --secrets openai-key="$OPENAI_KEY"` y reiniciar la revisión con `az containerapp revision restart -n $APP -g $RG --revision $REV`.
- **Token de GitHub vencido:** `az containerapp registry set -n $APP -g $RG --server ghcr.io --username <usuario-github> --password <TOKEN-nuevo>`.
- **Costo encendida:** con 0,25 vCPU y 0,5 GiB, unos pocos dólares al mes por encima de la cuota gratuita de Container Apps (casi todo el tiempo la réplica está quieta y se cobra a la tarifa reducida). Conviene una alerta en *Cost Management* → *Budgets*.
- **Borrar todo:** `az group delete -n $RG --yes --no-wait` deja de cobrar por completo.

## Pruebas

Se ejecutan desde la raíz del proyecto, después de `uv sync` (instala el paquete `studyflow` y pytest):

```bash
uv run pytest                              # las pruebas normales: no usan internet ni gastan saldo
uv run pytest -v                           # lo mismo, una línea por prueba
uv run pytest tests/test_flujo.py -v       # solo el flujo completo
```

El resultado esperado es `446 passed, 49 deselected`. Los 49 `deselected` no son un error: son las pruebas con el **LLM real**, que se apartan por defecto porque necesitan la clave de OpenAI, gastan saldo y el LLM no siempre responde igual.

| Archivo                     | Qué prueba                                                                                           |
|-----------------------------|------------------------------------------------------------------------------------------------------|
| `test_models.py`            | Forma de los datos (Pydantic)                                                                        |
| `test_disponibilidad.py`    | Capacidad efectiva por día                                                                           |
| `test_validador.py`         | Las reglas de coherencia, con 20 casos, la tolerancia con 14 casos alrededor de cada escalón y las entregas urgentes con 11 casos (0, 1, 2 y 3 días, día vacío en medio, junto con R1) |
| `test_asignacion.py`        | Funciones auxiliares, 17 casos, el desvío de las urgentes y 1732 planes aleatorios que no violan ninguna restricción |
| `test_llm.py`, `test_interprete.py`, `test_redactor.py` | Cliente, intérprete (36 casos que cubren las 13 acciones de la fase 1, rangos de varios días, mover un solo bloque, decisiones pendientes y puertas de seguridad, y 8 pruebas del contexto del plan: el número del día, el prompt con las entregas y los días, y actividades por una parte del nombre; deshacer, la conversación previa y el día siguiente) y redactor, todo con un LLM simulado |
| `test_mlp.py`               | Entradas del MLP calculadas a mano, predicciones con los pesos guardados y que NumPy da lo mismo que Keras |
| `test_persistencia.py`      | Esquema, guardar y cargar el plan, reemplazo, sesiones fijadas, transacción que se deshace si algo falla, órdenes y decisiones pendientes, borrado de inactivos, sesiones hechas, la copia para deshacer y 874 planes aleatorios (con fijadas) que se guardan y recuperan sin diferencias |
| `test_retroalimentacion.py` | Retroalimentación: reparto por tramos, entradas del MLP con una urgente, filas sin nombres, una calificación por plan y que no se liga al estudiante |
| `test_ordenes.py`           | Capa de órdenes con el MLP real: utilidades, crear el plan, cada orden, mover un solo bloque (con hora exacta, sin replanificar, y por chat sin hora según el tercio de la ventana, y por chat sin reacomodar todo si cabe en un hueco libre), intercambiar, decisión pendiente (recortar, abrir tiempo, cancelar), el reintento de la asignación y 60 secuencias aleatorias de 8 órdenes que no violan ninguna regla ni pierden historial |
| `test_servicio.py`          | Lógica de la API: reemplazo de plan, chat con confirmación, decisión pendiente, recorte, mover y intercambiar bloques, eliminar el horario, calificar (propuesta al crear, cambios, una por plan, primer plan con decisión), marcar sesiones hechas, deshacer (botón y chat) y que un rechazo no cambie nada |
| `test_api.py`               | Rutas de FastAPI con una base en memoria: identificación (404), límites (429), validaciones (422), flujos completos, el historial del chat, calificar, marcar hechas, deshacer, el front servido por la API, borrado de inactivos y errores |
| `test_flujo.py`             | **Flujo completo**: mensaje -> intérprete -> validador -> MLP -> asignación -> redactor -> JSON para el front. Crear un plan, mover una sesión y replanificar con el MLP (ver abajo), una entrega urgente que llega al front sin consultar al MLP, planes inviables que deben detenerse en el validador y 150 planes aleatorios |

### El flujo completo, paso a paso (`test_flujo.py`)

Estas pruebas recorren el sistema como lo hará la API: entra un mensaje del estudiante y sale el JSON que recibirá el front. Se hacen con datos normales (tres actividades, disponibilidad de 18:00 a 21:00 entre semana, sábado de 9:00 a 12:00 y de 14:00 a 17:00, y domingo libre). El LLM va simulado, así que las pruebas son rápidas y siempre dan el mismo resultado. Cubren dos escenarios principales:

**1. Crear el plan.** `tengo parcial de IA el lunes, 8 horas...` pasa por el intérprete, el estudiante confirma, y el plan viaja por validador, MLP, asignación y redactor. Se comprueba que todas las actividades quedan asignadas antes de su fecha límite, que el MLP ordena por prioridad y que el texto final no inventa nada (si el LLM inventa, se usa la plantilla). También se prueban los casos que **no** deben avanzar: un plan inviable o con una entrega sin ningún día con disponibilidad se detiene en el validador y nunca llega al MLP ni al redactor. Una entrega urgente (1 o 2 días) sí avanza, pero no consulta al MLP.

**2. Mover una sesión y replanificar** (`test_mover_una_sesion_y_replanificar_con_el_mlp`). Es la prueba de que el estudiante puede corregir el horario con una frase y que el sistema lo recalcula:

| Paso | Qué ocurre | Quién lo hace |
|------|------------|---------------|
| 1 | Se crea el plan original (escenario 1) | validador -> MLP -> asignación |
| 2 | El estudiante escribe: *no me gustó la sesión del Parcial de IA del 2 de noviembre, pásala al sábado a las 9 de la mañana* | intérprete (LLM) |
| 3 | El LLM no calcula nada: solo devuelve la orden `mover_sesion` con actividad, día de origen, día de destino y hora. El código resuelve las fechas y pide confirmación (*Entendí: mover las sesiones de Parcial de IA del lunes 2 de noviembre al sábado 7 de noviembre, empezando a las 09:00. ¿Confirmas?*) | intérprete (código) |
| 4 | Las sesiones de ese día se fijan en el destino, a partir de la hora pedida, y cuentan como horas ya ocupadas | capa de órdenes (`aplicar`) |
| 5 | Las horas que quedan de cada actividad vuelven a pasar por el validador, **se le consulta otra vez al MLP** y se reasignan alrededor de lo fijado | capa de órdenes: validador -> MLP -> asignación |
| 6 | Se une lo fijado con lo replanificado en el horario completo y el redactor lo cuenta | capa de órdenes y redactor |

Al final la prueba comprueba que:

- La orden se interpretó bien: actividad, día de origen, día de destino y hora, y que pide confirmación antes de aplicarse.
- La sesión movida quedó en el día y a la hora pedidos.
- El horario completo cumple todas las restricciones: dentro de la disponibilidad, antes de la fecha límite, sin traslapes, con la duración de sesión permitida y con el resumen por actividad coherente con las sesiones.
- Cada actividad conserva sus horas: lo que se movió más lo replanificado suma lo mismo que antes.
- El MLP se consultó **dos veces** (plan original y replanificación), con un contador que envuelve al predictor.
- El texto del redactor es fiel al horario final.

Qué tener presente:

- Los pasos 4 a 6 los hace la capa de órdenes (`aplicar`, en `studyflow/ordenes.py`); la prueba solo le entrega el plan vigente y la orden, y comprueba el resultado.
- Al replanificar, las horas restantes pueden volver a caer en el día de origen: la capa de órdenes lo deja abierto para todas las actividades, también para la que se movió.
- Al validador y al MLP les llega la capacidad sin el tiempo ya fijado en el destino, de modo que un plan muy apretado no se da por *factible* cuando la asignación quedaría parcial. Si aun así una actividad queda incompleta, la capa reintenta la asignación antes de declarar que no alcanza.
- Hay una versión con el LLM real (`test_mover_una_sesion_con_llm_real`, ver la tabla de abajo). Usa fechas relativas a hoy en lugar de las fijas, y comprueba lo mismo, pero la orden la interpreta el LLM de verdad.

### Pruebas con el LLM real (las 49 que no corren por defecto)

Son las que marca `@pytest.mark.llm_real`:

| Prueba                                | Cantidad | Qué comprueba                                                                                 |
|---------------------------------------|----------|-----------------------------------------------------------------------------------------------|
| `test_interprete.py::test_llm_real`   | 25       | 25 frases (válidas, ambiguas, bobas y maliciosas; algunas con una decisión pendiente en el contexto). Condición dura: nada ambiguo, tonto o malicioso se vuelve una orden |
| `test_interprete.py::test_llm_real_con_el_plan` | 8 | Frases que necesitan el plan: el número del día (*el viernes N*, con un viernes que no es el próximo), una actividad por una parte del nombre o por su entrega, un día que no coincide con el número y una actividad que no existe. Las fechas son relativas a hoy |
| `test_interprete.py::test_llm_real_deshacer` | 7 | Cuatro maneras de pedir deshacer, dos de volver al principio (deben terminar en la aclaración) y un mover de control |
| `test_interprete.py::test_llm_real_conversacion` | 4 | Conversaciones como en la página, con la respuesta real del asistente en el historial: corregir el día después de una aclaración, *al día siguiente*, responder cuántas horas y una pregunta nueva que no arrastra lo anterior |
| `test_redactor.py::test_redactor_llm_real` | 2   | El texto del LLM sobre el horario completo y sobre una consulta pasa el validador de salida y no cae en la plantilla |
| `test_flujo.py::test_flujo_completo_con_llm_real` | 1 | Un mensaje real recorre todo el flujo hasta el JSON final                              |
| `test_flujo.py::test_mover_una_sesion_con_llm_real` | 1 | Crea un plan, el LLM real interpreta *no me gustó esta sesión, pásala al sábado a las 9* y el horario se recalcula con el MLP |
| `test_api.py::test_flujo_con_el_llm_real` | 1 | Por la API: crea un estudiante y un plan, escribe un mensaje real, lo confirma y comprueba el estado |

Para que funcionen:

1. Tener la clave en el `.env` (`cp .env.example .env` y completar `OPENAI_API_KEY`; ver Configuración del LLM).
2. Ejecutar solo esas pruebas con `-m llm_real`:

```bash
uv run pytest -m llm_real -v -s      # -s muestra los textos que escribe el LLM
```

Para correr **todo junto** (las 446 normales y las 49 reales): `uv run pytest -m ""`.

Qué tener presente:

- **Sin clave no fallan: se omiten** (`skipped`). Si ves `30 skipped`, falta la clave en el `.env` o el comando no se ejecutó desde la raíz del proyecto.
- **Gastan saldo, muy poco:** son unas 57 llamadas (25 + 8 con el plan + 7 de deshacer + 7 de las conversaciones + 2 + 2 del flujo + 3 de mover una sesión + 3 de la API, sin contar reintentos). Con `gpt-6-luna` cuestan centavos, pero conviene revisar el saldo antes de una demo.
- **El LLM no es determinista.** Si una frase falla, no siempre es un error del sistema: puede ser un caso donde el LLM respondió distinto a lo esperado. La condición que sí debe cumplirse siempre es que ningún mensaje ambiguo, tonto o malicioso produzca una orden. Se repite la prueba y se mira el mensaje del fallo (con `-s`) antes de tocar el código.
- Si el saldo se agota, las llamadas fallan con `insufficient_quota`; el cliente no reintenta en ese caso.

## Tecnologías

Python · Keras / TensorFlow (solo para entrenar) · Pydantic · FastAPI · OpenAI API · SQLite · NumPy · pandas · SciPy · Matplotlib · Jupyter · uv · TypeScript · React · Vite · Playwright · Docker · Azure Container Apps

## Fase 2: más completo y listo para desplegar

La fase 1 dejó el sistema funcionando de punta a punta: validador, MLP, asignación, LLM, persistencia, API y front. La fase 2 lo deja más completo y listo para desplegar. Empieza por refinar lo que ya existe, punto por punto, y recién después se prepara el despliegue.

Las secciones de arriba describen el sistema tal como está hoy: cada punto de esta lista se pasa a ellas cuando queda hecho. Mientras no lo esté, lo que se dice aquí es lo que se hará, no lo que ya hace.

| Orden | Qué se hace                              | Cómo                                                                                                                                                                                                 | Estado |
|-------|------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|--------|
| 1     | Cuadros del paso 1 del front             | La duración máxima de cada sesión va primero y el máximo de horas por día (opcional) después, los dos con el mismo tamaño.                                                                           | **Hecho** |
| 2     | Semanas del calendario                   | Botones *Anterior* y *Siguiente* para recorrer las semanas del plan, cada una rotulada de forma entendible (por ejemplo *Semana 1 · 1-6 dic*).                                                       | **Hecho** |
| 3     | Mover bloques a la hora elegida          | Desde el calendario, el bloque queda donde se suelta (hora redondeada a 30 min) y no se replanifica nada más. Por chat, sin hora, el bloque va al inicio, a la mitad o al final del tiempo de estudio del día según el tercio de la ventana de la actividad. | **Hecho** |
| 4     | Dependencias del front                   | Vite sube a 6.4.6 y `npm audit` queda en 0 vulnerabilidades.                                                                                                                                         | **Hecho** |
| 5     | Tolerancia de factibilidad               | Antes el margen era 0: con 21 h de trabajo y 20 h libres el plan no cabía. Ahora hay una tolerancia por fecha límite, según la carga acumulada: sin margen hasta 12 h de carga acumulada, 1 h hasta 18 h, 1 h 30 min hasta 25 h, 2 h hasta 30 h y 2 h 30 min por encima. Lo que no cabe se reparte entre las actividades (más a las grandes, poco a las de prioridad o dificultad alta, nada a las de menos de 3 h salvo que no quede otra), queda sin asignar con un aviso, y una decisión solo pide lo que se pasa del margen. | **Hecho** |
| 6     | El LLM entiende el contexto del plan     | El intérprete recibe un resumen del plan (actividades, fechas límite y días con tiempo de estudio) y entiende el número del día (*el viernes 27*), una actividad por una parte del nombre o por su entrega, y un día que no coincide con el número pide aclaración. | **Hecho** |
| 7     | Actividades con entrega a 1 o 2 días     | Antes el validador las rechazaba (ventana mínima de 3 días). Ahora se aceptan con una advertencia (`R2B_ENTREGA_URGENTE`) y no pasan por el MLP: `desviar`, en la capa de asignación, les da una predicción fija (primero y lo antes posible) y el MLP ve solo lo demás. No hizo falta una capa nueva. **El MLP no cambia ni se reentrena**: sigue pensado para 3 días o más. | **Hecho** |
| 8     | Retroalimentación de los estudiantes     | Debajo del horario, el botón *Ya quedó* abre la calificación con 1 a 5 estrellas; con 1 o 2 se ofrece modificar el horario y volver a calificar. Se guardan, una por plan y sin nombres ni identificador, las entradas del MLP, sus salidas, el reparto propuesto y el final. El MLP no se reentrena por ahora: el aprendizaje, si se hace, será fuera de línea, en un notebook. | **Hecho** |
| 9     | Modo oscuro                              | Interruptor arriba a la izquierda; la página arranca en claro y recuerda la elección. Los colores son variables de CSS con su versión oscura. | **Hecho** |
| 10    | Revisión antes del despliegue            | Todos los notebooks corren completos; el MLP se calcula con NumPy y TensorFlow queda solo para entrenar; aviso de privacidad; prueba de humo del front con Playwright; el chat ya no narra el horario creado o cambiado; los estudiantes sin uso en 7 días se borran. | **Hecho** |
| 11    | Llevarse el horario                      | *Descargar PDF* con el diseño de la página (una hoja por semana, solo las horas con sesiones) y *Agregar a mi calendario* con un archivo `.ics`, los dos sin cuenta. | **Hecho** |
| 12    | Seguimiento del avance                   | En el calendario, **✓ Sí** marca como hecha una sesión que ya empezó (sin cambiar el horario) y debajo la tarjeta *Tu avance* muestra las horas hechas por actividad, lo que falta confirmar, la entrega y la racha de días. | **Hecho** |
| 13    | Seguir en otro dispositivo               | Un enlace con el identificador del estudiante para abrir el mismo horario en otro dispositivo, sin cuenta. Probado desplegado, del computador al celular. | **Hecho** |
| 14    | Docker                                   | Una sola imagen (front compilado más la API, dependencias de producción, usuario sin privilegios, un proceso, IP real detrás del proxy) que se prueba en local con un volumen para la base. | **Hecho** |
| 15    | Mover por chat sin reacomodar todo       | Antes, mover por chat replanificaba todo lo no fijado y una orden pequeña reacomodaba medio horario. Ahora, si el bloque cabe en un hueco libre del destino, se mueve solo eso; si choca, se reacomoda y el mensaje lo dice. | **Hecho** |
| 16    | Deshacer el último cambio                | Antes de cada cambio se guarda una copia del plan; el botón azul de la flecha (arriba a la izquierda del calendario) o el chat (*déjalo como estaba*) la restauran tal cual. Solo un nivel: volver al principio es crear el horario de nuevo. | **Hecho** |
| 17    | El asistente recuerda la conversación    | El chat manda sus últimos 7 mensajes con cada mensaje, así que entiende correcciones y respuestas; no se guardan y se pierden al recargar. Además entiende *al día siguiente* del día de origen. | **Hecho** |
| 18    | Despliegue en Azure                      | GitHub Container Registry y Azure Container Apps (`canadacentral`, entorno `ConsumptionOnly`, una réplica) con la base en Azure Files; se apaga y enciende con un comando (ver Despliegue en Azure). | **Hecho** |

El MLP se volvió a entrenar al correr todos los notebooks: las métricas quedaron prácticamente iguales (ver la tabla de la red) y el sistema usa los pesos nuevos.

Cuando un punto se implemente se actualizan las secciones que toca (por ejemplo, el validador con la tolerancia o la capa de órdenes con el chat sin hora) y su fila de la tabla pasa a **Hecho**.
