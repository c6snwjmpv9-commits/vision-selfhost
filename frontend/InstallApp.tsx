import React, { useEffect, useState } from "react";

interface InstallPrompt extends Event {
  prompt(): Promise<void>;
}

let pending: InstallPrompt | undefined;
window.addEventListener("beforeinstallprompt", event => {
  event.preventDefault();
  pending = event as InstallPrompt;
});

const standalone = window.matchMedia("(display-mode: standalone)");
const appleMobile = /iPad|iPhone|iPod/.test(navigator.userAgent) ||
  (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);

export function InstallApp() {
  const [installed, setInstalled] = useState(standalone.matches ||
    Boolean((navigator as Navigator & { standalone?: boolean }).standalone));
  const [help, setHelp] = useState(new URLSearchParams(location.search).has("install"));
  useEffect(() => {
    const finish = () => { pending = undefined; setInstalled(true); };
    const change = () => setInstalled(standalone.matches);
    window.addEventListener("appinstalled", finish);
    standalone.addEventListener("change", change);
    return () => {
      window.removeEventListener("appinstalled", finish);
      standalone.removeEventListener("change", change);
    };
  }, []);
  if (installed) return null;
  async function install() {
    if (!pending) { setHelp(!help); return; }
    const dialog = pending;
    pending = undefined;
    try { await dialog.prompt(); } catch { setHelp(true); }
  }
  return <section className="install-app">
    <button type="button" aria-expanded={help} onClick={install}>Vision installieren</button>
    {help && <p>{appleMobile
      ? "Öffne diesen Link in Safari. Tippe auf Teilen (je nach Ansicht unter „Mehr“) und dann auf „Zum Home-Bildschirm“. Aktiviere „Als Web-App öffnen“, falls angezeigt, und tippe auf „Hinzufügen“."
      : /Android/i.test(navigator.userAgent)
        ? "Öffne den Link in Chrome. Tippe im Menü ⋮ auf „Zum Startbildschirm hinzufügen“ und bestätige die Installation."
        : "Öffne diesen privaten Link auf deinem Handy in Safari oder Chrome. Am Computer findest du die Installationsoption bei unterstützten Browsern im Browsermenü."}</p>}
  </section>;
}
