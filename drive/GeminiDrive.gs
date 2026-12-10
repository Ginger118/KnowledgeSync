// Add this file to a private Google Apps Script project, then run install once.
const folderName = "Gemini-Feishu-Inbox";
function getInbox() {
  const folders = DriveApp.getFoldersByName(folderName);
  if (!folders.hasNext()) throw new Error("找不到指定的 Drive 收件箱");
  const folder = folders.next();
  if (folders.hasNext()) throw new Error("存在重名收件箱，请改用 DriveApp.getFolderById 指定位置");
  return folder;
}
function syncGeminiDocs() {
  const lock = LockService.getScriptLock();
  if (!lock.tryLock(1000)) return;
  try {
    const folder = getInbox();
    const files = folder.getFilesByType(MimeType.GOOGLE_DOCS);
    while (files.hasNext()) {
      const file = files.next();
      const output = "gemini-drive-" + file.getId() + ".kbsync.json";
      const matches = folder.getFilesByName(output);
      const target = matches.hasNext() ? matches.next() : null;
      if (matches.hasNext()) throw new Error("重复的导出文件："+output);
      if (target && target.getLastUpdated() >= file.getLastUpdated()) continue;
      const doc = DocumentApp.openById(file.getId());
      const tabs = [];
      function collect(tab) {
        tabs.push(tab.asDocumentTab().getBody().getText());
        tab.getChildTabs().forEach(collect);
      }
      doc.getTabs().forEach(collect);
      const body = tabs.join("\n\n").trim();
      if (!body) continue;
      const packet = {schema:1,source:"Gemini",conversation_id:"drive-"+file.getId(),title:file.getName(),
        messages:[{id:"document",role:"assistant",at:file.getLastUpdated().toISOString(),text:body}]};
      const text=JSON.stringify(packet);
      if (target) target.setContent(text);
      else folder.createFile(output,text,MimeType.PLAIN_TEXT);
    }
  } finally {
    lock.releaseLock();
  }
}
function install() {
  syncGeminiDocs();
  if (!ScriptApp.getProjectTriggers().some(t=>t.getHandlerFunction()==="syncGeminiDocs")) {
    ScriptApp.newTrigger("syncGeminiDocs").timeBased().everyMinutes(15).create();
  }
}
