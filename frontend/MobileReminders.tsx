import { useEffect, useState } from "react";

export function MobileReminders({token}: {token:string}) {
  const [key,setKey]=useState("");
  const [active,setActive]=useState(false);
  const [busy,setBusy]=useState(false);
  const [message,setMessage]=useState("");
  const headers={Authorization:"Bearer "+token,"Content-Type":"application/json"};
  const supported="serviceWorker" in navigator && "PushManager" in window && "Notification" in window;
  useEffect(()=>{
    if(!supported)return;
    let live=true;
    async function init(){
      const response=await fetch("/v1/mobile-reminders",{headers});
      if(!response.ok)return;
      const cfg=await response.json();
      const registration=await navigator.serviceWorker.ready;
      const sub=await registration.pushManager.getSubscription();
      if(live){setKey(cfg.key||"");setActive(!!sub);}
    }
    void init().catch(()=>{if(live)setMessage("Push-Einstellungen nicht erreichbar.");});
    return ()=>{live=false;};
  },[token,supported]);
  async function toggle(){
    setBusy(true);setMessage("");
    try{
      if(!active && await Notification.requestPermission()!=="granted")throw Error("Mitteilungen sind auf diesem Gerät gesperrt.");
      const registration=await navigator.serviceWorker.ready;
      let sub=await registration.pushManager.getSubscription();
      if(active && sub){
        const response=await fetch("/v1/mobile-reminders",{method:"DELETE",headers,body:JSON.stringify({endpoint:sub.endpoint})});
        if(!response.ok)throw Error("Abmeldung fehlgeschlagen.");
        await sub.unsubscribe();setActive(false);
      }else{
        const bytes=Uint8Array.from(atob(key.replace(/-/g,"+").replace(/_/g,"/")),c=>c.charCodeAt(0));
        sub=sub||await registration.pushManager.subscribe({userVisibleOnly:true,applicationServerKey:bytes});
        // Keep only the bookmark destination locally for notification taps.
        const cache=await caches.open("vision-launch");
        await cache.put("/notification-launch",new Response(location.pathname));
        const response=await fetch("/v1/mobile-reminders",{method:"POST",headers,body:JSON.stringify({endpoint:sub.endpoint})});
        if(!response.ok){await sub.unsubscribe();setActive(false);throw Error("Testzustellung fehlgeschlagen. Bitte erneut aktivieren.");}
        setActive(true);setMessage("Der Push-Dienst hat die Testmitteilung angenommen.");
      }
    }catch(e){setMessage(e instanceof Error?e.message:"Push-Einstellung fehlgeschlagen.");}
    finally{setBusy(false);}
  }
  return <details className="chat-import"><summary>Erinnerungen auf diesem Handy</summary>
    {supported?<><p>Bestätigte Termine eine Stunde vorher, Aufgaben mit Uhrzeit ab 24 Stunden vorher. Bei Einträgen ohne Uhrzeit am selben Tag ab 8 Uhr. Ruhezeit von 22 bis 7 Uhr.</p>
    <button disabled={busy||!key} onClick={()=>void toggle()}>{active?"Erinnerungen ausschalten":"Erinnerungen aktivieren"}</button></>:
    <p>Öffne Vision auf dem iPhone über das Symbol auf dem Home-Bildschirm. Web-Push setzt iOS 16.4 oder neuer voraus.</p>}
    {message && <p role="status">{message}</p>}
  </details>;
}
