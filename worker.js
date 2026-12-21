// Cloudflare Worker: общий аккаунт (Telegram + браузер), лимиты, безопасность и индекс алертов.
// Нужны: KV-привязка DB, секреты BOT_TOKEN и CRON_KEY.
const ALLOWED_ORIGINS = new Set([
  "https://wandering-grass-39c4.giragonra.workers.dev",
  "http://localhost:3000",
  "http://127.0.0.1:5500"
]);
const MAX_STATE_BYTES = 20000;
const RATE_LIMIT_WINDOW_SEC = 60;
const RATE_LIMIT_MAX_PUTS = 30;
const enc = new TextEncoder();

function corsHeaders(req) {
  const origin = req.headers.get("Origin") || "";
  const allowOrigin = ALLOWED_ORIGINS.has(origin) || origin.endsWith(".github.io")
    ? origin
    : "https://wandering-grass-39c4.giragonra.workers.dev";
  return {
    "Access-Control-Allow-Origin": allowOrigin,
    "Access-Control-Allow-Headers": "Authorization,Content-Type",
    "Access-Control-Allow-Methods": "GET,PUT,POST,OPTIONS",
    "Vary": "Origin"
  };
}

async function hmac(key, text) {
  const k = await crypto.subtle.importKey(
    "raw",
    typeof key === "string" ? enc.encode(key) : key,
    { name: "HMAC", hash: "SHA-256" },
    false,
    ["sign"]
  );
  return new Uint8Array(await crypto.subtle.sign("HMAC", k, enc.encode(text)));
}

const hex = b => [...b].map(x => x.toString(16).padStart(2, "0")).join("");

function reply(req, data, status = 200) {
  return Response.json(data, { status, headers: corsHeaders(req) });
}

async function userId(auth, env) {
  const now = Date.now() / 1000;
  if (auth.startsWith("tma ")) {
    const p = new URLSearchParams(auth.slice(4));
    const hash = p.get("hash") || "";
    const authDate = Number(p.get("auth_date") || 0);
    p.delete("hash");
    const check = [...p].map(([k, v]) => `${k}=${v}`).sort().join("\n");
    const secret = await hmac("WebAppData", env.BOT_TOKEN);
    if (!hash || hex(await hmac(secret, check)) !== hash) return null;
    if (!authDate || now - authDate > 86400 || authDate > now + 60) return null;
    const rawUser = p.get("user");
    if (!rawUser) return null;
    const parsed = JSON.parse(rawUser);
    return parsed?.id ? Number(parsed.id) : null;
  }
  if (auth.startsWith("key ")) {
    const [id, exp, sig] = auth.slice(4).split(".");
    if (!id || !exp || !sig || Number(exp) < now) return null;
    const expected = hex(await hmac(env.BOT_TOKEN, `web:${id}.${exp}`));
    if (sig !== expected) return null;
    return Number(id);
  }
  return null;
}

function sanitizeState(raw, prev) {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return null;
  const num = (v, fb, min, max) => {
    const n = Number(v);
    if (!Number.isFinite(n)) return fb;
    return Math.min(max, Math.max(min, n));
  };
  const buys = Array.isArray(raw.buys)
    ? raw.buys.slice(0, 40).filter(x => Array.isArray(x) && typeof x[0] === "string").map(x => [x[0].slice(0, 120), num(x[1], 0, 0, 1e9), String(x[2] || "").slice(0, 32)])
    : [];
  const alerts = Array.isArray(raw.alerts)
    ? raw.alerts.slice(-20).filter(x => Array.isArray(x) && typeof x[0] === "string").map(x => [x[0].slice(0, 120), Math.round(num(x[1], 0, 1, 1e8))])
    : [];
  const inv = Array.isArray(raw.inv)
    ? raw.inv.slice(0, 40).filter(x => Array.isArray(x) && typeof x[0] === "string").map(x => [x[0].slice(0, 120), Math.round(num(x[1], 0, 0, 1e8))])
    : [];
  return {
    since: typeof raw.since === "string" ? raw.since.slice(0, 40) : (prev?.since || new Date().toISOString()),
    buys,
    alerts,
    fast: Boolean(raw.fast),
    vmoney: Math.round(num(raw.vmoney, prev?.vmoney ?? 500, 0, 1e9)),
    vlast: num(raw.vlast, prev?.vlast ?? Date.now(), 0, Date.now() + 86400000),
    inv,
    muted: Boolean(raw.muted),
    anim: raw.anim !== false,
    sound: raw.sound !== false,
    lang: ["ru", "en"].includes(raw.lang) ? raw.lang : "",
    auto: ["ru", "en"].includes(raw.auto) ? raw.auto : "ru",
    name: typeof raw.name === "string" ? raw.name.slice(0, 80) : (prev?.name || ""),
    photo: typeof raw.photo === "string" && raw.photo.startsWith("https://") ? raw.photo.slice(0, 300) : ""
  };
}

async function syncAlertIndex(env, id, state) {
  const idx = (await env.DB.get("alerts_idx", "json")) || {};
  if (state.alerts.length && !state.muted) {
    idx[id] = { alerts: state.alerts, lang: state.lang || state.auto || "ru" };
  } else {
    delete idx[id];
  }
  await env.DB.put("alerts_idx", JSON.stringify(idx));
}

async function checkRateLimit(env, id) {
  const bucket = Math.floor(Date.now() / 1000 / RATE_LIMIT_WINDOW_SEC);
  const k = `rl:${id}:${bucket}`;
  const cur = Number((await env.DB.get(k)) || 0);
  if (cur >= RATE_LIMIT_MAX_PUTS) return false;
  await env.DB.put(k, String(cur + 1), { expirationTtl: RATE_LIMIT_WINDOW_SEC * 2 });
  return true;
}

export default {
  async fetch(req, env) {
    if (req.method === "OPTIONS") return new Response(null, { headers: corsHeaders(req) });
    const path = new URL(req.url).pathname;

    if (path === "/state") {
      const id = await userId(req.headers.get("Authorization") || "", env);
      if (!id) return reply(req, { error: "auth" }, 401);

      if (req.method === "PUT") {
        const text = await req.text();
        if (enc.encode(text).length > MAX_STATE_BYTES) return reply(req, { error: "size" }, 413);
        if (!(await checkRateLimit(env, id))) return reply(req, { error: "rate_limit" }, 429);
        let parsed;
        try { parsed = JSON.parse(text); } catch { return reply(req, { error: "json" }, 400); }
        const prev = await env.DB.get("u:" + id, "json");
        const next = sanitizeState(parsed, prev);
        if (!next) return reply(req, { error: "schema" }, 400);
        await env.DB.put("u:" + id, JSON.stringify(next));
        await syncAlertIndex(env, String(id), next);
        return reply(req, { ok: true });
      }

      const exp = Math.floor(Date.now() / 1000) + 90 * 86400;
      const token = `${id}.${exp}.${hex(await hmac(env.BOT_TOKEN, `web:${id}.${exp}`))}`;
      return reply(req, { state: await env.DB.get("u:" + id, "json"), token });
    }

    if (req.headers.get("x-key") !== env.CRON_KEY) return reply(req, { error: "auth" }, 401);

    if (path === "/alerts") {
      const idx = (await env.DB.get("alerts_idx", "json")) || {};
      const users = Object.entries(idx).map(([id, v]) => ({ id, alerts: v.alerts, lang: v.lang }));
      return reply(req, users);
    }

    if (path === "/fired") {
      const { id, name, target } = await req.json();
      const s = await env.DB.get("u:" + id, "json");
      if (s) {
        s.alerts = (s.alerts || []).filter(a => !(a[0] === name && a[1] === target));
        await env.DB.put("u:" + id, JSON.stringify(s));
        await syncAlertIndex(env, String(id), s);
      }
      return reply(req, { ok: true });
    }

    return reply(req, { error: "not found" }, 404);
  }
};