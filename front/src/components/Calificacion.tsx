import { useState } from 'react';

/** Con esta calificación o menos se pregunta si quiere modificar algo. */
const MALA = 2;

type Fase = 'inicio' | 'estrellas' | 'modificar' | 'ajustando' | 'gracias';

interface Props {
  /** Estrellas que ya le dio a este plan (null si todavía no lo califica). */
  calificacion: number | null;
  /** Guarda la calificación; devuelve si la API la aceptó. */
  onCalificar: (estrellas: number) => Promise<boolean>;
  /** Abre el asistente para que haga cambios. */
  onModificar: () => void;
}

function Estrella({ llena }: { llena: boolean }) {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true" className={llena ? 'llena' : ''}>
      <path d="M12 2.8l2.83 5.73 6.32.92-4.57 4.46 1.08 6.3L12 17.24l-5.66 2.97 1.08-6.3-4.57-4.46 6.32-.92z" strokeLinejoin="round" />
    </svg>
  );
}

/** Cinco estrellas: se rellenan hasta donde está el mouse (o el foco) y un clic elige. Sin `onElegir`, solo muestran. */
export function Estrellas({ valor, onElegir, chicas }: { valor: number; onElegir?: (n: number) => void; chicas?: boolean }) {
  const [sobre, setSobre] = useState<number | null>(null);
  const mostrar = sobre ?? valor;
  if (!onElegir) {
    return (
      <span className={`estrellas ${chicas ? 'chicas' : ''}`} role="img" aria-label={`${valor} de 5 estrellas`}>
        {[1, 2, 3, 4, 5].map((n) => <span className="estrella" key={n}><Estrella llena={n <= valor} /></span>)}
      </span>
    );
  }
  return (
    <div className="estrellas" role="radiogroup" aria-label="Calificación de 1 a 5 estrellas" onMouseLeave={() => setSobre(null)}>
      {[1, 2, 3, 4, 5].map((n) => (
        <button
          key={n}
          type="button"
          className="estrella"
          role="radio"
          aria-checked={n === valor}
          aria-label={`${n} ${n === 1 ? 'estrella' : 'estrellas'}`}
          onMouseEnter={() => setSobre(n)}
          onFocus={() => setSobre(n)}
          onBlur={() => setSobre(null)}
          onClick={() => onElegir(n)}
        >
          <Estrella llena={n <= mostrar} />
        </button>
      ))}
    </div>
  );
}

/** Al final del horario: "Ya quedó", la calificación con estrellas y, si es mala, la invitación a modificar. */
export function Calificacion({ calificacion, onCalificar, onModificar }: Props) {
  const [fase, setFase] = useState<Fase>(calificacion ? 'gracias' : 'inicio');
  const [enviando, setEnviando] = useState(false);

  const elegir = async (n: number) => {
    if (enviando) return;
    setEnviando(true);
    const ok = await onCalificar(n);
    setEnviando(false);
    if (ok) setFase(n <= MALA ? 'modificar' : 'gracias');
  };

  const yaQuedo = (
    <button className="btn btn-principal btn-chico" onClick={() => setFase('estrellas')}>Ya quedó</button>
  );

  return (
    <div className="tarjeta calif" id="calificacion">
      {fase === 'inicio' && (
        <>
          <div className="calif-texto">
            <h3>¿Terminaste de ajustar tu horario?</h3>
            <p>Cuando lo tengas como quieres, cuéntanos si te sirvió. Nos ayuda a mejorar cómo se reparten las horas.</p>
          </div>
          {yaQuedo}
        </>
      )}
      {fase === 'estrellas' && (
        <>
          <div className="calif-texto">
            <h3>¿Te sirvió este horario?</h3>
            <p>Califícalo de 1 a 5 estrellas.</p>
          </div>
          <Estrellas valor={calificacion ?? 0} onElegir={elegir} />
        </>
      )}
      {fase === 'modificar' && (
        <>
          <div className="calif-texto">
            <h3>Lamentamos que no te haya servido. ¿Deseas modificar algo?</h3>
            <p>Puedes mover bloques en el calendario o pedirle cambios al asistente. Después lo vuelves a calificar.</p>
          </div>
          <div className="botones">
            <button className="btn btn-sec btn-chico" onClick={() => setFase('gracias')}>No</button>
            <button className="btn btn-principal btn-chico" onClick={() => { onModificar(); setFase('ajustando'); }}>Sí, modificar</button>
          </div>
        </>
      )}
      {fase === 'ajustando' && (
        <>
          <div className="calif-texto">
            <h3>Haz los cambios que necesites</h3>
            <p>En el calendario o con el asistente. Cuando termines, pulsa <strong>Ya quedó</strong> y vuelve a calificarlo.</p>
          </div>
          {yaQuedo}
        </>
      )}
      {fase === 'gracias' && (
        <>
          <div className="calif-texto">
            <h3>¡Gracias por tu calificación!</h3>
            <p className="calif-dada">
              Calificaste este horario con <Estrellas valor={calificacion ?? 0} chicas />
            </p>
          </div>
          <button className="btn btn-suave btn-chico" onClick={() => setFase('estrellas')}>Cambiar calificación</button>
        </>
      )}
    </div>
  );
}
