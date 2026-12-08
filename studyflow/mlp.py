"""Puente con el MLP guardado: entradas de cada actividad y predicción. Ver StudyFlow_MLP.ipynb, pasos 5 a 7; entradas sin escalar, StudyFlow_Persistencia.ipynb, paso 8."""
import hashlib
import io
import json
from datetime import date
from pathlib import Path

import numpy as np

from studyflow.asignacion import Prediccion
from studyflow.disponibilidad import capacidad_entre, dias_con_capacidad
from studyflow.models import PlanEntrada

CARPETA_MODELOS = Path(__file__).resolve().parent.parent / "modelos"
ARCHIVO_PESOS = "studyflow_mlp_pesos.npz"


def _escalar(x: float, rango: list[float]) -> float:
    """Recorta al rango de entrenamiento y escala a [-1, 1]."""
    lo, hi = rango
    return 2.0 * (min(max(x, lo), hi) - lo) / (hi - lo) - 1.0


def entradas_crudas(plan: PlanEntrada, fecha_inicio: date) -> list[dict[str, float]]:
    """Las entradas numéricas de cada actividad sin escalar (días, horas, ventana y carga), en el orden de `plan.actividades`.
    Prioridad y dificultad son niveles y se toman de la actividad."""
    filas = []
    for a in plan.actividades:
        ventana = capacidad_entre(plan.disponibilidad, plan.max_horas_dia, fecha_inicio, a.fecha_limite)
        vencen = sum(b.horas_estimadas for b in plan.actividades if b.fecha_limite <= a.fecha_limite)
        filas.append({"dias": dias_con_capacidad(plan.disponibilidad, plan.max_horas_dia, fecha_inicio, a.fecha_limite),
                      "horas": a.horas_estimadas, "ventana": ventana, "carga": vencen / ventana if ventana > 0 else 1.0})
    return filas


def caracteristicas(plan: PlanEntrada, fecha_inicio: date, escalado: dict) -> list[list[float]]:
    """Las 6 entradas de cada actividad, en el orden de `plan.actividades` y de `escalado["entradas"]`."""
    filas = []
    for a, c in zip(plan.actividades, entradas_crudas(plan, fecha_inicio)):
        x = {"x_dias": _escalar(c["dias"], escalado["dias"]),
             "x_prioridad": escalado["nivel"][a.prioridad.value],
             "x_dificultad": escalado["nivel"][a.dificultad.value],
             "x_horas": _escalar(c["horas"], escalado["horas"]),
             "x_ventana": _escalar(c["ventana"], escalado["ventana"]),
             "x_carga": _escalar(c["carga"], [0.0, 1.0])}
        filas.append([x[k] for k in escalado["entradas"]])
    return filas


class PredictorMLP:
    """La red guardada, calculada con NumPy (sin TensorFlow): 6 -> 32 ReLU -> 16 ReLU -> prioridad (sigmoide) y reparto (softmax).
    Los pesos salen de `studyflow_mlp.keras` (StudyFlow_MLP.ipynb, paso 7)."""

    def __init__(self, carpeta: Path = CARPETA_MODELOS):
        datos = (Path(carpeta) / ARCHIVO_PESOS).read_bytes()
        with np.load(io.BytesIO(datos)) as pesos:
            self.pesos = {k: pesos[k] for k in pesos.files}
        self.escalado = json.loads((Path(carpeta) / "escalado.json").read_text(encoding="utf-8"))
        self.version = hashlib.sha256(datos).hexdigest()[:12]          # para la retroalimentación

    def salidas(self, x: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Las dos salidas de la red para una matriz de entradas ya escaladas (una fila por actividad)."""
        w = self.pesos
        h = np.maximum(np.asarray(x, dtype="float32") @ w["w1"] + w["b1"], 0)
        h = np.maximum(h @ w["w2"] + w["b2"], 0)
        prioridad = 1 / (1 + np.exp(-(h @ w["wp"] + w["bp"])))
        z = h @ w["wr"] + w["br"]
        e = np.exp(z - z.max(axis=1, keepdims=True))
        return prioridad, e / e.sum(axis=1, keepdims=True)

    def predecir(self, plan: PlanEntrada, fecha_inicio: date) -> list[Prediccion]:
        x = np.array(caracteristicas(plan, fecha_inicio, self.escalado), dtype="float32").reshape(-1, 6)
        prioridad, reparto = self.salidas(x)
        return [Prediccion(prioridad=float(p[0]), perfil=[float(v) for v in r]) for p, r in zip(prioridad, reparto)]
