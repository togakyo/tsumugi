// Headless Chrome driver for the tsumugi dashboard, over the DevTools protocol (Node >= 22: built-in WebSocket).
// Reads one command per line on stdin; lines starting with '#' are ignored. Exits non-zero on the first failure.
//   node browser.mjs <shots-dir> <<'EOF'
//   open $SB/dash-all.log            navigate to the URL in a dashboard log (token never printed)
//   nav <url>
//   wait-text <selector> <text>      wait up to 10 s until the element's visible text contains <text>
//   click-text <selector> <text>     click the first matching element whose text contains <text>
//   select <selector> <value>        set a <select> and fire 'change' (e.g. select #language en)
//                                    (these three take a selector without spaces: '#projects>button.row')
//   text <selector>                  print the element's visible text ('' while it is hidden)
//   classes <selector>               print the class names of every match
//   eval <js>                        print the value of a JS expression
//   shot <name>                      full-page PNG to <shots-dir>/<name>.png
//   errors                           print console errors and uncaught exceptions; fail if there are any
//   dialogs accept|dismiss           answer confirm()/alert() dialogs (default: accept); each is printed
//   EOF
// CHROME overrides the browser binary (default: Google Chrome on macOS).
import { spawn } from 'node:child_process';
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { createInterface } from 'node:readline';

const shots = process.argv[2] || 'shots';
mkdirSync(shots, { recursive: true });
const chromePath = process.env.CHROME || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const profile = mkdtempSync(join(tmpdir(), 'tsumugi-chrome-'));  // never the user's own profile
const chrome = spawn(chromePath, ['--headless=new', '--remote-debugging-port=0', `--user-data-dir=${profile}`,
  '--no-first-run', '--no-default-browser-check', '--window-size=1400,1000', 'about:blank'], { stdio: 'ignore' });
const sleep = ms => new Promise(r => setTimeout(r, ms));
let ws;
function finish(code) {
  try { ws?.close(); } catch {}
  chrome.kill();
  setTimeout(() => { rmSync(profile, { recursive: true, force: true }); process.exit(code); }, 300);
}

let port;
for (let i = 0; i < 100 && !port; i++) {
  await sleep(100);
  const file = join(profile, 'DevToolsActivePort');
  if (existsSync(file)) port = readFileSync(file, 'utf8').split('\n')[0];
}
if (!port) { console.error(`Chrome did not start: ${chromePath}`); finish(1); }
const target = (await (await fetch(`http://127.0.0.1:${port}/json/list`)).json()).find(t => t.type === 'page');
ws = new WebSocket(target.webSocketDebuggerUrl);
await new Promise(r => ws.addEventListener('open', r, { once: true }));
let id = 0; const pending = new Map(); const errors = []; let dialogAnswer = true;
ws.addEventListener('message', ({ data }) => {
  const m = JSON.parse(data);
  if (m.id && pending.has(m.id)) { pending.get(m.id)(m); pending.delete(m.id); }
  if (m.method === 'Runtime.exceptionThrown') errors.push(m.params.exceptionDetails.exception?.description || m.params.exceptionDetails.text);
  if (m.method === 'Runtime.consoleAPICalled' && m.params.type === 'error') errors.push(m.params.args.map(a => a.value ?? a.description).join(' '));
  if (m.method === 'Log.entryAdded' && m.params.entry.level === 'error') errors.push(m.params.entry.text);
  if (m.method === 'Page.javascriptDialogOpening') {  // the page is blocked until the dialog is answered
    console.log(`dialog ${m.params.type} (${dialogAnswer ? 'accepted' : 'dismissed'}): ${m.params.message.replace(/\n/g, ' / ')}`);
    ws.send(JSON.stringify({ id: ++id, method: 'Page.handleJavaScriptDialog', params: { accept: dialogAnswer } }));
  }
});
const send = (method, params = {}) => new Promise((resolve, reject) => {
  const i = ++id;
  pending.set(i, m => m.error ? reject(new Error(`${method}: ${m.error.message}`)) : resolve(m.result));
  ws.send(JSON.stringify({ id: i, method, params }));
});
async function evaluate(expression) {
  const r = await send('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true });
  if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text);
  return r.result.value;
}
const q = s => JSON.stringify(s);
// Hidden elements report textContent without line breaks; checking offsetParent keeps waits on what is shown.
const visibleText = sel => `(()=>{const n=document.querySelector(${q(sel)});return n&&n.offsetParent!==null?n.innerText:''})()`;
async function waitText(sel, text) {
  for (let i = 0; i < 100; i++) { if ((await evaluate(visibleText(sel))).includes(text)) return; await sleep(100); }
  throw new Error(`timed out: ${sel} never showed ${q(text)}; it shows ${q((await evaluate(visibleText(sel))).slice(0, 300))}`);
}
async function navigate(url) {
  await send('Page.navigate', { url });
  for (let i = 0; i < 100; i++) { if (await evaluate('document.readyState') === 'complete') return; await sleep(100); }
}

await send('Page.enable'); await send('Runtime.enable'); await send('Log.enable');
await send('Emulation.setDeviceMetricsOverride', { width: 1400, height: 1000, deviceScaleFactor: 1, mobile: false });

const commands = {
  async open(log) {
    const url = readFileSync(log, 'utf8').match(/http:\/\/127\.0\.0\.1:\d+\/#\S+/)?.[0];
    if (!url) throw new Error(`no dashboard URL in ${log}`);
    await navigate(url);
    console.log(`opened ${url.replace(/#.*/, '#<token>')}`);
  },
  nav: navigate,
  'wait-text': waitText,
  async 'click-text'(sel, text) {
    const ok = await evaluate(`(()=>{const n=[...document.querySelectorAll(${q(sel)})].find(e=>e.innerText.includes(${q(text)}));if(n)n.click();return !!n})()`);
    if (!ok) throw new Error(`no ${sel} containing ${q(text)}`);
  },
  async select(sel, value) {
    const ok = await evaluate(`(()=>{const s=document.querySelector(${q(sel)});if(!s)return false;s.value=${q(value)};s.dispatchEvent(new Event('change'));return true})()`);
    if (!ok) throw new Error(`no ${sel}`);
  },
  async text(sel) { console.log(await evaluate(visibleText(sel))); },
  async classes(sel) { console.log(await evaluate(`[...document.querySelectorAll(${q(sel)})].map(n=>n.className||'-').join(' ')`)); },
  async eval(js) { console.log(JSON.stringify(await evaluate(js))); },
  async shot(name) {
    const { cssContentSize: { width, height } } = await send('Page.getLayoutMetrics');
    const r = await send('Page.captureScreenshot', { format: 'png', captureBeyondViewport: true, clip: { x: 0, y: 0, width, height, scale: 1 } });
    const file = join(shots, `${name}.png`);
    writeFileSync(file, Buffer.from(r.data, 'base64'));
    console.log(`screenshot ${file}`);
  },
  async viewport(size) {
    const [width, height] = size.split('x').map(Number);
    if (!(width > 0 && height > 0)) throw new Error('viewport <width>x<height>, e.g. viewport 760x1000');
    await send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile: false });
  },
  async dialogs(mode) {
    if (!['accept', 'dismiss'].includes(mode)) throw new Error('dialogs accept|dismiss');
    dialogAnswer = mode === 'accept';
  },
  async errors() {
    console.log(errors.length ? errors.join('\n') : 'console errors: none');
    if (errors.length) throw new Error(`${errors.length} console error(s)`);
  },
};

let code = 0;
for await (const raw of createInterface({ input: process.stdin })) {
  const line = raw.trim();
  if (!line || line.startsWith('#')) continue;
  const [cmd, ...rest] = line.split(/\s+/);
  // Two-argument commands take a space-free selector (use '>' instead of a descendant space), then text.
  // Every other command takes the rest of the line as one argument, so its selector may contain spaces.
  const twoArgs = ['wait-text', 'click-text', 'select'].includes(cmd);
  const args = twoArgs ? [rest[0], rest.slice(1).join(' ')] : [rest.join(' ')];
  if (!commands[cmd]) { console.error(`unknown command: ${cmd}`); code = 2; break; }
  try { await commands[cmd](...args); }
  catch (e) { console.error(`FAILED ${line}\n  ${e.message}`); code = 1; break; }
}
finish(code);
