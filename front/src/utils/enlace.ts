// "Seguir en otro dispositivo": el identificador del estudiante viaja en el enlace (?id=...).
// Quien tenga el enlace ve y cambia el horario, igual que con el identificador guardado en el navegador.

/** El servidor crea identificadores uuid4 en hexadecimal (32 caracteres). */
const ID_VALIDO = /^[0-9a-f]{32}$/i;

export const enlaceDe = (id: string) => `${location.origin}${location.pathname}?id=${id}`;

/**
 * Lee el ?id= de la dirección y lo quita (para que no quede en el historial ni se copie sin querer).
 * Devuelve null si no hay, '' si no es válido y el identificador si lo es.
 */
export function tomarIdDeUrl(): string | null {
  const url = new URL(location.href);
  const id = url.searchParams.get('id');
  if (id === null) return null;
  url.searchParams.delete('id');
  history.replaceState(null, '', `${url.pathname}${url.search}${url.hash}`);
  return ID_VALIDO.test(id.trim()) ? id.trim().toLowerCase() : '';
}
