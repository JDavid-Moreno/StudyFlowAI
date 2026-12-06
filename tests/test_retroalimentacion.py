"""Retroalimentación: propuesta del MLP, reparto por tramos, filas sin nombres y su persistencia. Ver StudyFlow_Persistencia.ipynb, paso 8."""
from datetime import time, timedelta

import pytest

from conftest import INICIO, PredictorFijo, act, dias, plan
from studyflow.asignacion import EstadoAsignacion, ResultadoAsignacion, ResumenActividad, Sesion, desviar
from studyflow.mlp import entradas_crudas
from studyflow.models import PlanEntrada
from studyflow.persistencia import (conectar, contar_cambio, eliminar_plan, guardar_plan, guardar_propuesta, guardar_retro,
                                    iniciar_propuesta, leer_propuesta, nuevo_estudiante)
from studyflow.retroalimentacion import armar_retro, propuesta, reparto, uso_mlp
from studyflow.validador import urgentes


def ses(nombre, n, ini, fin):
    return Sesion(actividad=nombre, dia=INICIO + timedelta(days=n), inicio=time(*ini), fin=time(*fin))


def resumen(nombre, horas, asignadas):
    return ResumenActividad(nombre=nombre, prioridad=0.5, horas_solicitadas=horas, horas_asignadas=asignadas,
                            horas_faltantes=horas - asignadas, estado=EstadoAsignacion.ASIGNADA if horas == asignadas else EstadoAsignacion.PARCIAL)


# --- reparto ----------------------------------------------------------------------------------------
def test_reparto_por_tramos():
    """9 días con tiempo antes de la entrega: tres tramos de 3 días."""
    p = PlanEntrada(**plan([act("Taller", 9, 5)], dias(0, 9)))
    sesiones = [ses("Taller", 0, (18, 0), (19, 0)), ses("Taller", 4, (18, 0), (20, 0)), ses("Taller", 8, (18, 0), (19, 30)), ses("Otra", 1, (18, 0), (21, 0))]
    assert reparto(p, sesiones, INICIO, "Taller", INICIO + timedelta(days=9)) == [1, 2, 1.5]


def test_reparto_con_un_dia_que_ya_no_tiene_disponibilidad():
    """Si el día 4 se bloqueó después, los tramos son [0, 1, 2], [3, 5, 6], [7, 8] y su sesión cae en el segundo."""
    p = PlanEntrada(**plan([act("Taller", 9, 5)], [d for n, d in enumerate(dias(0, 9)) if n != 4]))
    assert reparto(p, [ses("Taller", 4, (18, 0), (20, 0))], INICIO, "Taller", INICIO + timedelta(days=9)) == [0, 2, 0]


# --- uso del MLP ------------------------------------------------------------------------------------
def test_uso_mlp_con_una_urgente():
    """Las entradas de la normal son las que vio el MLP (sin la urgente); la urgente lleva su predicción fija."""
    p = PlanEntrada(**plan([act("Taller", 7, 6), act("Quiz", 2, 2)], dias(0, 10)))
    urg = urgentes(p, INICIO)
    uso = uso_mlp(p, INICIO, desviar(p, INICIO, PredictorFijo()), urg)
    taller, quiz = uso
    sin_quiz = p.model_copy(update={"actividades": [p.actividades[0]]})
    assert not taller.urgente and taller.entradas == entradas_crudas(sin_quiz, INICIO)[0]
    assert taller.entradas == {"dias": 7, "horas": 6, "ventana": 21, "carga": 6 / 21}
    assert quiz.urgente and quiz.prioridad == 1 and quiz.perfil == [1, 0, 0] and quiz.entradas["dias"] == 2


# --- filas sin nombres ------------------------------------------------------------------------------
def ejemplo():
    """Propuesta con A y B; después A se quitó, B cambió de horas y se agregó C."""
    p0 = PlanEntrada(**plan([act("A", 6, 3), act("B", 9, 3, "alta")], dias(0, 10)))
    h0 = ResultadoAsignacion(sesiones=[ses("A", 0, (18, 0), (21, 0)), ses("B", 1, (18, 0), (21, 0))], actividades=[resumen("A", 3, 3), resumen("B", 3, 3)])
    uso = uso_mlp(p0, INICIO, desviar(p0, INICIO, PredictorFijo()), set())
    prop = propuesta(p0, h0, uso, INICIO)
    p1 = PlanEntrada(**plan([act("B", 9, 4, "alta"), act("C", 8, 1)], dias(0, 10)))
    h1 = ResultadoAsignacion(sesiones=[ses("B", 1, (18, 0), (21, 0)), ses("B", 7, (18, 0), (19, 0)), ses("C", 2, (18, 0), (19, 0))],
                             actividades=[resumen("B", 4, 4), resumen("C", 1, 1)])
    return prop, p1, h1


def test_armar_retro():
    prop, p1, h1 = ejemplo()
    r = armar_retro(4, p1, h1, [h1.sesiones[1]], prop, 3, "abc", INICIO)
    b, c, a = r.actividades
    assert (r.estrellas, r.n_actividades, r.cambios, r.fijadas, r.dia_semana, r.horas_disponibles) == (4, 2, 3, 1, INICIO.weekday(), 30)
    assert b.en_propuesta and b.en_final and b.prioridad == "alta" and b.propuesto == [3, 0, 0] and b.final == [3, 0, 1]
    assert b.prioridad_mlp is not None and b.perfil and b.x_horas == 3 and b.horas_solicitadas == 4 and b.estado == "asignada"
    assert not c.en_propuesta and c.en_final and c.prioridad_mlp is None and c.propuesto is None and c.final == [1, 0, 0]
    assert a.en_propuesta and not a.en_final and a.final is None and a.propuesto == [3, 0, 0]
    assert not any(n in r.model_dump_json() for n in ('"A"', '"B"', '"C"'))          # ningún nombre de actividad


def test_retro_sin_propuesta():
    """Un plan anterior a la retroalimentación: todo lo del MLP queda vacío y los cambios no se conocen."""
    _, p1, h1 = ejemplo()
    r = armar_retro(2, p1, h1, [], None, None, "abc", INICIO)
    assert r.cambios is None and all(not x.en_propuesta and x.prioridad_mlp is None for x in r.actividades)


# --- persistencia -----------------------------------------------------------------------------------
@pytest.fixture
def con():
    c = conectar(":memory:")
    yield c
    c.close()


def test_propuesta_una_vez_y_cambios(con):
    prop, p1, h1 = ejemplo()
    e = nuevo_estudiante(con)
    assert leer_propuesta(con, e) is None
    iniciar_propuesta(con, e)
    contar_cambio(con, e)                                            # sin propuesta todavía: no cuenta
    assert guardar_propuesta(con, e, prop) and not guardar_propuesta(con, e, prop)
    contar_cambio(con, e)
    contar_cambio(con, e)
    g = leer_propuesta(con, e)
    assert g.propuesta == prop and g.cambios == 2 and g.retro_id is None and g.estrellas is None


def test_una_calificacion_por_plan(con):
    """Calificar de nuevo reemplaza la anterior con el mismo identificador; un plan nuevo empieza sin calificación y la anterior queda."""
    prop, p1, h1 = ejemplo()
    e = nuevo_estudiante(con)
    guardar_plan(con, e, p1, INICIO, h1)
    iniciar_propuesta(con, e)
    guardar_propuesta(con, e, prop)
    primero = guardar_retro(con, e, armar_retro(2, p1, h1, [], prop, 0, "abc", INICIO))
    segundo = guardar_retro(con, e, armar_retro(4, p1, h1, [], prop, 1, "abc", INICIO))
    assert primero == segundo and leer_propuesta(con, e).estrellas == 4
    assert con.execute("SELECT COUNT(*) FROM retro").fetchone()[0] == 1
    assert con.execute("SELECT COUNT(*) FROM retro_actividades").fetchone()[0] == 3
    iniciar_propuesta(con, e)
    assert leer_propuesta(con, e).estrellas is None
    guardar_retro(con, e, armar_retro(5, p1, h1, [], None, None, "abc", INICIO))
    assert con.execute("SELECT COUNT(*) FROM retro").fetchone()[0] == 2
    assert not guardar_propuesta(con, e, prop)                       # ya calificado sin propuesta: no se le pega una tardía


def test_la_calificacion_no_se_liga_al_estudiante(con):
    """Al eliminar el plan la calificación queda, y en retro no hay nada del estudiante ni de las actividades."""
    prop, p1, h1 = ejemplo()
    e = nuevo_estudiante(con)
    guardar_plan(con, e, p1, INICIO, h1)
    iniciar_propuesta(con, e)
    guardar_propuesta(con, e, prop)
    guardar_retro(con, e, armar_retro(3, p1, h1, [], prop, 0, "abc", INICIO))
    eliminar_plan(con, e)
    assert leer_propuesta(con, e) is None
    filas = [tuple(f) for t in ("retro", "retro_actividades") for f in con.execute(f"SELECT * FROM {t}")]
    assert len(filas) == 4 and not any(v in (e, "A", "B", "C") for f in filas for v in f)
