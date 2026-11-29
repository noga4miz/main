(function () {
  "use strict";

  var SELECTION_KEY = "demo-web:compare-selection";

  function readSelection() {
    try {
      var raw = sessionStorage.getItem(SELECTION_KEY);
      return raw ? JSON.parse(raw) : [];
    } catch (err) {
      return [];
    }
  }

  function writeSelection(ids) {
    try {
      sessionStorage.setItem(SELECTION_KEY, JSON.stringify(ids));
    } catch (err) {
      /* storage unavailable — selection just won't persist */
    }
  }

  function updateCompareLink(selection) {
    var link = document.getElementById("compare-selected-link");
    link.textContent = "Compare selected (" + selection.length + ")";
    link.href = "../compare/index.html?ids=" + selection.join(",");
  }

  function renderCard(phone, selection) {
    var card = document.createElement("article");
    card.className = "phone-card";
    card.setAttribute("role", "listitem");
    card.setAttribute("data-testid", "phone-card-" + phone.id);

    var checked = selection.indexOf(phone.id) !== -1;

    card.innerHTML =
      '<div class="thumb">' + phone.image + "</div>" +
      "<h3>" + phone.name + "</h3>" +
      '<div class="brand-line">' + phone.brand + " · " + phone.releaseYear + "</div>" +
      '<div class="price">$' + phone.price + "</div>" +
      '<p class="desc">' + phone.description + "</p>" +
      '<div class="card-actions">' +
      '<a class="btn" href="../phone-details/index.html?id=' + phone.id + '">View details</a>' +
      '<label class="compare-toggle">' +
      '<input type="checkbox" class="compare-checkbox" data-id="' + phone.id + '"' + (checked ? " checked" : "") + " />" +
      "Compare" +
      "</label>" +
      "</div>";

    var checkbox = card.querySelector(".compare-checkbox");
    checkbox.addEventListener("change", function () {
      var current = readSelection();
      var idx = current.indexOf(phone.id);
      if (checkbox.checked && idx === -1) {
        current.push(phone.id);
      } else if (!checkbox.checked && idx !== -1) {
        current.splice(idx, 1);
      }
      writeSelection(current);
      updateCompareLink(current);
    });

    return card;
  }

  function render(query) {
    var grid = document.getElementById("phone-grid");
    var emptyNotice = document.getElementById("empty-notice");
    var selection = readSelection();
    var phones = window.DemoData.searchPhones(query);

    grid.innerHTML = "";
    emptyNotice.hidden = phones.length > 0;

    phones.forEach(function (phone) {
      grid.appendChild(renderCard(phone, selection));
    });

    updateCompareLink(selection);
  }

  document.addEventListener("DOMContentLoaded", function () {
    var searchInput = document.getElementById("search-input");
    searchInput.addEventListener("input", function () {
      render(searchInput.value);
    });
    render("");
  });
})();
