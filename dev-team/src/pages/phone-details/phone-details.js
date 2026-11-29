(function () {
  "use strict";

  function renderNotFound(container) {
    container.innerHTML =
      '<div class="empty-state">' +
      "This phone doesn't exist. Go back to the " +
      '<a href="../phones-list/index.html">phone list</a>.' +
      "</div>";
  }

  function renderDetails(container, phone) {
    var specRows = window.DemoData.SPEC_FIELDS
      .map(function (field) {
        return (
          "<tr><th>" + field.label + "</th>" +
          '<td class="data">' + window.DemoData.formatSpecValue(field, phone[field.key]) + "</td></tr>"
        );
      })
      .join("");

    container.innerHTML =
      '<div class="details-layout">' +
      '<div class="details-image" data-testid="details-image">' + phone.image + "</div>" +
      "<div>" +
      "<h1>" + phone.name + "</h1>" +
      '<p class="lede">' + phone.description + "</p>" +
      '<table class="spec-table">' + specRows + "</table>" +
      '<a class="btn btn-primary" data-testid="add-to-cart" ' +
      'href="../checkout/index.html?id=' + phone.id + '&qty=1">Add to cart</a>' +
      "</div>" +
      "</div>";
  }

  document.addEventListener("DOMContentLoaded", function () {
    var container = document.getElementById("details-content");
    var params = new URLSearchParams(window.location.search);
    var id = params.get("id");
    var phone = id ? window.DemoData.getPhoneById(id) : null;

    if (!phone) {
      renderNotFound(container);
      return;
    }
    renderDetails(container, phone);
  });
})();
