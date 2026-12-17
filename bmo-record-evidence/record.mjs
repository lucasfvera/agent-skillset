#!/usr/bin/env node
// Runs one side of a bmo-record-evidence scenario: a video (and any stills) plus a verdict file.
// Usage: node record.mjs --scenario <file.json> --side before|after --out <dir> [--base-url <url>] [--video off] [--channel chrome]
//        node record.mjs --check [--out <dir>] [--base-url <url>] [--scenario <file.json>]
// Run it from the checkout under test: Playwright resolves from there first, then from global installs.
import { createRequire } from 'node:module';
import { spawnSync } from 'node:child_process';
import { readFileSync, writeFileSync, renameSync, mkdirSync, rmSync, existsSync, accessSync, constants } from 'node:fs';
import { dirname, resolve, join, basename } from 'node:path';

const argv = process.argv.slice(2);
const args = {};
for (let i = 0; i < argv.length; i++) {
  const key = argv[i].replace(/^--/, '');
  const next = argv[i + 1];
  if (next === undefined || next.startsWith('--')) args[key] = true;
  else (args[key] = next), i++;
}
function fail(msg, code = 1) {
  console.error(`record.mjs: ${msg}`);
  process.exit(code);
}

// Finds a binary on PATH, then in the usual Homebrew folders (a shell started before an install may miss them).
function which(name) {
  const r = spawnSync('sh', ['-c', `command -v ${name}`], { encoding: 'utf8' });
  if (r.status === 0 && r.stdout.trim()) return r.stdout.trim();
  return ['/opt/homebrew/bin', '/usr/local/bin'].map((d) => join(d, name)).find((f) => existsSync(f)) ?? null;
}

function findPlaywright() {
  const bases = [join(process.cwd(), 'noop.js'), import.meta.url];
  const globalRoot = spawnSync('npm', ['root', '-g'], { encoding: 'utf8' }).stdout?.trim();
  if (globalRoot) bases.push(join(globalRoot, 'noop.js'));
  for (const base of bases) {
    for (const name of ['playwright', 'playwright-core', '@playwright/test']) {
      try {
        return createRequire(base)(name);
      } catch {}
    }
  }
  return null;
}
function loadPlaywright() {
  // Exit 3 = capture tool unavailable; the skill records "Skipped" and suggests an install.
  return findPlaywright() ?? fail('Playwright not found in this checkout or globally', 3);
}

// Preflight: reports every piece the run and the PR upload need, with what happens when one is missing.
// It never fails the caller: it always exits 0 and ends with `recording: ready`, `blocked` (fixable now), or `skipped`.
async function preflight() {
  const lines = [];
  let toolMissing = false;
  let runBlocked = false;
  // kind: 'tool' (missing → Skipped), 'run' (missing → fix it, then run), 'degrade' (missing → a fallback, run anyway).
  const report = (ok, item, ifMissing, kind = 'degrade') => {
    if (!ok && kind === 'tool') toolMissing = true;
    if (!ok && kind === 'run') runBlocked = true;
    lines.push(`${ok ? 'ok     ' : 'missing'} ${item}${ok ? '' : ` — ${ifMissing}`}`);
  };
  const pw = findPlaywright();
  report(pw, 'Playwright', 'recording is Skipped; suggest agent-browser, or `npm i -D playwright && npx playwright install chromium ffmpeg`', 'tool');
  if (pw && !args.channel) {
    let exe = null;
    try {
      exe = pw.chromium.executablePath();
    } catch {}
    report(exe && existsSync(exe), 'Chromium for Playwright', 'recording is Skipped; run `npx playwright install chromium`', 'tool');
  }
  report(which('ffmpeg'), 'ffmpeg', 'videos stay .webm (GitHub may not play them inline)');
  const gh = which('gh');
  let upload = null;
  if (gh) {
    const authed = spawnSync(gh, ['auth', 'status'], { encoding: 'utf8' }).status === 0;
    const attach = (spawnSync(gh, ['pr', 'create', '--help'], { encoding: 'utf8' }).stdout ?? '').includes('--attach');
    const image = (spawnSync(gh, ['extension', 'list'], { encoding: 'utf8' }).stdout ?? '').includes('gh-image');
    if (authed && attach) upload = 'gh --attach';
    else if (authed && image) upload = 'gh image';
  }
  report(upload, `PR upload path${upload ? ` (${upload})` : ''}`, 'media stays in the output folder; the PR gets a Skipped line (see bmo-pr/attach-media.md)');
  if (args.out && args.out !== true) {
    let writable = false;
    try {
      mkdirSync(resolve(args.out), { recursive: true });
      accessSync(resolve(args.out), constants.W_OK);
      writable = true;
    } catch {}
    report(writable, `output folder ${resolve(args.out)}`, 'pick another --out or set BMO_EVIDENCE_DIR', 'run');
  }
  if (args['base-url'] && args['base-url'] !== true) {
    let up = false;
    try {
      up = (await fetch(args['base-url'], { signal: AbortSignal.timeout(15000) })).status < 500;
    } catch {}
    report(up, `app at ${args['base-url']}`, 'browser steps will fail; start the app first', 'run');
  }
  if (args.scenario && args.scenario !== true) {
    const names = JSON.parse(readFileSync(resolve(args.scenario), 'utf8')).secrets ?? [];
    const absent = names.filter((n) => !process.env[n]);
    report(!absent.length, `secrets (${names.length})`, `the run stops with exit 4; set ${absent.join(', ')}`, 'run');
  }
  const verdict = toolMissing ? 'skipped' : runBlocked ? 'blocked' : 'ready';
  console.log([...lines, `recording: ${verdict}`].join('\n'));
  process.exit(0);
}

if (args.check) await preflight();
for (const k of ['scenario', 'side', 'out']) if (!args[k]) fail(`missing --${k}`);
const started = Date.now();

const scenarioPath = resolve(args.scenario);
const scenarioDir = dirname(scenarioPath);
const scenario = JSON.parse(readFileSync(scenarioPath, 'utf8'));
const out = resolve(args.out);
const side = args.side;
const recordVideo = args.video !== 'off';
mkdirSync(out, { recursive: true });

// Secrets come only from the environment; every secret value is masked wherever it would be shown.
const secretNames = scenario.secrets ?? [];
const missing = secretNames.filter((n) => !process.env[n]);
if (missing.length) fail(`missing secret env vars: ${missing.join(', ')}`, 4);
const secretValues = secretNames.map((n) => process.env[n]).filter((v) => v.length >= 4);
const maskPatterns = [/eyJ[\w-]+\.[\w-]+\.[\w-]*/g, ...(scenario.mask ?? []).map((p) => new RegExp(p, 'g'))];
// Signed URLs (storage downloads, presigned uploads) work for anyone holding them: keep the path, drop the query.
const signedUrl = /(https?:\/\/[^\s"'?\\]+)\?[^\s"'\\]*?(?:signature|token|x-amz-|x-goog-|googleaccessid|expires)[^\s"'\\]*/gi;
const mask = (input) => {
  let s = typeof input === 'string' ? input : JSON.stringify(input) ?? '';
  for (const v of secretValues) s = s.split(v).join('•••');
  for (const p of maskPatterns) s = s.replace(p, '•••');
  return s.replace(signedUrl, '$1?•••');
};

const sh = (cmd) => {
  const r = spawnSync(cmd, { shell: true, cwd: scenarioDir, encoding: 'utf8', env: process.env });
  return { code: r.status, stdout: (r.stdout ?? '').trim(), stderr: (r.stderr ?? '').trim() };
};
for (const cmd of [].concat(scenario.setup ?? [])) {
  const r = sh(cmd);
  if (r.code !== 0) fail(`setup failed (${r.code}): ${mask(cmd)}\n${mask(r.stderr)}`);
}

const check = (expr, scope) => {
  if (!expr) return undefined;
  try {
    return Boolean(new Function(...Object.keys(scope), `return (${expr});`)(...Object.values(scope)));
  } catch {
    return false;
  }
};
const asRows = (text) => {
  try {
    const v = JSON.parse(text);
    if (Array.isArray(v) && v.every((r) => r && typeof r === 'object' && !Array.isArray(r))) return v;
  } catch {}
  return undefined;
};

const { chromium } = loadPlaywright();
// The app keeps `viewport`; the panel gets its own column to the right, so it never covers the app.
// Sized so a GitHub player (~900px wide) still shows the captions at a readable size.
const appViewport = scenario.viewport ?? { width: 1280, height: 800 };
const PANEL = 560;
const viewport = { width: appViewport.width + PANEL, height: appViewport.height };

const panel = [];
const results = [];
const stills = [];
const captured = {};
const blocks = [];
let caption = '';
const add = (entry) => {
  panel.push(entry);
  if (entry.ok !== undefined) results.push({ step: entry.label, ok: entry.ok });
};
const url = (path) => {
  if (!args['base-url']) throw new Error('a browser step needs --base-url');
  return new URL(path, args['base-url']).href;
};
const matches = (req, m = {}) =>
  (!m.method || req.method() === m.method.toUpperCase()) &&
  (!m.urlIncludes || req.url().includes(m.urlIncludes)) &&
  (!m.header || req.headers()[m.header.toLowerCase()] !== undefined) &&
  (!m.bodyIncludes || (req.postData() ?? '').includes(m.bodyIncludes));

// `block` steps: attach HTTP routing and (only when a `ws` block is used) WebSocket routing per page.
const httpRouted = new WeakSet();
const wsRouted = new WeakSet();
const openSockets = new Set();
const matchesWsUrl = (ws, x) => x.ws && (!x.urlIncludes || ws.url().includes(x.urlIncludes));
async function ensureRoutes(page, { http = true, ws = false } = {}) {
  if (http && !httpRouted.has(page)) {
    httpRouted.add(page);
    await page.route('**/*', (route) => {
      const b = blocks.find((x) => !x.ws && matches(route.request(), x));
      if (!b) return route.fallback();
      return b.status
        ? route.fulfill({
            status: b.status,
            body: b.body == null ? '' : typeof b.body === 'string' ? b.body : JSON.stringify(b.body),
            contentType: b.contentType ?? 'application/json',
          })
        : route.abort('failed');
    });
  }
  if (ws && !wsRouted.has(page)) {
    if (!page.routeWebSocket) throw new Error('WebSocket block requires Playwright 1.48+ (page.routeWebSocket unavailable)');
    wsRouted.add(page);
    await page.routeWebSocket(
      () => true,
      (sock) => {
        if (blocks.some((x) => matchesWsUrl(sock, x) && !x.messageIncludes)) {
          return sock.close({ code: 1011, reason: 'blocked by evidence scenario' });
        }
        openSockets.add(sock);
        // Pass every frame through, except client messages a block matches: answer those with `reply` ($id = the message's id) or drop them.
        const server = sock.connectToServer();
        sock.onClose((code, reason) => {
          openSockets.delete(sock);
          Promise.resolve(server.close({ code, reason })).catch(() => {});
        });
        server.onClose((code, reason) => {
          openSockets.delete(sock);
          Promise.resolve(sock.close({ code, reason })).catch(() => {});
        });
        server.onMessage((m) => sock.send(m));
        sock.onMessage((m) => {
          if (blocks.some((x) => matchesWsUrl(sock, x) && !x.messageIncludes)) {
            openSockets.delete(sock);
            return sock.close({ code: 1011, reason: 'blocked by evidence scenario' });
          }
          const text = String(m);
          const b = blocks.find((x) => matchesWsUrl(sock, x) && x.messageIncludes && text.includes(x.messageIncludes));
          if (!b) return server.send(m);
          if (b.reply == null) return;
          let id = '';
          try {
            id = JSON.parse(text).id ?? '';
          } catch {}
          const raw = typeof b.reply === 'string' ? b.reply : JSON.stringify(b.reply);
          sock.send(raw.replaceAll('$id', () => String(id)));
        });
      },
    );
  }
}

async function runStep(page, step, add) {
  const labelled = (fallback) => step.label ?? fallback;
  if (step.note) {
    caption = step.note;
    add({ kind: 'note', label: step.note });
  } else if (step.goto) {
    await page.goto(url(step.goto), { waitUntil: 'networkidle' });
    add({ kind: 'goto', label: labelled(step.goto) });
  } else if (step.fill) {
    const value = step.secret ? process.env[step.secret] : step.value;
    if (step.secret && !secretNames.includes(step.secret)) throw new Error(`secret ${step.secret} is not declared in "secrets"`);
    await page.fill(step.fill, value ?? '');
    add({ kind: 'fill', label: labelled(`${step.fill} = ${step.secret ? '•••' : mask(value)}`) });
  } else if (step.block) {
    await ensureRoutes(page, { http: !step.block.ws, ws: Boolean(step.block.ws) });
    blocks.push(step.block);
    if (step.block.ws && !step.block.messageIncludes) {
      for (const sock of [...openSockets]) {
        if (matchesWsUrl(sock, step.block)) {
          openSockets.delete(sock);
          await Promise.resolve(sock.close({ code: 1011, reason: 'blocked by evidence scenario' })).catch(() => {});
        }
      }
    }
    add({ kind: 'block', label: labelled(`${step.block.ws ? 'WebSocket' : step.block.method ?? 'any'} ${step.block.urlIncludes ?? '*'} → ${step.block.ws ? 'closed' : step.block.status ?? 'network error'}`) });
  } else if (step.unblock) {
    blocks.length = 0;
    add({ kind: 'block', label: labelled('requests flow again') });
  } else if (step.capture) {
    // DevTools "Copy as fetch": save the next request that matches, triggered by an optional click.
    const pending = page.waitForRequest((r) => matches(r, step.match));
    if (step.click) await page.click(step.click);
    const r = await pending;
    captured[step.capture] = { url: r.url(), method: r.method(), headers: r.headers(), body: r.postData() };
    add({ kind: 'capture', label: labelled(`${step.capture} ${r.method()} ${new URL(r.url()).pathname}`), detail: mask((r.postData() ?? '').slice(0, 400)) });
  } else if (step.click) {
    await page.click(step.click);
    if (step.waitFor) await page.waitForURL((u) => u.href.includes(step.waitFor));
    else await page.waitForLoadState('networkidle').catch(() => {});
    add({ kind: 'click', label: labelled(step.click) });
  } else if (step.until) {
    // Real waiting for the app (an error screen after retries, a toast). `pauseMs` is only reading time on the video.
    await page.waitForSelector(step.until, { timeout: step.timeout ?? 15000 });
    add({ kind: 'wait', label: labelled(step.until) });
  } else if (step.press) {
    await (step.on ? page.press(step.on, step.press) : page.keyboard.press(step.press));
    add({ kind: 'press', label: labelled(step.press) });
  } else if (step.screenshot) {
    await page.evaluate(() => ['__evidence', '__caption'].forEach((id) => document.getElementById(id)?.remove()));
    const file = join(out, `${step.screenshot}-${side}.png`);
    await page.screenshot({ path: file, fullPage: Boolean(step.fullPage), clip: step.fullPage ? undefined : { x: 0, y: 0, ...appViewport } });
    stills.push(file);
    add({ kind: 'screenshot', label: labelled(step.screenshot) });
  } else if (step.replay) {
    // Console paste: re-send a captured request from inside the page with one field changed.
    const c = captured[step.replay];
    if (!c) throw new Error(`replay of uncaptured request ${step.replay}`);
    let body = c.body;
    try {
      body = JSON.parse(c.body);
    } catch {}
    if (step.edit) body = new Function('body', `${step.edit}; return body;`)(body);
    const sent = typeof body === 'string' ? body : JSON.stringify(body);
    const { status, text } = await page.evaluate(
      async ({ url, method, headers, body }) => {
        const res = await fetch(url, { method, headers, body });
        return { status: res.status, text: await res.text() };
      },
      { url: c.url, method: c.method, headers: c.headers, body: sent },
    );
    add({
      kind: 'console',
      label: labelled(`replay ${step.replay}`) + ` → ${status}`,
      detail: `body: ${mask(sent.slice(0, 300))}\nresponse: ${mask(text.slice(0, 400))}`,
      ok: check(step.assert, { status, text }),
    });
  } else if (step.eval) {
    const value = await page.evaluate(step.eval);
    add({ kind: 'console', label: labelled(mask(step.eval)), detail: mask(value ?? 'undefined'), ok: check(step.assert, { value }) });
  } else if (step.run) {
    // Any command: a DB query, a CLI, curl, a log tail. JSON-array output renders as a table.
    const r = sh(step.run);
    const rows = asRows(r.stdout);
    add({
      kind: 'run',
      label: labelled(mask(step.run)),
      rows,
      detail: rows ? undefined : mask([r.stdout, r.stderr].filter(Boolean).join('\n').slice(0, 1500) || `(exit ${r.code})`),
      ok: check(step.assert, { code: r.code, stdout: r.stdout, stderr: r.stderr, rows }),
    });
  } else throw new Error(`unknown step: ${JSON.stringify(step)}`);
  if (step.waitMs) await page.waitForTimeout(step.waitMs);
}

const runTeardown = () => {
  for (const cmd of [].concat(scenario.teardown ?? [])) sh(cmd);
};
const browser = await chromium.launch({ channel: args.channel });

// A fixed browser clock reaches date-driven UI (holiday notices, deadlines) whatever day the run happens.
const clockOptions = scenario.clock?.timezoneId ? { timezoneId: scenario.clock.timezoneId } : {};
async function newClockedContext(options) {
  let ctx;
  try {
    ctx = await browser.newContext({ ...clockOptions, ...options });
    if (scenario.clock?.fixedTime) {
      if (!ctx.clock) throw new Error('scenario.clock needs Playwright 1.45 or newer');
      await ctx.clock.setFixedTime(scenario.clock.fixedTime);
    }
    return ctx;
  } catch (e) {
    await ctx?.close().catch(() => {});
    await browser.close().catch(() => {});
    runTeardown();
    fail(mask(String(e.message ?? e)).split('\n')[0]);
  }
}

// `login` steps and `warmup` paths run off camera, so the video opens on the page that matters.
let storageState;
if (scenario.login?.length || scenario.warmup?.length) {
  const offCamera = await newClockedContext({ viewport: appViewport });
  const p = await offCamera.newPage();
  try {
    for (const step of scenario.login ?? []) await runStep(p, step, () => {});
    for (const path of scenario.warmup ?? []) await p.goto(url(path), { waitUntil: 'networkidle' });
    storageState = await offCamera.storageState({ indexedDB: true }).catch(() => offCamera.storageState());
  } catch (e) {
    await offCamera.close().catch(() => {});
    await browser.close().catch(() => {});
    runTeardown();
    fail(`login/warmup failed: ${mask(String(e.message ?? e)).split('\n')[0]}`);
  }
  await offCamera.close();
  caption = '';
}
const context = await newClockedContext({
  viewport,
  storageState,
  ...(recordVideo ? { recordVideo: { dir: out, size: viewport } } : {}),
});
const page = await context.newPage();
// Routes go on before the first page load, so a later `block` also reaches sockets the page opens early.
// Only attach WebSocket routing when the scenario actually uses a `ws` block, so HTTP-only blocks don't proxy HMR sockets.
const hasHttpBlock = scenario.steps.some((st) => st.block && !st.block.ws);
const hasWsBlock = scenario.steps.some((st) => st.block?.ws);
if (hasHttpBlock || (hasWsBlock && page.routeWebSocket)) {
  await ensureRoutes(page, { http: hasHttpBlock, ws: hasWsBlock && Boolean(page.routeWebSocket) });
}
// A blank stage keeps the run on video when a scenario has no browser steps (CLI, API, data changes).
await page.setContent('<!doctype html><html><body style="margin:0;background:#161b22"></body></html>');
const videoStart = Date.now();
// Paced in post: steps run back to back and each step's reading time becomes a frozen frame when the video is encoded.
// Same video, less waiting. Without ffmpeg the run waits in real time instead; without video it doesn't wait at all.
const ffmpeg = which('ffmpeg');
const postPace = recordVideo && Boolean(ffmpeg);
const holds = [];
const hold = async (ms) => {
  if (!recordVideo || ms <= 0) return;
  if (!postPace) return page.waitForTimeout(ms);
  await page.waitForTimeout(150); // let the panel paint before the freeze point
  holds.push({ at: (Date.now() - videoStart) / 1000, sec: ms / 1000 });
};

// The panel and the caption are redrawn after every step so they survive navigations. The panel goes full width on the blank stage.
// The caption repeats the latest note and the latest check in large type, since the panel is small in a PR's player.
const render = () =>
  page
    .evaluate(
      ({ entries, title, side, appWidth, caption }) => {
        const esc = (s) => String(s ?? '').replace(/[&<>]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;' })[c]);
        const badge = (ok) =>
          ok === undefined ? '' : ok ? ' <b style="color:#3fb950">PASS</b>' : ' <b style="color:#f85149">FAIL</b>';
        const node = (id) => {
          let el = document.getElementById(id);
          if (!el) {
            el = document.createElement('div');
            el.id = id;
            document.documentElement.appendChild(el);
          }
          return el;
        };
        const el = node('__evidence');
        const stage = location.href === 'about:blank';
        if (!stage) document.documentElement.style.setProperty('width', `${appWidth}px`);
        el.style.cssText = `pointer-events:none;position:fixed;top:0;right:0;width:${stage ? '100vw' : `calc(100vw - ${appWidth}px)`};height:100vh;overflow:auto;z-index:2147483647;background:#0d1117;border-left:1px solid #30363d;color:#e6edf3;font:15px/1.45 ui-monospace,monospace;padding:14px;box-sizing:border-box`;
        const cell = 'border:1px solid #30363d;padding:2px 6px;text-align:left;color:#e6edf3;font:inherit';
        el.innerHTML =
          `<div style="font-size:18px;font-weight:bold">${esc(title)} · <span style="color:${side === 'before' ? '#d29922' : '#58a6ff'}">${side.toUpperCase()}</span></div>` +
          entries
            .map((e) => {
              const head = `<div style="margin-top:12px;color:#8b949e">${esc(e.kind)} · ${esc(e.label)}${badge(e.ok)}</div>`;
              if (e.rows) {
                const cols = [...new Set(e.rows.flatMap((r) => Object.keys(r)))];
                if (!cols.length) return `${head}<div>(no rows)</div>`;
                return `${head}<table style="border-collapse:collapse;margin-top:4px"><tr>${cols.map((c) => `<th style="${cell}">${esc(c)}</th>`).join('')}</tr>${e.rows.map((r) => `<tr>${cols.map((c) => `<td style="${cell}">${esc(typeof r[c] === 'object' ? JSON.stringify(r[c]) : r[c])}</td>`).join('')}</tr>`).join('')}</table>`;
              }
              return `${head}${e.detail ? `<pre style="white-space:pre-wrap;word-break:break-all;margin:4px 0">${esc(e.detail)}</pre>` : ''}`;
            })
            .join('');
        el.scrollTop = el.scrollHeight;
        const last = entries.at(-1);
        const lastCheck = last && last.ok !== undefined ? last : null;
        const lines = [caption && esc(caption), lastCheck && `${lastCheck.ok ? '✓' : '✗'} ${esc(lastCheck.label)}${badge(lastCheck.ok)}`].filter(Boolean);
        const cap = node('__caption');
        cap.style.cssText = `pointer-events:none;position:fixed;left:0;bottom:0;width:${stage ? 0 : appWidth}px;z-index:2147483647;background:rgba(13,17,23,.9);color:#fff;font:600 24px/1.35 system-ui,sans-serif;padding:${lines.length && !stage ? '12px 20px' : '0'};box-sizing:border-box`;
        cap.innerHTML = stage ? '' : lines.map((l) => `<div>${l}</div>`).join('');
      },
      { entries: panel, title: scenario.title, side, appWidth: appViewport.width, caption },
    )
    .catch(() => {});

let aborted = null;
for (const step of scenario.steps) {
  try {
    await runStep(page, step, add);
  } catch (e) {
    // A broken step still yields a video and a verdict file, so the failure can be reviewed.
    aborted = { step: JSON.parse(mask(JSON.stringify(step))), error: mask(String(e.message ?? e)).split('\n')[0] };
    add({ kind: 'error', label: aborted.error, ok: false });
  }
  await render();
  await hold(aborted ? 3000 : step.pauseMs ?? 1200);
  if (aborted) break;
}

// End card: every check in large type, so the verdict is the last thing a viewer sees.
await page
  .evaluate(
    ({ title, side, checks }) => {
      const esc = (s) => String(s ?? '').replace(/[&<>]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;' })[c]);
      const card = document.createElement('div');
      card.style.cssText = 'position:fixed;inset:0;z-index:2147483647;background:#0d1117;color:#e6edf3;font:600 26px/1.5 system-ui,sans-serif;padding:48px 64px;box-sizing:border-box;overflow:hidden';
      const passed = checks.filter((c) => c.ok).length;
      card.innerHTML =
        `<div style="font-size:32px">${esc(title)} · <span style="color:${side === 'before' ? '#d29922' : '#58a6ff'}">${side.toUpperCase()}</span></div>` +
        `<div style="margin:12px 0 24px;color:#8b949e">${passed} of ${checks.length} checks passed</div>` +
        checks.map((c) => `<div><span style="color:${c.ok ? '#3fb950' : '#f85149'}">${c.ok ? '✓ PASS' : '✗ FAIL'}</span> ${esc(c.step)}</div>`).join('');
      document.documentElement.appendChild(card);
    },
    { title: scenario.title, side, checks: results },
  )
  .catch(() => {});
await hold(results.length ? 3500 : 2000);
if (postPace) await page.waitForTimeout(150); // keep WebM duration past the final hold timestamp
const recordMs = Date.now() - started;

const video = recordVideo ? page.video() : null;
await context.close();
await browser.close();
let videoFile = null;
let postPaced = false;
if (video) {
  const webm = join(out, `${side}.webm`);
  rmSync(webm, { force: true });
  renameSync(await video.path(), webm);
  videoFile = webm;
  // MP4 plays inline on GitHub; keep the .webm only when the conversion is not possible.
  if (ffmpeg) {
    const mp4 = join(out, `${side}.mp4`);
    // Each segment ends at a hold point and freezes its last frame for the hold's length.
    const even = 'scale=trunc(iw/2)*2:trunc(ih/2)*2';
    const cuts = [0, ...holds.map((h) => h.at)];
    const parts = holds.map((h, i) => `[0:v]trim=start=${cuts[i]}:end=${h.at},setpts=PTS-STARTPTS,tpad=stop_mode=clone:stop_duration=${h.sec}[v${i}]`);
    parts.push(`[0:v]trim=start=${cuts.at(-1)},setpts=PTS-STARTPTS[v${holds.length}]`);
    const graph = `${parts.join(';')};${parts.map((_, i) => `[v${i}]`).join('')}concat=n=${parts.length}:v=1:a=0,fps=25,${even}[out]`;
    const encode = ['-c:v', 'libx264', '-preset', 'veryfast', '-pix_fmt', 'yuv420p', '-movflags', '+faststart', mp4];
    const filterArgs = holds.length ? ['-filter_complex', graph, '-map', '[out]'] : ['-vf', even];
    const r = spawnSync(ffmpeg, ['-loglevel', 'error', '-y', '-i', webm, ...filterArgs, ...encode], { encoding: 'utf8' });
    if (r.status === 0) {
      rmSync(webm);
      videoFile = mp4;
      postPaced = postPace;
    } else {
      console.error(`record.mjs: ffmpeg exited ${r.status ?? 'signal'}; keeping ${webm}${r.stderr?.trim() ? `\n${r.stderr.trim()}` : ''}`);
    }
  }
}
const timing = { recordMs, encodeMs: Date.now() - started - recordMs, postPaced };
runTeardown();

const summary = { side, passed: results.filter((r) => r.ok).length, total: results.length, aborted, results, video: videoFile, stills, timing };
writeFileSync(join(out, `${side}.json`), JSON.stringify(summary, null, 2));

// index.html: both sides next to each other, rebuilt after every run from whatever <side>.json files exist.
const esc = (s) => String(s ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]);
const column = (name) => {
  const f = join(out, `${name}.json`);
  if (!existsSync(f)) return `<section><h2>${name}</h2><p class="muted">Not recorded.</p></section>`;
  const s = JSON.parse(readFileSync(f, 'utf8'));
  const media = s.video ? `<video src="${esc(basename(s.video))}" controls muted playsinline></video>` : '';
  const shots = (s.stills ?? []).map((p) => `<img src="${esc(basename(p))}" alt="${esc(basename(p))}">`).join('');
  const rows = s.results.map((r) => `<li class="${r.ok ? 'pass' : 'fail'}">${r.ok ? 'PASS' : 'FAIL'} · ${esc(r.step)}</li>`).join('');
  const verdict = s.aborted ? `Aborted: ${esc(s.aborted.error)}` : `${s.passed} of ${s.total} assertions passed`;
  return `<section><h2>${name}</h2><p>${verdict}</p>${media}${shots}<ul>${rows}</ul></section>`;
};
writeFileSync(
  join(out, 'index.html'),
  `<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>${esc(scenario.title)}</title>
<style>:root{color-scheme:light dark}body{margin:0;padding:16px;font:14px/1.5 system-ui,sans-serif;background:Canvas;color:CanvasText}
main{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,520px),1fr));gap:16px}video,img{width:100%;border:1px solid #8884;border-radius:6px;margin-bottom:8px}
ul{padding-left:0;list-style:none}.pass{color:#1a7f37}.fail{color:#cf222e}.muted{opacity:.6}h2{text-transform:capitalize;margin:0 0 4px}</style>
<h1>${esc(scenario.title)}</h1><main>${column('before')}${column('after')}</main>`,
);
console.log(`${side}: ${aborted ? `ABORTED at ${aborted.error} · ` : ''}${summary.passed}/${summary.total} assertions passed${videoFile ? ` · ${videoFile}` : ''}${stills.length ? ` · ${stills.length} still(s)` : ''} · ${join(out, 'index.html')}`);
