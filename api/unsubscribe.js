// /api/unsubscribe — 데일리 딜 이메일 구독 해지
//
//   GET  ?email=...  → /unsubscribe.html?email=... 로 안내 (확인 버튼이 있는 페이지)
//   POST {email}     → Resend 연락처를 unsubscribed=true 로 바꾼다
//
// 메일 하단의 Resend 자체 원클릭 해지 링크({{{RESEND_UNSUBSCRIBE_URL}}})가
// 기본 경로이고, 이 엔드포인트는 사이트에서 직접 해지하려는 사람을 위한 것이다.

const RESEND_API = "https://api.resend.com";
const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/;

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
      try {
        resolve(JSON.parse(raw));
      } catch (e) {
        resolve({});
      }
      return;
    }
    let data = "";
    req.on("data", (chunk) => {
      data += chunk;
      if (data.length > 4096) req.destroy();
    });
    req.on("end", () => {
      try {
        resolve(data ? JSON.parse(data) : {});
      } catch (e) {
        resolve({});
      }
    });
    req.on("error", () => resolve({}));
  });
}

function normalizeEmail(value) {
  const email = String(value == null ? "" : value).trim().toLowerCase();
  if (!email || email.length > 254 || !EMAIL_RE.test(email)) return "";
  return email;
}

module.exports = async function handler(req, res) {
  if (req.method === "OPTIONS") {
    res.statusCode = 204;
    res.setHeader("Allow", "GET, POST, OPTIONS");
    res.end();
    return;
  }

  if (req.method === "GET") {
    const url = new URL(req.url || "/api/unsubscribe", "https://ssagaesa.com");
    const email = normalizeEmail(url.searchParams.get("email"));
    res.statusCode = 302;
    res.setHeader("Location", email ? `/unsubscribe.html?email=${encodeURIComponent(email)}` : "/unsubscribe.html");
    res.setHeader("Cache-Control", "no-store");
    res.end();
    return;
  }

  if (req.method !== "POST") {
    res.setHeader("Allow", "GET, POST, OPTIONS");
    send(res, 405, { ok: false, error: "method_not_allowed" });
    return;
  }

  const body = await readBody(req);
  const email = normalizeEmail(body && (body.email || body.address));
  if (!email) {
    send(res, 400, { ok: false, error: "invalid_email" });
    return;
  }

  const apiKey = (process.env.RESEND_API_KEY || "").trim();
  if (!apiKey) {
    send(res, 503, { ok: false, error: "not_configured" });
    return;
  }

  try {
    const resp = await fetch(`${RESEND_API}/contacts/${encodeURIComponent(email)}`, {
      method: "PATCH",
      headers: {
        Authorization: `Bearer ${apiKey}`,
        "Content-Type": "application/json",
      },
      body: JSON.stringify({ unsubscribed: true }),
    });
    if (resp.status >= 200 && resp.status < 300) {
      send(res, 200, { ok: true, status: "unsubscribed" });
      return;
    }
    if (resp.status === 404) {
      // 이미 목록에 없는 주소 — 해지된 것으로 본다 (주소 존재 여부는 알려 주지 않는다).
      send(res, 200, { ok: true, status: "unsubscribed" });
      return;
    }
    if (resp.status === 401 || resp.status === 403) {
      send(res, 502, { ok: false, error: "upstream_auth" });
      return;
    }
    send(res, 502, { ok: false, error: "upstream_error" });
  } catch (err) {
    send(res, 502, { ok: false, error: "upstream_error" });
  }
};

module.exports.config = { api: { bodyParser: true } };
