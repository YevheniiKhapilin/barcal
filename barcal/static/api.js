export async function request(url, { method = "GET", json, body, csrf } = {}, send = fetch) {
  const headers = {};
  if (csrf) headers["X-BarCal"] = csrf;
  if (json !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(json);
  }
  const signal = AbortSignal.timeout(30000);
  let response, data;
  try {
    response = await send(url, { method, headers, body, cache: "no-store", signal });
    data = await response.json();
  } catch (error) {
    if (signal.aborted || error.name === "TimeoutError") {
      throw new Error("Сервер не ответил вовремя. Попробуйте позже.");
    }
    if (error instanceof TypeError) {
      throw new Error("Нет связи с BarCal. Проверьте подключение.");
    }
    if (!response || !(error instanceof SyntaxError)) throw error;
  }

  if (!response.ok) {
    const fallback = response.status >= 500 ? "Сервер временно недоступен." : "Проверьте введённые данные.";
    const error = new Error(typeof data?.detail === "string" ? data.detail : fallback);
    error.status = response.status;
    throw error;
  }
  if (!data || typeof data !== "object") {
    throw new Error("Неожиданный формат ответа BarCal. Обновите страницу.");
  }
  return data;
}

export function createClient({ setBusy, lock, send }) {
  let csrf;
  let busy = false;
  let generation = 0;

  async function run(url, options, current) {
    try {
      const result = await request(url, { csrf, ...options }, send);
      if (current === generation) return result;
    } catch (error) {
      if (current !== generation) return;
      if (csrf && [401, 403].includes(error.status)) {
        generation++;
        lock();
        return;
      }
      throw error;
    }
  }

  return {
    get busy() { return busy; },
    get signedIn() { return Boolean(csrf); },

    open(session) {
      generation++;
      if (csrf && session.csrf !== csrf) {
        lock();
        return false;
      }
      csrf = session.csrf;
      return true;
    },

    async read(url) {
      if (busy) return;
      return run(url, {}, ++generation);
    },

    async submit(url, options) {
      if (busy) return;
      // Scanning and previews leave the current day unchanged.
      if (url !== "/api/scan" && url !== "/api/goals/preview") generation++;
      busy = true;
      setBusy(true);
      try {
        return await run(url, options, generation);
      } finally {
        busy = false;
        setBusy(false);
      }
    },
  };
}
