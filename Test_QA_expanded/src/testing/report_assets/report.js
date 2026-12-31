// The report page: reads the run data embedded as JSON and draws an Allure-style
// view (Overview, Suites tree with test details, Run log).
(function () {
  "use strict";
  var D = JSON.parse(document.getElementById("report-data").textContent);
  var RUN = D.run, SET = D.settings, MEAS = D.measurements, UNIT = D.unit_tests;
  var CONFIG = D.config_tests;
  var STATES = ["passed", "failed", "skipped"];

  /* ---------- helpers ---------- */
  function $(selector, root) { return (root || document).querySelector(selector); }
  function esc(value) {
    return String(value == null ? "" : value).replace(/[&<>"]/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c];
    });
  }
  function cap(text) { return text.charAt(0).toUpperCase() + text.slice(1); }
  function fmt(value) { // four significant digits
    if (value == null) return "-";
    if (value === 0) return "0";
    return value.toFixed(Math.max(0, 3 - Math.floor(Math.log10(Math.abs(value)))));
  }
  function dur(seconds) {
    if (seconds == null) return "-";
    return seconds < 1 ? Math.round(seconds * 1000) + " ms" : seconds.toFixed(2) + " s";
  }
  function pill(state, label) {
    return '<span class="pill ' + esc(state) + '">' + esc(label || cap(state)) + "</span>";
  }
  function count(list) {
    var c = { passed: 0, failed: 0, skipped: 0 };
    list.forEach(function (item) { c[item.status] = (c[item.status] || 0) + 1; });
    return c;
  }
  function cvCell(value) {
    if (value == null) return "-";
    var flag = value > SET.cv_warning_percent ? " " + tagHtml("variation") : "";
    return value.toFixed(1) + " %" + flag;
  }
  function metricCells(stats) {
    return SET.metrics.map(function (m) {
      return '<td class="num">' + (m.key === "coefficient_of_variation_percent"
        ? cvCell(stats[m.key]) : fmt(stats[m.key])) + "</td>";
    }).join("");
  }
  function metricHeads() {
    return SET.metrics.map(function (m) {
      return "<th>" + m.label + (m.key === "coefficient_of_variation_percent" ? "" : " (A)") + "</th>";
    }).join("");
  }

  /* ---------- tags ---------- */
  // A tag is a remark next to a test. It never changes pass/fail. The tree, the
  // tables, the test page and the Overview legend all read this one list.
  var TAGS = {
    negative: { label: "negative test", help: "The input or the device is wrong on purpose (bad configuration, out-of-range reading, connection fault). The test passes only if the system refuses it or reports the failure." },
    stopped: { label: "stopped early", help: "Sampling stopped after too many failed requests in a row." },
    variation: { label: "high variation", help: "CV (spread of the passed readings) is above " + SET.cv_warning_percent + " % of the mean. A warning only." }
  };
  function checkOf(t, name) {
    return (t.checks || []).filter(function (c) { return c.name === name; })[0];
  }
  // True when the failed readings of this test are what it asked for.
  function expectsFailure(t) {
    if (t.kind === "config") {
      var status = checkOf(t, "status");
      return t.status === "passed" && !!status && status.expected === "failed";
    }
    // Scenario runs: the scripted expectations were all met.
    return t.kind === "measurement" && t.expectation.length > 0 &&
      t.expectation.every(function (c) { return c.ok; });
  }
  // Negative tests expect a failed run, or a refused configuration (no ammeter).
  function isNegative(t) {
    var status = checkOf(t, "status");
    return t.kind === "config" && (!t.device || (!!status && status.expected === "failed"));
  }
  function tagsOf(t) {
    var tags = [], cv = t.stats && t.stats.coefficient_of_variation_percent;
    if (t.kind === "unit") return t.negative ? ["negative"] : tags;
    if (t.kind !== "config" && t.kind !== "measurement") return tags;
    if (isNegative(t)) tags.push("negative");
    var stopped = checkOf(t, "stopped early");
    if (t.kind === "config" ? stopped && String(stopped.actual) === "true" : t.sampling.stopped_early) tags.push("stopped");
    // A summary page does not show the sanity run's CV, so it does not flag it.
    if (!t.summary && cv != null && cv > SET.cv_warning_percent) tags.push("variation");
    return tags;
  }
  function tagHtml(key) {
    return '<span class="flag ' + key + '" title="' + esc(TAGS[key].help) + '">' + esc(TAGS[key].label) + "</span>";
  }
  function tagsHtml(t, skip) {
    return tagsOf(t).filter(function (k) { return k !== skip; }).map(tagHtml).join("");
  }
  function searchText(l) {
    return [l.test.name, l.path.join(" ")].concat(tagsOf(l.test).map(function (k) { return TAGS[k].label; })).join(" ").toLowerCase();
  }

  /* ---------- test cases ---------- */
  // With configuration tests, an ammeter's page compares them in one table.
  MEAS.forEach(function (m) {
    if (CONFIG.some(function (t) { return t.device === m.device; })) {
      m.name = cap(m.device) + ": summary";
      m.summary = true;
    }
  });
  var ALL = UNIT.tests.concat(MEAS, CONFIG); // each test case once

  // A "leaf" is one row of the tree: a test shown under one device or group.
  function leavesFor(mode) {
    var out = [];
    function unitLeaf(t, device, path) {
      out.push({ key: t.id + "@" + (device || ""), test: t, device: device,
        status: device ? t.devices[device] : t.status, path: path });
    }
    if (mode === "device") {
      MEAS.forEach(function (m) {
        var top = cap(m.device);
        out.push({ key: m.id, test: m, device: m.device, status: m.status, path: [top] });
        CONFIG.forEach(function (t) {
          if (t.device === m.device) out.push({ key: t.id, test: t, device: t.device, status: t.status, path: [top, "Configuration tests"] });
        });
        UNIT.tests.forEach(function (t) {
          if (t.devices[m.device]) unitLeaf(t, m.device, [top, t.group]);
        });
      });
      UNIT.tests.forEach(function (t) {
        if (!Object.keys(t.devices).length) unitLeaf(t, null, ["General (not ammeter specific)", t.group]);
      });
      CONFIG.forEach(function (t) {
        if (!t.device) out.push({ key: t.id, test: t, device: null, status: t.status, path: ["General (not ammeter specific)", "Configuration tests"] });
      });
    } else {
      MEAS.forEach(function (m) {
        out.push({ key: m.id, test: m, device: m.device, status: m.status, path: ["Measurement runs"] });
      });
      CONFIG.forEach(function (t) {
        out.push({ key: t.id, test: t, device: t.device, status: t.status, path: ["Configuration tests", t.name] });
      });
      UNIT.tests.forEach(function (t) {
        unitLeaf(t, null, [t.requirement + (t.requirement_title ? " - " + t.requirement_title : "")]);
      });
    }
    return out;
  }
  function sortPaths(leaves, mode) {
    if (mode !== "requirement") return leaves;
    var order = Object.keys(UNIT.requirements);
    return leaves.slice().sort(function (a, b) {
      function rank(l) { return l.path[0] === "Measurement runs" || l.path[0] === "Configuration tests" ? -1 : order.indexOf(l.test.requirement); }
      return rank(a) - rank(b);
    });
  }

  /* ---------- charts ---------- */
  function donut(counts, labelText, filterTarget, names) {
    var states = names ? Object.keys(names) : STATES, offset = 25, arcs = "";
    var total = states.reduce(function (sum, s) { return sum + counts[s]; }, 0);
    if (!total) return '<p class="empty">Nothing to show.</p>';
    var colors = { passed: "var(--pass)", failed: "var(--fail)", skipped: "var(--skip)", expected: "var(--accent)" };
    states.forEach(function (s) {
      if (!counts[s]) return;
      var share = 100 * counts[s] / total;
      arcs += '<circle cx="21" cy="21" r="15.9155" fill="none" stroke-width="5" stroke="' + colors[s] +
        '" stroke-dasharray="' + share + " " + (100 - share) + '" stroke-dashoffset="' + offset + '"/>';
      offset -= share;
    });
    // Named legends keep their zeros: "Unexpected failures 0" is the answer a reader looks for.
    var legend = states.filter(function (s) { return names || counts[s]; }).map(function (s) {
      var inner = '<span class="dot ' + s + '"></span>' + (names ? names[s] : cap(s)) + " <b>" + counts[s] + '</b> <span class="muted">(' +
        Math.round(100 * counts[s] / total) + " %)</span>";
      return "<li>" + (filterTarget ? '<a data-filter="' + s + '">' + inner + "</a>" : inner) + "</li>";
    }).join("");
    return '<div class="donut-row"><svg viewBox="0 0 42 42" role="img" aria-label="' + esc(labelText) + '">' + arcs +
      '<text x="21" y="20.5" text-anchor="middle" fill="#fff" font-size="8" font-weight="700">' + total +
      '</text><text x="21" y="26" text-anchor="middle" fill="#9a9aa3" font-size="3">' + esc(labelText) +
      '</text></svg><ul class="legend">' + legend + "</ul></div>";
  }
  function image(source, label) {
    return '<div class="chart-figure" translate="no"><img src="' + source + '" alt="' + esc(label) + '"></div>';
  }
  function figureImage(m) {
    return image(m.figure, "Graph of the " + m.device + " readings");
  }
  function figureBlock(m) {
    if (!SET.charts) return '<p class="empty">Graphs are turned off in the configuration.</p>';
    if (!m.figure) return '<p class="empty">No numeric readings were collected for this ammeter.</p>';
    return figureImage(m);
  }

  function graphHelp() {
    var help = SET.charts ? "<h3>How to read the graphs</h3><ul>" +
      '<li><span class="legend-pass">Green circles</span> passed the range check; <span class="legend-fail">red crosses</span> failed. A reply outside the range is drawn at its value; a request with no usable reply (timeout, empty or bad reply, connection error) is a thin cross at the bottom.</li>' +
      "<li>The dashed line is the mean of passed readings and the shaded band is one standard deviation around it: a narrow band means consistent readings.</li>" +
      "<li>The blue line is a moving average of the last " + SET.trend_window + " passed readings. It smooths noise; it does not forecast.</li>" +
      "<li>With several runs selected, earlier runs appear as thin colored lines.</li>" +
      "<li>Each graph uses its own vertical scale. Readings come from randomized emulators, not physical equipment.</li></ul>" : "";
    var cvHelp = SET.metrics.some(function (m) { return m.key === "coefficient_of_variation_percent"; })
      ? "<h3>Statistics</h3><p><b>CV</b> (coefficient of variation) is the standard deviation as a percentage of the mean. It makes consistency comparable between ammeters whose currents differ by orders of magnitude: the lower, the more consistent. It describes spread, not accuracy. A CV above " +
        SET.cv_warning_percent + " % is flagged &quot;high variation&quot; for attention only; it does not fail a device.</p>" : "";
    return help + cvHelp;
  }

  /* ---------- overview ---------- */
  function overview() {
    var cases = count(ALL), readings = { passed: 0, expected: 0, failed: 0 };
    MEAS.concat(CONFIG).forEach(function (t) {
      if (!t.stats) return;
      readings.passed += t.stats.passed;
      readings[expectsFailure(t) ? "expected" : "failed"] += t.stats.failed;
    });
    var groups = {};
    leavesFor("device").forEach(function (l) { (groups[l.path[0]] = groups[l.path[0]] || []).push(l); });
    var suites = Object.keys(groups).map(function (name) {
      var items = groups[name], c = count(items), n = items.length;
      return "<tr><td>" + esc(name) + '</td><td class="num">' + n + '</td><td style="width:40%"><div class="bar"><i style="width:' +
        100 * c.passed / n + '%;background:var(--pass)"></i><i style="width:' + 100 * c.failed / n +
        '%;background:var(--fail)"></i><i style="width:' + 100 * c.skipped / n + '%;background:var(--skip)"></i></div></td><td class="num muted">' +
        c.failed + " failed</td></tr>";
    }).join("");
    var failed = ALL.filter(function (t) { return t.status === "failed"; });
    var failedList = failed.length ? failed.map(function (t) {
      return '<div class="step failed" style="cursor:pointer" data-open="' + esc(t.id) + '"><span class="dot failed" style="margin-top:6px"></span><div><b>' +
        esc(t.name) + '</b><div class="muted">' + esc(t.kind === "unit" ? t.group : t.kind === "config" ? "Configuration test" + (t.device ? ", " + cap(t.device) : "") : "Sanity run") + "</div></div></div>";
    }).join("") : '<div class="sbox passed">No failed test cases.</div>';
    var sc = RUN.scenario;
    var unitInfo = sc ? "Not part of a scenario run: unit tests check the code, not scripted data" +
      (sc.unit_tests_total ? " (the project has " + esc(sc.unit_tests_total) + ")" : "") + "."
      : (UNIT.ran ? "" : "The unit tests were not run for this report (python -m examples.run_tests runs them).");
    var env = '<dl class="kv"><dt>Run ID</dt><dd translate="no">' + esc(RUN.id) + "</dd><dt>Started (UTC)</dt><dd>" + esc(RUN.started) +
      "</dd><dt>Finished (UTC)</dt><dd>" + esc(RUN.finished) + "</dd><dt>Duration</dt><dd>" + (RUN.duration_seconds == null ? "-" : dur(RUN.duration_seconds)) +
      "</dd><dt>Sampling plan</dt><dd>" + esc(RUN.sampling_plan) + "</dd><dt>Runs in graphs</dt><dd>" + RUN.runs_in_graphs + "</dd>" +
      MEAS.map(function (m) {
        return "<dt>" + cap(m.device) + "</dt><dd>port " + esc(m.port) + (m.range ? ", range " + m.range[0] + ".." + m.range[1] + " A" : "") + "</dd>";
      }).join("") +
      (RUN.log_file ? '<dt>Log file</dt><dd translate="no">logs/' + esc(RUN.log_file) + "</dd>" : "") +
      (RUN.json_href ? '<dt>Raw data</dt><dd><a href="' + esc(RUN.json_href) + '" download>Run JSON</a>' +
        (RUN.csv_href ? ' &middot; <a href="' + esc(RUN.csv_href) + '" download>All readings (CSV)</a>' : "") + "</dd>" : "") + "</dl>";
    $("#page-overview").innerHTML = "<h1>" + (sc ? "Scenario run (simulated) " : "Ammeter QA ") + pill(RUN.status) + "</h1>" +
      '<div class="muted">Run <span translate="no">' + esc(RUN.id) + "</span> &middot; " + esc(RUN.started) + " UTC</div>" +
      (RUN.error ? '<p class="error"><strong>Startup problem:</strong> ' + esc(RUN.error) + "</p>" : "") +
      (sc ? '<div class="sbox scenario"><b>Simulated run, not real measurements.</b> Scenario <code translate="no">' + esc(sc.name) +
        "</code> (seed " + esc(sc.seed) + "); no device was used. " + esc(sc.description) + " " +
        (sc.expectations_met ? "<b>All expectations were met.</b>" : "<b>Some expectations were not met.</b>") + "</div>" : "") +
      (unitInfo ? '<div class="sbox note">' + unitInfo + "</div>" : "") +
      '<div class="grid"><div class="card"><h2>Test cases</h2>' + donut(cases, "test cases", true) + "</div>" +
      '<div class="card"><h2>Readings</h2>' + donut(readings, "readings", false,
        { passed: "Passed", expected: "Failed in negative tests", failed: "Unexpected failures" }) + "</div>" +
      '<div class="card"><h2>Suites</h2><table><thead><tr><th>Suite</th><th>Tests</th><th>Result</th><th></th></tr></thead><tbody>' + suites + "</tbody></table></div>" +
      reliabilityCard() + tagsCard() +
      '<div class="card"><h2>Failed test cases</h2>' + failedList + "</div>" +
      '<div class="card"><h2>Environment</h2>' + env + "</div></div>";
    document.querySelectorAll("#page-overview [data-filter]").forEach(function (a) {
      a.onclick = function () { state.filter = a.dataset.filter; navigate("suites"); };
    });
    document.querySelectorAll("#page-overview [data-tag]").forEach(function (row) {
      row.onclick = function () {
        state.query = TAGS[row.dataset.tag].label; state.filter = "all"; state.mode = "device";
        $("#search").value = state.query; $("#group-mode").value = state.mode; navigate("suites");
      };
    });
    document.querySelectorAll("#page-overview [data-open]").forEach(function (a) {
      a.onclick = function () { state.selected = leafKeyFor(a.dataset.open); navigate("suites"); };
    });
  }
  function reliabilityCard() {
    var ranking = D.reliability;
    if (ranking.length < 2) return "";
    var hasCv = SET.metrics.some(function (m) { return m.key === "coefficient_of_variation_percent"; });
    return '<div class="card"><h2>Reliability ranking</h2><p class="muted">Ranked by the share of readings that passed' +
      (hasCv ? "; equal shares are ordered by the lower CV (more repeatable)" : "") +
      ". The most reliable ammeter in this run is <b>" + cap(ranking[0].device) + "</b>. " +
      "This is not accuracy: there is no reference measurement to compare against.</p>" +
      ranking.map(function (r, i) {
        return '<div class="hbar"><span>' + (i + 1) + ". " + cap(r.device) + '</span><div class="bar"><i style="width:' + r.pass_percent +
          '%;background:var(--accent)"></i></div><span class="muted">' + Math.round(r.pass_percent) + " % passed" +
          (hasCv && r.cv != null ? ", CV " + r.cv.toFixed(1) + " %" : "") + "</span></div>";
      }).join("") + "</div>";
  }
  function tagsCard() {
    var rows = Object.keys(TAGS).map(function (key) {
      var n = ALL.filter(function (t) { return tagsOf(t).indexOf(key) !== -1; }).length;
      return n ? '<tr style="cursor:pointer" data-tag="' + key + '"><td>' + tagHtml(key) + '</td><td class="num">' + n +
        "</td><td>" + esc(TAGS[key].help) + "</td></tr>" : "";
    }).join("");
    return rows ? '<div class="card"><h2>Tags</h2><p class="muted">Remarks on tests; none of them fails a test. Click one to list its tests.</p>' +
      "<table><thead><tr><th>Tag</th><th>Tests</th><th>Meaning</th></tr></thead><tbody>" + rows + "</tbody></table></div>" : "";
  }
  function leafKeyFor(id) {
    var found = leavesFor(state.mode).filter(function (l) { return l.test.id === id; })[0];
    return found ? found.key : null;
  }

  /* ---------- suites: tree ---------- */
  var state = { mode: "device", filter: "all", query: "", selected: null, open: {} };
  function openKey(path) { return path.join(" / "); }
  function renderTree() {
    var q = state.query.toLowerCase();
    var matching = sortPaths(leavesFor(state.mode), state.mode).filter(function (l) {
      return !q || searchText(l).indexOf(q) !== -1;
    });
    var leaves = matching.filter(function (l) { return state.filter === "all" || l.status === state.filter; });
    // Chips count each test once (a test shown under several ammeters is still one test),
    // and ignore the chosen status so the other chips keep their numbers.
    var seen = {}, c = { passed: 0, failed: 0, skipped: 0 }, total = 0;
    matching.forEach(function (l) {
      if (!seen[l.test.id + "/" + l.status]) { seen[l.test.id + "/" + l.status] = true; c[l.status]++; }
    });
    var uniqueIds = {};
    matching.forEach(function (l) { uniqueIds[l.test.id] = true; });
    total = Object.keys(uniqueIds).length;
    $("#chips").innerHTML = [["all", "All " + total], ["passed", "Passed " + c.passed],
      ["failed", "Failed " + c.failed], ["skipped", "Skipped " + c.skipped]].map(function (p) {
      return '<span class="chip ' + (state.filter === p[0] ? "on" : "") + '" data-f="' + p[0] + '">' + p[1] + "</span>";
    }).join("");
    // group leaves by path (kept in first-seen order)
    var root = { kids: [], map: {} };
    leaves.forEach(function (l) {
      var node = root;
      l.path.forEach(function (name, depth) {
        var key = l.path.slice(0, depth + 1).join(" / ");
        if (!node.map[key]) { node.map[key] = { name: name, key: key, depth: depth, kids: [], map: {}, leaves: [] }; node.kids.push(node.map[key]); }
        node = node.map[key]; node.leaves.push(l);
      });
      node.kids.push({ leaf: l });
    });
    var html = "";
    function walk(node) {
      node.kids.forEach(function (kid) {
        if (kid.leaf) {
          var l = kid.leaf;
          html += '<div class="node leaf ' + (state.selected === l.key ? "sel" : "") + '" style="padding-left:' + (12 + l.path.length * 16) +
            'px" data-leaf="' + esc(l.key) + '"><span class="dot ' + l.status + '"></span><span class="name">' + esc(l.test.name) + tagsHtml(l.test) +
            '</span><span class="dur">' + dur(l.test.duration) + "</span></div>";
          return;
        }
        var isOpen = state.open[kid.key] !== false && (state.open[kid.key] || kid.depth === 0 || q || state.filter !== "all");
        var cc = count(kid.leaves);
        html += '<div class="node" style="padding-left:' + (12 + kid.depth * 16) + 'px" data-node="' + esc(kid.key) + '"><span class="arrow">' +
          (isOpen ? "&#9660;" : "&#9654;") + '</span><span class="name">' + esc(kid.name) + '</span><span class="cnt">' +
          (cc.passed ? '<b class="p">' + cc.passed + "</b>" : "") + (cc.failed ? '<b class="f">' + cc.failed + "</b>" : "") +
          (cc.skipped ? '<b class="s">' + cc.skipped + "</b>" : "") + "</span></div>";
        if (isOpen) walk(kid);
      });
    }
    walk(root);
    $("#nodes").innerHTML = html || '<div class="empty">No tests match the filter</div>';
    document.querySelectorAll("#chips .chip").forEach(function (chip) {
      chip.onclick = function () { state.filter = chip.dataset.f; renderTree(); };
    });
    document.querySelectorAll("#nodes [data-node]").forEach(function (node) {
      node.onclick = function () {
        var key = node.dataset.node, current = state.open[key];
        var isOpen = current === undefined ? node.querySelector(".arrow").innerHTML.charCodeAt(0) === 9660 : current;
        state.open[key] = !isOpen; renderTree();
      };
    });
    document.querySelectorAll("#nodes [data-leaf]").forEach(function (node) {
      node.onclick = function () { state.selected = node.dataset.leaf; renderTree(); renderDetail(); };
    });
  }

  /* ---------- suites: detail ---------- */
  function selectedLeaf() {
    return leavesFor(state.mode).filter(function (l) { return l.key === state.selected; })[0];
  }
  function logHtml(lines) {
    if (!lines.length) return '<p class="empty">No log lines for this test.</p>';
    return '<pre class="loglines" translate="no">' + lines.map(function (line) {
      var level = /^\S+ \S+ (WARNING|ERROR|CRITICAL)/.test(line) ? (/ WARNING /.test(line.slice(0, 40)) ? "warn" : "err") : "";
      return level ? '<span class="' + level + '">' + esc(line) + "</span>" : esc(line);
    }).join("\n") + "</pre>";
  }
  function renderDetail() {
    var leaf = selectedLeaf(), box = $("#detail");
    if (!leaf) { box.innerHTML = '<div class="empty">Select a test on the left to see its details</div>'; return; }
    if (leaf.test.kind === "measurement") return renderMeasurement(leaf.test, box);
    if (leaf.test.kind === "config") return renderConfig(leaf.test, box);
    renderUnit(leaf, box);
  }
  function configTestsOf(device) {
    return CONFIG.filter(function (t) { return t.device === device; });
  }
  function configTable(tests) {
    var rows = tests.map(function (t) {
      var s = t.stats;
      return '<tr style="cursor:pointer" data-open="' + esc(t.id) + '"><td><span class="dot ' + t.status + '"></span>' + esc(t.name) + tagsHtml(t, "variation") + "</td><td>" + cap(t.status) +
        '</td><td class="num">' + (s ? s.passed : "-") + '</td><td class="num">' + (s ? s.failed + (s.failed && expectsFailure(t) ? ' <span class="muted">expected</span>' : "") : "-") + '</td><td class="num">' + dur(t.duration) + "</td>" +
        (s ? metricCells(s) : SET.metrics.map(function () { return "<td>-</td>"; }).join("")) + "</tr>";
    }).join("");
    return "<h3>All configuration tests (statistics of passed readings, A)</h3>" +
      '<div class="table-wrap"><table><thead><tr><th>Test</th><th>Result</th><th>Passed</th><th>Failed</th><th>Run time</th>' + metricHeads() +
      "</tr></thead><tbody>" + rows + "</tbody></table></div>" +
      '<p class="muted">Click a row to open the test with its checks and graphs.</p>';
  }
  function renderConfig(t, box) {
    var rows = (t.checks || []).map(function (c) {
      return '<tr><td><span class="dot ' + (c.ok ? "passed" : "failed") + '"></span>' + esc(c.name) + "</td><td>" + esc(c.expected) + "</td><td>" + esc(c.actual) + "</td></tr>";
    }).join("");
    box.innerHTML = head(t, "Configuration tests" + (t.device ? " > " + cap(t.device) : ""), t.status) +
      (expectsFailure(t) && t.stats.failed ? '<div class="sbox expected">All ' + t.stats.failed +
        " failed readings are expected: this is a negative test, so it passed.</div>" : "") +
      "<h3>Configuration (changes from config.yaml)</h3><pre class=\"loglines\" translate=\"no\">" + esc(t.changes) + "</pre>" +
      (t.message ? "<h3>Reason given</h3><p>" + esc(t.message) + "</p>" : "") +
      (rows ? "<h3>Checks</h3><table><thead><tr><th>Check</th><th>Expected</th><th>Actual</th></tr></thead><tbody>" + rows + "</tbody></table>" : "") +
      (t.stats ? "<h3>Statistics (A, passed readings only)</h3>" + '<div class="table-wrap"><table><thead><tr><th>Passed</th><th>Failed</th>' + metricHeads() +
        '</tr></thead><tbody><tr><td class="num">' + t.stats.passed + '</td><td class="num">' + t.stats.failed + "</td>" + metricCells(t.stats) + "</tr></tbody></table></div>" : "") +
      (t.figure ? "<h3>Readings</h3>" + image(t.figure, "Readings of this test") : "") +
      (t.timing_figure ? "<h3>Timing</h3>" + image(t.timing_figure, "Gaps between the readings of this test") : "") +
      (t.figure ? graphHelp() : "");
  }
  function head(t, crumb, status) {
    return '<div class="crumb">' + esc(crumb) + "</div><h1>" + esc(t.name) + '</h1><div style="margin:8px 0">' + pill(status) + tagsHtml(t) +
      ' <span class="muted" style="margin-left:8px">' + dur(t.duration) + "</span>" +
      (t.csv ? ' <a class="csv" style="margin-left:12px" download="' + esc(t.id) + '.csv" href="' + t.csv + '">Download CSV</a>' : "") + "</div>";
  }
  function renderUnit(leaf, box) {
    var t = leaf.test, status = leaf.status;
    var devices = Object.keys(t.devices).map(function (d) {
      return '<span class="dot ' + t.devices[d] + '"></span>' + cap(d) + " &nbsp; ";
    }).join("");
    box.innerHTML = head(t, "Unit tests > " + t.group, status) +
      '<div style="margin:6px 0"><span class="tag">Requirement ' + esc(t.requirement) + '</span><span class="tag">' + esc(t.group) + "</span></div>" +
      '<h3>Description</h3><p>' + esc(t.requirement_title ? "Proves requirement " + t.requirement + ": " + t.requirement_title + "." : "Not mapped to a requirement.") + "</p>" +
      "<h3>Status details</h3>" + (t.status === "failed" ? '<pre class="sbox failed">' + esc(t.message) + "</pre>"
        : t.status === "skipped" ? '<div class="sbox note">Skipped: ' + esc(t.message || "") + "</div>" : '<div class="sbox passed">Test passed. No failure message.</div>') +
      (devices ? "<h3>Ran for these ammeters</h3><p>" + devices + "</p>" : "") +
      '<h3>Test method</h3><dl class="kv"><dt>Class</dt><dd>' + esc(t.group) + "</dd><dt>Method</dt><dd>" + esc(t.method) +
      "</dd><dt>Id</dt><dd>" + esc(t.id) + "</dd><dt>Duration</dt><dd>" + dur(t.duration) + "</dd></dl>";
  }
  function renderMeasurement(m, box) {
    var s = m.stats, failed = m.readings.filter(function (r) { return r.status === "failed"; });
    var configTests = configTestsOf(m.device);
    box.innerHTML = head(m, "Measurement runs > " + cap(m.device), m.status) +
      '<div style="margin:6px 0"><span class="tag">Port ' + esc(m.port) + '</span><span class="tag">Range ' + (m.range ? m.range[0] + ".." + m.range[1] : "-") +
      ' A</span><span class="tag" translate="no">' + esc(m.command) + "</span></div>" +
      '<div class="tabs"><a data-tab="ov" class="on">Overview</a><a data-tab="ex">Execution (' + m.readings.length + ' readings)</a><a data-tab="lg">Logs (' +
      m.log.length + ')</a><a data-tab="hi">History</a></div><div id="tab"></div>';
    var tabs = {
      ov: function () {
        var pr = s.attempts ? Math.round(100 * s.passed / s.attempts) + " %" : "-";
        return "<h3>Status details</h3>" + (m.error ? '<p class="error"><strong>Problem:</strong> ' + esc(m.error) + "</p>" : "") +
          (failed.length ? '<div class="sbox failed">' + failed.length + " of " + s.attempts + " readings failed. First: cycle " + failed[0].cycle + " - " + esc(failed[0].error || "failed") + "</div>"
            : '<div class="sbox passed">' + (m.summary ? "Sanity run with config.yaml: all " : "All ") + s.attempts + " readings passed the range check.</div>") +
          (m.expectation.length ? '<h3>Scenario expectations</h3><table class="scenario-expect"><thead><tr><th>Check</th><th>Expected</th><th>Actual</th></tr></thead><tbody>' +
            m.expectation.map(function (c) {
              return '<tr><td><span class="dot ' + (c.ok ? "passed" : "failed") + '"></span>' + esc(c.name) + "</td><td>" + esc(c.expected) + "</td><td>" + esc(c.actual) + "</td></tr>";
            }).join("") + "</tbody></table>" : "") +
          (configTests.length ? configTable(configTests) :
            "<h3>Statistics (A, passed readings only)</h3>" +
            '<div class="table-wrap"><table><thead><tr><th>Passed</th><th>Failed</th><th>Pass rate</th>' + metricHeads() + '</tr></thead><tbody><tr><td class="num">' +
            s.passed + '</td><td class="num">' + s.failed + '</td><td class="num">' + pr + "</td>" + metricCells(s) + "</tr></tbody></table></div>" +
            "<h3>Graph</h3>" + figureBlock(m) + graphHelp()) +
          "<h3>Parameters</h3><dl class=\"kv\"><dt>Sampling</dt><dd>" + esc(m.sampling.mode) + ", " + esc(m.sampling.attempts) + " attempts" + (m.sampling.frequency_hz ? " at " + esc(m.sampling.frequency_hz) + " Hz" : ", no pacing") +
          "</dd><dt>Measured rate</dt><dd>" + fmt(m.sampling.measured_rate_hz) + " readings/s</dd><dt>Stopped early</dt><dd>" + (m.sampling.stopped_early ? "yes" : "no") + "</dd></dl>";
      },
      ex: function () {
        return '<p class="muted">Each reading is one step.</p>' + m.readings.map(function (r) {
          return '<div class="step ' + r.status + '"><span class="n">#' + r.cycle + '</span><span class="dot ' + r.status + '" style="margin-top:5px"></span><span class="v">' +
            (r.value == null ? "-" : fmt(r.value) + " A") + '</span><span class="t">' + (r.seconds == null ? "" : r.seconds.toFixed(2) + " s") + "</span><span>" +
            (r.status === "failed" ? esc((r.fault ? r.fault + ": " : "") + (r.error || "failed")) : "") + "</span></div>";
        }).join("");
      },
      lg: function () {
        return '<p class="muted">Key events of this ammeter from the run log (per-reading DEBUG lines stay in the log file).</p>' + logHtml(m.log);
      },
      hi: function () {
        if (m.history.length < 2) return '<p class="empty">Only this run is shown. Set analysis.visualization.history_runs_to_compare above 1 to compare earlier runs.</p>';
        return '<div class="table-wrap"><table><thead><tr><th>Run</th><th>Passed</th><th>Failed</th>' + metricHeads() + "</tr></thead><tbody>" +
          m.history.map(function (h) {
            return "<tr><td>" + esc(h.label) + (h.latest ? " (latest)" : "") + '</td><td class="num">' + h.stats.passed + '</td><td class="num">' + h.stats.failed + "</td>" + metricCells(h.stats) + "</tr>";
          }).join("") + "</tbody></table></div>";
      }
    };
    function show(name) {
      $("#tab").innerHTML = tabs[name]();
      document.querySelectorAll("#detail .tabs a").forEach(function (a) { a.classList.toggle("on", a.dataset.tab === name); });
      box.querySelectorAll("#tab [data-open]").forEach(function (row) {
        row.onclick = function () {
          state.selected = row.dataset.open;
          state.open[cap(m.device) + " / Configuration tests"] = true;
          renderTree(); renderDetail();
        };
      });
    }
    document.querySelectorAll("#detail .tabs a").forEach(function (a) { a.onclick = function () { show(a.dataset.tab); }; });
    show("ov");
  }

  /* ---------- log and findings ---------- */
  function renderLog() {
    $("#page-log").innerHTML = "<h1>Run log</h1>" + (RUN.log_file ? '<div class="muted" translate="no">logs/' + esc(RUN.log_file) + "</div>" : "") +
      (D.log.length ? '<p class="muted">Key events of the run: tests, fault plan, every failed reading with its reason, and the result per device. Per-reading DEBUG lines stay in the log file.</p>' + logHtml(D.log)
        : '<p class="empty">No readable log for this run.</p>');
  }

  function renderFindings() {
    var order = { high: 0, medium: 1, low: 2 };
    $("#page-findings").innerHTML = "<h1>Findings in the supplied code</h1>" +
      '<p class="muted">Problems noticed in the code we were given, and what was changed. ' +
      "<code>git diff</code> against the first commit of this folder shows every change.</p>" +
      D.findings.slice().sort(function (a, b) { return order[a.severity] - order[b.severity]; }).map(function (f) {
        return '<div class="card" style="margin-top:14px"><h2><span class="tag">' + esc(f.id) + "</span>" + esc(f.title) + ' <span class="pill sev-' + esc(f.severity) + '">' +
          cap(esc(f.severity)) + '</span></h2><dl class="kv"><dt>Problem</dt><dd>' + esc(f.problem) + "</dd><dt>Fixed by</dt><dd>" + esc(f.fix) +
          '</dd><dt>Where</dt><dd translate="no"><code>' + esc(f.where) + "</code></dd></dl></div>";
      }).join("");
    $('#nav a[data-page="findings"]').textContent = "Findings (" + D.findings.length + ")";
  }

  /* ---------- navigation ---------- */
  function navigate(page) {
    document.querySelectorAll("#nav a").forEach(function (a) { a.classList.toggle("on", a.dataset.page === page); });
    document.querySelectorAll(".page").forEach(function (p) { p.classList.toggle("on", p.id === "page-" + page); });
    if (page === "suites") { renderTree(); renderDetail(); }
  }
  document.querySelectorAll("#nav a").forEach(function (a) { a.onclick = function () { navigate(a.dataset.page); }; });
  $("#search").oninput = function (e) { state.query = e.target.value; renderTree(); };
  $("#group-mode").onchange = function (e) { state.mode = e.target.value; state.selected = null; selectDefault(); renderTree(); renderDetail(); };
  function selectDefault() {
    var leaves = leavesFor(state.mode);
    var first = leaves.filter(function (l) { return l.status === "failed"; })[0] || leaves.filter(function (l) { return l.test.kind === "measurement"; })[0] || leaves[0];
    state.selected = first ? first.key : null;
  }
  selectDefault();
  overview(); renderLog(); renderFindings(); renderTree(); renderDetail();
})();
