// Deterministic checks of the one-tab-per-page guard (tab_guard.py), using simulated tabs.
//
// The guard's real script (as tab_guard.script() produces it) runs unmodified inside simulated tabs that share an
// in-memory BroadcastChannel and a virtual clock. That reaches cases a real browser cannot be made to repeat: two tabs
// that both already hold a page, a holder that goes silent, a goodbye that is lost. test_tab_guard_browser.py checks the
// same rule in real Chrome.
//
// Plain asserts: node test_tab_guard_sim.js
const assert = require('assert');
const path = require('path');
const vm = require('vm');
const { execFileSync } = require('child_process');

const PYTHON = process.env.APP_PYTHON || '/Library/Frameworks/Python.framework/Versions/3.14/bin/python3';
const HERE = __dirname;

function guardSource(page, title) {
  const out = execFileSync(PYTHON, ['-c',
    `import sys; sys.path.insert(0, ${JSON.stringify(HERE)}); import tab_guard; print(tab_guard.script(${JSON.stringify(page)}, ${JSON.stringify(title)}))`
  ], { encoding: 'utf8' });
  return out.replace(/^\s*<script>/, '').replace(/<\/script>\s*$/, '');
}
const SOURCE = guardSource('pov', 'Test page');
const TIMINGS = JSON.parse(execFileSync(PYTHON, ['-c',
  `import sys, json; sys.path.insert(0, ${JSON.stringify(HERE)}); import tab_guard as t; print(json.dumps({'ask': t.ASK_MS, 'beat': t.BEAT_MS, 'lost': t.LOST_MS}))`
], { encoding: 'utf8' }));

// A shared channel hub. `mute` makes a tab's messages vanish, as if the tab were hung or killed.
function makeHub() {
  const hub = { channels: [], deaf: new Set() };
  hub.Channel = class {
    constructor(name) { this.name = name; this.onmessage = null; this.closed = false; this.owner = null; hub.channels.push(this); }
    postMessage(data) {
      if (this.muted) return;
      for (const c of hub.channels) {
        if (c !== this && c.name === this.name && !c.closed && !hub.deaf.has(c) && c.onmessage) c.onmessage({ data });
      }
    }
    close() { this.closed = true; }
  };
  return hub;
}

function makeTab(hub, randomValue, source = SOURCE, pathname = '/Test_Page') {
  const timers = [];
  let now = 1000;
  const listeners = {};
  const body = {
    children: [],
    appendChild(n) { this.children.push(n); n.parentNode = this; },
    removeChild(n) { this.children = this.children.filter(c => c !== n); n.parentNode = null; },
  };
  const mkEl = () => ({ style: {}, setAttribute() {}, querySelector() { return mkEl(); }, set innerHTML(v) {}, parentNode: null });
  const host = {
    document: { body, createElement: mkEl },
    BroadcastChannel: class extends hub.Channel { constructor(n) { super(n); tab.channel = this; } },
    setTimeout: (fn, ms) => { timers.push({ fn, at: now + ms, every: null }); return timers.length; },
    setInterval: (fn, ms) => { timers.push({ fn, at: now + ms, every: ms }); return timers.length; },
    clearInterval: (i) => { if (timers[i - 1]) timers[i - 1].dead = true; },
    addEventListener: (type, fn) => { (listeners[type] = listeners[type] || []).push(fn); },
    close() { tab.closeCalled = true; },
    location: { pathname },
    name: '',
  };
  host.parent = host;
  const ctx = { window: host, Math: { random: () => randomValue }, Date: { now: () => now } };
  vm.createContext(ctx);
  const tab = {
    host, body, channel: null, closeCalled: false,
    run() { vm.runInContext(source, ctx); return tab; },
    advance(ms) {
      const end = now + ms;
      for (;;) {
        const due = timers.filter(t => !t.dead && t.at <= end).sort((a, b) => a.at - b.at)[0];
        if (!due) break;
        now = due.at;
        due.fn();
        if (due.every) due.at += due.every; else due.dead = true;
      }
      now = end;
      return tab;
    },
    blocked() { return body.children.length > 0; },
    leave() { (listeners.pagehide || []).forEach(f => f()); hub.deaf.add(tab.channel); return tab; },
    silence() { tab.channel.muted = true; return tab; },
  };
  return tab;
}

const { ask, beat, lost } = TIMINGS;
const settled = ask + 100;

// ── a holder and a late tab ───────────────────────────────────────────────────
{
  const hub = makeHub();
  const a = makeTab(hub, 0.5).run().advance(settled);
  const b = makeTab(hub, 0.2).run().advance(settled);
  assert.strictEqual(a.blocked(), false, 'the first tab holds the page');
  assert.strictEqual(b.blocked(), true, 'a later tab is blocked');
  // the order of ids does not matter when the holder was there first
  const hub2 = makeHub();
  const a2 = makeTab(hub2, 0.9).run().advance(settled);
  const b2 = makeTab(hub2, 0.1).run().advance(settled);
  assert.strictEqual(a2.blocked(), false, 'a holder with the higher id is not displaced by a later tab with a lower one');
  assert.strictEqual(b2.blocked(), true);
}

// ── two tabs that both already hold the page: exactly one keeps it, whichever id is lower ─────────────────────────────
for (const [ra, rb] of [[0.1, 0.9], [0.9, 0.1]]) {
  const hub = makeHub();
  const a = makeTab(hub, ra).run();
  const b = makeTab(hub, rb).run();
  const heard = hub.channels.map(c => c.onmessage);
  hub.channels.forEach(c => { c.onmessage = null; });                 // neither hears the other's first messages
  a.advance(settled); b.advance(settled);                              // so both end their ask in silence and hold the page
  hub.channels.forEach((c, i) => { c.onmessage = heard[i]; });
  for (let i = 0; i < 3; i++) { a.advance(beat + 50); b.advance(beat + 50); }
  assert.strictEqual(a.blocked() !== b.blocked(), true, `exactly one tab must be blocked (ids ${ra} / ${rb}): a=${a.blocked()} b=${b.blocked()}`);
  assert.strictEqual(ra < rb ? a.blocked() : b.blocked(), false, 'the lower id keeps the page');
}

// ── a closed tab frees the page at once, with no waiting for the timeout ──────────────────────────────────────────────
{
  const hub = makeHub();
  const a = makeTab(hub, 0.5).run().advance(settled);
  const b = makeTab(hub, 0.2).run().advance(settled);
  assert.strictEqual(b.blocked(), true);
  a.leave();                                   // pagehide: the holder says goodbye
  assert.strictEqual(b.blocked(), false, 'the blocked tab is released the moment the holder leaves, before any timeout');
  b.advance(beat * 3);
  assert.strictEqual(b.blocked(), false);
}

// ── a holder that goes silent (crash, kill) frees the page after LOST_MS, and not before ───────────────────────────────
{
  const hub = makeHub();
  const a = makeTab(hub, 0.5).run().advance(settled);
  const b = makeTab(hub, 0.2).run().advance(settled);
  a.silence();
  b.advance(lost - 1500);
  assert.strictEqual(b.blocked(), true, 'not freed early: a busy holder that misses a beat or two is still the holder');
  b.advance(3000);
  assert.strictEqual(b.blocked(), false, 'freed once the holder has been silent for LOST_MS');
}

// ── a holder that is only slow (misses two beats) is not dropped ───────────────────────────────────────────────────────
{
  const hub = makeHub();
  const a = makeTab(hub, 0.5).run().advance(settled);
  const b = makeTab(hub, 0.2).run().advance(settled);
  a.silence();
  b.advance(beat * 2);
  a.channel.muted = false;                     // it comes back and beats again
  a.advance(beat + 50);
  b.advance(beat * 3);
  assert.strictEqual(b.blocked(), true, 'a holder that recovers keeps the page');
}

// ── after the page is freed, the tab that was waiting takes it, and a newcomer is blocked by it ────────────────────────
{
  const hub = makeHub();
  const a = makeTab(hub, 0.5).run().advance(settled);
  const b = makeTab(hub, 0.2).run().advance(settled);
  a.leave();
  b.advance(beat);
  const c = makeTab(hub, 0.7).run().advance(settled);
  assert.strictEqual(b.blocked(), false);
  assert.strictEqual(c.blocked(), true, 'the tab that took over now holds the page');
}

// ── a different page is never affected: its tabs use another channel, so they neither block nor are blocked ──────────────
{
  const hub = makeHub();
  const otherPage = guardSource('edianalyzer', 'Other page');
  const a = makeTab(hub, 0.5).run().advance(settled);                       // holds "pov"
  const other = makeTab(hub, 0.2, otherPage).run().advance(settled);          // a different page, opened while "pov" is held
  assert.strictEqual(a.blocked(), false);
  assert.strictEqual(other.blocked(), false, 'a tab on a different page is not blocked by a held page');
  const second = makeTab(hub, 0.7, otherPage).run().advance(settled);         // but a second tab on that other page is
  assert.strictEqual(second.blocked(), true);
  assert.strictEqual(other.blocked(), false);
  assert.strictEqual(a.blocked(), false, 'and it does not disturb the first page');
}

// ── Streamlit reruns the page on every click, which injects the script again into the same tab ───────────────────────────
// A rerun must not start a second guard: that would open a second channel in the same tab, and the tab would then
// hear its own announcements as another tab's and block itself.
{
  const hub = makeHub();
  const a = makeTab(hub, 0.5).run().advance(settled);
  const channelsBefore = hub.channels.length;
  for (let i = 0; i < 5; i++) { a.run(); a.advance(beat + 50); }              // five reruns, each followed by a heartbeat
  assert.strictEqual(hub.channels.length, channelsBefore, 'a rerun must not open another channel in the same tab');
  assert.strictEqual(a.blocked(), false, 'a rerun must not block the tab that holds the page');
  const b = makeTab(hub, 0.2).run().advance(settled);
  assert.strictEqual(b.blocked(), true, 'after reruns the page is still held, so a new tab is still blocked');
}

// ── window names: only a tab that holds a page carries that page's name ─────────────────────────────────────────────────
// A tab keeps its window name when it is navigated from one page to another. If a blocked tab (or one sent Home) kept the
// name of the page it used to be on, the next "open that page" would navigate that tab instead of finding the real one.
{
  const hub = makeHub();
  const holder = makeTab(hub, 0.5, SOURCE, '/PO_Validation_POV').run().advance(settled);
  assert.strictEqual(holder.host.name, 'ovPage__PO_Validation_POV', 'a holder is named for its page, the name Home and Recent open it under');
  const late = makeTab(hub, 0.2, SOURCE, '/PO_Validation_POV');
  late.host.name = 'ovPage__Some_Other_Page';                  // arrives carrying the name of the page it was on before
  late.run().advance(settled);
  assert.strictEqual(late.blocked(), true);
  assert.strictEqual(late.host.name, '', 'a blocked tab drops the old name and holds none');
  holder.leave();                                              // the holder goes away: the blocked tab is freed and takes the page
  assert.strictEqual(late.blocked(), false);
  assert.strictEqual(late.host.name, 'ovPage__PO_Validation_POV', 'a freed tab takes the page name it now holds');
}

console.log('ALL PASSED');
