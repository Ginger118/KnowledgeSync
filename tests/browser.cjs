const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const webcrypto = require("node:crypto").webcrypto;
const source = name => fs.readFileSync(path.join(__dirname,"..","browser",name),"utf8");
const delay = () => new Promise(f => setImmediate(f));

async function capture(site) {
  let sample, message;
  const chat=site==="chatgpt.com";
  const nodes=["问题","答案"].map((text,i)=>({
    dataset:{messageAuthorRole:i?"assistant":"user",messageId:"id"+i},
    tagName:i?"MODEL-RESPONSE":"USER-QUERY",id:"id"+i,
    querySelectorAll:()=>[{innerText:text}],querySelector:()=>({innerText:text}),
    closest:()=>null,getAttribute:()=>null
  }));
  const el={documentElement:{},visibilityState:"visible",title:"例子",querySelector:()=>null,
    querySelectorAll:()=>nodes,addEventListener:()=>{}};
  const url=new URL("https://"+site+(chat?"/c/abc":"/app/abc"));
  const env={URL,document:el,location:url,MutationObserver:class {observe(){}},clearTimeout:()=>{},
    setInterval:f=>{sample=f;},setTimeout:()=>1,chrome:{extension:{inIncognitoContext:false},runtime:{
      sendMessage:async p=>{message=p;return {ok:true};}}}};
  vm.runInNewContext(source("capture.js"),env);
  sample(); await delay();
  assert.deepEqual(Array.from(message.messages,m=>m.text),["问题","答案"]);
  assert.equal(message.source,chat?"ChatGPT":"Gemini");
  message=null;sample();await delay();assert.equal(message,null);
  const marker="[KnowledgeSync collaboration abcdef123456] example";
  nodes[0].querySelector=()=>({innerText:marker});
  nodes[0].querySelectorAll=()=>[{innerText:marker}];
  sample();await delay();assert.equal(message,null);
  return {source:chat?"ChatGPT":"Gemini",conversation_id:"abc",title:"例子",
    messages:[{id:"id1",text:"答案",role:"assistant",at:new Date().toISOString()}]};
}

async function worker(packet) {
  const db={},delivered=[];
  let receive,alarm,online=false;
  const storage={get:async k=>k===null?{...db}:Object.fromEntries(k.filter(s=>s in db).map(s=>[s,db[s]])),
    set:async obj=>Object.assign(db,obj),remove:async k=>{delete db[k];}};
  const env={URL,crypto:webcrypto,TextEncoder,chrome:{storage:{local:storage},action:{setBadgeBackgroundColor:async()=>{},setBadgeText:async()=>{},onClicked:{addListener:()=>{}}},
    alarms:{create:()=>{},onAlarm:{addListener:f=>alarm=f}},runtime:{onInstalled:{addListener:()=>{}},onStartup:{addListener:()=>{}},
      sendNativeMessage:async(h,p)=>{if(!online)throw Error("offline");delivered.push(p);return {ok:true};},
      onMessage:{addListener:f=>receive=f}}}};
  vm.runInNewContext(source("worker.js"),env);
  const emit=()=>new Promise(res=>receive(packet,{url:"https://chatgpt.com/c/abc",tab:{incognito:false}},res));
  assert.equal((await emit()).ok,true);
  await delay();
  assert.equal(Object.keys(db).filter(s=>s.startsWith("q:")).length,1);
  online=true;await alarm();await emit();await delay();
  assert.equal(delivered.length,1);
  assert.equal(Object.keys(db).filter(s=>s.startsWith("q:")).length,0);
}
(async()=>{await worker(await capture("chatgpt.com"));await capture("gemini.google.com");
 console.log("PASS ChatGPT/Gemini DOM fixtures; browser offline queue and replay");})().catch(e=>{console.error(e);process.exitCode=1;});
