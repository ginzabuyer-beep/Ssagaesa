// GET  /api/feedback            -> { "<deal id>": { works, expired, streak }, ... }
// POST /api/feedback {id, vote} -> { id, works, expired, streak }
//
// streak = 어떻게든 이어진 "안 돼요" 수: expired 표가 들어오면 +1, works 표가 들어오면 0.
// 10명이 연속으로 "안 돼요"를 누른 코드는 사이트와 수집기에서 내린다.
//
// 프로모 코드 "됐어요 / 안 돼요" 투표를 Upstash Redis(REST)에 저장한다.
// 수집기(collector)가 이 주소를 읽어 "안 돼요"가 쌓인 코드를 내린다.
//
// 환경변수 (Vercel → Storage → Upstash for Redis 를 프로젝트에 연결하면 자동 생성):
//   KV_REST_API_URL / KV_REST_API_TOKEN
//   (또는 UPSTASH_REDIS_REST_URL / UPSTASH_REDIS_REST_TOKEN)
//
// 저장소가 아직 없으면 503 + not_configured 로 답하고, 프런트는 브라우저 안에만 기록한다.

const crypto = require("crypto");

const HASH_KEY = "ssagaesa:feedback";
const STREAK_KEY = "ssagaesa:feedback_streak"; // hash: deal id -> consecutive "expired" votes
const VOTES = ["works", "expired"];
const ID_RE = /^[a-z0-9]{6,40}$/i;
const VOTE_TTL = 60 * 60 * 24 * 30; // one vote per visitor per deal, remembered 30 days
const RATE_LIMIT = 40;              // votes per visitor per hour
const REPORT_LIMIT = 5;             // "didn't work" votes one visitor can make count per day

function send(res, status, body) {
  res.statusCode = status;
  res.setHeader("Content-Type", "application/json; charset=utf-8");
  res.setHeader("Cache-Control", "no-store");
  res.setHeader("X-Content-Type-Options", "nosniff");
  res.end(JSON.stringify(body));
}

function store() {
  const url = (process.env.KV_REST_API_URL || process.env.UPSTASH_REDIS_REST_URL || "").trim();
  const token = (process.env.KV_REST_API_TOKEN || process.env.UPSTASH_REDIS_REST_TOKEN || "").trim();
  return url && token ? { url: url.replace(/\/+$/, ""), token } : null;
}

async function pipeline(kv, commands) {
  const resp = await fetch(kv.url + "/pipeline", {
    method: "POST",
    headers: { Authorization: `Bearer ${kv.token}`, "Content-Type": "application/json" },
    body: JSON.stringify(commands)
  });
  if (!resp.ok) throw new Error("store " + resp.status);
  const rows = await resp.json();
  return rows.map((row) => {
    if (row && row.error) throw new Error("store command failed");
    return row ? row.result : null;
  });
}

function readBody(req) {
  return new Promise((resolve) => {
    if (req.body && typeof req.body === "object" && !Buffer.isBuffer(req.body)) {
      resolve(req.body);
      return;
    }
    let raw = "";
    if (typeof req.body === "string") raw = req.body;
    if (!raw && Buffer.isBuffer(req.body)) raw = req.body.toString("utf-8");
    if (raw) {
      try { resolve(JSON.parse(raw)); } catch (e) { resolve({}); }
      return;
    }
    let data = "";
    req.on("data", (chunk) => {
      data += chunk;
      if (data.length > 2048) req.destroy();
    });
    req.on("end", () => {
      try { resolve(data ? JSON.parse(data) : {}); } catch (e) { resolve({}); }
    });
    req.on("error", () => resolve({}));
  });
}

function visitor(req, kv) {
  const forwarded = String(req.headers["x-forwarded-for"] || "").split(",")[0].trim();
  const ip = forwarded || (req.socket && req.socket.remoteAddress) || "unknown";
  // the raw address is never stored: only a salted hash
  return crypto.createHash("sha256").update(kv.token.slice(0, 16) + "|" + ip).digest("hex").slice(0, 24);
}

function count(value) {
  const n = parseInt(value, 10);
  return Number.isFinite(n) && n > 0 ? n : 0;
}

function tally(flat, streaks) {
  // HGETALL answers ["<id>:works", "3", "<id>:expired", "1", ...]
  const out = {};
  for (let i = 0; i + 1 < (flat || []).length; i += 2) {
    const [id, kind] = String(flat[i]).split(":");
    if (!ID_RE.test(id) || !VOTES.includes(kind)) continue;
    out[id] = out[id] || { works: 0, expired: 0, streak: 0 };
    out[id][kind] = count(flat[i + 1]);
  }
  // HGETALL on the streak hash answers ["<id>", "7", ...]
  for (let i = 0; i + 1 < (streaks || []).length; i += 2) {
    const id = String(streaks[i]);
    if (!ID_RE.test(id)) continue;
    out[id] = out[id] || { works: 0, expired: 0, streak: 0 };
    out[id].streak = count(streaks[i + 1]);
  }
  return out;
}

module.exports = async function handler(req, res) {
  const kv = store();
  if (!kv) {
    send(res, 503, { error: "not_configured" });
    return;
  }
  try {
    if (req.method === "GET") {
      const [flat, streaks] = await pipeline(kv, [["HGETALL", HASH_KEY], ["HGETALL", STREAK_KEY]]);
      send(res, 200, tally(flat, streaks));
      return;
    }
    if (req.method !== "POST") {
      res.setHeader("Allow", "GET, POST");
      send(res, 405, { error: "method_not_allowed" });
      return;
    }

    const body = await readBody(req);
    const id = String((body && body.id) || "");
    const vote = String((body && body.vote) || "");
    if (!ID_RE.test(id) || !VOTES.includes(vote)) {
      send(res, 400, { error: "bad_request" });
      return;
    }

    const who = visitor(req, kv);
    const voteKey = `ssagaesa:vote:${who}:${id}`;
    const rateKey = `ssagaesa:rate:${who}`;
    const [previous, used] = await pipeline(kv, [
      ["GET", voteKey],
      ["INCR", rateKey],
      ["EXPIRE", rateKey, 3600, "NX"]
    ]);
    if (count(used) > RATE_LIMIT) {
      send(res, 429, { error: "rate_limited" });
      return;
    }

    // One visitor cannot report the whole board: past a handful a day, further
    // "didn't work" votes are accepted politely but not counted.
    let counted = previous !== vote;
    if (counted && vote === "expired") {
      const reportKey = `ssagaesa:reports:${who}`;
      const [reports] = await pipeline(kv, [["INCR", reportKey], ["EXPIRE", reportKey, 86400, "NX"]]);
      if (count(reports) > REPORT_LIMIT) counted = false;
    }

    const commands = [];
    if (counted) {
      commands.push(["SET", voteKey, vote, "EX", VOTE_TTL]);
      commands.push(["HINCRBY", HASH_KEY, `${id}:${vote}`, 1]);
      if (VOTES.includes(previous)) commands.push(["HINCRBY", HASH_KEY, `${id}:${previous}`, -1]);
      // consecutive "didn't work" run: +1 on expired, back to 0 the moment someone says it works
      if (vote === "expired") commands.push(["HINCRBY", STREAK_KEY, id, 1]);
      else commands.push(["HSET", STREAK_KEY, id, 0]);
    }
    commands.push(["HMGET", HASH_KEY, `${id}:works`, `${id}:expired`]);
    commands.push(["HGET", STREAK_KEY, id]);
    const results = await pipeline(kv, commands);
    const totals = results[results.length - 2] || [];
    const streak = results[results.length - 1];
    send(res, 200, { id, works: count(totals[0]), expired: count(totals[1]), streak: count(streak) });
  } catch (err) {
    send(res, 502, { error: "store_unavailable" });
  }
};
