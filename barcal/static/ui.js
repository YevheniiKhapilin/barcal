import { createClient } from "./api.js";

export const number = new Intl.NumberFormat("ru", { maximumFractionDigits: 2 });

export function formatMacros(values) {
  return [
    "Б\u00a0" + number.format(values.protein) + "\u00a0г",
    "Ж\u00a0" + number.format(values.fat) + "\u00a0г",
    "У\u00a0" + number.format(values.carbs) + "\u00a0г",
  ].join(" · ");
}

export function setStatus(element, message, error = false) {
  element.textContent = message;
  element.classList.toggle("error", error);
  element.hidden = !message;
}

export function lockDiary() {
  document.querySelector("main").hidden = true;
  for (const dialog of document.querySelectorAll("dialog[open]")) dialog.close();
  location.reload();
}

function setBusy(value) {
  for (const control of document.querySelectorAll(":is(main, #welcome) :is(button, input, select)")) {
    control.disabled = value;
  }
}

export const api = createClient({ setBusy, lock: lockDiary });
