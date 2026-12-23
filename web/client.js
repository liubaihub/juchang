"use strict";

// Keep the API same-origin on both the Windows launcher and the HTTPS site.
const plannerClient = (() => {
  const pageSize = 50;
  async function request(path, body, delta = false) {
    let response;
    try {
      const options = { cache: "no-store" };
      if (body !== undefined) {
        options.method = "POST";
        options.headers = { "Content-Type": "application/json" };
        if (delta) options.headers["X-Planner-Delta"] = "1";
        options.body = JSON.stringify(body);
      }
      response = await fetch("./api/" + path, options);
    } catch {
      throw Error("无法连接服务，请检查网络或启动状态。");
    }
    const data = await response.json().catch(() => null);
    if (!response.ok || data == null) {
      const detail = typeof data?.detail === "string" ? data.detail : "服务暂时不可用，请重试。";
      const id = response.headers.get("X-Request-ID");
      const error = Error(detail + (response.status >= 500 && id ? " 请求编号 " + id : ""));
      error.status = response.status;
      throw error;
    }
    return data;
  }

  async function sessions(offset = 0) {
    const data = await request("sessions?limit=" + (pageSize + 1) + "&offset=" + offset);
    return {rows: data.slice(0, pageSize), more: data.length > pageSize};
  }

  async function submit(previous, message) {
    const update = await request("sessions/" + previous.id + "/chat",
      {...message, version: previous.version}, true);
    if (!update.delta) return update;
    const {delta, ...state} = update;
    return {...state, history_before: previous.history_before,
      history: previous.history.concat(state.history)};
  }

  return {
    config: () => request("config"),
    create: () => request("sessions", {}),
    read: (id, before) => request("sessions/" + encodeURIComponent(id) + (before ? "?before=" + before : "")),
    sessions, submit
  };
})();
