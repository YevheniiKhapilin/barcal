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
let entrySaved = false;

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
  const items = entries.map(({ name, grams, portion }) => {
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
    item.append(title, details);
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
  renderNutrition("#daily", result.totals);
  renderEntries(result.entries);
  setStatus(dailyStatus, "");
}

async function api(url, options) {
  let response;
  try {
    response = await fetch(url, options);
  } catch {
    throw new Error("Связь с BarCal потеряна. Проверьте подключение.");
  }
  const body = await response.json().catch(() => null);
  if (!response.ok || !body) {
    throw new Error(typeof body?.detail === "string" ? body.detail : "Запрос не выполнен. Проверьте данные и повторите.");
  }
  return body;
}

function clearProduct() {
  product = undefined;
  productPanel.hidden = true;
  portionPreview.hidden = true;
  entryForm.reset();
}

function setBusy(busy) {
  for (const control of document.querySelectorAll("form button, form input")) {
    control.disabled = busy;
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
    entrySaved = true;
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

api("/api/today").then((result) => {
  if (!entrySaved) renderDay(result);
}).catch((error) => {
  if (!entrySaved) setStatus(dailyStatus, error.message, true);
});
