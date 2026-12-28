/* Regalprüfung – lokale Datenschicht und Linux-Funktionen
   © 2026 Maximilian Baumbach · Alle Rechte vorbehalten
   Stellt dieselbe Schnittstelle bereit wie die Online-Version (db, assets, downloads),
   speichert aber über den lokalen Dienst in ~/.local/share/regalpruefung.
   Dazu: Zweitsicherung in einen Ordner (USB, externe Platte, NAS), Erinnerungen. */
(function(){
  "use strict";
  const api=(path,opt)=>fetch(path,Object.assign({cache:"no-store"},opt||{})).then(async r=>{const j=await r.json().catch(()=>({}));
    if(!r.ok)throw Object.assign(new Error(j.message||("HTTP "+r.status)),{code:j.code||"unavailable"});return j});
  const post=(path,data)=>api(path,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(data||{})});
  const E=v=>String(v==null?"":v).replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
  const T=m=>{try{window.toast(m)}catch(e){console.log(m)}};
  const when=ts=>{if(!ts)return "noch nie";const d=new Date(ts*1000);return d.toLocaleDateString("de-DE")+", "+d.toLocaleTimeString("de-DE",{hour:"2-digit",minute:"2-digit"})+" Uhr"};
  const ago=ts=>ts?(Date.now()/1000-ts)/86400:Infinity;
  const gb=b=>b==null?"":(b/1e9).toLocaleString("de-DE",{maximumFractionDigits:1})+" GB frei";

  // ================= Datenschicht =================
  let version=-1;const colSubs=new Map();const docSubs=new Map();
  const snapDoc=(id,data)=>({id,exists:data!=null,data:()=>data==null?undefined:data,metadata:{fromCache:false,hasPendingWrites:false}});
  async function pushCol(col){const subs=colSubs.get(col);if(!subs||!subs.size)return;const j=await api("/api/col?c="+encodeURIComponent(col));
    const docs=j.docs.map(d=>snapDoc(d.id,d.data));const snap={docs,size:docs.length,empty:!docs.length,docChanges:()=>docs.map((d,i)=>({type:"added",doc:d,oldIndex:-1,newIndex:i})),metadata:{fromCache:false,hasPendingWrites:false}};
    subs.forEach(s=>{try{s.next(snap)}catch(e){console.error(e)}})}
  async function pushDoc(path){const subs=docSubs.get(path);if(!subs||!subs.size)return;const j=await api("/api/doc?p="+encodeURIComponent(path));const d=snapDoc(path.split("/").pop(),j.exists?j.data:null);subs.forEach(s=>{try{s.next(d)}catch(e){console.error(e)}})}
  async function refreshAll(){await Promise.all([...colSubs.keys()].map(pushCol).concat([...docSubs.keys()].map(pushDoc)))}
  // Eigene Schreibvorgänge: neuen Datenstand direkt übernehmen (statt alles neu zu laden),
  // sofern dazwischen keine andere Änderung lag – sonst beim nächsten Abgleich vollständig neu laden.
  const mine=j=>{version=(j&&typeof j.version==="number"&&j.version===version+1)?j.version:-1};
  let online=true;
  async function poll(){try{const j=await api("/api/ping");if(!online){online=true;setBanner("")}if(j.version!==version){version=j.version;await refreshAll()}}
    catch(e){if(online){online=false;setBanner("Der lokale Dienst antwortet nicht. Bitte die App über das Anwendungsmenü neu starten – deine Daten bleiben erhalten.")}}}
  setInterval(poll,1500);
  function sub(map,key,next,err){if(!map.has(key))map.set(key,new Set());const s={next,err};map.get(key).add(s);(map===colSubs?pushCol(key):pushDoc(key)).catch(e=>err&&err(e));return()=>map.get(key).delete(s)}
  function docRef(path){const id=path.split("/").pop();const col=path.split("/").slice(0,-1).join("/");
    return {id,path,
      get:async()=>{const j=await api("/api/doc?p="+encodeURIComponent(path));return snapDoc(id,j.exists?j.data:null)},
      set:async data=>{const j=await api("/api/doc?p="+encodeURIComponent(path),{method:"PUT",headers:{"Content-Type":"application/json"},body:JSON.stringify(data)});mine(j);pushCol(col);pushDoc(path)},
      update:async data=>{const cur=await docRef(path).get();if(!cur.exists)throw {code:"invalid_argument",message:"Dokument existiert nicht"};await docRef(path).set(Object.assign({},cur.data(),data))},
      delete:async()=>{const j=await api("/api/doc?p="+encodeURIComponent(path),{method:"DELETE"});mine(j);pushCol(col);pushDoc(path)},
      onSnapshot:(next,err)=>sub(docSubs,path,next,err),
      collection:c=>colRef(path+"/"+c)}}
  function colRef(path){return {path,doc:id=>docRef(path+"/"+(id||(crypto.randomUUID?crypto.randomUUID().replace(/-/g,"").slice(0,20):Date.now().toString(36)))),
    add:async data=>{const r=colRef(path).doc();await r.set(data);return r},
    onSnapshot:(next,err)=>sub(colSubs,path,next,err),
    get:async()=>{const j=await api("/api/col?c="+encodeURIComponent(path));const docs=j.docs.map(d=>snapDoc(d.id,d.data));return {docs,size:docs.length,empty:!docs.length}}}}
  const db={doc:docRef,collection:colRef};
  const assets={
    upload:async(blob,opt)=>api("/api/assets",{method:"POST",headers:{"Content-Type":(opt&&opt.type)||blob.type||"application/octet-stream"},body:blob}),
    list:async()=>api("/api/assets"),
    delete:async id=>api("/api/assets/"+String(id).replace(/^.*\//,""),{method:"DELETE"})};
  const downloads={save:async({filename,data})=>{const body=data instanceof Blob?data:new Blob([data]);
    const j=await api("/api/save?name="+encodeURIComponent(filename),{method:"POST",body});showSaved(j.path);return {status:"saved"}}};
  window.claude={use:async n=>({db,assets,downloads})[n]||null};

  // ---- Hinweisleiste „Gespeichert: …“ ----
  let bar;function ensureBar(){if(bar)return bar;bar=document.createElement("div");bar.id="rp-saved";
    bar.style.cssText="position:fixed;left:50%;transform:translateX(-50%);bottom:calc(var(--fh,34px) + 70px);z-index:90;background:var(--surface,#fff);color:var(--ink,#16202a);border:1px solid var(--line,#d2d8de);box-shadow:0 6px 24px rgba(0,0,0,.18);border-radius:8px;padding:10px 12px;font:14px var(--f-body,system-ui);display:flex;gap:10px;align-items:center;flex-wrap:wrap;max-width:calc(100% - 32px)";
    document.body.appendChild(bar);return bar}
  let hideT;function showSaved(path){const b=ensureBar();const name=String(path||"").split("/").pop();
    b.innerHTML="";const t=document.createElement("span");t.innerHTML="<b>Gespeichert:</b> ";t.appendChild(document.createTextNode(name));t.title=path;
    const o=document.createElement("button");o.textContent="Öffnen";o.className="btn sm";o.onclick=()=>window.RP_LOCAL.open("file",path);
    const f=document.createElement("button");f.textContent="Ordner zeigen";f.className="btn sm";f.onclick=()=>window.RP_LOCAL.open("file",String(path||"").replace(/\/[^/]*$/,""));
    const x=document.createElement("button");x.textContent="×";x.className="btn sm ghost";x.setAttribute("aria-label","Schließen");x.onclick=()=>{b.hidden=true};
    b.append(t,o,f,x);b.hidden=false;clearTimeout(hideT);hideT=setTimeout(()=>{b.hidden=true},12000)}
  function setBanner(msg){let el=document.getElementById("rp-down");if(!msg){if(el)el.remove();return}
    if(!el){el=document.createElement("div");el.id="rp-down";el.style.cssText="position:fixed;top:0;left:0;right:0;z-index:95;background:#c62626;color:#fff;padding:8px 16px;font:14px system-ui";document.body.appendChild(el)}el.textContent=msg}

  // ================= Linux-Funktionen in der Oberfläche =================
  let pollT=null,restoreArm=null;
  const status=()=>api("/api/lokal");

  function homeHtml(s){return (s.wiederhergestellt?`<div class="banner warn"><b>Datenbank wiederhergestellt:</b> Die Datenbank war beschädigt (z. B. nach einem Stromausfall) und wurde beim Start automatisch aus der Sicherung „${E(s.wiederhergestellt)}“ wiederhergestellt. Bitte die Eingaben seit dieser Sicherung prüfen. Die beschädigte Datei liegt als „db.json.defekt-…“ im Datenordner.</div>`:"")+homeHtml0(s)}
  function homeHtml0(s){const o=s.offsite;
    if(!o.enabled||!o.path)return `<div class="banner row" style="justify-content:space-between"><span><b>Zweitsicherung noch nicht eingerichtet.</b> Deine Daten liegen nur auf diesem Rechner – lege eine automatische Sicherung auf einen USB-Stick, eine externe Festplatte oder ein Netzlaufwerk an.</span><button class="btn sm primary" data-rp="gotoSettings">Einrichten</button></div>`;
    if(o.last_error)return `<div class="banner warn row" style="justify-content:space-between"><span><b>Zweitsicherung fehlgeschlagen:</b> ${E(o.last_error)}</span><button class="btn sm" data-rp="gotoSettings">Prüfen</button></div>`;
    if(o.pending&&ago(o.last_ok)>7)return `<div class="banner warn row" style="justify-content:space-between"><span><b>Seit ${o.last_ok?Math.floor(ago(o.last_ok))+" Tagen":"Einrichtung"} keine Zweitsicherung.</b> ${o.bereit?"Jetzt sichern?":"Sicherungslaufwerk anschließen – die Sicherung startet dann automatisch."}</span>${o.bereit?`<button class="btn sm" data-rp="offRun">Jetzt sichern</button>`:""}</div>`;
    return ""}

  function settingsHtml(s){const o=s.offsite,r=s.reminder;
    const state=o.running?`<span class="chip soon">Sicherung läuft …</span>`:o.last_error?`<span class="amp rot">Fehler</span>`:!o.enabled||!o.path?`<span class="chip">Aus</span>`:o.bereit?`<span class="amp gruen">Bereit</span>`:`<span class="chip soon">Laufwerk nicht angeschlossen</span>`;
    const drives=(o.laufwerke||[]).filter(d=>!o.path||!o.path.startsWith(d.path));
    return `
  <div class="card stack" id="rpBackupCard"><div class="row" style="justify-content:space-between"><h3>Zweitsicherung</h3>${state}</div>
   <p class="small muted prose">Legt täglich automatisch eine Komplettsicherung (Datenbank, PDFs, Fotos) in einem zweiten Ordner ab – am besten auf einem USB-Stick, einer externen Festplatte oder einem Netzlaufwerk. Gesichert wird nur, wenn sich etwas geändert hat; ältere Sicherungen werden aufgeräumt. Ist das Laufwerk nicht angeschlossen, wartet die App und sichert, sobald es wieder da ist.</p>
   <div class="stack small"><div><div class="label">Zielordner</div>${o.path?`<span class="mono" style="overflow-wrap:anywhere">${E(o.path)}</span>`:`<span class="muted">noch keiner gewählt</span>`}</div>
    <div class="grid small"><div><div class="label">Letzte Sicherung</div>${E(when(o.last_ok))}</div><div><div class="label">Datei</div><span class="mono small" style="overflow-wrap:anywhere">${E(o.last_file||"–")}</span></div></div></div>
   ${o.last_error?`<div class="banner warn"><b>Letzter Versuch fehlgeschlagen:</b> ${E(o.last_error)}</div>`:""}
   ${drives.length?`<div class="stack"><div class="label">Angeschlossene Laufwerke – antippen zum Übernehmen</div><div class="row">${drives.map(d=>`<button class="btn sm" data-rp="useDrive" data-path="${E(d.ziel)}" title="${E(d.ziel)}">Laufwerk „${E(d.name)}“${d.frei!=null?` <span class="muted">· ${E(gb(d.frei))}</span>`:""}</button>`).join("")}</div></div>`:""}
   <div class="row">${o.dialog?`<button class="btn" data-rp="choose">Ordner wählen …</button>`:""}<button class="btn steel" data-rp="offRun" ${o.running||!o.path?"disabled":""}>Jetzt sichern</button>
    <button class="btn ghost" data-rp="togglePath">Pfad von Hand eintragen</button></div>
   <div class="form-grid" id="rpPathRow" hidden><label class="field wide"><span>Zielordner</span><input type="text" id="rpOffPath" value="${E(o.path)}" placeholder="/media/benutzer/USB-STICK/Regalprüfung Sicherung"></label></div>
   <div class="row" id="rpPathSave" hidden><button class="btn" data-rp="savePath">Pfad übernehmen</button></div>
   <div class="row" style="justify-content:space-between;align-items:center">
    <label class="row small" style="gap:8px"><input type="checkbox" data-rpc="offEnabled" ${o.enabled?"checked":""} ${o.path?"":"disabled"}> Täglich automatisch sichern</label>
    <label class="row small" style="gap:8px">Aufbewahren <select data-rpc="offKeep" style="width:auto">${[7,14,30,60].map(n=>`<option value="${n}" ${+o.keep===n?"selected":""}>${n} Sicherungen</option>`).join("")}</select></label></div>
   <div class="banner small"><b>Datenschutz:</b> Die Sicherungen enthalten Kunden- und Prüfdaten. Nutze am besten einen verschlüsselten Stick bzw. eine verschlüsselte Festplatte – unter Linux Mint: Programm „Laufwerke“ › Datenträger formatieren › Typ „Verschlüsselt (LUKS)“. Auch der Laptop selbst sollte verschlüsselt sein (Festplattenverschlüsselung bei der Installation).</div></div>

  <div class="card stack"><div class="row" style="justify-content:space-between"><h3>Erinnerung an Prüftermine</h3>${r.enabled?`<span class="amp gruen">An</span>`:`<span class="chip">Aus</span>`}</div>
   <p class="small muted prose">Meldet sich einmal am Tag mit einer Systembenachrichtigung, wenn Prüfungen fällig sind (30 Tage vorher, überfällig oder noch nie geprüft) – bei der Anmeldung am Rechner und ab 8 Uhr, solange die App läuft.${r.notifySend?"":" <b>Hinweis:</b> notify-send fehlt (sudo apt install libnotify-bin)."}</p>
   <div class="row" style="justify-content:space-between"><label class="row small" style="gap:8px"><input type="checkbox" data-rpc="remEnabled" ${r.enabled?"checked":""}> Erinnerungen einschalten</label>
    <button class="btn sm" data-rp="remindNow">Jetzt prüfen und benachrichtigen</button></div></div>

  <div class="card stack"><h3>Lokale Daten</h3>
   <p class="small muted prose">Alle Daten liegen auf diesem Rechner. Die App legt täglich automatisch eine Sicherung der Datenbank an (60 Tage). Eine Komplettsicherung inklusive PDFs und Fotos landet als ZIP im Export-Ordner – zum Mitnehmen oder Archivieren.</p>
   <div class="stack small"><div><div class="label">Datenordner</div><span class="mono small" style="overflow-wrap:anywhere">${E(s.data)}</span></div><div><div class="label">Export-Ordner (PDF, CSV, Sicherungen)</div><span class="mono small" style="overflow-wrap:anywhere">${E(s.export)}</span></div><div><div class="label">Gespeicherte Dateien</div>${E(s.files)}</div></div>
   <div class="row"><button class="btn primary" data-rp="backup">Komplettsicherung (ZIP inkl. PDFs)</button><button class="btn" data-rp="open" data-w="export">Export-Ordner öffnen</button><button class="btn" data-rp="open" data-w="data">Datenordner öffnen</button></div>
   <div class="row"><label class="btn" style="align-self:flex-start">Sicherung wiederherstellen …<input type="file" id="rpRestoreIn" accept=".zip,application/zip" hidden></label><span class="small muted">Ersetzt die aktuellen Daten durch die Sicherung. Der bisherige Stand wird vorher automatisch gesichert.</span></div></div>`}

  async function mountSettings(){const host=document.getElementById("rpLocalHost");if(!host)return;
    try{const s=await status();if(!document.body.contains(host))return;host.innerHTML=settingsHtml(s);
      clearTimeout(pollT);if(s.offsite.running)pollT=setTimeout(()=>{if(document.getElementById("rpLocalHost"))mountSettings()},1500)}
    catch(e){host.innerHTML=`<div class="card empty">Einstellungen des Rechners nicht verfügbar (${E(e.message||e.code)}).</div>`}}
  async function mountHome(){const host=document.getElementById("rpHomeHost");if(!host)return;
    try{const s=await status();if(document.body.contains(host))host.innerHTML=homeHtml(s)}catch(e){}}

  document.addEventListener("click",async ev=>{const el=ev.target.closest("[data-rp]");if(!el)return;const a=el.dataset.rp;ev.preventDefault();
    try{
      switch(a){
      case"gotoSettings":{const b=document.querySelector('#nav [data-view="settings"]');if(b)b.click();setTimeout(()=>{const h=document.getElementById("rpBackupCard");if(h)h.scrollIntoView({block:"start"})},400);return}
      case"choose":{el.disabled=true;T("Ordner-Auswahl ist geöffnet …");const j=await post("/api/lokal/ordner-waehlen");el.disabled=false;if(j.path)T("Zielordner übernommen – automatische Sicherung ist eingeschaltet");return mountSettings()}
      case"useDrive":await post("/api/lokal/offsite",{path:el.dataset.path,enabled:true});T("Laufwerk als Ziel übernommen – automatische Sicherung ist eingeschaltet");return mountSettings();
      case"togglePath":{const r=document.getElementById("rpPathRow"),b=document.getElementById("rpPathSave");r.hidden=!r.hidden;b.hidden=r.hidden;if(!r.hidden)document.getElementById("rpOffPath").focus();return}
      case"savePath":{const v=(document.getElementById("rpOffPath")||{}).value||"";await post("/api/lokal/offsite",{path:v,enabled:!!v.trim()});T(v.trim()?"Zielordner übernommen":"Zielordner entfernt");return mountSettings()}
      case"offRun":{el.disabled=true;T("Zweitsicherung läuft …");const j=await post("/api/lokal/offsite/run");T(j.ok?"Zweitsicherung erstellt":"Nicht gesichert: "+(j.message||"Fehler"));mountHome();return mountSettings()}
      case"remindNow":await post("/api/lokal/remind-now");T("Benachrichtigung gesendet");return;
      case"backup":{const j=await post("/api/backup");showSaved(j.path);T("Komplettsicherung erstellt");return}
      case"open":return window.RP_LOCAL.open(el.dataset.w);}
    }catch(e){T((e&&e.message)||"Aktion fehlgeschlagen");el.disabled=false}});
  document.addEventListener("change",async ev=>{const el=ev.target;
    try{
      if(el.dataset.rpc==="offEnabled"){await post("/api/lokal/offsite",{enabled:el.checked});T(el.checked?"Tägliche Zweitsicherung eingeschaltet":"Tägliche Zweitsicherung ausgeschaltet");return mountSettings()}
      if(el.dataset.rpc==="offKeep"){await post("/api/lokal/offsite",{keep:+el.value});T("Gespeichert");return}
      if(el.dataset.rpc==="remEnabled"){await post("/api/lokal/reminder",{enabled:el.checked});T(el.checked?"Erinnerungen eingeschaltet":"Erinnerungen ausgeschaltet");return mountSettings()}
      if(el.id==="rpRestoreIn"){const f=el.files[0];el.value="";if(!f)return;
        if(restoreArm!==f.name+f.size){const v=await api("/api/restore?pruefen=1",{method:"POST",body:f});restoreArm=f.name+f.size;
          T(`Sicherung${v.erstellt?" vom "+v.erstellt:""}: ${v.anlagen} Anlagen, ${v.pruefungen} Prüfungen, ${v.dateien} Dateien. Sie ersetzt den aktuellen Stand – zum Einspielen dieselbe Datei erneut auswählen.`);return}
        restoreArm=null;await api("/api/restore",{method:"POST",body:f});version=-1;await refreshAll();T("Sicherung wiederhergestellt (der vorherige Stand wurde automatisch gesichert)");return}
    }catch(e){T((e&&e.message)||"Aktion fehlgeschlagen")}});

  window.RP_LOCAL={api,mail:(d)=>api("/api/mail",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(d)}),info:()=>api("/api/info"),open:(what,path)=>api("/api/open?what="+what+(path?"&path="+encodeURIComponent(path):""),{method:"POST"}),
    backup:async()=>{const j=await api("/api/backup",{method:"POST"});showSaved(j.path);return j},
    saveTo:async(ordner,filename,blob,leise)=>{const j=await api("/api/save?name="+encodeURIComponent(filename)+"&ordner="+encodeURIComponent(ordner)+"&ueberschreiben=1",{method:"POST",body:blob});if(!leise)showSaved(j.path);return j},
    openOrdner:rel=>api("/api/open?what=ordner&ordner="+encodeURIComponent(rel),{method:"POST"}),
    openHandbuch:()=>api("/api/open?what=handbuch",{method:"POST"}),
    restore:async file=>{await api("/api/restore",{method:"POST",body:file});version=-1;await refreshAll()},
    afterRender:v=>{if(v==="settings")mountSettings();else if(v==="home")mountHome()}};
})();
