const scanForm = document.querySelector("#scan");
const entryForm = document.querySelector("#entry");
const photo = document.querySelector("#photo");
const grams = document.querySelector("#grams");
const portionPreview = document.querySelector("#portion-preview");
const dailyEntries = document.querySelector("#daily-entries");
const entriesEmpty = document.querySelector("#entries-empty");
const productPanel = document.querySelector("#product");
const statusLine = document.querySelector("#status");
const dailyStatus = document.querySelector("#daily-status");
const number = new Intl.NumberFormat("ru", { maximumFractionDigits: 2 });
const dayLabel = new Intl.DateTimeFormat("ru", { dateStyle: "long", timeZone: "UTC" });
let product;
const editor = document.querySelector("#editor");
const editForm = document.querySelector("#edit-form");
const editGrams = document.querySelector("#edit-grams");
const editStatus = document.querySelector("#edit-status");
const logStatus = document.querySelector("#log-status");
let selectedEntry;
let busy = false;
let requestId = 0;

function setStatus(element, message, error = false) {
  element.textContent = message;
  element.classList.toggle("error", error);
  element.hidden = !message;
}

function renderNutrition(parent, values) {
  for (const cell of document.querySelectorAll(parent + " [data-value]")) {
    const key = cell.dataset.value;
    cell.textContent = number.format(values[key]) + (key === "kcal" ? " ккал" : " г");
  }
}

function renderEntries(entries) {
  const items = entries.map((entry) => {
    const { name, grams, portion } = entry;
    const item = document.createElement("li");
    const title = document.createElement("strong");
    title.textContent = name;
    const details = document.createElement("small");
    details.textContent = [
      number.format(grams) + " г",
      number.format(portion.kcal) + " ккал",
      "Б " + number.format(portion.protein) + " г",
      "Ж " + number.format(portion.fat) + " г",
      "У " + number.format(portion.carbs) + " г",
    ].join(" · ");
    const edit = document.createElement("button");
    edit.type = "button";
    edit.disabled = busy;
    edit.className = "secondary";
    edit.textContent = "Изменить";
    edit.setAttribute("aria-label", "Изменить порцию: " + name);
    edit.addEventListener("click", () => {
      selectedEntry = entry;
      document.querySelector("#edit-name").textContent = name;
      editGrams.value = grams;
      setStatus(editStatus, "");
      editor.showModal();
      editGrams.select();
    });
    item.append(title, details, edit);
    return item;
  });
  dailyEntries.replaceChildren(...items);
  entriesEmpty.hidden = entries.length !== 0;
}

function renderPortion() {
  portionPreview.hidden = !product || !grams.validity.valid;
  if (portionPreview.hidden) return;
  const factor = grams.valueAsNumber / 100;
  const values = Object.entries(product.per_100g).map(([key, value]) => [key, value * factor]);
  renderNutrition("#portion", Object.fromEntries(values));
}

function renderDay(result) {
  const day = document.querySelector("#day");
  day.dateTime = result.day;
  day.textContent = dayLabel.format(new Date(result.day));
  renderGoals(result.totals, result.goal);
  renderEntries(result.entries);
  setStatus(dailyStatus, "");
}

async function api(url, options = {}) {
  if (csrf) {
    options.headers = { ...options.headers, "X-BarCal": csrf };
  }
  let response;
  try {
    response = await fetch(url, options);
  } catch {
    throw new Error("Связь с BarCal потеряна. Проверьте подключение.");
  }
  const body = await response.json().catch(() => null);
  if (!response.ok || !body) {
    const error = new Error(typeof body?.detail === "string" ? body.detail : "Проверьте данные и повторите.");
    error.status = response.status;
    if (csrf && [401, 403].includes(response.status)) lockDiary();
    throw error;
  }
  return body;
}

function clearProduct() {
  product = undefined;
  productPanel.hidden = true;
  portionPreview.hidden = true;
  entryForm.reset();
}

function setBusy(value) {
  busy = value;
  for (const control of document.querySelectorAll("button, input")) {
    control.disabled = value;
  }
}

grams.addEventListener("input", renderPortion);

photo.addEventListener("change", () => {
  clearProduct();
  setStatus(statusLine, "");
});

scanForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  clearProduct();
  const file = photo.files[0];
  if (!file) return;
  if (file.size > 16 * 1024 * 1024) {
    setStatus(statusLine, "Фото больше 16 МБ. Выберите файл меньшего размера.", true);
    return;
  }
  setBusy(true);
  setStatus(statusLine, "Распознаём штрихкод и ищем продукт…");
  try {
    product = await api("/api/scan", { method: "POST", body: file });
    document.querySelector("#product-name").textContent = product.name;
    document.querySelector("#barcode").textContent = product.barcode;
    renderNutrition("#per-100g", product.per_100g);
    productPanel.hidden = false;
    setStatus(statusLine, "");
  } catch (error) {
    setStatus(statusLine, error.message, true);
  } finally {
    setBusy(false);
    if (product) grams.focus();
  }
});

entryForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!product) return;
  setBusy(true);
  setStatus(statusLine, "Сохраняем порцию…");
  try {
    const result = await api("/api/entries", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ product, grams: grams.valueAsNumber }),
    });
    requestId++;
    setStatus(logStatus, "");
    renderDay(result);
    clearProduct();
    scanForm.reset();
    setStatus(statusLine, "Порция добавлена в дневник.");
  } catch (error) {
    setStatus(statusLine, error.message, true);
  } finally {
    setBusy(false);
  }
});

async function refreshDay() {
  if (busy || editor.open || goalsDialog.open) return;
  const current = ++requestId;
  setStatus(logStatus, "");
  try {
    const result = await api("/api/today", { cache: "no-store" });
    if (current === requestId) renderDay(result);
  } catch (error) {
    if (current === requestId) setStatus(dailyStatus, error.message, true);
  }
}

async function changeEntry(method) {
  if (busy) return;
  const options = { method };
  if (method === "PATCH") {
    options.headers = { "Content-Type": "application/json" };
    options.body = JSON.stringify({ grams: editGrams.valueAsNumber });
  }
  requestId++;
  setBusy(true);
  setStatus(editStatus, "");
  try {
    const result = await api("/api/entries/" + selectedEntry.revision, options);
    renderDay(result);
    editor.close();
    setStatus(statusLine, "");
    setStatus(logStatus, method === "PATCH" ? "Вес порции обновлён." : "Запись удалена.");
  } catch (error) {
    if (error.status === 409) {
      editor.close();
      setStatus(logStatus, error.message, true);
    } else {
      setStatus(editStatus, error.message, true);
    }
  } finally {
    setBusy(false);
  }
}

editForm.addEventListener("submit", (event) => {
  event.preventDefault();
  changeEntry("PATCH");
});
editor.addEventListener("cancel", (event) => {
  if (busy) event.preventDefault();
});
document.querySelector("#cancel").addEventListener("click", () => editor.close());
document.querySelector("#remove").addEventListener("click", () => {
  if (window.confirm("Удалить из дневника «" + selectedEntry.name + "»?")) {
    changeEntry("DELETE");
  }
});
document.querySelector("#refresh").addEventListener("click", refreshDay);

const auth = document.querySelector("#auth");
const password = document.querySelector("#password");
const reveal = document.querySelector("#reveal");
const welcome = document.querySelector("#welcome");
const diary = document.querySelector("main");
const authStatus = document.querySelector("#auth-status");
let csrf;
let registering = false;

function setPasswordVisible(visible) {
  password.type = visible ? "text" : "password";
  reveal.setAttribute("aria-pressed", visible);
  reveal.setAttribute("aria-label", visible ? "Скрыть пароль" : "Показать пароль");
}

function setMode(create) {
  registering = create;
  document.querySelector("#register").setAttribute("aria-pressed", create);
  document.querySelector("#login").setAttribute("aria-pressed", !create);
  document.querySelector("#login-hint").hidden = !create;
  document.querySelector("#submit-auth").textContent = create ? "Создать аккаунт" : "Войти";
  password.placeholder = create ? "Минимум 10 символов" : "Введите пароль";
  password.autocomplete = create ? "new-password" : "current-password";
  password.value = "";
  setPasswordVisible(false);
  setStatus(authStatus, "");
}

document.querySelector("#login").onclick = () => setMode(false);
document.querySelector("#register").onclick = () => setMode(true);
reveal.onclick = () => setPasswordVisible(password.type === "password");

function openDiary(session) {
  csrf = session.csrf;
  document.querySelector("#name").textContent = "@" + session.username;
  auth.reset();
  welcome.hidden = true;
  diary.hidden = false;
  refreshDay();
}

function lockDiary() {
  diary.hidden = true;
  editor.close();
  goalsDialog.close();
  location.reload();
}

auth.onsubmit = async (event) => {
  event.preventDefault();
  setStatus(authStatus, "");
  const credentials = Object.fromEntries(new FormData(auth));
  setBusy(true);
  try {
    const session = await api(registering ? "/api/auth/register" : "/api/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-BarCal": "login" },
      body: JSON.stringify(credentials),
    });
    setBusy(false);
    openDiary(session);
  } catch (error) {
    setStatus(authStatus, error.message, true);
    setBusy(false);
  }
};

document.querySelector("#logout").onclick = async () => {
  setBusy(true);
  try {
    await api("/api/auth/logout", { method: "POST" });
    lockDiary();
  } catch (error) {
    setBusy(false);
    setStatus(dailyStatus, error.message, true);
  }
};

async function checkSession() {
  try {
    const session = await api("/api/auth/session");
    if (!csrf) openDiary(session);
    else if (session.csrf !== csrf) lockDiary();
    else refreshDay();
  } catch (error) {
    if (csrf) {
      setStatus(dailyStatus, error.message, true);
      return;
    }
    auth.hidden = false;
    setStatus(authStatus, error.status === 401 ? "" : error.message, true);
  }
}

api("/api/server").then((server) => {
  for (const label of document.querySelectorAll(".server")) {
    label.textContent = server.public_url ? "Адрес сервера · " + server.public_url : "Локальный режим · VPS не подключён";
    label.hidden = false;
  }
}).catch(() => {});

document.addEventListener("visibilitychange", () => {
  if (!document.hidden && !busy) checkSession();
});
window.addEventListener("pageshow", (event) => {
  if (event.persisted) checkSession();
});
checkSession();
