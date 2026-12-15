// Renders Claude Fleet transcript events (user, Claude notes, tool calls, results, observations, run end).
export const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const fmt = v => typeof v === 'number' ? (Math.abs(v) < 10 ? (v.toFixed(3).replace(/\.?0+$/, '') || '0') : v.toFixed(1)) : esc(JSON.stringify(v));

export class ChatLog {
  constructor(el, { viewer = null, showObs = false } = {}) {
    this.el = el; this.viewer = viewer; this.showObs = showObs; this.lastTool = null;
  }
  clear() { this.el.innerHTML = ''; this.lastTool = null; }
  setShowObs(on) { this.showObs = on; this.el.querySelectorAll('details.obs').forEach(d => d.hidden = !on); }
  isEmpty() { return ![...this.el.children].some(c => !c.classList.contains('empty') && !(c.classList.contains('obs') && c.hidden)); }

  add(e, { scroll = true, quiet = false } = {}) {
    const log = this.el;
    const stick = log.scrollHeight - log.scrollTop - log.clientHeight < 80;
    let el;
    switch (e.kind) {
      case 'user':
        el = document.createElement('div'); el.className = 'm-user';
        el.innerHTML = (e.live ? '<span class="live">sent mid-task</span>' : '') + esc(e.text);
        break;
      case 'text':
        el = document.createElement('div'); el.className = 'm-think'; el.textContent = e.text; break;
      case 'tool': {
        const a = e.args || {};
        if (e.name === 'done' || e.name === 'give_up') {
          el = document.createElement('div'); el.className = 'm-claude';
          el.innerHTML = `<span class="spark"></span><div class="m-text">${e.name === 'give_up' ? '<b>Gave up.</b> ' : ''}${esc(a.summary || a.reason || '')}</div>`;
          break;
        }
        el = document.createElement('div'); el.className = 'tool';
        const vals = a.targets || a.deltas || {};
        const args = Object.entries(vals).map(([k, v]) => k === 'gripper'
          ? `<span>gripper <b>${v >= .99 ? 'open' : v <= .01 ? 'close' : fmt(v)}</b></span>` : `<span>${esc(k)} <b>${fmt(v)}</b></span>`).join('');
        const other = Object.entries(a).filter(([k]) => !['targets', 'deltas', 'note', 'hindsight'].includes(k)).map(([k, v]) => `<span>${esc(k)} <b>${fmt(v)}</b></span>`).join('');
        el.innerHTML = `<div class="hd"><span class="b"></span>${esc(e.name)}</div>${a.note ? `<div class="note">${esc(a.note)}</div>` : ''}<div class="args">${args}${other}</div><div class="res"></div>`;
        this.lastTool = el;
        break;
      }
      case 'result':
        if (this.lastTool && !this.lastTool.querySelector('.res').textContent) {
          this.lastTool.querySelector('.res').textContent = '↳ ' + e.text;
          if (/error|outside|rejected|ignored/i.test(e.text)) this.lastTool.classList.add('err');
          return null;
        }
        if (/^done:|^give_up/.test(e.text)) return null;
        el = document.createElement('div'); el.className = 'm-think'; el.textContent = '↳ ' + e.text; break;
      case 'obs':
        el = document.createElement('details'); el.className = 'obs'; el.hidden = !this.showObs;
        el.innerHTML = `<summary>what Claude saw · step ${e.t}</summary><pre>${esc(e.text)}</pre>`;
        break;
      case 'end': {
        el = document.createElement('div'); el.className = 'm-end';
        const ok = e.success === true ? '<span class="tag ok">task check ✓</span>' : e.success === false ? '<span class="tag bad">task check ✗</span>' : '';
        const turn = e.turn > 1 ? `<span>turn ${e.turn} of this conversation</span>` : '';
        const st = e.status && e.status !== 'success' ? `<span class="tag n">${esc(String(e.status).replace(/_/g, ' '))}</span>` : '';  // a normal finish needs no label
        el.innerHTML = `${ok}${st}<span>$${(e.cost || 0).toFixed(3)}</span><span>${(e.seconds || 0).toFixed(0)} s</span>${turn}${e.error ? `<span style="color:var(--bad)">${esc(e.error).slice(0, 200)}</span>` : ''}`;
        this.lastTool = null;
        break;
      }
      case 'safety': {
        el = document.createElement('div'); el.className = 'safety ' + (e.stage === 'stop' ? 'stop' : 'pre');
        el.innerHTML = `<b>${e.stage === 'stop' ? 'Protective stop' : 'Safety check blocked a move'}</b><span>${esc(e.text.replace(/^(Protective stop: |Move rejected before running: )/, ''))}</span>`;
        if (!quiet) this.viewer?.flashFence();
        break;
      }
      case 'reset':
        el = document.createElement('div'); el.className = 'm-end';
        el.innerHTML = `<span class="tag n">${e.seed != null ? 'new random layout · new conversation' : 'scene reset · new conversation'}</span>`;
        this.viewer?.clearTarget();
        break;
      case 'model':
        el = document.createElement('div'); el.className = 'm-end';
        el.innerHTML = `<span class="tag n">switched to ${esc(e.label || e.model)} · new conversation</span>`;
        this.lastTool = null;
        break;
      default: return null;
    }
    log.appendChild(el);
    if (scroll && stick) log.scrollTop = log.scrollHeight;
    return el;
  }
}

export const CHAT_CSS = `
.m-user{align-self:flex-end;max-width:85%;background:var(--ubub);padding:8px 13px;border-radius:14px 14px 4px 14px;white-space:pre-wrap}
.m-user .live{display:block;font-size:11px;color:var(--accent);font-weight:600}
.m-claude{display:grid;grid-template-columns:22px minmax(0,1fr);gap:8px;align-items:start}
.m-claude .spark{width:18px;height:18px;margin-top:2px}
.m-text{white-space:pre-wrap}
.m-think{color:var(--dim);font-size:13.5px;font-style:italic;white-space:pre-wrap;padding-left:30px}
.tool{margin-left:30px;border:1px solid var(--line);background:var(--card);border-radius:10px;padding:8px 11px;font-size:13.5px}
.tool .hd{display:flex;gap:8px;align-items:center;font:600 12.5px var(--mono)}
.tool .hd .b{width:7px;height:7px;border-radius:50%;background:var(--accent)}
.tool .args{display:flex;flex-wrap:wrap;gap:4px 10px;font:12px var(--mono);color:var(--dim);margin-top:3px}
.tool .args b{color:var(--ink);font-weight:500}
.tool .note{margin-top:4px}
.tool .res{margin-top:4px;font:11.5px var(--mono);color:var(--faint)}
.tool,.m-text,.m-think,.m-user,.m-end{overflow-wrap:anywhere}
.tool.err .res{color:var(--bad)}
details.obs{margin-left:30px;font-size:12px}
details.obs summary{cursor:pointer;color:var(--faint);font-size:12px}
details.obs pre{margin:6px 0 0;font:11.5px/1.45 var(--mono);background:var(--code);padding:8px 10px;border-radius:8px;white-space:pre-wrap;color:var(--dim);max-height:240px;overflow:auto}
.m-end{display:flex;gap:8px;flex-wrap:wrap;align-items:center;font-size:12.5px;color:var(--dim);padding:6px 0 4px 30px;border-bottom:1px dashed var(--line)}
.tag{font-weight:600;border-radius:6px;padding:1px 8px}
.tag.ok{background:rgba(47,125,79,.14);color:var(--ok)}.tag.bad{background:rgba(184,54,43,.12);color:var(--bad)}.tag.n{background:var(--hover)}
.safety{margin-left:30px;border-radius:10px;padding:8px 11px;font-size:13px;display:grid;gap:2px;border:1px solid}
.safety b{font-size:12px;text-transform:uppercase;letter-spacing:.05em}
.safety.pre{background:rgba(232,185,35,.12);border-color:rgba(232,185,35,.55)}
.safety.stop{background:rgba(229,72,77,.12);border-color:rgba(229,72,77,.6)}
.gripframe{position:absolute;pointer-events:none;border:1px solid rgba(255,255,255,.16);border-radius:6px;box-shadow:0 0 0 1px rgba(0,0,0,.35),0 10px 30px rgba(0,0,0,.4)}
.gripframe span{position:absolute;left:8px;top:8px;font:500 11px var(--sans);color:rgba(245,244,239,.9);background:rgba(20,20,19,.5);padding:2px 7px;border-radius:999px;backdrop-filter:blur(6px);-webkit-backdrop-filter:blur(6px)}
`;
