"use strict";
/* The Chat tab: say it or send a photo, and it is taken. Always.
   A message goes into this phone's own box first (IndexedDB), shows at once, and leaves when there is internet. No red,
   no "could not send". The server sorts it, saves the records and answers (secretary/src/chat.js). */
window.Chat=(()=>{
  const CH=[["all","All"],["body","Body"],["food","Food"],["money","Money"],["build","Build"]];
  const HINT={all:"Say anything. I'll sort it.",body:"37.5, or 8000 steps",food:"What did you eat?",money:"Coffee 600 yen cash",build:"What should I build?"};
  const QUICK={all:[["How is today?","今日どんな感じ？",1]],body:[["Temperature","体温 "],["Weight","体重 "],["Steps","歩数 "],["Sleep","寝たのは"]],
    food:[["Breakfast","朝ごはん："],["Lunch","昼ごはん："],["Dinner","夜ごはん："],["Snack","間食："]],money:[["Cash","現金で "],["Card","カードで "],["This month?","今月いくら使った？",1]],
    build:[["I want…","こういうの作ってほしい："]]};
  const ASK={sleep:["Sleep last night?","昨日の夜は "],steps:["Steps yesterday?","昨日の歩数 "],food:["Food yesterday?","昨日食べたもの："]};
  const NAME={temperature:"Temperature",body:"Body",sleep:"Sleep",steps:"Steps",workout:"Workout",glucose:"Blood glucose",study:"Study",meal_photo:"Meal",receipt:"Spent"};
  const UNIT={temp_c:["","°C"],weight_kg:["","kg"],body_fat_pct:["Body fat","%"],steps:["","steps"],distance_km:["Distance","km"],total_min:["","min"],energy_kcal:["","kcal"],protein_g:["Protein","g"],fat_g:["Fat","g"],carb_g:["Carbs","g"],
    calcium_mg:["Calcium","mg"],magnesium_mg:["Magnesium","mg"],iron_mg:["Iron","mg"],zinc_mg:["Zinc","mg"],vitamin_a_ug:["Vitamin A","µg"],vitamin_d_ug:["Vitamin D","µg"],vitamin_b1_mg:["Vitamin B1","mg"],vitamin_b2_mg:["Vitamin B2","mg"],
    vitamin_b6_mg:["Vitamin B6","mg"],vitamin_c_mg:["Vitamin C","mg"],fiber_g:["Fiber","g"],saturated_fat_g:["Saturated fat","g"],salt_g:["Salt","g"],bedtime:["Bed",""],wake_time:["Up",""],minutes:["","min"],glucose_avg:["Average","mg/dL"]};
  const MAIN={temperature:"temp_c",body:"weight_kg",sleep:"total_min",steps:"steps",meal_photo:"energy_kcal",study:"minutes",glucose:"glucose_avg",workout:"workout_sets"};
  const C={ch:localStorage.getItem("chat-ch")||"all",msgs:new Map(),recs:new Map(),jobs:new Map(),up:0,mac:true,missing:[],q:[],loaded:false,older:true,open:new Set(),pics:new Map(),busy:false,draft:null};
  if(!CH.some(c=>c[0]===C.ch))C.ch="all";

  /* ----- the phone's box: messages not taken yet, photos and all. Without IndexedDB they live as long as the page. */
  const idb=new Promise(res=>{try{const r=indexedDB.open("sec-chat",1);r.onupgradeneeded=()=>{r.result.createObjectStore("q",{keyPath:"id"});r.result.createObjectStore("kv")};r.onsuccess=()=>res(r.result);r.onerror=()=>res(null)}catch(e){res(null)}});
  const tx=async(s,mode,fn)=>{const d=await idb;if(!d)return null;return new Promise((res,rej)=>{const t=d.transaction(s,mode),r=fn(t.objectStore(s));t.oncomplete=()=>res(r&&r.result);t.onerror=t.onabort=()=>rej(t.error)})};
  const boxPut=m=>tx("q","readwrite",s=>s.put(m)).catch(()=>{}),boxDel=id=>tx("q","readwrite",s=>s.delete(id)).catch(()=>{}),boxAll=()=>tx("q","readonly",s=>s.getAll()).then(x=>x||[]).catch(()=>[]);
  const keep=()=>tx("kv","readwrite",s=>s.put({msgs:[...C.msgs.values()].sort((a,b)=>a.at-b.at).slice(-150),recs:[...C.recs.values()].slice(-300),jobs:[...C.jobs.values()].slice(-50)},"last")).catch(()=>{});

  const ready=(async()=>{const [q,last]=await Promise.all([boxAll(),tx("kv","readonly",s=>s.get("last")).catch(()=>null)]);
    C.q=[...q,...C.q].sort((a,b)=>a.at-b.at);if(last){last.msgs.forEach(m=>C.msgs.set(m.id,m));last.recs.forEach(r=>C.recs.set(r.id,r));(last.jobs||[]).forEach(j=>C.jobs.set(j.id,j))}})();

  function take(d){(d.msgs||[]).forEach(m=>C.msgs.set(m.id,m));(d.recs||[]).forEach(r=>C.recs.set(r.id,r));(d.jobs||[]).forEach(j=>C.jobs.set(j.id,j));if(d.up>C.up)C.up=d.up;if("mac" in d)C.mac=d.mac;if(d.missing)C.missing=d.missing}
  const sig=()=>C.up+"|"+C.msgs.size+"|"+C.q.length+"|"+C.ch+"|"+C.mac+"|"+C.online+"|"+[...C.jobs.values()].map(j=>j.state).join();
  async function pull(){
    if(!KEY||C.busy)return;C.busy=true;
    try{const first=!C.loaded,d=await api("GET","/api/chat/"+(first?0:C.up));const before=sig();take(d);C.loaded=true;C.online=true;if(sig()!==before||first){keep();draw()}}
    catch(e){if(C.online!==false){C.online=false;draw()}}finally{C.busy=false}
  }
  /* send what waits, oldest first. Anything that fails just stays in the box. */
  let sending=false;
  async function flush(){
    if(sending||!KEY)return;sending=true;
    try{await ready;while(C.q.length){const m=C.q[0];
      try{await api("POST","/api/chat/send",m)}catch(e){if(/too large|Nothing to send/.test(e.message)){m.stuck=true}else{C.online=false;break}}
      C.q.shift();await boxDel(m.id);
      if(m.stuck){C.msgs.set(m.id,{id:m.id,ch:m.ch,role:"me",text:m.text||"(photo)",state:"done",at:m.at,up:0,data:{}});C.msgs.set(m.id+"r",{id:m.id+"r",ch:m.ch,role:"sec",text:"この写真は大きすぎました。スクリーンショットにして送ってみてください。",state:"done",at:m.at+1,up:0,data:{}})}
      else if(!C.msgs.has(m.id))C.msgs.set(m.id,{id:m.id,ch:m.ch,role:"me",text:m.text,photo:!!m.photo,state:"new",at:m.at,up:0,data:{}});
      if(m.photo)C.pics.set(m.id,`data:${m.photo.mime};base64,${m.photo.data}`);
      C.online=true;await pull()}}
    finally{sending=false;draw()}
  }
  const id=()=>Date.now().toString(36)+[...crypto.getRandomValues(new Uint8Array(6))].map(b=>b.toString(36)).join("").slice(0,8);
  async function post(text,photo){
    const m={id:id(),ch:C.ch,text,at:Date.now(),tz:-new Date().getTimezoneOffset(),...(photo?{photo}:{})};
    C.q.push(m);draw(true);await boxPut(m);flush();
  }
  /* a photo becomes a JPEG of at most 1400 px. Drawing it again also leaves the place it was taken behind. */
  async function shrink(f){
    const u=URL.createObjectURL(f);try{const im=await new Promise((ok,no)=>{const i=new Image();i.onload=()=>ok(i);i.onerror=()=>no(new Error("x"));i.src=u});
      for(const [side,q] of [[1400,.82],[1100,.75],[800,.7]]){const k=Math.min(1,side/Math.max(im.naturalWidth,im.naturalHeight)),c=document.createElement("canvas");c.width=Math.max(1,Math.round(im.naturalWidth*k));c.height=Math.max(1,Math.round(im.naturalHeight*k));
        const g=c.getContext("2d");g.fillStyle="#fff";g.fillRect(0,0,c.width,c.height);g.drawImage(im,0,0,c.width,c.height);const d=c.toDataURL("image/jpeg",q).split(",")[1];if(d.length<1400000)return {mime:"image/jpeg",data:d}}
      return null}catch(e){return null}finally{URL.revokeObjectURL(u)}
  }

  /* ----- drawing */
  const num=v=>typeof v==="number"?(Math.round(v*100)/100).toLocaleString("en-US"):v;
  const hmin=m=>m>=60?Math.floor(m/60)+"h"+(m%60?" "+Math.round(m%60)+"m":""):Math.round(m)+"m";
  const fmt=(k,v)=>k==="total_min"||k==="minutes"?hmin(v):num(v)+(UNIT[k]&&UNIT[k][1]?(UNIT[k][1].length>2?" ":"")+UNIT[k][1]:"");
  const day=iso=>{const t=dayStr();return iso===t?"Today":iso===dayStr(addDays(-1))?"Yesterday":new Date(iso+"T12:00").toLocaleDateString("en-US",{month:"short",day:"numeric"})};
  const nice=k=>(UNIT[k]&&UNIT[k][0])||k.replace(/_(min|kg|pct|kcal|g|mg|ug|km)$/,"").replace(/_/g," ").replace(/^./,c=>c.toUpperCase());
  function recCard(r){
    const k=MAIN[r.kind],v=r.values||{},big=r.kind==="receipt"?`${num(v.amount)} ${esc(v.currency)}`:v[k]!==undefined?fmt(k,v[k]):"";
    const sub=[day(r.date)+(r.time?" "+r.time:""),r.kind==="receipt"&&v.currency!=="USD"&&v.usd!==undefined?"$"+num(v.usd):"",r.kind==="receipt"?v.category:"",r.pay,r.est?"estimate":""].filter(Boolean).join(" · ");
    const rest=Object.keys(v).filter(x=>x!==k&&!["amount","currency","usd","category"].includes(x)),open=C.open.has(r.id);
    const more=rest.length||(r.items||[]).length>0;
    return `<div class="cr${r.deleted?" gone":""}"><div class="row"><span class="cr-n">${esc(NAME[r.kind]||r.kind)}</span><b class="cr-v">${big}</b></div>${r.label?`<div>${esc(r.label)}</div>`:""}<div class="sub">${esc(sub)}</div>
      ${more&&!r.deleted?`<button class="lk" data-more="${esc(r.id)}" aria-expanded="${open}">${open?"Less":"Details"}</button>`:""}
      ${open&&!r.deleted?`<div class="cr-d">${(r.items||[]).map(i=>`<div>${esc(i)}</div>`).join("")}${rest.map(x=>`<div class="kv"><span>${esc(nice(x))}</span><span>${esc(fmt(x,v[x]))}</span></div>`).join("")}</div>`:""}</div>`}
  /* the day's food against the targets: how much is left, never a warning */
  function foodBars(f){
    if(!f)return"";const s=f.sum||{},t=f.targets||{};
    return `<div class="cr"><div class="sub">${esc(day(f.date))} so far</div>${["energy_kcal","protein_g","fat_g","carb_g","salt_g"].filter(k=>s[k]!==undefined).map(k=>{const g=t[k]&&t[k][0];
      return `<div class="kv"><span>${k==="energy_kcal"?"Energy":nice(k)}</span><span>${esc(fmt(k,s[k]))}${g?` of ${num(g)}`:""}</span></div>${g?`<div class="bar"><i style="width:${Math.min(100,Math.round(100*s[k]/g))}%"></i></div>`:""}`}).join("")}</div>`}
  const JOB={waiting:()=>C.mac?"Starting on your Mac…":"Waiting for your Mac. It starts by itself.",queued:()=>"On your Mac. It starts in a minute.",started:()=>"Started on your Mac",failed:()=>"Did not start. Ask me again.",no:()=>"Not now"};
  function planCard(d){const j=C.jobs.get(d.job)||{state:"draft"};
    return `<div class="cr plan"><b>${esc(d.plan.title)}</b><div class="pl">${esc(d.plan.plan)}</div>${j.state==="draft"||j.state==="no"?`<div class="grid2"><button class="btn primary small" data-ok="${esc(d.job)}">OK, build it</button><button class="btn small" data-chg>Change it</button></div>`:`<div class="sub">${JOB[j.state]?JOB[j.state]():""}</div>`}</div>`}
  const pic=m=>m.photo?(C.pics.has(m.id)?`<img class="ph" src="${C.pics.get(m.id)}" alt="Your photo">`:`<button class="ph load" data-pic="${esc(m.id)}">Photo</button>`):"";
  function bubble(m){
    const d=m.data||{};if(m.role==="me")return `<div class="cm mine">${pic(m)}${m.text?`<p>${esc(m.text)}</p>`:""}</div>${["new","thinking"].includes(m.state)?`<div class="cm sec"><p class="dots" aria-label="Reading"><i></i><i></i><i></i></p></div>`:m.state==="waiting"?`<div class="cm sec"><p>受け取りました。あとで読んで保存します。</p></div>`:""}`;
    const recs=(d.recs||[]).map(x=>C.recs.get(x)).filter(Boolean);
    return `<div class="cm sec">${m.text?`<p>${esc(m.text)}</p>`:""}${recs.map(recCard).join("")}${d.undone?"":foodBars(d.food)}${d.month&&!d.undone?`<div class="sub">Receipts this month: $${num(d.month.usd)}</div>`:""}
      ${(d.tasks||[]).map(t=>`<span class="chip">+ ${esc(t)}</span>`).join("")}${d.plan?planCard(d):""}
      ${recs.length?`<button class="lk" data-undo="${esc(m.id)}" data-on="${d.undone?0:1}">${d.undone?"Put it back":"Undo"}</button>`:""}</div>`}
  const here=x=>C.ch==="all"||x.ch===C.ch;
  function list(){
    let last="",html="";const q=C.q.filter(here).map(m=>({...m,role:"me",q:true}));
    const ms=[...C.msgs.values()].filter(m=>here(m)&&!C.q.some(x=>x.id===m.id)).concat(q).sort((a,b)=>a.at-b.at);
    for(const m of ms){const dd=dayStr(new Date(m.at));if(dd!==last){last=dd;html+=`<div class="dayl">${esc(day(dd))}</div>`}
      if(m.q){if(m.photo&&!C.pics.has(m.id))C.pics.set(m.id,`data:${m.photo.mime};base64,${m.photo.data}`);html+=`<div class="cm mine">${pic({id:m.id,photo:!!m.photo})}${m.text?`<p>${esc(m.text)}</p>`:""}</div>`+(C.online===false||!navigator.onLine?`<div class="cm sec"><p>分かりました。ネットにつながったら、自動で保存します。</p></div>`:`<div class="cm sec"><p class="dots" aria-label="Sending"><i></i><i></i><i></i></p></div>`)}
      else html+=bubble(m)}
    return html||`<div class="cm sec"><p>${{all:"何でも送ってください。体温、食べたもの、使ったお金、作ってほしいもの。写真でも大丈夫です。",body:"体温、体重、歩数、睡眠。数字だけでも大丈夫です。",food:"食べたものを書くか、写真を送ってください。カロリーは私が見積もります。",money:"レシートの写真か「コーヒー 600円 現金」のように送ってください。",build:"作ってほしいものを話してください。先に計画を書くので、OK をもらってから作ります。"}[C.ch]}</p></div>`}
  let shown="";
  function draw(down){
    const el=$("#chat");if(!el||S.tab!=="chat")return;if(!KEY){el.innerHTML=noKey();return}
    if(!$("#cIn")){
      el.innerHTML=`<div class="chd"><div class="seg" role="group" aria-label="Channel">${CH.map(([k,l])=>`<button data-ch="${k}">${l}</button>`).join("")}</div></div><div id="cMore"></div><div id="cList" aria-live="polite"></div>
        <form id="cF"><div class="qk" id="cQ"></div><div class="row"><button type="button" class="btn" id="cPic" aria-label="Send a photo"><svg aria-hidden="true"><use href="#i-cam"/></svg></button><input type="file" id="cFile" accept="image/*" multiple hidden>
        <textarea id="cIn" rows="1" autocomplete="off" aria-label="Message"></textarea><button class="btn primary" aria-label="Send"><svg aria-hidden="true"><use href="#i-send"/></svg></button></div></form>`;
      const inp=$("#cIn"),size=()=>{inp.style.height="auto";inp.style.height=Math.min(140,inp.scrollHeight)+"px"};
      inp.value=localStorage.getItem("chat-draft")||"";inp.oninput=()=>{size();localStorage.setItem("chat-draft",inp.value)};
      const go1=()=>{const v=inp.value.trim();if(!v)return;inp.value="";localStorage.removeItem("chat-draft");size();post(v)};
      $("#cF").onsubmit=e=>{e.preventDefault();go1()};
      // Enter sends with a real keyboard or a keypad; a Japanese conversion's Enter does not
      inp.onkeydown=e=>{if(e.key==="Enter"&&!e.shiftKey&&!e.isComposing&&e.keyCode!==229&&!matchMedia("(pointer:coarse) and (min-width:301px)").matches){e.preventDefault();go1()}};
      $("#cPic").onclick=()=>$("#cFile").click();
      $("#cFile").onchange=async e=>{const fs=[...e.target.files];e.target.value="";const words=inp.value.trim();inp.value="";localStorage.removeItem("chat-draft");
        for(let i=0;i<fs.length;i++){const p=await shrink(fs[i]);if(p)await post(i?"":words,p);else toast("That picture can't be opened here. A screenshot of it works.")}};
      el.addEventListener("click",click);shown="";down=true}
    el.querySelectorAll("[data-ch]").forEach(b=>b.setAttribute("aria-pressed",String(b.dataset.ch===C.ch)));
    $("#cIn").placeholder=innerWidth<=300?"Say it":HINT[C.ch];
    $("#cQ").innerHTML=[...(C.ch==="all"?QUICK.all:[]),...(C.ch==="all"||C.ch==="body"?C.missing.filter(k=>C.ch==="all"||k!=="food").map(k=>[...ASK[k]]):[]),...(C.ch==="all"?[]:QUICK[C.ch])].slice(0,5).map(([l,t,s])=>`<button type="button" class="qkb" data-q="${esc(t)}"${s?" data-send":""}>${esc(l)}</button>`).join("");
    $("#cMore").innerHTML=C.loaded&&C.older&&C.msgs.size>=80?`<button class="btn small" data-older>Earlier</button>`:"";
    const html=list();if(html===shown&&!down)return;
    const near=el.scrollHeight-el.scrollTop-el.clientHeight<160;shown=html;$("#cList").innerHTML=html;
    if(down||near){el.scrollTop=el.scrollHeight;el.querySelectorAll("img.ph").forEach(i=>{if(!i.complete)i.onload=()=>{el.scrollTop=el.scrollHeight}})}
  }
  async function click(e){
    const b=e.target.closest("button");if(!b)return;const d=b.dataset;
    if(d.ch){C.ch=d.ch;localStorage.setItem("chat-ch",d.ch);return draw(true)}
    if(d.q!==undefined){if("send" in d)return post(d.q);const i=$("#cIn");i.value=d.q;i.focus();i.setSelectionRange(d.q.length,d.q.length);return}
    if(d.more){C.open.has(d.more)?C.open.delete(d.more):C.open.add(d.more);return draw()}
    if("chg" in d){const i=$("#cIn");if(C.ch!=="build"&&C.ch!=="all")C.ch="build";i.value="この計画を変えて：";i.focus();return}
    if(d.pic){b.textContent="Loading…";try{const p=await api("GET","/api/chat/photo/"+d.pic);C.pics.set(d.pic,`data:${p.mime};base64,${p.data}`)}catch(x){b.textContent="Photo";toast("The photo opens when you are online.")}return draw()}
    if("older" in d){const t=Math.min(...[...C.msgs.values()].map(m=>m.at));b.disabled=true;try{const r=await api("GET","/api/chat/before/"+t);if(r.msgs.length<80)C.older=false;take(r);const el=$("#chat"),h=el.scrollHeight;draw();el.scrollTop=el.scrollHeight-h}catch(x){b.disabled=false;toast("Earlier messages open when you are online.")}return}
    if(d.undo||d.ok){b.disabled=true;try{await (d.undo?api("POST","/api/chat/undo",{id:d.undo,on:d.on==="1"}):api("POST","/api/chat/job",{id:d.ok,ok:true}));await pull()}catch(x){toast("This one needs the internet. Try it when you are online.")}b.disabled=false}
  }
  function show(){ready.then(()=>{draw(true);pull();flush()})}
  setInterval(()=>{if(document.hidden)return;if(C.q.length)flush();if(S.tab==="chat"&&(Date.now()-(C.last||0)>(pending()?1500:6000))){C.last=Date.now();pull()}},1500);
  const pending=()=>[...C.msgs.values()].some(m=>m.role==="me"&&["new","thinking"].includes(m.state));
  addEventListener("online",()=>{C.online=true;draw();flush()});addEventListener("offline",()=>{C.online=false;draw()});
  ready.then(()=>{if(C.q.length)flush()});
  return {show,flush};
})();
if(S.tab==="chat")Chat.show();
