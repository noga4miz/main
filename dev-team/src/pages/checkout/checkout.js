(function () {
  "use strict";

  function renderEmpty(container) {
    container.innerHTML =
      '<div class="empty-state">' +
      "Your cart is empty. Add a phone from its " +
      '<a href="../phones-list/index.html">details page</a>.' +
      "</div>";
  }

  function renderCheckout(container, phone, qty) {
    var total = window.DemoData.computeCheckoutTotal([{ id: phone.id, qty: qty }]);

    container.innerHTML =
      '<div class="checkout-box" data-testid="checkout-box">' +
      "<h3>" + phone.name + "</h3>" +
      '<div class="brand-line">Qty: ' + qty + "</div>" +
      '<div class="total-row">' +
      '<span class="total-label">Total to pay</span>' +
      '<span class="total-value" data-testid="checkout-total">$' + total + "</span>" +
      "</div>" +
      '<button class="btn btn-primary" type="button" disabled>Pay (demo only)</button>' +
      '<p class="notice">This button is disabled on purpose — there is no real payment flow.</p>' +
      "</div>";
  }

  document.addEventListener("DOMContentLoaded", function () {
    var container = document.getElementById("checkout-content");
    var params = new URLSearchParams(window.location.search);
    var id = params.get("id");
    var qty = parseInt(params.get("qty"), 10) || 1;
    var phone = id ? window.DemoData.getPhoneById(id) : null;

    if (!phone) {
      renderEmpty(container);
      return;
    }
    renderCheckout(container, phone, qty);
  });
})();
