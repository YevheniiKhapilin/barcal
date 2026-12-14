(() => {
  const scheme = matchMedia("(prefers-color-scheme: dark)");
  const standalone = matchMedia("(display-mode: standalone)");
  const storageKey = "barcal-theme";
  let choice = "auto";
  try {
    const saved = localStorage.getItem(storageKey);
    if (saved === "dark" || saved === "light") choice = saved;
  } catch {
    // Storage may be disabled.
  }

  function applyTheme() {
    const dark = choice === "dark" || (choice === "auto" && scheme.matches);
    document.documentElement.dataset.theme = dark ? "dark" : "light";
    document.querySelector('meta[name="theme-color"]').content = dark ? "#171620" : "#faf9fc";
  }

  applyTheme();
  scheme.addEventListener("change", applyTheme);

  window.addEventListener("DOMContentLoaded", () => {
    const theme = document.querySelector("#theme");
    theme.value = choice;
    theme.onchange = () => {
      choice = theme.value;
      applyTheme();
      try {
        localStorage.setItem(storageKey, choice);
      } catch {
        // Keep the selection for this window.
      }
    };

    const install = document.querySelector("#install");
    const note = document.querySelector("#install-note");
    const instructions = document.querySelector("#instructions");
    function updateMode() {
      install.hidden = standalone.matches || navigator.standalone === true;
    }
    updateMode();
    standalone.addEventListener("change", updateMode);
    install.onclick = () => {
      if (location.protocol !== "https:") {
        note.textContent = ["localhost", "127.0.0.1", "[::1]"].includes(location.hostname)
          ? "Этот адрес работает только на текущем устройстве. Для установки на iPhone понадобится доступный с телефона адрес BarCal по HTTPS."
          : "Для защищённого входа и работы экрана без связи откройте BarCal по HTTPS. По HTTP используйте только тестовые данные.";
        note.hidden = false;
      }
      instructions.showModal();
    };

    if (window.isSecureContext && "serviceWorker" in navigator) {
      navigator.serviceWorker.register("/sw.js").catch(() => {
        console.warn("BarCal: offline screen unavailable");
      });
    }
  });
})();
