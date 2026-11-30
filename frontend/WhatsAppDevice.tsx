import { useEffect, useState } from "react";

type Status = {state: string; qr?: string[]; code?: string; last_received?: number; last_message?: number; message_error?: boolean};
const labels: Record<string,string> = {
  off: "Noch kein Servergerät gekoppelt", starting: "Verbindung wird aufgebaut …",
  pair: "Kopplung am iPhone bestätigen", connected: "Servergerät verbunden",
  disconnected: "Verbindung unterbrochen", expired: "Kopplung abgelaufen",
  error: "Kopplung fehlgeschlagen", unreachable: "Gerätedienst nicht erreichbar",
};

export function WhatsAppDevice({token}: {token: string}) {
  const [status,setStatus] = useState<Status>({state:"loading"});
  const [phone,setPhone] = useState("");
  const [error,setError] = useState("");
  const [busy,setBusy] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    let timer: number;
    async function poll() {
      try {
        const response = await fetch("/v1/whatsapp-device", {headers:{Authorization:"Bearer "+token}, cache:"no-store", signal:controller.signal});
        if (!response.ok) throw Error();
        setStatus(await response.json());
      } catch {
        if (!controller.signal.aborted) setStatus({state:"unreachable"});
      } finally {
        if (!controller.signal.aborted) timer = window.setTimeout(poll, 3500);
      }
    }
    void poll();
    return () => { controller.abort(); window.clearTimeout(timer); };
  }, [token]);
  async function change(start: boolean) {
    setBusy(true); setError("");
    try {
      const response = await fetch("/v1/whatsapp-device", {method:start?"POST":"DELETE",
        headers:{Authorization:"Bearer "+token,"Content-Type":"application/json"},
        body:start?JSON.stringify({phone:phone.replace(/[\s()+-]/g,"")}):undefined});
      if(!response.ok) throw Error(response.status===422?"Telefonnummer mit Landesvorwahl prüfen.":"Geräteeinstellung konnte nicht gespeichert werden.");
      setStatus(await response.json());
    } catch(e) {setError(e instanceof Error?e.message:"Verbindung fehlgeschlagen.");}
    finally {setBusy(false);}
  }
  if (["loading","unavailable"].includes(status.state)) return null;
  return <details className="chat-import"><summary>WhatsApp-Verbindung · {labels[status.state] || "Unbekannt"}</summary>

    {status.state==="off" ? <form onSubmit={e=>{e.preventDefault();void change(true);}}>
      <p>Netcup wird über einen inoffiziellen Client als Gerät gekoppelt und verarbeitet neu zugestellte Einzel- und Gruppenchats sowie Sprachnachrichten. WhatsApp kann diesen Zugang einschränken.</p>
      <label>Eigene WhatsApp-Nummer mit Landesvorwahl (optional)<input type="tel" autoComplete="tel" value={phone} onChange={e=>setPhone(e.target.value)}/></label>
      <p>Mit Telefonnummer erhältst du einen Code auf diesem Bildschirm. Ohne Nummer erscheint ein QR-Code zum Scannen von einem zweiten Bildschirm.</p>
      <button disabled={busy}>Servergerät koppeln</button>
    </form> : <>
      {status.state==="pair" && <p>Öffne WhatsApp → Einstellungen → Verknüpfte Geräte → Gerät hinzufügen. Scanne den QR-Code oder wähle die Kopplung mit Telefonnummer und gib den angezeigten Code ein.</p>}
      {status.code && <p><strong>{status.code}</strong></p>}
      {status.qr && <svg role="img" aria-label="WhatsApp-Kopplungscode" width="248" height="248" viewBox={`-4 -4 ${status.qr.length+8} ${status.qr.length+8}`} shapeRendering="crispEdges"><rect x="-4" y="-4" width="120%" height="120%" fill="white"/><path fill="black" d={status.qr.flatMap((row,y)=>Array.from(row,(bit,x)=>bit==="1"?`M${x} ${y}h1v1h-1z`:"")).join("")}/></svg>}
      {!!status.last_received && <p>Letzter Empfang am Gerät: {new Date(status.last_received*1000).toLocaleString("de-DE")}</p>}
      {!!status.last_message && <p>Zuletzt von Vision übernommen: {new Date(status.last_message*1000).toLocaleString("de-DE")}</p>}
      {status.message_error && <p>Eine Nachricht konnte nicht verarbeitet werden.</p>}
      <button disabled={busy} onClick={()=>void change(false)}>{status.state==="connected"?"Servergerät trennen":"Kopplung zurücksetzen"}</button>
      {status.state==="connected" && <p>Du kannst das Gerät jederzeit auch in WhatsApp abmelden.</p>}
    </>}
    {error && <p role="alert">{error}</p>}
  </details>;
}
