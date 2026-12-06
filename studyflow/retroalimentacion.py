"""Retroalimentación: lo que propuso el MLP al crear el plan y el horario que el estudiante calificó, sin nombres. Ver StudyFlow_Persistencia.ipynb, paso 8."""
from datetime import date

from pydantic import BaseModel, Field

from studyflow.asignacion import Prediccion, ResultadoAsignacion, Sesion, TRAMOS, _dividir_dias
from studyflow.disponibilidad import capacidad_dia, capacidad_entre, minutos
from studyflow.mlp import entradas_crudas
from studyflow.models import PlanEntrada


class UsoMLP(BaseModel):
    """Lo que se le pidió al MLP para una actividad: sus entradas sin escalar y su predicción (fija si la entrega es urgente)."""

    nombre: str
    urgente: bool
    entradas: dict[str, float]
    prioridad: float
    perfil: list[float]


def uso_mlp(plan: PlanEntrada, fecha_inicio: date, predicciones: list[Prediccion], urg: set[str]) -> list[UsoMLP]:
    """Una fila por actividad. Las entradas de las normales se calculan como las vio el MLP (sin las urgentes);
    las de las urgentes, con el plan completo, solo como referencia."""
    sin = plan.model_copy(update={"actividades": [a for a in plan.actividades if a.nombre not in urg]})
    crudas = dict(zip([a.nombre for a in sin.actividades], entradas_crudas(sin, fecha_inicio)))
    crudas |= {a.nombre: c for a, c in zip(plan.actividades, entradas_crudas(plan, fecha_inicio)) if a.nombre in urg}
    return [UsoMLP(nombre=a.nombre, urgente=a.nombre in urg, entradas=crudas[a.nombre], prioridad=p.prioridad, perfil=p.perfil)
            for a, p in zip(plan.actividades, predicciones)]


def _horas(s: Sesion) -> float:
    return (minutos(s.fin) - minutos(s.inicio)) / 60


def reparto(plan: PlanEntrada, sesiones: list[Sesion], inicio: date, nombre: str, fecha_limite: date) -> list[float]:
    """Horas de una actividad en cada tramo de su ventana: los días con disponibilidad desde `inicio` hasta la entrega,
    partidos en tres como lo hace la asignación. Una sesión de un día que ya no tiene disponibilidad cuenta en el tramo donde cae."""
    dias = sorted(d.dia for d in plan.disponibilidad if inicio <= d.dia < fecha_limite and capacidad_dia(d, plan.max_horas_dia) > 0)
    tramos = _dividir_dias(dias)
    out = [0.0] * TRAMOS
    for s in sesiones:
        if s.actividad == nombre:
            out[max((k for k, t in enumerate(tramos) if t and t[0] <= s.dia), default=0)] += _horas(s)
    return [round(h, 4) for h in out]


class ActividadPropuesta(BaseModel):
    """Una actividad tal como quedó al crear el plan."""

    nombre: str
    prioridad: str
    dificultad: str
    fecha_limite: date
    horas: float
    mlp: UsoMLP | None
    reparto: list[float]


class Propuesta(BaseModel):
    """La foto del plan recién creado: desde qué día se planificó y qué dijo el MLP de cada actividad."""

    inicio: date
    actividades: list[ActividadPropuesta]


def propuesta(plan: PlanEntrada, horario: ResultadoAsignacion, uso: list[UsoMLP], inicio: date) -> Propuesta:
    """Arma la propuesta con el plan y el horario que acaban de crearse."""
    por_nombre = {u.nombre: u for u in uso}
    return Propuesta(inicio=inicio, actividades=[
        ActividadPropuesta(nombre=a.nombre, prioridad=a.prioridad.value, dificultad=a.dificultad.value, fecha_limite=a.fecha_limite,
                           horas=a.horas_estimadas, mlp=por_nombre.get(a.nombre),
                           reparto=reparto(plan, horario.sesiones, inicio, a.nombre, a.fecha_limite))
        for a in plan.actividades])


class RetroActividad(BaseModel):
    """Una fila de `retro_actividades`: sin nombre. Lo que no se conoce queda en None
    (una actividad agregada después no tiene propuesta; una quitada no tiene horario final)."""

    prioridad: str
    dificultad: str
    urgente: bool | None
    en_propuesta: bool
    en_final: bool
    x_dias: float | None = None
    x_horas: float | None = None
    x_ventana: float | None = None
    x_carga: float | None = None
    prioridad_mlp: float | None = None
    perfil: list[float] | None = None
    propuesto: list[float] | None = None
    final: list[float] | None = None
    horas_solicitadas: float | None = None
    horas_asignadas: float | None = None
    estado: str | None = None


class Retro(BaseModel):
    """Una calificación: el horario calificado y lo que el MLP había propuesto, sin nada que identifique al estudiante."""

    estrellas: int = Field(ge=1, le=5)
    modelo: str
    dia_semana: int             # 0 = lunes, del día en que se creó el plan
    n_actividades: int
    duracion_sesion: int
    max_horas_dia: float | None
    horas_disponibles: float    # desde que se creó el plan
    cambios: int | None         # cambios aplicados después de crearlo (None si el plan es anterior a la retroalimentación)
    fijadas: int
    actividades: list[RetroActividad]


def armar_retro(estrellas: int, plan: PlanEntrada, horario: ResultadoAsignacion, fijadas: list[Sesion], prop: Propuesta | None,
                cambios: int | None, modelo: str, hoy: date) -> Retro:
    """Junta la propuesta y el horario vigente por nombre (solo en memoria) y devuelve filas sin nombres:
    primero las actividades del plan actual, en su orden, y después las que se quitaron."""
    inicio = prop.inicio if prop else hoy
    antes = {a.nombre: a for a in (prop.actividades if prop else [])}
    resumen = {x.nombre: x for x in horario.actividades}
    filas = []
    for a in plan.actividades:
        p, x = antes.get(a.nombre), resumen.get(a.nombre)
        filas.append(_fila(p, prioridad=a.prioridad.value, dificultad=a.dificultad.value, en_final=True,
                           final=reparto(plan, horario.sesiones, inicio, a.nombre, a.fecha_limite),
                           horas_solicitadas=a.horas_estimadas, horas_asignadas=x.horas_asignadas if x else None,
                           estado=x.estado.value if x else None))
    actuales = {a.nombre for a in plan.actividades}
    filas += [_fila(p, prioridad=p.prioridad, dificultad=p.dificultad, en_final=False) for n, p in antes.items() if n not in actuales]
    return Retro(estrellas=estrellas, modelo=modelo, dia_semana=inicio.weekday(), n_actividades=len(plan.actividades),
                 duracion_sesion=plan.duracion_sesion, max_horas_dia=plan.max_horas_dia,
                 horas_disponibles=capacidad_entre(plan.disponibilidad, plan.max_horas_dia, inicio, date.max), cambios=cambios,
                 fijadas=len(fijadas), actividades=filas)


def _fila(p: ActividadPropuesta | None, **datos) -> RetroActividad:
    """Una fila con lo que se sabe de la propuesta (si la hay) y del horario final."""
    if p is None:
        return RetroActividad(urgente=None, en_propuesta=False, **datos)
    m = p.mlp
    return RetroActividad(urgente=m.urgente if m else None, en_propuesta=True, propuesto=p.reparto, **datos,
                          **({"x_dias": m.entradas["dias"], "x_horas": m.entradas["horas"], "x_ventana": m.entradas["ventana"],
                              "x_carga": m.entradas["carga"], "prioridad_mlp": m.prioridad, "perfil": m.perfil} if m else {}))
