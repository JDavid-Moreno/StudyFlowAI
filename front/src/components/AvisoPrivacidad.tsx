import { useState } from 'react';

const CLAVE = 'studyflow-privacidad';
const VERSION = 'v1';      // si el aviso cambia, se sube la versión y se vuelve a pedir

/** Si este navegador ya aceptó el aviso vigente. Sin almacenamiento, se pide en cada visita. */
export function avisoAceptado(): boolean {
  try {
    return localStorage.getItem(CLAVE) === VERSION;
  } catch {
    return false;
  }
}

function guardarAceptado() {
  try {
    localStorage.setItem(CLAVE, VERSION);
  } catch {
    /* sin almacenamiento: vale solo para esta visita */
  }
}

/** El texto completo del aviso (en el banner y en el enlace del pie de página). */
export function TextoPrivacidad() {
  return (
    <ul className="privacidad-lista">
      <li><strong>Sin cuenta:</strong> no pedimos nombre, correo ni contraseña. Tu navegador guarda un identificador anónimo para recuperar tu horario cuando vuelvas.</li>
      <li><strong>Qué guardamos:</strong> tus actividades, tu disponibilidad y tu horario, en nuestro servidor y asociados solo a ese identificador.</li>
      <li><strong>Cuánto tiempo:</strong> si no usas la página en 7 días, se borran. También puedes borrarlos cuando quieras con <em>Eliminar horario</em>.</li>
      <li><strong>Asistente:</strong> tus mensajes y los nombres de tus actividades se envían a OpenAI para entender lo que pides. No guardamos la conversación.</li>
      <li><strong>Calificación:</strong> si calificas tu horario, guardamos las estrellas y cómo se repartieron las horas, sin los nombres de tus actividades ni nada que te identifique, para mejorar el sistema.</li>
      <li><strong>En este navegador</strong> quedan además tu tema (claro u oscuro) y que aceptaste este aviso.</li>
    </ul>
  );
}

/** Banner inferior hasta que el estudiante pulsa "Estoy de acuerdo". */
export function AvisoPrivacidad({ onAceptar, resaltar }: { onAceptar: () => void; resaltar: boolean }) {
  const [abierto, setAbierto] = useState(false);
  return (
    <div className={`privacidad ${resaltar ? 'resaltar' : ''}`} role="region" aria-label="Aviso de privacidad">
      <div className="contenedor privacidad-cuerpo">
        <div className="privacidad-texto">
          <p>
            <strong>Aviso de privacidad.</strong> Guardamos tu plan y tu horario con un identificador anónimo, sin cuenta ni datos personales, y los
            borramos si no usas la página en 7 días. Las calificaciones se guardan sin nada que te identifique.{' '}
            <button className="link-privacidad" onClick={() => setAbierto((a) => !a)} aria-expanded={abierto}>
              {abierto ? 'Ver menos' : 'Ver más'}
            </button>
          </p>
          {abierto && <TextoPrivacidad />}
        </div>
        <button
          className="btn btn-principal btn-chico"
          onClick={() => {
            guardarAceptado();
            onAceptar();
          }}
        >
          Estoy de acuerdo
        </button>
      </div>
    </div>
  );
}
