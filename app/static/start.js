(function () {
  "use strict";

  function $(id) {
    return document.getElementById(id);
  }

  Ui.status(function (s) {
    var n = s.photo_count;
    $("photo-count").textContent = n + (n === 1 ? " photo" : " photos");
    document.dispatchEvent(new CustomEvent("homeboard:status", { detail: s }));
  });
})();
