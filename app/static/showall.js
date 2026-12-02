(function (root) {
  "use strict";

  var LIMIT = 5;

  function rows(ul) {
    var out = [];
    for (var i = 0; i < ul.children.length; i++) out.push(ul.children[i]);
    return out;
  }

  function paint(ul) {
    var s = ul.showAll;
    var items = rows(ul);
    for (var i = 0; i < items.length; i++) items[i].hidden = !s.open && i >= s.limit;
    s.button.hidden = items.length <= s.limit;
    s.button.textContent = s.open ? "Show fewer" : "Show all (" + items.length + ")";
    s.button.setAttribute("aria-expanded", s.open ? "true" : "false");
  }

  function apply(ul, opts) {
    opts = opts || {};
    if (opts.ticked) {
      var items = rows(ul);
      var first = items.filter(function (li) { return opts.ticked(li); });
      var rest = items.filter(function (li) { return !opts.ticked(li); });
      first.concat(rest).forEach(function (li) { ul.appendChild(li); });
    }
    if (!ul.showAll) {
      var b = document.createElement("button");
      b.type = "button";
      b.className = "w95-btn show-all";
      ul.parentNode.insertBefore(b, ul.nextSibling);
      ul.showAll = { open: false, button: b, limit: LIMIT };
      b.addEventListener("click", function () {
        ul.showAll.open = !ul.showAll.open;
        paint(ul);
      });
    }
    ul.showAll.limit = opts.limit || LIMIT;
    paint(ul);
  }

  var ShowAll = { LIMIT: LIMIT, apply: apply };
  root.ShowAll = ShowAll;
  if (typeof module !== "undefined" && module.exports) module.exports = ShowAll;
})(typeof window !== "undefined" ? window : globalThis);
