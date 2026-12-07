#!/usr/bin/env bun
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';
import path from 'node:path';

const here = path.dirname(fileURLToPath(import.meta.url));
const manifestPath = process.env.KOSMO_E2E_MANIFEST || path.join(here, 'manifest.json');
const dist = path.resolve(process.cwd(), 'dist');
const realApi = (process.env.KOSMO_E2E_API_URL || '').replace(/\/+$/, '');
const require = createRequire(import.meta.url);
const MUTATING_METHODS = new Set(['POST', 'PUT', 'PATCH', 'DELETE']);
const mutations = [];
const clientRejections = [];

function isMutation(method) {
  return MUTATING_METHODS.has(String(method || '').toUpperCase());
}

function isAuthPath(pathname) {
  return /\/(auth|login|logout|setup|token)(\/|$)/i.test(String(pathname || '')) ||
    /\/(auth|login|logout|setup|token)\b/i.test(String(pathname || ''));
}

function normalizeSelector(selector) {
  if (typeof selector !== 'string') return selector;
  // CSS requiere comillas cuando el data-testid contiene espacios, @ o emails.
  return selector.replace(/\[data-testid=([^\]"']+)\]/g, (_match, value) => {
    const escaped = String(value).replace(/\\/g, '\\\\').replace(/"/g, '\\"');
    return `[data-testid="${escaped}"]`;
  });
}

async function readSessionToken(page) {
  try {
    return await page.evaluate(() => {
      const extractFromValue = (raw) => {
        if (!raw || raw.length < 10) return null;
        if (raw.split('.').length === 3 && !raw.includes('{')) return raw;
        if (raw.trim().startsWith('{')) {
          try {
            const parsed = JSON.parse(raw);
            return parsed.access_token || parsed.token || parsed.jwt || null;
          } catch {}
        }
        return raw;
      };
      const stores = [window.sessionStorage, window.localStorage];
      for (const store of stores) {
        for (let storageIndex = 0; storageIndex < store.length; storageIndex += 1) {
          const key = store.key(storageIndex) || '';
          const value = store.getItem(key) || '';
          if (value.length < 10) continue;
          if (/(token|auth|access|jwt)/i.test(key) || value.split('.').length === 3) {
            const extracted = extractFromValue(value);
            if (extracted) return extracted;
          }
        }
      }
      return null;
    });
  } catch {
    return null;
  }
}

const vars = Object.create(null);

function resolveTemplate(value) {
  if (typeof value === 'string') {
    return value.replace(/\$\{([A-Za-z0-9_.-]+)\}/g, (match, key) =>
      Object.prototype.hasOwnProperty.call(vars, key) ? String(vars[key]) : match,
    );
  }
  if (Array.isArray(value)) return value.map((item) => resolveTemplate(item));
  if (value && typeof value === 'object') {
    const out = {};
    for (const [entryKey, entryValue] of Object.entries(value)) out[entryKey] = resolveTemplate(entryValue);
    return out;
  }
  return value;
}

function readJsonPath(sourceObject, dotPath) {
  let currentNode = sourceObject;
  for (const part of String(dotPath || '').split('.').filter(Boolean)) {
    if (currentNode == null) return undefined;
    currentNode = currentNode[part];
  }
  return currentNode;
}

async function runApiStep(page, rawStep) {
  const step = resolveTemplate(rawStep);
  if (!realApi) {
    console.log(`[INFO] paso api '${step.path}' omitido: E2E en modo mock`);
    return;
  }
  const method = String(step.method || 'POST').toUpperCase();
  const headers = { 'Content-Type': 'application/json', ...(step.headers || {}) };
  const token = await readSessionToken(page);
  if (token && !headers.Authorization) headers.Authorization = `Bearer ${token}`;
  const target = `${realApi}${step.path || ''}`;
  const bodyData =
    step.body !== undefined && typeof step.body !== 'string'
      ? JSON.stringify(step.body)
      : step.body;
  const response = await page.request.fetch(target, {
    method,
    headers,
    data: bodyData,
  });
  const expectedStatus = step.expectedStatus ?? step.expected_status ?? step.expect_status;
  if (expectedStatus !== undefined) {
    if (response.status() !== Number(expectedStatus)) {
      throw new Error(`API seed ${method} ${step.path} falló: HTTP ${response.status()} (esperado ${expectedStatus})`);
    }
  } else if (!response.ok()) {
    throw new Error(`API seed ${method} ${step.path} falló: HTTP ${response.status()}`);
  }
  if (step.capture && typeof step.capture === 'object') {
    const payload = await response.json().catch(() => null);
    if (payload !== null) {
      for (const [varName, jsonPath] of Object.entries(step.capture)) {
        const extracted = readJsonPath(payload, jsonPath);
        if (extracted !== undefined) vars[varName] = extracted;
      }
    }
  }
}

function loadManifest() {
  try {
    return JSON.parse(require('node:fs').readFileSync(manifestPath, 'utf8'));
  } catch {
    return { ui: { routes: ['/'], flows: [] } };
  }
}

function stripSelectorQuotes(raw) {
  const trimmed = String(raw || '').trim();
  if (
    (trimmed.startsWith('"') && trimmed.endsWith('"')) ||
    (trimmed.startsWith("'") && trimmed.endsWith("'"))
  ) {
    return trimmed.slice(1, -1);
  }
  return trimmed;
}

function pickLocator(page, spec = {}) {
  if (spec.selector && typeof spec.selector === 'object' && !Array.isArray(spec.selector)) {
    return pickLocator(page, spec.selector);
  }
  if (typeof spec.selector === 'string' && spec.selector.trim()) {
    const rawSelector = spec.selector.trim();
    const labelMatch = rawSelector.match(/^label=(.+)$/i);
    if (labelMatch) return page.getByLabel(stripSelectorQuotes(labelMatch[1])).first();
    const testIdMatch = rawSelector.match(/^test-?id=(.+)$/i);
    if (testIdMatch) return page.getByTestId(stripSelectorQuotes(testIdMatch[1])).first();
    return page.locator(normalizeSelector(rawSelector)).first();
  }
  if (typeof spec.css === 'string' && spec.css.trim()) {
    return page.locator(normalizeSelector(spec.css.trim())).first();
  }
  if (spec.testId) return page.getByTestId(spec.testId).first();
  if (spec.role) return page.getByRole(spec.role, spec.name ? { name: spec.name } : undefined).first();
  if (spec.label) return page.getByLabel(spec.label).first();
  if (spec.text) return page.getByText(spec.text).first();
  throw new Error(`Paso sin selector: ${JSON.stringify(spec)}`);
}

function normalizeExpectedWhitespace(value) {
  return String(value || '').replace(/\s+/g, ' ').trim();
}

function matchesExpectedText(actualText, expectedText, caseSensitive = false) {
  const rawActual = String(actualText || '');
  const rawExpected = String(expectedText ?? '');
  if (!rawExpected) return rawActual.includes(rawExpected);
  if (rawActual.includes(rawExpected)) return true;
  const normalizedActual = normalizeExpectedWhitespace(rawActual);
  const normalizedExpected = normalizeExpectedWhitespace(rawExpected);
  if (normalizedActual.includes(normalizedExpected)) return true;
  if (caseSensitive) return false;
  return normalizedActual.toLowerCase().includes(normalizedExpected.toLowerCase());
}

function matchesExpectedPath(currentUrl, expected) {
  const raw = String(expected || '').trim();
  if (!raw) return false;
  let pathname = '';
  try {
    pathname = new URL(currentUrl).pathname;
  } catch {
    pathname = String(currentUrl || '');
  }
  const normalizedTarget = raw.startsWith('http') ? raw : (raw.startsWith('/') ? raw : `/${raw}`);
  if (raw.startsWith('http')) {
    return currentUrl === raw || currentUrl.startsWith(raw);
  }
  if (pathname === normalizedTarget) return true;
  if (normalizedTarget.includes(':')) {
    const pattern = normalizedTarget
      .replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
      .replace(/\\:([A-Za-z0-9_]+)/g, '[^/]+');
    if (new RegExp(`^${pattern}/?$`).test(pathname)) return true;
  }
  return false;
}

async function runFlow(page, flow, baseUrl, flowPageErrors, waitForPendingApi = async () => {}) {
  for (const rawStep of flow.steps || []) {
    const step = resolveTemplate(rawStep);
    const action = step.action;
    const stepTimeout = step.timeout || 5000;
    try {
      if (action === 'goto') {
        await page.waitForTimeout(50);
        await waitForPendingApi(2500);
        await page.goto(`${baseUrl}${step.path || '/'}`, { waitUntil: 'domcontentloaded' });
      } else if (action === 'fill') {
        await pickLocator(page, step).fill(String(step.value ?? ''), { timeout: stepTimeout });
      } else if (action === 'click') {
        await pickLocator(page, step).click({ timeout: stepTimeout });
      } else if (action === 'select') {
        await pickLocator(page, step).selectOption(String(step.value ?? ''), { timeout: stepTimeout });
      } else if (action === 'check') {
        await pickLocator(page, step).check({ timeout: stepTimeout });
      } else if (action === 'uncheck') {
        await pickLocator(page, step).uncheck({ timeout: stepTimeout });
      } else if (action === 'expect_url' || action === 'expect_path') {
        const expected = step.path ?? step.url ?? step.value ?? step.expected ?? '';
        const deadline = Date.now() + (step.timeout || 8000);
        let matched = false;
        while (Date.now() < deadline) {
          if (matchesExpectedPath(page.url(), expected)) {
            matched = true;
            break;
          }
          await page.waitForTimeout(50);
        }
        if (!matched) {
          throw new Error(`Ruta esperada no alcanzada: ${expected} (actual: ${page.url()})`);
        }
      } else if (action === 'expect_text') {
        const hasExplicitTarget = Boolean(step.selector || step.testId || step.role || step.label);
        const locator = hasExplicitTarget ? pickLocator(page, step) : page.locator('body');
        const timeout = step.timeout || 8000;
        const expected = String(step.expected ?? step.text ?? step.value ?? '');
        await locator.waitFor({ state: 'visible', timeout });
        const deadline = Date.now() + timeout;
        const caseSensitive = Boolean(step.case_sensitive ?? step.caseSensitive);
        let text = '';
        while (Date.now() < deadline) {
          text = await locator.innerText().catch(() => '');
          if (matchesExpectedText(text, expected, caseSensitive)) break;
          await page.waitForTimeout(50);
        }
        if (!matchesExpectedText(text, expected, caseSensitive)) {
          throw new Error(`Texto esperado no encontrado: ${expected} (actual: ${text.slice(0, 120)})`);
        }
      } else if (action === 'expect_visible') {
        await pickLocator(page, step).waitFor({ state: 'visible', timeout: step.timeout || 8000 });
      } else if (action === 'wait') {
        await page.waitForTimeout(step.ms || 500);
      } else if (action === 'api') {
        await runApiStep(page, step);
      } else {
        throw new Error(`Acción E2E desconocida: ${action}`);
      }
    } catch (err) {
      const currentUrl = page.url();
      const targetDesc = step.selector || step.path || step.testId || action;
      const errMsg = err?.message || String(err);
      throw new Error(`Flujo '${flow.id}' falló en paso ${action} (${targetDesc}) [url=${currentUrl}]: ${errMsg}`);
    }
  }
  if (flowPageErrors && flowPageErrors.length > 0) {
    throw new Error(`Flujo '${flow.id}' lanzó excepción JS en runtime: ${flowPageErrors[0]}`);
  }
}

async function fetchWithRetry(route, request, target) {
  let lastError;
  for (let attempt = 0; attempt < 3; attempt++) {
    try {
      return await route.fetch({
        url: target,
        method: request.method(),
        headers: request.headers(),
        postData: request.postData() ?? undefined,
      });
    } catch (error) {
      lastError = error;
      const message = String(error?.message || error);
      const transient = /ECONNRESET|ECONNREFUSED|socket hang up|Target page, context or browser has been closed/i.test(message);
      if (!transient || attempt === 2) break;
      await new Promise((resolve) => setTimeout(resolve, 150 * (attempt + 1)));
    }
  }
  throw lastError;
}

async function main() {
  let chromium;
  for (const modulePath of [
    '/usr/lib/node_modules/playwright-core',
    'playwright-core',
    '/usr/lib/node_modules/playwright',
    'playwright',
  ]) {
    try {
      ({ chromium } = require(modulePath));
      if (chromium) break;
    } catch {
      // probar siguiente ruta/paquete
    }
  }
  if (!chromium) {
    if (realApi) {
      console.error('[ERROR] E2E real requiere Playwright y Chromium instalados');
      process.exit(1);
    }
    console.log('[INFO] Playwright omitido: paquete no disponible');
    return;
  }

  const manifest = loadManifest();
  const ui = manifest.ui || manifest;
  const server = Bun.serve({
    port: 0,
    fetch(incomingRequest) {
      const url = new URL(incomingRequest.url);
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
  let activeFlowPageErrors = [];
  page.on('pageerror', (err) => {
    console.error('[E2E pageerror]', err.message);
    activeFlowPageErrors.push(err.message || String(err));
  });

  let pendingApiCount = 0;
  let idleWaiters = [];
  const markIdle = () => {
    if (pendingApiCount === 0 && idleWaiters.length) {
      const copy = idleWaiters.splice(0, idleWaiters.length);
      copy.forEach((resolve) => resolve());
    }
  };
  const waitForPendingApi = (ms = 2500) => {
    if (pendingApiCount === 0) return Promise.resolve();
    return Promise.race([
      new Promise((resolve) => idleWaiters.push(resolve)),
      new Promise((resolve) => setTimeout(resolve, ms)),
    ]);
  };

  if (realApi) {
    // E2E real: proxya la API del frontend al backend levantado por run-real.sh.
    // No hay respuestas simuladas: si el backend falla, el flujo debe fallar.
    await page.route('**/api/**', async (route) => {
      pendingApiCount += 1;
      try {
        const interceptedRequest = route.request();
        const source = new URL(interceptedRequest.url());
        const target = `${realApi}${source.pathname}${source.search}`;
        const response = await fetchWithRetry(route, interceptedRequest, target);
        if (isMutation(interceptedRequest.method()) && response.ok()) {
          mutations.push({
            method: interceptedRequest.method().toUpperCase(),
            path: source.pathname,
            status: response.status(),
          });
        } else if (isMutation(interceptedRequest.method()) && response.status() >= 400 && response.status() < 500) {
          clientRejections.push({
            method: interceptedRequest.method().toUpperCase(),
            path: source.pathname,
            status: response.status(),
          });
        }
        await route.fulfill({ response });
      } finally {
        pendingApiCount = Math.max(0, pendingApiCount - 1);
        markIdle();
      }
    });
  } else {
    await page.route('**/api/**', async (route) => {
      const interceptedRequest = route.request();
      const pathname = new URL(interceptedRequest.url()).pathname;
      const mock = (ui.api_mocks || []).find(
        (item) => (item.method || 'GET').toUpperCase() === interceptedRequest.method() && (item.path === pathname || item.path === '*'),
      );
      if (mock) {
        return route.fulfill({
          status: mock.status || 200,
          contentType: 'application/json',
          body: JSON.stringify(mock.body ?? {}),
        });
      }
      if (interceptedRequest.method() === 'GET') {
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
      await page
        .waitForFunction(() => (document.querySelector('#root')?.innerHTML || '').trim().length > 0, {
          timeout: 3000,
        })
        .catch(() => {});
      const root = await page.locator('#root').innerHTML().catch(() => '');
      if (!root.trim()) throw new Error(`La ruta ${route} renderizó #root vacío`);
    }
    for (const flow of ui.flows || []) {
      const before = mutations.length;
      const beforeRejections = clientRejections.length;
      activeFlowPageErrors = [];
      await runFlow(page, flow, baseUrl, activeFlowPageErrors, waitForPendingApi);
      const flowMutations = mutations.slice(before);
      const flowRejections = clientRejections.slice(beforeRejections);
      const businessMutations = flowMutations.filter((item) => !isAuthPath(item.path));
      const isNegativeFlow = /(?:invalido|invalid|denegad|denied|bloquead|rechaz|error|duplicad|forbidden|unauthorized|sin-permiso)/i.test(
        String(flow.id || ''),
      );
      if (realApi && flow.read_only && businessMutations.length > 0) {
        throw new Error(
          `Flujo E2E '${flow.id}' está marcado "read_only": true pero ejecutó ` +
            `${businessMutations.length} mutación(es) de negocio. ` +
            'No ocultes operaciones bajo un flujo de consulta.',
        );
      }
      if (
        realApi &&
        !flow.read_only &&
        flowMutations.length === 0 &&
        !(isNegativeFlow && flowRejections.length > 0)
      ) {
        throw new Error(
          `Flujo E2E '${flow.id}' no ejecutó una mutación real ` +
            '(POST/PATCH/PUT/DELETE). Si es solo consulta, declara "read_only": true; ' +
            'no simules éxito con placeholders.',
        );
      }
    }
    console.log(
      `E2E OK (${realApi ? 'real' : 'mock'}): ${routes.length} rutas, ` +
        `${(ui.flows || []).length} flujos, ${mutations.length} mutaciones reales`,
    );
  } finally {
    await waitForPendingApi(2500);
    await browser.close();
    server.stop();
  }
}

main().catch((err) => {
  console.error('E2E FAILED:', err?.stack || err);
  process.exit(1);
});
