import { api, lockDiary, setStatus } from "./ui.js";

const auth = document.querySelector("#auth");
const password = document.querySelector("#password");
const reveal = document.querySelector("#reveal");
const welcome = document.querySelector("#welcome");
const diary = document.querySelector("main");
const authStatus = document.querySelector("#auth-status");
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

export function setupAuth(refreshDay) {
  function openDiary(session) {
    if (!api.open(session)) return;
    document.querySelector("#name").textContent = "@" + session.username;
    auth.reset();
    welcome.hidden = true;
    diary.hidden = false;
    refreshDay();
  }

  auth.onsubmit = async (event) => {
    event.preventDefault();
    if (api.busy) return;
    setStatus(authStatus, "");
    const credentials = Object.fromEntries(new FormData(auth));
    try {
      const session = await api.submit(registering ? "/api/auth/register" : "/api/auth/login", {
        method: "POST", csrf: "login", json: credentials,
      });
      if (session) openDiary(session);
    } catch (error) {
      setStatus(authStatus, error.message, true);
    }
  };

  document.querySelector("#logout").onclick = async () => {
    try {
      const result = await api.submit("/api/auth/logout", { method: "POST" });
      if (result) lockDiary();
    } catch (error) {
      setStatus(document.querySelector("#daily-status"), error.message, true);
    }
  };

  async function checkSession() {
    try {
      const session = await api.read("/api/auth/session");
      if (!session) return;
      openDiary(session);
    } catch (error) {
      if (api.signedIn) {
        setStatus(document.querySelector("#daily-status"), error.message, true);
        return;
      }
      auth.hidden = false;
      setStatus(authStatus, error.status === 401 ? "" : error.message, true);
    }
  }

  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) checkSession();
  });
  window.addEventListener("pageshow", (event) => {
    if (event.persisted) checkSession();
  });
  checkSession();
}
