(function () {
  var root = document.getElementById("app");
  if (!DATA || !DATA.by_review) {
    root.innerHTML = '<p class="status error">The records did not load. Rebuild the page with python -m calder_abm.pipeline.</p>';
    return;
  }
  var state = {
    page: "Pipeline",
    review: DATA.reviews[DATA.reviews.length - 1],
    compare: DATA.reviews[0],
    q: "",
    tier: "",
    attention: "",
    stage: "",
    list: "",
    fit: "",
    account: null,
    tour: 0,
    showTour: false
  };
  var pages = ["Pipeline", "Account", "Executive summary", "Marketing", "Then and now", "Data quality", "Failure modes"];
  var tourSteps = [
    "This pack is a record of what happened. It is not a forecast.",
    "Known means the line is on a source record. Inferred means a written rule reached a conclusion. Unknown means the question is still open.",
    "A company counts on a review date only when the event happened on or before that date and the record had arrived by that date.",
    "Outreach and ads are exposure, not interest. A probable company match does not move the stage you see.",
    "Marketing figures are associations. They do not show that a program caused a sale.",
    "The marketing measures are counts. Pipeline value adds recorded fees. It is not a weighted forecast.",
    "Attention points add up written rules. They say who to look at first. They are not a probability. A company outside the profile stays on the list.",
    DATA.copy.notes_caveat
  ];
  // One blue ramp, light to dark along the pursuit. Stalled and Lost are grey: they are not further along.
  var stageColors = {
    "Target": "#d3e1ee", "Aware": "#b9cfe3", "Interested": "#9cbbd7", "Qualified Lead": "#7aa3c8",
    "Active Conversation": "#5a89b5", "Proposal / RFP": "#3f6f9d", "Verbal Commitment": "#2a567f", "Signed Agreement": "#123450",
    "Stalled": "#aab2bd", "Lost": "#6b7482"
  };
  var lightStages = {"Target": 1, "Aware": 1, "Interested": 1, "Qualified Lead": 1, "Stalled": 1};
  var trendLook = {
    "Progressing": ["good", "▲"], "Steady": ["steady", "▶"], "Slowing": ["warn", "▼"], "Stalled": ["bad", "■"], "Unclear": ["", "?"]
  };
  var attentionLook = {
    "Act now": "bad", "Push": "warn", "Find out": "steady", "Nurture": "", "Reduce spend": "", "Won": "good"
  };
  var confidenceDots = {"High": 3, "Medium": 2, "Low": 1, "Insufficient evidence": 0};

  function esc(value) {
    return String(value == null ? "" : value)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }
  function money(n) {
    if (n == null || n === "") return "";
    return "$" + Number(n).toLocaleString("en-US");
  }
  function feeLabel(n) {
    if (n == null || n === "" || Number(n) <= 0) return "fee not recorded";
    return money(n);
  }
  function pretty(iso) {
    if (!iso) return "";
    var parts = iso.split("-");
    var months = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
    return months[Number(parts[1]) - 1] + " " + Number(parts[2]) + ", " + parts[0];
  }
  function shortDate(iso) {
    if (!iso) return "";
    var parts = iso.split("-");
    var months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
    return months[Number(parts[1]) - 1] + " " + Number(parts[2]) + ", " + parts[0];
  }
  function reviewLabel(iso) {
    var months = {"2025-03-31": 6, "2025-09-30": 12, "2026-03-31": 18, "2026-09-30": 24};
    return pretty(iso) + (months[iso] ? " (month " + months[iso] + ")" : "");
  }
  function pack() { return DATA.by_review[state.review]; }
  function rows() {
    return pack().rows.filter(function (row) {
      if (state.q && row.name.toLowerCase().indexOf(state.q.toLowerCase()) < 0) return false;
      if (state.tier && row.tier !== state.tier) return false;
      if (state.attention && row.attention !== state.attention) return false;
      if (state.stage && row.stage !== state.stage) return false;
      if (state.list === "on" && !row.on_list) return false;
      if (state.list === "off" && row.on_list) return false;
      if (state.fit && row.icp_fit !== state.fit) return false;
      return true;
    });
  }
  function counts(list) {
    var map = {};
    DATA.stages.forEach(function (stage) { map[stage.id] = 0; });
    list.forEach(function (row) { map[row.stage] = (map[row.stage] || 0) + 1; });
    return map;
  }
  function openAccount(id) {
    state.account = id;
    state.page = "Account";
    draw();
    window.scrollTo(0, 0);
  }

  // ---------------------------------------------------------------- small pieces
  function stageChip(row) {
    var color = stageColors[row.stage] || "#6b7482";
    return '<span class="chip stage' + (lightStages[row.stage] ? " light" : "") + '" style="--seg:' + color + '">' + esc(row.label) + '</span>';
  }
  function trendChip(trend) {
    var look = trendLook[trend] || ["", ""];
    return '<span class="chip ' + look[0] + '"><span class="g">' + look[1] + '</span>' + esc(trend) + '</span>';
  }
  function confidenceMark(confidence) {
    var n = confidenceDots[confidence];
    if (n == null) return esc(confidence);
    var dots = "";
    for (var i = 0; i < 3; i++) dots += '<span class="' + (i < n ? "on" : "off") + '">●</span>';
    return '<span class="dots" aria-hidden="true">' + dots + '</span> ' + esc(confidence);
  }
  function attentionChip(attention) {
    return '<span class="chip ' + (attentionLook[attention] || "") + '">' + esc(attention) + '</span>';
  }
  function pointsCell(score) {
    var n = Number(score) || 0;
    var width = Math.max(0, Math.min(100, n));
    return '<span class="points"><span class="barwrap"><span class="fill" style="width:' + width + '%"></span></span><b>' + esc(score) + '</b></span>';
  }
  function about(keys, extra) {
    var lines = keys.map(function (key) { return '<p>' + esc(DATA.copy[key]) + '</p>'; }).join("") + (extra || "");
    return '<div class="about"><h4>About these figures</h4>' + lines + '</div>';
  }

  function csv() {
    var header = ["Company", "Stage", "Stage guide", "Attention points", "Band", "Profile", "Trend", "Confidence", "Attention", "Next action", "Who", "Why"];
    var lines = [header.join(",")];
    rows().forEach(function (row) {
      lines.push([row.name, row.label, row.stage_guide == null ? "" : row.stage_guide, row.score, row.band, row.icp_fit, row.trend, row.confidence, row.attention, row.title, row.who, row.reason].map(function (cell) {
        return '"' + String(cell || "").replace(/"/g, '""') + '"';
      }).join(","));
    });
    var blob = new Blob([lines.join("\n")], {type: "text/csv"});
    var link = document.createElement("a");
    link.href = URL.createObjectURL(blob);
    link.download = "calder-hollis-" + state.review + ".csv";
    link.click();
  }
  function chrome() {
    var nav = pages.map(function (page) {
      return '<button type="button" data-page="' + esc(page) + '"' + (state.page === page ? ' aria-current="page"' : "") + '>' + esc(page) + '</button>';
    }).join("");
    var dates = DATA.reviews.map(function (date) {
      return '<option value="' + date + '"' + (date === state.review ? " selected" : "") + '>' + esc(reviewLabel(date)) + '</option>';
    }).join("");
    var showFilters = state.page === "Pipeline" || state.page === "Account";
    return '<div class="chrome"><div class="bar nav">' + nav +
      '<button type="button" class="ghost" id="tour">How it works</button></div></div>' +
      '<div class="filters">' +
      '<label>Review date <select id="review">' + dates + '</select></label>' +
      '<input id="q" type="search" placeholder="Search companies" value="' + esc(state.q) + '"' + (showFilters ? "" : ' hidden') + '>' +
      '<select id="tier"' + (showFilters ? "" : ' hidden') + '><option value="">All tiers</option><option>Strategic</option><option>Priority</option><option>Watch</option></select>' +
      '<select id="attention"' + (showFilters ? "" : ' hidden') + '><option value="">All attention</option><option>Won</option><option>Find out</option><option>Act now</option><option>Push</option><option>Reduce spend</option><option>Nurture</option></select>' +
      '<select id="stage"' + (showFilters ? "" : ' hidden') + '><option value="">All stages</option>' + DATA.stages.map(function (s) { return '<option value="' + esc(s.id) + '">' + esc(s.display) + '</option>'; }).join("") + '</select>' +
      '<select id="list"' + (showFilters ? "" : ' hidden') + '><option value="">All companies</option><option value="on">On the target list</option><option value="off">Not on the original list</option></select>' +
      '<select id="fit"' + (showFilters ? "" : ' hidden') + '><option value="">All profiles</option><option>Strong fit</option><option>Partial fit</option><option>Outside the profile</option><option>Not enough profile data</option></select>' +
      '<button type="button" class="plain" id="csv"' + (showFilters ? "" : ' hidden') + '>Export CSV</button>' +
      '</div>';
  }
  function stageBar(list, interactive) {
    var map = counts(list);
    var total = list.length || 1;
    var segs = DATA.stages.map(function (stage) {
      var n = map[stage.id] || 0;
      var pct = (n / total) * 100;
      var pressed = state.stage === stage.id;
      var dim = state.stage && !pressed ? " dim" : "";
      var label = pct > 6 ? n : "";
      return '<button type="button" class="seg' + dim + '" style="--seg:' + stageColors[stage.id] + ';flex:' + (n || 0.001) + ' 1 0;' + (lightStages[stage.id] ? 'color:#1a2230' : '') + '" data-stage="' + esc(stage.id) + '" aria-pressed="' + pressed + '" title="' + esc(stage.display) + ': ' + n + '">' + label + '</button>';
    }).join("");
    var legend = DATA.stages.map(function (stage) {
      return '<button type="button" data-stage="' + esc(stage.id) + '" aria-pressed="' + (state.stage === stage.id) + '"><span class="swatch" style="--seg:' + stageColors[stage.id] + '"></span><b>' + (map[stage.id] || 0) + '</b> ' + esc(stage.display) + '</button>';
    }).join("");
    return '<div class="stagebar"><div class="track">' + segs + '</div><div class="legend">' + legend + '</div></div>';
  }


  // ---------------------------------------------------------------- charts (inline SVG, counts only)
  function svgText(x, y, text, cls, anchor) {
    return '<text x="' + x + '" y="' + y + '" class="' + (cls || "") + '"' + (anchor ? ' text-anchor="' + anchor + '"' : '') + '>' + esc(text) + '</text>';
  }
  function dayNumber(iso) { return Date.UTC(+iso.slice(0, 4), +iso.slice(5, 7) - 1, +iso.slice(8, 10)) / 86400000; }
  function stagesOverTime() {
    // One stacked bar per review date. Each segment is a count of companies at that stage on that date.
    var W = 720, H = 220, left = 36, top = 16, bottom = 40, right = 16;
    var dates = DATA.reviews;
    var total = Math.max.apply(null, dates.map(function (d) { return DATA.by_review[d].rows.length; }).concat([1]));
    var plotH = H - top - bottom, plotW = W - left - right;
    var slot = plotW / dates.length, barW = Math.min(96, slot * 0.7);
    var bars = dates.map(function (date, i) {
      var map = counts(DATA.by_review[date].rows);
      var x = left + slot * i + (slot - barW) / 2, y = top + plotH, parts = "";
      DATA.stages.forEach(function (stage) {
        var n = map[stage.id] || 0; if (!n) return;
        var h = (n / total) * plotH; y -= h;
        parts += '<rect x="' + x + '" y="' + (y + 1) + '" width="' + barW + '" height="' + Math.max(0, h - 2) + '" fill="' + stageColors[stage.id] + '" rx="1"><title>' + esc(stage.display + ': ' + n + ' on ' + pretty(date)) + '</title></rect>';
        if (h > 14) parts += svgText(x + barW / 2, y + h / 2 + 4, n, "lbl" + (lightStages[stage.id] ? " dark" : ""), "middle");
      });
      return parts + svgText(x + barW / 2, H - bottom + 16, shortDate(date), "axis", "middle") +
        svgText(x + barW / 2, H - bottom + 30, DATA.by_review[date].rows.length + " companies", "axis faint", "middle");
    }).join("");
    var legend = DATA.stages.map(function (stage) {
      return '<span><i class="swatch" style="--seg:' + stageColors[stage.id] + '"></i>' + esc(stage.display) + '</span>';
    }).join("");
    return '<figure class="chart"><svg viewBox="0 0 ' + W + ' ' + H + '" role="img" aria-label="Companies at each stage on the four review dates">' +
      '<line x1="' + left + '" y1="' + (top + plotH) + '" x2="' + (W - right) + '" y2="' + (top + plotH) + '" class="base"/>' + bars + '</svg>' +
      '<figcaption><span class="legend">' + legend + '</span></figcaption></figure>';
  }
  function countBars(measures) {
    // Five counts from the records on this date. They are not nested, so this is not a funnel and no rate is drawn.
    var keys = [["leads", "Leads"], ["mqls", "Marketing-qualified"], ["sqls", "Sales-qualified"], ["opportunities", "With an opportunity"], ["deals", "Signed"]];
    var rows = keys.map(function (pair) {
      var found = measures.filter(function (m) { return m.scope === "firm" && !m.window_days && m.key === pair[0]; })[0];
      return {label: pair[1], n: found ? Number(firstNumber(found.value).replace(/,/g, "")) || 0 : null, text: found ? found.value : ""};
    }).filter(function (r) { return r.n !== null; });
    if (!rows.length) return "";
    var W = 720, rowH = 30, left = 150, right = 60, H = rows.length * rowH + 12;
    var max = Math.max.apply(null, rows.map(function (r) { return r.n; }).concat([1]));
    var bars = rows.map(function (r, i) {
      var y = 6 + i * rowH, w = ((W - left - right) * r.n) / max;
      return svgText(left - 10, y + 19, r.label, "axis", "end") +
        '<rect x="' + left + '" y="' + (y + 6) + '" width="' + Math.max(2, w) + '" height="16" rx="2" class="bar"><title>' + esc(r.text) + '</title></rect>' +
        svgText(left + w + 8, y + 19, r.n, "val");
    }).join("");
    return '<figure class="chart"><svg viewBox="0 0 ' + W + ' ' + H + '" role="img" aria-label="Counts of companies on this date">' + bars + '</svg>' +
      '<figcaption>Counts of companies on ' + esc(pretty(state.review)) + '. Each line is its own count; they are not steps of one funnel, and no rate is drawn from them.</figcaption></figure>';
  }
  function spendVsReach(programs, measures) {
    // One row per program, largest budget first. The bar is companies touched in the last 330 days. Association only.
    var rows = programs.map(function (p) {
      var found = measures.filter(function (m) { return m.scope === p.program_id && m.key === "companies_touched" && m.window_days === 330; })[0];
      return {name: p.name, spend: Number(p.spend) || 0, n: found ? Number(firstNumber(found.value).replace(/,/g, "")) || 0 : 0, text: found ? found.value : "", verdict: p.verdict};
    }).sort(function (a, b) { return b.spend - a.spend || a.name.localeCompare(b.name); });
    if (!rows.length) return "";
    var W = 760, rowH = 28, left = 310, right = 130, H = rows.length * rowH + 28;
    var max = Math.max.apply(null, rows.map(function (r) { return r.n; }).concat([1]));
    var body = rows.map(function (r, i) {
      var y = 20 + i * rowH, w = ((W - left - right) * r.n) / max;
      return svgText(left - 10, y + 18, r.name, "axis-ink", "end") + svgText(left - 10, y + 18, "", "axis") +
        svgText(10, y + 18, money(r.spend), "axis faint", "start") +
        '<rect x="' + left + '" y="' + (y + 6) + '" width="' + Math.max(2, w) + '" height="14" rx="2" class="bar' + (r.n ? '' : ' empty') + '"><title>' + esc(r.text || (r.name + ': 0 companies touched in the last 330 days')) + '</title></rect>' +
        svgText(left + Math.max(2, w) + 8, y + 18, r.n, "val") +
        svgText(W - 6, y + 18, r.verdict, "axis faint", "end");
    }).join("");
    return '<figure class="chart"><svg viewBox="0 0 ' + W + ' ' + H + '" role="img" aria-label="Companies touched by each program in the last 330 days, programs ordered by budget">' +
      svgText(10, 12, "budget on file", "axis faint") + svgText(left, 12, "companies touched in the last 330 days", "axis faint") + svgText(W - 6, 12, "verdict", "axis faint", "end") + body + '</svg>' +
      '<figcaption>Programs in order of budget, largest first. A touch is a recorded signal for the program; it is not a sale. The picture shows an association only.</figcaption></figure>';
  }
  function companyChart(detail, review) {
    // The company's record on a time line: stage steps above, each counted record as a dot below.
    var signals = detail.signals.filter(function (r) { return r.occurred_at && r.received_at && r.occurred_at <= review && r.received_at <= review; });
    var history = (detail.history[review] || []).filter(function (h) { return h.occurred_at && h.occurred_at <= review; });
    if (!signals.length) return "";
    var order = {}; DATA.stages.forEach(function (s, i) { order[s.id] = i; });
    var first = Math.min.apply(null, signals.map(function (r) { return dayNumber(r.occurred_at); }).concat(history.map(function (h) { return dayNumber(h.occurred_at); })));
    var last = dayNumber(review), span = Math.max(30, last - first);
    var W = 720, H = 170, left = 16, right = 16, stepTop = 14, stepH = 70, dotY = 128;
    function X(d) { return left + ((d - first) / span) * (W - left - right); }
    var activeStages = DATA.stages.filter(function (s) { return s.id !== "Stalled" && s.id !== "Lost"; });
    function Y(stage) { var i = activeStages.map(function (s) { return s.id; }).indexOf(stage); return i < 0 ? stepTop + stepH : stepTop + stepH - (i / Math.max(1, activeStages.length - 1)) * stepH; }
    var steps = "", labels = "";
    history.sort(function (a, b) { return a.occurred_at < b.occurred_at ? -1 : 1; });
    history.forEach(function (h, i) {
      var x1 = X(dayNumber(h.occurred_at)), x2 = i + 1 < history.length ? X(dayNumber(history[i + 1].occurred_at)) : X(last), y = Y(h.stage);
      steps += '<line x1="' + x1 + '" x2="' + x2 + '" y1="' + y + '" y2="' + y + '" class="step" style="stroke:' + stageColors[h.stage] + '"><title>' + esc(h.label + ' from ' + pretty(h.occurred_at)) + '</title></line>';
      if (i + 1 < history.length) steps += '<line x1="' + x2 + '" x2="' + x2 + '" y1="' + y + '" y2="' + Y(history[i + 1].stage) + '" class="step faint"/>';
      if (i === history.length - 1 || x2 - x1 > 90) labels += svgText(Math.min(x1 + 4, W - right - 60), y - 5, h.label, "axis", "start");
    });
    var dots = signals.map(function (r) {
      var cls = r.read_by === "ai" ? "dot ai" : (r.counts_for_stage ? "dot" : "dot soft");
      return '<circle cx="' + X(dayNumber(r.occurred_at)) + '" cy="' + dotY + '" r="4.5" class="' + cls + '"><title>' + esc(pretty(r.occurred_at) + ': ' + r.summary) + '</title></circle>';
    }).join("");
    var yearTicks = "";
    for (var y = +signals[0].occurred_at.slice(0, 4); y <= +review.slice(0, 4); y++) {
      var d = dayNumber(y + "-01-01"); if (d < first || d > last) continue;
      yearTicks += '<line x1="' + X(d) + '" x2="' + X(d) + '" y1="' + (stepTop - 4) + '" y2="' + (dotY + 10) + '" class="grid"/>' + svgText(X(d) + 4, dotY + 26, y, "axis faint");
    }
    return '<figure class="chart"><svg viewBox="0 0 ' + W + ' ' + H + '" role="img" aria-label="The company record on a time line">' + yearTicks +
      '<line x1="' + left + '" x2="' + (W - right) + '" y1="' + dotY + '" y2="' + dotY + '" class="base"/>' + steps + labels + dots +
      svgText(W - right, dotY + 26, "review " + shortDate(review), "axis faint", "end") + '</svg>' +
      '<figcaption>Stage steps above, one dot per record below (' + signals.length + ' records that had happened and arrived by this date). Darker dots count toward the stage; amber ones were read by AI. Hover a dot for the record.</figcaption></figure>';
  }
  // ---------------------------------------------------------------- pages
  function pipeline() {
    var all = pack().rows;
    var list = rows();
    var head = '<div class="pagehead"><h2>' + esc(all.length) + ' companies on ' + esc(pretty(state.review)) + '</h2>' +
      '<span class="count">' + (list.length === all.length ? 'Sorted by attention points' : esc(list.length) + ' match the filter') + (state.stage ? ' · <button type="button" class="ghost" id="clear-stage" style="padding:0;border:0;background:none;color:var(--blue)">show all stages</button>' : '') + '</span></div>';
    if (!list.length) return head + stageBar(all) + '<p class="empty">No company matches this filter.</p>' + about(["not_forecast", "stage_guide", "priority_score"]);
    var ordered = list.slice().sort(function (a, b) { return (b.score || 0) - (a.score || 0) || a.name.localeCompare(b.name); });
    var body = ordered.map(function (row) {
      var off = row.on_list ? "" : '<span class="sub">Not on the original target list</span>';
      var guide = row.stage_guide == null ? "" : '<span class="sub">Stage guide ' + esc(row.stage_guide) + '</span>';
      return '<tr class="clickable" data-id="' + esc(row.account_id) + '">' +
        '<td data-label="Company"><span class="company">' + esc(row.name) + '</span>' + off + '</td>' +
        '<td data-label="Stage">' + stageChip(row) + guide + '</td>' +
        '<td data-label="Attention points" class="num">' + pointsCell(row.score) + '<span class="sub">' + esc(row.band) + '</span></td>' +
        '<td data-label="Profile">' + esc(row.icp_fit) + '</td>' +
        '<td data-label="Trend">' + trendChip(row.trend) + '</td>' +
        '<td data-label="Confidence">' + confidenceMark(row.confidence) + '</td>' +
        '<td data-label="Attention">' + attentionChip(row.attention) + '</td>' +
        '<td data-label="Next step"><span class="next">' + esc(row.title) + '</span></td></tr>';
    }).join("");
    return head + stageBar(all) +
      '<div class="tablewrap"><table><thead><tr><th>Company</th><th>Stage</th><th class="num">Attention points</th><th>Profile</th><th>Trend</th><th>Confidence</th><th>Attention</th><th>Next step</th></tr></thead><tbody>' + body + '</tbody></table></div>' +
      about(["not_forecast", "stage_guide", "priority_score"]);
  }

  function traceCard(current) {
    var trace = current.trace || {};
    if (!trace.stage) return "";
    var words = DATA.trace_words || {};
    var rules = DATA.trace_rules || {};
    var records = DATA.trace_records || {};
    function recordLines(ids) {
      var found = (ids || []).map(function (id) { return records[String(id)]; }).filter(Boolean);
      found.sort(function (a, b) { return (a.occurred_at + a.id) < (b.occurred_at + b.id) ? -1 : 1; });
      var shown = found.slice(-4);
      var lines = shown.map(function (r) {
        var tags = (r.assertion ? ' <span class="tag claim">' + esc(r.assertion) + '</span>' : '') +
          (r.read_by_ai ? ' <span class="tag ai">read by AI, needs review</span>' : '') + (r.probable ? ' <span class="tag warn">probable match</span>' : '');
        var facts = [];
        if (r.opportunity_id) facts.push('Opportunity: ' + (r.opportunity ? esc(r.opportunity) + ' (' + esc(r.opportunity_id) + ')' : esc(r.opportunity_id) + ', ' + esc(words.opportunity_missing || "not in the deal file")));
        if (r.received_at) facts.push('Arrived ' + esc(shortDate(r.received_at)));
        return '<div class="rec"><span class="when">' + esc(shortDate(r.occurred_at)) + '</span><div><b>' + esc(r.label) + '</b>' + tags +
          (r.quote ? '<br><q>' + esc(r.quote) + '</q>' : '') +
          (facts.length ? '<span class="src">' + facts.join(' · ') + '</span>' : '') +
          '<span class="src">' + esc(r.basis) + '. ' + esc(r.file) + ' row ' + esc(r.row) + (r.reference ? ', ' + esc(r.reference) : '') + '. ' + esc(r.method) + '.</span></div></div>';
      }).join("");
      var more = found.length > shown.length ? '<p class="note">' + (found.length - shown.length) + ' earlier records also support this.</p>' : '';
      var allSeller = found.length >= 2 && found.every(function (r) { return r.seller; });
      var note = allSeller ? '<p class="note">' + esc(words.not_independent_page || "") + '</p>' : '';
      if (!found.length) return '<p class="note">' + esc(words.no_record || "") + '</p>';
      return lines + more + note;
    }
    function part(title, value, rule, ruleText, ids) {
      return '<div class="part"><h4>' + esc(title) + ': ' + esc(value) + ' <span class="tag">' + esc(rule) + '</span></h4>' +
        (ruleText ? '<p class="rule">Rule: ' + esc(ruleText) + '</p>' : '') + recordLines(ids) + '</div>';
    }
    var action = trace.action || {};
    var confidence = (trace.confidence || []).map(function (item) {
      return part("Confidence", current.confidence, item.rule, rules[item.rule] || "", item.ids);
    }).join("");
    return '<details class="card trace"><summary>' + esc(words.heading || "How we got here") + ' <span class="sub">every line points to its record</span></summary><div class="inner">' +
      '<p class="note">' + esc(words.lede || "") + '</p>' +
      part("Next step", current.title, action.rule, rules["match:" + action.match] || "", action.ids) +
      part("Stage", current.label, (trace.stage || {}).rule, rules[(trace.stage || {}).rule] || "", (trace.stage || {}).ids) +
      part("Trend", current.trend, (trace.trend || {}).rule, rules[(trace.trend || {}).rule] || "", (trace.trend || {}).ids) +
      confidence + '</div></details>';
  }
  function draftCard(current) {
    var draft = current.draft || {};
    if (!draft.status) return "";
    if (draft.status !== "draft") {
      var why = draft.status === "rejected" ? "It failed a check: " + esc(draft.problems || "") + "." : (draft.status === "invalid" ? "The answer was invalid." : "No saved answer.");
      return '<div class="card"><h3>Why this step, written by AI</h3><p class="note">Not shown. ' + why + ' The playbook step above stands.</p></div>';
    }
    var reasons = (draft.reasons || []).map(function (item) {
      return '<li>' + esc(item.text) + ' <span class="tag">' + esc((item.record_ids || []).join(", ")) + '</span></li>';
    }).join("");
    var records = (draft.records || []).map(function (row) {
      return '<li><b>' + esc(row.id) + '</b> ' + esc(pretty(row.date)) + ' — ' + esc(row.summary) + '</li>';
    }).join("");
    var questions = (draft.open_questions || []).map(function (row) {
      return '<li><b>' + esc(row.id) + '</b> ' + esc(row.text) + '</li>';
    }).join("");
    return '<div class="card"><h3>Why this step, written by AI</h3>' +
      '<p class="note">' + esc(draft.label || "") + '</p>' +
      '<p style="margin:8px 0">' + esc(draft.summary || "") + '</p>' +
      (reasons ? '<ul class="ticks">' + reasons + '</ul>' : '') +
      (records ? '<p style="margin-top:10px"><b>Records cited</b></p><ul>' + records + '</ul>' : '') +
      (questions ? '<p style="margin-top:10px"><b>Still open</b></p><ul>' + questions + '</ul>' : '') +
      '</div>';
  }
  function accountPage() {
    var list = rows();
    var current = list.filter(function (row) { return row.account_id === state.account; })[0] || list[0];
    if (!current) return '<p class="empty">No company matches this filter. Clear the search to open a company.</p>';
    state.account = current.account_id;
    var detail = DATA.details[current.account_id];
    var options = list.map(function (row) {
      return '<option value="' + esc(row.account_id) + '"' + (row.account_id === current.account_id ? " selected" : "") + '>' + esc(row.name) + '</option>';
    }).join("");
    var statements = (detail.statements[state.review] || []).map(function (row) {
      var kind = String(row.kind || "").toLowerCase();
      return '<li><span class="kind ' + esc(kind) + '">' + esc(row.kind.charAt(0) + row.kind.slice(1).toLowerCase()) + '</span><span>' + esc(row.text) + '</span></li>';
    }).join("") || "<li>No statements for this date.</li>";
    var measures = (detail.measurements[state.review] || []).map(function (row) {
      return '<p style="margin:0 0 6px"><b>' + row.window_days + '-day view.</b> ' + esc(row.summary) + '</p>';
    }).join("");
    // A person whose first dated record is later than the review date is not shown yet.
    var people = detail.contacts.filter(function (person) {
      return !person.first_known || person.first_known <= state.review;
    }).map(function (person) {
      var bits = [];
      if (!person.seen_by_marketing && person.influential) bits.push("not seen by marketing");
      if (person.stale) bits.push("stale contact");
      if (person.left_date) bits.push("left " + pretty(person.left_date));
      return '<li><b>' + esc(person.name) + '</b><span>' + esc(person.role) + '</span>' + (bits.length ? '<span class="tag">' + esc(bits.join(", ")) + '</span>' : '') + '</li>';
    }).join("");
    var opps = detail.opportunities.map(function (opp) {
      var revisions = (opp.revisions || []).filter(function (row) {
        var occurred = (row.occurred_at || "").slice(0, 10);
        var received = (row.received_at || "").slice(0, 10);
        return occurred && received && occurred <= state.review && received <= state.review;
      });
      if (!revisions.length) return "";
      revisions.sort(function (a, b) {
        if (a.occurred_at !== b.occurred_at) return a.occurred_at < b.occurred_at ? -1 : 1;
        if (a.received_at !== b.received_at) return a.received_at < b.received_at ? -1 : 1;
        return (a.record_id || 0) - (b.record_id || 0);
      });
      var fee = null;
      revisions.forEach(function (row) {
        if (row.fee != null && row.fee !== "" && Number(row.fee) > 0) fee = Number(row.fee);
      });
      return '<li><b>' + esc(opp.name) + '</b><span>' + esc(feeLabel(fee)) + (opp.contract_type ? ', ' + esc(opp.contract_type) : '') + '</span></li>';
    }).filter(Boolean).join("");
    var visible = detail.signals.filter(function (row) {
      return row.occurred_at && row.received_at && row.occurred_at <= state.review && row.received_at <= state.review;
    });
    var timeline = visible.slice(-12).reverse().map(function (row) {
      var probable = row.match_confidence === "probable" ? ' <span class="tag warn">probable</span>' : "";
      var byAi = row.read_by === "ai" ? ' <span class="tag ai">read by AI</span>' : "";
      return '<li' + (row.read_by === "ai" ? ' class="ai"' : '') + '><span class="when">' + esc(pretty(row.occurred_at)) + '</span>' + esc(row.summary) + probable + byAi + '</li>';
    }).join("");
    var priority = current.priority || {};
    var maxPoints = Math.max(1, Math.max.apply(null, (priority.components || []).map(function (item) { return Math.abs(Number(item.points) || 0); }).concat([1])));
    var components = (priority.components || []).map(function (item) {
      var points = typeof item.points === "number" ? item.points : 0;
      var width = Math.round((Math.abs(points) / maxPoints) * 100);
      return '<li><span class="pts' + (points < 0 ? ' neg' : '') + '">' + (points > 0 ? '+' : '') + points + '</span><span>' + esc(item.text) + '<span class="bar"><i style="width:' + width + '%"></i></span></span></li>';
    }).join("");
    var profile = (priority.profile || []).map(function (item) {
      var text = String(item.text || "");
      var miss = /does not|missing|not on the file|not recorded|outside|below|above the/i.test(text) && !/meets/i.test(text);
      return '<li' + (miss ? ' class="miss"' : '') + '>' + esc(text) + '</li>';
    }).join("");
    var off = current.on_list ? "" : '<span class="chip outline">Not on the original target list</span>';
    return '<div class="acct-head"><h2>' + esc(current.name) + '</h2><div class="chips">' + stageChip(current) + trendChip(current.trend) +
      '<span class="chip">' + confidenceMark(current.confidence) + '</span>' + attentionChip(current.attention) + off + '</div>' +
      '<label>Company <select id="account">' + options + '</select></label></div>' +
      '<p class="guide" style="margin:-6px 0 12px">' + esc(current.stage_guide_line) + '</p>' +
      (current.land_expand_note ? '<p class="note" style="margin-bottom:10px">' + esc(current.land_expand_note) + '</p>' : '') +
      '<div class="hero"><div><p class="label">Next step' + (current.action_id ? '<span class="code">' + esc(current.action_id) + '</span>' : '') + '</p>' +
      '<p class="action">' + esc(current.title) + '</p>' +
      '<p class="who"><b>' + esc(current.who || "Not named") + '</b>' + (current.channel && current.channel !== 'None' ? ' · ' + esc(current.channel) : '') + '</p></div>' +
      '<p class="why">' + esc(current.reason) + '</p></div>' +
      (companyChart(detail, state.review) ? '<div class="card"><h3>The record on a time line</h3>' + companyChart(detail, state.review) + '</div>' : '') +
      '<div class="grid">' +
      '<div class="card"><h3>Why this priority</h3>' +
      '<p class="score"><b>' + esc(current.score) + '</b><span>Attention points: ' + esc(current.band) + '</span></p>' +
      '<ul class="comp">' + components + '</ul></div>' +
      '<div class="card"><h3>Profile: ' + esc(current.icp_fit) + '</h3>' +
      (priority.icp_text ? '<p class="note" style="margin-bottom:8px">' + esc(priority.icp_text) + '</p>' : '') +
      '<ul class="ticks">' + (profile || '<li class="miss">No profile fields on the file.</li>') + '</ul></div>' +
      '<div class="card"><h3>Recent record</h3><ul class="timeline">' + (timeline || "<li>Nothing on or before this review date.</li>") + '</ul></div>' +
      '<div class="card"><h3>People</h3><ul class="people">' + (people || "<li>No named contacts.</li>") + '</ul>' +
      '<h3 style="margin-top:16px">Opportunities</h3><ul class="opps">' + (opps || "<li>No opportunity on the file.</li>") + '</ul>' +
      (measures ? '<h3 style="margin-top:16px">30-day and 330-day view</h3>' + measures : '') + '</div>' +
      '</div>' +
      traceCard(current) +
      draftCard(current) +
      '<details class="card"><summary>What we know, what we inferred, what is still open <span class="sub">' + esc((detail.statements[state.review] || []).length) + ' statements</span></summary><div class="inner"><ul class="statements">' + statements + '</ul>' +
      '<p class="note" style="margin-top:10px">' + esc(DATA.copy.notes_caveat) + '</p></div></details>' +
      about(["stage_guide", "priority_score", "icp_keep"]);
  }
  function summaryPage() {
    var lines = pack().summary.map(function (row) {
      return '<p>' + esc(row.text) + '</p>';
    }).join("");
    return '<div class="pagehead"><h2>Executive summary, ' + esc(pretty(state.review)) + '</h2></div>' + stageBar(pack().rows) +
      '<div class="twocol" style="margin-top:14px"><div class="card"><h3>Where the companies stood on each review date</h3>' + stagesOverTime() + '</div>' +
      '<div class="card"><h3>Counts on this date</h3>' + countBars(pack().measures || []) + '</div></div>' +
      '<div class="card prose" style="margin-top:14px">' + lines + '</div>' + about(["not_forecast"]);
  }
  function firstNumber(text) {
    var m = String(text || "").match(/\$?\d{1,3}(,\d{3})+(\.\d+)?%?|\$?\d+(\.\d+)?%?/);
    return m ? m[0] : "";
  }
  function tiles(list, stripWindow) {
    if (!list.length) return '<p class="empty">No figures for this date.</p>';
    return '<div class="tiles">' + list.map(function (row) {
      var big = firstNumber(row.value);
      var value = String(row.value || "");
      var leads = big && value.indexOf(big) === 0;
      var rest = leads ? value.slice(big.length).replace(/^[\s.,]+|[\s.]+$/g, "") : value;
      var label = stripWindow ? String(row.label).replace(/,\s*\d+ days$/, "") : row.label;
      return '<div class="tile"><p class="label">' + esc(label) + ' <span class="kind ' + esc(String(row.kind).toLowerCase()) + '" style="min-width:0">' + esc(row.kind) + '</span></p>' +
        (big ? '<p class="value">' + esc(big) + '</p><p class="detail">' + esc(rest) + '</p>' : '<p class="detail" style="color:var(--ink)">' + esc(row.value) + '</p>') +
        (row.detail ? '<p class="detail clamp" title="' + esc(row.detail) + '">' + esc(row.detail) + '</p>' : '') + '</div>';
    }).join("") + '</div>';
  }
  function comparisonText(text) {
    // The boilerplate (verdict, "associations", "do not show that a program caused a sale") is said once under About these figures.
    var kept = String(text || "").split(/(?<=\.)\s+/).filter(function (sentence) {
      return !/^[^.]*: (No clear difference|Association|Consistent pattern)\.$/.test(sentence) &&
        !/^The verdict is /.test(sentence) && !/^These figures are associations/.test(sentence) && !/^They do not show/.test(sentence);
    });
    return kept.join(" ");
  }
  function marketingPage() {
    var programs = pack().programs;
    var measures = pack().measures || [];
    var firm = measures.filter(function (row) { return row.scope === "firm" && !row.window_days; });
    var days30 = measures.filter(function (row) { return row.scope === "firm" && row.window_days === 30; });
    var days330 = measures.filter(function (row) { return row.scope === "firm" && row.window_days === 330; });
    if (!programs.length && !measures.length) return '<p class="empty">No marketing comparison for this date.</p>';
    var maxSpend = Math.max.apply(null, programs.map(function (p) { return Number(p.spend) || 0; }).concat([1]));
    var verdictLook = {"Increase": "good", "Continue": "steady", "Reduce": "warn", "Insufficient evidence": ""};
    var progRows = programs.map(function (program) {
      var owned = measures.filter(function (row) { return row.scope === program.program_id; });
      function touched(window) {
        var found = owned.filter(function (row) { return row.key === "companies_touched" && row.window_days === window; })[0];
        return found ? found.value : "";
      }
      var cost = owned.filter(function (row) { return row.key === "cost_per_lead" && !row.window_days; })[0];
      return '<li><b>' + esc(program.name) + '</b>' +
        '<span class="budget"><span class="barwrap"><span class="fill" style="width:' + Math.round((Number(program.spend) / maxSpend) * 100) + '%"></span></span><b>' + esc(money(program.spend)) + '</b></span>' +
        '<span class="n" data-label="30 days" title="' + esc(touched(30)) + '">' + esc(firstNumber(touched(30))) + '</span><span class="n" data-label="330 days" title="' + esc(touched(330)) + '">' + esc(firstNumber(touched(330))) + '</span>' +
        '<span class="verdict"><span class="chip ' + (verdictLook[program.verdict] || "") + '">' + esc(program.verdict) + '</span><span class="note">' + esc(program.evidence) + '</span></span>' +
        '<span class="text">' + esc(comparisonText(program.text)) + (cost ? ' Cost per lead: ' + esc(String(cost.value).replace(/\.$/, "")) + '.' : '') + '</span></li>';
    }).join("");
    return '<div class="pagehead"><h2>Marketing, ' + esc(pretty(state.review)) + '</h2><span class="count">Counts and ratios from the records. Associations, not causes.</span></div>' +
      tiles(firm) +
      '<div class="card" style="margin-top:14px"><h3>Budget and companies reached</h3>' + spendVsReach(programs, measures) + '</div>' +
      '<div class="twocol" style="margin-top:14px"><div class="card"><h3>Last 30 days</h3>' + tiles(days30, true) + '</div><div class="card"><h3>Last 330 days</h3>' + tiles(days330, true) + '</div></div>' +
      '<div class="card" style="margin-top:14px"><h3>Programs</h3><p class="note" style="margin-bottom:8px">Companies touched in the last 30 and 330 days. A touch is a recorded signal for the program. It is not a sale.</p><ul class="progs"><li class="head"><span>Program</span><span>Budget</span><span class="n">30 days</span><span class="n">330 days</span><span>What the records show</span></li>' + progRows + '</ul></div>' +
      '<details class="card"><summary>Credit rules <span class="sub">how a program gets credit for a company</span></summary><div class="inner"><p>' + esc(pack().credit_notice) + '</p><p style="margin-top:8px">' + esc(DATA.copy.credit_rules) + '</p></div></details>' +
      about(["association", "measures_not_cause", "measures_unweighted", "measures_windows", "measures_illustration"]);
  }
  function thenNow() {
    var left = DATA.by_review[state.compare];
    var right = pack();
    var dates = DATA.reviews.map(function (date) {
      return '<option value="' + date + '"' + (date === state.compare ? " selected" : "") + '>' + esc(reviewLabel(date)) + '</option>';
    }).join("");
    var l = counts(left.rows), r = counts(right.rows);
    var body = DATA.stages.map(function (stage) {
      var d = (r[stage.id] || 0) - (l[stage.id] || 0);
      var cls = d > 0 ? "up" : (d < 0 ? "down" : "");
      return '<tr><td data-label="Stage"><span class="chip stage' + (lightStages[stage.id] ? " light" : "") + '" style="--seg:' + stageColors[stage.id] + '">' + esc(stage.display) + '</span></td>' +
        '<td data-label="Earlier" class="num">' + (l[stage.id] || 0) + '</td><td data-label="Later" class="num">' + (r[stage.id] || 0) + '</td>' +
        '<td data-label="Change" class="num"><span class="delta ' + cls + '">' + (d > 0 ? '+' : '') + d + '</span></td></tr>';
    }).join("");
    return '<div class="pagehead"><h2>Then and now</h2><label class="count">Earlier review <select id="compare">' + dates + '</select></label></div>' +
      '<div class="card"><h3>All four review dates</h3>' + stagesOverTime() + '</div>' +
      '<div class="twocol"><div class="card"><h3>' + esc(reviewLabel(state.compare)) + '</h3>' + stageBar(left.rows) + '</div>' +
      '<div class="card"><h3>' + esc(reviewLabel(state.review)) + '</h3>' + stageBar(right.rows) + '</div></div>' +
      '<div class="tablewrap" style="margin-top:14px"><table><thead><tr><th>Stage</th><th class="num">Earlier</th><th class="num">Later</th><th class="num">Change</th></tr></thead><tbody>' + body + '</tbody></table></div>' +
      about(["not_forecast"]);
  }
  function qualityPage() {
    var max = Math.max.apply(null, DATA.quality.counts.map(function (row) { return row.n; }).concat([1]));
    var counts = DATA.quality.counts.map(function (row) {
      return '<tr><td data-label="Issue">' + esc(row.code) + '</td><td data-label="Count"><span class="qbar" style="width:' + Math.round((row.n / max) * 160) + 'px"></span>' + row.n + '</td></tr>';
    }).join("");
    var samples = DATA.quality.samples.map(function (row) {
      return '<li class="statements-item" style="padding:5px 0;border-bottom:1px solid var(--line-soft)"><span class="tag">' + esc(row.code) + '</span> ' + esc(row.detail) + '</li>';
    }).join("");
    return '<div class="pagehead"><h2>Data quality</h2><span class="count">Problems are logged. They are not repaired in silence.</span></div>' +
      '<div class="twocol"><div class="card"><h3>Issues found</h3><p class="note" style="margin-bottom:10px">' + esc((DATA.quality && DATA.quality.ai_line) || "") + '</p>' +
      '<table><thead><tr><th>Issue</th><th>Count</th></tr></thead><tbody>' + counts + '</tbody></table></div>' +
      '<div class="card"><h3>Examples</h3><ul>' + samples + '</ul></div></div>';
  }
  function failurePage() {
    var items = pack().failures;
    if (!items.length) return '<p class="empty">No failure-mode notes for this date.</p>';
    var html = "";
    var title = "";
    items.forEach(function (row) {
      if (row.title !== title) {
        title = row.title;
        html += '<h3>' + esc(title) + '</h3>';
      }
      html += '<p>' + esc(row.detail) + '</p>';
    });
    return '<div class="pagehead"><h2>Failure modes</h2><span class="count">Names and dates come from the records for ' + esc(pretty(state.review)) + '.</span></div>' +
      '<div class="card failure">' + html + '</div>';
  }
  function body() {
    if (state.page === "Pipeline") return pipeline();
    if (state.page === "Account") return accountPage();
    if (state.page === "Executive summary") return summaryPage();
    if (state.page === "Marketing") return marketingPage();
    if (state.page === "Then and now") return thenNow();
    if (state.page === "Data quality") return qualityPage();
    return failurePage();
  }
  function tour() {
    if (!state.showTour) return "";
    return '<div class="tour" role="dialog"><div class="card"><p class="step">How it works, ' + (state.tour + 1) + ' of ' + tourSteps.length + '</p>' +
      '<p class="body">' + esc(tourSteps[state.tour]) + '</p><div class="row-actions">' +
      '<button type="button" class="primary" id="tour-next">' + (state.tour + 1 === tourSteps.length ? "Close" : "Next") + '</button>' +
      '<button type="button" id="tour-close">Close</button></div></div></div>';
  }
  function draw() {
    root.innerHTML = chrome() + '<main>' + body() + '</main>' + tour();
    root.querySelectorAll("[data-page]").forEach(function (button) {
      button.onclick = function () { state.page = button.getAttribute("data-page"); draw(); };
    });
    var review = document.getElementById("review");
    review.value = state.review;
    review.onchange = function () { state.review = review.value; draw(); };
    var q = document.getElementById("q");
    q.oninput = function () { state.q = q.value; draw(); var again = document.getElementById("q"); again.focus(); again.setSelectionRange(again.value.length, again.value.length); };
    ["tier", "attention", "stage", "list", "fit"].forEach(function (id) {
      var el = document.getElementById(id);
      el.value = state[id];
      el.onchange = function () { state[id] = el.value; draw(); };
    });
    document.getElementById("csv").onclick = csv;
    document.getElementById("tour").onclick = function () { state.showTour = true; state.tour = 0; draw(); };
    root.querySelectorAll("[data-stage]").forEach(function (button) {
      button.onclick = function () {
        state.stage = state.stage === button.getAttribute("data-stage") ? "" : button.getAttribute("data-stage");
        state.page = "Pipeline";
        draw();
      };
    });
    var clearStage = document.getElementById("clear-stage");
    if (clearStage) clearStage.onclick = function () { state.stage = ""; draw(); };
    root.querySelectorAll("[data-id]").forEach(function (row) {
      row.onclick = function () { openAccount(row.getAttribute("data-id")); };
    });
    var account = document.getElementById("account");
    if (account) account.onchange = function () { state.account = account.value; draw(); };
    var compare = document.getElementById("compare");
    if (compare) compare.onchange = function () { state.compare = compare.value; draw(); };
    var next = document.getElementById("tour-next");
    if (next) next.onclick = function () {
      if (state.tour + 1 >= tourSteps.length) state.showTour = false;
      else state.tour += 1;
      draw();
    };
    var close = document.getElementById("tour-close");
    if (close) close.onclick = function () { state.showTour = false; draw(); };
  }
  var foot = document.getElementById("ai-foot");
  if (foot) foot.textContent = (DATA.ai && DATA.ai.label) || "Notes read by AI: off · Next-step drafts by AI: off";
  var boot = document.getElementById("boot");
  if (boot) boot.remove();
  draw();
})();
