(function () {
  "use strict";

  var SELECTION_KEY = "demo-web:compare-selection";

  function idsFromQuery() {
    var params = new URLSearchParams(window.location.search);
    var raw = params.get("ids");
    if (!raw) return null;
    return raw.split(",").filter(Boolean);
  }

  function idsFromSession() {
    try {
      var raw = sessionStorage.getItem(SELECTION_KEY);
      return raw ? JSON.parse(raw) : [];
    } catch (err) {
      return [];
    }
  }

  function renderEmpty(container) {
    container.innerHTML =
      '<div class="empty-state">' +
      "No phones selected yet. Go to the " +
      '<a href="../phones-list/index.html">phone list</a> and check "Compare" on at least two phones.' +
      "</div>";
  }

  function renderTable(container, comparison) {
    var phones = comparison.phones;
    var rows = comparison.rows;

    var thead = "<tr><th>Spec</th>" +
      phones.map(function (p) { return "<th>" + p.name + "</th>"; }).join("") +
      "</tr>";

    var tbody = rows
      .map(function (row) {
        var cells = row.values
          .map(function (v) { return '<td class="data">' + v + "</td>"; })
          .join("");
        return "<tr><th>" + row.label + "</th>" + cells + "</tr>";
      })
      .join("");

    container.innerHTML =
      '<table class="spec-table" data-testid="compare-table">' +
      "<thead>" + thead + "</thead>" +
      "<tbody>" + tbody + "</tbody>" +
      "</table>";
  }

  document.addEventListener("DOMContentLoaded", function () {
    var container = document.getElementById("compare-content");
    var ids = idsFromQuery();
    if (ids === null) ids = idsFromSession();

    var comparison = window.DemoData.comparePhones(ids);

    if (comparison.phones.length === 0) {
      renderEmpty(container);
      return;
    }
    renderTable(container, comparison);
  });
})();
