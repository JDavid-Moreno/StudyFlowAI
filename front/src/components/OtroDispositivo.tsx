import { useRef, useState } from 'react';

/** Contenido de la ventana de "Seguir en otro dispositivo": el enlace, el botón de copiar y la advertencia. */
export function EnlaceDispositivo({ enlace }: { enlace: string }) {
  const campo = useRef<HTMLInputElement>(null);
  const [copiado, setCopiado] = useState(false);

  const copiar = async () => {
    try {
      await navigator.clipboard.writeText(enlace);
    } catch {
      // Sin permiso de portapapeles (o sin https): se deja seleccionado para copiarlo a mano.
      campo.current?.select();
      document.execCommand?.('copy');
    }
    setCopiado(true);
    setTimeout(() => setCopiado(false), 2000);
  };

  return (
    <div className="otro-dispositivo">
      <p>Abre este enlace en tu celular o en otro computador para ver y cambiar el mismo horario, sin crear cuenta.</p>
      <div className="enlace">
        <input ref={campo} readOnly value={enlace} aria-label="Enlace de tu horario" onFocus={(e) => e.currentTarget.select()} />
        <button className="btn btn-principal btn-chico" onClick={copiar}>{copiado ? '¡Copiado!' : 'Copiar'}</button>
      </div>
      <p className="advertencia">⚠️ Quien tenga este enlace puede ver y modificar tu horario. Compártelo solo contigo (por ejemplo, envíatelo por chat a ti mismo).</p>
    </div>
  );
}
