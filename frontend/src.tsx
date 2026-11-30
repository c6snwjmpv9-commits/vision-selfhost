import React, { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import "./style.css";
import { InstallApp } from "./InstallApp";
import { MobileReminders } from "./MobileReminders";
import { WhatsAppDevice } from "./WhatsAppDevice";
import { Mailbox } from "./Mailbox";
import { Dictation } from "./Dictation";
import { ChatImport } from "./ChatImport";
import { Calendar, WeekStrip } from "./Calendar";
const contextNames: Record<string, string> = {
  private: "Privat",
  business: "Geschäftlich",
  university: "Universität",
  work: "Arbeit",
};
function Folds() {
  return (
    <div className="folds" aria-hidden="true">
      {Array.from({ length: 18 }, (_, i) => (
        <i key={i} />
      ))}
    </div>
  );
}
function Brand() {
  return (
    <div className="brand">
      Vision
    </div>
  );
}

const academicNames: Record<string, string> = {
  homework: "Hausaufgabe",
  report: "Protokollabgabe",
  exam_registration: "Prüfungsanmeldung",
};
type Item = {
  actionable?: boolean;
  thread_id?: string; sender?: string; direction?: string; kind?: string;
  feedback?: {id:string; kind:string; title:string};
  solution?: { step: string; prompt: string; reply?: string };
  academic_kind?: string;
  email?: string;
  slack_report_url?: string;
  whatsapp_supported?: boolean;
  whatsapp_enabled?: boolean;
  whatsapp_last_sync?: number;
  oauth_available?: boolean;
  connector_import_at?: number;
  connector_import_count?: number;
  place?: { name?: string; address?: string; basis: string };
  origin?: {
    sender?: string;
    thread?: string;
    type: string;
    at: number;
    quote: string;
  };
  appointment?: { title?: string; start?: string; end?: string; estimated_end: boolean };
  read_enabled?: boolean;
  auto_calendar?: boolean;
  end?: string;
  coverage_uncertain?: boolean;
  id: string;
  account_id?: string;
  title?: string;
  status?: string;
  due?: string;
  start?: string;
  at?: number;
  source_url?: string;
  source_id?: string;
  context?: string;
  provider?: string;
  mode?: string;
  last_sync?: number;
  sync_error?: string;
  body?: string;
  evidence?: string;
  facts?: string[];
  hypotheses?: string[];
  options?: { step: string; effort: string }[];
  course?: string;
  recipient?: string;
  priority?: string;
};
const tabs = [
  "Heute",
  "Kalender",
  "Aufgaben",
  "Probleme klären",
  "Offene Entscheidungen",
  "Entwürfe",
  "Konten",
  "WhatsApp",
  "Benachrichtigungen",
];
const resources = [
  "overview",
  "agenda",
  "tasks",
  "cases",
  "approvals",
  "drafts",
  "accounts",
  "whatsapp-inbox",
  "notifications",
];
const states: Record<string, string> = {
  delivered: "Eingegangen",
  confirmed_done: "Abgabe bestätigt",
  simulated: "Simuliert",
  pending: "Zur Prüfung",
  deferred: "Zurückgestellt",
  unknown: "Erledigung offen",
  local: "Lokaler Entwurf",
  manual_done: "Erledigt",
  open: "Offen",
  confirmed_local: "Lokal bestätigt",
  rejected: "Abgelehnt",
  review: "Prüfen",
};
function dateLabel(value?: string) {
  if (!value) return "";
  if (value.length === 10)
    return new Intl.DateTimeFormat("de-DE", {
      dateStyle: "medium",
      timeZone: "UTC",
    }).format(new Date(value));
  const d = new Date(value);
  return Number.isNaN(+d)
    ? value
    : new Intl.DateTimeFormat("de-DE", {
        dateStyle: "medium",
        timeStyle: "short",
        timeZone: "Europe/Berlin",
      }).format(d);
}
function appointmentWhen(item: Item) {
  const proposal = item.appointment;
  if (!proposal) return "";
  if (!proposal.start) return "Datum und Uhrzeit offen";
  if (proposal.start.length === 10) return dateLabel(proposal.start) + " · Uhrzeit offen";
  return dateLabel(proposal.start) + (proposal.end && !proposal.estimated_end ? " bis " + dateLabel(proposal.end) : "");
}

function localInputDate(value?: string) {
  if (!value || value.length === 10) return "";
  const date = new Date(value);
  return Number.isNaN(+date) ? "" :
    new Date(+date - date.getTimezoneOffset() * 60_000).toISOString().slice(0, 16);
}

function WhatsAppInbox({rows, ready}: {rows: Item[]; ready: boolean}) {
  const [query, setQuery] = useState("");
  const [all, setAll] = useState(false);
  const term = query.trim().toLocaleLowerCase("de");
  const conversations = new Map<string, Item[]>();
  for (const row of rows) {
    if (!row.thread_id || (!all && row.actionable === false) || (term && ![row.title, row.sender, row.body].some(
      value => value?.toLocaleLowerCase("de").includes(term)))) continue;
    const key = JSON.stringify([row.account_id, row.thread_id]);
    const messages = conversations.get(key);
    if (messages) messages.push(row);
    else conversations.set(key, [row]);
  }
  function author(row: Item) {
    return row.direction === "outgoing" ? "Du" : row.sender || "Unbekannter Absender";
  }
  return <section className="wa-inbox" aria-label="Erfasste Gespräche">
    <h2>Deine Chats</h2>
    <div className="switch" role="group" aria-label="Nachrichtenauswahl">
      <button aria-pressed={!all} onClick={()=>setAll(false)}>Mit Handlungsbedarf</button>
      <button aria-pressed={all} onClick={()=>setAll(true)}>Alle erfassten</button>
    </div>
    <label>Chats durchsuchen<input type="search" value={query} placeholder="Chat, Person oder Nachricht" onChange={e=>setQuery(e.target.value)}/></label>
    {Array.from(conversations, ([key, messages]) => {
      const first = messages[0];
      return <details key={key} className="wa-thread">
        <summary><strong>{first.title}</strong><time>{dateLabel(new Date(first.at! * 1000).toISOString())}</time>
          <span className="wa-preview">{author(first)} · {first.body}</span></summary>
        <ol>{messages.map(message=><li key={message.id}>
          <strong>{author(message)}</strong> · {message.kind === "voice" ? "Sprachnachricht · Transkript" : "Textnachricht"}
          <time>{dateLabel(new Date(message.at! * 1000).toISOString())}</time>
          <p>{message.body}</p></li>)}</ol>
      </details>;
    })}
    {ready && !conversations.size && <p role="status">{term ? "Keine passende Nachricht gefunden." : all ? "Noch keine erfassten Nachrichten." : "Unter den letzten 100 erfassten Nachrichten gibt es aktuell keinen erkannten Handlungsbedarf."}</p>}
  </section>;
}

function App() {
  const [token, setToken] = useState(""),
    [entry, setEntry] = useState(""),
    [tab, setTab] = useState(0),
    [version, refresh] = useState(0);
  const [items, setItems] = useState<Item[]>([]),
    [groups, setGroups] = useState<Record<string, Item[]>>({}),
    [error, setError] = useState(""),
    [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState("");
  const [lastLoaded, setLastLoaded] = useState<Date>();
  const [sourceIssues, setSourceIssues] = useState(0);
  const [focused, setFocused] = useState("");
  const [writingPreference, setWritingPreference] = useState(false);
  const reload = useRef<() => void>(() => {});
  const [moreOpen, setMoreOpen] = useState(false);
  useEffect(() => { setMoreOpen(false); window.scrollTo(0, 0); }, [tab]);
  const [taskWindow, setTaskWindow] = useState("soon");
  const [decisionArea, setDecisionArea] = useState("");
  const [deferred, setDeferred] = useState(false);
  const [filter, setFilter] = useState(""),
    [status, setStatus] = useState(""),
    [due, setDue] = useState(""),
    [course, setCourse] = useState(""),
    [contexts, setContexts] = useState<Record<string, string>>({});
  const [isisConnected, setIsisConnected] = useState(false);
  const [openIsis, setOpenIsis] = useState(false);
  const [chatAccounts, setChatAccounts] = useState<string[]>([]);
  const [loginMode, setLoginMode] = useState("password");
  const [recovery,setRecovery]=useState(() => new URLSearchParams(location.hash.slice(1)).get("reset") || "");
  const [remember, setRemember] = useState(true);
  const [repeat,setRepeat]=useState("");
  const [loginError, setLoginError] = useState("");
  const [signingIn, setSigningIn] = useState(false);
  useEffect(() => {
    fetch("/auth/mode", { cache: "no-store" })
      .then((r) => r.json())
      .then((v) => { setLoginMode(v.mode); if (v.remembered && !recovery) setToken("vision-cookie"); })
      .catch(() => {});
  }, []);
  async function signIn() {
    setSigningIn(true);
    setLoginError("");
    try {
      if (recovery) {
        if(entry!==repeat) throw Error("Die beiden Passwörter stimmen nicht überein.");
        const result=await fetch("/auth/new-password",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({password:entry,code:recovery}),cache:"no-store"});
        if(!result.ok) throw Error(result.status===403?"Einmallink abgelaufen oder bereits verwendet.":"Passwort konnte nicht gesetzt werden.");
        history.replaceState(null,"",location.pathname);
        setRecovery("");setRepeat("");
      }
      if (loginMode === "password") {
        const r = await fetch("/auth/login", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ password: entry, remember }),
          cache: "no-store",
        });
        if (!r.ok)
          throw Error(
            r.status === 429
              ? "Zu viele Versuche. Bitte in fünf Minuten erneut anmelden."
              : r.status === 401
                ? "Passwort nicht erkannt."
                : "Anmeldung zurzeit nicht verfügbar.",
          );
        setToken((await r.json()).session);
      } else {
        setToken(entry);
      }
      setEntry("");
    } catch (e) {
      setLoginError(
        e instanceof Error ? e.message : "Anmeldung fehlgeschlagen.",
      );
    } finally {
      setSigningIn(false);
    }
  }
  const [calendarDay, setCalendarDay] = useState<string>();
  const [demo, setDemo] = useState(false);
  const [academicFilter, setAcademicFilter] = useState("");
  const [notice, setNotice] = useState("");
  const [editing, setEditing] = useState<Item | null>(null);
  const [savingDecision, setSavingDecision] = useState(false);
  const [editingDraft, setEditingDraft] = useState<Item | null>(null);
  const [savingDraft, setSavingDraft] = useState(false);
  const [approval, setApproval] = useState<{
    id: string;
    token: string;
    action: { title: string; start?: string; end?: string; kind?: string; status?: string; recurrence?: string };
    destination: string;
    account_id: string;
  } | null>(null);
  async function openDecision(item: Item) {
    setError("");
    if (item.appointment) {
      setEditing(item);
      return;
    }
    try {
      setApproval({
        id: item.id,
        ...(await api("approvals/" + item.id + "/challenge", "POST")),
      });
    } catch (e) {
      setError(String(e));
    }
  }
  async function sessionFetch(url: string, options: RequestInit) {
    const response = await fetch(url, options);
    if (response.status !== 401 && response.status !== 403) return response;
    const check = url === "/v1/accounts" ? response : await fetch("/v1/accounts", {
      headers: { Authorization: "Bearer " + token }, cache: "no-store",
    });
    if (check.status === 401 || check.status === 403) {
      setToken(current => current === token ? "" : current);
      setLoginError("Deine Sitzung ist abgelaufen. Bitte melde dich erneut an.");
    }
    return response;
  }
  async function api(path: string, method = "GET", body?: unknown) {
    const res = await sessionFetch("/v1/" + path, {
      method,
      cache: "no-store",
      headers: {
        Authorization: "Bearer " + token,
        "Content-Type": "application/json",
      },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    if (!res.ok) {
      const detail = (await res.json().catch(() => ({}))).detail;
      throw Error(
        res.status === 403 || res.status === 401
          ? "Zugang abgelehnt. Bitte die Anmeldung prüfen."
          : typeof detail === "string" ? detail : "Anfrage fehlgeschlagen (" + res.status + ").",
      );
    }
    return res.json();
  }
  useEffect(() => {
    if (!token) return;
    let active = true;
    setError("");
    setLoading(true);
    setItems([]);
    setGroups({});
    setLastLoaded(undefined);
    setLoadError("");
    setApproval(null);
    setEditing(null);
    let pending = false;
    async function load(background = false) {
      if (pending || (background && document.hidden)) return;
      pending = true;
      try {
        const path = tab === 4 && deferred ? "approvals/deferred" : tab === 2 ? "tasks?window=" + taskWindow : resources[tab];
        const [data, separateAccounts] = await Promise.all([
          api(path), tab === 0 || path === "accounts" ? Promise.resolve(null) : api("accounts"),
        ]);
        const accounts: Item[] = tab === 0 ? data.accounts || [] : separateAccounts || data;
        if (!active) return;
        setLoadError("");
        setLastLoaded(new Date());
        setSourceIssues(accounts.filter(a => a.read_enabled && a.sync_error).length);
        setDemo(accounts.length > 0 && accounts.every((a: Item) => a.provider === "fake"));
        setIsisConnected(accounts.some((a: Item) => a.provider === "isis" && a.read_enabled));
        setChatAccounts(accounts.filter((a: Item) => ["local", "fake"].includes(a.provider || "")).map((a: Item) => a.id));
        setContexts(Object.fromEntries(accounts.map((a: Item) => [a.id, a.context || "other"])));
        if (tab === 0) setGroups(data);
        else setItems(data);
      } catch (e) {
        if (active) setLoadError("Die Ansicht konnte nicht aktualisiert werden.");
      } finally {
        pending = false;
        if (active) setLoading(false);
      }
    }
    void load();
    const update = () => { void load(true); };
    reload.current = update;
    window.addEventListener("online", update);
    const timer = window.setInterval(update, 60_000);
    document.addEventListener("visibilitychange", update);
    return () => {
      active = false;
      reload.current = () => {};
      window.removeEventListener("online", update);
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", update);
    };
  }, [token, tab, version, deferred, taskWindow]);
  async function act(path: string, body?: unknown) {
    try {
      await api(path, "POST", body);
      setApproval(null);
      refresh((v) => v + 1);
    } catch (e) {
      setError(String(e));
    }
  }
  async function preference(identity: string, restore = false) {
    if (writingPreference) return;
    setWritingPreference(true);
    try {
      await api("briefing/muted/" + identity, restore ? "DELETE" : "PUT");
      setNotice(restore ? "Wieder im Morgenüberblick." : "Vorliebe für deinen Morgenüberblick gespeichert.");
      setError("");
      refresh(v => v + 1);
    } catch (e) { setError(String(e)); }
    finally { setWritingPreference(false); }
  }
  function showItem(item: Item, target: number) {
    setFocused(item.id); setTaskWindow("soon");
    setFilter(""); setStatus(""); setAcademicFilter(""); setCourse(""); setDue("");
    setDeferred(false); setDecisionArea("");
    setTab(target);
  }
  const [evidence, setEvidence] = useState<{
    id: string;
    text: string;
    history?: { sender?: string; text: string; at: number }[];
  } | null>(null);
  useEffect(() => { setEvidence(null); setNotice(""); }, [tab, token]);
  function card(i: Item) {
    const src =
      i.source_url && /^https:\/\//i.test(i.source_url)
        ? i.source_url
        : undefined;
    return (
      <article key={i.id}>
        <div className="meta">
          {contextNames[
            contexts[i.account_id || i.id] || i.context || "private"
          ] || i.context}
          {i.academic_kind && " · " + academicNames[i.academic_kind]}
        </div>
        <h3>
          {i.appointment?.title || i.title ||
            i.email ||
            (i.provider === "moses" ? "MOSES · Persönlicher Stundenplan" : "") ||
            (i.provider === "slack-reports" ? "Slack-SecurityBot" : "") ||
            (["fake", "local"].includes(i.provider || "")
              ? i.id
              : i.provider) ||
            "Eintrag"}
        </h3>
        {i.origin && (
          <div className="origin">
            <p>
              <b>{i.origin.sender || "Absender unbekannt"}</b> ·{" "}
              {i.origin.thread || "Gespräch nicht angegeben"}
            </p>
            <p>
              {(
                {
                  voice: "Sprachnachricht",
                  chat: "Chatnachricht",
                  mail: "E-Mail",
                  "fixture-mail": "Demo-Mail",
                  isis: "ISIS",
                  moses: "MOSES",
                  manual: "Manuelle Eingabe",
                } as Record<string, string>
              )[i.origin.type] || i.origin.type}{" "}
              · {dateLabel(new Date(i.origin.at * 1000).toISOString())}
            </p>
            {i.origin.quote !== (i.appointment?.title || i.title) && (
              <blockquote>{i.origin.quote}</blockquote>
            )}
          </div>
        )}
        {i.place && (
          <p className="place">
            <b>{i.place.address ? "Adresse" : "Ort"}</b> ·{" "}
            {[i.place.name, i.place.address].filter(Boolean).join(", ")}{" "}
            {i.place.basis !== "Quelle" && <small>{i.place.basis}</small>}{" "}
            <a
              target="_blank"
              rel="noopener noreferrer"
              href={
                "https://www.openstreetmap.org/search?query=" +
                encodeURIComponent(
                  [i.place.name, i.place.address].filter(Boolean).join(", "),
                )
              }
            >
              {i.place.address ? "Karte öffnen" : "Adresse auf Karte suchen"}
            </a>
          </p>
        )}
        {i.appointment && <p><strong>{appointmentWhen(i)}</strong></p>}
        {!i.appointment && (i.start || i.due) && (
          <p>
            {i.due ? "Fällig am " : ""}
            {dateLabel(i.due || i.start)}
          </p>
        )}
        {i.academic_kind && "due" in i && !i.due && <p>Frist noch offen</p>}
        {i.coverage_uncertain && <p>Im letzten Export nicht enthalten.</p>}
        {tab === 8 && i.at && <p>{dateLabel(new Date(i.at * 1000).toISOString())}</p>}
        {i.status && <small>{states[i.status] || i.status}</small>}
        {i.provider && (
          <p>
            {i.provider === "local"
              ? "Lokale Eingaben"
              : i.email && !i.read_enabled
                ? "Automatischer Abruf ausstehend"
                : i.read_enabled ? "Automatischer Abruf aktiv" : "Abruf ausstehend"}{" "}
            ·{" "}
            {i.last_sync
              ? "Letzter Abruf " +
                dateLabel(new Date(i.last_sync * 1000).toISOString())
              : i.connector_import_at
                ? i.connector_import_count + " Nachrichten übernommen am " +
                  dateLabel(new Date(i.connector_import_at * 1000).toISOString())
                : i.provider === "local" ? "Manuelle Übernahme" : "Noch kein erfolgreicher Abruf"}{" "}
            {i.sync_error}
          </p>
        )}
        {tab === 6 && i.whatsapp_supported && <section><h4>WhatsApp auf diesem Mac</h4>
          <p>{i.whatsapp_enabled ? "Der Abgleich für Einzel- und Gruppenchats ist eingeschaltet." : "Verknüpfe dein eigenes Konto in WhatsApp für Mac. Wenn du den Abgleich einschaltest, verarbeitet Vision Texte und verfügbare Sprachnachrichten aus deinen Einzel- und Gruppenchats lokal."}</p>
          <button onClick={async()=>{try {await api("accounts/whatsapp-local","PUT",{enabled:!i.whatsapp_enabled}); refresh(v=>v+1);} catch(e){setError(String(e));}}}>{i.whatsapp_enabled?"WhatsApp-Abgleich ausschalten":"WhatsApp-Abgleich einschalten"}</button></section>}
        {i.whatsapp_last_sync && <p>WhatsApp · Einzel- und Gruppenchats · Letzter Abgleich {dateLabel(new Date(i.whatsapp_last_sync*1000).toISOString())}</p>}
        {tab === 6 && i.context === "university" && (
          <label>
            ICS importieren
            <input
              type="file"
              accept=".ics,text/calendar"
              onChange={async (e) => {
                const file = e.target.files?.[0];
                if (!file) return;
                try {
                  const res = await sessionFetch(
                    "/v1/import/ics?account_id=" + encodeURIComponent(i.id),
                    {
                      method: "POST",
                      headers: {
                        Authorization: "Bearer " + token,
                        "Content-Type": "text/calendar",
                      },
                      body: file,
                    },
                  );
                  if (!res.ok) throw Error("Import fehlgeschlagen");
                  const result = await res.json();
                  setNotice(
                    result.accepted +
                      " Kalendereinträge zur Verarbeitung angenommen.",
                  );
                } catch (e) {
                  setError(String(e));
                }
              }}
            />
          </label>
        )}
        {tab === 6 && i.auto_calendar && (
          <button onClick={() => act("accounts/" + i.id + "/pause-calendar")}>
            Automatische Einträge ausschalten
          </button>
        )}
        {tab === 6 && (i.read_enabled || i.email) && (
          <>
            <button
              disabled={!i.read_enabled}
              onClick={() => act("accounts/" + i.id + "/sync")}
            >
              Jetzt abrufen
            </button>
            {["gmail", "graph", "google-calendar"].includes(
              i.provider || "",
            ) && (
              <button
                disabled={!i.oauth_available}
                onClick={async () => {
                  try {
                    const data = await api(
                      "accounts/" + i.id + "/oauth",
                      "POST",
                    );
                    window.location.assign(data.url);
                  } catch (e) {
                    setError(String(e));
                  }
                }}
              >
                Konto autorisieren
              </button>
            )}
          </>
        )}
        {i.email && !i.oauth_available && (
          <details><summary>Anbieterzugang einrichten</summary>
            <p>Registriere bei {i.provider==="gmail"?"Google Cloud":"Microsoft Entra"} eine Webanwendung. Hinterlege dort diese Weiterleitungsadresse und trage die Zugangsdaten der Anwendung hier ein.</p>
            <code>{window.location.origin}/oauth/callback</code>
            <form onSubmit={async e=>{e.preventDefault();const form=e.currentTarget;const data:Record<string,string>={};new FormData(form).forEach((v,k)=>{data[k]=String(v);});
              try{await api("accounts/"+i.id+"/oauth-client","PUT",data);form.reset();refresh(v=>v+1);}catch(err){setError(String(err));}}}>
              <label>Client-ID<input name="client_id" required autoComplete="off"/></label>
              <label>Client-Geheimnis<input name="client_secret" type="password" required autoComplete="off"/></label>
              {i.provider==="graph" && <label>Microsoft-Mandant<input name="tenant" defaultValue="common" required/></label>}
              <button>Anbieterzugang speichern</button>
            </form></details>
        )}
        {tab===6 && i.read_enabled && ["gmail","graph","isis","moses","slack-reports"].includes(i.provider||"") &&
          <button onClick={()=>{if(window.confirm("Abruf beenden und gespeicherte Zugangsdaten dieses Kontos entfernen?"))void act("accounts/"+i.id+"/disconnect");}}>Verbindung trennen</button>}
        {i.body && (
          <>
            <p>{i.recipient || "Empfänger offen"}</p>
            <pre>{i.body}</pre>
            {tab === 5 && <div className="draft-actions">
              <button onClick={() => { setError(""); setEditingDraft(i); }}>Bearbeiten</button>
              <button onClick={async () => {
                try {
                  await navigator.clipboard.writeText(i.body!);
                  setNotice("Antwort kopiert.");
                } catch {
                  setNotice("Bitte den Antworttext markieren und kopieren.");
                }
              }}>Antwort kopieren</button>
              <button onClick={() => act("drafts/" + i.id + "/archive")}>Archivieren</button>
            </div>}
          </>
        )}
        {i.solution && (
          <section className="solution">
            <h4>Lösungsvorschlag</h4>
            <p>{i.solution.step}</p>
            {i.solution.reply && <>
              <blockquote>{i.solution.reply}</blockquote>
              <button onClick={async () => {
                try {
                  await api("tasks/" + i.id + "/reply-draft", "POST");
                  setTab(5);
                } catch (err) { setError(String(err)); }
              }}>Als Antwortentwurf speichern</button>
            </>}
            <details open={!!i.facts}>
              <summary>Auftrag zum Weitergeben</summary>
              <pre>{i.solution.prompt}</pre>
              <button onClick={async () => {
                try { await navigator.clipboard.writeText(i.solution!.prompt); setNotice("Auftrag kopiert."); }
                catch { setNotice("Bitte den Auftrag oben markieren und kopieren."); }
              }}>{i.facts ? "Codex-Auftrag kopieren" : "Auftrag kopieren"}</button>
            </details>
          </section>
        )}
        {i.source_id && (
          <button
            onClick={async () => {
              try {
                setEvidence(await api("sources/" + i.source_id));
              } catch (e) {
                setError(String(e));
              }
            }}
          >
            Quellbeleg lesen
          </button>
        )}
        {evidence && evidence.id === i.source_id && (
          <details open>
            <summary>Quelltext und Gesprächskontext</summary>
            {evidence.history?.map((h, n) => (
              <p key={n}>
                <b>{h.sender || "Absender unbekannt"}</b> ·{" "}
                {dateLabel(new Date(h.at * 1000).toISOString())}
                <br />
                {h.text}
              </p>
            ))}
            <pre>{evidence.text || "Rohtext gemäß Aufbewahrung entfernt."}</pre>
            <button onClick={() => setEvidence(null)}>Schließen</button>
          </details>
        )}
        {i.evidence && !i.origin && tab === 4 && (
          <blockquote>{i.evidence}</blockquote>
        )}
        {i.facts && (
          <>
            <p>{i.facts.join(" · ")}</p>
            <p>{i.hypotheses?.join(" · ")}</p>
            <ul>
              {i.options?.map((o) => (
                <li key={o.step}>
                  {o.step} ({o.effort})
                </li>
              ))}
            </ul>

          </>
        )}
        {src && (
          <a href={src} target="_blank" rel="noopener noreferrer">
            Originalquelle öffnen
          </a>
        )}
        {tab === 2 &&
          !["manual_done", "confirmed_done"].includes(i.status || "") && (
            <button onClick={() => act("tasks/" + i.id + "/complete")}>
              Als erledigt markieren
            </button>
          )}
        {tab === 4 && i.status === "pending" && (
          <div>
            <button className="primary" onClick={() => void openDecision(i)}>
              {i.appointment ? "Termin annehmen" : "Aktion prüfen"}
            </button>{" "}
            <button onClick={() => act("approvals/" + i.id + "/shelf", { deferred: true })}>Zurückstellen</button>
            <button onClick={() => act("approvals/" + i.id + "/reject")}>
              Ablehnen
            </button>
          </div>
        )}
        {tab === 4 && i.status === "deferred" &&
          <button onClick={() => act("approvals/" + i.id + "/shelf", { deferred: false })}>Wieder öffnen</button>}
      </article>
    );
  }
  if (!token)
    return (
      <main className="login">
        <div className="login-art" aria-hidden="true">
          <Folds />
        </div>
        <div className="login-body">
          <Brand />
          <div className="login-form">
            <h1>
              Willkommen
              <br />
              bei Vision.
            </h1>
            <form
              onSubmit={(e) => {
                e.preventDefault();
                void signIn();
              }}
            >
              <label>
                {recovery ? "Neues Passwort (16–128 Zeichen)" : loginMode === "password" ? "Passwort" : "Zugangsschlüssel"}
                <input
                  autoComplete={recovery?"new-password":"current-password"}
                  minLength={recovery?16:undefined} maxLength={recovery?128:512} autoCapitalize="none" spellCheck={false}
                  type="password"
                  required
                  value={entry}
                  onChange={(e) => setEntry(e.target.value)}
                />
              </label>
              {recovery && <label>Passwort wiederholen<input type="password" autoComplete="new-password" required value={repeat} onChange={e=>setRepeat(e.target.value)}/></label>}
              {loginMode === "password" && <label className="remember-login"><input type="checkbox" checked={remember} onChange={e => setRemember(e.target.checked)} /> Auf diesem Gerät 30 Tage angemeldet bleiben</label>}
              <button disabled={signingIn} className="primary">
                {recovery?"Passwort setzen und öffnen":"Öffnen"}
              </button>
              {loginError && <p role="alert">{loginError}</p>}
            </form>
            <InstallApp />
          </div>
        </div>
      </main>
    );
  function area(item: Item) {
    const value = contexts[item.account_id || ""] || item.context || "";
    return contextNames[value] ? value : "other";
  }
  const listed = items.filter(i => !focused || i.id === focused).filter((i) =>
    tab === 8 ? i.status === "delivered" : tab === 4
      ? i.status === (deferred ? "deferred" : "pending") && (focused || decisionArea === "all" || area(i) === decisionArea)
      : tab !== 2 ||
        ((!filter || contexts[i.account_id || ""] === filter) &&
          (!status || i.status === status) &&
          (!academicFilter || i.academic_kind === academicFilter) &&
          (!course || i.course?.toLowerCase().includes(course.toLowerCase())) &&
          (!due || (i.due || "9999").slice(0, 10) <= due)),
  );
  return (
    <div className={"layout" + (tab === 0 ? " morning" : "")}>
      <aside>
        <button className="brand home-brand" aria-label="Vision – Heute öffnen" onClick={()=>{
          setFocused(""); setMoreOpen(false); setTab(0); window.scrollTo(0,0);
        }}>Vision</button>
        <button className="more-sections" aria-controls="vision-navigation" aria-expanded={moreOpen} onClick={()=>setMoreOpen(!moreOpen)}>Weitere {moreOpen ? "−" : "+"}</button>
        <nav id="vision-navigation" className={moreOpen ? "expanded" : ""}>
          {[0, 1, 2, 4, 8, 3, 5, 7, 6].map((j) => (
            <button
              key={j}
              aria-label={tabs[j]}
              aria-current={j === tab ? "page" : undefined}
              onClick={() => {
                setFocused("");
                setCalendarDay(undefined);
                if (j === 4) { setDecisionArea(""); setDeferred(false); }
                if (j === 2) setTaskWindow("soon");
                setTab(j);
              }}
            >
              <span className="nav-symbol" aria-hidden="true">
                {["◷", "▦", "☑", "▤", "◇", "✎", "◎", "≡", "◉"][j]}
              </span>
              {j === 4 ? "Entscheidungen" : tabs[j]}
            </button>
          ))}
        </nav>
        <button
          className="lock"
          onClick={async () => {
            if (loginMode === "password") {
              try {
                const result = await fetch("/auth/logout", {
                  method: "POST",
                  headers: { Authorization: "Bearer " + token },
                });
                if (!result.ok) throw Error();
              } catch {
                setError("Abmelden fehlgeschlagen.");
                return;
              }
            }
            setToken("");
            setItems([]);
            setGroups({});
          }}
        >
          Sperren
        </button>
      </aside>
      <main>
        <header className={tab === 0 ? "day-cover" : ""}>

          <p>
            {new Intl.DateTimeFormat("de-DE", {
              dateStyle: "full",
              timeZone: "Europe/Berlin",
            }).format(new Date())}
          </p>
          <h1>{tab === 0 ? "Dein Überblick" : tabs[tab]}</h1>
          {tab === 0 && (
            <WeekStrip
              open={(day) => {
                setCalendarDay(day);
                setTab(1);
              }}
            />
          )}
          {demo && <span className="mode">Demodaten</span>}
        </header>
        {tab === 0 && <button className="wa-shortcut" onClick={()=>setTab(7)}>WhatsApp-Eingang öffnen →</button>}
        {tab === 6 && <InstallApp />}
        {tab === 6 && navigator.userAgent.includes("VisionNative/2") &&
          <a href="vision-tools://calendar">iPhone-Kalender und Sperrbildschirm</a>}
        {notice && <p role="status">{notice}</p>}
        {error && <p role="alert">{error}</p>}
        {loadError && <div className="sync-warning" role="status">{loadError} {lastLoaded && "Letzter Abruf um " + lastLoaded.toLocaleTimeString("de-DE", {hour:"2-digit",minute:"2-digit"}) + " Uhr."}
          <button onClick={() => reload.current()}>Erneut versuchen</button></div>}
        {tab === 0 && sourceIssues > 0 && <div className="sync-warning" role="status">
          {sourceIssues === 1 ? "Eine Datenquelle meldet einen Abruffehler." : sourceIssues + " Datenquellen melden einen Abruffehler."}
          <button onClick={() => setTab(6)}>Konten prüfen</button></div>}
        {loading && <p role="status">Lädt …</p>}
        {focused && [2,4,5].includes(tab) && <button className="back-list" onClick={()=>setFocused("")}>← Alle {tab === 2 ? "Aufgaben" : tab === 4 ? "Entscheidungen" : "Entwürfe"}</button>}

        {tab === 6 && (
          <div className="connection-list">
          <details className="chat-import" open={openIsis} onToggle={e => setOpenIsis(e.currentTarget.open)}><summary>ISIS verbinden</summary>
            <p>Öffne den Kalender in ISIS und kopiere unter „Kalender exportieren“ die Kalender-URL. Vision prüft den Feed und übernimmt die darin veröffentlichten Abgaben, Anmeldefristen und Termine.</p>
            <a href="https://isis.tu-berlin.de/calendar/export.php" target="_blank" rel="noreferrer">Kalenderexport in ISIS öffnen</a>
            <form onSubmit={async e => {
              e.preventDefault();
              const form = e.currentTarget;
              const url = new FormData(form).get("feed");
              try {
                const result = await api("accounts/isis", "POST", {url});
                form.reset(); setNotice(result.count + " Einträge im ISIS-Feed gefunden."); refresh(v => v + 1);
              } catch (err) { setError(String(err)); }
            }}><label>Private Kalender-URL<input type="password" name="feed" autoComplete="off" required /></label><button>Feed prüfen und verbinden</button></form>
          </details>
          <MobileReminders token={token}/><WhatsAppDevice token={token}/><Mailbox
            save={async (data) => {
              await api("accounts/mailbox", "POST", data);
              refresh((v) => v + 1);
            }}
          />
          <details className="chat-import"><summary>MOSES-Stundenplan verbinden</summary>
            <p>Öffne deinen persönlichen Stundenplan mit dem TU-Login. Hier kannst du eine Kalenderdatei übernehmen oder, falls dein Plan einen iCalendar-Abolink anbietet, den automatischen Abruf aktivieren.</p>
            <a href="https://moseskonto.tu-berlin.de/moses/internal/user/login/SHIBBOLETH" target="_blank" rel="noreferrer">Bei MOSES anmelden</a>
            <label>Persönlichen Stundenplan importieren (.ics)<input type="file" accept=".ics,text/calendar" onChange={async e=>{
              const file=e.target.files?.[0]; e.target.value=""; if(!file)return;
              try { const r=await sessionFetch("/v1/import/ics?account_id=moses-tu-berlin",{method:"POST",headers:{Authorization:"Bearer "+token,"Content-Type":"text/calendar"},body:file});
                if(!r.ok)throw Error("MOSES-Kalenderdatei konnte nicht importiert werden.");
                const data=await r.json(); refresh(v=>v+1); window.alert(data.accepted+" MOSES-Einträge eingelesen.");
              }catch(err){setError(String(err));}
            }}/></label>
            <form onSubmit={async e=>{e.preventDefault();const f=e.currentTarget;
              try {const r=await api("accounts/moses","POST",{url:new FormData(f).get("feed")});f.reset();refresh(v=>v+1);window.alert(r.count+" MOSES-Einträge im Feed.");}
              catch(err){setError(String(err));}}}>
              <label>Privater iCalendar-Link (optional)<input type="password" name="feed" required autoComplete="off"/></label><button>MOSES-Feed verbinden</button>
            </form></details>
          <details className="chat-import"><summary>Slack-SecurityBot verbinden</summary>
            <p>Vision übernimmt Bot-Nachrichten aus dem gewählten Thread und neue Hauptnachrichten desselben Bots im Kanal. Die Berichte erscheinen unter Benachrichtigungen.</p>
            <form onSubmit={async e=>{e.preventDefault(); const form=e.currentTarget;const f=new FormData(form);
              try{await api("accounts/slack-reports","POST",{report_url:f.get("report"),token:f.get("token")});form.reset();refresh(v=>v+1);}
              catch(err){setError(String(err));}}}>
              <label>Link zur Bot-Nachricht<input type="url" name="report" defaultValue={items.find(i=>i.slack_report_url)?.slack_report_url || ""} required /></label>
              <label>Slack-Lesetoken<input type="password" name="token" autoComplete="off" required /></label>
              <button>Verbindung prüfen und Berichte übernehmen</button>
            </form></details>
          <details className="chat-import"><summary>WhatsApp vom iPhone teilen</summary>
            <p>Markiere die Sprachnachricht in WhatsApp, tippe auf Weiterleiten und dann auf Teilen. Sende sie per AirDrop an deinen Mac. Im Eingang kannst du die Aufnahme auswählen, Chat und Sprecher ergänzen und das Transkript prüfen.</p>
            <button onClick={() => setTab(7)}>Zum Chat-Eingang</button>
          </details></div>
        )}
        {tab === 7 && <>
          <WhatsAppInbox rows={items} ready={!loading && !!lastLoaded}/>
          <WhatsAppDevice token={token}/>
          <ChatImport
            sessionFetch={sessionFetch}
            token={token}
            accounts={chatAccounts}
            onSaved={text=>{setNotice(text);reload.current();}}
          />
        </>}
        {tab === 4 && !focused && (
          <div className="decision-picker">
            {decisionArea && <button onClick={()=>setDecisionArea("")}>← Zur Bereichsauswahl</button>}
            <div className="switch" role="group" aria-label="Entscheidungsstatus">
              <button aria-pressed={!deferred} onClick={() => setDeferred(false)}>Offen</button>
              <button aria-pressed={deferred} onClick={() => setDeferred(true)}>Zurückgestellt</button>
            </div>
            {deferred && <p>Hier stehen Entscheidungen, die du selbst auf später gelegt hast.</p>}
            {decisionArea ? <h2>{contextNames[decisionArea] || (decisionArea === "all" ? "Alle Bereiche" : "Sonstige")}</h2> :
              <div className="area-tiles" aria-label="Bereich auswählen">{Object.entries({
                all:"Alle Bereiche", ...contextNames, ...(items.some(i=>area(i)==="other") ? {other:"Sonstige"} : {})
              }).map(([id,name])=><button key={id} onClick={()=>setDecisionArea(id)}>
                <strong>{name}</strong><span>{loading ? "…" : items.filter(i=>(id==="all" || area(i)===id) && i.status===(deferred?"deferred":"pending")).length}</span>
              </button>)}</div>}
          </div>
        )}
        {tab === 2 && !focused && (
          <div className="filters">
            <label>
              Zeitraum
              <select value={taskWindow} onChange={e=>{setTaskWindow(e.target.value); setDue("");}}>
                <option value="soon">Nächste 14 Tage und ohne Frist</option>
                <option value="later">Später</option><option value="past">Frist vorbei</option>
              </select>
            </label>
            <label>
              Kontext
              <select
                value={filter}
                onChange={(e) => setFilter(e.target.value)}
              >
                <option value="">Alle</option>
                {Array.from(new Set(Object.values(contexts))).map((c) => (
                  <option key={c} value={c}>{contextNames[c] || c}</option>
                ))}
              </select>
            </label>
            <label>
              Status
              <select
                value={status}
                onChange={(e) => setStatus(e.target.value)}
              >
                <option value="">Alle</option>
                {["open", "unknown", "manual_done", "confirmed_done"].map(
                  (s) => (
                    <option key={s} value={s}>
                      {states[s] || s}
                    </option>
                  ),
                )}
              </select>
            </label>
            <label>
              Uni-Aufgabentyp
              <select
                value={academicFilter}
                onChange={(e) => setAcademicFilter(e.target.value)}
              >
                <option value="">Alle</option>
                {Object.entries(academicNames).map(([k, v]) => (
                  <option key={k} value={k}>
                    {v}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Fällig bis
              <input
                type="date"
                value={due}
                onChange={(e) => setDue(e.target.value)}
              />
            </label>
            <label>
              Kurs
              <input
                value={course}
                onChange={(e) => setCourse(e.target.value)}
              />
            </label>
          </div>
        )}
        {(!loading || tab === 1) &&
          (!loadError || !!lastLoaded) &&
          (tab === 0 ? (
            <div className="grid">
              {Object.entries({
                deadlines: "Nächste Uni-Fristen",
                agenda: "Heute im Kalender",
                tasks: "Weitere Aufgaben",
                decisions: "Offene Entscheidungen",
                conflicts: "Kalenderprüfung",
                drafts: "Antwortentwürfe",
                notices: "Benachrichtigungen",
              })
                .filter(
                  ([k]) =>
                    k === "agenda" ||
                    groups[k]?.length,
                )
                .map(([k, title]) => (
                  <section key={k} className={"panel panel-" + k}>
                    <div className="panel-title">
                      <h2>{title}</h2>
                      <span>{groups[k]?.length || 0}</span>
                    </div>
                    {k === "deadlines" && groups[k]?.[0]?.due && (
                      <button className="deadline-focus" onClick={()=>showItem(groups[k][0], 2)}>
                        <span className="deadline-date">
                          <strong>{new Intl.DateTimeFormat("de-DE", {day:"2-digit", timeZone:"Europe/Berlin"}).format(new Date(groups[k][0].due))}</strong>
                          <span>{new Intl.DateTimeFormat("de-DE", {month:"short", timeZone:"Europe/Berlin"}).format(new Date(groups[k][0].due))}</span>
                        </span>
                        <span className="focus-copy"><strong>{groups[k][0].title}</strong><time>{dateLabel(groups[k][0].due)}</time></span>
                        <span className="open-arrow" aria-hidden="true">↗</span>
                      </button>
                    )}
                    {groups[k]?.length ? (
                      groups[k].slice(k === "deadlines" ? 1 : 0, 4).map((i) => (
                        <div key={i.id} className="overview-row">
                          {["tasks","decisions","drafts","deadlines"].includes(k)
                            ? <button className="item-link" onClick={()=>showItem(i, k==="decisions"?4:k==="drafts"?5:2)}>{i.appointment?.title || i.title || "Eintrag ansehen"} <span aria-hidden="true">↗</span></button>
                            : <strong>{i.appointment?.title || i.title}</strong>}
                          {i.appointment && <><span>{appointmentWhen(i)}</span>
                            {k === "decisions" && <button onClick={()=>void openDecision(i)}>Termin prüfen</button>}</>}
                          {!i.appointment && (i.due || i.start) && (
                            <span>{dateLabel(i.due || i.start)}</span>
                          )}
                          {i.origin && <span>{["chat","voice"].includes(i.origin.type) && i.origin.thread
                            ? [i.origin.thread, i.origin.sender !== i.origin.thread && i.origin.sender].filter(Boolean).join(" · ")
                            : i.origin.sender}</span>}
                          {i.feedback && i.source_id && <button className="feedback-link" disabled={writingPreference}
                            onClick={()=>void preference(i.source_id!)}>{i.feedback.kind === "chat" ? "Diesen Chat im Überblick ausblenden" : i.feedback.kind === "sender" ? "Diesen Absender im Überblick ausblenden" : "Diese Nachricht ausblenden"}</button>}
                        </div>
                      ))
                    ) : (
                      <p>
                        {{
                          agenda: "Heute sind keine Termine geplant.",
                          tasks: isisConnected ? "Keine offenen Aufgaben erfasst." : "Keine Aufgaben erfasst. Deine ISIS-Abgaben fehlen noch.",
                          decisions: "Aktuell liegt keine Entscheidung zur Prüfung vor.",
                        }[k] || "Keine Einträge."}
                      </p>
                    )}
                    {groups[k]?.length > 0 &&
                      ["tasks", "decisions", "agenda", "deadlines", "notices"].includes(
                        k,
                      ) && (
                        <button
                          className="overview-link"
                          onClick={() => {
                            setFocused(""); setDecisionArea(""); setDeferred(false);
                            if (k === "deadlines" || k === "tasks") {
                              setTaskWindow("soon"); setFilter(k === "deadlines" ? "university" : "");
                              setAcademicFilter(""); setStatus(""); setCourse(""); setDue("");
                            }
                            setTab(
                              k === "notices" ? 8 : k === "decisions" ? 4 : k === "agenda" ? 1 : 2,
                            );
                          }}
                        >
                          {k === "notices" ? "Alle Benachrichtigungen" : k === "decisions"
                            ? "Entscheidungen prüfen"
                            : k === "agenda"
                              ? "Kalender öffnen"
                              : "Aufgaben öffnen"}
                        </button>
                      )}
                  </section>
                ))}
              {!!groups.preferences?.length && <details className="quick-note">
                <summary>Ausgeblendet ({groups.preferences.length})</summary>
                {groups.preferences.map(p=><div className="preference-row" key={p.id}><span>{p.title}</span><button disabled={writingPreference} onClick={()=>void preference(p.id,true)}>Wieder anzeigen</button></div>)}
              </details>}
              <details className="quick-note">
                <summary>Sprachnotiz aufnehmen</summary>
                <Dictation token={token} request={sessionFetch} saved={event=>{setTab(event?1:2);refresh(v=>v+1);}}/>
              </details>
            </div>
          ) : tab === 7 || (tab === 4 && !focused && !decisionArea) ? null : tab === 1 ? (
            <Calendar initialDay={calendarDay} items={items} detail={card} update={async (id, changes) => {
              await api("agenda/" + id, "PATCH", changes);
              setNotice("Termin aktualisiert.");
              refresh(v => v + 1);
            }} create={async (deliveryId, changes) => {
              await api("agenda", "POST", { ...changes, delivery_id: deliveryId });
              setNotice("Termin gespeichert.");
              refresh(v => v + 1);
            }} />
          ) : (
            <section className="records">
              {listed.length ? listed.map(card) : focused ? <p>Dieser Eintrag ist in der aktuellen Liste nicht mehr verfügbar.</p> : tab === 2 && !isisConnected && filter === "university" ? <div><h2>Keine passenden Aufgaben erfasst</h2><p>Dein ISIS-Kalender ist noch nicht verbunden. Vision kennt die dort veröffentlichten Abgabetermine noch nicht.</p><button onClick={() => { setOpenIsis(true); setTab(6); }}>ISIS verbinden</button></div> : tab === 4 ? <h2>{deferred ? "Keine zurückgestellten Entscheidungen" : "Keine offenen Entscheidungen"}{decisionArea ? " in diesem Bereich" : ""}</h2> : <p>{tab === 5 ? "Keine Antwortentwürfe. Wenn eine Aufgabe einen Antwortvorschlag enthält, kannst du ihn dort als Entwurf speichern." : tab === 2 ? "Keine Aufgaben für diesen Zeitraum und diese Filter." : tab === 3 ? "Hier erscheinen Probleme, die Vision aus geschäftlichen Nachrichten erkennt, mit möglichen nächsten Schritten." : "Keine Einträge."}</p>}
            </section>
          ))}
        {editingDraft && (
          <dialog aria-label="Entwurf bearbeiten" ref={el => { if (el && !el.open) el.showModal(); }}
            onCancel={event => { event.preventDefault(); if (!savingDraft) setEditingDraft(null); }}>
            <h2>Entwurf bearbeiten</h2>
            <form onSubmit={async event => {
              event.preventDefault();
              const body = new FormData(event.currentTarget).get("body");
              setSavingDraft(true);
              setError("");
              try {
                await api("drafts/" + editingDraft.id, "PATCH", { body });
                setEditingDraft(null);
                setNotice("Entwurf gespeichert.");
                refresh(v => v + 1);
              } catch (error) {
                setError(String(error));
              } finally {
                setSavingDraft(false);
              }
            }}>
              <label>Antworttext <textarea name="body" rows={8} required maxLength={16000}
                defaultValue={editingDraft.body} /></label>
              {error && <p role="alert">{error}</p>}
              <button className="primary" disabled={savingDraft}>Entwurf speichern</button>
              <button type="button" disabled={savingDraft} onClick={() => setEditingDraft(null)}>Abbrechen</button>
            </form>
          </dialog>
        )}
        {editing && (
          <dialog aria-label="Termin festlegen" ref={el => { if (el && !el.open) el.showModal(); }}
            onCancel={() => setEditing(null)}>
            <h2>Termin bestätigen</h2>
            <form
              onSubmit={async (e) => {
                e.preventDefault();
                const f = new FormData(e.currentTarget);
                const path = "approvals/" + editing.id;
                setError("");
                setSavingDecision(true);
                try {
                  await api(path + "/correct", "POST", {
                    title: f.get("title"),
                    start: new Date(String(f.get("start"))).toISOString(),
                    end: new Date(String(f.get("end"))).toISOString(),
                  });
                  const { token } = await api(path + "/challenge", "POST");
                  await api(path + "/confirm", "POST", { token });
                  setEditing(null);
                  setNotice("Termin im Kalender gespeichert.");
                  refresh((v) => v + 1);
                } catch (e) {
                  setError(String(e));
                } finally {
                  setSavingDecision(false);
                }
              }}
            >
              <label>
                Titel
                <input name="title" required defaultValue={editing.appointment?.title || editing.title} />
              </label>
              <label>
                Beginn (Ortszeit deines Geräts)
                <input
                  type="datetime-local"
                  name="start"
                  required
                  defaultValue={localInputDate(editing.appointment?.start)}
                />
              </label>
              <label>
                Ende (Ortszeit deines Geräts)
                <input type="datetime-local" name="end" required defaultValue={localInputDate(editing.appointment?.end)} />
              </label>
              {editing.appointment?.estimated_end && <small>Ende vorgeschlagen: eine Stunde nach Beginn.</small>}
              {!localInputDate(editing.appointment?.start) && <small>Die Nachricht enthält keinen eindeutigen Beginn. Bitte Datum und Uhrzeit wählen.</small>}
              <button className="primary" disabled={savingDecision}>In Kalender übernehmen</button>
              <button type="button" onClick={() => setEditing(null)}>
                Zurück
              </button>
              {error && <p role="alert">{error}</p>}
            </form>
          </dialog>
        )}
        {approval && (
          <dialog aria-label="Aktion bestätigen" ref={el => { if (el && !el.open) el.showModal(); }}
            onCancel={() => setApproval(null)}>
            <h2>Lokal bestätigen</h2>
            <p>
              {approval.account_id} · {approval.action.title}
            </p>
            <p>Ziel: {approval.destination}</p>
            <p>
              {dateLabel(approval.action.start)}{" "}
              {dateLabel(approval.action.end)}
            </p>
            <button
              onClick={() =>
                act("approvals/" + approval.id + "/confirm", {
                  token: approval.token,
                })
              }
            >
              {approval.action.kind === "event" && !["cancelled", "changed"].includes(approval.action.status || "") && !approval.action.recurrence
                ? "In Kalender übernehmen" : "Entscheidung bestätigen"}
            </button>{" "}
            <button onClick={() => setApproval(null)}>Zurück</button>
            {error && <p role="alert">{error}</p>}
          </dialog>
        )}
      </main>
    </div>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
if ("serviceWorker" in navigator)
  navigator.serviceWorker.register("/sw.js").catch(() => {});
