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

function renderGoals(totals, goal) {
  currentGoal = goal;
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
  const progress = Math.floor(totals.kcal / goal.kcal * 100);
  percent.textContent = progress > 999 ? "999%+" : progress + "%";
  const left = goal.kcal - Math.round(totals.kcal * 10) / 10;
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
  if (busy) event.preventDefault();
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

async function submitTargets(remove = false) {
  if (busy) return;
  const data = remove ? null : readGoal();
  const calculate = data?.mode === "auto" && !preview;
  const options = remove ? { method: "DELETE" } : {
    method: calculate ? "POST" : "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  };
  requestId++;
  setBusy(true);
  for (const select of goalForm.querySelectorAll("select")) select.disabled = true;
  setStatus(goalError, "");
  try {
    const result = await api(calculate ? "/api/goals/preview" : "/api/goals", options);
    if (calculate) {
      preview = result;
      document.querySelector("#preview-energy").textContent = number.format(result.kcal) + " ккал в день";
      document.querySelector("#preview-macros").textContent =
        "Б " + number.format(result.protein) + " г · Ж " + number.format(result.fat) +
        " г · У " + number.format(result.carbs) + " г";
      previewBox.hidden = false;
      submitGoal.textContent = "Сохранить цель";
      goalsDialog.scrollTop = goalsDialog.scrollHeight;
    } else {
      goalsDialog.close();
      renderDay(result);
      setStatus(logStatus, "");
    }
  } catch (error) {
    setStatus(goalError, error.message, true);
    goalsDialog.scrollTop = goalsDialog.scrollHeight;
  } finally {
    setBusy(false);
    for (const select of goalForm.querySelectorAll("select")) select.disabled = false;
  }
}

goalForm.onsubmit = (event) => {
  event.preventDefault();
  submitTargets();
};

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
document.querySelector("#remove-goal").onclick = () => submitTargets(true);
