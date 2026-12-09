"""Pruebas del servicio de la API: cada petición de punta a punta con un MLP y un LLM simulados. Ver README, sección API."""
from datetime import date, datetime, time, timedelta

import pytest

from conftest import LLMGuion, PredictorFijo, act, dias, f, plan
from studyflow.asignacion import Sesion
from studyflow.models import PlanEntrada
from studyflow.persistencia import conectar, leer_propuesta, tomar_orden_pendiente
from studyflow.interprete import Turno
from studyflow.servicio import AVISO_REEMPLAZO, CIERRE, CREADO, DESHECHO, SIN_DESHACER, Servicio

AHORA = datetime(2026, 11, 2, 8, 0)      # lunes, antes de la primera franja
HOY = AHORA.date()


def fx(n: int) -> dict:
    """Fecha n días después de hoy, como la devolvería el LLM."""
    return {"tipo": "fecha_exacta", "fecha": f(n, HOY)}


def plan_base(horas_parcial=8) -> PlanEntrada:
    """Parcial de IA (vence en 6 días) y Taller (en 5), con 18:00-21:00 los próximos 10 días."""
    return PlanEntrada(**plan([act("Parcial de IA", 6, horas_parcial, "alta", "alta", inicio=HOY), act("Taller", 5, 4, inicio=HOY)],
                              dias(0, 10, inicio=HOY)))


@pytest.fixture
def con():
    c = conectar(":memory:")
    yield c
    c.close()


def servicio(con, *ordenes, ahora=AHORA) -> tuple[Servicio, LLMGuion]:
    """Un servicio con el MLP fijo y un LLM que responde el guion."""
    llm = LLMGuion(*ordenes)
    return Servicio(con, PredictorFijo(), llm, ahora), llm


def con_plan(con) -> tuple[str, Servicio]:
    """Un estudiante con el plan base ya creado."""
    s, _ = servicio(con)
    e = s.nuevo_estudiante()
    assert s.crear_plan(e, plan_base(), reemplazar=False).tipo == "aplicada"
    return e, s


BLOQUEO_LARGO = {"accion": "bloquear_dia", "fecha": fx(1), "fecha_fin": fx(4)}       # deja el plan sin cabida


# --- Crear el plan --------------------------------------------------------------------------------
def test_crear_plan_guarda_y_cierra_sin_llm(con):
    """El plan del formulario se crea y se guarda; el horario no se narra (el estudiante ya lo ve): mensaje de cierre y ninguna llamada al LLM."""
    s, llm = servicio(con)
    e = s.nuevo_estudiante()
    r = s.crear_plan(e, plan_base(), reemplazar=False)
    assert r.tipo == "aplicada" and r.mensaje == CREADO and r.texto_horario == CIERRE
    assert r.estado.plan == plan_base() and len(r.estado.horario.sesiones) > 0 and llm.llamadas == []
    assert s.estado(e) == r.estado


def test_crear_otro_plan_pide_confirmar_el_reemplazo(con):
    """Con un plan guardado, crear otro primero avisa; solo con reemplazar=True se reemplaza."""
    e, s = con_plan(con)
    nuevo = PlanEntrada(**plan([act("Lectura", 5, 3, inicio=HOY)], dias(0, 6, inicio=HOY)))
    aviso = s.crear_plan(e, nuevo, reemplazar=False)
    assert aviso.tipo == "confirmar_reemplazo" and aviso.mensaje == AVISO_REEMPLAZO and aviso.estado.plan == plan_base()
    r = s.crear_plan(e, nuevo, reemplazar=True)
    assert r.tipo == "aplicada" and r.estado.plan == nuevo


def test_plan_invalido_no_reemplaza_el_anterior(con):
    """Si el plan nuevo se rechaza, el anterior y lo que esperaba confirmación siguen intactos."""
    e, s = con_plan(con)
    s2, _ = servicio(con, BLOQUEO_LARGO)
    assert s2.mensaje(e, "bloquea del martes al viernes").tipo == "confirmacion"
    repetido = PlanEntrada(**plan([act("A", 5, 2, inicio=HOY), act("a", 5, 2, inicio=HOY)], dias(0, 6, inicio=HOY)))
    r = s.crear_plan(e, repetido, reemplazar=True)
    assert r.tipo == "rechazada" and r.estado.plan == plan_base() and tomar_orden_pendiente(con, e) is not None


def test_primer_plan_que_no_cabe_se_resuelve_con_la_decision(con):
    """Si el primer plan no cabe, no se guarda: queda la decisión, y al recortar se guarda el plan recortado."""
    s, _ = servicio(con, {"accion": "responder_decision", "opcion": "recortar", "protegidas": []})
    e = s.nuevo_estudiante()
    r = s.crear_plan(e, plan_base(horas_parcial=20), reemplazar=False)
    assert r.tipo == "decision" and r.estado.plan is None and "cancelar" in r.estado.decision.opciones
    confirmar = s.mensaje(e, "recorta lo que haga falta")
    assert confirmar.tipo == "confirmacion" and "Quedaría así" in confirmar.mensaje
    hecho = s.confirmar(e, aceptar=True)
    assert hecho.tipo == "aplicada" and hecho.estado.plan is not None and hecho.estado.decision is None


# --- Retroalimentación ----------------------------------------------------------------------------
def test_calificar_el_plan(con):
    """Al crear el plan se guarda la propuesta del MLP; cada cambio cuenta; calificar es una vez por plan y un plan nuevo empieza de cero."""
    e, s = con_plan(con)
    prop = leer_propuesta(con, e)
    assert prop.propuesta is not None and prop.cambios == 0
    assert [a.nombre for a in prop.propuesta.actividades] == ["Parcial de IA", "Taller"] and all(a.mlp for a in prop.propuesta.actividades)
    taller = next(x for x in s.estado(e).horario.sesiones if x.actividad == "Taller" and x.dia > HOY)
    assert s.mover(e, "Taller", taller.dia, HOY + timedelta(days=3), time(19), hora_origen=taller.inicio).tipo == "aplicada"
    assert leer_propuesta(con, e).cambios == 1
    r = s.calificar(e, 2)
    assert r.tipo == "calificada" and r.estado.calificacion == 2
    assert s.calificar(e, 4).estado.calificacion == 4 and con.execute("SELECT COUNT(*) FROM retro").fetchone()[0] == 1
    fila = con.execute("SELECT estrellas, cambios, fijadas, n_actividades FROM retro").fetchone()
    assert tuple(fila) == (4, 1, 1, 2)
    assert s.crear_plan(e, plan_base(), reemplazar=True).estado.calificacion is None
    assert con.execute("SELECT COUNT(*) FROM retro").fetchone()[0] == 1                  # la del plan anterior se conserva


def test_calificar_sin_plan_y_primer_plan_con_decision(con):
    """Sin plan no hay qué calificar. Si el primer plan no cupo, la propuesta se guarda cuando la decisión se resuelve."""
    s, _ = servicio(con, {"accion": "responder_decision", "opcion": "recortar", "protegidas": []})
    e = s.nuevo_estudiante()
    assert s.calificar(e, 5).tipo == "rechazada"
    assert s.crear_plan(e, plan_base(horas_parcial=20), reemplazar=False).tipo == "decision"
    assert leer_propuesta(con, e).propuesta is None
    s.mensaje(e, "recorta lo que haga falta")
    assert s.confirmar(e, aceptar=True).tipo == "aplicada"
    prop = leer_propuesta(con, e)
    assert prop.propuesta is not None and prop.cambios == 0


# --- Mensajes del chat ----------------------------------------------------------------------------
def test_un_cambio_espera_confirmacion_y_luego_se_aplica(con):
    """Bloquear un día pide confirmación sin cambiar nada; al confirmar se aplica con el mensaje de cierre (solo el intérprete llama al LLM)."""
    e, _ = con_plan(con)
    s, llm = servicio(con, {"accion": "bloquear_dia", "fecha": fx(1)})
    antes = s.estado(e)
    r = s.mensaje(e, "el martes no puedo")
    assert r.tipo == "confirmacion" and r.mensaje.endswith("¿Confirmas?") and r.estado == antes
    hecho = s.confirmar(e, aceptar=True)
    assert hecho.tipo == "aplicada" and hecho.texto_horario == CIERRE
    assert not any(x.dia == HOY + timedelta(days=1) for x in hecho.estado.horario.sesiones)
    assert llm.llamadas == ["OrdenLLM"]


def test_no_confirmar_descarta_la_orden(con):
    """Si el estudiante no confirma, la orden se descarta y ya no hay nada que confirmar."""
    e, _ = con_plan(con)
    s, _ = servicio(con, {"accion": "bloquear_dia", "fecha": fx(1)})
    s.mensaje(e, "el martes no puedo")
    assert s.confirmar(e, aceptar=False).tipo == "descartada"
    assert s.confirmar(e, aceptar=True).tipo == "sin_pendiente"


def test_consulta_no_pide_confirmacion(con):
    """Consultar no cambia nada: responde de una vez con el redactor."""
    e, _ = con_plan(con)
    s, llm = servicio(con, {"accion": "consultar_horario", "fecha": fx(0)})
    r = s.mensaje(e, "¿qué tengo hoy?")
    assert r.tipo == "consulta" and r.texto_horario and llm.llamadas == ["OrdenLLM", "Redaccion"]


def test_fuera_de_alcance_y_aclaracion(con):
    """Un saludo o una orden incompleta se contestan sin guardar nada."""
    e, _ = con_plan(con)
    s, _ = servicio(con, {"accion": "fuera_de_alcance", "motivo": "saludo"}, {"accion": "cambiar_horas", "actividad": "Taller"})
    assert s.mensaje(e, "hola").tipo == "fuera_de_alcance"
    r = s.mensaje(e, "cambia las horas del taller")
    assert r.tipo == "aclaracion" and tomar_orden_pendiente(con, e) is None


def test_sin_plan_o_crear_desde_el_chat_se_rechaza_sin_preguntar(con):
    """Sin plan, una orden se rechaza de una vez; y el plan no se crea desde el chat, sino con el formulario."""
    s, _ = servicio(con, {"accion": "bloquear_dia", "fecha": fx(1)},
                    {"accion": "crear_plan", "actividades": [{"nombre": "Taller", "horas": 3, "fecha_limite": fx(5)}]})
    e = s.nuevo_estudiante()
    assert s.mensaje(e, "el martes no puedo").tipo == "rechazada"
    assert s.mensaje(e, "hazme un plan con el taller").tipo == "rechazada"
    assert tomar_orden_pendiente(con, e) is None


def test_decision_pendiente_se_guarda_y_se_resuelve_abriendo_tiempo(con):
    """Un bloqueo que no cabe deja una decisión; abrir tiempo pregunta cuándo y, al confirmar el tiempo nuevo, se aplica y la decisión desaparece."""
    e, _ = con_plan(con)
    s, _ = servicio(con, BLOQUEO_LARGO, {"accion": "responder_decision", "opcion": "abrir_tiempo"},
                    {"accion": "abrir_tiempo", "fecha": fx(1), "fecha_fin": fx(2), "hora_inicio": "08:00", "hora_fin": "14:00"})
    s.mensaje(e, "no puedo de martes a viernes")
    d = s.confirmar(e, aceptar=True)
    assert d.tipo == "decision" and d.estado.decision.opciones == ["abrir_tiempo", "recortar"] and d.estado.plan == plan_base()
    assert s.mensaje(e, "abro más tiempo").tipo == "pregunta"
    assert s.mensaje(e, "el martes y el miércoles puedo de 8 a 14").tipo == "confirmacion"
    r = s.confirmar(e, aceptar=True)
    assert r.tipo == "aplicada" and r.estado.decision is None


def test_recorte_que_no_alcanza_se_rechaza_antes_de_confirmar(con):
    """Si protegiendo esas actividades no alcanza, se dice de una vez y la decisión sigue abierta."""
    e, _ = con_plan(con)
    s, _ = servicio(con, BLOQUEO_LARGO, {"accion": "responder_decision", "opcion": "recortar", "protegidas": ["Parcial de IA"]})
    s.mensaje(e, "no puedo de martes a viernes")
    s.confirmar(e, aceptar=True)
    r = s.mensaje(e, "recorta, pero no toques el parcial")
    assert r.tipo == "rechazada" and "no alcanza" in r.mensaje and r.estado.decision is not None


# --- Calendario y botón no la hice ----------------------------------------------------------------
def test_mover_desde_el_calendario(con):
    """Mover se aplica de una vez (el front ya confirmó) y la sesión queda fijada; a un día pasado se rechaza."""
    e, s = con_plan(con)
    antes = s.estado(e).horario.sesiones
    taller = next(x for x in antes if x.actividad == "Taller" and x.dia > HOY)
    jueves = HOY + timedelta(days=3)                       # ese día solo hay una sesión del parcial, de 18:00 a 19:00
    r = s.mover(e, "Taller", taller.dia, jueves, time(19), hora_origen=taller.inicio)
    assert r.tipo == "aplicada" and any(x.actividad == "Taller" and x.dia == jueves and x.inicio == time(19) for x in r.estado.fijadas)
    assert [x for x in r.estado.horario.sesiones if x.actividad != "Taller"] == [x for x in antes if x.actividad != "Taller"]   # nada más se mueve
    ocupado = s.mover(e, "Taller", jueves, HOY, time(19), hora_origen=time(19))
    assert ocupado.tipo == "rechazada" and "No cabe" in ocupado.mensaje
    pasado = s.mover(e, "Taller", HOY, HOY - timedelta(days=1), None)
    assert pasado.tipo == "rechazada" and "ya pasó" in pasado.mensaje


def test_mover_un_solo_bloque_desde_el_calendario(con):
    """Con hora de origen se mueve el bloque entero que la incluye (las dos sesiones seguidas del parcial del lunes); en el calendario se une con lo que quede pegado."""
    e, s = con_plan(con)
    r = s.mover(e, "Parcial de IA", HOY, HOY + timedelta(days=5), time(19), hora_origen=time(19))
    assert r.tipo == "aplicada" and [(x.inicio, x.fin) for x in r.estado.fijadas] == [(time(19), time(20)), (time(20), time(21))]
    sabado = [b for b in r.estado.bloques if b.dia == HOY + timedelta(days=5)]
    assert [(b.actividad, b.inicio, b.fin, b.fijado) for b in sabado] == [("Parcial de IA", time(18), time(21), True)]


def test_intercambiar_desde_el_calendario(con):
    """El parcial del jueves y el taller del lunes cambian de lugar; si el taller pasara su fecha límite, se rechaza."""
    e, s = con_plan(con)
    jueves = HOY + timedelta(days=3)
    r = s.intercambiar(e, jueves, time(18), HOY, time(20))
    assert r.tipo == "aplicada" and len(r.estado.fijadas) == 2
    assert any(b.actividad == "Taller" and b.dia == jueves and (b.inicio, b.fin) == (time(18), time(19)) for b in r.estado.bloques)
    assert any(b.actividad == "Parcial de IA" and b.dia == HOY and (b.inicio, b.fin) == (time(18), time(21)) for b in r.estado.bloques)   # se une con el parcial que ya estaba
    tarde = s.intercambiar(e, jueves, time(18), HOY + timedelta(days=5), time(18))
    assert tarde.tipo == "rechazada" and "vence" in tarde.mensaje


def test_no_hecha_devuelve_las_horas(con):
    """La sesión de hoy que no se hizo sale del horario y sus horas se replanifican."""
    e, s = con_plan(con)
    hecha = s.estado(e).horario.sesiones[0]
    noche, _ = servicio(con, ahora=datetime.combine(HOY, time(22)))
    r = noche.no_hecha(e, hecha)
    assert r.tipo == "aplicada" and hecha not in r.estado.horario.sesiones
    assert noche.no_hecha(e, Sesion(actividad="Taller", dia=HOY, inicio=time(6), fin=time(7))).tipo == "rechazada"


def test_marcar_hecha_solo_sesiones_que_ya_empezaron(con):
    """Se confirma una sesión que ya empezó (sin tocar el horario) y se puede desmarcar; una futura o ajena se rechaza; un plan nuevo empieza sin marcas."""
    e, s = con_plan(con)
    primera = s.estado(e).horario.sesiones[0]
    assert s.marcar_hecha(e, primera).tipo == "rechazada"                           # todavía no empieza
    noche, llm = servicio(con, ahora=datetime.combine(primera.dia, primera.fin))
    antes = noche.estado(e).horario
    r = noche.marcar_hecha(e, primera)
    assert r.tipo == "marcada" and r.estado.hechas == [primera] and r.estado.horario == antes and llm.llamadas == []
    otra = Sesion(actividad="Taller", dia=HOY, inicio=time(6), fin=time(7))
    assert noche.marcar_hecha(e, otra).tipo == "rechazada"
    assert noche.marcar_hecha(e, primera, hecha=False).estado.hechas == []
    noche.marcar_hecha(e, primera)
    assert noche.crear_plan(e, plan_base(), reemplazar=True).estado.hechas == []


def test_no_hecha_quita_la_marca(con):
    """Si una sesión marcada se declara no hecha, sale del horario y de las hechas."""
    e, s = con_plan(con)
    primera = s.estado(e).horario.sesiones[0]
    noche, _ = servicio(con, ahora=datetime.combine(HOY, time(22)))
    noche.marcar_hecha(e, primera)
    r = noche.no_hecha(e, primera)
    assert r.tipo == "aplicada" and r.estado.hechas == []


def test_deshacer_vuelve_exactamente_al_estado_anterior(con):
    """Crear el plan no se deshace; un cambio sí, y deshacer deja el plan, el horario y las fijadas como estaban. Solo un nivel."""
    e, s = con_plan(con)
    assert s.estado(e).deshacer is None and s.deshacer(e).mensaje == SIN_DESHACER
    antes = s.estado(e)
    taller = next(x for x in antes.horario.sesiones if x.actividad == "Taller" and x.dia > HOY)
    r = s.mover(e, "Taller", taller.dia, HOY + timedelta(days=3), time(19), hora_origen=taller.inicio)
    assert r.tipo == "aplicada" and r.estado.deshacer == r.mensaje and r.estado.horario != antes.horario
    d = s.deshacer(e)
    assert d.tipo == "aplicada" and d.mensaje == DESHECHO and d.texto_horario == CIERRE
    assert (d.estado.plan, d.estado.horario, d.estado.fijadas) == (antes.plan, antes.horario, antes.fijadas) and d.estado.deshacer is None
    otra = s.deshacer(e)
    assert otra.tipo == "rechazada" and otra.mensaje == SIN_DESHACER and otra.estado.horario == antes.horario


def test_deshacer_descarta_lo_pendiente_y_un_plan_nuevo_lo_borra(con):
    """Lo que esperaba confirmación hablaba del horario que se deshace: se descarta. Un plan nuevo empieza sin nada que deshacer."""
    e, s = con_plan(con)
    s.intercambiar(e, HOY + timedelta(days=3), time(18), HOY, time(20))
    s2, _ = servicio(con, BLOQUEO_LARGO)
    assert s2.mensaje(e, "no puedo").tipo == "confirmacion"
    assert s.deshacer(e).tipo == "aplicada" and tomar_orden_pendiente(con, e) is None
    s.intercambiar(e, HOY + timedelta(days=3), time(18), HOY, time(20))
    assert s.estado(e).deshacer is not None
    assert s.crear_plan(e, plan_base(), reemplazar=True).estado.deshacer is None


def test_deshacer_por_chat(con):
    """Sin cambio guardado se responde de una vez; con cambio, la confirmación dice cuál fue y al confirmar vuelve como estaba."""
    e, s = con_plan(con)
    s1, _ = servicio(con, {"accion": "deshacer"})
    r = s1.mensaje(e, "déjalo como estaba")
    assert r.tipo == "rechazada" and r.mensaje == SIN_DESHACER and tomar_orden_pendiente(con, e) is None
    antes = s.estado(e)
    cambio = s.intercambiar(e, HOY + timedelta(days=3), time(18), HOY, time(20))
    s2, llm = servicio(con, {"accion": "deshacer"})
    r = s2.mensaje(e, "déjalo como estaba", [Turno(rol="estudiante", texto="intercambia eso"), Turno(rol="asistente", texto="Listo.")])
    assert r.tipo == "confirmacion" and cambio.mensaje in r.mensaje and "<conversacion_previa>" in llm.contenidos[0]
    d = s.confirmar(e, True)
    assert d.tipo == "aplicada" and d.estado.horario == antes.horario and d.estado.deshacer is None


def test_eliminar_plan_deja_el_estado_vacio(con):
    """Eliminar el horario borra el plan y lo pendiente, sin llamar al LLM; el estudiante puede crear uno nuevo."""
    e, s = con_plan(con)
    s2, llm = servicio(con, BLOQUEO_LARGO)
    assert s2.mensaje(e, "no puedo").tipo == "confirmacion"
    r = s2.eliminar_plan(e)
    assert r.tipo == "eliminado" and r.estado.plan is None and r.estado.horario is None and r.estado.bloques == []
    assert s.estado(e) == r.estado and tomar_orden_pendiente(con, e) is None and s.confirmar(e, True).tipo == "sin_pendiente"
    assert s.eliminar_plan(e).tipo == "eliminado"                           # sin plan tampoco falla
    assert s.crear_plan(e, plan_base(), reemplazar=False).tipo == "aplicada"        # no pide confirmar reemplazo


def test_el_redactor_cuenta_solo_de_hoy_en_adelante(con):
    """Al día siguiente, al redactor ya no le llegan las sesiones que pasaron."""
    e, _ = con_plan(con)
    manana, llm = servicio(con, {"accion": "consultar_horario"}, ahora=datetime.combine(HOY + timedelta(days=1), time(8)))
    assert manana.mensaje(e, "¿qué tengo?").tipo == "consulta"
    assert llm.llamadas == ["OrdenLLM", "Redaccion"] and "lunes 2 de noviembre" not in llm.contenidos[-1] \
        and "martes 3 de noviembre" in llm.contenidos[-1]


# --- Fase 2: el ejemplo del front que cabe en el margen de tolerancia ------------------------------
PLANTILLA = [[("18:00", "21:00")], [("14:00", "17:00")], [("18:00", "21:00")], [("14:00", "18:00")], [("14:00", "19:00")],
             [("09:00", "13:00"), ("15:00", "17:00")], []]      # la de formularioEjemplo en front/src/utils/formulario.ts (0 = lunes)


def ejemplo_margen(hoy: date) -> PlanEntrada:
    """Lo mismo que formularioEjemploMargen: desde mañana, un proyecto al que le falta 1 h y dos actividades holgadas."""
    disp = {d: PLANTILLA[d.weekday()] for d in (hoy + timedelta(days=i) for i in range(1, 15)) if PLANTILLA[d.weekday()]}
    dias_ = sorted(disp)
    horas = k = 0
    while horas < 12:
        horas += sum((int(b[:2]) * 60 + int(b[3:]) - int(a[:2]) * 60 - int(a[3:])) / 60 for a, b in disp[dias_[k]])
        k += 1
    entrega = lambda n: dias_[n - 1] + timedelta(days=1)
    return PlanEntrada(actividades=[act("Proyecto final", 0, horas + 1, "alta", "alta", inicio=entrega(k)),
                                    act("Taller Bases de Datos", 0, 3, inicio=entrega(k + 3)), act("Lectura inglés", 0, 2, "baja", "baja", inicio=entrega(k + 5))],
                       disponibilidad=[{"dia": d, "franjas": [{"inicio": a, "fin": b} for a, b in fr]} for d, fr in disp.items()], duracion_sesion=90)


@pytest.mark.parametrize("dia", range(7), ids=["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"])
def test_ejemplo_del_front_cabe_en_el_margen(con, dia):
    """Cualquier día de la semana y a cualquier hora, el ejemplo con margen se crea con 1 h del proyecto sin asignar y un aviso."""
    hoy = HOY + timedelta(days=dia)
    s, _ = servicio(con, ahora=datetime.combine(hoy, time(22)))
    e = s.nuevo_estudiante()
    r = s.crear_plan(e, ejemplo_margen(hoy), reemplazar=False)
    assert r.tipo == "aplicada", r.mensaje
    assert {x.nombre: x.horas_faltantes for x in r.estado.horario.actividades if x.horas_faltantes} == {"Proyecto final": 1}
    assert len(r.avisos) == 1 and "dentro del margen de tolerancia" in r.avisos[0]
