# Arreglos del front, mover bloques a la hora elegida y botón eliminar horario

## Qué cambia

- **Paso 1 del formulario:** la duración máxima de la sesión va primero y el máximo de horas por día después, con el mismo tamaño y alineación.
- **Semanas del calendario:** botones *Anterior* y *Siguiente*, y cada semana tiene un rótulo legible (por ejemplo *Semana 1 · 1-6 dic*).
- **Mover bloques a la hora elegida:** desde el calendario, el bloque queda en la hora donde se suelta (redondeada a 30 min) y no se replanifica nada más.
  - Backend: `mover_sesion` es directo cuando llegan `hora_origen` y `hora_inicio`. Si el destino choca con otra sesión, se rechaza.
  - Por chat se conserva el comportamiento anterior, que replanifica con el MLP.
- **Botón *Eliminar horario*:** abajo a la derecha del calendario, en azul y con confirmación.
  - Nueva ruta `DELETE /plan` que borra el plan, el horario y lo pendiente (orden y decisión). El identificador del estudiante se conserva.
  - Nuevo tipo de respuesta `eliminado` y CORS con `DELETE`.
  - Cliente real y simulado del front, y reinicio del formulario y del estado al confirmar.
- **Dependencias:** Vite sube a 6.4.6 y `npm audit` queda en 0 vulnerabilidades.
- **Documentación:** README y `front/README.md` actualizados (rutas, tipos de respuesta, conteo de pruebas) y sección nueva "Fase 2" con lo que viene.

## Pruebas

- `336 passed, 30 deselected`. Los 30 apartados son las pruebas con el LLM real, que necesitan la clave de OpenAI.
- Pruebas nuevas: mover un bloque a una hora exacta sin replanificar, y eliminar plan en persistencia (2), servicio (1) y API (1, incluye CORS).
- `tsc --noEmit` y `npm run build` pasan.

## Fuera de este PR

Siguen pendientes de la fase 2: mover por chat sin hora, tolerancia de factibilidad, contexto del resumen del plan para el LLM, actividades que vencen en 1 o 2 días, recolección de retroalimentación y despliegue.

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01W3NpoGGVCvMGjNRk3uSLXG
