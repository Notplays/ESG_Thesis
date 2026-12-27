// Ártemis, the chat widget of esg-gpt.me (ADR 437). No dependencies.
//
// States: closed · request (no session) · link (ask for a login link) ·
// sent (request or link on its way) · chat · empty (credit used up).
// The session is an HttpOnly cookie the page never sees: /v1/access/me says
// whether there is one. Answers arrive whole after verification; only the
// progress steps stream (invariant 7).
{
const API = '/v1';
const PHASES = {
  understanding: 'Understanding the question',
  confirming: 'Checking how the question was read',
  thinking: 'Planning',
  fetching: 'Fetching World Bank data',
  clarifying: 'Preparing a question for you',
  completing: 'Completing missing data',
  verifying: 'Checking every number against the source',
  finalising: 'Writing the answer',
};
const SUGGESTIONS = [
  "What were Portugal's greenhouse gas emissions per capita in 2022?",
  'How did access to electricity change in Ethiopia between 2000 and 2022?',
  'What climate risks does the World Bank highlight for Vietnam?',
];
const MAX_HISTORY_TURNS = 6;
const MAX_HISTORY_CHARS = 6000;

const esc = s => String(s).replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));

// A small Markdown subset: the server writes bold, lists, links, code and tables.
function inline(text) {
  return esc(text)
    .replace(/`([^`]+)`/g, '<code>$1</code>')
    .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
    .replace(/(^|[\s(])_([^_]+)_(?=[\s).,;:!?]|$)/g, '$1<em>$2</em>')
    .replace(/(^|[\s(])\*([^*]+)\*(?=[\s).,;:!?]|$)/g, '$1<em>$2</em>')
    .replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>');
}
function markdown(src) {
  const lines = String(src || '').replace(/\r/g, '').split('\n');
  const out = [];
  let i = 0;
  while (i < lines.length) {
    const l = lines[i];
    if (!l.trim()) { i++; continue; }
    if (/^\s*\|.*\|\s*$/.test(l) && /^\s*\|?\s*:?-{2,}/.test(lines[i + 1] || '')) {
      const cells = r => r.trim().replace(/^\||\|$/g, '').split('|').map(c => inline(c.trim()));
      const head = cells(l);
      i += 2;
      const rows = [];
      while (i < lines.length && /^\s*\|/.test(lines[i])) rows.push(cells(lines[i++]));
      out.push('<div class="a-scroll"><table><thead><tr>' + head.map(c => `<th>${c}</th>`).join('') +
        '</tr></thead><tbody>' + rows.map(r => '<tr>' + r.map(c => `<td>${c}</td>`).join('') + '</tr>').join('') +
        '</tbody></table></div>');
      continue;
    }
    if (/^\s*([-*•]|\d+[.)])\s+/.test(l)) {
      const ordered = /^\s*\d/.test(l);
      const items = [];
      while (i < lines.length && /^\s*([-*•]|\d+[.)])\s+/.test(lines[i])) items.push(inline(lines[i++].replace(/^\s*([-*•]|\d+[.)])\s+/, '')));
      const tag = ordered ? 'ol' : 'ul';
      out.push(`<${tag}>` + items.map(t => `<li>${t}</li>`).join('') + `</${tag}>`);
      continue;
    }
    const h = l.match(/^#{1,6}\s+(.*)/);
    if (h) { out.push(`<p><strong>${inline(h[1])}</strong></p>`); i++; continue; }
    const para = [];
    while (i < lines.length && lines[i].trim() && !/^\s*([-*•]|\d+[.)])\s+/.test(lines[i]) && !/^\s*\|/.test(lines[i])) para.push(inline(lines[i++]));
    out.push(`<p>${para.join('<br>')}</p>`);
  }
  return out.join('');
}

async function api(path, options = {}) {
  const res = await fetch(API + path, {
    credentials: 'same-origin',
    headers: {'Content-Type': 'application/json'},
    ...options,
  });
  let body = null;
  try { body = await res.json(); } catch { /* no body */ }
  return {status: res.status, body};
}

const store = {
  get thread() {
    let t = sessionStorage.getItem('artemis_thread');
    if (!t) { t = 'w-' + Array.from(crypto.getRandomValues(new Uint8Array(16)), b => b.toString(16).padStart(2, '0')).join(''); sessionStorage.setItem('artemis_thread', t); }
    return t;
  },
  get log() { try { return JSON.parse(sessionStorage.getItem('artemis_log') || '[]'); } catch { return []; } },
  set log(v) { sessionStorage.setItem('artemis_log', JSON.stringify(v.slice(-40))); },
  reset() { sessionStorage.removeItem('artemis_thread'); sessionStorage.removeItem('artemis_log'); },
};

// ---- DOM ---------------------------------------------------------------------
const launcher = document.createElement('button');
launcher.className = 'a-launch';
launcher.type = 'button';
launcher.innerHTML = '<img src="/img/mark.svg" alt="" width="22" height="22"><span>Ask Ártemis</span>';
launcher.setAttribute('aria-haspopup', 'dialog');

const panel = document.createElement('section');
panel.className = 'a-panel';
panel.hidden = true;
panel.setAttribute('role', 'dialog');
panel.setAttribute('aria-label', 'Ártemis, ESG data assistant');
panel.innerHTML = `
  <header class="a-head">
    <div><b>Ártemis</b><small>World Bank ESG data, every number checked</small></div>
    <span class="a-balance" aria-live="polite"></span>
    <button type="button" class="a-x" aria-label="Close">×</button>
  </header>
  <div class="a-body" aria-live="polite"></div>
  <form class="a-input" hidden>
    <label class="a-sr" for="a-q">Your question</label>
    <textarea id="a-q" rows="2" maxlength="1000" placeholder="Ask about any country's ESG data…"></textarea>
    <button type="submit" class="btn">Send</button>
  </form>
  <footer class="a-foot"></footer>`;
document.body.append(launcher, panel);

const body = panel.querySelector('.a-body');
const form = panel.querySelector('.a-input');
const input = panel.querySelector('#a-q');
const foot = panel.querySelector('.a-foot');
const balance = panel.querySelector('.a-balance');

let me = null;       // {email, remaining_usd, …} when signed in
let busy = false;

function setFoot(html) { foot.innerHTML = html; }
function scrollEnd() { body.scrollTop = body.scrollHeight; }

// ---- views -------------------------------------------------------------------
function viewRequest(intro) {
  form.hidden = true;
  balance.textContent = '';
  body.innerHTML = `
    <div class="a-card">
      <p>${intro || 'Ártemis is available by request. Leave your email and a line about why you would like to try it. You will get an email when the request is approved, with 0.50 USD of questions (about 80). If it does not arrive, check your spam folder.'}</p>
      <form class="a-form" data-form="request">
        <label for="a-email">Email</label>
        <input id="a-email" name="email" type="email" required maxlength="254" autocomplete="email">
        <label for="a-reason">Why would you like to try Ártemis?</label>
        <textarea id="a-reason" name="reason" required minlength="10" maxlength="500" rows="3"></textarea>
        <div class="a-hp" aria-hidden="true"><label for="a-web">Website</label><input id="a-web" name="website" tabindex="-1" autocomplete="off"></div>
        <button class="btn" type="submit">Request access</button>
        <p class="a-err" hidden></p>
      </form>
    </div>`;
  setFoot('Already approved? <button type="button" class="a-link" data-go="link">Email me a login link</button> · <a href="/privacy.html">Privacy</a>');
}

function viewLink() {
  form.hidden = true;
  body.innerHTML = `
    <div class="a-card">
      <p>Enter the email your access was approved for. A one-use login link will be sent to it.</p>
      <form class="a-form" data-form="link">
        <label for="a-email2">Email</label>
        <input id="a-email2" name="email" type="email" required maxlength="254" autocomplete="email">
        <button class="btn" type="submit">Send login link</button>
        <p class="a-err" hidden></p>
      </form>
    </div>`;
  setFoot('<button type="button" class="a-link" data-go="request">Request access instead</button>');
}

function viewSent(text) {
  form.hidden = true;
  body.innerHTML = `<div class="a-card"><p><strong>Thank you.</strong> ${esc(text)}</p></div>`;
  setFoot('<a href="/privacy.html">Privacy</a>');
}

function viewEmpty() {
  form.hidden = true;
  body.insertAdjacentHTML('beforeend', `
    <div class="a-card a-note">
      <p><strong>Your credit is used up.</strong> Ask for more and say what you would like to explore next.</p>
      <form class="a-form" data-form="credit">
        <label for="a-reason2">Reason</label>
        <textarea id="a-reason2" name="reason" required minlength="10" maxlength="500" rows="3"></textarea>
        <button class="btn" type="submit">Request more credit</button>
        <p class="a-err" hidden></p>
      </form>
    </div>`);
  scrollEnd();
}

function renderBalance() {
  if (!me) { balance.textContent = ''; return; }
  balance.textContent = `$${me.remaining_usd.toFixed(2)} left`;
}

function renderLog() {
  const log = store.log;
  body.innerHTML = log.length ? '' : `
    <div class="a-card">
      <p>Ask about the World Bank's environmental, social and governance indicators for any country, or about the twelve climate reports Ártemis can search.</p>
      <div class="a-sugg">${SUGGESTIONS.map(q => `<button type="button" data-q="${esc(q)}">${esc(q)}</button>`).join('')}</div>
    </div>`;
  log.forEach(m => body.insertAdjacentHTML('beforeend', bubble(m)));
  scrollEnd();
}

function bubble(m) {
  if (m.role === 'user') return `<div class="a-msg a-user"><p>${esc(m.text)}</p></div>`;
  if (m.role === 'error') return `<div class="a-msg a-bot a-err-msg"><p>${esc(m.text)}</p></div>`;
  const note = m.note ? `<div class="a-status">${inline(m.note)}</div>` : '';
  // One answer per clarification: once chosen, the options stay visible but inert.
  const options = (m.options || []).map(o => m.chosen
    ? `<button type="button" disabled${o.value === m.chosen ? ' class="a-chosen"' : ''}>${esc(o.label || o.value)}</button>`
    : `<button type="button" data-resume="${esc(o.value)}">${esc(o.label || o.value)}</button>`).join('');
  // Perguntas propostas pelo discovery (ADR 456): cada botão envia a pergunta.
  const questions = (m.questions || []).map(q => `<button type="button" data-q="${esc(q)}">${esc(q)}</button>`).join('');
  return `<div class="a-msg a-bot">${markdown(m.text)}${options ? `<div class="a-sugg">${options}</div>` : ''}${questions ? `<div class="a-sugg">${questions}</div>` : ''}${note}</div>`;
}

function viewChat() {
  form.hidden = false;
  renderBalance();
  renderLog();
  setFoot(`Signed in as ${esc(me.email)} · <button type="button" class="a-link" data-go="new">New conversation</button> · <button type="button" class="a-link" data-go="logout">Sign out</button>`);
}

// ---- actions -------------------------------------------------------------------
async function refreshMe() {
  const r = await api('/access/me');
  me = r.status === 200 ? r.body : null;
  return me;
}

async function open(question) {
  panel.hidden = false;
  launcher.hidden = true;
  if (!me) await refreshMe();
  if (!me) {
    if (question) localStorage.setItem('artemis_pending', question);
    viewRequest();
    panel.querySelector('#a-email')?.focus();
    return;
  }
  viewChat();
  if (me.remaining_usd <= 0) { viewEmpty(); return; }
  const pending = question || localStorage.getItem('artemis_pending');
  localStorage.removeItem('artemis_pending');
  if (pending) input.value = pending;
  input.focus();
}

function close() {
  panel.hidden = true;
  launcher.hidden = false;
  launcher.focus();
}

function historyWindow(log) {
  const turns = [];
  let total = 0;
  const now = new Date().toISOString();
  for (const m of [...log].reverse()) {
    if (m.role !== 'user' && m.role !== 'bot') continue;
    if (turns.length >= MAX_HISTORY_TURNS || total + m.text.length > MAX_HISTORY_CHARS) break;
    turns.push({role: m.role === 'bot' ? 'assistant' : 'user', content: m.text, timestamp: now});
    total += m.text.length;
  }
  return turns.reverse();
}

async function send(text, resume) {
  if (busy || (!text && !resume)) return;
  busy = true;
  const log = store.log;
  const history = historyWindow(log);
  let said = text;
  if (resume) {
    const asked = [...log].reverse().find(m => m.options?.length);
    if (!asked || asked.chosen) { busy = false; return; }
    said = asked.options.find(o => o.value === resume)?.label || resume;
  }
  // Any open clarification is closed: answered by this click, or left behind by a new question.
  for (const m of log) if (m.options?.length && !m.chosen) m.chosen = resume || '-';
  log.push({role: 'user', text: said});
  store.log = log;
  renderLog();
  const progress = document.createElement('div');
  progress.className = 'a-msg a-bot a-progress';
  progress.innerHTML = '<span class="a-dot"></span><span class="a-step">Sending</span>';
  body.append(progress);
  scrollEnd();

  const payload = resume
    ? {thread_id: store.thread, resume, locale: navigator.language || null}
    : {thread_id: store.thread, message: text, history_window: history.length ? history : null, locale: navigator.language || null};
  let reply = null;
  try {
    const res = await fetch(API + '/chat/stream', {
      method: 'POST',
      credentials: 'same-origin',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(payload),
    });
    if (res.status === 402) { progress.remove(); await refreshMe(); renderBalance(); viewEmpty(); return; }
    if (res.status === 401) { progress.remove(); me = null; viewRequest('Your session has ended. Request access again, or ask for a new login link below.'); return; }
    if (res.status === 409) {
      const code = (await res.json().catch(() => ({})))?.detail?.code;
      reply = {role: 'error', text: code === 'turn_in_progress'
        ? 'Ártemis is still answering your previous question. Please wait for it.'
        : 'That question was already answered.'};
    }
    else if (res.status === 429) { reply = {role: 'error', text: 'Too many questions in a short time. Please wait a minute and try again.'}; }
    else if (!res.ok || !res.body) { reply = {role: 'error', text: 'Ártemis could not answer right now. Please try again.'}; }
    else {
      const reader = res.body.getReader();
      const dec = new TextDecoder();
      let buf = '';
      for (;;) {
        const {value, done} = await reader.read();
        if (done) break;
        buf += dec.decode(value, {stream: true});
        let cut;
        while ((cut = buf.indexOf('\n\n')) >= 0) {
          const chunk = buf.slice(0, cut);
          buf = buf.slice(cut + 2);
          const ev = (chunk.match(/^event: (.*)$/m) || [])[1];
          const data = (chunk.match(/^data: (.*)$/m) || [])[1];
          if (!ev || !data) continue;
          const d = JSON.parse(data);
          if (ev === 'progress') progress.querySelector('.a-step').textContent = PHASES[d.phase] || 'Working';
          else if (ev === 'result') reply = {role: 'bot', text: (d.answer || '…').replace(/\{[A-Za-z][A-Za-z0-9_]*\}/g, d.gap_label || '[—]'), note: d.status_note, questions: d.suggested_questions || []};
          else if (ev === 'clarification') {
            const c = d.clarification || {};
            const options = (c.options || []).map(o => ({value: String(o.value), label: o.label || String(o.value)}));
            reply = {role: 'bot', text: c.prompt || 'Which did you mean?', options, note: c.hint};
          } else if (ev === 'error') reply = {role: 'error', text: 'Something went wrong while answering. Please try again.'};
        }
      }
      reply = reply || {role: 'error', text: 'The answer was interrupted. Please try again.'};
    }
  } catch {
    reply = {role: 'error', text: 'Connection lost. Please try again.'};
  } finally {
    busy = false;
  }
  progress.remove();
  const after = store.log;
  after.push(reply);
  store.log = after;
  renderLog();
  await refreshMe();
  renderBalance();
}

// ---- events ------------------------------------------------------------------
launcher.addEventListener('click', () => open());
panel.querySelector('.a-x').addEventListener('click', close);
panel.addEventListener('keydown', e => { if (e.key === 'Escape') close(); });

form.addEventListener('submit', e => {
  e.preventDefault();
  const text = input.value.trim();
  if (!text) return;
  input.value = '';
  send(text);
});
input.addEventListener('keydown', e => {
  if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); form.requestSubmit(); }
});

panel.addEventListener('click', async e => {
  const q = e.target.closest('[data-q]');
  if (q) { send(q.dataset.q); return; }
  const r = e.target.closest('[data-resume]');
  if (r) { send(null, r.dataset.resume); return; }
  const go = e.target.closest('[data-go]')?.dataset.go;
  if (go === 'link') viewLink();
  if (go === 'request') viewRequest();
  if (go === 'new') { store.reset(); renderLog(); input.focus(); }
  if (go === 'logout') { await api('/access/logout', {method: 'POST'}); me = null; store.reset(); viewRequest(); }
});

panel.addEventListener('submit', async e => {
  const f = e.target.closest('.a-form');
  if (!f) return;
  e.preventDefault();
  const err = f.querySelector('.a-err');
  const btn = f.querySelector('button[type=submit]');
  const data = Object.fromEntries(new FormData(f));
  btn.disabled = true;
  err.hidden = true;
  let r;
  if (f.dataset.form === 'request') r = await api('/access/requests', {method: 'POST', body: JSON.stringify(data)});
  if (f.dataset.form === 'credit') r = await api('/access/requests', {method: 'POST', body: JSON.stringify({email: me?.email || '', reason: data.reason})});
  if (f.dataset.form === 'link') r = await api('/access/login-link', {method: 'POST', body: JSON.stringify(data)});
  btn.disabled = false;
  if (r.status === 202) {
    viewSent(f.dataset.form === 'link'
      ? 'If that email has access, a login link is on its way. It works once and expires in 7 days. If you do not see it, check your spam folder.'
      : 'Your request has been sent. You will get an email when it is reviewed. It may land in your spam folder, so check there too.');
  } else {
    err.textContent = r.status === 429 ? 'Too many requests from this connection. Please try again later.'
      : r.status === 422 ? 'Please check the email, and write at least 10 characters about why.'
      : 'Something went wrong. Please try again.';
    err.hidden = false;
  }
});

window.Artemis = {open};
if (new URLSearchParams(location.search).get('artemis') === 'open') {
  history.replaceState(null, '', location.pathname + location.hash);
  open();
}
}
