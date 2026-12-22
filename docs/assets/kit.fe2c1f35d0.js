// The Copy buttons on the command blocks that Markdown code fences make (.cmd .copy). When the browser has no
// clipboard access or refuses the write, the button selects the command's text instead, so Ctrl+C copies it.
(function () {
  [].forEach.call(document.querySelectorAll('.cmd .copy'), function (b) {
    var timer;
    b.addEventListener('click', function () {
      var pre = b.closest('.cmd').querySelector('pre');
      var code = pre.innerText;
      function done(ok) {
        if (!ok) window.getSelection().selectAllChildren(pre);
        b.textContent = ok ? 'Copied' : 'Press Ctrl+C';
        clearTimeout(timer);   // a second click starts the 1.8 seconds again
        timer = setTimeout(function () { b.textContent = 'Copy'; }, 1800);
      }
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(code).then(function () { done(true); }, function () { done(false); });
      } else { done(false); }
    });
  });
})();
