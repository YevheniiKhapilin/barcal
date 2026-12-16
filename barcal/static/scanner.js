import { portion } from "./nutrition.js";
import { api, number, setStatus } from "./ui.js";

const scanForm = document.querySelector("#scan");
const entryForm = document.querySelector("#entry");
const photo = document.querySelector("#photo");
const grams = document.querySelector("#grams");
const portionPreview = document.querySelector("#portion-preview");
const productPanel = document.querySelector("#product");
const statusLine = document.querySelector("#status");
let product;

function renderNutrition(parent, values) {
  for (const cell of document.querySelectorAll(parent + " [data-value]")) {
    const key = cell.dataset.value;
    cell.textContent = number.format(values[key]) + (key === "kcal" ? " ккал" : " г");
  }
}

function renderPortion() {
  portionPreview.hidden = !product || !grams.validity.valid;
  if (portionPreview.hidden) return;
  renderNutrition("#portion", portion(product.per_100g, grams.valueAsNumber));
}

function clearProduct() {
  product = undefined;
  productPanel.hidden = true;
  portionPreview.hidden = true;
  entryForm.reset();
}

grams.addEventListener("input", renderPortion);

photo.addEventListener("change", () => {
  clearProduct();
  setStatus(statusLine, "");
});

scanForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (api.busy) return;
  clearProduct();
  const file = photo.files[0];
  if (!file) return;
  if (file.size > 16 * 1024 * 1024) {
    setStatus(statusLine, "Фото больше 16 МБ. Выберите файл меньшего размера.", true);
    return;
  }
  setStatus(statusLine, "Распознаём штрихкод и ищем продукт…");
  try {
    product = await api.submit("/api/scan", { method: "POST", body: file });
    if (!product) return;
    document.querySelector("#product-name").textContent = product.name;
    document.querySelector("#barcode").textContent = product.barcode;
    renderNutrition("#per-100g", product.per_100g);
    productPanel.hidden = false;
    setStatus(statusLine, "");
  } catch (error) {
    setStatus(statusLine, error.message, true);
  }
  if (product) grams.focus();
});

export function setupScanner(renderDay) {
  entryForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!product || api.busy) return;
    setStatus(statusLine, "Сохраняем порцию…");
    try {
      const result = await api.submit("/api/entries", {
        method: "POST", json: { product, grams: grams.valueAsNumber },
      });
      if (!result) return;
      renderDay(result);
      clearProduct();
      scanForm.reset();
      setStatus(statusLine, "Порция добавлена в дневник.");
    } catch (error) {
      const uncertain = !error.status || error.status >= 500;
      const hint = uncertain ? " Проверьте записи перед повторной отправкой." : "";
      setStatus(statusLine, error.message + hint, true);
    }
  });
}
