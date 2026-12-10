// Runs inside the shipped page, against real form controls in a disposable browser profile.
(() => {
  function check(ok, message) { if (!ok) throw new Error(message); }
  function selectAnswer(i) { document.querySelectorAll('#choices input')[i].click(); }
  function writeNote(text) {
    const input = document.getElementById('draft');
    input.value = text;
    input.dispatchEvent(new Event('input'));
  }
  try {
    check($('progressText').textContent === '已完成 0 / 7 课', 'initial progress');
    check($('next').disabled, 'no answer or draft');
    selectAnswer(1);
    check(!$('feedback').classList.contains('good') && $('feedback').textContent, 'wrong-answer feedback');
    selectAnswer(0);
    check($('next').disabled, 'require a draft');
    const note = '验证 <script> 标签作为普通笔记保存';
    writeNote(note);
    check($('example').disabled && !$('next').disabled, 'keep authored notes');
    $('next').click();
    $('client').value = 'Gemini CLI';
    $('client').dispatchEvent(new Event('change'));
    check($('tip').textContent.includes('gemini --resume'), 'tool-specific instruction');
    state = blank(); load(); render();
    check(state.page === 1 && state.client === 'Gemini CLI' && state.notes.scope === note, 'resume persisted work');
    go(6); selectAnswer(0); $('example').click(); $('next').click();
    check(state.page === 1, 'return to unfinished lesson');
    for (let i = 1; i < lessons.length; i++) {
      check(state.page === i, 'lesson order');
      for (const name of Object.keys(clients)) {
        $('client').value = name;
        $('client').dispatchEvent(new Event('change'));
        check($('tip').textContent.length > 10, 'missing tool hint');
      }
      if (lessons[i].key === 'build') {
        check(!$('bench').hidden, 'harness bench visible');
        for (const [kind, expected] of [['valid','登录失败 2 条'], ['duplicate','3 个有效编号'], ['missing','第 2 行缺编号'], ['empty','本周零条记录']]) {
          $('batch').value=kind; $('runSample').click();
          check($('trace').textContent.includes(expected), 'harness sample ' + kind);
        }
      }
      selectAnswer(lessons[i].correct);
      if (!$('draft').value) $('example').click();
      $('next').click();
    }
    check(!$('summary').hidden && $('result').textContent.includes(note), 'final handoff');
    check($('result').childElementCount === 0, 'notes are plain text');
    let downloaded = '';
    const originalClick = HTMLAnchorElement.prototype.click;
    try {
      HTMLAnchorElement.prototype.click = function () { downloaded = this.download; };
      $('download').click();
    } finally { HTMLAnchorElement.prototype.click = originalClick; }
    check(downloaded.endsWith('.md'), 'Markdown download');
    $('back').click(); writeNote(' ');
    check($('next').disabled && !allDone(), 'editing invalidates completion');
    localStorage.setItem(storageKey, 'broken json'); state = blank(); load(); render();
    check(state.page === 0 && $('storage').textContent, 'damaged progress remains usable');
    document.documentElement.dataset.courseTest = 'passed';
    return 'PASS';
  } catch (err) {
    document.documentElement.dataset.courseTest = 'failed';
    return String(err);
  }
})();
