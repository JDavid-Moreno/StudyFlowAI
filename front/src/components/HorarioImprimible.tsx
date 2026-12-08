import { createPortal } from 'react-dom';
import type { Estado } from '../api/tipos';
import { DIAS, etiquetaL, fecha, fmtH, hm, rotuloRango, sumaDias, toMin } from '../utils/fechas';
import { COLORES, indiceColor, semanasPlan } from '../utils/horario';

const NIVEL: Record<string, string> = { alta: 'Alta', media: 'Media', baja: 'Baja' };

/**
 * El horario completo, todas las semanas, para imprimir o guardar como PDF (botón "Descargar PDF").
 * Va fuera de #root con un portal: en pantalla no se ve y al imprimir es lo único que se ve (styles.css, @media print).
 */
export function HorarioImprimible({ estado, hoy }: { estado: Estado; hoy: string }) {
  const plan = estado.plan!;
  const lunes = semanasPlan(estado);
  const todos = [...plan.disponibilidad.map((d) => d.dia), ...plan.actividades.map((a) => a.fecha_limite)].sort();
  const [primero, ultimo] = [todos[0], todos[todos.length - 1]];
  const resumen = new Map((estado.horario?.actividades ?? []).map((a) => [a.nombre, a]));
  const faltantes = (estado.horario?.actividades ?? []).filter((a) => a.horas_faltantes > 0);
  const total = estado.bloques.reduce((s, b) => s + toMin(b.fin) - toMin(b.inicio), 0);

  return createPortal(
    <div className="imprimible" aria-hidden="true">
      <div className="imp-cab">
        <div>
          <h1>Mi horario de estudio</h1>
          <p>Del {etiquetaL(primero)} al {etiquetaL(ultimo)} · {fmtH(total)} de estudio en {estado.bloques.length} sesiones</p>
        </div>
        <p className="imp-marca">StudyFlow AI · {etiquetaL(hoy)}</p>
      </div>

      <table className="imp-actividades">
        <thead>
          <tr><th>Actividad</th><th>Entrega</th><th>Prioridad</th><th>Dificultad</th><th>Horas</th></tr>
        </thead>
        <tbody>
          {plan.actividades.map((a) => {
            const r = resumen.get(a.nombre);
            return (
              <tr key={a.nombre}>
                <td><i className="imp-punto" style={{ background: COLORES[indiceColor(plan, a.nombre)] }} />{a.nombre}</td>
                <td>{etiquetaL(a.fecha_limite)}</td>
                <td>{NIVEL[a.prioridad]}</td>
                <td>{NIVEL[a.dificultad]}</td>
                <td>{r ? `${fmtH(r.horas_asignadas * 60)} de ${fmtH(a.horas_estimadas * 60)}` : fmtH(a.horas_estimadas * 60)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
      {faltantes.length > 0 && (
        <p className="imp-faltan">Sin asignar: {faltantes.map((a) => `${a.nombre} (${fmtH(a.horas_faltantes * 60)})`).join(', ')}.</p>
      )}

      {lunes.map((l, i) => {
        const dias = Array.from({ length: 7 }, (_, k) => sumaDias(l, k));
        return (
          <section className="imp-semana" key={l}>
            <h2>Semana {i + 1} · {rotuloRango(dias[0], dias[6])}</h2>
            <div className="imp-dias">
              {dias.map((d) => {
                const enPlan = d >= primero && d <= ultimo;
                const sesiones = estado.bloques.filter((b) => b.dia === d).sort((a, b) => a.inicio.localeCompare(b.inicio));
                const entregas = plan.actividades.filter((a) => a.fecha_limite === d);
                return (
                  <div className={`imp-dia ${enPlan ? '' : 'fuera'}`} key={d}>
                    <div className="imp-dia-cab">{DIAS[fecha(d).getDay()]} <b>{fecha(d).getDate()}</b></div>
                    {entregas.map((a) => <div className="imp-entrega" key={a.nombre}>Entrega: {a.nombre}</div>)}
                    {sesiones.map((b) => (
                      <div className="imp-sesion" key={`${b.actividad}-${b.inicio}`} style={{ borderLeftColor: COLORES[indiceColor(plan, b.actividad)] }}>
                        <span>{hm(b.inicio)}-{hm(b.fin)}</span>
                        {b.actividad}
                      </div>
                    ))}
                    {enPlan && !sesiones.length && !entregas.length && <div className="imp-vacio">Libre</div>}
                  </div>
                );
              })}
            </div>
          </section>
        );
      })}
    </div>,
    document.body,
  );
}
