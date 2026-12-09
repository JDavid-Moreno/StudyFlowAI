import type { Estado } from '../api/tipos';
import { etiquetaL, hm } from './fechas';

/**
 * Archivo de calendario (.ics, iCalendar RFC 5545) con el horario: una cita por sesión desde hoy y un evento de todo el día por entrega.
 * Se arma en el navegador: no necesita cuenta ni pasa por el servidor. Hora de Bogotá (sin horario de verano).
 */
const ZONA = 'America/Bogota';
const AVISO_MIN = 15;    // recordatorio antes de cada sesión

const fechaIcs = (dia: string) => dia.replace(/-/g, '');
const horaIcs = (h: string) => `${hm(h).replace(':', '')}00`;

/** Escapa el texto como pide el formato (barra, punto y coma, coma y saltos de línea). */
const texto = (s: string) => s.replace(/\\/g, '\\\\').replace(/;/g, '\\;').replace(/,/g, '\\,').replace(/\r?\n/g, '\\n');

/** Parte las líneas de más de 75 bytes (la continuación empieza con un espacio). */
function plegar(linea: string): string {
  const bytes = new TextEncoder();
  if (bytes.encode(linea).length <= 75) return linea;
  const partes: string[] = [];
  let actual = '';
  for (const c of linea) {
    if (bytes.encode(actual + c).length > (partes.length ? 74 : 75)) {
      partes.push(actual);
      actual = '';
    }
    actual += c;
  }
  partes.push(actual);
  return partes.join('\r\n ');
}

/** Identificador fijo de cada evento (el mismo plan da los mismos), para que un calendario que lo reconozca actualice en vez de duplicar. */
function uid(clave: string): string {
  let h = 0x811c9dc5;
  for (const c of clave) h = Math.imul(h ^ c.codePointAt(0)!, 0x01000193) >>> 0;
  return `${h.toString(16)}-${clave.length}@studyflow-ai`;
}

export function horarioIcs(estado: Estado, hoy: string, ahora: Date = new Date()): string {
  const plan = estado.plan!;
  const sello = ahora.toISOString().replace(/[-:]/g, '').replace(/\.\d+/, '');
  const entrega = new Map(plan.actividades.map((a) => [a.nombre, a.fecha_limite]));
  const l: string[] = [
    'BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//StudyFlow AI//Horario de estudio//ES', 'CALSCALE:GREGORIAN', 'METHOD:PUBLISH',
    'X-WR-CALNAME:StudyFlow', `X-WR-TIMEZONE:${ZONA}`,
    'BEGIN:VTIMEZONE', `TZID:${ZONA}`, 'BEGIN:STANDARD', 'DTSTART:19700101T000000', 'TZOFFSETFROM:-0500', 'TZOFFSETTO:-0500', 'TZNAME:-05',
    'END:STANDARD', 'END:VTIMEZONE',
  ];
  for (const b of estado.bloques.filter((x) => x.dia >= hoy)) {
    l.push('BEGIN:VEVENT', `UID:${uid(`sesion|${b.actividad}|${b.dia}|${hm(b.inicio)}`)}`, `DTSTAMP:${sello}`,
      `DTSTART;TZID=${ZONA}:${fechaIcs(b.dia)}T${horaIcs(b.inicio)}`, `DTEND;TZID=${ZONA}:${fechaIcs(b.dia)}T${horaIcs(b.fin)}`,
      `SUMMARY:${texto(`Estudiar: ${b.actividad}`)}`,
      `DESCRIPTION:${texto(`Sesión de estudio de StudyFlow AI. ${b.actividad} se entrega el ${etiquetaL(entrega.get(b.actividad) ?? b.dia)}.`)}`,
      'CATEGORIES:StudyFlow', 'TRANSP:OPAQUE',
      'BEGIN:VALARM', 'ACTION:DISPLAY', `DESCRIPTION:${texto(`En ${AVISO_MIN} min: ${b.actividad}`)}`, `TRIGGER:-PT${AVISO_MIN}M`, 'END:VALARM',
      'END:VEVENT');
  }
  for (const a of plan.actividades.filter((x) => x.fecha_limite >= hoy)) {
    const siguiente = new Date(`${a.fecha_limite}T00:00`);
    siguiente.setDate(siguiente.getDate() + 1);
    const fin = `${siguiente.getFullYear()}${String(siguiente.getMonth() + 1).padStart(2, '0')}${String(siguiente.getDate()).padStart(2, '0')}`;
    l.push('BEGIN:VEVENT', `UID:${uid(`entrega|${a.nombre}|${a.fecha_limite}`)}`, `DTSTAMP:${sello}`,
      `DTSTART;VALUE=DATE:${fechaIcs(a.fecha_limite)}`, `DTEND;VALUE=DATE:${fin}`,
      `SUMMARY:${texto(`Entrega: ${a.nombre}`)}`, 'CATEGORIES:StudyFlow', 'TRANSP:TRANSPARENT', 'END:VEVENT');
  }
  l.push('END:VCALENDAR');
  return l.map(plegar).join('\r\n') + '\r\n';
}

/** Descarga el .ics con el nombre `Horario StudyFlow <fecha>.ics`. */
export function descargarIcs(estado: Estado, hoy: string): void {
  const url = URL.createObjectURL(new Blob([horarioIcs(estado, hoy)], { type: 'text/calendar;charset=utf-8' }));
  const a = document.createElement('a');
  a.href = url;
  a.download = `Horario StudyFlow ${hoy}.ics`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
