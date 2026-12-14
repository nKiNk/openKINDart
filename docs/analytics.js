(() => {
  const container = document.currentScript.dataset.gtm;
  const id = document.currentScript.dataset.ga4;
  if (!/^G-[A-Z0-9]+$/.test(id) || location.origin !== "https://nkink.github.io") return;
  const box = document.querySelector("#analytics-choice");
  const key = "openKINDart.analytics";
  const blocked = navigator.globalPrivacyControl || navigator.doNotTrack === "1";
  let choice;
  try { choice = localStorage.getItem(key); } catch {}
  if (blocked) return;
  const toggle = document.querySelector("#analytics-settings");
  toggle.hidden = false;
  toggle.onclick = () => {
    box.hidden = false;
    box.querySelector("button").focus();
  };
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
    document.head.append(script);
  }
  box.hidden = choice === "yes" || choice === "no";
  if (choice === "yes") start();
  box.onclick = e => {
    const value = e.target.dataset.choice;
    if (!value) return;
    try { localStorage.setItem(key, value); } catch {}
    box.hidden = true;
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
