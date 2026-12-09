import { useCallback, useEffect, useRef, useState } from 'react';
import logo from './assets/logo.png';
import { api, ErrorApi, idGuardado, modoSimulado, usarId } from './api';
import { tomarIdDeUrl } from './utils/enlace';
import type { Bloque, DecisionVista, Estado, Opcion, Respuesta, Turno } from './api';
import { ahoraMin, etiquetaL, fmtH, hm, hoyISO, toMin } from './utils/fechas';
import { type Formulario, aPlanEntrada, formularioEjemplo, formularioEjemploMargen, formularioEjemploUrgente, formularioVacio, planAFormulario, validarFormulario } from './utils/formulario';
import { esHecha, sesionesDe, yaEmpezo } from './utils/horario';
import { borrarPendiente, guardarPendiente, leerPendiente } from './utils/pendiente';
import { type DatosModal, Modal, Toasts, useToasts } from './components/Avisos';
import { PasoDisponibilidad } from './components/PasoDisponibilidad';
import { PasoActividades } from './components/PasoActividades';
import { PasoHorario } from './components/PasoHorario';
import { InterruptorTema } from './components/Tema';
import { AvisoPrivacidad, TextoPrivacidad, avisoAceptado } from './components/AvisoPrivacidad';
import { BotonAsistente, Chat, type MensajeChat } from './components/Asistente';

/** Si es true, texto_horario se muestra en el chat: en una consulta, el horario contado por el redactor; al crear o cambiar, el mensaje de cierre. */
const MOSTRAR_TEXTO_HORARIO = true;
/** Mensajes anteriores del chat que viajan con cada mensaje (los mismos que la API usa). Solo viven en esta pestaña: al recargar se pierden. */
const MAX_HISTORIAL = 7;

const ir = (id: string) => document.getElementById(id)?.scrollIntoView({ behavior: 'smooth', block: 'start' });
const TEXTO_OPCION: Record<Opcion, string> = {
  abrir_tiempo: 'Quiero abrir más tiempo',
  recortar: 'Prefiero recortar actividades',
  cancelar: 'Cancela el cambio',
};

let idMensaje = 0;
const bot = (texto: string, extra: Partial<MensajeChat> = {}): MensajeChat => ({ id: ++idMensaje, rol: 'bot', texto, ...extra });

/** Mensaje de una decisión que se recupera al recargar (la API solo guarda las opciones, no el texto). */
const textoDecision = (d: DecisionVista) =>
  `No me alcanza el tiempo: faltan ${fmtH(d.faltan_horas * 60)} antes del ${etiquetaL(d.fecha_critica)}. ¿Cómo lo resolvemos?`;

export default function App() {
  const hoy = hoyISO();
  const [form, setForm] = useState<Formulario>(() => formularioVacio(hoy));
  const [errores, setErrores] = useState<string[]>([]);
  const [estado, setEstado] = useState<Estado | null>(null);
  const [generando, setGenerando] = useState(false);
  const [trabajando, setTrabajando] = useState(false);
  const [versionPlan, setVersionPlan] = useState(0);
  const [avisos, setAvisos] = useState<string[]>([]);
  const [mensajes, setMensajes] = useState<MensajeChat[]>([]);
  const [escribiendo, setEscribiendo] = useState(false);
  const [chatAbierto, setChatAbierto] = useState(false);
  const [burbuja, setBurbuja] = useState(true);
  const [modal, setModal] = useState<DatosModal | null>(null);
  const { toasts, toast } = useToasts();
  const [privacidad, setPrivacidad] = useState(avisoAceptado);
  const [resaltarAviso, setResaltarAviso] = useState(false);
  const ocupado = useRef(false);

  const hayPlan = !!estado?.plan;
  /** El asistente también existe cuando el primer plan no cupo: no hay horario, pero sí una decisión pendiente. */
  const hayAsistente = hayPlan || !!estado?.decision;

  const reiniciarTodo = useCallback(() => {
    setEstado(null);
    setMensajes([]);
    setAvisos([]);
    setChatAbierto(false);
    borrarPendiente();
  }, []);

  const manejarError = useCallback(
    (e: unknown) => {
      if (e instanceof ErrorApi && e.status === 404)
        return setModal({
          titulo: 'No encontramos tu sesión',
          contenido: <p>El identificador que guardaba este navegador ya no existe en el servidor (los horarios sin uso se borran a los 7 días), así que el horario anterior no se puede recuperar. Empezaremos de nuevo con un identificador nuevo.</p>,
          ok: 'Entendido',
          soloOk: true,
          onOk: reiniciarTodo,
        });
      if (e instanceof ErrorApi) return toast(e.message, 'err');
      toast('Ocurrió un error inesperado. Intenta de nuevo.', 'err');
    },
    [toast, reiniciarTodo],
  );

  // Al abrir la página: estado guardado, decisión pendiente y confirmación pendiente.
  useEffect(() => {
    let vivo = true;
    // Enlace de "Seguir en otro dispositivo" (?id=...): se adopta ese identificador; si este navegador ya tenía otro, se pregunta.
    const idUrl = modoSimulado ? null : tomarIdDeUrl();
    if (idUrl === '') toast('El enlace que abriste no es válido. Pídelo de nuevo en el dispositivo donde creaste tu horario.', 'warn');
    else if (idUrl) {
      const actual = idGuardado();
      if (!actual || actual === idUrl) usarId(idUrl);
      else
        setModal({
          titulo: '¿Abrir el horario del enlace?',
          contenido: (
            <p>
              Este navegador ya tiene otro horario. Si abres el del enlace, aquí verás ese y dejarás de ver el actual (no se borra de inmediato,
              pero solo podrás volver a él con su propio enlace).
            </p>
          ),
          ok: 'Abrir el del enlace',
          cancelar: 'Quedarme con el actual',
          onOk: () => {
            usarId(idUrl);
            location.reload();
          },
        });
    }
    api
      .estado()
      .then((e) => {
        if (!vivo) return;
        setEstado(e);
        if (e.plan && e.plan.actividades.every((a) => a.fecha_limite > hoy)) setForm(planAFormulario(e.plan, hoy));
        const inicial: MensajeChat[] = [];
        if (e.decision) inicial.push(bot(textoDecision(e.decision), { tipo: 'decision', activa: true }));
        else {
          const p = leerPendiente();
          if (p && e.plan) inicial.push(bot(p, { tipo: 'confirmacion', activa: true }));
        }
        if (inicial.length) setMensajes(inicial);
      })
      .catch((e) => {
        if (!vivo) return;
        if (e instanceof ErrorApi && e.status === 404)        // un 404 al abrir: el horario se borró por inactividad; se empieza de cero
          toast('Tu horario anterior se eliminó porque pasaron 7 días sin usar la página. Crea uno nuevo cuando quieras.', 'warn');
        else manejarError(e);
      });
    return () => {
      vivo = false;
    };
  }, [manejarError, hoy]);

  useEffect(() => {
    document.body.classList.toggle('chat-abierto', chatAbierto && hayAsistente);
  }, [chatAbierto, hayAsistente]);

  const pendiente: 'confirmacion' | 'decision' | null = estado?.decision
    ? 'decision'
    : mensajes.some((m) => m.tipo === 'confirmacion' && m.activa)
      ? 'confirmacion'
      : null;

  /** Agrega al chat la respuesta de la API (y, si se pide, el horario contado por el redactor). */
  const agregarBot = useCallback((r: Respuesta, conTexto = true) => {
    if (r.tipo === 'confirmacion') guardarPendiente(r.mensaje);
    else borrarPendiente();
    setMensajes((ms) => {
      const nuevos: MensajeChat[] = [];
      if (r.mensaje) nuevos.push(bot(r.mensaje, { tipo: r.tipo, activa: r.tipo === 'confirmacion' || r.tipo === 'decision' }));
      if (conTexto && MOSTRAR_TEXTO_HORARIO && r.texto_horario) nuevos.push(bot(r.texto_horario));
      return [...ms.map((m) => (m.activa ? { ...m, activa: false } : m)), ...nuevos];
    });
    if (r.tipo === 'confirmacion' || r.tipo === 'decision') setBurbuja(true);
  }, []);

  /** Aplica una respuesta de la API: estado, avisos y, si corresponde, el mensaje en el chat. */
  const procesar = useCallback(
    (r: Respuesta, origen: 'chat' | 'calendario') => {
      setEstado(r.estado);
      if (r.avisos.length) setAvisos((a) => [...a, ...r.avisos]);
      if (origen === 'chat') return agregarBot(r);
      if (r.tipo === 'aplicada') toast(r.mensaje, 'ok');
      else if (r.tipo === 'decision') {
        agregarBot(r, false);
        setChatAbierto(true);
      } else toast(r.mensaje, r.tipo === 'rechazada' ? 'err' : '');
    },
    [agregarBot, toast],
  );

  /** Evita mandar dos cambios a la vez (la API también tiene un candado por estudiante). */
  const unaVez = async (fn: () => Promise<void>) => {
    if (ocupado.current) return toast('Espera un momento: todavía estoy aplicando el cambio anterior.', 'warn');
    ocupado.current = true;
    setTrabajando(true);
    try {
      await fn();
    } catch (e) {
      manejarError(e);
    } finally {
      ocupado.current = false;
      setTrabajando(false);
    }
  };

  // --- Crear el plan (POST /plan) ---
  const crear = (reemplazar: boolean) =>
    unaVez(async () => {
      setGenerando(true);
      try {
        const r = await api.crearPlan(aPlanEntrada(form), reemplazar);
        if (r.tipo === 'confirmar_reemplazo') {
          setModal({ titulo: 'Ya tienes un plan', contenido: <p>{r.mensaje}</p>, ok: 'Sí, reemplazar', cancelar: 'Volver', onOk: () => crear(true) });
          return;
        }
        if (r.tipo === 'rechazada') {
          setErrores([r.mensaje]);
          setTimeout(() => document.getElementById('errores')?.scrollIntoView({ behavior: 'smooth', block: 'center' }), 30);
          return;
        }
        setErrores([]);
        setEstado(r.estado);
        setAvisos(r.avisos);
        setVersionPlan((v) => v + 1);
        borrarPendiente();
        if (r.tipo === 'decision') {
          // El primer plan no cupo: no hay horario todavía, solo la decisión.
          setMensajes([bot(r.mensaje, { tipo: 'decision', activa: true })]);
          setChatAbierto(true);
          return;
        }
        setMensajes([bot(r.mensaje, { tipo: r.tipo }), ...(MOSTRAR_TEXTO_HORARIO && r.texto_horario ? [bot(r.texto_horario)] : [])]);
        setBurbuja(true);
        toast(reemplazar ? 'Plan reemplazado. Este es tu nuevo horario.' : 'Listo, este es tu horario.', 'ok');
        setTimeout(() => ir('s-hor'), 60);
      } finally {
        setGenerando(false);
      }
    });

  const generar = () => {
    if (!privacidad) {
      setResaltarAviso(true);
      setTimeout(() => setResaltarAviso(false), 1600);
      return toast('Para crear tu horario, primero acepta el aviso de privacidad (abajo).', 'warn');
    }
    const e = validarFormulario(form, hoy);
    setErrores(e);
    if (e.length) {
      setTimeout(() => document.getElementById('errores')?.scrollIntoView({ behavior: 'smooth', block: 'center' }), 30);
      return;
    }
    crear(false);
  };

  // --- Chat (POST /mensaje y POST /confirmacion) ---
  const enviar = (texto: string) =>
    unaVez(async () => {
      const historial: Turno[] = mensajes
        .slice(-MAX_HISTORIAL)
        .map((m) => ({ rol: m.rol === 'usuario' ? 'estudiante' : 'asistente', texto: m.texto.slice(0, 500) }));
      setMensajes((ms) => [...ms.map((m) => (m.activa ? { ...m, activa: false } : m)), { id: ++idMensaje, rol: 'usuario', texto }]);
      setEscribiendo(true);
      try {
        procesar(await api.mensaje(texto, historial), 'chat');
      } finally {
        setEscribiendo(false);
      }
    });

  const confirmar = (aceptar: boolean) =>
    unaVez(async () => {
      setMensajes((ms) => ms.map((m) => (m.activa ? { ...m, activa: false } : m)));
      borrarPendiente();
      setEscribiendo(true);
      try {
        const r = await api.confirmar(aceptar);
        procesar(r, 'chat');
        if (r.tipo === 'aplicada') toast('Cambio aplicado.', 'ok');
      } finally {
        setEscribiendo(false);
      }
    });

  // --- Calendario (la API aplica de una vez: el calendario ya pidió confirmación) ---
  const mover = (b: Bloque, dia: string, horaInicio: string | null) =>
    unaVez(async () =>
      procesar(await api.mover({ actividad: b.actividad, dia_origen: b.dia, dia_destino: dia, hora_inicio: horaInicio, hora_origen: hm(b.inicio) }), 'calendario'),
    );

  const intercambiar = (a: Bloque, b: Bloque) =>
    unaVez(async () => procesar(await api.intercambiar({ dia: a.dia, hora: hm(a.inicio) }, { dia: b.dia, hora: hm(b.inicio) }), 'calendario'));

  /** La API marca una sesión a la vez y solo si ya empezó: un bloque puede tener varias, se marcan en orden. */
  const noHecha = (b: Bloque) =>
    unaVez(async () => {
      const sesiones = (estado?.horario?.sesiones ?? []).filter(
        (s) => s.actividad === b.actividad && s.dia === b.dia && toMin(s.inicio) >= toMin(b.inicio) && toMin(s.fin) <= toMin(b.fin) && yaEmpezo(s, hoy, ahoraMin()),
      );
      if (!sesiones.length) return toast('Solo puedes marcar como no hecha una sesión que ya empezó.', 'warn');
      for (const s of sesiones) {
        const r = await api.noHecha(s);
        procesar(r, 'calendario');
        if (r.tipo !== 'aplicada') break;
      }
    });

  /** Botones ✓ y ↺: confirma (o desmarca) las sesiones empezadas del bloque, una a la vez. No cambia el horario. */
  const marcarHecha = (b: Bloque, hecha: boolean) =>
    unaVez(async () => {
      if (!estado) return;
      const sesiones = sesionesDe(estado, b).filter((s) => yaEmpezo(s, hoy, ahoraMin()) && esHecha(estado, s) !== hecha);
      if (!sesiones.length) return toast('Solo puedes marcar como hecha una sesión que ya empezó.', 'warn');
      for (const s of sesiones) {
        const r = await api.marcarHecha(s, hecha);
        setEstado(r.estado);
        if (r.tipo !== 'marcada') return toast(r.mensaje, 'err');
      }
      toast(hecha ? `¡Bien! ${b.actividad} queda como hecha.` : `${b.actividad} ya no está marcada como hecha.`, 'ok');
    });

  /** Botón Deshacer último cambio (el calendario ya pidió confirmación). Lo que esperaba confirmación en el chat se descarta. */
  const deshacer = () =>
    unaVez(async () => {
      const r = await api.deshacer();
      if (r.tipo === 'aplicada') {
        borrarPendiente();
        setMensajes((ms) => ms.map((m) => (m.activa ? { ...m, activa: false } : m)));
        setAvisos([]);
      }
      procesar(r, 'calendario');
    });

  /** Borra el plan en el servidor y deja la pantalla como la primera vez: formulario vacío y sin horario. */
  /** Botón ya quedó: guarda las estrellas (POST /retroalimentacion). Devuelve si se guardaron. */
  const calificar = async (estrellas: number) => {
    let ok = false;
    await unaVez(async () => {
      const r = await api.calificar(estrellas);
      setEstado(r.estado);
      ok = r.tipo === 'calificada';
      if (!ok) toast(r.mensaje, 'warn');
    });
    return ok;
  };

  const eliminar = () =>
    unaVez(async () => {
      const r = await api.eliminarPlan();
      reiniciarTodo();
      setEstado(r.estado);
      setForm(formularioVacio(hoy));
      setErrores([]);
      setVersionPlan((v) => v + 1);
      toast(r.mensaje, 'ok');
      ir('s-disp');
    });

  return (
    <>
      <div className={`progreso ${trabajando ? 'on' : ''}`} aria-hidden="true" />
      <header>
        <div className="contenedor nav">
          <div className="nav-izq">
            <InterruptorTema />
            <div className="logo">
              <img src={logo} alt="Logo de StudyFlow AI" />
              StudyFlow <span>AI</span>
            </div>
          </div>
          <div className="pasos">
            <div className="activo" onClick={() => ir('s-disp')}>1. Disponibilidad</div>
            <div className="activo" onClick={() => ir('s-act')}>2. Actividades</div>
            <div className={hayPlan ? 'activo' : ''} id="paso3" onClick={() => hayPlan && ir('s-hor')}>3. Horario</div>
          </div>
        </div>
      </header>

      <div className="hero">
        <div className="contenedor">
          <h1>Organiza tu semana de estudio <em>en minutos</em></h1>
          <p>Cuéntanos cuándo puedes estudiar y qué tienes pendiente. StudyFlow prioriza tus actividades y arma un horario que respeta tus fechas límite.</p>
        </div>
      </div>

      <main className="contenedor">
        <PasoDisponibilidad
          form={form}
          setForm={setForm}
          hoy={hoy}
          toast={toast}
          onEjemplo={() => {
            setForm(formularioEjemplo(hoy));
            setErrores([]);
          }}
          onEjemploMargen={() => {
            setForm(formularioEjemploMargen(hoy));
            setErrores([]);
          }}
          onEjemploUrgente={() => {
            setForm(formularioEjemploUrgente(hoy));
            setErrores([]);
          }}
        />
        <PasoActividades form={form} setForm={setForm} hoy={hoy} errores={errores} hayPlan={hayPlan} generando={generando} onGenerar={generar} />
        {estado?.plan && (
          <PasoHorario
            key={versionPlan}
            estado={estado}
            hoy={hoy}
            avisos={avisos}
            onQuitarAviso={(i) => setAvisos((a) => a.filter((_, j) => j !== i))}
            onAbrirChat={() => setChatAbierto(true)}
            confirmar={setModal}
            toast={toast}
            onMover={mover}
            onIntercambiar={intercambiar}
            onNoHecha={noHecha}
            onMarcarHecha={marcarHecha}
            onDeshacer={deshacer}
            onEliminar={eliminar}
            onCalificar={calificar}
          />
        )}
      </main>

      <Chat
        abierto={chatAbierto && hayAsistente}
        mensajes={mensajes}
        escribiendo={escribiendo}
        decision={estado?.decision ?? null}
        onCerrar={() => setChatAbierto(false)}
        onEnviar={enviar}
        onConfirmar={confirmar}
        onOpcion={(o) => enviar(TEXTO_OPCION[o])}
      />
      <BotonAsistente
        visible={hayAsistente}
        pendiente={pendiente}
        mostrarBurbuja={burbuja && !chatAbierto}
        onAbrir={() => {
          setChatAbierto(true);
          setBurbuja(false);
        }}
        onCerrarBurbuja={() => setBurbuja(false)}
      />

      <Toasts toasts={toasts} />
      <Modal datos={modal} cerrar={() => setModal(null)} />

      <footer>
        StudyFlow AI · PTIA 2026-2 ·{' '}
        <button
          className="link-privacidad"
          onClick={() => setModal({ titulo: 'Aviso de privacidad', contenido: <TextoPrivacidad />, ok: 'Cerrar', soloOk: true, onOk: () => {} })}
        >
          Aviso de privacidad
        </button>
      </footer>
      {!privacidad && <AvisoPrivacidad onAceptar={() => setPrivacidad(true)} resaltar={resaltarAviso} />}
    </>
  );
}
