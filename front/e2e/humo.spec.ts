import { expect, test } from '@playwright/test';

// Recorre lo principal de la página con la API simulada: aviso de privacidad, crear el plan, modo oscuro,
// calificar (con la pregunta de modificar) y eliminar el horario. Si algo de esto se rompe, falla.

test('aviso de privacidad: sin aceptarlo no se crea el horario y aceptado no vuelve a salir', async ({ page }) => {
  await page.goto('/');
  const aviso = page.getByRole('region', { name: 'Aviso de privacidad' });
  await expect(aviso).toBeVisible();
  await aviso.getByRole('button', { name: 'Ver más' }).click();
  await expect(aviso.getByText('si no usas la página en 7 días, se borran')).toBeVisible();
  await page.getByRole('button', { name: 'Rellenar con un ejemplo' }).click();
  await page.getByRole('button', { name: /Generar/ }).click();
  await expect(page.getByText('primero acepta el aviso de privacidad')).toBeVisible();
  await expect(page.locator('.sesion')).toHaveCount(0);
  await aviso.getByRole('button', { name: 'Estoy de acuerdo' }).click();
  await expect(aviso).toBeHidden();
  await page.reload();
  await expect(page.getByRole('region', { name: 'Aviso de privacidad' })).toBeHidden();
  await page.getByRole('button', { name: 'Aviso de privacidad' }).click();          // el enlace del pie lo vuelve a mostrar
  await expect(page.getByRole('dialog').getByText('Sin cuenta:')).toBeVisible();
});

test('modo oscuro: el interruptor cambia el tema y se recuerda al recargar', async ({ page }) => {
  await page.goto('/');
  const html = page.locator('html');
  await expect(html).toHaveAttribute('data-tema', 'claro');
  await page.getByRole('switch', { name: 'Modo oscuro' }).click();
  await expect(html).toHaveAttribute('data-tema', 'oscuro');
  await page.reload();
  await expect(html).toHaveAttribute('data-tema', 'oscuro');
  await page.getByRole('switch', { name: 'Modo oscuro' }).click();
  await expect(html).toHaveAttribute('data-tema', 'claro');
});

test('crear el horario, calificarlo y eliminarlo', async ({ page }) => {
  await page.goto('/');
  await page.getByRole('button', { name: 'Estoy de acuerdo' }).click();
  await page.getByRole('button', { name: 'Rellenar con un ejemplo' }).click();
  await page.getByRole('button', { name: /Generar/ }).click();
  await expect(page.locator('.sesion').first()).toBeVisible({ timeout: 15_000 });

  // Calificación: con 2 estrellas pregunta si quiere modificar; con "Sí" abre el asistente y vuelve a preguntar
  const tarjeta = page.locator('#calificacion');
  await tarjeta.getByRole('button', { name: 'Ya quedó' }).click();
  await tarjeta.getByRole('radio', { name: '2 estrellas' }).click();
  await expect(tarjeta.getByText('¿Deseas modificar algo?')).toBeVisible();
  await tarjeta.getByRole('button', { name: 'Sí, modificar' }).click();
  await expect(page.locator('#chat')).toHaveClass(/abierto/);
  await page.locator('#chat').getByRole('button', { name: 'Cerrar' }).click();
  await tarjeta.getByRole('button', { name: 'Ya quedó' }).click();
  await tarjeta.getByRole('radio', { name: '4 estrellas' }).click();
  await expect(tarjeta.getByText('¡Gracias por tu calificación!')).toBeVisible();
  await expect(tarjeta.getByRole('img', { name: '4 de 5 estrellas' })).toBeVisible();

  // Eliminar el horario (con su confirmación)
  await page.getByRole('button', { name: 'Eliminar horario' }).click();
  await page.locator('#m-si').click();
  await expect(page.locator('.sesion')).toHaveCount(0);
  await expect(page.locator('#calificacion')).toHaveCount(0);
});

test('descargar PDF: abre la impresión con todas las semanas y nada más de la página', async ({ page }) => {
  await page.addInitScript(() => {
    (window as unknown as { impresiones: number }).impresiones = 0;
    window.print = () => { (window as unknown as { impresiones: number }).impresiones += 1; };
  });
  await page.goto('/');
  await page.getByRole('button', { name: 'Estoy de acuerdo' }).click();
  await page.getByRole('button', { name: 'Rellenar con un ejemplo' }).click();
  await page.getByRole('button', { name: /Generar/ }).click();
  await expect(page.locator('.sesion').first()).toBeVisible({ timeout: 15_000 });
  await expect(page.locator('.imprimible')).toBeHidden();                       // en pantalla no se ve
  await page.getByRole('button', { name: 'Descargar PDF' }).click();
  await expect.poll(() => page.evaluate(() => (window as unknown as { impresiones: number }).impresiones)).toBe(1);
  await page.emulateMedia({ media: 'print' });
  await expect(page.locator('.imprimible')).toBeVisible();
  await expect(page.locator('#root')).toBeHidden();
  const semanas = await page.locator('.imp-semana').count();
  expect(semanas).toBeGreaterThan(1);                                            // el ejemplo dura dos semanas: salen todas
  expect(await page.locator('.imprimible .sesion').count()).toBeGreaterThan(0);
  await expect(page.locator('.imprimible')).toContainText('Tu horario de estudio');
});

test('agregar a mi calendario: descarga un .ics válido con las sesiones y las entregas', async ({ page }) => {
  await page.goto('/');
  await page.getByRole('button', { name: 'Estoy de acuerdo' }).click();
  await page.getByRole('button', { name: 'Rellenar con un ejemplo' }).click();
  await page.getByRole('button', { name: /Generar/ }).click();
  await expect(page.locator('.sesion').first()).toBeVisible({ timeout: 15_000 });
  const [descarga] = await Promise.all([page.waitForEvent('download'), page.getByRole('button', { name: 'Agregar a mi calendario' }).click()]);
  expect(descarga.suggestedFilename()).toMatch(/^Horario StudyFlow \d{4}-\d{2}-\d{2}\.ics$/);
  const ics = await (await import('node:fs/promises')).readFile(await descarga.path(), 'utf-8');
  expect(ics.startsWith('BEGIN:VCALENDAR\r\n') && ics.trimEnd().endsWith('END:VCALENDAR')).toBe(true);
  expect(ics.split('\r\n').every((l) => new TextEncoder().encode(l).length <= 75)).toBe(true);
  expect((ics.match(/SUMMARY:Entrega: /g) ?? []).length).toBe(4);                  // las 4 entregas del ejemplo
  expect((ics.match(/SUMMARY:Estudiar: /g) ?? []).length).toBeGreaterThan(0);
  await expect(page.getByRole('dialog').getByText('Agrega tu horario a tu calendario')).toBeVisible();
});

test('marcar una sesión como hecha: se ve en el calendario, en el avance y en la racha, y se puede desmarcar', async ({ page }) => {
  await page.clock.setFixedTime(new Date('2026-12-07T08:00:00'));      // lunes: el ejemplo tiene tiempo de 18:00 a 21:00
  await page.goto('/');
  await page.getByRole('button', { name: 'Estoy de acuerdo' }).click();
  await page.getByRole('button', { name: 'Rellenar con un ejemplo' }).click();
  await page.getByRole('button', { name: /Generar/ }).click();
  const avance = page.getByRole('region', { name: 'Tu avance' });
  await expect(avance.getByText('márcala con')).toBeVisible();
  const sesion = page.locator('.col-dia.hoy .sesion').first();
  await expect(sesion.locator('[data-op="hecha"]')).toHaveCount(0);            // todavía no empieza

  await page.clock.setFixedTime(new Date('2026-12-07T23:30:00'));      // ya pasaron las sesiones de hoy
  await page.getByRole('button', { name: 'Semana siguiente' }).click();
  await page.getByRole('button', { name: 'Semana anterior' }).click();
  await expect(avance.getByText(/por confirmar/).first()).toBeVisible();
  await sesion.locator('[data-op="hecha"]').click();
  await expect(sesion).toHaveClass(/hecha/);
  await expect(avance.getByText('🔥 1 día')).toBeVisible();
  await expect(avance.locator('.avance-num').filter({ hasText: /^[1-9]/ })).toHaveCount(1);

  await sesion.locator('[data-op="deshacer"]').click();
  await expect(sesion).not.toHaveClass(/hecha/);
  await expect(avance.getByText('🔥')).toHaveCount(0);
});

test('deshacer: un cambio desde el calendario se deshace una vez y el horario queda como estaba', async ({ page }) => {
  await page.goto('/');
  await page.getByRole('button', { name: 'Estoy de acuerdo' }).click();
  await page.getByRole('button', { name: 'Rellenar con un ejemplo' }).click();
  await page.getByRole('button', { name: /Generar/ }).click();
  const sesiones = page.locator('.sesion');
  await sesiones.first().waitFor();
  const deshacer = page.getByRole('button', { name: '↶ Deshacer último cambio' });
  await expect(deshacer).toHaveCount(0);                                         // crear el plan no se deshace
  const antes = await sesiones.evaluateAll((xs) => xs.map((x) => x.getAttribute('aria-label')));

  // la primera sesión que tenga algún hueco libre antes de su entrega
  for (let i = 0; i < (await sesiones.count()); i++) {
    await sesiones.nth(i).click();
    await page.getByRole('button', { name: 'Mover a otro día u hora' }).click();
    if (await page.locator('.mv button').count()) break;
    await page.keyboard.press('Escape');
  }
  await page.locator('.mv button').click();
  await page.getByRole('dialog').getByRole('button', { name: 'Mover' }).click();
  await expect(deshacer).toBeVisible();
  expect(await sesiones.evaluateAll((xs) => xs.map((x) => x.getAttribute('aria-label')))).not.toEqual(antes);

  await deshacer.click();
  await page.getByRole('dialog').getByRole('button', { name: 'Deshacer' }).click();
  await expect(page.getByText('volvió a como estaba antes del último cambio')).toBeVisible();
  await expect(deshacer).toHaveCount(0);                                         // solo un nivel
  expect(await sesiones.evaluateAll((xs) => xs.map((x) => x.getAttribute('aria-label')))).toEqual(antes);
});
