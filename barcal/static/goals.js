import { goalProgress } from "./nutrition.js";
import { api, formatMacros, number, setStatus } from "./ui.js";

const goalsDialog = document.querySelector("#goals");
const goalForm = document.querySelector("#goal-form");
const manualFields = document.querySelector("#manual-fields");
const autoFields = document.querySelector("#auto-fields");
const goalError = document.querySelector("#goal-error");
const previewBox = document.querySelector("#goal-preview");
const submitGoal = document.querySelector("#save-goal");
const goalsButton = document.querySelector("#open-goals");
const disableGoal = document.querySelector("#disable-goal");
const confirmDisable = document.querySelector("#confirm-disable");
const goalModes = goalsDialog.querySelector(".modes");
const metrics = ["kcal", "protein", "fat", "carbs"];
const goalLabels = { lose: "Снижение веса", maintain: "Поддержание веса", gain: "Набор веса" };
const goalNumber = new Intl.NumberFormat("ru", { maximumFractionDigits: 1 });
let currentGoal;
let preview;

export function renderGoals(totals, goal) {
  currentGoal = goal;
  const rings = document.querySelector(".rings");
  rings.hidden = !goal;
  for (const key of metrics) {
    const cell = document.querySelector('#daily [data-value="' + key + '"]');
    const ring = document.querySelector('[data-ring="' + key + '"]');
    const value = goalNumber.format(totals[key]);
    const unit = key === "kcal" ? " ккал" : " г";
    cell.textContent = value;
    const target = document.createElement("span");
    target.textContent = (goal ? " / " + goalNumber.format(goal[key]) : "") + unit;
    cell.append(target);
    const progress = goal ? Math.min(totals[key] / goal[key], 1) : 0;
    ring.style.strokeDashoffset = 100 * (1 - progress);
    ring.style.opacity = progress > 0 ? 1 : 0;
  }
  const percent = document.querySelector("#percent");
  const balance = document.querySelector("#balance");
  goalsButton.textContent = goal ? "Изменить цель" : "Задать цель";
  if (!goal) {
    percent.textContent = "";
    balance.textContent = "Цель не задана";
    return;
  }
  const { percent: progress, left } = goalProgress(totals.kcal, goal.kcal);
  percent.textContent = progress > 999 ? "999%+" : progress + "%";
  percent.toggleAttribute("data-wide", progress >= 100);
  rings.setAttribute("aria-label", percent.textContent + " от цели по калориям");
  const title = document.createElement("strong");
  title.textContent = left === 0 ? "Цель достигнута" :
    (left > 0 ? "Осталось " : "Сверх цели ") + goalNumber.format(Math.abs(left)) + " ккал";
  balance.replaceChildren(title, goalLabels[goal.objective] || "Своя цель");
}

function updateManualHint() {
  const values = metrics.map(key => goalForm.elements[key].valueAsNumber);
  const [kcal, protein, fat, carbs] = values;
  const energy = Math.round(4 * (protein + carbs) + 9 * fat);
  const hint = document.querySelector("#macro-energy");
  if (values.every(value => value > 0)) {
    const diff = Math.abs(kcal - energy);
    hint.textContent = "По БЖУ ≈ " + number.format(energy) + " ккал." +
      (diff > kcal * 0.05 ? " Проверьте разницу с целью по калориям." : "");
  } else {
    hint.textContent = "Укажите калории и БЖУ или выберите «Рассчитать».";
  }
}

function fillTargets(goal) {
  for (const key of metrics) goalForm.elements[key].value = goal?.[key] ?? "";
  updateManualHint();
}

function resetPreview() {
  preview = null;
  previewBox.hidden = true;
  submitGoal.textContent = autoFields.hidden ? "Сохранить цель" : "Показать расчёт";
  setStatus(goalError, "");
}

function goalMode(auto) {
  if (!auto && preview) fillTargets(preview);
  manualFields.hidden = manualFields.disabled = auto;
  autoFields.hidden = autoFields.disabled = !auto;
  document.querySelector("#manual-mode").setAttribute("aria-pressed", !auto);
  document.querySelector("#auto-mode").setAttribute("aria-pressed", auto);
  resetPreview();
}

goalsButton.onclick = () => {
  goalForm.reset();
  toggleConfirmation(false);
  fillTargets(currentGoal);
  goalForm.elements.objective.value = currentGoal?.objective || "maintain";
  disableGoal.hidden = !currentGoal;
  goalMode(false);
  goalsDialog.showModal();
  goalsDialog.scrollTop = 0;
};
document.querySelector("#manual-mode").onclick = () => goalMode(false);
document.querySelector("#auto-mode").onclick = () => goalMode(true);
document.querySelector("#adjust-goal").onclick = () => {
  goalMode(false);
  goalsDialog.scrollTop = 0;
};
document.querySelector("#close-goals").onclick = () => goalsDialog.close();
goalsDialog.addEventListener("cancel", (event) => {
  if (api.busy) event.preventDefault();
});
goalsDialog.addEventListener("close", () => {
  goalForm.reset();
  resetPreview();
});
goalForm.addEventListener("input", () => {
  resetPreview();
  if (!manualFields.hidden) updateManualHint();
});

function readGoal() {
  const data = Object.fromEntries(new FormData(goalForm));
  data.mode = autoFields.hidden ? "manual" : "auto";
  for (const input of goalForm.querySelectorAll("input:enabled")) {
    data[input.name] = input.valueAsNumber;
  }
  return data;
}

function toggleConfirmation(show) {
  goalModes.hidden = goalForm.hidden = show;
  confirmDisable.hidden = !show;
  setStatus(goalError, "");
}

disableGoal.onclick = () => {
  toggleConfirmation(true);
  document.querySelector("#keep-goal").focus();
};
document.querySelector("#keep-goal").onclick = () => {
  toggleConfirmation(false);
  disableGoal.focus();
};

export function setupGoals(renderDay) {
  async function submitTargets(remove = false) {
    if (api.busy) return;
    const data = remove ? null : readGoal();
    const calculate = data?.mode === "auto" && !preview;
    setStatus(goalError, "");
    try {
      const result = await api.submit(calculate ? "/api/goals/preview" : "/api/goals",
        remove ? { method: "DELETE" } : { method: calculate ? "POST" : "PUT", json: data });
      if (!result) return;
      if (calculate) {
        preview = result;
        document.querySelector("#preview-energy").textContent = number.format(result.kcal) + " ккал в день";
        document.querySelector("#preview-macros").textContent = formatMacros(result);
        previewBox.hidden = false;
        submitGoal.textContent = "Сохранить цель";
        goalsDialog.scrollTop = goalsDialog.scrollHeight;
      } else {
        goalsDialog.close();
        renderDay(result);
      }
    } catch (error) {
      setStatus(goalError, error.message, true);
      goalsDialog.scrollTop = goalsDialog.scrollHeight;
    }
  }

  goalForm.onsubmit = (event) => {
    event.preventDefault();
    submitTargets();
  };
  document.querySelector("#remove-goal").onclick = () => submitTargets(true);
}
