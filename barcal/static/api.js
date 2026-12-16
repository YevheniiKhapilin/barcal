export async function request(url, { method = "GET", json, body, csrf } = {}, send = fetch) {
  const headers = {};
  if (csrf) headers["X-BarCal"] = csrf;
  if (json !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(json);
  }
  let response, data;
  try {
    response = await send(url, {
      method, headers, body, cache: "no-store", signal: AbortSignal.timeout(30000),
    });
    data = await response.json();
  } catch (error) {
    if (response && !response.ok) {
      data = null;
    } else {
      const problem = error.name === "TimeoutError" ? "Сервер не ответил вовремя." : "Связь с BarCal потеряна.";
      throw new Error(problem + " Проверьте подключение.");
    }
  }
  if (!response.ok || !data) {
    const message = response.status >= 500 ? "Сервер временно недоступен." : "Проверьте данные и повторите.";
    const error = new Error(typeof data?.detail === "string" ? data.detail : message);
    error.status = response.status;
    throw error;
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
