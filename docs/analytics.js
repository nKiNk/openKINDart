(() => {
  const container = document.currentScript.dataset.gtm;
  const id = document.currentScript.dataset.ga4;
  if (!/^G-[A-Z0-9]+$/.test(id) || location.origin !== "https://nkink.github.io") return;
  const options = document.querySelector("#visit-options");
  const controls = document.querySelector("#visit-controls");
  const message = document.querySelector("#visit-message");
  const state = document.querySelector("#visit-state");
  const en = document.documentElement.lang === "en";
  const key = "openKINDart.analytics";
  if (navigator.globalPrivacyControl || navigator.doNotTrack === "1") {
    state.textContent = en ? "Blocked by browser" : "브라우저 추적 방지 중";
    message.textContent = en
      ? "Your browser requests no tracking. Analytics is off."
      : "브라우저의 추적 방지 요청에 따라 방문 통계를 수집하지 않습니다.";
    return;
  }
  let choice;
  try { choice = localStorage.getItem(key); } catch {}
  function showChoice(value) {
    state.textContent = value === "yes" ? (en ? "Allowed" : "허용됨")
      : value === "no" ? (en ? "Declined" : "거절됨") : "";
    options.open = !state.textContent;
  }
  controls.hidden = false;
  message.textContent = "";
  showChoice(choice);
  let loaded = false;
  function start() {
    if (loaded) return;
    loaded = true;
    window.dataLayer = window.dataLayer || [];
    function gtag() { window.dataLayer.push(arguments); }
    gtag("consent", "default", {
      analytics_storage: "granted", ad_storage: "denied",
      ad_user_data: "denied", ad_personalization: "denied"
    });
    const page = new URL(location.href);
    const tags = new URLSearchParams();
    for (const name of ["utm_source", "utm_medium", "utm_campaign", "utm_content"]) {
      const value = page.searchParams.get(name);
      if (value && /^[a-z0-9_-]{1,64}$/i.test(value)) tags.set(name, value);
    }
    page.search = tags.toString();
    page.hash = "";
    const referrer = document.referrer ? new URL(document.referrer).origin : "";
    const settings = {
      page_location: page.href, page_referrer: referrer,
      allow_google_signals: false, allow_ad_personalization_signals: false,
      cookie_path: "/openKINDart/", cookie_domain: "none"
    };
    if (container) gtag("set", settings);
    gtag("js", new Date());
    if (!container) gtag("config", id, settings);
    function track(e) {
      if (e.defaultPrevented || (e.type === "auxclick" && e.button !== 1)) return;
      const link = e.target.closest("a[href]");
      if (!link) return;
      if (link.dataset.asset) {
        gtag("event", "download_click", {
          file_name: link.dataset.asset, download_platform: link.dataset.platform
        });
      } else if (/^https:\/\/github\.com\/nKiNk\/openKINDart\/releases(?:\/latest)?\/?$/.test(link.href)) {
        gtag("event", "release_view_click");
      }
    }
    document.addEventListener("click", track);
    document.addEventListener("auxclick", track);
    const script = document.createElement("script");
    script.async = true;
    script.src = container
      ? "https://www.googletagmanager.com/gtm.js?id=" + container
      : "https://www.googletagmanager.com/gtag/js?id=" + id;
    script.onerror = () => {
      state.textContent = en ? "Tag unavailable" : "태그 로드 실패";
      message.textContent = en ? "Google Analytics could not load. Check your browser or network."
        : "Google 태그를 불러올 수 없습니다. 브라우저의 차단 설정이나 네트워크를 확인하세요.";
    };
    document.head.append(script);
  }
  if (choice === "yes") start();
  controls.onclick = e => {
    const value = e.target.dataset.choice;
    if (!value) return;
    try { localStorage.setItem(key, value); } catch {}
    showChoice(value);
    document.querySelector("#analytics-settings").focus({preventScroll: true});
    if (value === "yes") start();
    else if (loaded) {
      window["ga-disable-" + id] = true;
      for (const name of ["_ga", "_ga_" + id.slice(2)]) {
        document.cookie = name + "=; Max-Age=0; Path=/openKINDart/; Secure";
      }
      location.reload();
    }
  };
})();
