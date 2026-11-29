// Народный словарь TeraTTS — сборщик (Cloudflare Worker + D1). Только принимает голоса и отдаёт их сводку
// задаче GitHub Actions (tools/build.py), которая раз в сутки собирает словарь и выкладывает его в этот репозиторий.
//
// POST /v1/submit  {"v":1, "install":"<uuid>", "words":[["стены","стен+ы"], …]}  — до 500 слов за раз
// GET  /v1/export?after=<слово>  (Authorization: Bearer EXPORT_TOKEN) — сводка: слово, ударение, устройств, подсетей
// POST /v1/dispute {"v":1, "install":"<uuid>", "words":["стены", …]} — «не согласен» со словом народного словаря
// GET  /v1/disputes (Authorization: Bearer EXPORT_TOKEN) — слово и сколько устройств с ним не согласны
//
// Хранится только хэш номера установки и хэш подсети (с солью SALT), не сами номер и адрес.

const MAX_WORDS = 500;
const MAX_BODY = 64 * 1024;
const DEVICE_PER_DAY = 2000;
const NET_PER_DAY = 20000;
const EXPORT_PAGE = 20000;
const VOWELS = "аеёиоуыэюя";
const WORD = /^[а-яё]{2,40}(-[а-яё]{1,40})?$/;
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;

const json = (obj, status = 200) =>
  new Response(JSON.stringify(obj), { status, headers: { "content-type": "application/json; charset=utf-8" } });

async function sha(salt, s) {
  const d = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(salt + "\u0000" + s));
  return [...new Uint8Array(d)].slice(0, 16).map((b) => b.toString(16).padStart(2, "0")).join("");
}

export function subnet(ip) {
  if (!ip) return "?";
  if (ip.includes(":")) return ip.split(":").slice(0, 3).join(":") + "::/48";
  return ip.split(".").slice(0, 3).join(".") + ".0/24";
}

const plain = (s) => s.replaceAll("+", "").replaceAll("ё", "е");

// [слово, «сл+ово»] → то же, проверенное, или null
export function clean(pair) {
  if (!Array.isArray(pair) || pair.length !== 2) return null;
  let [w, s] = pair;
  if (typeof w !== "string" || typeof s !== "string") return null;
  w = w.trim().toLowerCase();
  s = s.trim().toLowerCase();
  if (!WORD.test(w)) return null;
  if ((s.match(/\+/g) || []).length !== 1) return null;
  const at = s.indexOf("+");
  if (at + 1 >= s.length || !VOWELS.includes(s[at + 1])) return null;
  if (!WORD.test(s.replace("+", ""))) return null;
  if (plain(s) !== plain(w)) return null;
  return [plain(w), s];
}

async function bump(db, who, day, n, limit) {
  const row = await db.prepare("SELECT n FROM daily WHERE who = ? AND day = ?").bind(who, day).first();
  const have = row ? row.n : 0;
  if (have + n > limit) return false;
  await db.prepare("INSERT INTO daily (who, day, n) VALUES (?, ?, ?) ON CONFLICT (who, day) DO UPDATE SET n = n + ?")
    .bind(who, day, n, n).run();
  return true;
}

async function submit(req, env) {
  const len = Number(req.headers.get("content-length") || 0);
  if (len > MAX_BODY) return json({ ok: false, error: "too large" }, 413);
  let body;
  try {
    const text = await req.text();
    if (text.length > MAX_BODY) return json({ ok: false, error: "too large" }, 413);
    body = JSON.parse(text);
  } catch {
    return json({ ok: false, error: "bad json" }, 400);
  }
  if (!body || body.v !== 1 || typeof body.install !== "string" || !UUID.test(body.install) || !Array.isArray(body.words))
    return json({ ok: false, error: "bad request" }, 400);
  if (body.words.length > MAX_WORDS) return json({ ok: false, error: "too many words" }, 413);
  const seen = new Map();
  for (const p of body.words) {
    const c = clean(p);
    if (c) seen.set(c[0], c[1]);
  }
  if (!seen.size) return json({ ok: true, accepted: 0 });
  const salt = env.SALT || "";
  const device = await sha(salt, "d:" + body.install);
  const net = await sha(salt, "n:" + subnet(req.headers.get("cf-connecting-ip")));
  const day = new Date().toISOString().slice(0, 10);
  if (!(await bump(env.DB, "d:" + device, day, seen.size, DEVICE_PER_DAY)) ||
      !(await bump(env.DB, "n:" + net, day, seen.size, NET_PER_DAY)))
    return json({ ok: false, error: "daily limit" }, 429);
  const now = Math.floor(Date.now() / 1000);
  const stmt = env.DB.prepare(
    "INSERT INTO votes (word, stressed, device, net, at) VALUES (?, ?, ?, ?, ?) " +
    "ON CONFLICT (word, device) DO UPDATE SET stressed = excluded.stressed, net = excluded.net, at = excluded.at");
  const batch = [...seen].map(([w, s]) => stmt.bind(w, s, device, net, now));
  for (let i = 0; i < batch.length; i += 100) await env.DB.batch(batch.slice(i, i + 100));
  return json({ ok: true, accepted: seen.size });
}

// «не согласен»: слово уходит на перепроверку (сборка снимает его, если не согласны двое и больше)
async function dispute(req, env) {
  const len = Number(req.headers.get("content-length") || 0);
  if (len > MAX_BODY) return json({ ok: false, error: "too large" }, 413);
  let body;
  try {
    const text = await req.text();
    if (text.length > MAX_BODY) return json({ ok: false, error: "too large" }, 413);
    body = JSON.parse(text);
  } catch {
    return json({ ok: false, error: "bad json" }, 400);
  }
  if (!body || body.v !== 1 || typeof body.install !== "string" || !UUID.test(body.install) || !Array.isArray(body.words))
    return json({ ok: false, error: "bad request" }, 400);
  if (body.words.length > 50) return json({ ok: false, error: "too many words" }, 413);
  const words = [...new Set(body.words.filter((w) => typeof w === "string").map((w) => plain(w.trim().toLowerCase()))
    .filter((w) => WORD.test(w)))];
  if (!words.length) return json({ ok: true, accepted: 0 });
  const salt = env.SALT || "";
  const device = await sha(salt, "d:" + body.install);
  const net = await sha(salt, "n:" + subnet(req.headers.get("cf-connecting-ip")));
  const day = new Date().toISOString().slice(0, 10);
  if (!(await bump(env.DB, "x:" + device, day, words.length, 100))) return json({ ok: false, error: "daily limit" }, 429);
  const now = Math.floor(Date.now() / 1000);
  const stmt = env.DB.prepare(
    "INSERT INTO disputes (word, device, net, at) VALUES (?, ?, ?, ?) ON CONFLICT (word, device) DO UPDATE SET at = excluded.at");
  await env.DB.batch(words.map((w) => stmt.bind(w, device, net, now)));
  return json({ ok: true, accepted: words.length });
}

async function exportDisputes(req, env) {
  const auth = req.headers.get("authorization") || "";
  if (!env.EXPORT_TOKEN || auth !== "Bearer " + env.EXPORT_TOKEN) return json({ ok: false }, 403);
  const { results } = await env.DB.prepare(
    "SELECT word, count(*) AS devices, count(DISTINCT net) AS nets FROM disputes GROUP BY word").all();
  return json({ ok: true, rows: results });
}

async function exportVotes(req, env, url) {
  const auth = req.headers.get("authorization") || "";
  if (!env.EXPORT_TOKEN || auth !== "Bearer " + env.EXPORT_TOKEN) return json({ ok: false }, 403);
  const after = url.searchParams.get("after") || "";
  const { results } = await env.DB.prepare(
    "SELECT word, stressed, count(*) AS devices, count(DISTINCT net) AS nets FROM votes " +
    "WHERE word > ? GROUP BY word, stressed ORDER BY word, stressed LIMIT ?").bind(after, EXPORT_PAGE).all();
  // страница не должна резать слово пополам: последнее слово страницы — в следующую
  let rows = results;
  let next = null;
  if (rows.length === EXPORT_PAGE) {
    const last = rows[rows.length - 1].word;
    rows = rows.filter((r) => r.word !== last);
    next = rows.length ? rows[rows.length - 1].word : null;
  }
  return json({ ok: true, rows, next });
}

export default {
  async fetch(req, env) {
    const url = new URL(req.url);
    try {
      if (req.method === "POST" && url.pathname === "/v1/submit") return await submit(req, env);
      if (req.method === "GET" && url.pathname === "/v1/export") return await exportVotes(req, env, url);
      if (req.method === "POST" && url.pathname === "/v1/dispute") return await dispute(req, env);
      if (req.method === "GET" && url.pathname === "/v1/disputes") return await exportDisputes(req, env);
      if (req.method === "GET" && url.pathname === "/") return new Response("TeraTTS: народный словарь ударений\n");
      return json({ ok: false, error: "not found" }, 404);
    } catch (e) {
      return json({ ok: false, error: "server" }, 500);
    }
  },
};
