"""Pruebas de la persistencia. Ver StudyFlow_Persistencia.ipynb, pasos 2.1, 3.2, 4.1, 4.2 y 6."""
import random
import sqlite3
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

from conftest import INICIO, act, dias, f, franjas, plan
from studyflow.asignacion import Prediccion, ResultadoAsignacion, asignar
from studyflow.interprete import Orden
from studyflow.models import PlanEntrada
from studyflow.ordenes import Decision, PlanVigente
from studyflow.persistencia import (cargar_plan, conectar, descartar_decision_pendiente, descartar_orden_pendiente, eliminar_plan,
                                    existe_estudiante, guardar_decision_pendiente, guardar_orden_pendiente, guardar_plan, leer_decision_pendiente,
                                    nuevo_estudiante, tomar_orden_pendiente)
from studyflow.validador import Estado, validar


# --- Esquema --------------------------------------------------------------------------------------
def base() -> sqlite3.Connection:
    """Base nueva en memoria para una prueba."""
    return conectar(":memory:")


def contar(con: sqlite3.Connection, tabla: str) -> int:
    """Número de filas de una tabla."""
    return con.execute(f"SELECT COUNT(*) FROM {tabla}").fetchone()[0]


def falla_integridad(fn, fragmento: str):
    """Comprueba que la base rechace fn con un error que contiene el fragmento."""
    try:
        fn()
    except sqlite3.IntegrityError as e:
        assert fragmento in str(e), str(e)
        return
    raise AssertionError(f"la base debía rechazarlo ({fragmento})")


def test_crea_todas_las_tablas():
    """conectar crea todas las tablas del esquema."""
    tablas = {fila["name"] for fila in base().execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert tablas == {"estudiantes", "planes", "actividades", "franjas", "sesiones", "resumen", "orden_pendiente", "decision_pendiente",
                      "propuesta", "retro", "retro_actividades", "ultima_visita", "sesiones_hechas", "plan_anterior"}


def test_reconectar_no_borra_nada():
    """Abrir otra vez el mismo archivo conserva los datos, porque las tablas solo se crean si faltan."""
    ruta = str(Path(tempfile.mkdtemp()) / "prueba.db")
    con = conectar(ruta)
    con.execute("INSERT INTO estudiantes VALUES ('e1', '2026-10-25T10:00:00')")
    con.commit()
    con.close()
    assert conectar(ruta).execute("SELECT id FROM estudiantes").fetchone()["id"] == "e1"


def test_llaves_foraneas_activas():
    """La base no acepta un plan de un estudiante que no existe."""
    con = base()
    falla_integridad(lambda: con.execute("INSERT INTO planes VALUES ('nadie', '2026-10-25', 60, NULL, '2026-10-25T10:00:00')"), "FOREIGN KEY")


def test_checks_rechazan_valores_invalidos():
    """Los CHECK del esquema frenan una duración, un nivel, una franja y una marca de fijada inválidos."""
    con = base()
    con.execute("INSERT INTO estudiantes VALUES ('e1', '2026-10-25T10:00:00')")
    falla_integridad(lambda: con.execute("INSERT INTO planes VALUES ('e1', '2026-10-25', 45, NULL, '2026-10-25T10:00:00')"), "CHECK")
    con.execute("INSERT INTO planes VALUES ('e1', '2026-10-25', 60, NULL, '2026-10-25T10:00:00')")
    falla_integridad(lambda: con.execute("INSERT INTO actividades VALUES ('e1', 0, 'Taller', 'urgente', 'media', '2026-10-30', 3)"), "CHECK")
    falla_integridad(lambda: con.execute("INSERT INTO franjas VALUES ('e1', '2026-10-26', '21:00:00', '18:00:00')"), "CHECK")
    falla_integridad(lambda: con.execute("INSERT INTO sesiones VALUES ('e1', '2026-10-26', '18:00:00', '19:00:00', 'Taller', 2)"), "CHECK")


def test_borrar_el_plan_borra_todo_lo_suyo():
    """Con ON DELETE CASCADE, al borrar un plan se van sus actividades y franjas."""
    con = base()
    con.execute("INSERT INTO estudiantes VALUES ('e1', '2026-10-25T10:00:00')")
    con.execute("INSERT INTO planes VALUES ('e1', '2026-10-25', 60, NULL, '2026-10-25T10:00:00')")
    con.execute("INSERT INTO actividades VALUES ('e1', 0, 'Taller', 'media', 'media', '2026-10-30', 3)")
    con.execute("INSERT INTO franjas VALUES ('e1', '2026-10-26', '18:00:00', '21:00:00')")
    con.execute("DELETE FROM planes WHERE estudiante_id = 'e1'")
    assert contar(con, "actividades") == contar(con, "franjas") == 0 and contar(con, "estudiantes") == 1


def test_borrar_al_estudiante_borra_lo_que_espera():
    """Al borrar un estudiante se van también su orden y su decisión pendientes."""
    con = base()
    con.execute("INSERT INTO estudiantes VALUES ('e1', '2026-10-25T10:00:00')")
    con.execute("INSERT INTO orden_pendiente VALUES ('e1', '{}', '2026-10-25T10:00:00')")
    con.execute("INSERT INTO decision_pendiente VALUES ('e1', '{}', '2026-10-25T10:00:00')")
    con.execute("DELETE FROM estudiantes WHERE id = 'e1'")
    assert contar(con, "orden_pendiente") == contar(con, "decision_pendiente") == 0


# --- Datos de prueba ------------------------------------------------------------------------------
PREDS_EJEMPLO = [Prediccion(prioridad=0.87, perfil=[0.45, 0.35, 0.20]), Prediccion(prioridad=0.55, perfil=[0.30, 0.40, 0.30])]
UNIF = [1 / 3] * 3


def ejemplo() -> tuple[PlanEntrada, ResultadoAsignacion]:
    """Plan del paso 4 de la asignación (Parcial de IA y Taller) con su horario."""
    p = PlanEntrada(**plan([act("Parcial de IA", 6, 8, "alta", "alta"), act("Taller", 5, 4)], dias(0, 10)))
    return p, asignar(p, PREDS_EJEMPLO, INICIO)


def normalizar(p: PlanEntrada) -> PlanEntrada:
    """El plan como vuelve de la base: sin días vacíos y con días y franjas en orden."""
    disp = [d.model_copy(update={"franjas": sorted(d.franjas, key=lambda fr: fr.inicio)}) for d in p.disponibilidad if d.franjas]
    return p.model_copy(update={"disponibilidad": sorted(disp, key=lambda d: d.dia)})


# --- Guardar y cargar -----------------------------------------------------------------------------
def test_estudiante_nuevo_sin_plan():
    """Un estudiante recién creado existe, tiene un identificador de 32 caracteres y aún no tiene plan."""
    con = base()
    e1, e2 = nuevo_estudiante(con), nuevo_estudiante(con)
    assert e1 != e2 and len(e1) == 32
    assert existe_estudiante(con, e1) and not existe_estudiante(con, "no-existe")
    assert cargar_plan(con, e1) is None


def test_guardar_y_cargar_devuelve_lo_mismo():
    """Lo que se carga es igual a lo que se guardó: plan, fecha de inicio y horario."""
    con = base()
    e = nuevo_estudiante(con)
    p, r = ejemplo()
    guardar_plan(con, e, p, INICIO, r)
    g = cargar_plan(con, e)
    assert g.plan == p and g.fecha_inicio == INICIO and g.horario == r


def test_guardar_otra_vez_reemplaza():
    """Guardar un plan nuevo reemplaza al anterior y no deja filas viejas."""
    con = base()
    e = nuevo_estudiante(con)
    p, r = ejemplo()
    guardar_plan(con, e, p, INICIO, r)
    p2 = PlanEntrada(**plan([act("Lectura", 4, 2, "baja", "baja")], dias(1, 5), sesion=30))
    r2 = asignar(p2, [Prediccion(prioridad=0.3, perfil=UNIF)], INICIO + timedelta(days=1))
    guardar_plan(con, e, p2, INICIO + timedelta(days=1), r2)
    g = cargar_plan(con, e)
    assert g.plan == p2 and g.horario == r2 and g.fecha_inicio == INICIO + timedelta(days=1)
    assert [contar(con, t) for t in ("planes", "actividades", "franjas", "resumen", "sesiones")] == [1, 1, 4, 1, len(r2.sesiones)]


def test_si_algo_falla_queda_el_plan_anterior():
    """Si el guardado falla a mitad de camino, la transacción se deshace y el plan anterior sigue completo."""
    con = base()
    e = nuevo_estudiante(con)
    p, r = ejemplo()
    guardar_plan(con, e, p, INICIO, r)
    roto = r.model_copy(update={"sesiones": r.sesiones + [r.sesiones[0]]})  # sesión repetida: viola la llave primaria
    falla_integridad(lambda: guardar_plan(con, e, p, INICIO + timedelta(days=1), roto), "UNIQUE")
    g = cargar_plan(con, e)
    assert g.plan == p and g.horario == r and g.fecha_inicio == INICIO


def test_estudiante_inexistente_no_guarda_nada():
    """No se puede guardar un plan para un identificador que no está registrado."""
    con = base()
    p, r = ejemplo()
    falla_integridad(lambda: guardar_plan(con, "no-existe", p, INICIO, r), "FOREIGN KEY")
    assert contar(con, "planes") == contar(con, "actividades") == 0


def test_estudiantes_no_se_mezclan():
    """Cada estudiante recupera solo su propio plan."""
    con = base()
    e1, e2 = nuevo_estudiante(con), nuevo_estudiante(con)
    p, r = ejemplo()
    p2 = PlanEntrada(**plan([act("Lectura", 4, 2)], dias(0, 5)))
    r2 = asignar(p2, [Prediccion(prioridad=0.5, perfil=UNIF)], INICIO)
    guardar_plan(con, e1, p, INICIO, r)
    guardar_plan(con, e2, p2, INICIO, r2)
    assert cargar_plan(con, e1).plan == p and cargar_plan(con, e2).plan == p2


def test_nombres_repetidos_conservan_su_posicion():
    """Dos actividades con el mismo nombre vuelven en el mismo orden, para que las predicciones sigan alineadas."""
    con = base()
    e = nuevo_estudiante(con)
    p = PlanEntrada(**plan([act("Lectura", 6, 3, "alta"), act("Lectura", 8, 1, "baja")], dias(0, 10)))
    r = asignar(p, [Prediccion(prioridad=0.8, perfil=UNIF), Prediccion(prioridad=0.2, perfil=UNIF)], INICIO)
    guardar_plan(con, e, p, INICIO, r)
    assert [(a.horas_estimadas, a.prioridad.value) for a in cargar_plan(con, e).plan.actividades] == [(3, "alta"), (1, "baja")]


def test_dias_sin_franjas_no_cambian_el_resultado():
    """Un día bloqueado (sin franjas) no se guarda, y eso no cambia ni la validación ni la asignación."""
    con = base()
    e = nuevo_estudiante(con)
    disp = dias(0, 10)
    disp[2]["franjas"] = []  # el estudiante bloqueó ese día
    p = PlanEntrada(**plan([act("Parcial de IA", 6, 8, "alta", "alta"), act("Taller", 5, 4)], disp))
    r = asignar(p, PREDS_EJEMPLO, INICIO)
    guardar_plan(con, e, p, INICIO, r)
    cargado = cargar_plan(con, e).plan
    assert len(cargado.disponibilidad) == 9 and cargado == normalizar(p)
    assert validar(cargado, INICIO) == validar(p, INICIO)
    assert asignar(cargado, PREDS_EJEMPLO, INICIO) == r


def test_fijadas_se_guardan_y_vuelven_marcadas():
    """Las sesiones fijadas vuelven en su propia lista, y el horario sigue trayendo todas las sesiones."""
    con = base()
    e = nuevo_estudiante(con)
    p, r = ejemplo()
    fijadas = [r.sesiones[2], r.sesiones[7]]
    guardar_plan(con, e, p, INICIO, r, fijadas)
    g = cargar_plan(con, e)
    assert g.fijadas == fijadas and g.horario == r
    assert con.execute("SELECT COUNT(*) FROM sesiones WHERE fijada = 1").fetchone()[0] == 2


def test_sin_fijadas_ninguna_queda_marcada():
    """Si no se pasan fijadas, ninguna sesión queda marcada."""
    con = base()
    e = nuevo_estudiante(con)
    p, r = ejemplo()
    guardar_plan(con, e, p, INICIO, r)
    assert cargar_plan(con, e).fijadas == []


def test_guardar_otra_vez_reemplaza_las_fijadas():
    """Un plan guardado sin fijadas no hereda las del anterior."""
    con = base()
    e = nuevo_estudiante(con)
    p, r = ejemplo()
    guardar_plan(con, e, p, INICIO, r, [r.sesiones[0]])
    guardar_plan(con, e, p, INICIO, r)
    assert cargar_plan(con, e).fijadas == []


def test_fijada_que_no_esta_en_el_horario_se_rechaza():
    """Una fijada que no es del horario se rechaza sin tocar el plan anterior."""
    con = base()
    e = nuevo_estudiante(con)
    p, r = ejemplo()
    guardar_plan(con, e, p, INICIO, r, [r.sesiones[0]])
    intrusa = r.sesiones[1].model_copy(update={"actividad": "Otra"})
    try:
        guardar_plan(con, e, p, INICIO + timedelta(days=1), r, [intrusa])
    except ValueError as err:
        assert "fijada" in str(err)
    else:
        raise AssertionError("debía rechazar una fijada que no está en el horario")
    g = cargar_plan(con, e)
    assert g.fecha_inicio == INICIO and g.fijadas == [r.sesiones[0]]


# --- Orden pendiente ------------------------------------------------------------------------------
ORDEN_CREAR = Orden(accion="crear_plan", actividades=[act("Parcial de IA", 6, 8, "alta", "alta"), act("Taller", 5, 4)])
ORDEN_MOVER = Orden(accion="mover_sesion", actividad="Parcial de IA", dia_origen=f(1), dia_destino=f(6), hora_inicio="09:00")


def test_sin_orden_pendiente():
    """Si no hay orden pendiente, tomar devuelve None y descartar no falla."""
    con = base()
    e = nuevo_estudiante(con)
    assert tomar_orden_pendiente(con, e) is None
    descartar_orden_pendiente(con, e)


def test_tomar_devuelve_la_orden_y_la_saca():
    """La orden vuelve igual a como se guardó (con sus actividades) y no se puede tomar dos veces."""
    con = base()
    e = nuevo_estudiante(con)
    guardar_orden_pendiente(con, e, ORDEN_CREAR)
    assert tomar_orden_pendiente(con, e) == ORDEN_CREAR
    assert tomar_orden_pendiente(con, e) is None


def test_orden_nueva_reemplaza_a_la_anterior():
    """Si el estudiante escribe otra orden antes de confirmar, la que espera es la última."""
    con = base()
    e = nuevo_estudiante(con)
    guardar_orden_pendiente(con, e, ORDEN_CREAR)
    guardar_orden_pendiente(con, e, ORDEN_MOVER)
    assert contar(con, "orden_pendiente") == 1
    assert tomar_orden_pendiente(con, e) == ORDEN_MOVER


def test_descartar_borra_la_orden():
    """Cuando el estudiante no confirma, la orden se borra y ya no se puede aplicar."""
    con = base()
    e = nuevo_estudiante(con)
    guardar_orden_pendiente(con, e, ORDEN_MOVER)
    descartar_orden_pendiente(con, e)
    assert tomar_orden_pendiente(con, e) is None


def test_orden_vencida_no_se_aplica():
    """Una orden de hace más de 30 minutos no se aplica (sus fechas pudieron quedar viejas) y se borra."""
    con = base()
    e = nuevo_estudiante(con)
    guardar_orden_pendiente(con, e, ORDEN_MOVER)
    hace_31_min = (datetime.now() - timedelta(minutes=31)).isoformat(timespec="seconds")
    with con:
        con.execute("UPDATE orden_pendiente SET creada_en = ?", (hace_31_min,))
    assert tomar_orden_pendiente(con, e) is None and contar(con, "orden_pendiente") == 0


def test_orden_de_otro_estudiante_no_se_ve():
    """La orden pendiente de un estudiante no la puede tomar ni descartar otro."""
    con = base()
    e1, e2 = nuevo_estudiante(con), nuevo_estudiante(con)
    guardar_orden_pendiente(con, e1, ORDEN_MOVER)
    descartar_orden_pendiente(con, e2)
    assert tomar_orden_pendiente(con, e2) is None
    assert tomar_orden_pendiente(con, e1) == ORDEN_MOVER


# --- Decisión pendiente ---------------------------------------------------------------------------
def decision_ejemplo(opciones=("abrir_tiempo", "recortar", "cancelar")) -> Decision:
    """Un cambio que no cabe: el plan propuesto (con una sesión fijada), las opciones, las horas que faltan y la fecha crítica."""
    p, r = ejemplo()
    return Decision(propuesto=PlanVigente(plan=p, horario=r, fijadas=[r.sesiones[0]]), opciones=list(opciones),
                    faltan_horas=2.5, fecha_critica=INICIO + timedelta(days=5))


def test_sin_decision_pendiente():
    """Si no hay decisión pendiente, leer devuelve None y descartar no falla."""
    con = base()
    e = nuevo_estudiante(con)
    assert leer_decision_pendiente(con, e) is None
    descartar_decision_pendiente(con, e)


def test_leer_devuelve_la_decision_y_no_la_borra():
    """La decisión vuelve igual a como se guardó (con su plan, horario y fijadas) y se puede leer las veces que haga falta."""
    con = base()
    e = nuevo_estudiante(con)
    d = decision_ejemplo()
    guardar_decision_pendiente(con, e, d)
    assert leer_decision_pendiente(con, e) == d
    assert leer_decision_pendiente(con, e) == d and contar(con, "decision_pendiente") == 1


def test_decision_nueva_reemplaza_a_la_anterior():
    """Si se guarda otra decisión antes de resolver la primera, la que espera es la última."""
    con = base()
    e = nuevo_estudiante(con)
    guardar_decision_pendiente(con, e, decision_ejemplo())
    segunda = decision_ejemplo(("abrir_tiempo", "recortar"))
    guardar_decision_pendiente(con, e, segunda)
    assert contar(con, "decision_pendiente") == 1 and leer_decision_pendiente(con, e) == segunda


def test_descartar_borra_la_decision():
    """Cuando el estudiante cancela el cambio, la decisión se borra."""
    con = base()
    e = nuevo_estudiante(con)
    guardar_decision_pendiente(con, e, decision_ejemplo())
    descartar_decision_pendiente(con, e)
    assert leer_decision_pendiente(con, e) is None and contar(con, "decision_pendiente") == 0


def test_decision_vencida_no_se_lee():
    """Una decisión de hace más de 30 minutos ya no cuenta como pendiente."""
    con = base()
    e = nuevo_estudiante(con)
    guardar_decision_pendiente(con, e, decision_ejemplo())
    hace_31_min = (datetime.now() - timedelta(minutes=31)).isoformat(timespec="seconds")
    with con:
        con.execute("UPDATE decision_pendiente SET creada_en = ?", (hace_31_min,))
    assert leer_decision_pendiente(con, e) is None


def test_decision_de_otro_estudiante_no_se_ve():
    """La decisión pendiente de un estudiante no la puede leer ni descartar otro."""
    con = base()
    e1, e2 = nuevo_estudiante(con), nuevo_estudiante(con)
    d = decision_ejemplo()
    guardar_decision_pendiente(con, e1, d)
    descartar_decision_pendiente(con, e2)
    assert leer_decision_pendiente(con, e2) is None
    assert leer_decision_pendiente(con, e1) == d


def test_decision_de_estudiante_inexistente():
    """No se puede guardar una decisión para un identificador que no está registrado."""
    con = base()
    falla_integridad(lambda: guardar_decision_pendiente(con, "no-existe", decision_ejemplo()), "FOREIGN KEY")


def test_decision_y_orden_pendiente_coexisten():
    """Tomar la orden que responde a la decisión no borra la decisión."""
    con = base()
    e = nuevo_estudiante(con)
    d = decision_ejemplo()
    guardar_decision_pendiente(con, e, d)
    guardar_orden_pendiente(con, e, ORDEN_MOVER)
    assert tomar_orden_pendiente(con, e) == ORDEN_MOVER
    assert leer_decision_pendiente(con, e) == d


def test_guardar_plan_borra_la_decision():
    """Al guardar un plan nuevo, la decisión pendiente se borra, porque hablaba del plan anterior."""
    con = base()
    e = nuevo_estudiante(con)
    p, r = ejemplo()
    guardar_decision_pendiente(con, e, decision_ejemplo())
    guardar_plan(con, e, p, INICIO, r)
    assert leer_decision_pendiente(con, e) is None and contar(con, "decision_pendiente") == 0


def test_si_guardar_el_plan_falla_la_decision_sigue():
    """Si el guardado falla a mitad de camino, la transacción se deshace y la decisión sigue pendiente."""
    con = base()
    e = nuevo_estudiante(con)
    p, r = ejemplo()
    d = decision_ejemplo()
    guardar_decision_pendiente(con, e, d)
    roto = r.model_copy(update={"sesiones": r.sesiones + [r.sesiones[0]]})
    falla_integridad(lambda: guardar_plan(con, e, p, INICIO, roto), "UNIQUE")
    assert leer_decision_pendiente(con, e) == d


def test_eliminar_plan_borra_todo_y_conserva_al_estudiante():
    """Eliminar el plan borra plan, horario, orden y decisión pendientes, pero el identificador sigue existiendo."""
    con = base()
    e = nuevo_estudiante(con)
    p, r = ejemplo()
    guardar_plan(con, e, p, INICIO, r, [r.sesiones[0]])
    guardar_orden_pendiente(con, e, ORDEN_MOVER)
    guardar_decision_pendiente(con, e, decision_ejemplo())
    eliminar_plan(con, e)
    assert cargar_plan(con, e) is None and leer_decision_pendiente(con, e) is None and tomar_orden_pendiente(con, e) is None
    assert all(contar(con, t) == 0 for t in ("planes", "actividades", "franjas", "sesiones", "resumen", "orden_pendiente", "decision_pendiente"))
    assert existe_estudiante(con, e)
    eliminar_plan(con, e)       # sin plan no pasa nada


def test_eliminar_plan_no_toca_a_otro_estudiante():
    """Solo se borra lo del estudiante indicado."""
    con = base()
    a, b = nuevo_estudiante(con), nuevo_estudiante(con)
    p, r = ejemplo()
    guardar_plan(con, a, p, INICIO, r)
    guardar_plan(con, b, p, INICIO, r)
    guardar_decision_pendiente(con, b, decision_ejemplo())
    eliminar_plan(con, a)
    assert cargar_plan(con, a) is None and cargar_plan(con, b) is not None and leer_decision_pendiente(con, b) is not None


# --- Planes aleatorios ----------------------------------------------------------------------------
def test_planes_aleatorios_se_guardan_y_recuperan_sin_diferencias():
    """874 planes al azar entre 5 estudiantes, con fijadas al azar: cada uno recupera su último plan y no quedan filas de los anteriores."""
    rng = random.Random(7)
    rng_fijadas = random.Random(11)  # aparte, para no cambiar los planes al azar
    niveles = ["baja", "media", "alta"]
    opciones = [(("18:00", "21:00"),), (("08:00", "10:00"), ("14:00", "16:30")), (("19:00", "20:30"),), (("16:00", "17:50"), ("19:00", "21:00"))]

    def plan_aleatorio() -> PlanEntrada:
        actividades = [act(f"A{i}", rng.randint(3, 14), rng.choice([1, 1.5, 2, 3, 4, 5, 6]), rng.choice(niveles), rng.choice(niveles))
                       for i in range(rng.randint(1, 5))]
        disponibilidad = [{"dia": f(n), "franjas": franjas(*rng.choice(opciones)) if rng.random() < 0.85 else []} for n in range(16)]
        return PlanEntrada(**plan(actividades, disponibilidad, rng.choice([60, 90, 120]), rng.choice([None, 3, 4])))

    def prediccion_aleatoria() -> Prediccion:
        w = [rng.random() for _ in range(3)]
        return Prediccion(prioridad=rng.random(), perfil=[x / sum(w) for x in w])

    con = base()
    estudiantes = [nuevo_estudiante(con) for _ in range(5)]
    ultimo, guardados = {}, 0
    for _ in range(1000):
        p = plan_aleatorio()
        v = validar(p, INICIO)
        if v.estado == Estado.INVIABLE or any(a.codigo in ("R1B_DENTRO_DE_TOLERANCIA", "R2B_ENTREGA_URGENTE") for a in v.advertencias):
            continue                # los mismos planes que antes de la tolerancia de la fase 2
        r = asignar(p, [prediccion_aleatoria() for _ in p.actividades], INICIO)
        fijadas = [s for s in r.sesiones if rng_fijadas.random() < 0.2]
        e = rng.choice(estudiantes)
        guardar_plan(con, e, p, INICIO, r, fijadas)
        g = cargar_plan(con, e)
        assert g.plan == normalizar(p) and g.horario == r and g.fijadas == fijadas
        ultimo[e], guardados = (p, r, fijadas), guardados + 1
    for e, (p, r, fijadas) in ultimo.items():
        g = cargar_plan(con, e)
        assert g.plan == normalizar(p) and g.horario == r and g.fijadas == fijadas
    assert guardados == 874
    assert contar(con, "planes") == len(ultimo)
    assert contar(con, "actividades") == sum(len(p.actividades) for p, _, _ in ultimo.values())
    assert contar(con, "sesiones") == sum(len(r.sesiones) for _, r, _ in ultimo.values())
    assert con.execute("SELECT COUNT(*) FROM sesiones WHERE fijada = 1").fetchone()[0] == sum(len(fj) for _, _, fj in ultimo.values())


# --- Fase 2: estudiantes inactivos (StudyFlow_Persistencia.ipynb, paso 9) -------------------------
def test_limpiar_inactivos():
    """Se borra el que no vuelve en 7 días con todo lo suyo; el que volvió, el recién creado y las calificaciones se quedan."""
    from studyflow.persistencia import (existe_estudiante, guardar_propuesta, guardar_retro, iniciar_propuesta, leer_propuesta,
                                        limpiar_inactivos, registrar_visita)
    from studyflow.retroalimentacion import armar_retro
    from test_retroalimentacion import ejemplo as ejemplo_retro
    con, (prop, p1, h1) = base(), ejemplo_retro()
    dia1 = datetime(2026, 12, 1, 10, 0)
    viejo, activo, nuevo = nuevo_estudiante(con), nuevo_estudiante(con), nuevo_estudiante(con)
    con.execute("UPDATE estudiantes SET creado_en = ? WHERE id IN (?, ?)", (dia1.isoformat(), viejo, activo))
    for e in (viejo, activo):
        guardar_plan(con, e, p1, INICIO, h1)
        iniciar_propuesta(con, e)
        guardar_propuesta(con, e, prop)
        registrar_visita(con, e, dia1)
    guardar_retro(con, viejo, armar_retro(4, p1, h1, [], prop, 0, "abc", INICIO))
    registrar_visita(con, activo, dia1 + timedelta(days=6))
    assert limpiar_inactivos(con, dia1 + timedelta(days=7, minutes=1)) == 1
    assert not existe_estudiante(con, viejo) and existe_estudiante(con, activo) and existe_estudiante(con, nuevo)
    assert cargar_plan(con, viejo) is None and leer_propuesta(con, viejo) is None
    assert contar(con, "planes") == 1 and contar(con, "ultima_visita") == 1 and contar(con, "retro") == 1


def test_sin_visita_cuenta_la_creacion():
    """Un estudiante creado antes de la tabla de visitas se mide por su fecha de creación."""
    from studyflow.persistencia import existe_estudiante, limpiar_inactivos
    con = base()
    e = nuevo_estudiante(con)
    con.execute("UPDATE estudiantes SET creado_en = ? WHERE id = ?", ("2026-11-01T08:00:00", e))
    assert limpiar_inactivos(con, datetime(2026, 11, 8, 7, 59)) == 0
    assert limpiar_inactivos(con, datetime(2026, 11, 8, 8, 1)) == 1 and not existe_estudiante(con, e)


# --- Sesiones hechas ------------------------------------------------------------------------------
def test_marcar_hecha():
    """Se marca y se desmarca; leer solo devuelve las que siguen en el horario; un plan nuevo o eliminar el horario las borra."""
    from studyflow.persistencia import borrar_hechas, leer_hechas, marcar_hecha
    con, (p, r) = base(), ejemplo()
    e = nuevo_estudiante(con)
    guardar_plan(con, e, p, INICIO, r)
    a, b = r.sesiones[0], r.sesiones[1]
    marcar_hecha(con, e, a)
    marcar_hecha(con, e, b)
    marcar_hecha(con, e, a)                                   # dos veces no duplica
    assert leer_hechas(con, e, r.sesiones) == [a, b] and contar(con, "sesiones_hechas") == 2
    marcar_hecha(con, e, b, hecha=False)
    assert leer_hechas(con, e, r.sesiones) == [a]
    assert leer_hechas(con, e, r.sesiones[1:]) == []           # la sesión ya no está en el horario: no aparece
    borrar_hechas(con, e)
    assert contar(con, "sesiones_hechas") == 0
    marcar_hecha(con, e, a)
    eliminar_plan(con, e)
    assert contar(con, "sesiones_hechas") == 0


def test_las_hechas_sobreviven_a_guardar_el_plan():
    """guardar_plan reemplaza las sesiones en cada cambio; la marca sigue porque cuelga del estudiante."""
    from studyflow.persistencia import borrar_hechas, leer_hechas, marcar_hecha
    con, (p, r) = base(), ejemplo()
    e = nuevo_estudiante(con)
    guardar_plan(con, e, p, INICIO, r)
    marcar_hecha(con, e, r.sesiones[0])
    guardar_plan(con, e, p, INICIO, r)
    assert leer_hechas(con, e, cargar_plan(con, e).horario.sesiones) == [r.sesiones[0]]


# --- Deshacer el último cambio -------------------------------------------------------------------
def mismo(a, b) -> bool:
    """Igual salvo la hora en que se guardó."""
    return a.model_dump(exclude={"actualizado_en"}) == b.model_dump(exclude={"actualizado_en"})


def test_deshacer_vuelve_exactamente_al_estado_anterior():
    """Se guarda la copia, se aplica el cambio, y al escribir la copia el plan queda igual que antes; luego no queda nada que deshacer."""
    from studyflow.persistencia import PlanGuardado, borrar_anterior, guardar_anterior, leer_anterior
    con, (p, r) = base(), ejemplo()
    e = nuevo_estudiante(con)
    guardar_plan(con, e, p, INICIO, r, [r.sesiones[0]])
    antes = cargar_plan(con, e)
    guardar_anterior(con, e, antes, "Listo: quité la primera sesión.")
    cambiado = r.model_copy(update={"sesiones": r.sesiones[1:]})
    guardar_plan(con, e, p, INICIO, cambiado)
    assert not mismo(cargar_plan(con, e), antes)
    a = leer_anterior(con, e)
    assert a.cambio == "Listo: quité la primera sesión." and mismo(a.guardado, antes)
    g = a.guardado
    guardar_plan(con, e, g.plan, g.fecha_inicio, g.horario, g.fijadas)
    borrar_anterior(con, e)
    assert mismo(cargar_plan(con, e), antes) and cargar_plan(con, e).fijadas == [r.sesiones[0]]
    assert leer_anterior(con, e) is None


def test_solo_se_recuerda_el_ultimo_y_eliminar_lo_borra():
    """Una segunda copia reemplaza la primera; eliminar el horario o borrar al estudiante la borran."""
    from studyflow.persistencia import PlanGuardado, borrar_anterior, guardar_anterior, leer_anterior
    con, (p, r) = base(), ejemplo()
    e = nuevo_estudiante(con)
    guardar_plan(con, e, p, INICIO, r)
    guardar_anterior(con, e, cargar_plan(con, e), "primero")
    guardar_anterior(con, e, cargar_plan(con, e), "segundo")
    assert contar(con, "plan_anterior") == 1 and leer_anterior(con, e).cambio == "segundo"
    guardar_plan(con, e, p, INICIO, r)                         # guardar el plan no la toca: cuelga del estudiante
    assert leer_anterior(con, e) is not None
    eliminar_plan(con, e)
    assert leer_anterior(con, e) is None
    guardar_plan(con, e, p, INICIO, r)
    guardar_anterior(con, e, cargar_plan(con, e), "otra")
    con.execute("DELETE FROM estudiantes WHERE id = ?", (e,))
    assert contar(con, "plan_anterior") == 0
