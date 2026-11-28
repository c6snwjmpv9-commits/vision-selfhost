import { useState } from "react";
export function Mailbox({
  save,
}: {
  save: (data: Record<string, string>) => Promise<void>;
}) {
  const [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  return (
    <details className="chat-import">
      <summary>Postfach hinzufügen</summary>
      <form
        onSubmit={async (e) => {
          e.preventDefault();
          const form = e.currentTarget;
          const data = Object.fromEntries(
            ["email", "provider", "context"].map((k) => [
              k,
              String(new FormData(form).get(k) || ""),
            ]),
          );
          try {
            setBusy(true);
            setError("");
            await save(data);
            form.reset();
          } catch (e) {
            setError(String(e));
          } finally {
            setBusy(false);
          }
        }}
      >
        <label>
          E-Mail-Adresse
          <input type="email" name="email" required maxLength={254} />
        </label>
        <label>
          Anbieter
          <select name="provider">
            <option value="gmail">Gmail / Google Workspace</option>
            <option value="graph">Outlook / Microsoft 365</option>
          </select>
        </label>
        <label>
          Bereich
          <select name="context">
            <option value="private">Privat</option>
            <option value="business">Geschäftlich</option>
            <option value="university">Universität</option>
            <option value="work">Arbeit</option>
          </select>
        </label>
        <button disabled={busy}>Postfach speichern</button>
      </form>
      {error && <p role="alert">{error}</p>}
    </details>
  );
}
