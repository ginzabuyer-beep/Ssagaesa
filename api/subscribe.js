// POST /api/subscribe — 데일리 딜 이메일 알림 신청 (Resend Contacts API)
//
// 환경변수 (Vercel → Settings → Environment Variables):
//   RESEND_API_KEY     re_...            (필수)
//   RESEND_SEGMENT_ID  세그먼트 id        (권장, 예전 이름 RESEND_AUDIENCE_ID 도 허용)
//
// 세그먼트/오디언스가 아직 없어도 503 + not_configured 로 답해서, 프런트가
// "준비 중" 상태를 보여 줄 수 있게 한다.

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

async function resend(path, options, apiKey) {
  const resp = await fetch(RESEND_API + path, {
    ...options,
    headers: {
      Authorization: `Bearer ${apiKey}`,
      "Content-Type": "application/json",
      ...(options && options.headers ? options.headers : {}),
    },
  });
  let payload = {};
  try {
    payload = await resp.json();
  } catch (e) {
    payload = {};
  }
  return { status: resp.status, body: payload };
}

function normalizeEmail(value) {
  const email = String(value == null ? "" : value).trim().toLowerCase();
  if (!email || email.length > 254 || !EMAIL_RE.test(email)) return "";
  return email;
}

module.exports = async function handler(req, res) {
  if (req.method === "OPTIONS") {
    res.statusCode = 204;
    res.setHeader("Allow", "POST, OPTIONS");
    res.end();
    return;
  }
  if (req.method !== "POST") {
    res.setHeader("Allow", "POST, OPTIONS");
    send(res, 405, { ok: false, error: "method_not_allowed" });
    return;
  }

  const body = await readBody(req);
  const email = normalizeEmail(body && (body.email || body.address));
  if (!email) {
    send(res, 400, { ok: false, error: "invalid_email" });
    return;
  }
  if (body && String(body.company || body.website || "").trim()) {
    // honeypot: bots fill every field, people never see this one
    send(res, 200, { ok: true, status: "subscribed" });
    return;
  }

  const apiKey = (process.env.RESEND_API_KEY || "").trim();
  const segment = (process.env.RESEND_SEGMENT_ID || "").trim();
  const audience = (process.env.RESEND_AUDIENCE_ID || "").trim();
  if (!apiKey || (!segment && !audience)) {
    send(res, 503, {
      ok: false,
      error: "not_configured",
      message: "데일리 딜 이메일 알림은 지금 준비 중이에요. 곧 열릴게요!",
    });
    return;
  }

  try {
    // Current Resend API: one global Contact, added to a segment by id.
    // (An older project may still have an Audience id instead.)
    let created;
    if (segment) {
      created = await resend(
        "/contacts",
        { method: "POST", body: JSON.stringify({ email, unsubscribed: false, segments: [{ id: segment }] }) },
        apiKey
      );
    } else {
      created = await resend(
        `/audiences/${encodeURIComponent(audience)}/contacts`,
        { method: "POST", body: JSON.stringify({ email, unsubscribed: false }) },
        apiKey
      );
    }

    if (created.status === 401 || created.status === 403) {
      send(res, 502, { ok: false, error: "upstream_auth" });
      return;
    }

    const message = String((created.body && (created.body.message || created.body.error)) || "").toLowerCase();
    const duplicate = created.status === 409
      || (created.status === 400 && message.includes("already"))
      || (created.status === 422 && message.includes("already"));

    if (duplicate) {
      // The address is already on the list. If it had unsubscribed, the person
      // typing it again is asking to come back, so switch it back on.
      const existing = await resend(`/contacts/${encodeURIComponent(email)}`, { method: "GET" }, apiKey);
      const isUnsubscribed = existing.status === 200 && existing.body && existing.body.unsubscribed === true;
      if (isUnsubscribed) {
        const back = await resend(
          `/contacts/${encodeURIComponent(email)}`,
          { method: "PATCH", body: JSON.stringify({ unsubscribed: false }) },
          apiKey
        );
        if (back.status >= 200 && back.status < 300) {
          send(res, 200, { ok: true, status: "subscribed" });
          return;
        }
      }
      send(res, 200, { ok: true, status: "already" });
      return;
    }

    if (created.status >= 200 && created.status < 300) {
      send(res, 200, { ok: true, status: "subscribed" });
      return;
    }

    if (created.status === 429) {
      send(res, 429, { ok: false, error: "rate_limited" });
      return;
    }
    // A misconfigured segment id lands here: the site must not say "subscribed".
    send(res, 502, { ok: false, error: "upstream_error" });
  } catch (err) {
    send(res, 502, { ok: false, error: "upstream_error" });
  }
};

module.exports.config = { api: { bodyParser: true } };
