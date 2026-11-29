/**
 * Shared product data and pure logic for the demo-web electronics catalog.
 * Written as a single UMD-style module so it can be loaded with a plain
 * <script> tag in the browser (attaches to window.DemoData) and also
 * required directly from Node for unit tests (module.exports).
 *
 * No framework, no build step — this file is loaded as-is.
 */
(function (root, factory) {
  var exported = factory();
  if (typeof module !== "undefined" && module.exports) {
    module.exports = exported;
  }
  if (typeof root !== "undefined") {
    root.DemoData = exported;
  }
})(typeof window !== "undefined" ? window : undefined, function () {
  "use strict";

  var PHONES = [
    {
      id: "aster-p1",
      brand: "Aster",
      name: "Aster P1",
      price: 499,
      releaseYear: 2024,
      screenInches: 6.1,
      batteryMah: 4200,
      storageGb: 128,
      cameraMp: 48,
      description: "A compact, balanced phone with a bright 6.1-inch display and all-day battery life.",
      image: "placeholder-aster-p1.svg"
    },
    {
      id: "aster-p1-pro",
      brand: "Aster",
      name: "Aster P1 Pro",
      price: 799,
      releaseYear: 2024,
      screenInches: 6.5,
      batteryMah: 4800,
      storageGb: 256,
      cameraMp: 108,
      description: "The P1 with a larger screen, a high-resolution camera, and more storage for creators.",
      image: "placeholder-aster-p1-pro.svg"
    },
    {
      id: "nova-mini",
      brand: "Nova",
      name: "Nova Mini",
      price: 349,
      releaseYear: 2023,
      screenInches: 5.4,
      batteryMah: 3200,
      storageGb: 64,
      cameraMp: 12,
      description: "A small, one-hand-friendly phone for people who want the basics done well.",
      image: "placeholder-nova-mini.svg"
    },
    {
      id: "nova-ultra",
      brand: "Nova",
      name: "Nova Ultra",
      price: 1099,
      releaseYear: 2025,
      screenInches: 6.8,
      batteryMah: 5200,
      storageGb: 512,
      cameraMp: 200,
      description: "Nova's flagship: the largest screen, the biggest battery, and a 200MP main camera.",
      image: "placeholder-nova-ultra.svg"
    },
    {
      id: "quark-e",
      brand: "Quark",
      name: "Quark E",
      price: 229,
      releaseYear: 2023,
      screenInches: 6.0,
      batteryMah: 3800,
      storageGb: 64,
      cameraMp: 13,
      description: "An affordable everyday phone built for reliability over flash.",
      image: "placeholder-quark-e.svg"
    },
    {
      id: "quark-fold",
      brand: "Quark",
      name: "Quark Fold",
      price: 1499,
      releaseYear: 2025,
      screenInches: 7.6,
      batteryMah: 4600,
      storageGb: 512,
      cameraMp: 50,
      description: "A folding phone that opens into a tablet-sized screen for work and media.",
      image: "placeholder-quark-fold.svg"
    }
  ];

  var SPEC_FIELDS = [
    { key: "brand", label: "Brand" },
    { key: "price", label: "Price", unit: "$", prefix: true },
    { key: "releaseYear", label: "Release year" },
    { key: "screenInches", label: "Screen size", unit: "\"" },
    { key: "batteryMah", label: "Battery", unit: " mAh" },
    { key: "storageGb", label: "Storage", unit: " GB" },
    { key: "cameraMp", label: "Main camera", unit: " MP" }
  ];

  /** Formats a raw spec value with its field's unit, as a prefix ("$499") or a suffix ("6.1""). */
  function formatSpecValue(field, value) {
    var unit = field.unit || "";
    return field.prefix ? unit + value : value + unit;
  }

  /** Returns every phone in the catalog. */
  function getAllPhones() {
    return PHONES.slice();
  }

  /** Returns one phone by id, or null if it does not exist. */
  function getPhoneById(id) {
    for (var i = 0; i < PHONES.length; i++) {
      if (PHONES[i].id === id) return PHONES[i];
    }
    return null;
  }

  /** Basic case-insensitive search over name, brand and description. */
  function searchPhones(query) {
    if (!query) return getAllPhones();
    var needle = String(query).trim().toLowerCase();
    if (needle === "") return getAllPhones();
    return PHONES.filter(function (phone) {
      return (
        phone.name.toLowerCase().indexOf(needle) !== -1 ||
        phone.brand.toLowerCase().indexOf(needle) !== -1 ||
        phone.description.toLowerCase().indexOf(needle) !== -1
      );
    });
  }

  /**
   * Builds a side-by-side comparison for the given phone ids.
   * Returns { phones: [...], rows: [{ label, unit, values: [...] }] }.
   * Unknown ids are silently skipped so a bad id in the URL never throws.
   */
  function comparePhones(ids) {
    var phones = (ids || [])
      .map(getPhoneById)
      .filter(function (phone) {
        return phone !== null;
      });

    var rows = SPEC_FIELDS.map(function (field) {
      return {
        label: field.label,
        values: phones.map(function (phone) {
          return formatSpecValue(field, phone[field.key]);
        })
      };
    });

    return { phones: phones, rows: rows };
  }

  /**
   * Computes the checkout total for a cart.
   * items: [{ id, qty }]. Unknown phone ids are ignored. qty < 1 is treated as 1.
   */
  function computeCheckoutTotal(items) {
    var total = 0;
    (items || []).forEach(function (item) {
      var phone = getPhoneById(item.id);
      if (!phone) return;
      var qty = item.qty && item.qty > 0 ? item.qty : 1;
      total += phone.price * qty;
    });
    return total;
  }

  return {
    PHONES: PHONES,
    SPEC_FIELDS: SPEC_FIELDS,
    getAllPhones: getAllPhones,
    getPhoneById: getPhoneById,
    searchPhones: searchPhones,
    comparePhones: comparePhones,
    computeCheckoutTotal: computeCheckoutTotal,
    formatSpecValue: formatSpecValue
  };
});
