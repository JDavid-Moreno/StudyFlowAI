import { useEffect, useState } from 'react';

export type Tema = 'claro' | 'oscuro';
const CLAVE = 'studyflow-tema';

/** Tema guardado en el navegador; claro si no hay nada guardado o el navegador no deja leerlo. */
export function temaGuardado(): Tema {
  try {
    return localStorage.getItem(CLAVE) === 'oscuro' ? 'oscuro' : 'claro';
  } catch {
    return 'claro';
  }
}

export function aplicarTema(tema: Tema) {
  document.documentElement.dataset.tema = tema;
}

/** Interruptor claro/oscuro: cambia el atributo data-tema de <html> y recuerda la elección. */
export function InterruptorTema() {
  const [tema, setTema] = useState<Tema>(temaGuardado);

  useEffect(() => {
    aplicarTema(tema);
    try {
      localStorage.setItem(CLAVE, tema);
    } catch {
      /* sin almacenamiento: el tema dura hasta recargar */
    }
  }, [tema]);

  const oscuro = tema === 'oscuro';
  return (
    <button
      type="button"
      className="tema"
      role="switch"
      aria-checked={oscuro}
      aria-label="Modo oscuro"
      title={oscuro ? 'Cambiar a modo claro' : 'Cambiar a modo oscuro'}
      onClick={() => setTema(oscuro ? 'claro' : 'oscuro')}
    >
      <span className="riel">
        <span className="perilla" aria-hidden="true">{oscuro ? '☾' : '☀'}</span>
      </span>
      {oscuro ? 'Oscuro' : 'Claro'}
    </button>
  );
}
