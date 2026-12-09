"""Servicio: lo que hace la API en cada petición (persistencia, intérprete, capa de órdenes y redactor), sin HTTP. Ver README, sección API."""
import sqlite3
from datetime import date, datetime, time
from typing import Literal

from pydantic import BaseModel

from studyflow.asignacion import ResultadoAsignacion, Sesion
from studyflow.interprete import Llamar, Opcion, Orden, OrdenValida, Turno, contexto_del_plan, interpretar
from studyflow.models import PlanEntrada
from studyflow.ordenes import Decision, PlanVigente, Predictor, ResultadoOrden, _bloques, aplicar, crear_plan, marcar_no_hecha, \
    proponer_recorte, texto_recorte
from studyflow.persistencia import (borrar_anterior, borrar_hechas, cargar_plan, contar_cambio, descartar_decision_pendiente, descartar_orden_pendiente,
                                    eliminar_plan, guardar_decision_pendiente, guardar_orden_pendiente, guardar_plan, guardar_propuesta,
                                    guardar_anterior, guardar_retro, iniciar_propuesta, leer_anterior, leer_decision_pendiente, leer_hechas,
                                    leer_propuesta, marcar_hecha,
                                    nuevo_estudiante, tomar_orden_pendiente)
from studyflow.redactor import redactar
from studyflow.retroalimentacion import armar_retro, propuesta

AVISO_REEMPLAZO = "Ya tienes un plan. Si creas uno nuevo, el anterior y sus cambios se eliminarán. ¿Quieres continuar?"
ELIMINADO = "Listo, eliminé tu horario. Cuando quieras, crea uno nuevo con el formulario."
CALIFICADA = "¡Gracias! Guardé tu calificación de este horario."
CIERRE = "Este es tu horario final. Si quieres modificar, agregar o eliminar algo, estoy listo para ayudarte."   # tras crear o cambiar: el horario ya se ve
CREADO = "Listo, armé tu horario."
SIN_PENDIENTE = "No tengo ningún cambio esperando tu confirmación (o pasaron más de 30 minutos). Pídemelo de nuevo."
DESHECHO = "Listo, tu horario volvió a como estaba antes del último cambio."
SIN_DESHACER = ("No hay un cambio para deshacer: solo puedo volver al último cambio, y ya lo deshice o todavía no has hecho ninguno. "
                "Si quieres empezar de cero, crea tu horario de nuevo con el formulario.")


class DecisionVista(BaseModel):
    """Lo que el front muestra de una decisión pendiente."""

    opciones: list[Opcion]
    faltan_horas: float
    fecha_critica: date


class Bloque(BaseModel):
    """Sesiones seguidas de la misma actividad en un día, como las muestra el calendario."""

    actividad: str
    dia: date
    inicio: time
    fin: time
    fijado: bool          # tiene al menos una sesión fijada


class Estado(BaseModel):
    """Lo que el front pinta: el plan, el horario completo (y agrupado en bloques), las sesiones fijadas y la decisión pendiente."""

    plan: PlanEntrada | None = None
    horario: ResultadoAsignacion | None = None
    bloques: list[Bloque] = []
    fijadas: list[Sesion] = []
    decision: DecisionVista | None = None
    calificacion: int | None = None     # estrellas que el estudiante le dio a este plan, si ya lo calificó
    hechas: list[Sesion] = []           # sesiones que el estudiante confirmó como hechas
    deshacer: str | None = None         # el último cambio, si se puede deshacer (solo uno)


class Respuesta(BaseModel):
    """Respuesta de toda petición que puede cambiar algo."""

    tipo: Literal["confirmacion", "confirmar_reemplazo", "aplicada", "decision", "pregunta", "consulta", "cancelada", "descartada",
                  "rechazada", "aclaracion", "fuera_de_alcance", "sin_pendiente", "eliminado", "calificada", "marcada"]
    mensaje: str
    texto_horario: str | None = None    # consulta: el horario contado por el redactor (o su plantilla); al crear o cambiar, el mensaje de cierre
    avisos: list[str] = []
    estado: Estado


class Servicio:
    """Una petición: la conexión, el MLP, la función del LLM y la hora del servidor."""

    def __init__(self, con: sqlite3.Connection, mlp: Predictor, llamar: Llamar, ahora: datetime):
        self.con, self.mlp, self.llamar, self.ahora = con, mlp, llamar, ahora

    # --- Lectura -----------------------------------------------------------------------------------
    def nuevo_estudiante(self) -> str:
        """Registra un estudiante anónimo y devuelve su identificador."""
        return nuevo_estudiante(self.con)

    def _cargar(self, e: str) -> tuple[PlanVigente | None, Decision | None]:
        """Plan vigente y decisión pendiente. Si el primer plan no cupo, el vigente es el propuesto de la decisión."""
        g, d = cargar_plan(self.con, e), leer_decision_pendiente(self.con, e)
        vigente = PlanVigente(plan=g.plan, horario=g.horario, fijadas=g.fijadas) if g else None
        return vigente or (d.propuesto if d else None), d

    def estado(self, e: str) -> Estado:
        """El estado guardado del estudiante."""
        g, d = cargar_plan(self.con, e), leer_decision_pendiente(self.con, e)
        vista = DecisionVista(opciones=d.opciones, faltan_horas=d.faltan_horas, fecha_critica=d.fecha_critica) if d else None
        if g is None:
            return Estado(decision=vista)
        bloques = [Bloque(actividad=b[0].actividad, dia=b[0].dia, inicio=b[0].inicio, fin=b[-1].fin, fijado=any(s in g.fijadas for s in b))
                   for b in _bloques(g.horario.sesiones)]
        prop = leer_propuesta(self.con, e)
        anterior = leer_anterior(self.con, e)
        return Estado(plan=g.plan, horario=g.horario, bloques=bloques, fijadas=g.fijadas, decision=vista,
                      calificacion=prop.estrellas if prop else None, hechas=leer_hechas(self.con, e, g.horario.sesiones),
                      deshacer=anterior.cambio if anterior else None)

    # --- Peticiones --------------------------------------------------------------------------------
    def crear_plan(self, e: str, plan: PlanEntrada, reemplazar: bool) -> Respuesta:
        """Plan nuevo desde el formulario; si ya hay uno, primero se pide confirmar el reemplazo."""
        if cargar_plan(self.con, e) is not None and not reemplazar:
            return Respuesta(tipo="confirmar_reemplazo", mensaje=AVISO_REEMPLAZO, estado=self.estado(e))
        r = crear_plan(plan, self.ahora, self.mlp)
        if r.tipo != "rechazada":
            descartar_orden_pendiente(self.con, e)      # hablaba del plan anterior; la decisión la reemplaza _guardar
            iniciar_propuesta(self.con, e)              # plan nuevo: espera su propuesta y su calificación
            borrar_hechas(self.con, e)
            borrar_anterior(self.con, e)                # un plan nuevo no se deshace
        if r.tipo == "aplicada":
            r.mensaje = CREADO
        return self._guardar(e, r, deshacible=False)

    def mensaje(self, e: str, texto: str, historial: list[Turno] | None = None) -> Respuesta:
        """Un mensaje del chat: se interpreta (con los últimos mensajes de la página, que no se guardan) y, si cambia algo, queda esperando confirmación."""
        vigente, d = self._cargar(e)
        base = d.propuesto if d else vigente          # con una decisión abierta, las órdenes se aplican sobre el plan propuesto
        r = interpretar(texto, contexto_del_plan(base.plan if base else None, self.ahora.date(), d.opciones if d else None), self.llamar,
                        historial)
        if not isinstance(r, OrdenValida):
            return Respuesta(tipo=r.tipo, mensaje=r.mensaje, estado=self.estado(e))
        if r.orden.accion == "deshacer":              # no es una orden de la capa de órdenes: la resuelve el servicio con la copia guardada
            anterior = leer_anterior(self.con, e)
            if anterior is None or cargar_plan(self.con, e) is None:
                return Respuesta(tipo="rechazada", mensaje=SIN_DESHACER, estado=self.estado(e))
            guardar_orden_pendiente(self.con, e, r.orden)
            return Respuesta(tipo="confirmacion", estado=self.estado(e),
                             mensaje=f"Entendí: volver a como estaba tu horario antes del último cambio ({anterior.cambio}). ¿Confirmas?")
        if not r.requiere_confirmacion or vigente is None or r.orden.accion == "crear_plan":
            return self._guardar(e, aplicar(vigente, r.orden, self.ahora, self.mlp, d))     # sin plan o desde el chat: se rechaza sin preguntar
        confirmacion = r.confirmacion
        if r.orden.accion == "responder_decision" and r.orden.opcion == "recortar":
            recorte = proponer_recorte(d, r.orden.protegidas, self.ahora, self.mlp)
            if not recorte.alcanza:
                return Respuesta(tipo="rechazada", estado=self.estado(e),
                                 mensaje="Recortando solo las actividades que no protegiste no alcanza. Protege menos actividades o abre más tiempo.")
            confirmacion = confirmacion.replace(" ¿Confirmas?", f" Quedaría así: {texto_recorte(recorte)} ¿Confirmas?")
        guardar_orden_pendiente(self.con, e, r.orden)
        return Respuesta(tipo="confirmacion", mensaje=confirmacion, estado=self.estado(e))

    def confirmar(self, e: str, aceptar: bool) -> Respuesta:
        """El estudiante confirma (se aplica) o no (se descarta) la orden que esperaba."""
        if not aceptar:
            descartar_orden_pendiente(self.con, e)
            return Respuesta(tipo="descartada", mensaje="Listo, no hice ningún cambio.", estado=self.estado(e))
        orden = tomar_orden_pendiente(self.con, e)
        if orden is None:
            return Respuesta(tipo="sin_pendiente", mensaje=SIN_PENDIENTE, estado=self.estado(e))
        if orden.accion == "deshacer":
            return self.deshacer(e)
        vigente, d = self._cargar(e)
        return self._guardar(e, aplicar(vigente, orden, self.ahora, self.mlp, d))

    def mover(self, e: str, actividad: str, dia_origen: date, dia_destino: date, hora_inicio: time | None,
              hora_origen: time | None = None) -> Respuesta:
        """Mover desde el calendario (con `hora_origen`, solo ese bloque): el front ya pidió confirmación, así que se aplica de una vez."""
        vigente, d = self._cargar(e)
        orden = Orden(accion="mover_sesion", actividad=actividad, dia_origen=dia_origen, dia_destino=dia_destino, hora_inicio=hora_inicio,
                      hora_origen=hora_origen)
        return self._guardar(e, aplicar(vigente, orden, self.ahora, self.mlp, d))

    def intercambiar(self, e: str, dia_a: date, hora_a: time, dia_b: date, hora_b: time) -> Respuesta:
        """Intercambiar dos bloques desde el calendario (cada hora puede ser cualquiera dentro de su bloque); también se aplica de una vez."""
        vigente, d = self._cargar(e)
        orden = Orden(accion="intercambiar_sesiones", dia_origen=dia_a, hora_origen=hora_a, dia_destino=dia_b, hora_inicio=hora_b)
        return self._guardar(e, aplicar(vigente, orden, self.ahora, self.mlp, d))

    def no_hecha(self, e: str, sesion: Sesion) -> Respuesta:
        """Botón no la hice: sus horas vuelven a lo pendiente y se replanifica."""
        vigente, d = self._cargar(e)
        if vigente is None:
            return Respuesta(tipo="rechazada", mensaje="Todavía no tienes un plan.", estado=self.estado(e))
        r = marcar_no_hecha(vigente, sesion, self.ahora, self.mlp, d)
        if r.tipo == "aplicada":
            marcar_hecha(self.con, e, sesion, hecha=False)
        return self._guardar(e, r)

    def marcar_hecha(self, e: str, sesion: Sesion, hecha: bool = True) -> Respuesta:
        """Botón hecha: confirma (o desmarca) una sesión del horario que ya empezó. No replanifica nada."""
        g = cargar_plan(self.con, e)
        if g is None or sesion not in g.horario.sesiones:
            return Respuesta(tipo="rechazada", mensaje="Esa sesión no está en tu horario.", estado=self.estado(e))
        if datetime.combine(sesion.dia, sesion.inicio) > self.ahora:
            return Respuesta(tipo="rechazada", mensaje="Solo puedes marcar como hecha una sesión que ya empezó.", estado=self.estado(e))
        marcar_hecha(self.con, e, sesion, hecha)
        mensaje = f"¡Bien! Marqué la sesión de {sesion.actividad} como hecha." if hecha else f"Listo, la sesión de {sesion.actividad} ya no está marcada como hecha."
        return Respuesta(tipo="marcada", mensaje=mensaje, estado=self.estado(e))

    def deshacer(self, e: str) -> Respuesta:
        """Botón deshacer (y el chat, ya confirmado): vuelve exactamente al estado antes del último cambio. Solo un nivel."""
        anterior = leer_anterior(self.con, e)
        if anterior is None or cargar_plan(self.con, e) is None:
            return Respuesta(tipo="rechazada", mensaje=SIN_DESHACER, estado=self.estado(e))
        g = anterior.guardado
        descartar_orden_pendiente(self.con, e)          # hablaba del horario que se deshace; guardar_plan borra también la decisión
        guardar_plan(self.con, e, g.plan, g.fecha_inicio, g.horario, g.fijadas)
        borrar_anterior(self.con, e)                    # deshacer otra vez no retrocede más
        prop = leer_propuesta(self.con, e)
        if prop is not None and (prop.propuesta is not None or prop.retro_id is not None):
            contar_cambio(self.con, e)
        return Respuesta(tipo="aplicada", mensaje=DESHECHO, texto_horario=CIERRE, estado=self.estado(e))

    def calificar(self, e: str, estrellas: int) -> Respuesta:
        """Botón ya quedó: guarda las estrellas con lo que propuso el MLP y el horario vigente, sin nombres. Una por plan: se reemplaza."""
        g = cargar_plan(self.con, e)
        if g is None:
            return Respuesta(tipo="rechazada", mensaje="Todavía no tienes un horario para calificar.", estado=self.estado(e))
        prop = leer_propuesta(self.con, e)
        retro = armar_retro(estrellas, g.plan, g.horario, g.fijadas, prop.propuesta if prop else None,
                            prop.cambios if prop and prop.propuesta else None, getattr(self.mlp, "version", "desconocido"), self.ahora.date())
        guardar_retro(self.con, e, retro)
        return Respuesta(tipo="calificada", mensaje=CALIFICADA, estado=self.estado(e))

    def eliminar_plan(self, e: str) -> Respuesta:
        """Botón eliminar horario: borra el plan y lo pendiente; si no había plan, no pasa nada."""
        eliminar_plan(self.con, e)
        return Respuesta(tipo="eliminado", mensaje=ELIMINADO, estado=self.estado(e))

    # --- Resultado de la capa de órdenes -----------------------------------------------------------
    def _guardar(self, e: str, r: ResultadoOrden, deshacible: bool = True) -> Respuesta:
        """Guarda lo que corresponde según el resultado y, si hay horario que mostrar, lo redacta. Un cambio sobre un plan que ya existía
        guarda antes una copia del estado, para poder deshacerlo."""
        texto = None
        if r.tipo == "aplicada":
            previo = cargar_plan(self.con, e) if deshacible else None
            guardar_plan(self.con, e, r.vigente.plan, self.ahora.date(), r.vigente.horario, r.vigente.fijadas)
            if previo is not None:
                guardar_anterior(self.con, e, previo, r.mensaje)
            self._retro_al_aplicar(e, r)
            texto = CIERRE                              # el estudiante ya ve el horario: no se narra (ni se llama al LLM)
        elif r.tipo in ("decision", "pregunta"):
            guardar_decision_pendiente(self.con, e, r.decision)
        elif r.tipo == "cancelada":
            descartar_decision_pendiente(self.con, e)
        elif r.tipo == "consulta":
            texto = self._redactar(r.horario)
        return Respuesta(tipo=r.tipo, mensaje=r.mensaje, texto_horario=texto, avisos=r.avisos, estado=self.estado(e))

    def _retro_al_aplicar(self, e: str, r: ResultadoOrden) -> None:
        """La primera asignación de un plan nuevo guarda su propuesta; las siguientes cuentan como cambios."""
        prop = leer_propuesta(self.con, e)
        if prop is None:
            return
        if prop.propuesta is None and prop.retro_id is None:
            guardar_propuesta(self.con, e, propuesta(r.vigente.plan, r.vigente.horario, r.mlp, self.ahora.date()))
        else:
            contar_cambio(self.con, e)

    def _redactar(self, horario: ResultadoAsignacion) -> str:
        """El horario de hoy en adelante, contado por el redactor (si el LLM falla o inventa algo, la plantilla)."""
        hoy = self.ahora.date()
        return redactar(horario.model_copy(update={"sesiones": [s for s in horario.sesiones if s.dia >= hoy]}), self.llamar).texto
