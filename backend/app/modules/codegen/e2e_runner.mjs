#!/usr/bin/env bun
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';
import path from 'node:path';

const here = path.dirname(fileURLToPath(import.meta.url));
const manifestPath = process.env.KOSMO_E2E_MANIFEST || path.join(here, 'manifest.json');
const dist = path.resolve(process.cwd(), 'dist');
const realApi = (process.env.KOSMO_E2E_API_URL || '').replace(/\/+$/, '');
const require = createRequire(import.meta.url);

function loadManifest() {
  try {
    return JSON.parse(require('node:fs').readFileSync(manifestPath, 'utf8'));
  } catch {
    return { ui: { routes: ['/'], flows: [] } };
  }
}

function pickLocator(page, spec = {}) {
  if (spec.selector) return page.locator(spec.selector);
  if (spec.testId) return page.getByTestId(spec.testId);
  if (spec.role) return page.getByRole(spec.role, spec.name ? { name: spec.name } : undefined);
  if (spec.label) return page.getByLabel(spec.label);
  if (spec.text) return page.getByText(spec.text);
  throw new Error(`Paso sin selector: ${JSON.stringify(spec)}`);
}

async function runFlow(page, flow, baseUrl) {
  for (const step of flow.steps || []) {
    const action = step.action;
    if (action === 'goto') {
      await page.goto(`${baseUrl}${step.path || '/'}`, { waitUntil: 'domcontentloaded' });
    } else if (action === 'fill') {
      await pickLocator(page, step).fill(String(step.value ?? ''));
    } else if (action === 'click') {
      await pickLocator(page, step).click();
    } else if (action === 'select') {
      await pickLocator(page, step).selectOption(String(step.value ?? ''));
    } else if (action === 'expect_text') {
      await pickLocator(page, step).waitFor({ state: 'visible', timeout: step.timeout || 10000 });
      const text = await pickLocator(page, step).innerText();
      if (!text.includes(String(step.expected ?? step.text ?? ''))) {
        throw new Error(`Texto esperado no encontrado: ${step.expected ?? step.text}`);
      }
    } else if (action === 'expect_visible') {
      await pickLocator(page, step).waitFor({ state: 'visible', timeout: step.timeout || 10000 });
    } else if (action === 'wait') {
      await page.waitForTimeout(step.ms || 500);
    } else {
      throw new Error(`Acción E2E desconocida: ${action}`);
    }
  }
}

async function main() {
  let chromium;
  try {
    ({ chromium } = require('/usr/lib/node_modules/playwright'));
  } catch {
    try {
      ({ chromium } = require('playwright'));
    } catch (err) {
      if (realApi) {
        console.error('[ERROR] E2E real requiere Playwright y Chromium instalados');
        process.exit(1);
      }
      console.log('[INFO] Playwright omitido: paquete no disponible');
      return;
    }
  }

  const manifest = loadManifest();
  const ui = manifest.ui || manifest;
  const server = Bun.serve({
    port: 0,
    fetch(req) {
      const url = new URL(req.url);
      let file = path.join(dist, decodeURIComponent(url.pathname));
      const fs = require('node:fs');
      if (!fs.existsSync(file) || fs.statSync(file).isDirectory()) file = path.join(dist, 'index.html');
      return new Response(Bun.file(file));
    },
  });
  const baseUrl = `http://127.0.0.1:${server.port}`;
  const browser = await chromium.launch({
    headless: true,
    args: ['--no-sandbox', '--disable-setuid-sandbox', '--disable-dev-shm-usage'],
  });
  const page = await browser.newPage();
  page.on('pageerror', (err) => console.error('[E2E pageerror]', err.message));

  if (realApi) {
    // E2E real: proxya la API del frontend al backend levantado por run-real.sh.
    // No hay respuestas simuladas: si el backend falla, el flujo debe fallar.
    await page.route('**/api/**', async (route) => {
      const req = route.request();
      const source = new URL(req.url());
      const target = `${realApi}${source.pathname}${source.search}`;
      const response = await route.fetch({
        url: target,
        method: req.method(),
        headers: req.headers(),
        postData: req.postData() ?? undefined,
      });
      await route.fulfill({ response });
    });
  } else {
    await page.route('**/api/**', async (route) => {
      const req = route.request();
      const pathname = new URL(req.url()).pathname;
      const mock = (ui.api_mocks || []).find(
        (item) => (item.method || 'GET').toUpperCase() === req.method() && (item.path === pathname || item.path === '*'),
      );
      if (mock) {
        return route.fulfill({
          status: mock.status || 200,
          contentType: 'application/json',
          body: JSON.stringify(mock.body ?? {}),
        });
      }
      if (req.method() === 'GET') {
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({ items: [], total: 0, page: 1, page_size: 20, mensaje: null }),
        });
      }
      return route.fulfill({ status: 200, contentType: 'application/json', body: '{}' });
    });
  }

  try {
    const routes = ui.routes?.length ? ui.routes : ['/'];
    for (const route of routes) {
      await page.goto(`${baseUrl}${route}`, { waitUntil: 'domcontentloaded' });
      const root = await page.locator('#root').innerHTML().catch(() => '');
      if (!root.trim()) throw new Error(`La ruta ${route} renderizó #root vacío`);
    }
    for (const flow of ui.flows || []) {
      await runFlow(page, flow, baseUrl);
    }
    console.log(`E2E OK (${realApi ? 'real' : 'mock'}): ${routes.length} rutas, ${(ui.flows || []).length} flujos`);
  } finally {
    await browser.close();
    server.stop();
  }
}

main().catch((err) => {
  console.error('E2E FAILED:', err?.stack || err);
  process.exit(1);
});
