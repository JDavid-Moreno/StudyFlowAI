import type { Estado } from '../api/tipos';
import { diasEntre, etiqueta, fmtH, sumaDias, toMin } from '../utils/fechas';
import { COLORES, esHecha, indiceColor, yaEmpezo } from '../utils/horario';

interface Props {
  estado: Estado;
  hoy: string;
  ahora: number;
}

const minutos = (s: { inicio: string; fin: string }) => toMin(s.fin) - toMin(s.inicio);

/** Días seguidos con al menos una sesión hecha, contando hacia atrás desde hoy (o desde ayer, si hoy todavía no marca nada). */
export function racha(fechas: string[], hoy: string): number {
  const dias = new Set(fechas);
  let d = dias.has(hoy) ? hoy : sumaDias(hoy, -1);
  let n = 0;
  while (dias.has(d)) {
    n++;
    d = sumaDias(d, -1);
  }
  return n;
}

function textoEntrega(fecha: string, hoy: string): string {
  const n = diasEntre(hoy, fecha);
  if (n < 0) return `Entregada el ${etiqueta(fecha)}`;
  if (n === 0) return 'Entrega hoy';
  if (n === 1) return 'Entrega mañana';
  return `Entrega ${etiqueta(fecha)} · en ${n} días`;
}

/** Avance por actividad: horas hechas / horas del plan, y las sesiones que ya empezaron sin confirmar. */
export function Avance({ estado, hoy, ahora }: Props) {
  const plan = estado.plan!;
  const sesiones = estado.horario?.sesiones ?? [];
  const dias = racha(estado.hechas.map((s) => s.dia), hoy);

  const filas = plan.actividades.map((a) => {
    const meta = (estado.horario?.actividades.find((x) => x.nombre === a.nombre)?.horas_solicitadas ?? a.horas_estimadas) * 60;
    const hechas = estado.hechas.filter((s) => s.actividad === a.nombre).reduce((t, s) => t + minutos(s), 0);
    const porConfirmar = sesiones.filter((s) => s.actividad === a.nombre && yaEmpezo(s, hoy, ahora) && !esHecha(estado, s));
    return { a, meta, hechas, porConfirmar: porConfirmar.length };
  });

  return (
    <section className="tarjeta avance" aria-label="Tu avance">
      <div className="avance-cab">
        <h3>Tu avance</h3>
        {dias > 0 && <span className="racha" title="Días seguidos con al menos una sesión hecha">🔥 {dias} {dias === 1 ? 'día' : 'días seguidos'}</span>}
      </div>
      {!estado.hechas.length && (
        <p className="avance-ayuda">Cuando termines una sesión, márcala con <b>✓ Sí</b> en el calendario y aquí verás cuánto llevas de cada actividad.</p>
      )}
      <ul>
        {filas.map(({ a, meta, hechas, porConfirmar }) => {
          const completa = meta > 0 && hechas >= meta;
          return (
            <li key={a.nombre} className={completa ? 'completa' : ''}>
              <div className="avance-fila">
                <span className="avance-nombre">
                  <i className="punto" style={{ background: COLORES[indiceColor(plan, a.nombre)], border: '1px solid rgba(30,34,64,.2)' }} />
                  {a.nombre}
                </span>
                <span className="avance-entrega">{textoEntrega(a.fecha_limite, hoy)}</span>
              </div>
              <div className="avance-texto">
                <b className="avance-num">{hechas ? fmtH(hechas) : '0 h'} / {fmtH(meta)}</b> {completa ? '✓ Completa' : 'hechas'}
                {porConfirmar > 0 && <span> · {porConfirmar} {porConfirmar === 1 ? 'sesión' : 'sesiones'} por confirmar</span>}
              </div>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
