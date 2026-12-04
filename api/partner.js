// POST /api/partner — 셀러 제휴(딜 제출) 접수
//
// 제출된 딜은 운영자 메일로 전달되고(Resend), 투표 저장소(Upstash Redis)가
// 연결돼 있으면 목록에도 남는다. 둘 다 없으면 503 + not_configured.
//
// 환경변수 (Vercel → Settings → Environment Variables):
//   PARTNER_INBOX      제출을 받을 운영자 이메일 (필수: 메일로 받으려면)
//   RESEND_API_KEY     이미 이메일 알림에 쓰는 키
//   RESEND_FROM        기본값: 싸게사 <deals@ssagaesa.com>
//   KV_REST_API_URL / KV_REST_API_TOKEN   (선택) 제출 기록 보관 + 도배 방지

const crypto = require("crypto");

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/;
const AMAZON_RE = /^https:\/\/(?:www\.|smile\.)?(?:amazon\.com|amzn\.to|a\.co)\//i;
const CODE_RE = /^[A-Z0-9]{4,20}$/;
const DAILY_LIMIT = 5; // submissions per visitor per day

function send(res, status, body) {
  res.statusCode = status;
  res.setHeader("Content-Type", "application/json; charset=utf-8");
  res.setHeader("Cache-Control", "no-store");
  res.setHeader("X-Content-Type-Options", "nosniff");
  res.end(JSON.stringify(body));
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
      if (data.length > 8192) req.destroy();
    });
    req.on("end", () => {
      try { resolve(data ? JSON.parse(data) : {}); } catch (e) { resolve({}); }
    });
    req.on("error", () => resolve({}));
  });
}

// one line of plain text: no control characters, bounded length
function clean(value, max) {
  return String(value == null ? "" : value).replace(/[\u0000-\u001f\u007f]+/g, " ").trim().slice(0, max);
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
  return (await resp.json()).map((row) => (row ? row.result : null));
}

function validate(body) {
  const entry = {
    seller: clean(body.seller, 80),
    email: clean(body.email, 254).toLowerCase(),
    url: clean(body.url, 500),
    code: clean(body.code, 20).toUpperCase(),
    discount: parseInt(body.discount, 10),
    price: clean(body.price, 12).replace(/^\$/, ""),
    ends: clean(body.ends, 10),
    notes: clean(body.notes, 500)
  };
  const errors = [];
  if (entry.seller.length < 2) errors.push("seller");
  if (!EMAIL_RE.test(entry.email)) errors.push("email");
  if (!AMAZON_RE.test(entry.url)) errors.push("url");
  if (!CODE_RE.test(entry.code)) errors.push("code");
  if (!(entry.discount >= 50 && entry.discount <= 95)) errors.push("discount");
  if (!/^\d{1,5}(?:\.\d{1,2})?$/.test(entry.price)) errors.push("price");
  if (entry.ends && !/^\d{4}-\d{2}-\d{2}$/.test(entry.ends)) errors.push("ends");
  if (body.agree !== true) errors.push("agree");
  return { entry, errors };
}

module.exports = async function handler(req, res) {
  if (req.method !== "POST") {
    res.setHeader("Allow", "POST");
    send(res, 405, { ok: false, error: "method_not_allowed" });
    return;
  }
  const body = (await readBody(req)) || {};
  if (clean(body.company || body.website, 50)) {
    send(res, 200, { ok: true }); // honeypot: bots fill every field, people never see this one
    return;
  }
  const { entry, errors } = validate(body);
  if (errors.length) {
    send(res, 400, { ok: false, error: "invalid", fields: errors });
    return;
  }

  const kv = store();
  const apiKey = (process.env.RESEND_API_KEY || "").trim();
  const inbox = (process.env.PARTNER_INBOX || "").trim();
  const canMail = !!(apiKey && EMAIL_RE.test(inbox));
  if (!kv && !canMail) {
    send(res, 503, { ok: false, error: "not_configured" });
    return;
  }

  entry.at = new Date().toISOString();
  let saved = false;
  try {
    if (kv) {
      const forwarded = String(req.headers["x-forwarded-for"] || "").split(",")[0].trim() || "unknown";
      const who = crypto.createHash("sha256").update(kv.token.slice(0, 16) + "|" + forwarded).digest("hex").slice(0, 24);
      const rateKey = `ssagaesa:partner-rate:${who}`;
      const [used] = await pipeline(kv, [["INCR", rateKey], ["EXPIRE", rateKey, 86400, "NX"]]);
      if (parseInt(used, 10) > DAILY_LIMIT) {
        send(res, 429, { ok: false, error: "rate_limited" });
        return;
      }
      await pipeline(kv, [
        ["LPUSH", "ssagaesa:partner", JSON.stringify(entry)],
        ["LTRIM", "ssagaesa:partner", 0, 499]
      ]);
      saved = true;
    }
  } catch (err) {
    saved = false; // the mail below can still deliver it
  }

  let mailed = false;
  if (canMail) {
    const lines = [
      `Seller / 셀러: ${entry.seller}`,
      `Contact / 연락처: ${entry.email}`,
      `Product / 상품: ${entry.url}`,
      `Code / 코드: ${entry.code}`,
      `Discount / 할인: ${entry.discount}%`,
      `Price after code / 코드 적용가: $${entry.price}`,
      `Ends / 종료일: ${entry.ends || "-"}`,
      `Notes / 메모: ${entry.notes || "-"}`,
      "",
      "코드가 실제로 적용되는지 아마존 결제 화면에서 확인한 뒤 올려 주세요."
    ];
    try {
      const resp = await fetch("https://api.resend.com/emails", {
        method: "POST",
        headers: { Authorization: `Bearer ${apiKey}`, "Content-Type": "application/json" },
        body: JSON.stringify({
          from: (process.env.RESEND_FROM || "").trim() || "싸게사 <deals@ssagaesa.com>",
          to: [inbox],
          reply_to: entry.email,
          subject: `[셀러 제휴] ${entry.seller} · ${entry.discount}% · ${entry.code}`,
          text: lines.join("\n")
        })
      });
      mailed = resp.ok;
    } catch (err) {
      mailed = false;
    }
  }

  if (!saved && !mailed) {
    send(res, 502, { ok: false, error: "delivery_failed" });
    return;
  }
  send(res, 200, { ok: true });
};

module.exports.config = { api: { bodyParser: true } };
