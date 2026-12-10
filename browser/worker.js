const host="org.local.knowledge_sync";
let flushing=false;
async function hash(s) {
  const bytes=await crypto.subtle.digest("SHA-256",new TextEncoder().encode(s));
  return [...new Uint8Array(bytes)].map(i=>i.toString(16).padStart(2,"0")).join("");
}
async function badge(text,color) {
  await chrome.action.setBadgeBackgroundColor({color});
  await chrome.action.setBadgeText({text});
}
async function flush() {
  if (flushing) return;
  flushing=true;
  try {
    const local=chrome.storage.local;
    const keys=local.getKeys ? await local.getKeys() : Object.keys(await local.get(null));
    const queued=keys.filter(k=>k.startsWith("q:"));
    const items=Object.entries(await local.get(queued.slice(0,50)));
    items.sort((a,b)=>a[1].messages[0].at.localeCompare(b[1].messages[0].at));
    for (const [key,packet] of items.slice(0,50)) {
      const ack=await chrome.runtime.sendNativeMessage(host,packet);
      if (!ack?.ok) throw Error("local");
      // Write the receipt first. A restart between these steps is safe at the receiver.
      await chrome.storage.local.set({["s:"+key.slice(2)]:true});
      await chrome.storage.local.remove(key);
    }
    await badge(queued.length>50?"…":"","#386950");
  } catch {
    await badge("待传","#a25b16");
  } finally { flushing=false; }
}
chrome.runtime.onMessage.addListener((raw,sender,reply)=>{
  if (!sender.tab || sender.tab.incognito) return;
  const origin=new URL(sender.url).origin;
  const sources={"https://chatgpt.com":"ChatGPT","https://gemini.google.com":"Gemini"};
  if (sources[origin]!==raw.source || !raw.conversation_id) return;
  (async()=>{
    const items={};
    for (const m of raw.messages) {
      const id=m.id || "dom-"+await hash(m.role+"|"+m.anchor);
      const key=await hash(JSON.stringify([raw.source,raw.conversation_id,id,m.text]));
      const sent="s:"+key, queued="q:"+key;
      const prev=await chrome.storage.local.get([sent,queued]);
      if (!prev[sent]&&!prev[queued]) items[queued]={schema:1,source:raw.source,conversation_id:raw.conversation_id,
        title:raw.title,messages:[{id,role:m.role,text:m.text,at:m.at}]};
    }
    if (Object.keys(items).length) await chrome.storage.local.set(items);
    reply({ok:true});
    await flush();
  })().catch(()=>reply({ok:false}));
  return true;
});
function schedule() {chrome.alarms.create("retry",{periodInMinutes:5});}
chrome.runtime.onInstalled.addListener(schedule);
chrome.runtime.onStartup.addListener(()=>{schedule();flush();});
chrome.alarms.onAlarm.addListener(flush);
chrome.action.onClicked.addListener(flush);
