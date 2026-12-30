/* 기록 서버(crypto_live/server.py)로 열렸는지 확인하고, 홈 화면 앱 보조 파일을 등록한다. */
"use strict";

const NET = {
  /** 서버로 열렸으면 true. 파일만 따로 올린 곳에서는 기록이 없으므로 안내만 보인다. */
  async hasServer() {
    try {
      const r = await fetch("/api/server", { cache: "no-store" });
      return r.status === 401 || (r.ok && (r.headers.get("content-type") || "").includes("json"));
    } catch { return false; }
  },
};

/* 인터넷 주소(https)로 열렸을 때만 등록. 이 PC(localhost)·와이파이(http)에서는 안 함. */
if ("serviceWorker" in navigator && window.isSecureContext && !["localhost", "127.0.0.1"].includes(location.hostname)) {
  window.addEventListener("load", () => { navigator.serviceWorker.register("sw.js").catch(() => {}); });
}
