/* Menu highlight (2026-11-29)
   Lights the menu link of the section in view. It is the same script on every Richard Presents page. Link it
   with <script src> at the end of <body>. Don't paste it inline: a Content Security Policy that blocks inline
   script, as this site's does, stops a pasted copy from running. It has no dependencies and changes
   nothing but the links' "active" class and aria-current, and --bar-h on the page (below).

   Settings, as attributes on the menu element (all optional):
     data-spy="a.sec"      which links inside the menu take part (default: every a[href^="#"]). A page can use
                           a.sec so the indented card links never light up.
     data-spy-line="100"   how far from the top of the window, in px, a section's top must reach to count as
                           "in view" (default 100), or the section's scroll-margin-top plus 40 when that is more,
                           so a menu click always lights the section it jumped to.
   The menu element is the first element with a data-spy attribute, or else the first .toc.

   A sticky search bar marked data-sticky-bar gets its height measured into the CSS variable --bar-h, and house.css
   uses it so a jump to a section stops below the bar.

   window.houseSpy.refresh() asks for a fresh check. The script already rechecks after scrolling, resizing,
   an address-bar change, any change in the page's size (a search that hides rows or sections, a fold that
   opens, a chart that draws) and any change to a section's hidden, class or style attribute, so a page
   rarely needs it. */
(function () {
  'use strict';
  // At the end of <body> it starts at once; anywhere earlier it waits for the page to be parsed.
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
  function start() {
    var bar = document.querySelector('[data-sticky-bar]');
    if (bar) {   // at once, before the browser jumps to a shared link's section, and again whenever the bar wraps
      var measure = function () { document.documentElement.style.setProperty('--bar-h', bar.offsetHeight + 'px'); };
      measure();
      if ('ResizeObserver' in window) new ResizeObserver(measure).observe(bar, { box: 'border-box' });
    }
    var menu = document.querySelector('[data-spy]') || document.querySelector('.toc');
    if (!menu) return;
    var sel = menu.getAttribute('data-spy') || 'a[href^="#"]';
    var line = parseFloat(menu.getAttribute('data-spy-line'));
    if (!(line >= 0)) line = 100;
    var found;
    try { found = [].slice.call(menu.querySelectorAll(sel)); } catch (err) { return; }   // a bad selector turns it off, quietly

    function byId(raw) {   // an id as written, or as the address bar percent-encodes it
      var el = document.getElementById(raw);
      if (!el) { try { el = document.getElementById(decodeURIComponent(raw)); } catch (err) { el = null; } }
      return el;
    }
    var pairs = [], targets = [];   // pairs: each taking-part link and its section; targets: the sections, in page order
    found.forEach(function (a) {
      var href = a.getAttribute('href') || '';
      if (href.charAt(0) !== '#' || href.length < 2) return;
      var t = byId(href.slice(1));
      if (!t) return;
      pairs.push({ a: a, t: t });
      if (targets.indexOf(t) < 0) targets.push(t);
    });
    if (!targets.length) return;
    targets.sort(function (x, y) { return x.compareDocumentPosition(y) & 4 ? -1 : 1; });   // 4 = y follows x

    // A section a search or filter has hidden (display: none, on itself or a parent) has no boxes; it is never lit.
    function shown(t) { return t.getClientRects().length > 0; }

    // The section the address bar points at (a menu click, Back/Forward or a shared link sets it), if it is on screen.
    // The hash may name the section itself or anything inside it.
    function hashSection(vis) {
      var el = location.hash.length > 1 ? byId(location.hash.slice(1)) : null;
      while (el && vis.indexOf(el) < 0) el = el.parentElement;
      if (!el) return null;
      var r = el.getBoundingClientRect();
      return r.top < window.innerHeight && r.bottom > 0 ? el : null;
    }

    var current, queued = false;   // current starts undefined, so the first check always sets the links
    function update() {
      queued = false;
      var vis = targets.filter(shown), cur = null;
      if (vis.length) {
        cur = vis[0];
        for (var i = 0; i < vis.length; i++) {
          // a jump stops the section's scroll margin below the top, under a sticky search bar (40px more, because the
          // bar can lose a row when a filter shortens its text)
          var stop = (parseFloat(getComputedStyle(vis[i]).scrollMarginTop) || 0) + 40;
          if (vis[i].getBoundingClientRect().top <= Math.max(line, stop)) cur = vis[i];
        }
        // At the very bottom the sections near the end can't reach the line: light the one the reader jumped to if it
        // is on screen, else the last one. Not when the whole page fits.
        var h = document.documentElement.scrollHeight;
        var bottom = h > window.innerHeight && Math.ceil(window.innerHeight + window.scrollY) >= h - 4;
        if (bottom) {
          // only a jump to the section at the line or one after it counts; an old jump the reader scrolled past doesn't
          var jumped = hashSection(vis);
          cur = jumped && vis.indexOf(jumped) >= vis.indexOf(cur) ? jumped : vis[vis.length - 1];
        }
      }
      if (cur === current) return;
      current = cur;
      pairs.forEach(function (p) {
        var on = p.t === cur;
        p.a.classList.toggle('active', on);
        if (on) p.a.setAttribute('aria-current', 'location'); else p.a.removeAttribute('aria-current');
      });
    }
    function queue() { if (!queued) { queued = true; requestAnimationFrame(update); } }

    window.addEventListener('hashchange', queue);
    window.addEventListener('scroll', queue, { passive: true });
    window.addEventListener('resize', queue);
    window.addEventListener('load', queue);
    if ('ResizeObserver' in window) new ResizeObserver(queue).observe(document.body);
    if ('MutationObserver' in window) {
      var mo = new MutationObserver(queue);
      targets.forEach(function (t) { mo.observe(t, { attributes: true, attributeFilter: ['hidden', 'class', 'style'] }); });
    }
    window.houseSpy = { refresh: queue };
    update();
  }
})();
