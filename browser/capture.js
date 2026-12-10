// Only archive text which the signed-in user has opened in a named conversation.
(() => {
  let timer, currentPath = "", previousSignature = "", lastSignature = "";
  let handoffPath = "";
  let lastRows = new WeakMap();
  const read = node => (node?.innerText || "").trim();

  function capture() {
    if (chrome.extension?.inIncognitoContext) return;
    const url = new URL(location.href);
    if (document.visibilityState !== "visible" || url.searchParams.has("temporary-chat")) return;
    const chat = url.hostname === "chatgpt.com";
    const match = url.pathname.match(chat ? /(?:^|\/)c\/([\w-]+)\/?$/ : /\/app\/([\w-]+)\/?$/);
    if (!match) return;
    if (currentPath !== url.pathname) {
      previousSignature = lastSignature;
      currentPath = url.pathname;
      lastSignature = "";
      lastRows = new WeakMap();
    }
    if (document.querySelector('[data-testid="stop-button"], button[aria-label*="Stop generating"], button[aria-label*="停止生成"], .stop-button[aria-label]')) return;
    const items = [];
    if (chat) {
      for (const node of document.querySelectorAll('[data-message-author-role][data-message-id]')) {
        const role = node.dataset.messageAuthorRole;
        if (!["user","assistant"].includes(role)) continue;
        const elements = node.querySelectorAll(role === "user" ? ".whitespace-pre-wrap" : ".markdown");
        const text = Array.from(elements).map(read).filter(Boolean).join("\n\n");
        if (text) items.push({node,id:node.dataset.messageId,role,text});
      }
    } else {
      for (const turn of document.querySelectorAll("user-query, model-response")) {
        const user = turn.tagName.toLowerCase() === "user-query";
        const element = turn.querySelector(user ? ".query-text, .user-query-bubble-with-background" : "message-content .markdown, message-content");
        const text = read(element);
        if (!text) continue;
        const container = turn.closest("[data-turn-id], .conversation-container");
        const stable = turn.getAttribute("data-message-id") || turn.id || container?.getAttribute("data-turn-id") || container?.id;
        items.push({node:turn,id:stable ? (user ? "u-" : "a-")+stable : "",role:user ? "user":"assistant",text});
      }
    }
    if (items.some(m => m.role === "user" && /^\[KnowledgeSync collaboration [a-f0-9]{12}\]/.test(m.text))) {
      handoffPath = url.pathname;
    }
    if (!items.length || handoffPath === url.pathname) return;
    const signature = items.map(m => m.id+"|"+m.text).join("\u0000");
    if (signature===previousSignature || signature===lastSignature) return;
    const title=document.title.replace(/\s*[-–|]\s*(ChatGPT|Google Gemini)\s*$/i,"").slice(0,150);
    // When Gemini hasn't supplied a turn ID, anchor it to the question and its occurrence.
    const occurrences = new Map();
    let anchor = "";
    const changes = [];
    for (const entry of items) {
      if (entry.role==="user") {
        const n=(occurrences.get(entry.text)||0)+1;
        occurrences.set(entry.text,n);
        anchor=entry.text+"#"+n;
      }
      if (!entry.id && !anchor) continue;
      if (lastRows.get(entry.node)===entry.text) continue;
      changes.push({id:entry.id,anchor:entry.id ? "" : anchor,role:entry.role,text:entry.text,at:new Date().toISOString()});
    }
    if (!changes.length) return;
    const page=currentPath;
    chrome.runtime.sendMessage({source:chat?"ChatGPT":"Gemini",conversation_id:match[1],title,messages:changes})
      .then(response => {
        if (response?.ok && currentPath===page) {
          lastSignature=signature;
          for (const e of items) lastRows.set(e.node,e.text);
        }
      }).catch(()=>{});
  }
  function queue() {
    clearTimeout(timer);
    timer=setTimeout(capture,2500);
  }
  new MutationObserver(queue).observe(document.documentElement,{childList:true,subtree:true,characterData:true});
  document.addEventListener("visibilitychange",queue);
  setInterval(capture,30000);
  queue();
})();
