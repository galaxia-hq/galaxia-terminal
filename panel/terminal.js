// The Terminal panel: the instance's shell, drawn by xterm.js (vendor/xterm.js, src/build.mjs's bundle) as the
// dashboard's page drew its own terminals -- its font, its colours on the theme's (following light and dark), fitted to
// the panel's frame, links it prints opened as the page opened a terminal's. Its backend's routes (galaxia_terminal/
// backend.py): what the shell prints read as a stream of frames from the byte drawn last (`out`: all that is kept at
// first, so a panel that comes back draws the screen), each {at, reset} and its bytes, its end {exited}; what is typed
// or pasted sent as bytes (`in`), one request at a time, what is typed meanwhile together in the next; the terminal's
// size as it changes (`size`); a shell that ended started again (`start`). The page's own keys -- Esc, and Ctrl or ⌘
// keys the terminal leaves alone (the panel kit passes those on) -- and ⌃Tab, which the terminal would take, go to the
// page. While the panel is out of sight (its frame not drawn: a tab not shown) its stream is let go of, so the panels
// of one app hold no more of the browser's few connections to its origin (six, over HTTP/1.1) than are shown; shown
// again, it reads on from where it was.
import { FitAddon, Terminal, WebLinksAddon, WebglAddon } from "./vendor/xterm.js";

const $ = (id) => document.getElementById(id);

// The page's terminal colours (frontend/src/features/terminal/term.ts's ANSI): a 16-colour palette for each theme.
const ANSI = {
  dark: {
    black: "#3a3935", red: "#ff6b80", green: "#4eba65", yellow: "#e8b600", blue: "#7cb7ff", magenta: "#e58fb6",
    cyan: "#4fc1c9", white: "#c3c2b7", brightBlack: "#8f8c84", brightRed: "#ff8fa0", brightGreen: "#7fd492",
    brightYellow: "#f2cc3a", brightBlue: "#a6cdff", brightMagenta: "#f0a8c8", brightCyan: "#7fd8de",
    brightWhite: "#ecebe7", selectionBackground: "rgba(124,183,255,.28)",
  },
  light: {
    black: "#2b2a27", red: "#cf3a50", green: "#2f9a4c", yellow: "#a87700", blue: "#2468c8", magenta: "#b8437a",
    cyan: "#13858d", white: "#a09d95", brightBlack: "#6f6c65", brightRed: "#a5293d", brightGreen: "#1b6b34",
    brightYellow: "#8a6200", brightBlue: "#1a4f9c", brightMagenta: "#8f2f5d", brightCyan: "#0e6870",
    brightWhite: "#55544f", selectionBackground: "rgba(36,104,200,.20)",
  },
};

/** xterm's theme: the palette of the theme shown, on its terminal colours (panel.css: the surface, the ink). */
function theme() {
  const root = document.documentElement,
    css = getComputedStyle(root),
    v = (n) => css.getPropertyValue(n).trim();
  const ink = v("--term-ink"),
    bg = v("--term-bg");
  return { ...ANSI[root.dataset.agTheme === "dark" ? "dark" : "light"], background: bg, foreground: ink, cursor: ink, cursorAccent: bg };
}

// A mouse report for the pointer moving with no button held (SGR: ESC [ < b;x;y M, motion bit 32, button 3), as the page
// leaves it out: with any-motion tracking on, every move over the terminal would be a request of its own.
// eslint-disable-next-line no-control-regex -- a terminal's escape (ESC [ <), matched
const BARE_MOVE = /\x1b\[<(\d+);\d+;\d+M/g;
const dropBareMoves = (d) => (d.includes("\x1b[<") ? d.replace(BARE_MOVE, (m, b) => (+b & 32 && (+b & 3) === 3 ? "" : m)) : d);

const RETRY = [500, 1000, 2000, 5000];  // ms before its stream is opened again, its last ended unasked (a restart)

const galaxia = await Galaxia.connect();
const host = $("term");
const term = new Terminal({
  cursorBlink: true,
  fontSize: 13,
  fontFamily: "ui-monospace, SFMono-Regular, Menlo, Consolas, monospace",
  scrollback: 5000,
  allowProposedApi: false,
  theme: theme(),
  linkHandler: { activate: (ev, uri) => openLink(ev, uri) },   // a link a program marks (OSC 8)
});
const fit = new FitAddon();
term.loadAddon(fit);
term.loadAddon(new WebLinksAddon((ev, uri) => openLink(ev, uri)));   // an address it prints
term.open(host);
try {                                   // drawn with WebGL where the browser has it; the DOM draws once it is lost
  const gl = new WebglAddon();
  gl.onContextLoss(() => gl.dispose());
  term.loadAddon(gl);
} catch {
  /* no WebGL here: the DOM draws */
}
window.terminal = term;                 // (its tests read what it shows)

// ---------------------------------------------------------------- the shell: what it prints, its end

const st = {
  at: 0,              // the byte of what it printed drawn last
  shell: "",          // the shell drawn (each one started its own id): another's bytes are drawn anew, not after these
  stream: null,       // the stream read now
  running: false,     // its shell runs, its stream read
  exited: null,       // its exit code, once it has ended
  tries: 0,
  hidden: false,      // out of sight, its stream let go of
  retry: 0,
};

/** What the shell prints, from the byte drawn last, until it ends or the stream is let go of; one that ends unasked (the
 * backend started again, the dashboard gone) opened again after a while. */
async function follow() {
  if (st.stream || st.hidden || st.exited !== null) return;
  clearTimeout(st.retry);
  const s = galaxia.stream("out", { since: st.at, shell: st.shell, cols: term.cols, rows: term.rows });
  st.stream = s;
  document.body.dataset.stream = "on";  // (whether it is read now: its tests look)
  let first = true,
    ended = false,
    refused = false;
  try {
    for await (const { head, data } of s) {
      if (st.stream !== s) break;
      if (first) {
        first = false;
        began(head);
      }
      if (head.reset) term.reset();
      if (data && data.length) term.write(data);
      if (typeof head.at === "number") st.at = head.at;
      if (head.exited !== undefined) {
        ended = true;
        exited(head.exited);
      }
    }
  } catch (e) {
    // refused (its folder gone: the backend's Invalid): said, not asked again; else (the backend or the dashboard
    // starting again) said only of a shell never drawn, and asked again
    refused = first && e && e.kind === "invalid";
    if (first && (refused || !st.shell)) failed(e);
  }
  if (st.stream !== s) return;
  st.stream = null;
  st.running = false;
  document.body.dataset.stream = "off";
  if (!ended && !refused && !st.hidden) st.retry = setTimeout(follow, RETRY[Math.min(st.tries++, RETRY.length - 1)]);
}

/** Its stream's first frame: the shell drawn from the start, if it is another than the one drawn; the folder named;
 * its size told (a shell started before the panel fitted it); the keys given it, if this is its first panel. */
function began(head) {
  st.tries = 0;
  st.running = true;
  if (head.shell) st.shell = head.shell;
  if (head.path) {
    $("path-text").textContent = head.path;
    $("path").title = head.path;
    document.title = `Terminal · ${head.path}`;
  }
  cover(null);
  sized = "";                           // (a shell started since may be of another size)
  void sizeSoon();
  document.body.dataset.ready = "1";
  if (head.fresh) focus();
}

/** The shell ended: how, said -- its status, or the signal that ended it (a negative code) -- with Start again. (Where
 * it exited cleanly the app closes the Terminal, on a dashboard that lets it: this is seen a moment at most.) */
function exited(code) {
  st.exited = typeof code === "number" ? code : -1;
  st.running = false;
  const how = st.exited < 0 ? `signal ${-st.exited}` : `status ${st.exited}`;
  const state = $("state");
  state.hidden = false;
  state.textContent = st.exited < 0 ? `Ended (${how})` : `Exited (${how})`;
  cover(st.exited < 0 ? `The shell was ended (${how}).` : `The shell exited (${how}).`);
}

function failed(e) {
  cover("The shell did not start.", (e && e.message) || String(e));
}

/** What covers the terminal: why its shell doesn't run, with Start again; none (null) while it does. */
function cover(text, err) {
  $("cover").hidden = text === null;
  $("cover-text").textContent = text || "";
  $("cover-err").hidden = !err;
  $("cover-err").textContent = err || "";
  if (text === null) $("state").hidden = true;
}

$("again").addEventListener("click", async () => {
  const b = $("again");
  b.disabled = true;
  try {
    await galaxia.request("start", { cols: term.cols, rows: term.rows });
    st.exited = null;
    st.stream?.close();
    st.stream = null;
    void follow();
    focus();
  } catch (e) {
    failed(e);
  } finally {
    b.disabled = false;
  }
});

// ---------------------------------------------------------------- what is typed, its size

const unsent = [];
let sending = false;
const encoder = new TextEncoder();

/** Bytes for the shell, in order: one request at a time (two at once could arrive swapped), what is typed while one is
 * on its way sent together in the next. */
function type(bytes) {
  if (!bytes.length || st.exited !== null) return;
  unsent.push(bytes);
  if (!sending) void send();
}

async function send() {
  sending = true;
  while (unsent.length) {
    const parts = unsent.splice(0),
      all = new Uint8Array(parts.reduce((n, p) => n + p.length, 0));
    let at = 0;
    for (const p of parts) {
      all.set(p, at);
      at += p.length;
    }
    try {
      await galaxia.request("in", all);
    } catch {
      /* its stream says how it went */
    }
  }
  sending = false;
}

term.onData((d) => {
  d = dropBareMoves(d);
  if (d) type(encoder.encode(d));
});
term.onBinary((d) => type(Uint8Array.from(d, (c) => c.charCodeAt(0) & 255)));   // a mouse report, byte by byte

let sizing = false,
  sized = "";
/** Its size told the shell, once the one on its way is answered (a drag's many sizes: the last one). */
async function sizeSoon() {
  if (sizing || !st.running) return;
  sizing = true;
  try {
    while (st.running && sized !== `${term.cols}x${term.rows}`) {
      const want = `${term.cols}x${term.rows}`;
      await galaxia.request("size", { cols: term.cols, rows: term.rows }).catch(() => {});
      sized = want;
    }
  } finally {
    sizing = false;
  }
}
term.onResize(() => void sizeSoon());

function fitted() {
  if (!host.clientWidth || !host.clientHeight) return;
  try {
    fit.fit();
  } catch {
    /* not drawn yet */
  }
}
new ResizeObserver(fitted).observe(host);

// ---------------------------------------------------------------- out of sight, and back

let inView = true;
/** Whether the panel's frame is drawn: a frame held out of sight (its tab not shown) is in no view (Chromium's and
 * WebKit's IntersectionObserver say), and has no size (Firefox's). */
const shown = () => inView && window.innerWidth > 0 && window.innerHeight > 0;
/** Out of sight: its stream let go of at once (a frame out of sight may have its timers held back, so it waits for
 * none); in sight again, read on from where it was -- only what came meanwhile, so a quick look away costs little. */
function seen() {
  if (shown()) {
    if (st.hidden) {
      st.hidden = false;
      fitted();
      void follow();
    }
  } else if (!st.hidden) {
    st.hidden = true;
    clearTimeout(st.retry);
    const s = st.stream;
    st.stream = null;
    st.running = false;
    s?.close();
    document.body.dataset.stream = "off";
  }
}
new IntersectionObserver((seenNow) => {
  for (const e of seenNow) inView = e.isIntersecting;
  seen();
}).observe(document.body);
window.addEventListener("resize", seen);
setInterval(seen, 1000);

// ---------------------------------------------------------------- keys, focus, links, the theme

// ⌃Tab and ⌃⇧Tab are the page's (the next screen tab, in the desktop app), not the terminal's: left alone here, the panel
// kit passes them on. Every other key is the terminal's to take -- Esc and Ctrl keys a shell uses -- and what it leaves
// alone (⌘ keys on a Mac) the kit passes on too.
term.attachCustomKeyEventHandler((ev) => !(ev.ctrlKey && !ev.metaKey && !ev.altKey && ev.key === "Tab"));

/** The keys to the terminal: the page asked to focus the panel's frame first, which Firefox won't let the frame's own
 * script do. WebKit (Safari) lets the script of a frame from another origin than the page's focus nothing of its own
 * until the user has used the frame: there the frame gets the keys but its terminal doesn't, and they come to its body
 * -- `bodyKey` gives them to the terminal. */
function focus() {
  term.focus();
  if (galaxia.has("ui.requestFocus")) galaxia.ui.requestFocus().then(() => term.focus(), () => {});
}

/** A key that comes to the panel while nothing in it is focused (its frame has the keys, its terminal not: above) is the
 * terminal's. The key is the user using the frame, so the terminal can be focused now; then a copy of the key is given
 * to it, as it would have been had it had the focus (the key itself was aimed at the body). What the terminal takes
 * stops there; what it leaves alone (the page's keys) goes on as it came, for the panel kit to pass on. */
function bodyKey(ev) {
  const area = term.textarea;
  if (!ev.isTrusted || ev.defaultPrevented || !area || document.activeElement !== document.body) return;
  term.focus();
  if (document.activeElement !== area) return;
  const copy = new KeyboardEvent("keydown", {
    key: ev.key, code: ev.code, location: ev.location, repeat: ev.repeat, isComposing: ev.isComposing,
    ctrlKey: ev.ctrlKey, shiftKey: ev.shiftKey, altKey: ev.altKey, metaKey: ev.metaKey, cancelable: true,
  });
  for (const legacy of ["keyCode", "which", "charCode"])   // (xterm reads them; a new event's are 0)
    Object.defineProperty(copy, legacy, { value: ev[legacy] });
  area.dispatchEvent(copy);   // (not bubbling: the kit hears only the key itself)
  if (copy.defaultPrevented) {
    ev.preventDefault();      // (its keypress too: the terminal has it already)
    ev.stopImmediatePropagation();
  }
}
window.addEventListener("keydown", bodyKey, true);

/** A link in the terminal clicked: a link to something in an app (ag://) opened there; a web page, as the page opened
 * one from a terminal of its own -- in a window of the browser's, once asked. */
function openLink(ev, uri) {
  if (/^ag:\/\//i.test(uri)) {
    galaxia.ui.link(uri).catch(() => {});
    return;
  }
  if (!/^https?:\/\//i.test(uri)) return;
  if (!confirm(`Do you want to navigate to ${uri}?\n\nWARNING: This link could potentially be dangerous`)) return;
  const w = window.open();
  if (w) {
    try {
      w.opener = null;
    } catch {
      /* as it is */
    }
    w.location.href = uri;
  }
}

galaxia.ui.theme(() => {
  term.options.theme = theme();
});

fitted();
void follow();
