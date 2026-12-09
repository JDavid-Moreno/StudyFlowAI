import { useEffect, useMemo, useRef, useState } from 'react';
import type { DragEvent, MouseEvent as ReactMouseEvent } from 'react';
import type { Bloque, Estado } from '../api/tipos';
import { DIAS, ahoraMin, diaCorto, etiqueta, etiquetaL, fecha, fmtH, hm, rotuloRango, sumaDias, toMin, toStr } from '../utils/fechas';

import {
  COLORES, type Contexto, bloqueHecho, claveBloque, duracion, indiceColor, opcionesDia, opcionesHora, razonDia, razonIntercambio, semanasPlan, yaEmpezo,
} from '../utils/horario';
import type { DatosModal } from './Avisos';
import { Avance } from './Avance';
import { EnlaceDispositivo } from './OtroDispositivo';
import { idGuardado, modoSimulado } from '../api';
import { enlaceDe } from '../utils/enlace';
import { Calificacion } from './Calificacion';
import { HorarioImprimible } from './HorarioImprimible';
import { descargarIcs } from '../utils/ics';

interface Props {
  estado: Estado;
  hoy: string;
  avisos: string[];
  onQuitarAviso: (i: number) => void;
  onAbrirChat: () => void;
  confirmar: (d: DatosModal) => void;
  toast: (t: string, tipo?: '' | 'ok' | 'warn' | 'err') => void;
  onMover: (b: Bloque, dia: string, horaInicio: string | null) => void;
  onIntercambiar: (a: Bloque, b: Bloque) => void;
  onNoHecha: (b: Bloque) => void;
  onMarcarHecha: (b: Bloque, hecha: boolean) => void;
  onDeshacer: () => void;
  onEliminar: () => void;
  onCalificar: (estrellas: number) => Promise<boolean>;
}

/** Alto de una hora en el calendario (en px). */
const PX_HORA = 72;

type Zona = { dia: string; ok: boolean; titulo: string; sesion?: string } | null;

export function PasoHorario(p: Props) {
  const { estado, hoy } = p;
  const plan = estado.plan!;
  const lunes = useMemo(() => semanasPlan(estado), [estado]);
  const [sem, setSem] = useState(() => Math.max(0, lunes.findIndex((l) => hoy >= l && hoy <= sumaDias(l, 6))));
  const [pop, setPop] = useState<{ b: Bloque; x: number; y: number } | null>(null);
  const [swap, setSwap] = useState<Bloque | null>(null);
  const [arrastrando, setArrastrando] = useState<Bloque | null>(null);
  const [zona, setZona] = useState<Zona>(null);
  /** Píxeles entre el borde superior de la sesión y el punto donde el estudiante la agarró. */
  const agarre = useRef(0);

  const ctx: Contexto = { plan, bloques: estado.bloques, hoy, ahora: ahoraMin() };
  const semana = Math.min(sem, lunes.length - 1);
  const dias = Array.from({ length: 7 }, (_, i) => sumaDias(lunes[semana], i));
  const todos = [...plan.disponibilidad.map((d) => d.dia), ...plan.actividades.map((a) => a.fecha_limite)].sort();
  const [primero, ultimo] = [todos[0], todos[todos.length - 1]];

  useEffect(() => {
    const esc = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return;
      setPop(null);
      setSwap(null);
    };
    window.addEventListener('keydown', esc);
    return () => window.removeEventListener('keydown', esc);
  }, []);

  // --- Indicadores de la semana visible ---
  const bsSemana = estado.bloques.filter((b) => dias.includes(b.dia));
  const total = bsSemana.reduce((s, b) => s + duracion(b), 0);
  const porDia: Record<string, number> = {};
  bsSemana.forEach((b) => (porDia[b.dia] = (porDia[b.dia] ?? 0) + duracion(b)));
  const top = Object.entries(porDia).sort((a, b) => b[1] - a[1])[0];
  const faltantes = (estado.horario?.actividades ?? []).filter((a) => a.horas_faltantes > 0);

  // Rango de horas de la semana visible: de una hora antes de la primera sesión a una hora después de la última.
  const minutos = bsSemana.flatMap((b) => [toMin(b.inicio), toMin(b.fin)]);
  let h0 = minutos.length ? Math.max(0, Math.floor(Math.min(...minutos) / 60) - 1) : 8;
  let h1 = minutos.length ? Math.min(24, Math.ceil(Math.max(...minutos) / 60) + 1) : 18;
  if (h1 - h0 < 6) { h1 = Math.min(24, h0 + 6); h0 = h1 - 6; }
  const nHoras = h1 - h0;
  const alto = nHoras * PX_HORA;
  const y = (min: number) => ((min - h0 * 60) / 60) * PX_HORA;

  // --- Acciones con confirmación (la API aplica de una vez) ---
  const pedirMover = (b: Bloque, dia: string, ini: number | null) =>
    p.confirmar({
      titulo: '¿Mover esta sesión?',
      contenido: (
        <>
          <div className="cambio">
            <div><b>{b.actividad}</b></div>
            <div>De: {etiquetaL(b.dia)} · {b.inicio} - {b.fin}</div>
            <div>A: {etiquetaL(dia)}{ini != null ? ` · ${toStr(ini)} - ${toStr(ini + duracion(b))}` : ' (el primer hueco libre)'}</div>
          </div>
          <p style={{ marginTop: 10 }}>
            Quedará fijada: el sistema no la moverá al replanificar.{ini != null && ' El resto de tu horario no cambia.'}
          </p>
        </>
      ),
      ok: 'Mover',
      onOk: () => p.onMover(b, dia, ini != null ? toStr(ini) : null),
    });

  const pedirIntercambio = (a: Bloque, b: Bloque) => {
    const r = razonIntercambio(ctx, a, b);
    if (r) return p.toast(r, 'err');
    p.confirmar({
      titulo: '¿Intercambiar estas sesiones?',
      contenido: (
        <>
          <div className="cambio">
            <div><b>{a.actividad}</b>: {etiqueta(a.dia)} {a.inicio} pasa a {etiqueta(b.dia)} {b.inicio}</div>
            <div><b>{b.actividad}</b>: {etiqueta(b.dia)} {b.inicio} pasa a {etiqueta(a.dia)} {a.inicio}</div>
          </div>
          <p style={{ marginTop: 10 }}>Las dos quedarán fijadas.</p>
        </>
      ),
      ok: 'Intercambiar',
      onOk: () => p.onIntercambiar(a, b),
    });
  };

  const pedirNoHecha = (b: Bloque) =>
    p.confirmar({
      titulo: '¿No hiciste esta sesión?',
      contenido: <p>{b.actividad} · {etiquetaL(b.dia)} de {b.inicio} a {b.fin}. Intentaré reponer esas horas en otro hueco antes de la entrega.</p>,
      ok: 'Sí, reponerla',
      onOk: () => p.onNoHecha(b),
    });

  const pedirDeshacer = () =>
    p.confirmar({
      titulo: '¿Deshacer el último cambio?',
      contenido: (
        <>
          <div className="cambio">{estado.deshacer}</div>
          <p style={{ marginTop: 10 }}>Tu horario vuelve exactamente a como estaba antes de ese cambio. Solo se puede deshacer el último.</p>
        </>
      ),
      ok: 'Deshacer',
      cancelar: 'Volver',
      onOk: p.onDeshacer,
    });

  const pedirEliminar = () =>
    p.confirmar({
      titulo: '¿Eliminar tu horario?',
      contenido: <p>Se borran tu horario, tus actividades y los cambios que tengas pendientes. No se puede deshacer. Después podrás crear uno nuevo desde el formulario.</p>,
      ok: 'Sí, eliminar',
      cancelar: 'Volver',
      onOk: p.onEliminar,
    });

  /** Abre la ventana de imprimir con todas las semanas; ahí se elige "Guardar como PDF". El título de la página da el nombre del archivo. */
  const descargar = () => {
    const titulo = document.title;
    document.title = `Horario StudyFlow ${hoy}`;
    window.addEventListener('afterprint', () => (document.title = titulo), { once: true });
    p.toast('En la ventana que se abre, elige "Guardar como PDF" como destino.', 'ok');
    setTimeout(() => window.print(), 50);
  };

  /** Descarga el .ics y explica cómo agregarlo al calendario del celular o del computador. */
  const calendario = () => {
    descargarIcs(estado, hoy);
    p.confirmar({
      titulo: 'Agrega tu horario a tu calendario',
      contenido: (
        <div className="instrucciones-ics">
          <p>Se descargó el archivo <b>Horario StudyFlow {hoy}.ics</b> con tus sesiones desde hoy y tus entregas, con un aviso 15 minutos antes de cada sesión. No necesitas cuenta en StudyFlow.</p>
          <ul>
            <li><b>iPhone o Mac:</b> abre el archivo y toca <i>Agregar todo</i>.</li>
            <li><b>Google Calendar:</b> en la web, <i>Configuración</i> &gt; <i>Importar y exportar</i> &gt; <i>Importar</i>. En Android no se puede desde la app.</li>
            <li><b>Outlook:</b> abre el archivo, o <i>Agregar calendario</i> &gt; <i>Cargar desde archivo</i>.</li>
          </ul>
          <p>Es una copia de tu horario de hoy: si lo cambias aquí, tu calendario no se entera. Te recomendamos importarlo en un calendario aparte (por ejemplo, "StudyFlow") para borrarlo y volver a importarlo cuando cambie.</p>
        </div>
      ),
      ok: 'Entendido',
      soloOk: true,
    });
  };

  /** Muestra el enlace con el identificador para abrir el mismo horario en otro dispositivo. */
  const otroDispositivo = () => {
    const id = idGuardado();
    if (!id) return p.toast('Todavía no hay un horario para compartir.', 'warn');
    p.confirmar({ titulo: 'Sigue tu horario en otro dispositivo', contenido: <EnlaceDispositivo enlace={enlaceDe(id)} />, ok: 'Listo', soloOk: true });
  };

  const moverADia = (b: Bloque, dia: string) => {
    if (dia === b.dia) return p.toast('Ya está en ese día. Suéltala en la columna del día, a la hora que quieras.', 'warn');
    const r = razonDia(ctx, b, dia);
    if (r) return p.toast(r, 'err');
    pedirMover(b, dia, null);
  };

  /** Hora de inicio (múltiplo de 30 min) donde queda la sesión al soltarla en la columna de un día: la más cercana a donde se suelta entre las que caben. */
  const horaSuelta = (e: DragEvent<HTMLDivElement>, b: Bloque, dia: string): number | null => {
    const col = e.currentTarget;
    if (!col.classList.contains('col-dia')) return null;
    const bruto = h0 * 60 + ((e.clientY - col.getBoundingClientRect().top - agarre.current) / PX_HORA) * 60;
    const pedida = Math.round(bruto / 30) * 30;
    const posibles = opcionesHora(ctx, b, dia);
    return posibles.length ? posibles.reduce((m, t) => (Math.abs(t - pedida) < Math.abs(m - pedida) ? t : m)) : null;
  };

  // --- Arrastrar y soltar ---
  const alPasar = (e: DragEvent<HTMLDivElement>, dia: string) => {
    if (!arrastrando) return;
    e.preventDefault();
    const el = (e.target as HTMLElement).closest<HTMLElement>('.sesion');
    const clave = el?.dataset.clave;
    if (clave && clave !== claveBloque(arrastrando)) {
      const b = estado.bloques.find((x) => claveBloque(x) === clave)!;
      const r = razonIntercambio(ctx, arrastrando, b);
      setZona({ dia, sesion: clave, ok: !r, titulo: r ?? 'Soltar para intercambiarlas' });
    } else {
      const enColumna = e.currentTarget.classList.contains('col-dia');
      const h = horaSuelta(e, arrastrando, dia);
      const r = enColumna
        ? h == null ? razonDia(ctx, arrastrando, dia) ?? 'Aquí no cabe.' : null
        : dia === arrastrando.dia ? 'Ya está en ese día.' : razonDia(ctx, arrastrando, dia);
      setZona({ dia, ok: !r, titulo: r ?? (h != null ? `Soltar para moverla a las ${toStr(h)}` : 'Soltar para moverla al primer hueco libre') });
    }
  };
  const alSoltar = (e: DragEvent<HTMLDivElement>, dia: string) => {
    e.preventDefault();
    const a = arrastrando;
    setArrastrando(null);
    setZona(null);
    if (!a) return;
    const clave = (e.target as HTMLElement).closest<HTMLElement>('.sesion')?.dataset.clave;
    const b = clave && clave !== claveBloque(a) ? estado.bloques.find((x) => claveBloque(x) === clave) : undefined;
    if (b) return pedirIntercambio(a, b);
    const h = horaSuelta(e, a, dia);
    if (h != null) return pedirMover(a, dia, h);
    if (e.currentTarget.classList.contains('col-dia')) return p.toast(razonDia(ctx, a, dia) ?? 'Aquí no cabe.', 'err');
    moverADia(a, dia);
  };

  const claseZona = (d: string) => (zona && zona.dia === d && !zona.sesion ? (zona.ok ? 'dz-ok' : 'dz-mal') : '');
  const eventosDia = (d: string) => ({
    onDragOver: (e: DragEvent<HTMLDivElement>) => alPasar(e, d),
    onDragLeave: (e: DragEvent<HTMLDivElement>) => { if (!e.currentTarget.contains(e.relatedTarget as Node)) setZona(null); },
    onDrop: (e: DragEvent<HTMLDivElement>) => alSoltar(e, d),
  });

  const clicSesion = (e: ReactMouseEvent<HTMLDivElement>, b: Bloque) => {
    const op = (e.target as HTMLElement).dataset.op;
    if (op === 'no') return pedirNoHecha(b);
    if (op === 'hecha' || op === 'deshacer') return p.onMarcarHecha(b, op === 'hecha');
    if (swap) {
      const a = swap;
      setSwap(null);
      if (claveBloque(a) !== claveBloque(b)) pedirIntercambio(a, b);
      return;
    }
    const r = e.currentTarget.getBoundingClientRect();
    let x = r.right + 8;
    if (x + 290 > window.innerWidth - 10) x = Math.max(10, r.left - 298);
    setPop({ b, x: Math.max(10, x), y: Math.max(10, Math.min(r.top, window.innerHeight - 330)) });
  };

  const iniSem = dias.find((d) => d >= primero) ?? dias[0];
  const finSem = [...dias].reverse().find((d) => d <= ultimo) ?? dias[6];
  const rotuloSemana = `Semana ${semana + 1} · ${rotuloRango(iniSem, finSem)}`;
  const subtitulo = lunes.length > 1
    ? `Semana ${semana + 1} de ${lunes.length}. Con las flechas del calendario ves las demás.`
    : rotuloSemana;

  return (
    <section className="bloque" id="s-hor">
      <div className="titulo-bloque">
        <div className="num">3</div>
        <div>
          <h2>Tu horario</h2>
          <p id="sub-horario">{subtitulo}</p>
        </div>
      </div>

      <div id="avisos">
        {estado.decision && (
          <div className="aviso aviso-alerta">
            <div className="ico">⚠️</div>
            <div className="cuerpo">
              <h4>Tu plan no cabe antes del {etiquetaL(estado.decision.fecha_critica)}</h4>
              <p>Faltan {fmtH(estado.decision.faltan_horas * 60)}. El horario de abajo sigue siendo el vigente hasta que elijas cómo resolverlo.</p>
            </div>
            <button className="btn btn-coral btn-chico" onClick={p.onAbrirChat}>Resolver con el asistente</button>
          </div>
        )}
        {p.avisos.map((a, i) => (
          <div className="aviso aviso-ok" key={`${i}-${a}`}>
            <div className="ico">ℹ️</div>
            <div className="cuerpo"><p style={{ color: 'var(--texto)' }}>{a}</p></div>
            <button className="btn btn-suave btn-chico" onClick={() => p.onQuitarAviso(i)}>Entendido</button>
          </div>
        ))}
      </div>

      <div className="resultado">
        <div className="resumen" id="kpis">
          <div className="kpi azul"><small>Horas planificadas</small><b>{fmtH(total)}</b></div>
          <div className="kpi"><small>Sesiones</small><b>{bsSemana.length}</b></div>
          <div className="kpi"><small>Día más cargado</small><b>{top ? `${diaCorto(top[0])} · ${fmtH(top[1])}` : '-'}</b></div>
          <div className="kpi"><small>No asignadas</small><b style={{ color: faltantes.length ? 'var(--coral)' : 'var(--texto)' }}>{faltantes.length}</b></div>
        </div>

        <div className="tarjeta">
          <div className="semana-cab">
            <div className="nav-sem">
              <button onClick={() => { setSem(Math.max(0, semana - 1)); setPop(null); }} disabled={semana === 0} aria-label="Semana anterior">‹ Anterior</button>
              <h3 id="cal-titulo">{rotuloSemana}</h3>
              <button onClick={() => { setSem(Math.min(lunes.length - 1, semana + 1)); setPop(null); }} disabled={semana === lunes.length - 1} aria-label="Semana siguiente">Siguiente ›</button>
            </div>
            <div className="leyenda" id="leyenda">
              {plan.actividades.map((a, i) => (
                <span key={a.nombre}>
                  <i className="punto" style={{ background: COLORES[i % 5], border: '1px solid rgba(30,34,64,.2)' }} />
                  {a.nombre}
                </span>
              ))}
            </div>
          </div>
          <div className="consejo" id="consejo">
            {swap
              ? 'Elige la sesión con la que quieres intercambiar. Esc para cancelar.'
              : 'Arrastra una sesión a otro día u hora y queda donde la sueltes, o encima de otra para intercambiarlas. Con un clic eliges la hora. Las sesiones con borde punteado están fijadas (las moviste tú).'}
          </div>
          {estado.deshacer && (
            <div className="deshacer-barra">
              <button className="btn btn-principal btn-deshacer" onClick={pedirDeshacer} title={`Deshacer último cambio: ${estado.deshacer}`} aria-label="Deshacer último cambio">
                <svg viewBox="0 0 24 24" width="22" height="22" aria-hidden="true">
                  <path d="M12 6 A7 7 0 1 1 5.94 9.5" fill="none" stroke="currentColor" strokeWidth="2.6" strokeLinecap="round" />
                  <polygon points="7.2,6 12.6,2.4 12.6,9.6" fill="currentColor" />
                </svg>
              </button>
            </div>
          )}

          <div className="cal-scroll">
            <div className="cal-ancho" id="cal">
              <div className="cal-fila cal-cabs">
                <div />
                {dias.map((d) => {
                  const entregas = plan.actividades.filter((a) => a.fecha_limite === d);
                  const enPlan = d >= primero && d <= ultimo;
                  const sinTiempo = enPlan && !plan.disponibilidad.some((x) => x.dia === d) && !estado.bloques.some((b) => b.dia === d);
                  return (
                    <div
                      key={d}
                      className={`cab-dia ${d === hoy ? 'hoy' : ''} ${enPlan ? '' : 'fuera'} ${claseZona(d)}`}
                      {...eventosDia(d)}
                    >
                      <div className="cab">{DIAS[fecha(d).getDay()].toUpperCase()}<b>{fecha(d).getDate()}</b></div>
                      {sinTiempo && <div className="sin-tiempo">Sin tiempo libre</div>}
                      {entregas.map((a) => <div className="entrega" key={a.nombre}>📌 Entrega {a.nombre}</div>)}
                    </div>
                  );
                })}
              </div>

              <div className="cal-fila cal-cuerpo">
                <div className="horas" style={{ height: alto }} aria-hidden="true">
                  {Array.from({ length: nHoras + 1 }, (_, i) => (
                    <span key={i} style={{ top: i * PX_HORA }}>{toStr((h0 + i) * 60)}</span>
                  ))}
                </div>
                {dias.map((d) => {
                  const bs = estado.bloques.filter((b) => b.dia === d).sort((a, b) => toMin(a.inicio) - toMin(b.inicio));
                  const enPlan = d >= primero && d <= ultimo;
                  const franjas = plan.disponibilidad.find((x) => x.dia === d)?.franjas ?? [];
                  return (
                    <div
                      key={d}
                      className={`col-dia ${d === hoy ? 'hoy' : ''} ${enPlan ? '' : 'fuera'} ${claseZona(d)}`}
                      data-dia={d}
                      style={{ height: alto }}
                      title={zona && zona.dia === d ? zona.titulo : undefined}
                      {...eventosDia(d)}
                    >
                      {franjas.map((f, i) => {
                        const a = Math.max(toMin(f.inicio), h0 * 60), c = Math.min(toMin(f.fin), h1 * 60);
                        return c > a ? <div className="disp" key={i} style={{ top: y(a), height: y(c) - y(a) }} /> : null;
                      })}
                      <div className="lineas" />
                      {bs.map((b) => {
                        const k = claveBloque(b);
                        const zs = zona?.sesion === k ? (zona.ok ? 'sw-ok' : 'sw-mal') : '';
                        const dur = duracion(b);
                        const empezo = yaEmpezo(b, hoy, ctx.ahora);
                        const hecho = empezo && bloqueHecho(estado, b, hoy, ctx.ahora);
                        return (
                          <div
                            key={k}
                            data-clave={k}
                            className={`sesion s-${indiceColor(plan, b.actividad)} ${dur < 60 ? 'corta' : ''} ${dur < 90 ? 'sm' : ''} ${b.fijado ? 'fijada' : ''} ${hecho ? 'hecha' : ''} ${swap && claveBloque(swap) === k ? 'swapsel' : ''} ${arrastrando && claveBloque(arrastrando) === k ? 'arrastrando' : ''} ${zs}`}
                            style={{ top: y(toMin(b.inicio)) + 1, height: (dur / 60) * PX_HORA - 2 }}
                            draggable
                            tabIndex={0}
                            role="button"
                            title={`${b.actividad} · ${hm(b.inicio)}–${hm(b.fin)}`}
                            aria-label={`${b.actividad} ${hm(b.inicio)} a ${hm(b.fin)}${hecho ? ', hecha' : ''}`}
                            onDragStart={(e) => { setPop(null); setArrastrando(b); agarre.current = e.clientY - e.currentTarget.getBoundingClientRect().top; e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData('text/plain', k); }}
                            onDragEnd={() => { setArrastrando(null); setZona(null); }}
                            onClick={(e) => clicSesion(e, b)}
                            onKeyDown={(e) => { if (e.key === 'Enter') clicSesion(e as unknown as ReactMouseEvent<HTMLDivElement>, b); }}
                          >
                            <b>{b.actividad}</b>
                            <span>{hm(b.inicio)}–{hm(b.fin)}</span>
                            <div className="marcar">
                              <i data-op="mas" title="Más opciones: mover a otra hora, intercambiar">⋯</i>
                              {hecho ? (
                                <i data-op="deshacer" title="La marcaste como hecha. Clic para desmarcarla">↺</i>
                              ) : (
                                empezo && (
                                  <>
                                    <i data-op="hecha" title="La hice">✓ Sí</i>
                                    <i data-op="no" title="No la hice">✕ No</i>
                                  </>
                                )
                              )}
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  );
                })}
              </div>
            </div>
          </div>

          <div className="no-asignadas">
            <h4>Sin asignar</h4>
            <div id="sin-asignar">
              {faltantes.length ? (
                faltantes.map((a) => <span className="chip" key={a.nombre}>{a.nombre}: faltan {fmtH(a.horas_faltantes * 60)}</span>)
              ) : (
                <p>Todo está asignado.</p>
              )}
            </div>
          </div>

          <div className="acciones">
            <button className="btn btn-sec" onClick={calendario}>Agregar a mi calendario</button>
            <button className="btn btn-sec" onClick={descargar}>Descargar PDF</button>
            {!modoSimulado && <button className="btn btn-sec" onClick={otroDispositivo}>Seguir en otro dispositivo</button>}
            <button className="btn btn-principal" onClick={pedirEliminar}>Eliminar horario</button>
          </div>
        </div>

        <Avance estado={estado} hoy={hoy} ahora={ctx.ahora} />

        <Calificacion calificacion={p.estado.calificacion ?? null} onCalificar={p.onCalificar} onModificar={p.onAbrirChat} />
      </div>
      <HorarioImprimible estado={estado} />

      {pop && (
        <MenuSesion
          ctx={ctx}
          b={pop.b}
          x={pop.x}
          y={pop.y}
          cerrar={() => setPop(null)}
          onMover={(dia, ini) => { setPop(null); pedirMover(pop.b, dia, ini); }}
          onIntercambiar={() => { setSwap(pop.b); setPop(null); p.toast('Ahora elige la otra sesión.'); }}
          onNoHecha={() => { setPop(null); pedirNoHecha(pop.b); }}
          hecho={bloqueHecho(estado, pop.b, hoy, ctx.ahora)}
          onMarcarHecha={(h) => { setPop(null); p.onMarcarHecha(pop.b, h); }}
        />
      )}
    </section>
  );
}

interface PropsMenu {
  ctx: Contexto;
  b: Bloque;
  x: number;
  y: number;
  cerrar: () => void;
  onMover: (dia: string, ini: number) => void;
  onIntercambiar: () => void;
  onNoHecha: () => void;
  hecho: boolean;
  onMarcarHecha: (hecha: boolean) => void;
}

function MenuSesion({ ctx, b, x, y, cerrar, onMover, onIntercambiar, onNoHecha, hecho, onMarcarHecha }: PropsMenu) {
  const [moviendo, setMoviendo] = useState(false);
  const dias = useMemo(() => opcionesDia(ctx, b), [ctx, b]);
  const [dia, setDia] = useState(dias[0] ?? '');
  const horas = useMemo(() => (dia ? opcionesHora(ctx, b, dia) : []), [ctx, b, dia]);
  const [hora, setHora] = useState<number | null>(null);
  const h = hora != null && horas.includes(hora) ? hora : horas[0];

  return (
    <>
      <div className="pop-velo" onClick={cerrar} />
      <div className="pop" id="pop" style={{ left: x, top: y }} role="dialog" aria-label={`Opciones de ${b.actividad}`}>
        <h4>
          <i className="punto" style={{ background: COLORES[indiceColor(ctx.plan, b.actividad)], border: '1px solid rgba(30,34,64,.25)' }} />
          {b.actividad}
        </h4>
        <p>{etiquetaL(b.dia)} · {hm(b.inicio)} - {hm(b.fin)} ({fmtH(duracion(b))})</p>
        {b.fijado && <div className="fijnota">📌 Fijada: la moviste tú, así que el sistema no la cambia al replanificar.</div>}
        <div className="acc">
          <button onClick={() => setMoviendo(true)}>Mover a otro día u hora</button>
          {moviendo &&
            (dias.length ? (
              <div className="mv">
                <select aria-label="Día" value={dia} onChange={(e) => { setDia(e.target.value); setHora(null); }}>
                  {dias.map((d) => <option key={d} value={d}>{etiqueta(d)}</option>)}
                </select>
                <select aria-label="Hora" value={h} onChange={(e) => setHora(+e.target.value)}>
                  {horas.map((t) => <option key={t} value={t}>{toStr(t)}</option>)}
                </select>
                <button className="btn btn-principal btn-chico" onClick={() => onMover(dia, h)}>Mover</button>
              </div>
            ) : (
              <p style={{ padding: '4px 2px' }}>No hay ningún hueco libre antes de la entrega.</p>
            ))}
          <button onClick={onIntercambiar}>Intercambiar con otra sesión</button>
          {hecho ? (
            <button onClick={() => onMarcarHecha(false)}>Desmarcar como hecha</button>
          ) : (
            yaEmpezo(b, ctx.hoy, ctx.ahora) && (
              <>
                <button onClick={() => onMarcarHecha(true)}>✓ La hice</button>
                <button onClick={onNoHecha}>No la hice</button>
              </>
            )
          )}
        </div>
      </div>
    </>
  );
}
