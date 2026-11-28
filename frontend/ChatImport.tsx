import { useState } from "react";
type Row = {
  delivery_id: string;
  text: string;
  sender: string;
  received_at: string;
  kind: "voice" | "chat";
  audio?: string;
  unavailable?: boolean;
  ready: boolean;
};
type Props = {
  sessionFetch: (url: string, options: RequestInit) => Promise<Response>;
  token: string;
  accounts: string[];
  onSaved: (text: string) => void;
};
export function ChatImport({ token, accounts, onSaved, sessionFetch }: Props) {
  const [account, select] = useState(accounts.includes("Privat") ? "Privat" : ""),
    [thread, setThread] = useState(""),
    [self, setSelf] = useState(""),
    [file, setFile] = useState<File | null>(null),
    [rows, setRows] = useState<Row[]>([]),
    [busy, setBusy] = useState(""),
    [error, setError] = useState(""),
    [page, setPage] = useState(0);
  const [single, setSingle] = useState(false),
    [sender, setSender] = useState(""),
    [stamp, setStamp] = useState("");
  async function call(path: string, body: BodyInit, json = false) {
    const r = await sessionFetch("/v1/chat/" + path, {
      method: "POST",
      headers: {
        Authorization: "Bearer " + token,
        ...(json ? { "Content-Type": "application/json" } : {}),
      },
      body,
    });
    const data = await r.json();
    if (!r.ok)
      throw Error(
        typeof data.detail === "string"
          ? data.detail
          : "Import fehlgeschlagen.",
      );
    return data;
  }
  async function load(f: File) {
    setError("");
    setFile(f);
    setRows([]);
    setPage(0);
    setBusy("Datei wird gelesen …");
    const isSingle = !/\.(zip|txt)$/i.test(f.name);
    setSingle(isSingle);
    try {
      if (isSingle) {
        const data = await call("transcribe", f);
        const digest = await crypto.subtle.digest(
          "SHA-256",
          await f.arrayBuffer(),
        );
        setRows([
          {
            delivery_id: Array.from(new Uint8Array(digest), (n) =>
              n.toString(16).padStart(2, "0"),
            ).join(""),
            sender: "",
            received_at: "",
            kind: "voice",
            text: data.text,
            ready: true,
          },
        ]);
      } else {
        const data: Row[] = await call("preview", f);
        setRows(data.map((r) => ({ ...r, ready: !r.unavailable && !r.audio })));
      }
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy("");
    }
  }
  async function transcribe() {
    if (!file) return;
    try {
      setError("");
      for (const [i, r] of rows.entries()) {
        if (!r.audio || r.ready) continue;
        setBusy("Transkribiere " + r.audio + " …");
        const data = await call(
          "transcribe?attachment=" + encodeURIComponent(r.audio),
          file,
        );
        setRows((old) =>
          old.map((v, j) =>
            i === j ? { ...v, ready: true, text: data.text } : v,
          ),
        );
      }
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy("");
    }
  }
  async function save() {
    setBusy("Übernehme Nachrichten …");
    setError("");
    try {
      const messages = rows
        .filter((r) => r.ready && r.text.trim())
        .map((r) => {
          const name = single ? sender.trim() : r.sender;
          return {
            delivery_id: r.delivery_id,
            text: r.text,
            sender: name,
            received_at: single ? new Date(stamp).toISOString() : r.received_at,
            kind: r.kind,
            direction:
              !self.trim() || !name
                ? "unknown"
                : name === self.trim()
                  ? "outgoing"
                  : "incoming",
          };
        });
      const data = await call(
        "import",
        JSON.stringify({
          account_id: account || (accounts.includes("Privat") ? "Privat" : accounts[0]),
          thread_title: thread.trim(),
          messages,
        }),
        true,
      );
      setRows([]);
      setFile(null);
      setBusy("Nachrichten werden ausgewertet …");
      for (let step = 0; step < 30; step++) {
        const state = await call(
          "status",
          JSON.stringify({ ids: data.ids }),
          true,
        );
        if (!state.pending) {
          onSaved(
            data.accepted +
              " Nachrichten übernommen. " +
              (state.failed
                ? state.failed + " brauchen eine erneute Verarbeitung."
                : "Auswertung abgeschlossen."),
          );
          return;
        }
        await new Promise((resolve) => setTimeout(resolve, 1000));
      }
      onSaved(
        data.accepted + " Nachrichten übernommen. Auswertung läuft weiter.",
      );
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy("");
    }
  }
  const voices = rows.filter((r) => r.audio && !r.ready).length;
  return (
    <details className="chat-import">
      <summary>Chat oder Sprachnachricht übernehmen</summary>
      <div className="filters">
        <label>
          Konto
          <select
            value={account || (accounts.includes("Privat") ? "Privat" : accounts[0]) || ""}
            onChange={(e) => select(e.target.value)}
          >
            {accounts.map((a) => (
              <option key={a}>{a}</option>
            ))}
          </select>
        </label>
        <label>
          Chatname
          <input value={thread} onChange={(e) => setThread(e.target.value)} />
        </label>
        <label>
          Mein Name im Chat
          <input value={self} onChange={(e) => setSelf(e.target.value)} />
        </label>
        <label>
          WhatsApp-Export oder Audio
          <input
            type="file"
            disabled={!!busy}
            accept=".txt,.zip,.opus,.ogg,.wav,.m4a,.mp3,.aac,.webm"
            onChange={(e) => {
              const f = e.target.files?.[0];
              if (f) load(f);
              e.target.value = "";
            }}
          />
        </label>
      </div>
      {!rows.length && <button disabled={!!busy} onClick={() => {
        setSingle(true); setPage(0); setError(""); setFile(null);
        setRows([{delivery_id: crypto.randomUUID(), kind: "chat", ready: true, sender: "", received_at: "", text: ""}]);
      }}>Nachricht als Text einfügen</button>}
      {single && rows.length > 0 && (
        <div className="filters">
          <label>
            {rows[0].kind === "voice" ? "Gesprochen von" : "Geschrieben von"}
            <input value={sender} onChange={(e) => setSender(e.target.value)} />
          </label>
          <label>
            Nachrichtenzeit (Ortszeit)
            <input
              type="datetime-local"
              value={stamp}
              onChange={(e) => setStamp(e.target.value)}
            />
          </label>
        </div>
      )}
      {rows.length > 0 && (
        <>
          <p>
            {rows.length} Nachrichten ·{" "}
            {rows.filter((r) => r.kind === "voice").length} Sprachaufnahmen ·{" "}
            {rows.filter((r) => r.unavailable).length} fehlende Medien
          </p>
          {voices > 0 && (
            <button disabled={!!busy} onClick={transcribe}>
              Sprachnachrichten lokal transkribieren ({voices})
            </button>
          )}
          {rows.slice(page * 10, page * 10 + 10).map((r, j) => (
            <label key={r.delivery_id}>
              {r.sender || sender || "Absender offen"} ·{" "}
              {r.kind === "voice" ? "Sprachnachricht" : "Chattext"}{" "}
              {r.received_at && new Date(r.received_at).toLocaleString("de-DE")}
              {r.ready ? (
                <textarea
                  value={r.text}
                  onChange={(e) =>
                    setRows((old) =>
                      old.map((v, i) =>
                        i === page * 10 + j
                          ? { ...v, text: e.target.value }
                          : v,
                      ),
                    )
                  }
                />
              ) : (
                <small>
                  {r.unavailable ? "Medium im Export nicht enthalten" : r.audio}
                </small>
              )}
            </label>
          ))}
          {rows.length > 10 && (
            <p>
              <button disabled={!page} onClick={() => setPage(page - 1)}>
                Zurück
              </button>{" "}
              {page + 1} / {Math.ceil(rows.length / 10)}{" "}
              <button
                disabled={(page + 1) * 10 >= rows.length}
                onClick={() => setPage(page + 1)}
              >
                Weiter
              </button>
            </p>
          )}
          <button
            className="primary"
            disabled={
              !!busy ||
              !!voices ||
              !accounts.length ||
              !thread.trim() ||
              !rows.some((r) => r.ready && r.text.trim()) ||
              (single && !stamp)
            }
            onClick={save}
          >
            Geprüfte Nachrichten übernehmen
          </button>
        </>
      )}
      {busy && <p role="status">{busy}</p>}
      {error && <p role="alert">{error}</p>}
    </details>
  );
}
