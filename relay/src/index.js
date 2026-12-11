// Rota Curitiba live relay
// One Durable Object keeps a single socket.io (EIO 3) connection to the URBS live feed while
// someone is using it, remembers the latest position of every bus, and answers
// GET /live?l=621,703 with only the buses of those lines (a few KB instead of ~3.6 MB/min).
// It disconnects from URBS after IDLE_MS without requests, so it costs nothing when unused.

import { connect } from "cloudflare:sockets";
import { newVapidKeys, sendPush, validSubscription } from "./push.js";

const IDLE_MS = 10 * 60 * 1000;     // at night, drop the URBS connection after 10 min without requests
/* During the day it stays connected even when nobody is using the app, so the first person never waits ~40 s for URBS's first
   round of positions. 5:30–24:00 in Curitiba (UTC−3, no daylight saving) is ~8,500 GB-s a day of the free plan's 13,000. */
const DAY_FROM = 5.5, DAY_TO = 24;
const curitibaHour = (ms = Date.now()) => (((ms / 3600000 - 3) % 24) + 24) % 24;
const daytime = (ms = Date.now()) => { const h = curitibaHour(ms); return h >= DAY_FROM && h < DAY_TO; };
const nextMorning = (ms = Date.now()) => { const h = curitibaHour(ms); return ms + ((DAY_FROM - h + 24) % 24 || 24) * 3600000; };
const STALE_MS = 12 * 60 * 1000;    // forget buses not heard from for 12 min (at night many report only every 3–7 min)
const SAVE_MS = 30 * 1000;          // keep a copy of the positions in storage: a restart (redeploy, eviction) then
                                    // starts from them instead of an empty map while URBS sends its first round (~40 s)

export default {
  async fetch(req, env) {
    const url = new URL(req.url);
    const cors = corsHeaders(req, env);
    if (req.method === "OPTIONS") return new Response(null, { status: 204, headers: cors });
    if (url.pathname === "/" ) return new Response("Rota Curitiba live relay. Use /live?l=621,703\n", { headers: cors });
    let stub;
    if (url.pathname === "/vapid" || url.pathname === "/alert") stub = env.ALERTS.get(env.ALERTS.idFromName("alerts"));
    else if (url.pathname === "/live" || url.pathname === "/status") stub = env.FEED.get(env.FEED.idFromName("urbs"));
    else return new Response("Not found", { status: 404, headers: cors });
    const r = await stub.fetch(req);
    const h = new Headers(r.headers); for (const [k, v] of Object.entries(cors)) h.set(k, v);
    return new Response(r.body, { status: r.status, headers: h });
  },
};

function corsHeaders(req, env) {
  const origin = req.headers.get("Origin") || "";
  const allowed = (env.ALLOWED_ORIGINS || "").split(",").map(s => s.trim()).filter(Boolean);
  const ok = allowed.includes("*") || allowed.includes(origin) || /^https?:\/\/(localhost|127\.0\.0\.1)(:\d+)?$/.test(origin);
  return {
    "Access-Control-Allow-Origin": ok ? origin || "*" : allowed[0] || "null",
    "Access-Control-Allow-Methods": "GET, POST, DELETE, OPTIONS",
    "Access-Control-Allow-Headers": "Content-Type",
    "Cache-Control": "no-store",
    "Vary": "Origin",
  };
}

export class LiveFeed {
  constructor(state, env) {
    this.state = state; this.env = env;
    this.buses = new Map();          // id -> [id, line, lat, lon, "HH:MM", status, dir, nextName, nextTime, tabela, receivedMs]
    this.conn = null; this.connecting = null; this.connectedAt = 0; this.lastReq = 0;
    this.lastMsg = 0; this.mode = ""; this.err = ""; this.ping = null; this.msgs = 0;
    this.savedAt = 0; this.restoredAt = 0; this.log = [];
    state.blockConcurrencyWhile(async () => {
      try { this.log = (await state.storage.get("log")) || []; } catch (e) {}
      this.note("start");
      try {
        const s = await state.storage.get("buses");
        if (s && Date.now() - s.t < STALE_MS) { for (const b of s.b) this.buses.set(b[0], b); this.restoredAt = s.t; this.savedAt = Date.now(); }
      } catch (e) {}
    });
  }

  // what happened when (restarts, disconnections), kept in storage and shown on /status, to find why the feed pauses
  note(ev) { this.log.push([Date.now(), ev, this.msgs, this.lastMsg]); if (this.log.length > 60) this.log.splice(0, this.log.length - 60);
    this.state.storage.put("log", this.log).catch(() => {}); }

  save() {
    if (Date.now() - this.savedAt < SAVE_MS) return;
    this.savedAt = Date.now();
    this.state.storage.put("buses", { t: Date.now(), b: [...this.buses.values()] }).catch(() => {});
  }

  async fetch(req) {
    const url = new URL(req.url);
    this.lastReq = Date.now();
    await this.state.storage.setAlarm(Date.now() + 60 * 1000);
    this.ensure();
    if (url.pathname === "/status") {
      return json({ connected: !!this.conn, mode: this.mode, since: this.connectedAt, lastMsg: this.lastMsg, msgs: this.msgs, buses: this.buses.size, restored: this.restoredAt, err: this.err,
        log: this.log.map(([t, ev, m, l]) => [new Date(t - 3 * 3600000).toISOString().slice(5, 19).replace("T", " "), ev, m, l ? Math.round((t - l) / 1000) + " s since last message" : ""]) });
    }
    const lines = new Set((url.searchParams.get("l") || "").split(",").map(s => s.trim()).filter(Boolean).slice(0, 40));
    const now = Date.now(), out = [];
    for (const [id, b] of this.buses) {
      if (now - b[10] > STALE_MS) { this.buses.delete(id); continue; }
      if (lines.has(b[1])) out.push(b.slice(0, 10));
    }
    // warm: true once a full city-wide round (~1 min) has been received since connecting, or positions saved
    // less than 90 s before a restart were restored (newer ones replace them as they arrive)
    const warm = (!!this.conn && now - this.connectedAt > 70 * 1000) || (this.restoredAt > 0 && now - this.restoredAt < 90 * 1000);
    return json({ t: now, ok: !!this.conn || (warm && out.length > 0), warm, b: out });
  }

  async alarm() {
    if (!daytime() && Date.now() - this.lastReq > IDLE_MS) {           // night and unused: disconnect until the morning
      this.close("idle"); await this.state.storage.setAlarm(nextMorning()); return;
    }
    await this.state.storage.setAlarm(Date.now() + 30 * 1000);
    /* URBS sends every bus's position in a burst about once a minute: none for 2½ min means the feed is stuck, even if the
       connection still answers pings. Reconnect. */
    if (this.conn && Date.now() - Math.max(this.lastPos || 0, this.connectedAt) > 150 * 1000) this.close("no positions for 2½ min");
    this.ensure();
  }

  ensure() {
    if (this.conn || this.connecting) return;
    this.connecting = this.open().then(c => { this.conn = c; this.connectedAt = Date.now(); this.lastMsg = Date.now(); this.err = ""; this.note("connected (" + this.mode + ")"); })
      .catch(e => { this.err = String(e && e.message || e); this.note("connect failed: " + this.err); })
      .finally(() => { this.connecting = null; });
  }

  close(why) {
    if (this.ping) clearInterval(this.ping); this.ping = null;
    try { this.conn && this.conn.close(); } catch (e) {}
    if (this.conn || why) this.note("close: " + (why || "") + " (connected " + Math.round((Date.now() - this.connectedAt) / 60000) + " min)");
    this.conn = null; if (why) this.err = why;
  }

  async open() {
    const host = this.env.URBS_HOST || "transporteservico.urbs.curitiba.pr.gov.br";
    const port = +(this.env.URBS_PORT || 3000);
    const tls = (this.env.URBS_TLS || "on") === "on";
    const origin = this.env.SITE_ORIGIN || "https://arthurpmm.github.io";
    let c = null;
    const handlers = { message: t => this.onText(t, x => c && c.send(x)), close: () => { if (this.conn === c) this.close("closed by server"); } };
    if ((this.env.MODE || "auto") !== "tcp") {
      try { c = await openFetchWS(host, port, tls, origin, handlers); this.mode = "websocket"; }
      catch (e) { this.err = "websocket: " + (e && e.message || e); }
    }
    if (!c) { c = await openTcpWS(host, port, tls, origin, handlers); this.mode = "tcp"; }
    return c;
  }

  onText(t, send) {
    this.lastMsg = Date.now(); this.msgs++;
    if (t[0] === "0") {                                  // engine.io open: start pinging
      let iv = 25000; try { iv = JSON.parse(t.slice(1)).pingInterval || iv; } catch (e) {}
      if (this.ping) clearInterval(this.ping);
      this.ping = setInterval(() => { try { send("2"); } catch (e) {} }, iv);
      return;
    }
    if (t === "40") { try { send('42["get linha","' + (this.env.SUBSCRIBE_LINE || "203") + '"]'); } catch (e) {} return; }
    if (!t.startsWith("42[\"carro ")) return;
    let ev; try { ev = JSON.parse(t.slice(2)); } catch (e) { return; }
    const d = ev[1]; if (!d || !d.ID_VEICULO) return;
    this.lastPos = Date.now();
    if (d.RECOLHE) { this.buses.delete(d.ID_VEICULO); return; }
    const s = Array.isArray(d.SENTIDO) ? d.SENTIDO : [];
    const st = /ATRAS/i.test(d.SITUACAO || "") ? "late" : /ADIANT/i.test(d.SITUACAO || "") ? "early" : /HOR/i.test(d.SITUACAO || "") ? "ok" : "";
    this.buses.set(d.ID_VEICULO, [d.ID_VEICULO, String(d.COD_LINHA), Math.round(+d.LAT * 1e5) / 1e5, Math.round(+d.LON * 1e5) / 1e5, d.DTHR || "", st, d.SENT || "", s[1] || "", s[2] || "", d.TABELA || "", Date.now()]);
    this.save();
  }
}

const json = o => new Response(JSON.stringify(o), { headers: { "Content-Type": "application/json" } });
const PATH = "/socket.io/?EIO=3&transport=websocket";
const UA = "RotaCuritiba-relay (+https://github.com/arthurpmm/rota-curitiba)";

// --- 1) the runtime's own WebSocket client
async function openFetchWS(host, port, tls, origin, h) {
  const r = await fetch((tls ? "https://" : "http://") + host + ":" + port + PATH, { headers: { Upgrade: "websocket", Origin: origin, "User-Agent": UA } });
  const ws = r.webSocket; if (!ws) throw new Error("no upgrade (HTTP " + r.status + ")");
  ws.accept();
  const c = { send: t => ws.send(t), close: () => { try { ws.close(1000); } catch (e) {} } };
  ws.addEventListener("message", e => h.message(typeof e.data === "string" ? e.data : new TextDecoder().decode(e.data)));
  ws.addEventListener("close", () => h.close()); ws.addEventListener("error", () => h.close());
  return c;
}

// --- 2) fallback: WebSocket spoken by hand over a TCP socket (works on any port)
async function openTcpWS(host, port, tls, origin, h) {
  const sock = connect({ hostname: host, port }, { secureTransport: tls ? "on" : "off" });
  const w = sock.writable.getWriter(), rd = sock.readable.getReader();
  const key = btoa(String.fromCharCode(...crypto.getRandomValues(new Uint8Array(16))));
  await w.write(new TextEncoder().encode(`GET ${PATH} HTTP/1.1\r\nHost: ${host}:${port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: ${key}\r\nSec-WebSocket-Version: 13\r\nOrigin: ${origin}\r\nUser-Agent: ${UA}\r\n\r\n`));
  // read the HTTP response head
  /* incoming bytes: one growing store read from `st`; appending no longer copies everything received so far (URBS sends
     ~2,700 positions in one burst a minute, and copying the whole buffer on every chunk added up) */
  let store = new Uint8Array(1 << 16), st = 0, en = 0;
  const avail = () => en - st, at = i => store[st + i], view = (a, b) => store.subarray(st + a, st + b), drop = n => { st += n; if (st === en) st = en = 0; };
  const more = async () => { const { value, done } = await rd.read(); if (done) throw new Error("socket closed");
    if (en + value.length > store.length) { const keep = en - st, ns = new Uint8Array(Math.max(store.length, (keep + value.length) * 2)); ns.set(store.subarray(st, en)); store = ns; st = 0; en = keep; }
    store.set(value, en); en += value.length; };
  let end = -1;
  while ((end = indexOfCRLF2(view(0, avail()))) < 0) { await more(); if (avail() > 16384) throw new Error("bad handshake"); }
  const head = new TextDecoder().decode(view(0, end));
  if (!/^HTTP\/1\.1 101/.test(head)) throw new Error("handshake: " + head.split("\r\n")[0]);
  drop(end + 4);
  let closed = false;
  const sendFrame = (op, payload) => {
    const n = payload.length, hdr = n < 126 ? 2 : n < 65536 ? 4 : 10;
    const f = new Uint8Array(hdr + 4 + n); f[0] = 0x80 | op;
    if (n < 126) f[1] = 0x80 | n; else if (n < 65536) { f[1] = 0x80 | 126; f[2] = n >> 8; f[3] = n & 255; }
    else { f[1] = 0x80 | 127; for (let i = 0; i < 8; i++) f[2 + i] = i < 4 ? 0 : (n >>> ((7 - i) * 8)) & 255; }
    const m = crypto.getRandomValues(new Uint8Array(4)); f.set(m, hdr);
    for (let i = 0; i < n; i++) f[hdr + 4 + i] = payload[i] ^ m[i & 3];
    return w.write(f);
  };
  const c = {
    send: t => { if (!closed) sendFrame(1, new TextEncoder().encode(t)).catch(() => {}); },
    close: () => { if (closed) return; closed = true; sendFrame(8, new Uint8Array(0)).catch(() => {}).finally(() => { try { sock.close(); } catch (e) {} }); },
  };
  setTimeout(async () => {
    const dec = new TextDecoder(); let parts = [], partOp = 0;
    try {
      for (;;) {
        while (avail() < 2) await more();
        const b0 = at(0), b1 = at(1); let len = b1 & 127, off = 2;
        if (len === 126) { while (avail() < 4) await more(); len = (at(2) << 8) | at(3); off = 4; }
        else if (len === 127) { while (avail() < 10) await more(); len = 0; for (let i = 2; i < 10; i++) len = len * 256 + at(i); off = 10; }
        const masked = b1 & 128; const mk = masked ? 4 : 0;
        while (avail() < off + mk + len) await more();
        let p = view(off + mk, off + mk + len).slice();
        if (masked) { const m = view(off, off + 4); for (let i = 0; i < p.length; i++) p[i] ^= m[i & 3]; }
        drop(off + mk + len);
        const op = b0 & 15, fin = b0 & 128;
        if (op === 8) break;
        if (op === 9) { sendFrame(10, p).catch(() => {}); continue; }
        if (op === 10) continue;
        if (op === 1 || op === 2) { partOp = op; parts = [p]; } else if (op === 0) parts.push(p);
        if (fin && parts.length) {
          let all = parts[0]; if (parts.length > 1) { const tot = parts.reduce((a, x) => a + x.length, 0); all = new Uint8Array(tot); let o = 0; for (const x of parts) { all.set(x, o); o += x.length; } }
          parts = []; if (partOp === 1) h.message(dec.decode(all));
        }
      }
    } catch (e) {}
    closed = true; try { sock.close(); } catch (e) {}
    h.close();
  }, 0);
  return c;
}
function indexOfCRLF2(b) { for (let i = 0; i + 3 < b.length; i++) if (b[i] === 13 && b[i + 1] === 10 && b[i + 2] === 13 && b[i + 3] === 10) return i; return -1; }

// Leave alerts: the app sends its push subscription and the times to notify; this object sends
// the notifications at those times (it wakes itself with an alarm), then forgets them.
export class Alerts {
  constructor(state, env) { this.state = state; this.env = env; }
  async keys() {
    let k = await this.state.storage.get("vapid");
    if (!k) { k = await newVapidKeys(); await this.state.storage.put("vapid", k); }
    return k;
  }
  async fetch(req) {
    const url = new URL(req.url);
    if (url.pathname === "/vapid") return json({ key: (await this.keys()).pub });
    if (req.method === "DELETE") { const id = url.searchParams.get("id") || ""; if (/^[\w-]{8,64}$/.test(id)) await this.state.storage.delete("a:" + id); return json({ ok: true }); }
    if (req.method !== "POST") return new Response("Method not allowed", { status: 405 });
    let a; try { a = await req.json(); } catch (e) { return json({ ok: false, err: "bad json" }); }
    const now = Date.now();
    if (!a || !/^[\w-]{8,64}$/.test(a.id || "") || !validSubscription(a.sub || {}) || !Array.isArray(a.items) || a.items.length > 4) return json({ ok: false, err: "bad alert" });
    const items = a.items.filter(i => i && +i.t > now - 60000 && +i.t < now + 6 * 3600 * 1000).map(i => ({ t: +i.t, title: String(i.title || "").slice(0, 120), body: String(i.body || "").slice(0, 300), tag: String(i.tag || "leave").slice(0, 40), sent: false }));
    const old = await this.state.storage.get("a:" + a.id);
    if (old) for (const i of items) { const o = old.items.find(x => x.tag === i.tag && x.sent); if (o) i.sent = true; }   // never send the same step twice
    await this.state.storage.put("a:" + a.id, { sub: a.sub, items, url: String(a.url || "").slice(0, 300) });
    await this.schedule();
    return json({ ok: true });
  }
  async schedule() {
    const all = await this.state.storage.list({ prefix: "a:" }); let next = Infinity;
    for (const v of all.values()) for (const i of v.items) if (!i.sent) next = Math.min(next, i.t);
    if (next < Infinity) await this.state.storage.setAlarm(Math.max(Date.now() + 500, next)); else await this.state.storage.deleteAlarm();
  }
  async alarm() {
    const now = Date.now(), keys = await this.keys(), subject = this.env.PUSH_SUBJECT || "https://arthurpmm.github.io/rota-curitiba/";
    const all = await this.state.storage.list({ prefix: "a:" });
    for (const [k, v] of all) {
      let changed = false;
      for (const i of v.items) {
        if (i.sent || i.t > now + 2000) continue;
        i.sent = true; changed = true;
        if (now - i.t > 10 * 60 * 1000) continue;                     // too late to be useful
        try { const r = await sendPush(v.sub, { title: i.title, body: i.body, tag: i.tag, url: v.url }, keys, subject); if (r.status === 404 || r.status === 410) { v.items = []; } } catch (e) {}
      }
      if (v.items.every(i => i.sent)) await this.state.storage.delete(k); else if (changed) await this.state.storage.put(k, v);
    }
    await this.schedule();
  }
}
