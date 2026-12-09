"""Persistencia con SQLite (esquema, plan y horario, orden y decisión pendientes, retroalimentación, inactivos, sesiones hechas, deshacer). Ver StudyFlow_Persistencia.ipynb."""
import sqlite3
import uuid
from datetime import date, datetime, timedelta

from pydantic import BaseModel

from studyflow.asignacion import ResultadoAsignacion, Sesion
from studyflow.interprete import Orden
from studyflow.models import PlanEntrada
from studyflow.ordenes import Decision
from studyflow.retroalimentacion import Propuesta, Retro

ESQUEMA = """
CREATE TABLE IF NOT EXISTS estudiantes (
    id        TEXT PRIMARY KEY,
    creado_en TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS planes (
    estudiante_id   TEXT PRIMARY KEY REFERENCES estudiantes(id) ON DELETE CASCADE,
    fecha_inicio    TEXT NOT NULL,
    duracion_sesion INTEGER NOT NULL CHECK (duracion_sesion BETWEEN 30 AND 240 AND duracion_sesion % 30 = 0),
    max_horas_dia   REAL CHECK (max_horas_dia IS NULL OR (max_horas_dia > 0 AND max_horas_dia <= 8)),
    actualizado_en  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS actividades (
    estudiante_id   TEXT NOT NULL REFERENCES planes(estudiante_id) ON DELETE CASCADE,
    posicion        INTEGER NOT NULL,
    nombre          TEXT NOT NULL,
    prioridad       TEXT NOT NULL CHECK (prioridad IN ('baja', 'media', 'alta')),
    dificultad      TEXT NOT NULL CHECK (dificultad IN ('baja', 'media', 'alta')),
    fecha_limite    TEXT NOT NULL,
    horas_estimadas REAL NOT NULL CHECK (horas_estimadas > 0 AND horas_estimadas <= 100),
    PRIMARY KEY (estudiante_id, posicion)
);

CREATE TABLE IF NOT EXISTS franjas (
    estudiante_id TEXT NOT NULL REFERENCES planes(estudiante_id) ON DELETE CASCADE,
    dia           TEXT NOT NULL,
    inicio        TEXT NOT NULL,
    fin           TEXT NOT NULL CHECK (fin > inicio),
    PRIMARY KEY (estudiante_id, dia, inicio)
);

CREATE TABLE IF NOT EXISTS sesiones (
    estudiante_id TEXT NOT NULL REFERENCES planes(estudiante_id) ON DELETE CASCADE,
    dia           TEXT NOT NULL,
    inicio        TEXT NOT NULL,
    fin           TEXT NOT NULL CHECK (fin > inicio),
    actividad     TEXT NOT NULL,
    fijada        INTEGER NOT NULL DEFAULT 0 CHECK (fijada IN (0, 1)),
    PRIMARY KEY (estudiante_id, dia, inicio)
);

CREATE TABLE IF NOT EXISTS resumen (
    estudiante_id     TEXT NOT NULL REFERENCES planes(estudiante_id) ON DELETE CASCADE,
    posicion          INTEGER NOT NULL,
    nombre            TEXT NOT NULL,
    prioridad         REAL NOT NULL CHECK (prioridad BETWEEN 0 AND 1),
    horas_solicitadas REAL NOT NULL,
    horas_asignadas   REAL NOT NULL,
    horas_faltantes   REAL NOT NULL,
    estado            TEXT NOT NULL CHECK (estado IN ('asignada', 'parcial', 'no_asignada')),
    PRIMARY KEY (estudiante_id, posicion)
);

CREATE TABLE IF NOT EXISTS orden_pendiente (
    estudiante_id TEXT PRIMARY KEY REFERENCES estudiantes(id) ON DELETE CASCADE,
    orden         TEXT NOT NULL,
    creada_en     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS decision_pendiente (
    estudiante_id TEXT PRIMARY KEY REFERENCES estudiantes(id) ON DELETE CASCADE,
    decision      TEXT NOT NULL,
    creada_en     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ultima_visita (
    estudiante_id TEXT PRIMARY KEY REFERENCES estudiantes(id) ON DELETE CASCADE,
    visto_en      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sesiones_hechas (
    estudiante_id TEXT NOT NULL REFERENCES estudiantes(id) ON DELETE CASCADE,
    dia           TEXT NOT NULL,
    inicio        TEXT NOT NULL,
    fin           TEXT NOT NULL,
    actividad     TEXT NOT NULL,
    PRIMARY KEY (estudiante_id, dia, inicio)
);

CREATE TABLE IF NOT EXISTS plan_anterior (
    estudiante_id TEXT PRIMARY KEY REFERENCES estudiantes(id) ON DELETE CASCADE,
    guardado      TEXT NOT NULL,
    cambio        TEXT NOT NULL,
    creado_en     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS propuesta (
    estudiante_id TEXT PRIMARY KEY REFERENCES estudiantes(id) ON DELETE CASCADE,
    datos         TEXT,                                -- la Propuesta en JSON; NULL hasta que el plan nuevo se asigna
    cambios       INTEGER NOT NULL DEFAULT 0,          -- cambios aplicados después de crear el plan
    retro_id      TEXT                                 -- la calificación de este plan, si ya la dio
);

CREATE TABLE IF NOT EXISTS retro (
    id                TEXT PRIMARY KEY,                -- sin estudiante: no se puede ligar a nadie
    creado_en         TEXT NOT NULL,
    estrellas         INTEGER NOT NULL CHECK (estrellas BETWEEN 1 AND 5),
    modelo            TEXT NOT NULL,
    dia_semana        INTEGER NOT NULL CHECK (dia_semana BETWEEN 0 AND 6),
    n_actividades     INTEGER NOT NULL,
    duracion_sesion   INTEGER NOT NULL,
    max_horas_dia     REAL,
    horas_disponibles REAL NOT NULL,
    cambios           INTEGER,
    fijadas           INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS retro_actividades (
    retro_id          TEXT NOT NULL REFERENCES retro(id) ON DELETE CASCADE,
    posicion          INTEGER NOT NULL,
    prioridad         TEXT NOT NULL CHECK (prioridad IN ('baja', 'media', 'alta')),
    dificultad        TEXT NOT NULL CHECK (dificultad IN ('baja', 'media', 'alta')),
    urgente           INTEGER,
    en_propuesta      INTEGER NOT NULL,
    en_final          INTEGER NOT NULL,
    x_dias            REAL,
    x_horas           REAL,
    x_ventana         REAL,
    x_carga           REAL,
    prioridad_mlp     REAL,
    perfil_1          REAL,
    perfil_2          REAL,
    perfil_3          REAL,
    propuesto_1       REAL,
    propuesto_2       REAL,
    propuesto_3       REAL,
    final_1           REAL,
    final_2           REAL,
    final_3           REAL,
    horas_solicitadas REAL,
    horas_asignadas   REAL,
    estado            TEXT,
    PRIMARY KEY (retro_id, posicion)
);
"""


def conectar(ruta: str = "studyflow.db") -> sqlite3.Connection:
    """Abre la base (la crea si no existe), activa las llaves foráneas y crea las tablas que falten."""
    con = sqlite3.connect(ruta)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.executescript(ESQUEMA)
    return con


def _ahora() -> str:
    """Fecha y hora actuales en texto ISO, sin microsegundos."""
    return datetime.now().isoformat(timespec="seconds")


# --- Estudiantes, plan y horario (paso 3) ---------------------------------------------------------

class PlanGuardado(BaseModel):
    """Lo que se recupera de un estudiante: su plan, la fecha desde la que se planificó, el horario vigente y las sesiones fijadas."""

    plan: PlanEntrada
    fecha_inicio: date
    horario: ResultadoAsignacion
    fijadas: list[Sesion]
    actualizado_en: datetime


def nuevo_estudiante(con: sqlite3.Connection) -> str:
    """Registra un estudiante anónimo y devuelve su identificador."""
    estudiante_id = uuid.uuid4().hex
    with con:
        con.execute("INSERT INTO estudiantes VALUES (?, ?)", (estudiante_id, _ahora()))
    return estudiante_id


def existe_estudiante(con: sqlite3.Connection, estudiante_id: str) -> bool:
    """Indica si el identificador pertenece a un estudiante registrado."""
    return con.execute("SELECT 1 FROM estudiantes WHERE id = ?", (estudiante_id,)).fetchone() is not None


def guardar_plan(con: sqlite3.Connection, estudiante_id: str, plan: PlanEntrada, fecha_inicio: date,
                 horario: ResultadoAsignacion, fijadas: list[Sesion] | None = None) -> None:
    """Reemplaza el plan, el horario y las fijadas del estudiante en una sola transacción: se guarda todo o nada."""
    e, fijadas = estudiante_id, fijadas or []
    if any(s not in horario.sesiones for s in fijadas):
        raise ValueError("Una sesión fijada no está en el horario.")
    with con:
        con.execute("DELETE FROM planes WHERE estudiante_id = ?", (e,))
        con.execute("DELETE FROM decision_pendiente WHERE estudiante_id = ?", (e,))
        con.execute("INSERT INTO planes VALUES (?, ?, ?, ?, ?)",
                    (e, fecha_inicio.isoformat(), int(plan.duracion_sesion), plan.max_horas_dia, _ahora()))
        con.executemany("INSERT INTO actividades VALUES (?, ?, ?, ?, ?, ?, ?)",
                        [(e, i, a.nombre, a.prioridad.value, a.dificultad.value, a.fecha_limite.isoformat(), a.horas_estimadas)
                         for i, a in enumerate(plan.actividades)])
        con.executemany("INSERT INTO franjas VALUES (?, ?, ?, ?)",
                        [(e, d.dia.isoformat(), fr.inicio.isoformat(), fr.fin.isoformat()) for d in plan.disponibilidad for fr in d.franjas])
        con.executemany("INSERT INTO sesiones VALUES (?, ?, ?, ?, ?, ?)",
                        [(e, s.dia.isoformat(), s.inicio.isoformat(), s.fin.isoformat(), s.actividad, int(s in fijadas))
                         for s in horario.sesiones])
        con.executemany("INSERT INTO resumen VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                        [(e, i, a.nombre, a.prioridad, a.horas_solicitadas, a.horas_asignadas, a.horas_faltantes, a.estado.value)
                         for i, a in enumerate(horario.actividades)])


def _filas(con: sqlite3.Connection, consulta: str, estudiante_id: str) -> list[dict]:
    """Ejecuta una consulta filtrada por estudiante y devuelve las filas como diccionarios."""
    return [dict(fila) for fila in con.execute(consulta, (estudiante_id,))]


def cargar_plan(con: sqlite3.Connection, estudiante_id: str) -> PlanGuardado | None:
    """Recupera el plan, el horario y las fijadas vigentes del estudiante, o None si todavía no tiene plan."""
    filas = _filas(con, "SELECT * FROM planes WHERE estudiante_id = ?", estudiante_id)
    if not filas:
        return None
    p = filas[0]
    dias_con_franjas = {}
    for fr in _filas(con, "SELECT dia, inicio, fin FROM franjas WHERE estudiante_id = ? ORDER BY dia, inicio", estudiante_id):
        dias_con_franjas.setdefault(fr.pop("dia"), []).append(fr)
    plan = {"actividades": _filas(con, "SELECT nombre, prioridad, dificultad, fecha_limite, horas_estimadas FROM actividades "
                                       "WHERE estudiante_id = ? ORDER BY posicion", estudiante_id),
            "disponibilidad": [{"dia": d, "franjas": frs} for d, frs in dias_con_franjas.items()],
            "duracion_sesion": p["duracion_sesion"], "max_horas_dia": p["max_horas_dia"]}
    sesiones = _filas(con, "SELECT actividad, dia, inicio, fin, fijada FROM sesiones WHERE estudiante_id = ? ORDER BY dia, inicio",
                      estudiante_id)
    horario = {"sesiones": [{k: v for k, v in s.items() if k != "fijada"} for s in sesiones],
               "actividades": _filas(con, "SELECT nombre, prioridad, horas_solicitadas, horas_asignadas, horas_faltantes, estado "
                                          "FROM resumen WHERE estudiante_id = ? ORDER BY posicion", estudiante_id)}
    fijadas = [{k: v for k, v in s.items() if k != "fijada"} for s in sesiones if s["fijada"]]
    return PlanGuardado(plan=plan, fecha_inicio=p["fecha_inicio"], horario=horario, fijadas=fijadas, actualizado_en=p["actualizado_en"])


# --- Orden y decisión pendientes (paso 4) ---------------------------------------------------------

VIGENCIA_ORDEN = timedelta(minutes=30)
VIGENCIA_DECISION = timedelta(minutes=30)


def eliminar_plan(con: sqlite3.Connection, estudiante_id: str) -> None:
    """Borra el plan, el horario y todo lo pendiente del estudiante; el estudiante (su identificador) se conserva."""
    with con:
        con.execute("DELETE FROM planes WHERE estudiante_id = ?", (estudiante_id,))
        con.execute("DELETE FROM decision_pendiente WHERE estudiante_id = ?", (estudiante_id,))
        con.execute("DELETE FROM orden_pendiente WHERE estudiante_id = ?", (estudiante_id,))
        con.execute("DELETE FROM propuesta WHERE estudiante_id = ?", (estudiante_id,))
        con.execute("DELETE FROM sesiones_hechas WHERE estudiante_id = ?", (estudiante_id,))
        con.execute("DELETE FROM plan_anterior WHERE estudiante_id = ?", (estudiante_id,))


def guardar_orden_pendiente(con: sqlite3.Connection, estudiante_id: str, orden: Orden) -> None:
    """Guarda la orden que espera confirmación; si ya había otra, la reemplaza."""
    with con:
        con.execute("INSERT OR REPLACE INTO orden_pendiente VALUES (?, ?, ?)", (estudiante_id, orden.model_dump_json(), _ahora()))


def tomar_orden_pendiente(con: sqlite3.Connection, estudiante_id: str) -> Orden | None:
    """Saca la orden pendiente para aplicarla; devuelve None si no había o si ya venció."""
    with con:
        fila = con.execute("SELECT orden, creada_en FROM orden_pendiente WHERE estudiante_id = ?", (estudiante_id,)).fetchone()
        con.execute("DELETE FROM orden_pendiente WHERE estudiante_id = ?", (estudiante_id,))
    if fila is None or datetime.now() - datetime.fromisoformat(fila["creada_en"]) > VIGENCIA_ORDEN:
        return None
    return Orden.model_validate_json(fila["orden"])


def descartar_orden_pendiente(con: sqlite3.Connection, estudiante_id: str) -> None:
    """Borra la orden pendiente porque el estudiante no la confirmó."""
    with con:
        con.execute("DELETE FROM orden_pendiente WHERE estudiante_id = ?", (estudiante_id,))


def guardar_decision_pendiente(con: sqlite3.Connection, estudiante_id: str, decision: Decision) -> None:
    """Guarda la decisión que espera la respuesta del estudiante; si ya había otra, la reemplaza y reinicia el vencimiento."""
    with con:
        con.execute("INSERT OR REPLACE INTO decision_pendiente VALUES (?, ?, ?)", (estudiante_id, decision.model_dump_json(), _ahora()))


def leer_decision_pendiente(con: sqlite3.Connection, estudiante_id: str) -> Decision | None:
    """Devuelve la decisión pendiente sin borrarla; None si no hay o si ya venció."""
    fila = con.execute("SELECT decision, creada_en FROM decision_pendiente WHERE estudiante_id = ?", (estudiante_id,)).fetchone()
    if fila is None or datetime.now() - datetime.fromisoformat(fila["creada_en"]) > VIGENCIA_DECISION:
        return None
    return Decision.model_validate_json(fila["decision"])


def descartar_decision_pendiente(con: sqlite3.Connection, estudiante_id: str) -> None:
    """Borra la decisión pendiente porque el estudiante canceló el cambio."""
    with con:
        con.execute("DELETE FROM decision_pendiente WHERE estudiante_id = ?", (estudiante_id,))


# --- Retroalimentación (paso 8) -------------------------------------------------------------------

class PropuestaGuardada(BaseModel):
    """La propuesta del plan vigente, cuántos cambios lleva y su calificación, si ya la tiene."""

    propuesta: Propuesta | None
    cambios: int
    retro_id: str | None
    estrellas: int | None


def iniciar_propuesta(con: sqlite3.Connection, estudiante_id: str) -> None:
    """Un plan nuevo: borra la propuesta y el vínculo con la calificación del anterior y deja la fila esperando la primera asignación."""
    with con:
        con.execute("INSERT OR REPLACE INTO propuesta VALUES (?, NULL, 0, NULL)", (estudiante_id,))


def leer_propuesta(con: sqlite3.Connection, estudiante_id: str) -> PropuestaGuardada | None:
    """La propuesta del estudiante con su calificación, o None si no hay fila (plan anterior a la retroalimentación o sin plan)."""
    fila = con.execute("SELECT p.datos, p.cambios, p.retro_id, r.estrellas FROM propuesta p LEFT JOIN retro r ON r.id = p.retro_id "
                       "WHERE p.estudiante_id = ?", (estudiante_id,)).fetchone()
    if fila is None:
        return None
    return PropuestaGuardada(propuesta=Propuesta.model_validate_json(fila["datos"]) if fila["datos"] else None,
                             cambios=fila["cambios"], retro_id=fila["retro_id"], estrellas=fila["estrellas"])


def guardar_propuesta(con: sqlite3.Connection, estudiante_id: str, propuesta: Propuesta) -> bool:
    """Guarda la foto del plan recién asignado, solo si la fila la está esperando. Devuelve si se guardó."""
    with con:
        cur = con.execute("UPDATE propuesta SET datos = ? WHERE estudiante_id = ? AND datos IS NULL AND retro_id IS NULL",
                          (propuesta.model_dump_json(), estudiante_id))
    return cur.rowcount == 1


def contar_cambio(con: sqlite3.Connection, estudiante_id: str) -> None:
    """Suma un cambio aplicado al plan que ya tiene propuesta."""
    with con:
        con.execute("UPDATE propuesta SET cambios = cambios + 1 WHERE estudiante_id = ? AND datos IS NOT NULL", (estudiante_id,))


def guardar_retro(con: sqlite3.Connection, estudiante_id: str, retro: Retro) -> str:
    """Guarda la calificación del plan vigente. Es una por plan: si ya había una, se reemplaza con el mismo identificador.
    `retro` y `retro_actividades` no guardan al estudiante; solo `propuesta` sabe cuál es la suya, y se borra con el plan."""
    with con:
        fila = con.execute("SELECT retro_id FROM propuesta WHERE estudiante_id = ?", (estudiante_id,)).fetchone()
        retro_id = (fila["retro_id"] if fila else None) or uuid.uuid4().hex
        con.execute("DELETE FROM retro WHERE id = ?", (retro_id,))
        if fila is None:
            con.execute("INSERT INTO propuesta VALUES (?, NULL, 0, ?)", (estudiante_id, retro_id))
        else:
            con.execute("UPDATE propuesta SET retro_id = ? WHERE estudiante_id = ?", (retro_id, estudiante_id))
        con.execute("INSERT INTO retro VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (retro_id, _ahora(), retro.estrellas, retro.modelo, retro.dia_semana, retro.n_actividades, retro.duracion_sesion,
                     retro.max_horas_dia, retro.horas_disponibles, retro.cambios, retro.fijadas))
        tres = lambda v: list(v) if v is not None else [None] * 3
        con.executemany("INSERT INTO retro_actividades VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        [(retro_id, i, a.prioridad, a.dificultad, a.urgente, a.en_propuesta, a.en_final, a.x_dias, a.x_horas, a.x_ventana,
                          a.x_carga, a.prioridad_mlp, *tres(a.perfil), *tres(a.propuesto), *tres(a.final), a.horas_solicitadas,
                          a.horas_asignadas, a.estado) for i, a in enumerate(retro.actividades)])
    return retro_id


# --- Estudiantes inactivos (paso 9) ---------------------------------------------------------------

DIAS_INACTIVO = 7


def registrar_visita(con: sqlite3.Connection, estudiante_id: str, ahora: datetime | None = None) -> None:
    """Anota que el estudiante usó la página (cualquier petición, también leer su estado)."""
    with con:
        con.execute("INSERT OR REPLACE INTO ultima_visita VALUES (?, ?)",
                    (estudiante_id, (ahora or datetime.now()).isoformat(timespec="seconds")))


def limpiar_inactivos(con: sqlite3.Connection, ahora: datetime | None = None, dias: int = DIAS_INACTIVO) -> int:
    """Borra a los estudiantes sin uso en `dias` días (por su última visita o, si no tiene, por su creación) con todo lo suyo.
    Las calificaciones (`retro`) se conservan: no apuntan a ningún estudiante."""
    limite = ((ahora or datetime.now()) - timedelta(days=dias)).isoformat(timespec="seconds")
    with con:
        cur = con.execute("""DELETE FROM estudiantes WHERE COALESCE(
                                 (SELECT visto_en FROM ultima_visita v WHERE v.estudiante_id = estudiantes.id), creado_en) < ?""", (limite,))
    return cur.rowcount


# --- Sesiones hechas (paso 10) --------------------------------------------------------------------

def marcar_hecha(con: sqlite3.Connection, estudiante_id: str, sesion: Sesion, hecha: bool = True) -> None:
    """Confirma que el estudiante hizo la sesión o, con `hecha=False`, quita la confirmación."""
    with con:
        con.execute("DELETE FROM sesiones_hechas WHERE estudiante_id = ? AND dia = ? AND inicio = ?",
                    (estudiante_id, sesion.dia.isoformat(), sesion.inicio.isoformat()))
        if hecha:
            con.execute("INSERT INTO sesiones_hechas VALUES (?, ?, ?, ?, ?)",
                        (estudiante_id, sesion.dia.isoformat(), sesion.inicio.isoformat(), sesion.fin.isoformat(), sesion.actividad))


def leer_hechas(con: sqlite3.Connection, estudiante_id: str, sesiones: list[Sesion]) -> list[Sesion]:
    """Las sesiones confirmadas que siguen en el horario (en el orden del horario)."""
    filas = {(f["dia"], f["inicio"], f["actividad"]) for f in con.execute(
        "SELECT dia, inicio, actividad FROM sesiones_hechas WHERE estudiante_id = ?", (estudiante_id,))}
    return [s for s in sesiones if (s.dia.isoformat(), s.inicio.isoformat(), s.actividad) in filas]


def borrar_hechas(con: sqlite3.Connection, estudiante_id: str) -> None:
    """Un plan nuevo empieza sin sesiones hechas."""
    with con:
        con.execute("DELETE FROM sesiones_hechas WHERE estudiante_id = ?", (estudiante_id,))


# --- Deshacer el último cambio (paso 11) ----------------------------------------------------------

class Anterior(BaseModel):
    """El estado antes del último cambio y qué cambio vino después."""

    guardado: PlanGuardado
    cambio: str


def guardar_anterior(con: sqlite3.Connection, estudiante_id: str, guardado: PlanGuardado, cambio: str) -> None:
    """Guarda el estado anterior a un cambio; solo se recuerda el último."""
    with con:
        con.execute("INSERT OR REPLACE INTO plan_anterior VALUES (?, ?, ?, ?)",
                    (estudiante_id, guardado.model_dump_json(), cambio, _ahora()))


def leer_anterior(con: sqlite3.Connection, estudiante_id: str) -> Anterior | None:
    """El estado antes del último cambio, o None si no hay nada que deshacer."""
    fila = con.execute("SELECT guardado, cambio FROM plan_anterior WHERE estudiante_id = ?", (estudiante_id,)).fetchone()
    return Anterior(guardado=PlanGuardado.model_validate_json(fila["guardado"]), cambio=fila["cambio"]) if fila else None


def borrar_anterior(con: sqlite3.Connection, estudiante_id: str) -> None:
    """Ya se deshizo, o el plan es nuevo: no queda nada que deshacer."""
    with con:
        con.execute("DELETE FROM plan_anterior WHERE estudiante_id = ?", (estudiante_id,))
