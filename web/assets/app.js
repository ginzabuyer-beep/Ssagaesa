/* 싸게사 · SSAGAESA — front-end app (vanilla JS, no build step) */
(function () {
  "use strict";

  const t = (k, v) => window.I18N.t(k, v);
  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

  const LS = {
    read(key, fallback) {
      try { const raw = localStorage.getItem(key); return raw ? JSON.parse(raw) : fallback; }
      catch (e) { return fallback; }
    },
    write(key, value) {
      try { localStorage.setItem(key, JSON.stringify(value)); } catch (e) { /* private mode */ }
    }
  };

  const S = {
    deals: [],
    meta: {},
    config: {},
    counts: {},
    serverFeedback: {},
    myVotes: LS.read("ssagaesa.votes", {}),
    // consecutive "안 돼요" votes kept in this browser when no vote store is connected
    localStreak: LS.read("ssagaesa.streak", {}),
    liveVotes: false,
    saved: new Set(LS.read("ssagaesa.saved", [])),
    q: "",
    cat: "All",
    sort: "newest",
    kind: "all",
    savedOnly: false,
    currentId: null,
    fromApi: false,
    admin: false,
    subscribe: { state: "idle", message: "" }
  };

  /* ------------------------------------------------------------------ */
  /* private admin mode                                                  */
  /* ------------------------------------------------------------------ */
  // The Threads copy box in the deal sheet is a private tool: regular visitors
  // never see it. Opening the site once with ?admin=<token> turns it on for this
  // browser only (kept in localStorage); ?admin=off turns it off again.
  const ADMIN_KEY = "ssagaesa_admin";
  const ADMIN_TOKEN = "l56-admin-2026";

  function isAdminStored() {
    try { return localStorage.getItem(ADMIN_KEY) === ADMIN_TOKEN; } catch (e) { return false; }
  }

  function paintAdmin() {
    const badge = $("#admin-badge");
    if (badge) badge.hidden = !S.admin;
  }

  function setAdmin(on) {
    try {
      if (on) localStorage.setItem(ADMIN_KEY, ADMIN_TOKEN);
      else localStorage.removeItem(ADMIN_KEY);
    } catch (e) { /* private mode: admin lasts for this page only */ }
    S.admin = !!on;
    paintAdmin();
  }

  function initAdminMode() {
    // The token is dropped from the URL right away so the address bar, a shared
    // link or a screenshot never carries admin mode to anyone else.
    const params = new URLSearchParams(location.search);
    const value = params.get("admin");
    S.admin = isAdminStored();
    if (value !== null) {
      if (value === ADMIN_TOKEN) setAdmin(true);
      else if (value === "off") setAdmin(false);
      params.delete("admin");
      const qs = params.toString();
      try {
        history.replaceState(history.state, "",
          location.pathname + (qs ? "?" + qs : "") + location.hash);
      } catch (e) { /* older browsers: the token stays in the URL */ }
    }
    paintAdmin();
  }

  /* ------------------------------------------------------------------ */
  /* formatting                                                          */
  /* ------------------------------------------------------------------ */
  /* a source that hides the cents ("$30.xx") is shown as "~$30" */
  function priceOf(d) {
    const m = money(d && d.price);
    return m && d.price_approx ? "~" + m : m;
  }

  function money(v) {
    if (v === null || v === undefined || v === "") return "";
    const n = Number(v);
    if (!isFinite(n)) return "";
    return n === Math.round(n)
      ? "$" + n.toLocaleString("en-US")
      : "$" + n.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  }

  function timeAgo(iso) {
    if (!iso) return "";
    const then = new Date(iso).getTime();
    if (!isFinite(then)) return "";
    const mins = Math.max(0, Math.round((Date.now() - then) / 60000));
    if (mins < 2) return t("ago.now");
    if (mins < 60) return t("ago.min", { n: mins });
    const hours = Math.round(mins / 60);
    if (hours < 24) return t("ago.hour", { n: hours });
    return t("ago.day", { n: Math.round(hours / 24) });
  }

  function catLabel(cat) { return t("cat." + cat); }

  function esc(str) {
    return String(str == null ? "" : str)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  }

  function storeLabel(deal) { return deal.retailer || "Amazon"; }

  // The card button always lands on the product's own Amazon page. The collector
  // publishes only cards whose exact listing (ASIN) is known, so there is no
  // search-page fallback here: a search page would show look-alikes at other prices.
  function amazonHref(deal) {
    const direct = deal.buy_url || "";
    const isAmazon = /^(https?:\/\/)?([^/\/]+\.)?amazon\./i.test(direct);
    if (isAmazon && !/[?&]k=|\/s\?|\/s\/\?|\/gp\/search/i.test(direct)) return direct;
    if (deal.asin) return "https://www.amazon.com/dp/" + encodeURIComponent(deal.asin);
    return deal.url || "";
  }

  function isDirectListing(deal) {
    return !!(deal.asin || /\/dp\//i.test(deal.buy_url || ""));
  }

  function buyLabel(deal) {
    if (isDirectListing(deal)) return t("modal.viewAmazon");
    if (/amazon/i.test(deal.retailer || "")) return t("modal.viewAmazon");
    return t("modal.viewStore", { store: storeLabel(deal) });
  }

  /* ------------------------------------------------------------------ */
  /* daily email signup                                                  */
  /* ------------------------------------------------------------------ */
  const SUB_EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/;

  function setSubscribe(state, message) {
    S.subscribe = { state: state, message: message || "" };
    paintSubscribe();
  }

  function paintSubscribe() {
    const form = $("#subscribe-form");
    if (!form) return;
    const st = S.subscribe || { state: "idle", message: "" };
    form.classList.toggle("is-done", st.state === "done");
    const msg = $("#subscribe-msg");
    if (msg) {
      msg.hidden = !st.message;
      msg.textContent = st.message;
      msg.dataset.state = st.state;
    }
    const btn = $("#subscribe-btn");
    if (btn) {
      const busy = st.state === "loading";
      btn.disabled = busy;
      btn.setAttribute("aria-busy", busy ? "true" : "false");
      const label = btn.querySelector("[data-i18n]");
      if (label) label.textContent = busy ? t("subscribe.loading") : t("subscribe.cta");
    }
    const reset = $("#subscribe-reset");
    if (reset) reset.hidden = st.state !== "done";
  }

  function initSubscribe() {
    const form = $("#subscribe-form");
    if (!form) return;
    const input = $("#subscribe-email");
    const btn = $("#subscribe-btn");
    const reset = $("#subscribe-reset");
    const saved = LS.read("ssagaesa.subscribed", "");
    if (saved) setSubscribe("done", t("subscribe.already"));

    input.addEventListener("input", () => {
      if (S.subscribe.state === "error") setSubscribe("idle", "");
    });

    if (reset) {
      reset.addEventListener("click", () => {
        LS.write("ssagaesa.subscribed", "");
        input.value = "";
        setSubscribe("idle", "");
        input.focus();
      });
    }

    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (S.subscribe.state === "loading") return;
      const email = String(input.value || "").trim().toLowerCase();
      if (!SUB_EMAIL.test(email)) {
        setSubscribe("error", t("subscribe.invalid"));
        input.focus();
        return;
      }
      const honey = form.querySelector(".hp");
      setSubscribe("loading", "");
      btn.disabled = true;
      try {
        const res = await fetch("/api/subscribe", {
          method: "POST",
          headers: { "Content-Type": "application/json", Accept: "application/json" },
          body: JSON.stringify({ email: email, company: honey ? honey.value : "" })
        });
        const data = await res.json().catch(() => ({}));
        if (res.ok && data && data.ok) {
          LS.write("ssagaesa.subscribed", email);
          setSubscribe("done", data.status === "already" ? t("subscribe.already") : t("subscribe.done"));
          return;
        }
        if (res.status === 400) { setSubscribe("error", t("subscribe.invalid")); return; }
        if (res.status === 503) { setSubscribe("error", t("subscribe.soon")); return; }
        setSubscribe("error", t("subscribe.error"));
      } catch (err) {
        setSubscribe("error", t("subscribe.error"));
      } finally {
        btn.disabled = false;
      }
    });
  }

  /* ------------------------------------------------------------------ */
  /* data                                                                */
  /* ------------------------------------------------------------------ */
  async function loadData() {
    renderSkeletons();
    let api = false;
    try {
      const rt = await fetch("/data/runtime.json", { cache: "no-store" });
      if (rt.ok) api = !!(await rt.json()).api;
    } catch (e) { /* static hosting: no marker */ }

    if (api) {
      try {
        const res = await fetch("/api/deals", { headers: { Accept: "application/json" } });
        if (!res.ok) throw new Error("api " + res.status);
        const payload = await res.json();
        S.fromApi = true;
        applyPayload(payload);
        S.serverFeedback = payload.feedback || {};
      } catch (err) {
        api = false;
      }
    }

    if (!api) {
      // static hosting / opened from file: read the JSON files directly
      try {
        const [dealsRes, fbRes] = await Promise.all([
          fetch("/data/deals.json"),
          fetch("/data/feedback.json").catch(() => null)
        ]);
        const payload = await dealsRes.json();
        applyPayload(payload);
        if (fbRes && fbRes.ok) S.serverFeedback = await fbRes.json();
        // live vote counts (the hosted site keeps them behind /api/feedback)
        try {
          const live = await fetch("/api/feedback", { headers: { Accept: "application/json" } });
          if (live.ok) {
            S.serverFeedback = await live.json();
            S.liveVotes = true;
          }
        } catch (e) { /* no vote store: the bundled counts stand */ }
      } catch (err2) {
        S.deals = [];
        S.meta = {};
      }
    }
    buildCounts();
    renderAll();
    if (location.pathname.indexOf("/d/") === 0) {
      const slug = location.pathname.slice(3).replace(/\/$/, "");
      const deal = S.deals.find((d) => d.slug === slug) || S.deals.find((d) => d.slug.startsWith(slug));
      if (deal) openDeal(deal, false);
    }
  }

  function applyPayload(payload) {
    S.deals = (payload.deals || []).slice();
    S.meta = payload.meta || {};
    S.config = payload.config || S.config;
  }

  // a promo code three shoppers reported as not working (and more than confirmed
  // it) leaves the page at once; so does a code ten shoppers in a row marked as
  // not working, even if older votes said otherwise. The collector removes both
  // on its next run.
  const REPORT_THRESHOLD = 3;
  const STREAK_LIMIT = 10;

  function streakOf(d) {
    const base = d.feedback || {};
    const srv = S.serverFeedback[d.id];
    // the live store is authoritative; the bundled counts stand in when it is absent
    const known = srv && srv.streak !== undefined && srv.streak !== null
      ? Number(srv.streak) : Number(base.streak);
    return Math.max(Number(known) || 0, Number(S.localStreak[d.id]) || 0);
  }

  function reported(d) {
    if (!d.promo_code) return false; // price drops are verified by the API, not by votes
    const srv = S.serverFeedback[d.id] || {};
    const works = Number(srv.works) || 0;
    const expired = Number(srv.expired) || 0;
    if (streakOf(d) >= STREAK_LIMIT) return true;
    return expired >= REPORT_THRESHOLD && expired > works;
  }

  // 한 사람이 "안 돼요"를 눌러 연속 10회가 채워지면 그 자리에서 카드를 내린다
  function retireIfNeeded(id) {
    const deal = S.deals.find((d) => d.id === id);
    if (!deal || !reported(deal)) return false;
    if (S.currentId === id) closeModal();
    buildCounts();
    renderAll();
    return true;
  }

  function buildCounts() {
    S.deals = S.deals.filter((d) => !reported(d));
    S.counts = {};
    S.deals.forEach((d) => {
      const base = d.feedback || { works: 0, expired: 0 };
      const srv = S.serverFeedback[d.id] || {};
      S.counts[d.id] = {
        works: Math.max(Number(base.works) || 0, Number(srv.works) || 0),
        expired: Math.max(Number(base.expired) || 0, Number(srv.expired) || 0)
      };
      const mine = S.myVotes[d.id];
      if (mine) S.counts[d.id][mine] = Math.max(1, S.counts[d.id][mine]);
    });
  }

  /* ------------------------------------------------------------------ */
  /* render                                                              */
  /* ------------------------------------------------------------------ */
  function renderSkeletons() {
    const grid = $("#grid");
    grid.innerHTML = Array.from({ length: 8 }).map(() => `
      <article class="card sk" aria-hidden="true">
        <div class="sk-media"></div>
        <div class="sk-body">
          <div class="sk-line w40"></div>
          <div class="sk-line"></div>
          <div class="sk-line w60"></div>
        </div>
      </article>`).join("");
  }

  function renderAll() {
    applyStaticI18n();
    paintSubscribe();
    renderTabs();
    renderChips();
    renderStats();
    renderGrid();
  }

  function dealKind(d) {
    if (d.deal_kind) return d.deal_kind;
    return d.promo_code ? "code" : "drop";
  }

  function renderTabs() {
    const counts = { all: S.deals.length, code: 0, drop: 0 };
    S.deals.forEach((d) => { counts[dealKind(d)] = (counts[dealKind(d)] || 0) + 1; });
    $$("#deal-tabs .tab").forEach((btn) => {
      const kind = btn.dataset.kind;
      btn.setAttribute("aria-selected", S.kind === kind ? "true" : "false");
      const em = btn.querySelector("[data-count]");
      if (em) em.textContent = String(counts[kind] || 0);
    });
    // first-timers browsing promo codes get a way to the checkout guide
    const guide = $("#code-guide-wrap");
    if (guide) guide.hidden = S.kind !== "code";
  }

  function applyStaticI18n() {
    const lang = window.I18N.lang;
    document.documentElement.lang = lang === "ko" ? "ko" : "en";
    $("#lang-toggle").textContent = lang === "ko" ? "EN" : "KO";
    const q = $("#q");
    if (q) q.placeholder = t("search.placeholder");
    $("#q-clear").setAttribute("aria-label", t("search.clear"));
    $$("[data-i18n]").forEach((el) => { el.textContent = t(el.dataset.i18n); });
    document.title = lang === "ko"
      ? "싸게사 · SSAGAESA — 아마존 프로모 코드 & 실시간 핫딜"
      : "SSAGAESA · 싸게사 — Amazon promo codes & live deals";
  }

  function renderChips() {
    const box = $("#categories");
    const cats = ["All", ...((S.meta.categories) || ["Home & Kitchen", "Furniture", "Beauty", "Tech", "Pets", "Kids", "Fashion", "Sports & Outdoors", "Tools & Auto", "Other"])];
    const counts = {};
    S.deals.forEach((d) => { counts[d.category] = (counts[d.category] || 0) + 1; });
    const visible = cats.filter((c) => c === "All" || counts[c]);
    box.innerHTML = visible.map((c) => {
      const label = c === "All" ? t("filter.all") : catLabel(c);
      const selected = S.cat === c ? "true" : "false";
      return `<button class="chip" role="tab" aria-selected="${selected}" data-cat="${esc(c)}">${esc(label)}</button>`;
    }).join("");
  }

  function renderStats() {
    const total = S.deals.length;
    const codes = S.deals.filter((d) => d.promo_code).length;
    $("#stat-deals").textContent = total ? total.toLocaleString("ko-KR") : "0";
    $("#stat-codes").textContent = codes ? codes.toLocaleString("ko-KR") : "0";
    $("#stat-updated").textContent = S.meta.generated_at ? timeAgo(S.meta.generated_at) : t("updated.none");

    // the stamp and the code card show the same real deal: today's biggest
    // promo-code discount (or the biggest discount of any kind when no code is live).
    // Both open that deal when clicked.
    const byDiscount = (list) => list.reduce((top, d) => (d.discount_pct || 0) > ((top && top.discount_pct) || 0) ? d : top, null);
    const live = S.deals.filter((d) => !d.expired);
    const codeDeal = byDiscount(live.filter((d) => d.promo_code)) || byDiscount(live)
      || live.find((d) => d.promo_code) || live.find((d) => d.price);
    const best = codeDeal && codeDeal.discount_pct;
    $("#hero-pct").textContent = best ? "-" + best + "%" : "-30%";
    S.heroDeal = codeDeal || null;
    document.querySelectorAll(".hero-art .stamp, .hero-art .hero-card").forEach((el) => {
      el.classList.toggle("is-link", !!codeDeal);
      if (codeDeal) {
        el.setAttribute("role", "button");
        el.setAttribute("tabindex", "0");
        el.setAttribute("title", codeDeal.title || "");
      }
    });
    if (codeDeal) {
      $("#hero-code").textContent = codeDeal.promo_code || "DEALPICK";
      const row = $(".hero-card-row");
      if (row) row.innerHTML = `<span>${esc(priceOf(codeDeal))}</span>${codeDeal.list_price ? `<s>${esc(money(codeDeal.list_price))}</s>` : ""}`;
    }
    $("#saved-count").textContent = String(S.saved.size);
  }
  function filtered() {
    const q = S.q.trim().toLowerCase();
    let list = S.deals.filter((d) => {
      if (S.kind !== "all" && dealKind(d) !== S.kind) return false;
      if (S.cat !== "All" && d.category !== S.cat) return false;
      if (S.savedOnly && !S.saved.has(d.id)) return false;
      if (!q) return true;
      const hay = [
        d.title, d.summary_ko, d.retailer, d.category, catLabel(d.category),
        d.promo_code, (d.tags_ko || []).join(" "), (d.tags || []).join(" "), d.description
      ].filter(Boolean).join(" ").toLowerCase();
      return hay.indexOf(q) !== -1;
    });
    if (S.sort === "discount") {
      list.sort((a, b) => (b.discount_pct || -1) - (a.discount_pct || -1) || (b.price || 0) - (a.price || 0));
    } else if (S.sort === "price") {
      list.sort((a, b) => (a.price == null ? Infinity : a.price) - (b.price == null ? Infinity : b.price));
    } else {
      list.sort((a, b) => String(b.published_at || "").localeCompare(String(a.published_at || "")));
      if (S.cat === "All" && !q) list = mixed(list);
    }
    return list;
  }

  /* Deals arrive in batches (ten sofas from one search), so "newest" would show
     a wall of one aisle. Keep the newest-first order overall, but spread every
     category across the whole list in proportion to its size: an aisle with 15
     cards out of 400 shows up about once every 25 cards, top to bottom. Each
     slot takes the newest waiting deal whose aisle has rested long enough. */
  function mixed(list) {
    const total = list.length;
    const count = {};
    list.forEach((d) => { const c = d.category || "Other"; count[c] = (count[c] || 0) + 1; });
    const rest = list.slice();
    const out = [];
    const lastAt = {};
    const placed = {};
    const needOf = (c) => {
      const even = total / count[c];                               // perfectly even spacing
      const jitter = 0.75 + (((placed[c] || 0) * 7) % 5) * 0.08;   // 0.75 – 1.07, so no visible rhythm
      return Math.max(2, Math.floor(even * jitter));
    };
    while (rest.length) {
      let pick = -1, best = -1, bestAt = 0;
      const n = Math.min(rest.length, 150);
      const seen = {};
      for (let i = 0; i < n; i++) {
        const c = rest[i].category || "Other";
        if (seen[c]) continue;            // only the newest waiting card of each aisle competes
        seen[c] = true;
        const need = needOf(c);
        // a small aisle does not open the page: its first card waits part of one gap
        const since = lastAt[c] == null ? out.length + need - Math.min(12, Math.floor(need / 3)) : out.length - lastAt[c];
        const due = since / need;
        if (due >= 1) { pick = i; break; }
        if (due > best) { best = due; bestAt = i; }
      }
      if (pick < 0) pick = bestAt;        // nobody is due: the most rested aisle goes
      const d = rest.splice(pick, 1)[0];
      const c = d.category || "Other";
      lastAt[c] = out.length;
      placed[c] = (placed[c] || 0) + 1;
      out.push(d);
    }
    return out;
  }

  function signalLabel(d) {
    return t("signal." + (d.price_signal || "discount"));
  }

  function cardHTML(d) {
    const pct = d.discount_pct;
    const isCode = !!(d.promo_code);
    const badge = pct ? `<span class="badge">-${pct}%</span>` : (d.coupon ? `<span class="badge soft">${esc(t("card.clip"))}</span>` : "");
    const media = d.image
      ? `<img src="${esc(d.image)}" alt="${esc(d.title)}" loading="lazy" decoding="async" />`
      : `<div class="ph">${esc((d.category || "?")[0])}</div>`;
    const c = S.counts[d.id] || { works: 0, expired: 0 };
    const mine = S.myVotes[d.id];
    // 1-tap copy: the code itself is the label shoppers read,
    // and the button says out loud what it does.
    const codeChip = isCode
      ? `<button class="card-code" data-copy="${esc(d.promo_code)}" type="button" aria-label="${esc(t("card.copy"))} ${esc(d.promo_code)}">
           <span class="code-cta"><svg class="icon"><use href="#i-copy"/></svg><span>${esc(t("card.copy"))}</span></span>
           <code>${esc(d.promo_code)}</code>
         </button>`
      : "";
    // A code-less card has to say why it is here (price drop proof), or it would
    // not have been published at all.
    const why = !isCode
      ? `<p class="card-why"><span class="why-chip">${esc(signalLabel(d))}</span>${d.list_price
            ? `<span class="why-prices">${esc(t("card.was"))} ${esc(money(d.list_price))}</span>`
            : ""}</p>`
      : "";
    const saved = S.saved.has(d.id) ? "true" : "false";
    const amazonUrl = amazonHref(d);
    const cardBuyLabel = isDirectListing(d) ? t("card.amazon") : t("card.amazonSearch");
    return `
      <article class="card" data-id="${esc(d.id)}" data-kind="${isCode ? "code" : "drop"}" role="button" tabindex="0" aria-label="${esc(d.title)}">
        <div class="card-media">
          ${badge}
          <button class="card-save" data-save="${esc(d.id)}" aria-pressed="${saved}" aria-label="${esc(t("saved"))}" type="button">
            <svg class="icon"><use href="#i-heart"/></svg>
          </button>
          ${media}
        </div>
        <div class="card-body">
          <div class="card-cat">${esc(catLabel(d.category))}<span class="dot"></span>${esc(storeLabel(d))}</div>
          <h3 class="card-title">${esc(d.title)}</h3>
          <p class="card-summary">${esc(d.card_line || d.summary_ko || "")}</p>
          <div class="card-price">
            <span class="now">${esc(priceOf(d))}</span>
            ${d.list_price ? `<s class="was">${esc(money(d.list_price))}</s>` : ""}
            ${pct ? `<span class="pct">-${pct}%</span>` : ""}
          </div>
          ${why}
          ${codeChip}
          <a class="card-buy" href="${esc(amazonUrl)}" target="_blank" rel="noopener noreferrer sponsored"
             data-buy="${esc(d.id)}" data-kind="${isDirectListing(d) ? "listing" : "search"}"
             aria-label="${esc(cardBuyLabel)} · ${esc(d.title)}">
            <svg class="icon"><use href="#i-out"/></svg><span>${esc(cardBuyLabel)}</span>
          </a>
        </div>
        <div class="card-foot">
          <div class="votes">
            <button class="vote" data-vote="works" data-id="${esc(d.id)}" aria-pressed="${mine === "works"}" aria-label="${esc(t("card.works"))} ${c.works}" type="button">
              <svg class="icon"><use href="#i-check"/></svg><span class="vote-label">${esc(t("card.works"))}</span> <b>${c.works}</b>
            </button>
            <button class="vote" data-vote="expired" data-id="${esc(d.id)}" aria-pressed="${mine === "expired"}" aria-label="${esc(t("card.expired"))} ${c.expired}" type="button">
              <svg class="icon"><use href="#i-x"/></svg><span class="vote-label">${esc(t("card.expired"))}</span> <b>${c.expired}</b>
            </button>
          </div>
          <span class="posted">${esc(timeAgo(d.published_at))}</span>
        </div>
      </article>`;
  }

  function renderGrid() {
    const list = filtered();
    const grid = $("#grid");
    grid.innerHTML = list.map(cardHTML).join("");
    $("#empty").hidden = list.length > 0;
    const total = S.deals.length;
    $("#result-count").innerHTML = list.length === total
      ? t("count.all", { n: total })
      : t("count.filtered", { n: list.length, total });
    $("#reset").hidden = !(S.q || S.cat !== "All" || S.kind !== "all" || S.savedOnly);
    $("#saved-count").textContent = String(S.saved.size);
  }

  /* ------------------------------------------------------------------ */
  /* clipboard + toast                                                   */
  /* ------------------------------------------------------------------ */
  function showToast(msg, ok = true) {
    const el = $("#toast");
    el.innerHTML = `${ok ? '<svg class="icon"><use href="#i-check"/></svg>' : ""}<span>${esc(msg)}</span>`;
    el.classList.add("show");
    clearTimeout(showToast._t);
    showToast._t = setTimeout(() => el.classList.remove("show"), 2200);
  }

  async function copyText(text) {
    try {
      if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(text);
        return true;
      }
    } catch (e) { /* fall through to the legacy path */ }
    try {
      const ta = document.createElement("textarea");
      ta.value = text;
      ta.setAttribute("readonly", "");
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      const ok = document.execCommand("copy");
      document.body.removeChild(ta);
      return ok;
    } catch (e) {
      return false;
    }
  }

  /* ------------------------------------------------------------------ */
  /* feedback                                                            */
  /* ------------------------------------------------------------------ */
  async function vote(id, kind) {
    const prev = S.myVotes[id];
    if (prev === kind) return;
    if (prev) S.counts[id][prev] = Math.max(0, S.counts[id][prev] - 1);
    S.counts[id][kind] += 1;
    S.myVotes[id] = kind;
    LS.write("ssagaesa.votes", S.myVotes);
    if (kind === "expired") S.localStreak[id] = (Number(S.localStreak[id]) || 0) + 1;
    else S.localStreak[id] = 0; // "됐어요"가 들어오면 연속 기록은 0으로
    LS.write("ssagaesa.streak", S.localStreak);
    refreshVoteUI(id);
    refreshModalVotes(id);
    showToast(t("toast.voted"));

    if (!S.fromApi && !S.liveVotes) { retireIfNeeded(id); return; } // no vote store: browser-local counts only
    try {
      const res = await fetch("/api/feedback", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ id, vote: kind })
      });
      if (res.ok) {
        const data = await res.json();
        S.serverFeedback[id] = { works: data.works, expired: data.expired, streak: Number(data.streak) || 0 };
        S.counts[id] = { works: data.works, expired: data.expired };
        refreshVoteUI(id);
        refreshModalVotes(id);
      }
    } catch (e) { /* offline / static hosting: local counts stand */ }
    retireIfNeeded(id);
  }

  function refreshVoteUI(id) {
    const c = S.counts[id];
    const mine = S.myVotes[id];
    $$(`.vote[data-id="${CSS.escape(id)}"]`).forEach((btn) => {
      const kind = btn.dataset.vote;
      btn.setAttribute("aria-pressed", mine === kind ? "true" : "false");
      const b = btn.querySelector("b");
      if (b) b.textContent = c[kind];
    });
  }

  function refreshModalVotes(id) {
    if (S.currentId !== id) return;
    const row = $("#modal-votes");
    if (!row) return;
    const mine = S.myVotes[id];
    $$(".vote", row).forEach((btn) => {
      btn.setAttribute("aria-pressed", mine === btn.dataset.vote ? "true" : "false");
      const b = btn.querySelector("b");
      if (b) b.textContent = S.counts[id][btn.dataset.vote];
    });
  }

  /* ------------------------------------------------------------------ */
  /* saved                                                               */
  /* ------------------------------------------------------------------ */
  function toggleSave(id) {
    if (S.saved.has(id)) { S.saved.delete(id); showToast(t("toast.unsaved")); }
    else { S.saved.add(id); showToast(t("toast.saved")); }
    LS.write("ssagaesa.saved", Array.from(S.saved));
    $$(`.card-save[data-save="${CSS.escape(id)}"]`).forEach((b) =>
      b.setAttribute("aria-pressed", S.saved.has(id) ? "true" : "false"));
    $("#saved-count").textContent = String(S.saved.size);
    if (S.savedOnly) renderGrid();
  }

  /* ------------------------------------------------------------------ */
  /* detail modal                                                        */
  /* ------------------------------------------------------------------ */
  function modalHTML(d) {
    const c = S.counts[d.id] || { works: 0, expired: 0 };
    const mine = S.myVotes[d.id];
    const pct = d.discount_pct;
    const media = d.image
      ? `<img src="${esc(d.image)}" alt="${esc(d.title)}" />`
      : `<div class="ph">${esc((d.category || "?")[0])}</div>`;
    const isCode = !!(d.promo_code);
    const codePanel = isCode
      ? `<div class="code-panel">
           <div class="code-panel-head"><span>${esc(t("modal.codeTitle"))}</span><span>${esc(t("modal.codeHint"))}</span></div>
           <div class="code-panel-row">
             <div class="code-value" id="code-value">${esc(d.promo_code)}</div>
             <button class="code-copy" id="modal-copy" type="button">
               <svg class="icon"><use href="#i-copy"/></svg>${esc(t("card.copy"))}
             </button>
           </div>
           <a class="code-guide-link" href="/promo-guide" target="_blank" rel="noopener">${esc(t("modal.codeGuide"))} <span aria-hidden="true">→</span></a>
         </div>`
      : `<div class="code-panel drop">
           <div class="code-panel-head"><span>📉 ${esc(t("modal.priceHistory"))}</span><span>${esc(d.price_signal === "history" ? t("modal.historyHintCamel") : t("modal.historyHint"))}</span></div>
           <div class="drop-row">
             ${d.list_price ? `<s>${esc(money(d.list_price))}</s><span class="arrow">→</span>` : ""}
             <b>${esc(priceOf(d))}</b>
             ${pct ? `<em>-${pct}%</em>` : ""}
           </div>
           <div class="drop-why">${esc(signalLabel(d))}</div>
         </div>`;
    const couponNote = d.coupon && !d.promo_code
      ? `<p class="m-desc" style="margin-top:8px">🎟️ ${esc(d.coupon)}</p>` : "";
    const threads = S.admin && d.threads_post
      ? `<section class="m-sec">
           <div class="m-sec-title">Threads</div>
           <div class="threads-box">
             <pre id="threads-text">${esc(d.threads_post)}</pre>
             <button class="btn btn-ghost" id="threads-copy" type="button">
               <svg class="icon"><use href="#i-copy"/></svg>${esc(t("modal.threads"))}
             </button>
           </div>
         </section>` : "";
    const sourceDesc = d.description && d.description !== d.summary_ko
      ? `<section class="m-sec"><div class="m-sec-title">${esc(t("modal.source"))}</div>
           <p class="m-desc">${esc(d.description)}</p></section>` : "";
    const savedAttr = S.saved.has(d.id) ? "true" : "false";
    const expires = d.expires_at
      ? `<span>${esc(t("modal.expires"))} ${esc(new Date(d.expires_at).toLocaleDateString("ko-KR"))}</span>` : "";

    return `
      <div class="m-left">
        <div class="m-left-inner">
          <div class="m-media">${media}${pct ? `<span class="badge">-${pct}%</span>` : ""}</div>
        </div>
      </div>
      <div class="m-right">
        <div class="m-cat">
          <span class="pill">${esc(catLabel(d.category))}</span>
          <span class="store">${esc(storeLabel(d))}</span>
        </div>
        <h2 class="m-title" id="modal-title">${esc(d.title)}</h2>
        <p class="m-summary">${esc(d.summary_ko || "")}</p>
        <div class="m-price">
          <span class="now">${esc(priceOf(d))}</span>
          ${d.list_price ? `<s class="was">${esc(money(d.list_price))}</s>` : ""}
          ${pct ? `<span class="save">${pct}% OFF</span>` : ""}
        </div>
        ${codePanel}
        ${couponNote}
        <div class="m-actions">
          <a class="btn btn-primary" href="${esc(amazonHref(d))}" target="_blank" rel="noopener noreferrer sponsored">
            <svg class="icon"><use href="#i-out"/></svg>${esc(buyLabel(d))}
          </a>
          <button class="btn btn-ghost" data-save="${esc(d.id)}" aria-pressed="${savedAttr}" type="button">
            <svg class="icon"><use href="#i-heart"/></svg>${esc(t("saved"))}
          </button>
        </div>
        ${threads}
        ${sourceDesc}
        <div class="m-meta">
          <span class="m-meta-label">${esc(t("modal.feedback"))}</span>
          <div class="votes" id="modal-votes">
            <button class="vote" data-vote="works" data-id="${esc(d.id)}" aria-pressed="${mine === "works"}" aria-label="${esc(t("vote.works"))} ${c.works}" type="button">
              <svg class="icon"><use href="#i-check"/></svg><span class="vote-label">${esc(t("vote.works"))}</span> <b>${c.works}</b>
            </button>
            <button class="vote" data-vote="expired" data-id="${esc(d.id)}" aria-pressed="${mine === "expired"}" aria-label="${esc(t("vote.expired"))} ${c.expired}" type="button">
              <svg class="icon"><use href="#i-x"/></svg><span class="vote-label">${esc(t("vote.expired"))}</span> <b>${c.expired}</b>
            </button>
          </div>
          <span>${esc(t("modal.posted"))} ${esc(timeAgo(d.published_at))}</span>
          ${expires}
        </div>
      </div>`;
  }

  function bindHero() {
    const art = document.querySelector(".hero-art");
    if (!art) return;
    art.removeAttribute("aria-hidden");
    const go = (event) => {
      if (!event.target.closest(".stamp, .hero-card") || !S.heroDeal) return;
      if (event.type === "keydown" && event.key !== "Enter" && event.key !== " ") return;
      event.preventDefault();
      openDeal(S.heroDeal);
    };
    art.addEventListener("click", go);
    art.addEventListener("keydown", go);
  }

  function openDeal(deal, pushHistory = true) {
    S.currentId = deal.id;
    $("#modal-body").innerHTML = modalHTML(deal);
    $("#modal").hidden = false;
    document.body.style.overflow = "hidden";
    $("#modal .modal-close").focus({ preventScroll: true });
    if (pushHistory) {
      const url = "/d/" + deal.slug;
      if (location.pathname !== url) history.pushState({ slug: deal.slug }, "", url);
    }
  }

  function closeModal(fromHistory = false) {
    S.currentId = null;
    $("#modal").hidden = true;
    $("#modal-body").innerHTML = "";
    document.body.style.overflow = "";
    if (!fromHistory && location.pathname.indexOf("/d/") === 0) history.pushState({}, "", "/");
  }

  /* ------------------------------------------------------------------ */
  /* events                                                              */
  /* ------------------------------------------------------------------ */
  function onGridClick(e) {
    const buyLink = e.target.closest("a[data-buy]");
    if (buyLink) {
      // let the browser open the Amazon tab; never open the detail sheet as well
      e.stopPropagation();
      return;
    }
    const codeBtn = e.target.closest("[data-copy]");
    if (codeBtn) {
      e.stopPropagation();
      const code = codeBtn.dataset.copy;
      copyText(code).then((ok) => {
        if (!ok) return showToast(t("toast.copyfail"), false);
        codeBtn.classList.add("copied");
        showToast(t("toast.copied") + " · " + code);
        setTimeout(() => codeBtn.classList.remove("copied"), 1600);
      });
      return;
    }
    const voteBtn = e.target.closest("[data-vote]");
    if (voteBtn) {
      e.stopPropagation();
      vote(voteBtn.dataset.id, voteBtn.dataset.vote);
      return;
    }
    const saveBtn = e.target.closest("[data-save]");
    if (saveBtn) {
      e.stopPropagation();
      toggleSave(saveBtn.dataset.save);
      return;
    }
    const card = e.target.closest(".card");
    if (card && card.dataset.id) {
      const deal = S.deals.find((d) => d.id === card.dataset.id);
      if (deal) openDeal(deal);
    }
  }

  function onGridKey(e) {
    if (e.key !== "Enter" && e.key !== " ") return;
    const card = e.target.closest(".card");
    if (!card || e.target !== card) return;
    e.preventDefault();
    const deal = S.deals.find((d) => d.id === card.dataset.id);
    if (deal) openDeal(deal);
  }

  function bind() {
    $("#grid").addEventListener("click", onGridClick);
    $("#grid").addEventListener("keydown", onGridKey);

    $("#categories").addEventListener("click", (e) => {
      const chip = e.target.closest("[data-cat]");
      if (!chip) return;
      S.cat = chip.dataset.cat;
      renderChips();
      renderGrid();
    });

    $("#deal-tabs").addEventListener("click", (e) => {
      const tab = e.target.closest("[data-kind]");
      if (!tab) return;
      S.kind = tab.dataset.kind;
      renderTabs();
      renderGrid();
    });

    $("#sort").addEventListener("change", (e) => { S.sort = e.target.value; renderGrid(); });


    let qTimer;
    $("#q").addEventListener("input", (e) => {
      const value = e.target.value;
      $("#q-clear").hidden = !value;
      clearTimeout(qTimer);
      qTimer = setTimeout(() => { S.q = value; renderGrid(); }, 140);
    });
    $("#q-clear").addEventListener("click", () => {
      $("#q").value = ""; S.q = ""; $("#q-clear").hidden = true; renderGrid(); $("#q").focus();
    });

    const reset = () => {
      S.q = ""; S.cat = "All"; S.kind = "all"; S.savedOnly = false;
      $("#q").value = ""; $("#q-clear").hidden = true;
      $("#saved-toggle").setAttribute("aria-pressed", "false");
      renderTabs(); renderChips(); renderGrid();
    };
    $("#reset").addEventListener("click", reset);
    $("#empty-reset").addEventListener("click", reset);

    $("#saved-toggle").addEventListener("click", (e) => {
      S.savedOnly = !S.savedOnly;
      e.currentTarget.setAttribute("aria-pressed", S.savedOnly ? "true" : "false");
      renderGrid();
    });

    $("#lang-toggle").addEventListener("click", () => {
      window.I18N.setLang(window.I18N.lang === "ko" ? "en" : "ko");
      renderAll();
      if (S.currentId) {
        const deal = S.deals.find((d) => d.id === S.currentId);
        if (deal) { $("#modal-body").innerHTML = modalHTML(deal); }
      }
    });

    // modal
    $("#modal").addEventListener("click", (e) => {
      if (e.target.closest("[data-close]")) { closeModal(); return; }
      const voteBtn = e.target.closest("[data-vote]");
      if (voteBtn) { vote(voteBtn.dataset.id, voteBtn.dataset.vote); return; }
      const saveBtn = e.target.closest("[data-save]");
      if (saveBtn) { toggleSave(saveBtn.dataset.save); return; }
      if (e.target.closest("#modal-copy")) {
        const code = $("#code-value").textContent;
        copyText(code).then((ok) => ok
          ? showToast(t("toast.copied") + " · " + code)
          : showToast(t("toast.copyfail"), false));
        return;
      }
      if (e.target.closest("#threads-copy")) {
        const text = $("#threads-text").textContent;
        copyText(text).then((ok) => ok ? showToast(t("toast.threads")) : showToast(t("toast.copyfail"), false));
      }
    });

    const adminBadge = $("#admin-badge");
    if (adminBadge) adminBadge.addEventListener("click", () => {
      setAdmin(false);
      showToast(t("admin.off"));
      if (S.currentId) {
        const deal = S.deals.find((d) => d.id === S.currentId);
        if (deal) $("#modal-body").innerHTML = modalHTML(deal);
      }
    });

    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && !$("#modal").hidden) closeModal();
      if ((e.key === "k" || e.key === "K") && (e.metaKey || e.ctrlKey)) {
        e.preventDefault(); $("#q").focus();
      }
    });

    window.addEventListener("popstate", () => {
      if (location.pathname.indexOf("/d/") === 0) {
        const slug = location.pathname.slice(3).replace(/\/$/, "");
        const deal = S.deals.find((d) => d.slug === slug);
        if (deal) openDeal(deal, false);
      } else {
        closeModal(true);
      }
    });
  }

  document.addEventListener("DOMContentLoaded", () => {
    window.I18N.setLang(window.I18N.lang);
    // /?kind=code — a link from the checkout guide lands on the promo-code tab
    const wantKind = new URLSearchParams(location.search).get("kind");
    if (wantKind === "code" || wantKind === "drop") S.kind = wantKind;
    initAdminMode();
    initSubscribe();
    bind();
    bindHero();
    loadData();
  });
})();
