import { createPortal } from 'react-dom';
import type { Estado } from '../api/tipos';
import logo from '../assets/logo.png';
import { DIAS, etiquetaL, fecha, fmtH, hm, rotuloRango, sumaDias, toMin, toStr } from '../utils/fechas';
import { COLORES, indiceColor, semanasPlan } from '../utils/horario';

/** Alto de una hora en el calendario impreso (en px): hasta 60, menos si la semana tiene muchas horas, para que quepa en una hoja. */
const PX_MAX = 60;
const ALTO_MAX = 780;
/** Alto del corte que reemplaza a 2 h o más seguidas sin ninguna sesión en la semana. */
const CORTE_PX = 26;

/** Tramos de horas [desde, hasta) con alguna sesión en la semana; los huecos de 1 h se conservan y los de 2 h o más se cortan. */
function tramosHoras(sesiones: { inicio: string; fin: string }[]): [number, number][] {
  const ocupadas = new Set<number>();
  sesiones.forEach((s) => {
    for (let h = Math.floor(toMin(s.inicio) / 60); h < Math.ceil(toMin(s.fin) / 60); h++) ocupadas.add(h);
  });
  const horas = [...ocupadas].sort((a, b) => a - b);
  const tramos: [number, number][] = [];
  horas.forEach((h) => {
    const ult = tramos[tramos.length - 1];
    if (ult && h - ult[1] <= 1) ult[1] = h + 1;
    else tramos.push([h, h + 1]);
  });
  return tramos;
}
const NIVEL: Record<string, string> = { alta: 'Alta', media: 'Media', baja: 'Baja' };

/**
 * El horario completo con el diseño de la página (botón "Descargar PDF"): portada con las actividades y una hoja por semana.
 * Va fuera de #root con un portal: en pantalla no se ve y al imprimir es lo único que se ve (styles.css, @media print).
 */
export function HorarioImprimible({ estado }: { estado: Estado }) {
  const plan = estado.plan!;
  const lunes = semanasPlan(estado).filter((l) => estado.bloques.some((b) => b.dia >= l && b.dia <= sumaDias(l, 6)));   // sin semanas vacías
  const todos = [...plan.disponibilidad.map((d) => d.dia), ...plan.actividades.map((a) => a.fecha_limite)].sort();
  const [primero, ultimo] = [todos[0], todos[todos.length - 1]];
  const resumen = new Map((estado.horario?.actividades ?? []).map((a) => [a.nombre, a]));
  const faltantes = (estado.horario?.actividades ?? []).filter((a) => a.horas_faltantes > 0);
  const total = estado.bloques.reduce((s, b) => s + toMin(b.fin) - toMin(b.inicio), 0);

  return createPortal(
    <div className="imprimible" aria-hidden="true">
      <div className="imp-pagina">
      <div className="imp-barra">
        <div className="logo">
          <img src={logo} alt="" />
          StudyFlow <span>AI</span>
        </div>
      </div>

      <div className="imp-hero">
        <h1>Tu horario de <em>estudio</em></h1>
        <p>Del {etiquetaL(primero)} al {etiquetaL(ultimo)}</p>
      </div>

      <div className="resumen">
        <div className="kpi azul"><small>Horas planificadas</small><b>{fmtH(total)}</b></div>
        <div className="kpi"><small>Sesiones</small><b>{estado.bloques.length}</b></div>
        <div className="kpi"><small>Actividades</small><b>{plan.actividades.length}</b></div>
        <div className="kpi"><small>Semanas</small><b>{lunes.length}</b></div>
      </div>

      <div className="titulo-bloque">
        <div className="num">1</div>
        <div><h2>Tus actividades</h2><p>Cada color es el de sus sesiones en el calendario.</p></div>
      </div>
      <div className="imp-actividades">
        {plan.actividades.map((a) => {
          const r = resumen.get(a.nombre);
          const color = COLORES[indiceColor(plan, a.nombre)];
          return (
            <div className="actividad imp-actividad" key={a.nombre} style={{ borderLeftColor: color }}>
              <h3><i className="punto" style={{ background: color }} />{a.nombre}</h3>
              <dl>
                <div><dt>Entrega</dt><dd>{etiquetaL(a.fecha_limite)}</dd></div>
                <div><dt>Prioridad</dt><dd>{NIVEL[a.prioridad]}</dd></div>
                <div><dt>Dificultad</dt><dd>{NIVEL[a.dificultad]}</dd></div>
                <div><dt>Horas</dt><dd>{r ? `${fmtH(r.horas_asignadas * 60)} de ${fmtH(a.horas_estimadas * 60)}` : fmtH(a.horas_estimadas * 60)}</dd></div>
              </dl>
            </div>
          );
        })}
      </div>
      {faltantes.length > 0 && (
        <div className="no-asignadas">
          <h4>Sin asignar</h4>
          {faltantes.map((a) => <span className="chip" key={a.nombre}>{a.nombre}: faltan {fmtH(a.horas_faltantes * 60)}</span>)}
        </div>
      )}
      </div>

      {lunes.map((l, i) => <SemanaImpresa key={l} estado={estado} lunes={l} n={i + 1} total={lunes.length} primero={primero} ultimo={ultimo} />)}
    </div>,
    document.body,
  );
}

function SemanaImpresa({ estado, lunes, n, total, primero, ultimo }: { estado: Estado; lunes: string; n: number; total: number; primero: string; ultimo: string }) {
  const plan = estado.plan!;
  const dias = Array.from({ length: 7 }, (_, k) => sumaDias(lunes, k));
  const bs = estado.bloques.filter((b) => dias.includes(b.dia));
  const tramos = tramosHoras(bs);
  const totalHoras = tramos.reduce((s, [a, z]) => s + z - a, 0);
  const PX_HORA = Math.min(PX_MAX, Math.floor((ALTO_MAX - CORTE_PX * (tramos.length - 1)) / Math.max(totalHoras, 1)));
  /** Posición vertical de un minuto del día, saltando los cortes. */
  const y = (m: number) => {
    let off = 0;
    for (const [a, z] of tramos) {
      if (m <= z * 60) return off + (Math.max(m, a * 60) - a * 60) / 60 * PX_HORA;
      off += (z - a) * PX_HORA + CORTE_PX;
    }
    return off - CORTE_PX;
  };
  const alto = y(tramos[tramos.length - 1][1] * 60);
  const marcas = tramos.flatMap(([a, z]) => Array.from({ length: z - a + 1 }, (_, k) => a + k));
  const cortes = tramos.slice(1).map(([a], k) => [tramos[k][1], a] as const);
  const horas = bs.reduce((s, b) => s + toMin(b.fin) - toMin(b.inicio), 0);
  const ini = dias.find((d) => d >= primero) ?? dias[0];
  const fin = [...dias].reverse().find((d) => d <= ultimo) ?? dias[6];

  return (
    <div className="imp-pagina imp-pagina-semana">
    <div className="tarjeta imp-semana">
      <div className="semana-cab">
        <h3>Semana {n} de {total} · {rotuloRango(ini, fin)}</h3>
        <small>{fmtH(horas)} de estudio · {bs.length} {bs.length === 1 ? 'sesión' : 'sesiones'}</small>
      </div>
      <div className="leyenda">
        {plan.actividades.map((a) => (
          <span key={a.nombre}><i className="punto" style={{ background: COLORES[indiceColor(plan, a.nombre)], border: '1px solid rgba(30,34,64,.2)' }} />{a.nombre}</span>
        ))}
      </div>
      <div className="cal-fila cal-cabs">
        <div />
        {dias.map((d) => {
          const enPlan = d >= primero && d <= ultimo;
          return (
            <div key={d} className={`cab-dia ${enPlan ? '' : 'fuera'}`}>
              <div className="cab">{DIAS[fecha(d).getDay()].toUpperCase()}<b>{fecha(d).getDate()}</b></div>
              {plan.actividades.filter((a) => a.fecha_limite === d).map((a) => <div className="entrega" key={a.nombre}>📌 Entrega {a.nombre}</div>)}
            </div>
          );
        })}
      </div>
      <div className="cal-fila cal-cuerpo">
        <div className="horas" style={{ height: alto }}>
          {marcas.map((h) => <span key={h} style={{ top: y(h * 60) }}>{toStr(h * 60)}</span>)}
        </div>
        {dias.map((d) => {
          const enPlan = d >= primero && d <= ultimo;
          const franjas = plan.disponibilidad.find((x) => x.dia === d)?.franjas ?? [];
          return (
            <div key={d} className={`col-dia ${enPlan ? '' : 'fuera'}`} style={{ height: alto }}>
              {franjas.flatMap((f, i) => tramos.map(([ta, tz], k) => {
                const a = Math.max(toMin(f.inicio), ta * 60), c = Math.min(toMin(f.fin), tz * 60);
                return c > a ? <div className="disp" key={`${i}-${k}`} style={{ top: y(a), height: y(c) - y(a) }} /> : null;
              }))}
              {marcas.map((h) => <div className="imp-linea" key={h} style={{ top: y(h * 60) }} />)}
              {cortes.map(([a]) => <div className="imp-corte" key={a} style={{ top: y(a * 60), height: CORTE_PX }} />)}
              {bs.filter((b) => b.dia === d).map((b) => {
                const dur = toMin(b.fin) - toMin(b.inicio);
                return (
                  <div key={`${b.actividad}-${b.inicio}`} className={`sesion s-${indiceColor(plan, b.actividad)} ${(dur / 60) * PX_HORA < 50 ? 'corta' : ''}`}
                       style={{ top: y(toMin(b.inicio)) + 1, height: (dur / 60) * PX_HORA - 2 }}>
                    <b>{b.actividad}</b>
                    <span>{hm(b.inicio)}–{hm(b.fin)}</span>
                  </div>
                );
              })}
            </div>
          );
        })}
      </div>
    </div>
    </div>
  );
}
