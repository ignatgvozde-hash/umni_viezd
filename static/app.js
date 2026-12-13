"use strict";

// ── ПРЕСЕТЫ АВТОМОБИЛЕЙ ────────────────────────────────────────────────────
// Иконки: только эмодзи до Unicode 12 (широкая поддержка на Windows 10+)
const VEHICLE_PRESETS = [
  { id: "small",   icon: "🚗",  name: "Малолитражка",    cons: 6.5,  ex: "Hyundai Solaris, VW Polo"     },
  { id: "sedan",   icon: "🚙",  name: "Седан / Хэтчбек", cons: 8.0,  ex: "Toyota Camry, Skoda Octavia"  },
  { id: "suv",     icon: "🚕",  name: "Кроссовер",       cons: 9.5,  ex: "Kia Sportage, Hyundai Tucson"  },
  { id: "offroad", icon: "🚚",  name: "Внедорожник",     cons: 12.0, ex: "Land Cruiser, BMW X5"          },
  { id: "minivan", icon: "🚐",  name: "Минивэн",         cons: 11.0, ex: "VW Multivan, Ford Tourneo"     },
  { id: "pickup",  icon: "🚛",  name: "Пикап",           cons: 11.5, ex: "Ford Ranger, Mitsubishi L200"  },
  { id: "sport",   icon: "🏎️", name: "Спорткар",        cons: 13.0, ex: "BMW M3, Porsche Cayman"        },
  { id: "hybrid",  icon: "⚡",  name: "Гибрид",          cons: 4.5,  ex: "Toyota Prius, Kia Niro"        },
];

// ── ЧАСОВЫЕ ПОЯСА (UTC-смещения) ──────────────────────────────────────────
const TZ_OPTIONS = [
  { v: "-12",  l: "UTC−12" },
  { v: "-11",  l: "UTC−11" },
  { v: "-10",  l: "UTC−10  · Гавайи" },
  { v: "-9",   l: "UTC−9   · Аляска" },
  { v: "-8",   l: "UTC−8   · Лос-Анджелес, Ванкувер" },
  { v: "-7",   l: "UTC−7   · Денвер, Феникс" },
  { v: "-6",   l: "UTC−6   · Чикаго, Мехико" },
  { v: "-5",   l: "UTC−5   · Нью-Йорк, Богота" },
  { v: "-4",   l: "UTC−4   · Каракас, Манаус" },
  { v: "-3",   l: "UTC−3   · Буэнос-Айрес, Бразилиа" },
  { v: "-2",   l: "UTC−2" },
  { v: "-1",   l: "UTC−1   · Азорские острова" },
  { v: "0",    l: "UTC+0   · Лондон, Дублин, Рейкьявик" },
  { v: "1",    l: "UTC+1   · Берлин, Рим, Варшава" },
  { v: "2",    l: "UTC+2   · Хельсинки, Киев, Рига" },
  { v: "3",    l: "UTC+3   · Москва, Минск, Стамбул" },
  { v: "4",    l: "UTC+4   · Баку, Дубай, Самара" },
  { v: "5",    l: "UTC+5   · Екатеринбург, Ташкент" },
  { v: "5.5",  l: "UTC+5:30 · Индия, Шри-Ланка" },
  { v: "6",    l: "UTC+6   · Омск, Алматы, Бангладеш" },
  { v: "6.5",  l: "UTC+6:30 · Мьянма" },
  { v: "7",    l: "UTC+7   · Красноярск, Бангкок, Джакарта" },
  { v: "8",    l: "UTC+8   · Иркутск, Пекин, Сингапур" },
  { v: "9",    l: "UTC+9   · Якутск, Токио, Сеул" },
  { v: "9.5",  l: "UTC+9:30 · Аделаида (зима)" },
  { v: "10",   l: "UTC+10  · Владивосток, Сидней" },
  { v: "11",   l: "UTC+11  · Магадан, Сахалин" },
  { v: "12",   l: "UTC+12  · Камчатка, Окленд" },
  { v: "13",   l: "UTC+13  · Тонга, Самоа" },
  { v: "14",   l: "UTC+14  · Острова Лайн" },
];

// ── STATE ──────────────────────────────────────────────────────────────────
let lastResult      = null;
let currentSettings = {};   // последние загруженные настройки

// ── INIT ───────────────────────────────────────────────────────────────────
document.addEventListener("DOMContentLoaded", async () => {
  buildVehicleGrid();
  buildTzSelect();          // заполнить список часовых поясов
  setDefaultDate();
  setupTabs();
  setupPlanForm();
  setupSaveBtn();
  setupSettingsForm();
  setupThemeToggleBtn();

  // Загружаем настройки с сервера ДО первого рендера,
  // чтобы тема/цвет применились сразу и не было «мигания»
  await loadAndApplySettings();
});

// ── ТЕМА И ЦВЕТ (применение к <html>) ─────────────────────────────────────
function applyTheme(theme) {
  document.documentElement.setAttribute("data-theme", theme);
  document.getElementById("theme-toggle").textContent = theme === "dark" ? "☀️" : "🌙";
  // кнопки в настройках
  document.querySelectorAll(".theme-opt").forEach(b =>
    b.classList.toggle("active", b.dataset.val === theme)
  );
}

function applyColor(color) {
  document.documentElement.setAttribute("data-color", color);
  document.querySelectorAll(".color-chip").forEach(c =>
    c.classList.toggle("active", c.dataset.color === color)
  );
}

// ── КНОПКА ТЕМЫ В ШАПКЕ ───────────────────────────────────────────────────
function setupThemeToggleBtn() {
  document.getElementById("theme-toggle").addEventListener("click", async () => {
    const cur = document.documentElement.getAttribute("data-theme") || "light";
    const next = cur === "light" ? "dark" : "light";
    applyTheme(next);
    currentSettings.theme = next;
    await quickSaveSetting("theme", next);
  });
}

// Сохранить одну настройку без перезагрузки всего формы
async function quickSaveSetting(key, value) {
  const payload = { ...currentSettings, [key]: value };
  await fetch("/api/settings", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  currentSettings[key] = value;
}

// ── ЗАГРУЗИТЬ И ПРИМЕНИТЬ НАСТРОЙКИ ───────────────────────────────────────
async function loadAndApplySettings() {
  const data = await fetch("/api/settings").then(r => r.json()).catch(() => ({}));
  currentSettings = data;

  applyTheme(data.theme || "light");
  applyColor(data.color || "blue");

  // Заполняем форму настроек (даже если вкладка не открыта)
  _fillSettingsForm(data);
}

async function loadSettings() {
  await loadAndApplySettings();
}

function _fillSettingsForm(data) {
  const fp = document.getElementById("s-fuel-price");
  const co = document.getElementById("s-consumption");
  if (fp) fp.value = data.fuel_price ?? 55;
  if (co) co.value = data.consumption ?? 7.5;

  const cur = document.getElementById("s-currency");
  if (cur) cur.value = data.currency || "RUB";

  const tz = document.getElementById("s-timezone");
  if (tz) {
    // data.timezone может быть строкой-числом ("3", "5.5") или legacy IANA ("Europe/Moscow")
    const rawTz = String(data.timezone ?? "3");
    const num   = parseFloat(rawTz);
    if (!isNaN(num)) {
      // Ищем точное совпадение среди option.value
      const match = TZ_OPTIONS.find(o => parseFloat(o.v) === num);
      tz.value = match ? match.v : "3";
    } else {
      tz.value = "3"; // IANA-строка из старой БД — по умолчанию UTC+3 (Москва)
    }
  }

  if (data.rates) {
    const re = document.getElementById("rate-eur");
    const ru = document.getElementById("rate-usd");
    if (re) re.textContent = (+data.rates.EUR).toFixed(0);
    if (ru) ru.textContent = (+data.rates.USD).toFixed(0);
  }

  // Режим авто
  const mode = data.vehicle_mode || "preset";
  setVehicleMode(mode);
  if (mode === "preset") selectVehicleCard(data.vehicle_type || "sedan");
}

// ── СПИСОК ЧАСОВЫХ ПОЯСОВ ─────────────────────────────────────────────────
function buildTzSelect() {
  const sel = document.getElementById("s-timezone");
  if (!sel) return;
  sel.innerHTML = TZ_OPTIONS.map(o =>
    `<option value="${o.v}">${o.l}</option>`
  ).join("");
}

// ── СЕТКА АВТОМОБИЛЕЙ ─────────────────────────────────────────────────────
function buildVehicleGrid() {
  const grid = document.getElementById("vehicle-grid");
  if (!grid) return;
  grid.innerHTML = VEHICLE_PRESETS.map(v => `
    <button type="button" class="vehicle-card" data-id="${v.id}" onclick="selectVehicleCard('${v.id}')">
      <span class="v-icon">${v.icon}</span>
      <span class="v-name">${v.name}</span>
      <span class="v-cons">${v.cons} л/100км</span>
      <span class="v-ex">${v.ex}</span>
    </button>
  `).join("");
}

function selectVehicleCard(id) {
  document.querySelectorAll(".vehicle-card").forEach(c =>
    c.classList.toggle("selected", c.dataset.id === id)
  );
  const preset = VEHICLE_PRESETS.find(v => v.id === id);
  if (preset) {
    const el = document.getElementById("s-consumption");
    if (el) el.value = preset.cons;
  }
}

function setVehicleMode(mode) {
  const isPreset = mode === "preset";
  document.getElementById("mode-preset").classList.toggle("active", isPreset);
  document.getElementById("mode-manual").classList.toggle("active", !isPreset);
  document.getElementById("vehicle-presets").classList.toggle("hidden", !isPreset);
  document.getElementById("vehicle-manual").classList.toggle("hidden", isPreset);
}

// ── ФОРМА НАСТРОЕК ─────────────────────────────────────────────────────────
function setupSettingsForm() {
  // Переключатель режима авто
  document.getElementById("mode-preset").addEventListener("click", () => setVehicleMode("preset"));
  document.getElementById("mode-manual").addEventListener("click", () => setVehicleMode("manual"));

  // Кнопки темы
  document.querySelectorAll(".theme-opt").forEach(btn => {
    btn.addEventListener("click", () => {
      applyTheme(btn.dataset.val);
    });
  });

  // Кружки цветов
  document.querySelectorAll(".color-chip").forEach(chip => {
    chip.addEventListener("click", () => {
      applyColor(chip.dataset.color);
    });
  });

  // Сохранение
  document.getElementById("settings-form").addEventListener("submit", async (e) => {
    e.preventDefault();

    const mode        = document.getElementById("mode-preset").classList.contains("active") ? "preset" : "manual";
    const vehicleType = document.querySelector(".vehicle-card.selected")?.dataset.id || "sedan";
    const theme       = document.documentElement.getAttribute("data-theme") || "light";
    const color       = document.documentElement.getAttribute("data-color") || "blue";

    const payload = {
      fuel_price:   parseFloat(document.getElementById("s-fuel-price").value),
      consumption:  parseFloat(document.getElementById("s-consumption").value),
      currency:     document.getElementById("s-currency").value,
      timezone:     document.getElementById("s-timezone").value.trim(),
      theme,
      color,
      vehicle_mode: mode,
      vehicle_type: vehicleType,
    };

    const resp = await fetch("/api/settings", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await resp.json();

    if (!resp.ok) {
      alert(data.detail || "Ошибка сохранения");
      return;
    }
    currentSettings = { ...currentSettings, ...payload };

    const ok = document.getElementById("settings-saved");
    ok.classList.remove("hidden");
    setTimeout(() => ok.classList.add("hidden"), 2500);
  });
}

// ── ИНИЦИАЛИЗАЦИЯ ФОРМЫ ────────────────────────────────────────────────────
function setDefaultDate() {
  const today = new Date().toISOString().slice(0, 10);
  document.getElementById("arrive-date").value = today;

  const d = new Date(Date.now() + 2 * 60 * 60 * 1000);
  d.setMinutes(d.getMinutes() < 30 ? 30 : 0);
  if (d.getMinutes() === 0) d.setHours(d.getHours() + 1);
  document.getElementById("arrive-time").value =
    `${String(d.getHours()).padStart(2,"0")}:${String(d.getMinutes()).padStart(2,"0")}`;
}

// ── TABS ───────────────────────────────────────────────────────────────────
function setupTabs() {
  document.querySelectorAll(".tab").forEach(btn => {
    btn.addEventListener("click", () => {
      const tab = btn.dataset.tab;
      document.querySelectorAll(".tab").forEach(b => b.classList.remove("active"));
      document.querySelectorAll(".tab-content").forEach(s => s.classList.add("hidden"));
      btn.classList.add("active");
      document.getElementById(`tab-${tab}`).classList.remove("hidden");

      if (tab === "history")   loadHistory();
      if (tab === "favorites") loadFavorites();
      if (tab === "settings")  loadSettings();
    });
  });
}

// ── PLAN FORM ──────────────────────────────────────────────────────────────
function setupPlanForm() {
  document.getElementById("plan-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    await runPlan();
  });
}

async function runPlan(origin, destination) {
  origin      = origin      || document.getElementById("origin").value.trim();
  destination = destination || document.getElementById("destination").value.trim();
  const date  = document.getElementById("arrive-date").value;
  const time  = document.getElementById("arrive-time").value;
  if (!origin || !destination || !date || !time) return;

  setLoading(true);
  hideError();
  document.getElementById("result").classList.add("hidden");

  try {
    const resp = await fetch("/api/plan", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ origin, destination, arrive_by: time, arrive_by_date: date }),
    });
    const data = await resp.json();
    if (!resp.ok) throw new Error(data.detail || "Ошибка сервера");
    lastResult = { data, origin, destination };
    renderResult(data, origin, destination);
  } catch (err) {
    showError(err.message);
  } finally {
    setLoading(false);
  }
}

// ── RENDER RESULT ──────────────────────────────────────────────────────────
function renderResult(data, origin, destination) {
  const best = data.best;
  document.getElementById("res-depart").textContent = best.depart;
  document.getElementById("res-arrive").textContent = `прибытие ~${best.arrive_predicted}`;

  document.getElementById("res-stats").innerHTML = `
    <div class="result-stat"><span class="stat-value">${best.time_min} мин</span><span class="stat-label">в пути</span></div>
    <div class="result-stat"><span class="stat-value">${best.distance_km} км</span><span class="stat-label">расстояние</span></div>
    <div class="result-stat"><span class="stat-value">${best.cost_display}</span><span class="stat-label">топливо</span></div>
    <div class="result-stat"><span class="stat-value">${best.weather}</span><span class="stat-label">погода</span></div>
  `;

  const expList = document.getElementById("res-explanation");
  expList.innerHTML = (data.explanation || []).map(l => `<li>${escHtml(l)}</li>`).join("");

  renderTop3(data.top3, best.depart);
  renderChart(data.all);

  document.getElementById("fav-name").value = `${origin} → ${destination}`;
  document.getElementById("result").classList.remove("hidden");
  document.getElementById("result").scrollIntoView({ behavior: "smooth", block: "start" });
}

function renderTop3(top3, bestDepart) {
  const tbl = document.getElementById("res-top3");
  const rows = top3.map((it, i) => {
    const isBest = it.depart === bestDepart;
    const badge = i === 0
      ? `<span class="badge badge-green">лучший</span>`
      : `<span class="badge badge-yellow">+${it.time_min - top3[0].time_min} мин</span>`;
    return `<tr class="${isBest ? "best-row" : ""}">
      <td>${it.depart}</td>
      <td>${it.time_min} мин</td>
      <td>${it.distance_km} км</td>
      <td>${escHtml(it.cost_display)}</td>
      <td>${badge}</td>
    </tr>`;
  });
  tbl.innerHTML = `
    <thead><tr>
      <th>Выезд</th><th>Время</th><th>Км</th><th>Топливо</th><th></th>
    </tr></thead>
    <tbody>${rows.join("")}</tbody>
  `;
}

function renderChart(candidates) {
  const canvas = document.getElementById("chart");
  if (!canvas) return;

  const W = Math.max(candidates.length * 40, 400);
  const H = 140;
  canvas.width  = W;
  canvas.height = H;
  const ctx = canvas.getContext("2d");

  const times = candidates.map(c => c.time_min);
  const minT  = Math.min(...times);
  const maxT  = Math.max(...times);
  const range = maxT - minT || 1;

  const padL = 8, padR = 8, padT = 12, padB = 28;
  const plotW = W - padL - padR;
  const plotH = H - padT - padB;
  const accent = getComputedStyle(document.documentElement).getPropertyValue("--accent").trim() || "#2563eb";

  ctx.clearRect(0, 0, W, H);

  const barW = Math.max(plotW / candidates.length - 4, 8);
  candidates.forEach((c, i) => {
    const x = padL + i * (plotW / candidates.length) + (plotW / candidates.length - barW) / 2;
    const ratio = (c.time_min - minT) / range;
    const bh = Math.max(plotH * 0.15, plotH * (0.15 + ratio * 0.85));
    const y = padT + plotH - bh;

    const r = Math.round(ratio * 220);
    const g = Math.round((1 - ratio) * 160 + 60);
    ctx.fillStyle = `rgb(${r},${g},60)`;
    ctx.beginPath();
    ctx.roundRect(x, y, barW, bh, 3);
    ctx.fill();

    ctx.fillStyle = getComputedStyle(document.documentElement).getPropertyValue("--muted").trim() || "#6b7280";
    ctx.font = "10px sans-serif";
    ctx.textAlign = "center";
    ctx.fillText(c.depart, x + barW / 2, H - 10);
  });

  // Линия лучшего
  const bestIdx = times.indexOf(minT);
  const bx = padL + bestIdx * (plotW / candidates.length) + (plotW / candidates.length) / 2;
  ctx.strokeStyle = accent;
  ctx.setLineDash([3, 3]);
  ctx.lineWidth = 1.5;
  ctx.beginPath();
  ctx.moveTo(bx, padT);
  ctx.lineTo(bx, H - padB);
  ctx.stroke();
  ctx.setLineDash([]);
}

// ── SAVE TO FAVORITES ──────────────────────────────────────────────────────
function setupSaveBtn() {
  document.getElementById("save-btn").addEventListener("click", async () => {
    if (!lastResult) return;
    const name = document.getElementById("fav-name").value.trim();
    if (!name) { alert("Введите название маршрута"); return; }
    await fetch("/api/favorites", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name, origin: lastResult.origin, destination: lastResult.destination }),
    });
    alert("Маршрут сохранён в избранное!");
  });
}

// ── HISTORY ────────────────────────────────────────────────────────────────
async function loadHistory() {
  const el = document.getElementById("history-list");
  el.innerHTML = "<p class='muted'>Загрузка…</p>";
  const data = await fetch("/api/history").then(r => r.json());
  if (!data.length) { el.innerHTML = "<p class='muted'>История пуста.</p>"; return; }
  el.innerHTML = data.map(h => `
    <div class="history-item">
      <div class="route-info">
        <div class="route-name">${escHtml(h.origin)} → ${escHtml(h.destination)}</div>
        <div class="route-sub">Выезд ${h.best_depart || "—"} · ${h.best_min || "—"} мин · ${h.cost_rub || "—"} ₽ · ${escHtml(h.weather || "")} · ${h.created_at?.slice(0,16) || ""}</div>
      </div>
      <div class="item-actions">
        <button class="btn-use" onclick="useHistory('${escAttr(h.origin)}','${escAttr(h.destination)}')">Повторить</button>
      </div>
    </div>
  `).join("");
}

function useHistory(origin, destination) {
  document.getElementById("origin").value = origin;
  document.getElementById("destination").value = destination;
  switchTab("plan");
}

// ── FAVORITES ──────────────────────────────────────────────────────────────
async function loadFavorites() {
  const el = document.getElementById("favorites-list");
  el.innerHTML = "<p class='muted'>Загрузка…</p>";
  const data = await fetch("/api/favorites").then(r => r.json());
  if (!data.length) { el.innerHTML = "<p class='muted'>Нет сохранённых маршрутов.</p>"; return; }
  el.innerHTML = data.map(f => `
    <div class="fav-item" id="fav-${f.id}">
      <div class="route-info">
        <div class="route-name">${escHtml(f.name)}</div>
        <div class="route-sub">${escHtml(f.origin)} → ${escHtml(f.destination)}</div>
      </div>
      <div class="item-actions">
        <button class="btn-use" onclick="useFavorite('${escAttr(f.origin)}','${escAttr(f.destination)}')">Использовать</button>
        <button class="btn-danger" onclick="deleteFavorite(${f.id})">✕</button>
      </div>
    </div>
  `).join("");
}

async function deleteFavorite(id) {
  await fetch(`/api/favorites/${id}`, { method: "DELETE" });
  document.getElementById(`fav-${id}`)?.remove();
}

function useFavorite(origin, destination) {
  document.getElementById("origin").value = origin;
  document.getElementById("destination").value = destination;
  switchTab("plan");
}

// ── HELPERS ────────────────────────────────────────────────────────────────
function switchTab(tab) {
  document.querySelectorAll(".tab").forEach(b => b.classList.remove("active"));
  document.querySelectorAll(".tab-content").forEach(s => s.classList.add("hidden"));
  document.querySelector(`[data-tab="${tab}"]`).classList.add("active");
  document.getElementById(`tab-${tab}`).classList.remove("hidden");
}

function setLoading(on) {
  document.getElementById("loading").classList.toggle("hidden", !on);
  document.getElementById("plan-btn").disabled = on;
}

function showError(msg) {
  const el = document.getElementById("error-msg");
  el.textContent = msg;
  el.classList.remove("hidden");
}

function hideError() {
  document.getElementById("error-msg").classList.add("hidden");
}

function escHtml(s) {
  return String(s)
    .replace(/&/g,"&amp;").replace(/</g,"&lt;")
    .replace(/>/g,"&gt;").replace(/"/g,"&quot;");
}

function escAttr(s) {
  return String(s).replace(/'/g,"\\'");
}
