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
