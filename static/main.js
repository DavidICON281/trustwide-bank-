// Trustwide Bank - interactive parts of the site
// Each feature only runs if its HTML is on the current page.

// ---------- Light / dark mode ----------
document.querySelectorAll("[data-theme-toggle]").forEach((button) => {
  button.addEventListener("click", () => {
    const root = document.documentElement;
    const next = root.dataset.theme === "dark" ? "light" : "dark";
    root.dataset.theme = next;
    try { localStorage.setItem("theme", next); } catch (e) { /* storage blocked: theme just won't be remembered */ }
  });
});

// ---------- Hero photo slider ----------
const slider = document.querySelector("[data-slider]");
if (slider) {
  const slides = [...slider.querySelectorAll(".slide")];
  const dotsBox = slider.querySelector("[data-dots]");
  let current = 0;
  let timer;

  // One dot per slide
  const dots = slides.map((_, i) => {
    const dot = document.createElement("button");
    dot.className = "dot-btn" + (i === 0 ? " active" : "");
    dot.setAttribute("aria-label", `Go to slide ${i + 1}`);
    dot.addEventListener("click", () => { show(i); restart(); });
    dotsBox.appendChild(dot);
    return dot;
  });

  function show(index) {
    current = (index + slides.length) % slides.length;  // wrap around at both ends
    slides.forEach((s, i) => s.classList.toggle("active", i === current));
    dots.forEach((d, i) => d.classList.toggle("active", i === current));
  }

  function restart() {
    clearInterval(timer);
    timer = setInterval(() => show(current + 1), 6000);  // next slide every 6 seconds
  }

  slider.querySelector("[data-next]").addEventListener("click", () => { show(current + 1); restart(); });
  slider.querySelector("[data-prev]").addEventListener("click", () => { show(current - 1); restart(); });
  slider.addEventListener("mouseenter", () => clearInterval(timer));  // pause while the mouse is over it
  slider.addEventListener("mouseleave", restart);
  restart();
}

// ---------- Fade in on scroll + count-up numbers ----------
function countUp(el) {
  const target = Number(el.dataset.count);
  const prefix = el.dataset.prefix || "";
  const start = performance.now();
  const duration = 1200;
  function tick(now) {
    const progress = Math.min((now - start) / duration, 1);
    const eased = 1 - Math.pow(1 - progress, 3);  // slow down near the end
    el.textContent = prefix + Math.round(target * eased);
    if (progress < 1) requestAnimationFrame(tick);
  }
  requestAnimationFrame(tick);
}

if ("IntersectionObserver" in window) {
  const observer = new IntersectionObserver((entries) => {
    entries.forEach((entry) => {
      if (!entry.isIntersecting) return;
      entry.target.classList.add("visible");
      entry.target.querySelectorAll("[data-count]").forEach(countUp);
      observer.unobserve(entry.target);  // animate only once
    });
  }, { threshold: 0.15 });
  document.querySelectorAll(".reveal").forEach((el) => observer.observe(el));
} else {
  document.querySelectorAll(".reveal").forEach((el) => el.classList.add("visible"));
}

// ---------- Calculators ----------
const gbp = (n) => "£" + n.toLocaleString("en-GB", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const gbpWhole = (n) => "£" + Math.round(n).toLocaleString("en-GB");
const val = (id) => Number(document.getElementById(id).value);
const setRes = (key, text) => { const el = document.querySelector(`[data-res="${key}"]`); if (el) el.textContent = text; };
const setOut = (key, text) => { const el = document.querySelector(`[data-out="${key}"]`); if (el) el.textContent = text; };

function updateSavings() {
  const start = val("s-start"), monthly = val("s-monthly"), rate = val("s-rate"), years = val("s-years");
  setOut("s-start", gbpWhole(start));
  setOut("s-monthly", gbpWhole(monthly));
  setOut("s-rate", rate.toFixed(1) + "%");
  setOut("s-years", years + (years === 1 ? " year" : " years"));

  // Interest added every month (compound interest)
  const r = rate / 100 / 12;
  let balance = start;
  const yearly = [];
  for (let m = 1; m <= years * 12; m++) {
    balance = balance * (1 + r) + monthly;
    if (m % 12 === 0) yearly.push(balance);
  }
  const paid = start + monthly * 12 * years;

  setRes("s-years-label", years + (years === 1 ? " year" : " years"));
  setRes("s-total", gbp(balance));
  setRes("s-paid", gbpWhole(paid));
  setRes("s-interest", gbpWhole(balance - paid));

  // Small bar chart: one bar per year
  const bars = document.querySelector('[data-res="s-bars"]');
  const max = Math.max(...yearly, 1);
  bars.innerHTML = yearly.map((b, i) =>
    `<div class="bar" style="height:${(b / max) * 100}%" title="Year ${i + 1}: ${gbpWhole(b)}"></div>`
  ).join("");
}

function updateLoan() {
  const amount = val("l-amount"), rate = val("l-rate"), years = val("l-years");
  setOut("l-amount", gbpWhole(amount));
  setOut("l-rate", rate.toFixed(1) + "%");
  setOut("l-years", years + (years === 1 ? " year" : " years"));

  // Standard repayment formula: same payment every month
  const r = rate / 100 / 12;
  const n = years * 12;
  const monthly = amount * r / (1 - Math.pow(1 + r, -n));
  const total = monthly * n;

  setRes("l-monthly", gbp(monthly));
  setRes("l-borrowed", gbpWhole(amount));
  setRes("l-interest", gbpWhole(total - amount));
  setRes("l-total", gbp(total));
  document.querySelector('[data-res="l-ratio-a"]').style.flex = amount;
  document.querySelector('[data-res="l-ratio-b"]').style.flex = total - amount;
}

if (document.getElementById("s-start")) {
  document.querySelectorAll('[data-panel="savings"] input').forEach((i) => i.addEventListener("input", updateSavings));
  document.querySelectorAll('[data-panel="loan"] input').forEach((i) => i.addEventListener("input", updateLoan));
  updateSavings();
  updateLoan();

  // Switch between the Savings and Loan tabs
  document.querySelectorAll("[data-tab]").forEach((tab) => {
    tab.addEventListener("click", () => {
      document.querySelectorAll("[data-tab]").forEach((t) => t.classList.toggle("active", t === tab));
      document.querySelectorAll("[data-panel]").forEach((p) => { p.hidden = p.dataset.panel !== tab.dataset.tab; });
    });
  });
}

// ---------- Small helpers ----------
const CSRF = document.querySelector('meta[name="csrf-token"]')?.content;

function el(tag, className, text) {
  // Create an element; text is always set as plain text so user input can never run as code
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

async function api(url, body) {
  const options = body === undefined ? {} : {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-CSRF-Token": CSRF },
    body: JSON.stringify(body),
  };
  const response = await fetch(url, options);
  if (!response.ok) throw new Error(`Request failed (${response.status})`);
  return response.json();
}

// ---------- Live markets ----------
function formatPrice(value, currency) {
  const digits = value < 1 ? 4 : 2;
  return currency + value.toLocaleString("en-GB", { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

function changeBadge(change) {
  const up = change >= 0;
  return el("span", "chg " + (up ? "up" : "down"), (up ? "▲ " : "▼ ") + Math.abs(change).toFixed(2) + "%");
}

function sparkline(prices, width, height, up, filled) {
  // Draw a small line chart as SVG from a list of prices
  const svgNS = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(svgNS, "svg");
  svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
  svg.setAttribute("class", "spark " + (up ? "up" : "down"));
  if (!prices || prices.length < 2) return svg;
  const min = Math.min(...prices), max = Math.max(...prices), range = max - min || 1;
  const points = prices.map((p, i) =>
    `${(i / (prices.length - 1)) * width},${height - 2 - ((p - min) / range) * (height - 4)}`);
  if (filled) {
    const area = document.createElementNS(svgNS, "polygon");
    area.setAttribute("points", `0,${height} ${points.join(" ")} ${width},${height}`);
    area.setAttribute("class", "spark-fill");
    svg.appendChild(area);
  }
  const line = document.createElementNS(svgNS, "polyline");
  line.setAttribute("points", points.join(" "));
  svg.appendChild(line);
  return svg;
}

function marketRow(item, isCrypto) {
  const row = el("div", "mrow");
  const left = el("div", "mrow-name");
  if (isCrypto && item.image) {
    const img = el("img"); img.src = item.image; img.alt = ""; left.appendChild(img);
  } else {
    left.appendChild(el("span", "mrow-icon", item.symbol.slice(0, 2)));
  }
  const names = el("div");
  names.appendChild(el("strong", "", item.name));
  names.appendChild(el("span", "muted small", item.symbol));
  left.appendChild(names);
  row.appendChild(left);
  if (isCrypto) row.appendChild(sparkline(item.history, 90, 30, item.change >= 0));
  const right = el("div", "mrow-price");
  right.appendChild(el("strong", "", formatPrice(item.price, isCrypto ? "£" : item.currency)));
  right.appendChild(changeBadge(item.change));
  row.appendChild(right);
  return row;
}

function renderMarkets(data) {
  const stamp = document.querySelector("[data-updated]");
  if (stamp) stamp.textContent = data.updated;

  // Scrolling ticker on the dashboard
  const ticker = document.querySelector("[data-ticker] .ticker-track");
  const all = [...data.crypto.map((c) => ({ ...c, currency: "£" })), ...data.stocks];
  if (ticker && all.length) {
    ticker.replaceChildren();
    for (let copy = 0; copy < 2; copy++) {  // two copies make the loop seamless
      all.forEach((item) => {
        const chip = el("span", "tick");
        chip.appendChild(el("b", "", item.symbol));
        chip.appendChild(el("span", "", formatPrice(item.price, item.currency)));
        chip.appendChild(changeBadge(item.change));
        ticker.appendChild(chip);
      });
    }
  }

  // Three coin cards on the dashboard
  const mini = document.querySelector("[data-mini-coins]");
  if (mini) {
    mini.replaceChildren();
    data.crypto.slice(0, 3).forEach((c) => {
      const card = el("div", "mini-coin");
      const top = el("div", "mini-coin-top");
      top.appendChild(el("strong", "", c.name));
      top.appendChild(changeBadge(c.change));
      card.appendChild(top);
      card.appendChild(el("div", "mini-coin-price", formatPrice(c.price, "£")));
      card.appendChild(sparkline(c.history, 200, 50, c.change >= 0, true));
      mini.appendChild(card);
    });
    if (!data.crypto.length) mini.appendChild(el("p", "muted small", "Live prices are unavailable right now."));
  }

  // Featured Bitcoin chart on the markets page
  const featured = document.querySelector("[data-featured]");
  const btc = data.crypto[0];
  if (featured && btc) {
    featured.replaceChildren();
    const info = el("div", "featured-info");
    info.appendChild(el("span", "muted", `${btc.name} (${btc.symbol}) · last 7 days`));
    info.appendChild(el("div", "featured-price", formatPrice(btc.price, "£")));
    info.appendChild(changeBadge(btc.change));
    featured.appendChild(info);
    featured.appendChild(sparkline(btc.history, 800, 180, btc.change >= 0, true));
  }

  // Full lists on the markets page
  [["crypto", true], ["stocks", false]].forEach(([key, isCrypto]) => {
    const list = document.querySelector(`[data-list="${key}"]`);
    if (!list) return;
    list.replaceChildren();
    data[key].forEach((item) => list.appendChild(marketRow(item, isCrypto)));
    if (!data[key].length) list.appendChild(el("p", "muted small", "Prices are unavailable right now. Trying again shortly."));
  });
}

if (document.querySelector("[data-ticker], [data-list]")) {
  const loadMarkets = () => api("/api/markets").then(renderMarkets).catch(() => {});
  loadMarkets();
  setInterval(loadMarkets, 60000);  // refresh every minute
}

// ---------- Support chat ----------
function mountChat(box, getUrl) {
  // getUrl() returns the API address for the conversation, or null if none is chosen yet
  const list = el("div", "chat-messages");
  const form = el("form", "chat-form");
  const input = el("textarea");
  input.rows = 1;
  input.placeholder = "Type a message…";
  input.maxLength = 1000;
  const send = el("button", "btn btn-primary btn-sm", "Send");
  form.append(input, send);
  box.append(list, form);
  let lastCount = -1;

  function render(messages) {
    if (messages.length === lastCount) return;  // nothing new
    lastCount = messages.length;
    list.replaceChildren();
    if (!messages.length) {
      list.appendChild(el("div", "chat-empty", box.dataset.chat === "admin"
        ? "No messages in this conversation yet."
        : "Hi! 👋 How can we help today? Send a message and our team will reply here."));
    }
    const mine = box.dataset.chat === "admin" ? "admin" : "customer";
    messages.forEach((m) => {
      const bubble = el("div", "bubble " + (m.sender === mine ? "me" : "them"));
      bubble.appendChild(el("p", "", m.body));
      bubble.appendChild(el("span", "bubble-time", m.time));
      list.appendChild(bubble);
    });
    list.scrollTop = list.scrollHeight;
  }

  async function refresh() {
    const url = getUrl();
    if (!url) return;
    try { const data = await api(url); render(data.messages); box.dispatchEvent(new CustomEvent("chat:data", { detail: data })); }
    catch (e) { /* temporary network problem: try again on the next poll */ }
  }

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const url = getUrl();
    const body = input.value.trim();
    if (!url || !body) return;
    send.disabled = true;
    try { const data = await api(url, { body }); input.value = ""; render(data.messages); }
    catch (e) { alert("Message not sent. Please try again."); }
    send.disabled = false;
    input.focus();
  });
  input.addEventListener("keydown", (event) => {  // Enter sends, Shift+Enter makes a new line
    if (event.key === "Enter" && !event.shiftKey) { event.preventDefault(); form.requestSubmit(); }
  });

  return { refresh, reset: () => { lastCount = -1; list.replaceChildren(); } };
}

// Customer chat: full page and floating pop-up
document.querySelectorAll('[data-chat="customer"]').forEach((box) => {
  const pop = box.closest("[data-chat-pop]");
  const chat = mountChat(box, () => (pop && pop.hidden ? null : "/api/chat"));
  chat.refresh();
  setInterval(() => { if (!document.hidden) chat.refresh(); }, 4000);
  if (pop) {
    document.querySelector("[data-chat-open]").addEventListener("click", () => {
      pop.hidden = !pop.hidden;
      document.querySelector(".fab-badge")?.remove();
      if (!pop.hidden) { chat.refresh(); box.querySelector("textarea").focus(); }
    });
    document.querySelector("[data-chat-close]").addEventListener("click", () => { pop.hidden = true; });
  }
});

// Admin inbox: list of conversations + the chosen thread
const inbox = document.querySelector("[data-inbox]");
if (inbox) {
  let selected = inbox.dataset.selected || null;
  const listBox = inbox.querySelector("[data-chat-list]");
  const head = inbox.querySelector("[data-thread-head]");
  const thread = mountChat(inbox.querySelector('[data-chat="admin"]'), () => (selected ? `/api/admin/chat/${selected}` : null));

  inbox.querySelector('[data-chat="admin"]').addEventListener("chat:data", (event) => {
    const c = event.detail.customer;
    head.replaceChildren();
    const back = el("button", "inbox-back", "←");  // only shown on phones
    back.type = "button";
    back.setAttribute("aria-label", "Back to conversations");
    back.addEventListener("click", () => inbox.classList.remove("thread-open"));
    head.appendChild(back);
    head.appendChild(el("span", "avatar small", c.initials));
    const who = el("div");
    who.appendChild(el("strong", "", c.name));
    who.appendChild(el("span", "muted small", c.email));
    head.appendChild(who);
  });

  async function loadList() {
    try {
      const { chats } = await api("/api/admin/chats");
      // Keep the sidebar badge in step with the real unread count
      const total = chats.reduce((sum, c) => sum + (String(c.id) === String(selected) ? 0 : c.unread), 0);
      const badge = document.querySelector("[data-unread]");
      if (badge) { badge.textContent = total; badge.hidden = total === 0; }
      if (!chats.length) return;
      listBox.replaceChildren();
      inbox.querySelector("[data-inbox-count]").textContent = `${chats.length} total`;
      chats.forEach((c) => {
        const item = el("button", "inbox-item" + (String(c.id) === String(selected) ? " active" : ""));
        item.type = "button";
        item.appendChild(el("span", "avatar small", c.initials));
        const text = el("div", "inbox-item-text");
        const top = el("div", "inbox-item-top");
        top.appendChild(el("strong", "", c.name));
        top.appendChild(el("span", "muted small", c.time));
        text.appendChild(top);
        text.appendChild(el("span", "muted small inbox-preview", c.last || ""));
        item.appendChild(text);
        if (c.unread && String(c.id) !== String(selected)) item.appendChild(el("span", "nav-badge", String(c.unread)));
        item.addEventListener("click", () => {
          selected = c.id;
          history.replaceState(null, "", `?user=${c.id}`);
          thread.reset();
          thread.refresh().then(loadList);
          inbox.classList.add("thread-open");
        });
        listBox.appendChild(item);
      });
    } catch (e) { /* try again on the next poll */ }
  }

  loadList();
  if (selected) { thread.refresh(); inbox.classList.add("thread-open"); }
  setInterval(() => { if (!document.hidden) { loadList(); thread.refresh(); } }, 4000);
}

// ---------- Admin: show or hide the "Edit money" form under a customer ----------
document.querySelectorAll("[data-edit-toggle]").forEach((button) => {
  button.addEventListener("click", () => {
    const row = document.querySelector(`[data-edit-row="${button.dataset.editToggle}"]`);
    row.hidden = !row.hidden;
    button.textContent = row.hidden ? "Edit money" : "Close";
    if (!row.hidden) row.querySelector('input[name="amount"]').focus();
  });
});

// ---------- News headlines ----------
function timeAgo(seconds) {
  if (!seconds) return "";
  const mins = Math.round((Date.now() / 1000 - seconds) / 60);
  if (mins < 60) return `${Math.max(mins, 1)} min ago`;
  if (mins < 1440) return `${Math.round(mins / 60)} h ago`;
  return `${Math.round(mins / 1440)} d ago`;
}

const newsBox = document.querySelector("[data-news]");
if (newsBox) {
  const loadNews = () => api("/api/news").then(({ news }) => {
    newsBox.replaceChildren();
    if (!news.length) { newsBox.appendChild(el("p", "muted small", "News is unavailable right now.")); return; }
    news.forEach((n) => {
      const link = el("a", "news-item");
      link.href = n.link;
      link.target = "_blank";
      link.rel = "noopener noreferrer";  // open the article safely in a new tab
      link.appendChild(el("span", "news-source " + (n.source === "CoinDesk" ? "crypto" : "biz"), n.source));
      link.appendChild(el("strong", "", n.title));
      link.appendChild(el("span", "muted small", timeAgo(n.timestamp)));
      newsBox.appendChild(link);
    });
  }).catch(() => {});
  loadNews();
  setInterval(loadNews, 300000);  // refresh every 5 minutes
}

// ---------- International transfer form ----------
const intlForm = document.querySelector("[data-intl-form]");
if (intlForm) {
  const countrySelect = intlForm.querySelector("[data-country]");
  const fieldsBox = intlForm.querySelector("[data-country-fields]");
  const amountInput = intlForm.querySelector("[data-amount]");
  const quote = intlForm.querySelector("[data-quote]");
  const prefill = JSON.parse(intlForm.dataset.prefill || "{}");
  let fx = null;

  function drawFields() {
    // Show the bank detail boxes this country needs (IBAN, routing number, IFSC, ...)
    fieldsBox.replaceChildren();
    const country = fx && fx.countries[countrySelect.value];
    if (!country) return;
    country.fields.forEach((f) => {
      const label = el("label", "", f.label);
      const input = el("input");
      input.name = f.name;
      input.required = !f.kind.endsWith("_optional");
      input.value = prefill[f.name] || "";
      if (f.kind === "iban") input.placeholder = `${countrySelect.value}00 0000 0000 0000 0000`;
      if (f.kind.startsWith("digits") || f.kind === "aba") input.inputMode = "numeric";
      if (["iban", "swift", "swift_optional", "ifsc"].includes(f.kind)) input.classList.add("mono", "upper");
      label.appendChild(input);
      fieldsBox.appendChild(label);
    });
    updateQuote();
  }

  function updateQuote() {
    // Live preview of the rate, fee, total and what the recipient gets
    const country = fx && fx.countries[countrySelect.value];
    const amount = Number(amountInput.value);
    if (!country || !amount) { quote.hidden = true; return; }
    const rate = fx.rates[country.currency];
    const fee = fx.fee_pence / 100;
    quote.hidden = false;
    quote.querySelector("[data-q-rate]").textContent = `£1 = ${rate.toLocaleString("en-GB", { maximumFractionDigits: 4 })} ${country.currency}`;
    quote.querySelector("[data-q-total]").textContent = "£" + (amount + fee).toLocaleString("en-GB", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    quote.querySelector("[data-q-receive]").textContent =
      (amount * rate).toLocaleString("en-GB", { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + " " + country.currency;
    quote.querySelector("[data-q-note]").textContent = fx.live
      ? "Live exchange rate. The final rate is fixed when you press Send."
      : "Approximate rate (live rates are unavailable right now).";
  }

  api("/api/fx").then((data) => { fx = data; drawFields(); }).catch(() => {});
  countrySelect.addEventListener("change", () => { Object.keys(prefill).forEach((k) => delete prefill[k]); drawFields(); });
  amountInput.addEventListener("input", updateQuote);
}

// ---------- Sort code: add the dashes as you type (123456 -> 12-34-56) ----------
document.querySelectorAll("[data-sort-code]").forEach((input) => {
  input.addEventListener("input", () => {
    const digits = input.value.replace(/\D/g, "").slice(0, 6);
    input.value = digits.match(/.{1,2}/g)?.join("-") || "";
  });
});
