"""Pruebas de las rutas de la API con TestClient, un MLP fijo y un LLM simulado. Ver README, sección API."""
import os
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from conftest import LLMGuion, PredictorFijo, act, dias, f, plan
from studyflow.api import Config, crear_app

HOY = datetime.now(ZoneInfo("America/Bogota")).date()      # la API usa la hora real del servidor, en Bogotá


def plan_json() -> dict:
    """Un plan que cabe, con fechas desde hoy."""
    return plan([act("Parcial de IA", 6, 6, "alta", "alta", inicio=HOY), act("Taller", 5, 3, inicio=HOY)], dias(0, 10, pares=(("06:00", "09:00"), ("18:00", "21:00")), inicio=HOY))


def cliente(tmp_path, *ordenes, **config) -> tuple[TestClient, LLMGuion]:
    """Un cliente con su propia base, el MLP fijo y un LLM que responde el guion."""
    llm = LLMGuion(*ordenes)
    app = crear_app(Config(ruta_db=str(tmp_path / "api.db"), **config), mlp=PredictorFijo(), llamar=llm)
    return TestClient(app), llm


def nuevo(c: TestClient) -> dict:
    """Encabezado de un estudiante recién creado."""
    r = c.post("/estudiantes")
    assert r.status_code == 201
    return {"X-Estudiante-Id": r.json()["estudiante_id"]}


def test_salud_usa_la_hora_de_bogota(tmp_path):
    """/salud responde y su hora es la de Bogotá, no la del reloj del servidor en UTC."""
    c, _ = cliente(tmp_path)
    with c:
        hora = datetime.fromisoformat(c.get("/salud").json()["hora"])
    assert abs(hora - datetime.now(ZoneInfo("America/Bogota")).replace(tzinfo=None)) < timedelta(minutes=1)


def test_sirve_el_front_compilado_sin_tapar_la_api(tmp_path):
    """Con STUDYFLOW_FRONT (en Docker) "/" devuelve la página y sus archivos, y las rutas de la API siguen respondiendo JSON."""
    front = tmp_path / "front"
    (front / "assets").mkdir(parents=True)
    (front / "index.html").write_text("<!doctype html><title>StudyFlow</title>")
    (front / "assets" / "app.js").write_text("console.log(1)")
    c, _ = cliente(tmp_path, carpeta_front=str(front))
    with c:
        pagina = c.get("/?id=abc")
        assert pagina.status_code == 200 and "StudyFlow" in pagina.text and pagina.headers["content-type"].startswith("text/html")
        assert pagina.headers["cache-control"] == "no-cache"                     # una versión nueva se ve al recargar
        js = c.get("/assets/app.js")
        assert js.status_code == 200 and "immutable" in js.headers["cache-control"]
        assert c.get("/salud").json()["estado"] == "ok"
        assert c.post("/estudiantes").status_code == 201
        assert c.get("/no-existe.txt").status_code == 404
    sin, _ = cliente(tmp_path)
    with sin:
        assert sin.get("/").status_code == 404                  # sin la variable (en local) no se sirve nada en "/"


def test_identificador_desconocido_o_ausente(tmp_path):
    """Un identificador que no existe da 404 (el front pide otro) y sin encabezado la petición es inválida (422)."""
    c, _ = cliente(tmp_path)
    with c:
        assert c.get("/estado", headers={"X-Estudiante-Id": "no-existe"}).status_code == 404
        assert c.get("/estado").status_code == 422
        h = nuevo(c)
        assert c.get("/estado", headers=h).json() == {"plan": None, "horario": None, "bloques": [], "fijadas": [], "decision": None, "calificacion": None, "hechas": [], "deshacer": None}


def test_flujo_completo_por_http(tmp_path):
    """Crear el plan, pedir un cambio por chat, confirmarlo y verlo en /estado."""
    c, llm = cliente(tmp_path, {"accion": "bloquear_dia", "fecha": {"tipo": "fecha_exacta", "fecha": f(1, HOY)}})
    with c:
        h = nuevo(c)
        creado = c.post("/plan", json={"plan": plan_json()}, headers=h).json()
        assert creado["tipo"] == "aplicada" and creado["texto_horario"]
        assert c.post("/plan", json={"plan": plan_json()}, headers=h).json()["tipo"] == "confirmar_reemplazo"
        pedido = c.post("/mensaje", json={"texto": "mañana no puedo"}, headers=h).json()
        assert pedido["tipo"] == "confirmacion"
        hecho = c.post("/confirmacion", json={"aceptar": True}, headers=h).json()
        assert hecho["tipo"] == "aplicada"
        estado = c.get("/estado", headers=h).json()
        assert estado == hecho["estado"] and not any(s["dia"] == f(1, HOY) for s in estado["horario"]["sesiones"])
    assert llm.llamadas == ["OrdenLLM"]                     # crear y aplicar no narran el horario


def test_inactivo_se_borra_y_da_404(tmp_path):
    """Al arrancar, la API borra a quien no la usa hace 7 días: su identificador da 404. Cada petición cuenta como uso."""
    import sqlite3
    c, _ = cliente(tmp_path)
    with c:
        viejo, activo = nuevo(c), nuevo(c)
        assert c.get("/estado", headers=activo).status_code == 200
    con = sqlite3.connect(tmp_path / "api.db")
    with con:
        hace = (datetime.now(ZoneInfo("America/Bogota")) - timedelta(days=8)).replace(tzinfo=None).isoformat(timespec="seconds")
        con.execute("UPDATE estudiantes SET creado_en = ? WHERE id = ?", (hace, viejo["X-Estudiante-Id"]))
        con.execute("DELETE FROM ultima_visita WHERE estudiante_id = ?", (viejo["X-Estudiante-Id"],))
    con.close()
    c, _ = cliente(tmp_path)
    with c:
        assert c.get("/estado", headers=viejo).status_code == 404
        assert c.get("/estado", headers=activo).status_code == 200


def test_retroalimentacion_por_http(tmp_path):
    """Calificar con 1 a 5 estrellas; fuera de ese rango es 422 y /estado devuelve la calificación del plan."""
    c, _ = cliente(tmp_path)
    with c:
        h = nuevo(c)
        assert c.post("/retroalimentacion", json={"estrellas": 3}, headers=h).json()["tipo"] == "rechazada"     # sin plan
        c.post("/plan", json={"plan": plan_json()}, headers=h)
        assert c.post("/retroalimentacion", json={"estrellas": 6}, headers=h).status_code == 422
        assert c.post("/retroalimentacion", json={"estrellas": 0}, headers=h).status_code == 422
        r = c.post("/retroalimentacion", json={"estrellas": 5}, headers=h).json()
        assert r["tipo"] == "calificada" and r["estado"]["calificacion"] == 5
        assert c.get("/estado", headers=h).json()["calificacion"] == 5


def test_mover_y_no_hecha_por_http(tmp_path):
    """Mover desde el calendario fija la sesión; una hora fuera de la rejilla de 30 min se rechaza (422); una sesión futura no se marca hecha ni no hecha; el cambio se deshace una vez."""
    c, _ = cliente(tmp_path)
    with c:
        h = nuevo(c)
        sesiones = c.post("/plan", json={"plan": plan_json()}, headers=h).json()["estado"]["horario"]["sesiones"]
        taller = next(s for s in sesiones if s["actividad"] == "Taller" and s["dia"] > HOY.isoformat())
        cuerpo = {"actividad": "Taller", "dia_origen": taller["dia"], "dia_destino": f(4, HOY), "hora_inicio": "18:00"}
        r = c.post("/sesiones/mover", json=cuerpo, headers=h).json()
        assert r["tipo"] == "aplicada" and r["estado"]["fijadas"]
        assert c.post("/sesiones/mover", json={**cuerpo, "hora_inicio": "18:15"}, headers=h).status_code == 422
        a, b = r["estado"]["bloques"][0], next(x for x in r["estado"]["bloques"] if x["actividad"] != r["estado"]["bloques"][0]["actividad"])
        cambio = c.post("/sesiones/intercambiar", json={"a": {"dia": a["dia"], "hora": a["inicio"]}, "b": {"dia": b["dia"], "hora": b["inicio"]}}, headers=h)
        assert cambio.status_code == 200 and cambio.json()["tipo"] in ("aplicada", "rechazada") and cambio.json()["mensaje"]
        futura = {"actividad": "Taller", "dia": f(4, HOY), "inicio": "18:00:00", "fin": "19:00:00"}
        assert c.post("/sesiones/no-hecha", json=futura, headers=h).json()["tipo"] == "rechazada"     # todavía no ha pasado
        marca = c.post("/sesiones/hecha", json={**futura, "hecha": True}, headers=h).json()
        assert marca["tipo"] == "rechazada" and marca["estado"]["hechas"] == []                     # tampoco se marca como hecha
        assert c.post("/sesiones/hecha", json={"actividad": "Taller"}, headers=h).status_code == 422
        assert r["estado"]["deshacer"] == r["mensaje"]                                          # el mover de arriba quedó para deshacer
        d = c.post("/deshacer", headers=h).json()
        assert d["tipo"] == "aplicada" and d["estado"]["deshacer"] is None
        assert c.post("/deshacer", headers=h).json()["tipo"] == "rechazada"                     # solo un nivel


def test_el_historial_llega_al_interprete_cortado(tmp_path):
    """El chat manda sus últimos mensajes: se usan los últimos 7, cada uno de hasta 500 caracteres, y no se guardan."""
    c, llm = cliente(tmp_path, {"accion": "consultar_horario"})
    with c:
        h = nuevo(c)
        c.post("/plan", json={"plan": plan_json()}, headers=h)
        historial = [{"rol": "estudiante", "texto": f"m{k}"} for k in range(10)] + [{"rol": "asistente", "texto": "y" * 900}]
        r = c.post("/mensaje", json={"texto": "¿qué tengo?", "historial": historial}, headers=h)
        assert r.status_code == 200
        contenido = next(x for x, n in zip(llm.contenidos, llm.llamadas) if n == "OrdenLLM")
        assert "estudiante: m3\n" not in contenido and "estudiante: m4\n" in contenido and "y" * 500 + "\n</conversacion_previa>" in contenido
        assert c.post("/mensaje", json={"texto": "hola", "historial": [{"rol": "sistema", "texto": "x"}]}, headers=h).status_code == 422


def test_mensaje_vacio_o_largo_se_rechaza_sin_llamar_al_llm(tmp_path):
    """Los 500 caracteres se validan en la entrada: ni se llama al LLM."""
    c, llm = cliente(tmp_path)
    with c:
        h = nuevo(c)
        assert c.post("/mensaje", json={"texto": "x" * 501}, headers=h).status_code == 422
        assert c.post("/mensaje", json={"texto": ""}, headers=h).status_code == 422
    assert llm.llamadas == []


def test_limite_por_estudiante(tmp_path):
    """Pasado el límite por minuto se responde 429; consultar /estado no cuenta."""
    c, _ = cliente(tmp_path, *[{"accion": "fuera_de_alcance", "motivo": "saludo"}] * 3, peticiones_min=2)
    with c:
        h = nuevo(c)
        codigos = [c.post("/mensaje", json={"texto": "hola"}, headers=h).status_code for _ in range(3)]
        assert codigos == [200, 200, 429] and c.get("/estado", headers=h).status_code == 200
        otro = nuevo(c)
        assert c.post("/mensaje", json={"texto": "hola"}, headers=otro).status_code == 200      # el límite es por estudiante


def test_limite_de_estudiantes_por_ip(tmp_path):
    """No se pueden crear identificadores sin fin desde la misma conexión."""
    c, _ = cliente(tmp_path, estudiantes_ip_hora=2)
    with c:
        assert [c.post("/estudiantes").status_code for _ in range(3)] == [201, 201, 429]


def test_tope_diario_del_llm(tmp_path):
    """Al llegar al tope del día no se llama más al LLM: el intérprete avisa. Crear el plan no gasta llamadas."""
    c, llm = cliente(tmp_path, {"accion": "fuera_de_alcance", "motivo": "saludo"}, llm_dia=1)
    with c:
        h = nuevo(c)
        assert c.post("/plan", json={"plan": plan_json()}, headers=h).json()["tipo"] == "aplicada"
        assert c.post("/mensaje", json={"texto": "hola"}, headers=h).json()["tipo"] == "fuera_de_alcance"     # gasta la única llamada
        r = c.post("/mensaje", json={"texto": "hola"}, headers=h).json()
        assert r["tipo"] == "rechazada" and "Inténtalo de nuevo" in r["mensaje"]
    assert llm.llamadas == ["OrdenLLM"]


def test_eliminar_plan_por_http(tmp_path):
    """DELETE /plan borra el horario, y el mismo identificador puede crear otro sin que pida reemplazo."""
    c, _ = cliente(tmp_path)
    with c:
        h = nuevo(c)
        assert c.post("/plan", json={"plan": plan_json()}, headers=h).json()["tipo"] == "aplicada"
        r = c.delete("/plan", headers=h)
        assert r.status_code == 200 and r.json()["tipo"] == "eliminado" and r.json()["estado"]["plan"] is None
        assert c.get("/estado", headers=h).json()["plan"] is None
        assert c.delete("/plan", headers=h).json()["tipo"] == "eliminado"
        assert c.delete("/plan").status_code == 422 and c.delete("/plan", headers={"X-Estudiante-Id": "no-existe"}).status_code == 404
        assert c.post("/plan", json={"plan": plan_json()}, headers=h).json()["tipo"] == "aplicada"


def test_cors_solo_para_el_front(tmp_path):
    """El navegador solo deja llamar a la API desde el origen del front."""
    c, _ = cliente(tmp_path, origenes=["http://localhost:5173"])
    with c:
        bien = c.options("/estado", headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "GET"})
        borrar = c.options("/plan", headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "DELETE"})
        mal = c.options("/estado", headers={"Origin": "http://otro.com", "Access-Control-Request-Method": "GET"})
    assert bien.headers.get("access-control-allow-origin") == "http://localhost:5173"
    assert "access-control-allow-origin" not in mal.headers
    assert borrar.status_code == 200 and "DELETE" in borrar.headers["access-control-allow-methods"]


@pytest.mark.llm_real
def test_flujo_con_el_llm_real(tmp_path):
    """Crear el plan, pedir un cambio por chat y confirmarlo con el LLM y el MLP reales (3 llamadas al LLM)."""
    if not os.environ.get("OPENAI_API_KEY", "").strip():
        pytest.skip("sin OPENAI_API_KEY en el .env")
    from studyflow.llm import llamar_llm
    from studyflow.mlp import PredictorMLP
    with TestClient(crear_app(Config(ruta_db=str(tmp_path / "real.db")), mlp=PredictorMLP(), llamar=llamar_llm)) as c:
        h = nuevo(c)
        creado = c.post("/plan", json={"plan": plan_json()}, headers=h).json()
        assert creado["tipo"] == "aplicada" and creado["texto_horario"]
        print("\nRedactor:", creado["texto_horario"])
        pedido = c.post("/mensaje", json={"texto": "pasado mañana no puedo estudiar"}, headers=h).json()
        assert pedido["tipo"] == "confirmacion", pedido
        print("Confirmación:", pedido["mensaje"])
        hecho = c.post("/confirmacion", json={"aceptar": True}, headers=h).json()
        assert hecho["tipo"] == "aplicada", hecho
        assert not any(s["dia"] == f(2, HOY) for s in hecho["estado"]["horario"]["sesiones"])
        print("Después del cambio:", hecho["texto_horario"])
