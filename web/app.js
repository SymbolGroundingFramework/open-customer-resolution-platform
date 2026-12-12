'use strict';
/* OCRP customer portal (T4/T7).
 * Text chat + explicit on-screen consent. Voice is added by voice.js in T5.
 * Security notes:
 *  - the bearer token lives in memory only (no localStorage) so it cannot be
 *    lifted from disk or shared across tabs;
 *  - all rendering uses textContent, never innerHTML with server data;
 *  - a proposal is inert until the customer confirms it here.
 */
const App = (() => {
  const state = {
    token: null,
    assurance: null,
    caseId: null,
    history: [],
    pendingProposal: null,
    consentId: null,
    busy: false,
  };

  const $ = (id) => document.getElementById(id);

  async function api(path, opts = {}) {
    const headers = { 'Content-Type': 'application/json' };
    if (state.token) headers.Authorization = 'Bearer ' + state.token;
    const res = await fetch(path, {
      method: opts.method || (opts.body ? 'POST' : 'GET'),
      headers,
      body: opts.body ? JSON.stringify(opts.body) : undefined,
      credentials: 'same-origin',
    });
    let data = {};
    try { data = await res.json(); } catch (e) { data = {}; }
    if (!res.ok) {
      const err = new Error(data.error || ('http_' + res.status));
      err.code = data.error; err.detail = data.detail; err.status = res.status;
      throw err;
    }
    return data;
  }

  function el(tag, cls, text) {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined) n.textContent = text;
    return n;
  }

  function money(minor) {
    if (minor === null || minor === undefined) return '-';
    return 'USD ' + (minor / 100).toFixed(2);
  }

  // ---------------------------------------------------------------- sign in
  async function login(ev) {
    ev.preventDefault();
    $('login-msg').textContent = '';
    try {
      const body = {
        customer_id: $('cust').value.trim(),
        password: $('pw').value,
        device: 'web-' + (navigator.userAgentData ? 'ua' : 'std'),
      };
      const data = await api('/v1/auth/login', { body });
      state.token = data.assertion;
      state.assurance = data.assurance;
      $('who').textContent = data.account_id + ' - ' + data.assurance;
      $('view-login').classList.add('hidden');
      $('view-portal').classList.remove('hidden');
      await loadOrders();
    } catch (e) {
      $('login-msg').textContent =
        'Sign-in failed. Details are not disclosed for security. (' + e.code + ')';
    }
  }

  // ---------------------------------------------------------------- orders
  async function loadOrders() {
    const list = $('orders');
    list.textContent = '';
    try {
      const data = await api('/v1/orders');
      data.orders.forEach((o) => {
        const li = el('li');
        li.appendChild(el('strong', null, o.order_id));
        li.appendChild(el('span', 'muted', ' - ' + o.status + ' - ' + o.created_at.slice(0, 10) + ' '));
        const b = el('button', 'secondary', 'View');
        b.addEventListener('click', () => describeOrder(o.order_id));
        li.appendChild(b);
        list.appendChild(li);
      });
    } catch (e) {
      list.appendChild(el('li', 'msg err', 'Could not load orders (' + e.code + ')'));
    }
  }

  async function describeOrder(orderId) {
    try {
      const data = await api('/v1/orders/' + encodeURIComponent(orderId));
      const lines = data.lines.map((l) =>
        l.product_title + ' - ' + l.color + ' ' + l.size + ' - ' + money(l.captured_minor) +
        ' - unit ' + (l.units[0] ? l.units[0].entitlement_id : 'n/a')).join('; ');
      await ensureCase();
      await sendMessage('I would like help with order ' + orderId + '. ' + lines);
    } catch (e) {
      toast('Could not open that order.');
    }
  }

  // ---------------------------------------------------------------- cases
  async function ensureCase() {
    if (state.caseId) return state.caseId;
    const data = await api('/v1/cases', { body: { summary: 'customer request' } });
    state.caseId = data.case_id;
    $('chat-card').hidden = false;
    await refreshStatus();
    return state.caseId;
  }

  async function refreshStatus() {
    if (!state.caseId) return;
    const box = $('case-status');
    box.textContent = '';
    try {
      const p = await api('/v1/cases/' + encodeURIComponent(state.caseId) + '/status');
      const head = el('p');
      head.appendChild(el('span', 'pill ' + p.state, p.state.replace(/_/g, ' ')));
      box.appendChild(head);
      if (p.issues.length) {
        const ul = el('ul', 'list');
        p.issues.forEach((i) => {
          const li = el('li', null, i.category + ' - ' + i.state +
            (i.mandatory ? '' : ' (optional)'));
          ul.appendChild(li);
        });
        box.appendChild(ul);
      }
      if (p.pending_or_unknown.length) {
        box.appendChild(el('p', 'muted small',
          'Awaiting confirmation: ' + p.pending_or_unknown.map((o) =>
            o.action_type + ' (' + o.phase.replace(/_/g, ' ') + ')').join(', ')));
      }
      if (p.obligations.length) {
        box.appendChild(el('p', 'muted small',
          'Outstanding promise: ' + p.obligations.map((o) =>
            o.promised_outcome + ' by ' + o.due_at).join('; ')));
      }
      if (p.handoffs.length) {
        const h = p.handoffs[0];
        box.appendChild(el('p', 'muted small',
          h.state === 'ACCEPTED'
            ? 'A support agent (' + h.assigned_operator + ') has taken your case.'
            : 'Handoff requested - waiting for an agent to accept.'));
      }
    } catch (e) {
      box.appendChild(el('p', 'msg err', 'Status unavailable right now.'));
    }
  }

  // ---------------------------------------------------------------- chat
  function addTurn(who, text) {
    const t = el('div', 'turn ' + who);
    t.appendChild(el('span', 'who-label', who === 'user' ? 'You' : 'Assistant'));
    t.appendChild(el('div', 'bubble', text));
    $('transcript').appendChild(t);
    $('transcript').scrollTop = $('transcript').scrollHeight;
    return t;
  }

  async function sendMessage(textOverride) {
    const input = $('chat-text');
    const text = (textOverride !== undefined ? textOverride : input.value).trim();
    if (!text || state.busy) return;
    state.busy = true;
    if (textOverride === undefined) input.value = '';
    addTurn('user', text);
    await ensureCase();
    const thinking = addTurn('agent', '...');
    try {
      const data = await api('/v1/cases/' + encodeURIComponent(state.caseId) + '/chat', {
        body: { text, history: state.history },
      });
      thinking.querySelector('.bubble').textContent = data.text || '(no reply)';
      state.history.push({ role: 'user', content: text });
      state.history.push({ role: 'assistant', content: data.text || '' });
      if (data.degraded) {
        addTurn('agent', 'The assistant service is degraded. Your case stays open and a person can help.');
      }
      data.proposals.forEach(renderProposal);
      await refreshStatus();
    } catch (e) {
      thinking.querySelector('.bubble').textContent =
        'That message could not be processed (' + e.code + ').';
    } finally {
      state.busy = false;
    }
  }

  // ------------------------------------------------------------ consent card
  function renderProposal(p) {
    state.pendingProposal = p;
    const card = $('consent-card');
    const detail = $('consent-detail');
    detail.textContent = '';
    const rows = [
      ['Action', p.confirm_text],
      ['Proposal', p.proposal_id],
      ['Intent revision', String(p.intent_revision)],
      ['Payload hash', p.payload_hash.slice(0, 24) + '...'],
    ];
    rows.forEach(([k, v]) => {
      detail.appendChild(el('dt', null, k));
      detail.appendChild(el('dd', null, v));
    });
    $('consent-msg').textContent = '';
    card.hidden = false;
    card.scrollIntoView({ block: 'nearest' });
  }

  async function confirmProposal() {
    const p = state.pendingProposal;
    if (!p) return;
    const msg = $('consent-msg');
    msg.className = 'msg';
    msg.textContent = '';
    // The server refuses monetary consent without fresh step-up (SEC-004).
    if (state.assurance !== 'L3') {
      msg.textContent = 'Confirming a financial action needs a fresh verification step.';
      await doStepUp();
      return;
    }
    try {
      const payload = p.payload || currentPayload(p);
      const grant = await api('/v1/cases/' + encodeURIComponent(state.caseId) + '/consent', {
        body: { action_type: p.action_type, intent_revision: p.intent_revision, payload },
      });
      state.consentId = grant.consent_id;
      const exec = await api('/v1/cases/' + encodeURIComponent(state.caseId) + '/execute', {
        body: {
          action_type: p.action_type,
          intent_revision: p.intent_revision,
          payload,
          consent_id: grant.consent_id,
          idempotency_key: 'web-' + p.proposal_id,
        },
      });
      addTurn('agent', 'Result: ' + exec.status + ' - ' + money(exec.amount_minor) +
        ' (operation ' + exec.operation_id + ')');
      $('consent-card').hidden = true;
      state.pendingProposal = null;
      await refreshStatus();
    } catch (e) {
      msg.className = 'msg err';
      msg.textContent = 'Not processed: ' + e.code + (e.detail ? ' - ' + e.detail : '');
    }
  }

  function currentPayload(p) {
    // Reconstructed only for display parity; the server re-validates the hash.
    return p.payload || {};
  }

  async function doStepUp() {
    try {
      const ch = await api('/v1/auth/stepup', { body: {} });
      const buf = new TextEncoder().encode(ch.challenge_id);
      const digest = await crypto.subtle.digest('SHA-256', buf);
      const hex = Array.from(new Uint8Array(digest)).map((b) => b.toString(16).padStart(2, '0')).join('');
      const done = await api('/v1/auth/stepup/complete', {
        body: { challenge_id: ch.challenge_id, proof: 'SUP:' + hex.slice(0, 24) },
      });
      state.token = done.assertion;
      state.assurance = done.assurance;
      $('who').textContent = $('who').textContent.replace(/-.*$/, '- ' + done.assurance);
      $('consent-msg').textContent = 'Verified. You can confirm the action now.';
    } catch (e) {
      $('consent-msg').textContent = 'Verification failed (' + e.code + ').';
    }
  }

  async function requestHandoff() {
    try {
      await ensureCase();
      const data = await api('/v1/cases/' + encodeURIComponent(state.caseId) + '/handoff', {
        body: { reason: 'customer_requested', channel: 'web-text' },
      });
      $('handoff-note').textContent =
        'Requested (' + data.handoff_id + '). You are not connected until an agent accepts.';
      await refreshStatus();
    } catch (e) {
      $('handoff-note').textContent = 'Handoff could not be requested (' + e.code + ').';
    }
  }

  function toast(text) {
    const t = addTurn('agent', text);
    setTimeout(() => t.remove(), 6000);
  }

  // ------------------------------------------------------------ voice wiring
  function showProposal(p) {
    renderProposal(p);
  }

  async function toggleVoice() {
    if (Voice.state.active) {
      Voice.disconnect();
      document.getElementById('voice-mute').hidden = true;
      return;
    }
    try {
      await ensureCase();
      await Voice.connect({ token: state.token, caseId: state.caseId });
      document.getElementById('voice-mute').hidden = false;
    } catch (e) {
      Voice.setStatus('Could not start voice. Text chat still works.');
    }
  }

  function init() {
    $('login-form').addEventListener('submit', login);
    $('chat-form').addEventListener('submit', (e) => { e.preventDefault(); sendMessage(); });
    $('new-case').addEventListener('click', async () => {
      state.caseId = null; state.history = []; $('transcript').textContent = '';
      await ensureCase();
    });
    $('consent-confirm').addEventListener('click', confirmProposal);
    $('consent-cancel').addEventListener('click', () => {
      $('consent-card').hidden = true; state.pendingProposal = null;
    });
    $('handoff').addEventListener('click', requestHandoff);
    $('voice-toggle').addEventListener('click', toggleVoice);
    $('voice-mute').addEventListener('click', () => Voice.toggleMute());
  }

  return { init, state, api, addTurn, refreshStatus, ensureCase, showProposal };
})();

document.addEventListener('DOMContentLoaded', App.init);
