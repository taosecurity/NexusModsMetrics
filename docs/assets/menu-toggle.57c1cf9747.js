/* Hide menu (2026-12-09)
   Lets the reader hide the left menu so the page gets the whole width, which helps wide tables. It adds a
   "Hide menu" button at the top of the menu (.toc) and, while the menu is hidden, a "Show menu" button at the
   top of <main>. Any other element on the page with a data-menu-toggle attribute also toggles it and shows
   "Hide menu" or "Show menu" to match. The choice is remembered in localStorage when the browser allows it, and
   the page works the same without it. Pages whose menu carries the same data-menu-key="name" share one choice, so
   hiding the menu lasts across a whole site; a menu without the attribute has a choice of its own (a folder's
   address and its index.html share it).
   At 860px and below the menu is a row of chips above the page, so the buttons are not shown there.

   Link it with <script src> at the end of <body>, after spy.js. Don't paste it inline: a Content Security Policy
   that blocks inline script, as every kit-built site's does, stops a pasted copy from running. It needs the
   "Hide menu" block of house.css.
   window.houseMenu.hide(), .show() and .toggle() let a page's own script change it. */
(function () {
  'use strict';
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
  function start() {
    var root = document.documentElement;
    var toc = document.querySelector('.layout > .toc') || document.querySelector('.toc');
    var main = document.querySelector('main');
    if (!toc || !main || window.houseMenu) return;
    var key = 'house-nomenu:' + (toc.getAttribute('data-menu-key') || location.pathname.replace(/\/index\.html$/, '/'));
    var hideBtn = button('Hide menu', 'menu-toggle');
    var showBtn = button('Show menu', 'menu-show');
    toc.insertBefore(hideBtn, toc.firstChild);
    main.insertBefore(showBtn, main.firstChild);
    var extra = [].slice.call(document.querySelectorAll('[data-menu-toggle]'));
    extra.forEach(function (b) { b.addEventListener('click', toggle); });

    function button(text, cls) {
      var b = document.createElement('button');
      b.type = 'button';
      b.className = cls;
      b.textContent = text;
      b.addEventListener('click', function () { toggle(); (root.classList.contains('nomenu') ? showBtn : hideBtn).focus(); });
      return b;
    }
    function apply(off) {
      root.classList.toggle('nomenu', off);
      extra.forEach(function (b) {
        b.textContent = off ? 'Show menu' : 'Hide menu';
        b.setAttribute('aria-pressed', off ? 'true' : 'false');
      });
      if (window.houseSpy && window.houseSpy.refresh) window.houseSpy.refresh();
    }
    function set(off) {
      apply(off);
      try { localStorage.setItem(key, off ? '1' : '0'); } catch (err) { /* storage blocked: the choice lasts until the page is closed */ }
    }
    function toggle() { set(!root.classList.contains('nomenu')); }

    function restore() {
      var saved = false;
      try { saved = localStorage.getItem(key) === '1'; } catch (err) { saved = false; }
      apply(saved);
    }
    restore();
    // Back and Forward can bring back a page as the reader left it, from before a choice made on a later page
    window.addEventListener('pageshow', function (e) { if (e.persisted) restore(); });
    window.houseMenu = { hide: function () { set(true); }, show: function () { set(false); }, toggle: toggle };
  }
})();
