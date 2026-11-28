import { useEffect, useRef, useState } from "react";

type Props = { token: string; request: (url:string, options:RequestInit)=>Promise<Response>; saved:(event:boolean)=>void };

export function Dictation({token, request, saved}:Props) {
  const recorder=useRef<MediaRecorder|null>(null), mounted=useRef(true);
  const [state,setState]=useState(""), [text,setText]=useState(""), [error,setError]=useState("");
  const [kind,setKind]=useState("task"), [day,setDay]=useState(""), [clock,setClock]=useState("");
  const id=useRef("");
  useEffect(()=>{mounted.current=true; return ()=>{mounted.current=false; const r=recorder.current; if(r?.state==="recording")r.stop(); r?.stream.getTracks().forEach(t=>t.stop());};},[]);
  async function start(){
    setError(""); setState("opening");
    try {
      if(!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder==="undefined") throw Error("Mikrofonaufnahme ist in diesem Browser nicht verfügbar.");
      const stream=await navigator.mediaDevices.getUserMedia({audio:true});
      if(!mounted.current){stream.getTracks().forEach(t=>t.stop());return;}
      let r:MediaRecorder;
      try { r=new MediaRecorder(stream); } catch(e){stream.getTracks().forEach(t=>t.stop());throw e;}
      recorder.current=r;
      const chunks:Blob[]=[];
      r.ondataavailable=e=>{if(e.data.size)chunks.push(e.data);};
      const timer=window.setTimeout(()=>{if(r.state==="recording")r.stop();},240000);
      r.onstop=async()=>{
        clearTimeout(timer);stream.getTracks().forEach(t=>t.stop());
        if(!mounted.current)return;
        setState("processing");
        try{
          const res=await request("/v1/chat/transcribe",{method:"POST",headers:{Authorization:"Bearer "+token},body:new Blob(chunks,{type:r.mimeType})});
          const data=await res.json(); if(!res.ok)throw Error(data.detail || "Transkription fehlgeschlagen.");
          setText(data.text);id.current=crypto.randomUUID();
        }catch(e){setError(String(e));}finally{setState("");}
      };
      r.start();setState("recording");
    }catch(e){setError(String(e));setState("");}
  }
  async function save(){
    setState("saving");setError("");
    try{
      const res=await request("/v1/dictation",{method:"POST",headers:{Authorization:"Bearer "+token,"Content-Type":"application/json"},body:JSON.stringify({delivery_id:id.current,text,kind,day:day||null,clock:kind==="event"&&clock?clock:null})});
      if(!res.ok)throw Error("Eintrag konnte nicht gespeichert werden.");
      saved(kind==="event");
    }catch(e){setError(String(e));}finally{setState("");}
  }
  return <section className="chat-import"><h2>Sprachnotiz</h2>
    {state==="recording" ? <button onClick={()=>recorder.current?.stop()}>Aufnahme beenden</button> : <button disabled={!!state} onClick={start}>{text?"Neu aufnehmen":"Einsprechen"}</button>}
    {state==="processing" && <p role="status">Vision transkribiert …</p>}
    {text && <><label>Transkript<textarea value={text} onChange={e=>setText(e.target.value)} maxLength={2000}/></label>
    <label>Speichern als<select value={kind} onChange={e=>setKind(e.target.value)}><option value="task">Aufgabe</option><option value="event">Bestätigter Termin</option></select></label>
    <label>{kind==="task"?"Fällig am (optional)":"Datum"}<input type="date" value={day} onChange={e=>setDay(e.target.value)}/></label>
    {kind==="event" && <label>Uhrzeit (optional)<input type="time" value={clock} onChange={e=>setClock(e.target.value)}/></label>}
    <button disabled={!!state||!text.trim()||(kind==="event"&&!day)} onClick={save}>{kind==="task"?"Aufgabe speichern":"Termin speichern"}</button></>}
    {error && <p role="alert">{error}</p>}</section>;
}
