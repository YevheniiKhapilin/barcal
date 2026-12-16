import { createClient } from "./api.js";

export const number = new Intl.NumberFormat("ru", { maximumFractionDigits: 2 });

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
  for (const control of document.querySelectorAll("button, input, #goal-form select")) {
    control.disabled = value;
  }
}

export const api = createClient({ setBusy, lock: lockDiary });
