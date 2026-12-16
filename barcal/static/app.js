import { request } from "./api.js";
import { setupAuth } from "./auth.js";
import { renderGoals, setupGoals } from "./goals.js";
import { setupScanner } from "./scanner.js";
import { api, formatMacros, number, setStatus } from "./ui.js";

const dailyEntries = document.querySelector("#daily-entries");
const entriesEmpty = document.querySelector("#entries-empty");
const statusLine = document.querySelector("#status");
const dailyStatus = document.querySelector("#daily-status");
const dayLabel = new Intl.DateTimeFormat("ru", { dateStyle: "long", timeZone: "UTC" });
const editor = document.querySelector("#editor");
const editForm = document.querySelector("#edit-form");
const editGrams = document.querySelector("#edit-grams");
const editStatus = document.querySelector("#edit-status");
const logStatus = document.querySelector("#log-status");
let selectedEntry;

function renderEntries(entries) {
  const items = entries.map((entry) => {
    const { name, grams, portion } = entry;
    const item = document.createElement("li");
    const title = document.createElement("strong");
    title.textContent = name;
    const details = document.createElement("small");
    const weight = document.createElement("span");
    weight.textContent = number.format(grams) + "\u00a0г · " + number.format(portion.kcal) + "\u00a0ккал";
    const macros = document.createElement("span");
    macros.textContent = formatMacros(portion);
    details.append(weight, macros);
    const edit = document.createElement("button");
    edit.type = "button";
    edit.disabled = api.busy;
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

function renderDay(result) {
  const day = document.querySelector("#day");
  day.dateTime = result.day;
  day.textContent = dayLabel.format(new Date(result.day));
  renderGoals(result.totals, result.goal);
  renderEntries(result.entries);
  setStatus(dailyStatus, "");
  setStatus(logStatus, "");
}

async function refreshDay() {
  if (editor.open || document.querySelector("#goals").open) return;
  try {
    const result = await api.read("/api/today");
    if (result) renderDay(result);
  } catch (error) {
    setStatus(dailyStatus, error.message, true);
  }
}

async function changeEntry(method) {
  if (api.busy) return;
  const json = method === "PATCH" ? { grams: editGrams.valueAsNumber } : undefined;
  setStatus(editStatus, "");
  try {
    const result = await api.submit("/api/entries/" + selectedEntry.revision, { method, json });
    if (!result) return;
    renderDay(result);
    editor.close();
    setStatus(statusLine, "");
    setStatus(logStatus, method === "PATCH" ? "Вес порции обновлён." : "Запись удалена.");
  } catch (error) {
    if (error.status === 409) {
      editor.close();
      await refreshDay();
      setStatus(logStatus, "Запись уже изменена или удалена. Проверьте дневник.", true);
    } else {
      setStatus(editStatus, error.message, true);
    }
  }
}

editForm.addEventListener("submit", (event) => {
  event.preventDefault();
  changeEntry("PATCH");
});
editor.addEventListener("cancel", (event) => {
  if (api.busy) event.preventDefault();
});
document.querySelector("#cancel").addEventListener("click", () => editor.close());
document.querySelector("#remove").addEventListener("click", () => {
  if (window.confirm("Удалить из дневника «" + selectedEntry.name + "»?")) {
    changeEntry("DELETE");
  }
});
document.querySelector("#refresh").addEventListener("click", refreshDay);

async function showServer() {
  const label = document.querySelector("#server");
  try {
    const server = await request("/api/server");
    label.textContent = server.public_url || "Локальный режим";
  } catch (error) {
    label.textContent = "Не удалось проверить адрес сервера.";
    console.warn(error.message);
  }
}

showServer();
setupGoals(renderDay);
setupScanner(renderDay);
setupAuth(refreshDay);
