"use strict";
const $ = (s) => document.querySelector(s),
  token = $("meta[name=desk]").content;
const esc = (s) =>
  String(s ?? "").replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );
const pre = (x) =>
  "<pre>" +
  esc(typeof x === "string" ? x : JSON.stringify(x, null, 2)) +
  "</pre>";
const btn = (a, t, c = "") =>
  '<button data-action="' + a + '" class="' + c + '">' + esc(t) + "</button>";
const panel = (title, body) =>
  '<div class="panel"><h3>' + esc(title) + "</h3>" + body + "</div>";
const para = (x) => "<p>" + esc(x) + "</p>";
const metric = (name, n) =>
  '<div class="panel"><small>' +
  esc(name) +
  '</small><div class="num">' +
  esc(n) +
  "</div></div>";
const list = (arr) =>
  "<ol>" + arr.map((x) => "<li>" + esc(x) + "</li>").join("") + "</ol>";
let coverage = [];
let id = location.hash.slice(1),
  tab = "Overview",
  p,
  r,
  report,
  selected,
  busy = false,
  epoch = 0;
const modal = $("#modal"),
  view = $("#view");
async function api(route, data = {}) {
  const response = await fetch("/" + route, {
    method: "POST",
    headers: { "X-Desk": token, "Content-Type": "application/json" },
    body: JSON.stringify({ id, ...data }),
  });
  const body = await response.json();
  if (!response.ok) throw Error(body.error);
  return body;
}
function notify(text) {
  const target = modal.open ? $("#error") : $("#notice");
  target.textContent = text;
  target.hidden = false;
  clearTimeout(target.timer);
  target.timer = setTimeout(() => (target.hidden = true), 9000);
}
window.addEventListener("unhandledrejection", (e) => notify(e.reason.message));
function show(title, html) {
  $("#modalbody").innerHTML =
    '<div class="row spread"><small>Agent Studio</small>' +
    btn("close", "Close ×") +
    "</div><h2>" +
    esc(title) +
    "</h2>" +
    html +
    '<p class="warn" id="error" hidden></p>';
  modal.showModal();
}
function capture(steer = false) {
  show(
    steer ? "What has changed?" : "What should exist when we’re done?",
    para(
      "Start anywhere. Include rough ideas, constraints, a failure you noticed or what you want to be different.",
    ) +
      '<textarea id="raw" placeholder="I need a tiny offline tool that…"></textarea>' +
      para(
        "Sends this brief to the signed-in Codex CLI. Keep secrets out. Results stay in a private local project.",
      ) +
      '<div class="row">' +
      (steer
        ? btn("revise", "Apply follow-up", "primary")
        : btn("build", "Plan & build", "primary") +
          btn("plan", "Structure only")) +
      "</div>",
  );
  $("#raw").focus();
}
async function job(route, data) {
  if (busy) throw Error("A run is already active.");
  busy = true;
  $("#busy").textContent =
    route === "capture" ? "Structuring brief…" : "Building…";
  try {
    const { job } = await api(route, data);
    for (;;) {
      const state = await api("job", { job });
      if (state.state === "error") throw Error(state.error);
      if (state.state === "finished") {
        id = state.id;
        tab = "Overview";
        break;
      }
      await new Promise((resolve) => setTimeout(resolve, 1300));
      if (route === "run" && id && !modal.open) await load();
    }
  } finally {
    busy = false;
    $("#busy").textContent = "";
  }
  await load();
}
async function load() {
  const seq = ++epoch,
    items = await api("list");
  if (seq !== epoch) return;
  if (!items.some((x) => x.id === id)) id = items[0]?.id;
  $("#projects").innerHTML = items
    .map((x) => btn("open:" + x.id, x.outcome, x.id === id ? "selected" : ""))
    .join("");
  if (!id) {
    $("#hero").innerHTML =
      '<div class="panel start"><small>Production desk</small><h1>From a rough idea to a working project.</h1>' +
      para(
        "Describe the result. The studio organizes the work, checks what changed and tracks what’s still missing.",
      ) +
      '<br><div class="row">' +
      btn("new", "Write a brief", "primary") +
      btn("demo", "Explore the offline demo") +
      "</div></div>";
    return;
  }
  location.hash = id;
  const data = await api("detail");
  if (seq !== epoch) return;
  p = data.project;
  coverage = data.coverage;
  r = data.retro;
  report = data.report;
  const mirror = p.mode === "mirror",
    rows = Object.values(p.issues);
  $("#crumb").textContent =
    "Workspace   /   " +
    p.id +
    "   /   " +
    (mirror ? "Read-only mirror" : p.mode);
  $("#hero").innerHTML =
    '<div class="row spread"><small>' +
    (mirror ? "Upstream production" : "Production overview") +
    "</small>" +
    (mirror ? "" : btn("steer", "＋ Follow-up")) +
    (report.runnable
      ? btn("run", "▶   Run ready work", "primary")
      : '<span class="pill ' +
        (report.total === report.integrated ? "done" : "review") +
        '">' +
        esc(report.headline) +
        "</span>") +
    "</div><h1>" +
    esc(p.outcome) +
    "</h1>" +
    '<div class="metrics">' +
    metric(
      mirror ? "Accepted" : "Integrated",
      report.integrated + " / " + report.total,
    ) +
    metric(
      mirror ? "Evidence links" : "Ready now",
      mirror ? rows.reduce((s, x) => s + x.delivered, 0) : report.runnable,
    ) +
    metric(
      mirror ? "Human checks" : "For review",
      mirror ? rows.reduce((s, x) => s + x.human.length, 0) : report.review,
    ) +
    metric(
      mirror ? "Parked tasks" : "Root blockers",
      mirror ? rows.reduce((s, x) => s + x.parked.length, 0) : report.blocked,
    ) +
    "</div>";
  const tabs = [
    "Overview",
    "Brief",
    "Coverage",
    "Observer",
    "Threads",
    "Worktrees",
    "Context",
    "Delivery",
  ];
  $("#tabs").innerHTML = tabs
    .map((t) => btn("tab:" + t, t, t === tab ? "on" : ""))
    .join("");
  const render = (html) => {
    if (seq === epoch) view.innerHTML = html;
  };
  if (tab === "Overview") {
    const columns = mirror
      ? ["review", "blocked", "done"]
      : ["ready", "running", "review", "blocked", "done"].filter(
          (x) => x !== "running" || rows.some((y) => y.state === x),
        );
    const names = {
      ready: "Ready & queued",
      running: "Running",
      review: mirror ? "Independent review" : "Verification",
      blocked: mirror ? "Upstream holds" : "Blocked",
      done: mirror ? "Accepted" : "Integrated",
    };
    render(
      '<div class="banner"><strong>' +
        esc(report.headline) +
        "</strong> &nbsp; " +
        esc(report.next) +
        '</div><div class="board">' +
        columns
          .map((state) => {
            const group = rows.filter((x) => x.state === state);
            return (
              '<div class="column"><div><span class="pill ' +
              state +
              '">' +
              names[state] +
              "</span> " +
              group.length +
              "</div>" +
              (group
                .map(
                  (x) =>
                    '<button class="card" data-action="issue:' +
                    esc(x.id) +
                    '"><div class="row spread"><span class="id">' +
                    esc(x.id.toUpperCase()) +
                    '</span><span class="pill">' +
                    esc(x.lane) +
                    "</span></div><h3>" +
                    esc(x.title) +
                    "</h3>" +
                    para(
                      x.human?.[0]?.task ||
                        x.parked?.[0]?.parked ||
                        x.reason ||
                        x.criteria[0],
                    ) +
                    '<div class="meta row spread"><span>' +
                    x.criteria.length +
                    " criteria</span><span>" +
                    esc(
                      mirror
                        ? x.upstream
                        : x.needs.filter((n) => p.issues[n].state !== "done")
                            .length + " waiting",
                    ) +
                    " &nbsp; ↗</span></div></button>",
                )
                .join("") || '<div class="empty">No items</div>') +
              "</div>"
            );
          })
          .join("") +
        "</div>",
    );
  } else if (tab === "Coverage") {
    render(
      coverage
        .map((x) =>
          panel(
            "Revision " + x.revision + " · Line " + x.line + " · " + x.state,
            para(x.source) +
              para(x.issue + " " + x.criterion) +
              (x.sha ? pre(x.sha) : ""),
          ),
        )
        .join("") ||
        panel(
          "Structured import",
          para(
            "No source bindings recorded. See the brief for acceptance criteria.",
          ),
        ),
    );
  } else if (tab === "Brief") {
    render(
      panel("Outcome", para(p.outcome)) +
        panel(
          "Requirements",
          rows
            .map((x) => "<b>" + esc(x.title) + "</b>" + list(x.criteria))
            .join(""),
        ) +
        panel("Operating instructions", para(p.instructions || "None")) +
        panel("Optional thoughts", para(p.thoughts || "None")) +
        panel("Original input", para(p.raw || "Structured import")) +
        (p.revisions || [])
          .map((x) => panel("Follow-up " + x.revision, para(x.raw)))
          .join(""),
    );
  } else if (tab === "Observer") {
    render(para("Checking leases, dependencies and branch tips…"));
    const data = await api("observe");
    render(
      (p.holds || [])
        .map((h) => panel("Shared hold · " + h.worktree, para(h.next) + pre(h)))
        .join("") +
        data.issues
          .map((x) =>
            panel(
              x.issue + "  /  " + x.code,
              para(
                typeof x.evidence === "string"
                  ? x.evidence
                  : JSON.stringify(x.evidence),
              ) +
                "<strong>" +
                esc(x.next) +
                "</strong>",
            ),
          )
          .join("") +
        panel(
          "Outstanding hook signals",
          data.hooks.length
            ? pre(data.hooks)
            : para("No outstanding events recorded."),
        ) +
        panel("Gate history", pre(r)),
    );
  } else if (tab === "Threads") {
    render(
      rows
        .map((x) =>
          panel(
            x.title,
            para(x.lane + " · " + x.attempts + " attempts") +
              (x.thread.length ? pre(x.thread) : ""),
          ),
        )
        .join("") + panel("Event history", pre([...p.events].reverse())),
    );
  } else if (tab === "Worktrees") {
    const inventory = await api("trees");
    render(
      panel("Target repository", pre(p.target)) +
        inventory
          .map((x) =>
            panel(
              x.branch || "Detached",
              para(x.owner + " · " + (x.available ? "available" : "missing")) +
                pre(x.worktree + "\n" + x.HEAD),
            ),
          )
          .join(""),
    );
  } else if (tab === "Context") {
    render(
      panel(
        "Next dispatch",
        para(report.admission.reason) + pre(report.admission),
      ) +
        (report.thread_cost
          ? panel("Linked session · latest turn", pre(report.thread_cost))
          : "") +
        panel(
          "Recorded project usage",
          report.measured_usage
            ? pre(report.measured_usage)
            : para("No role usage recorded."),
        ) +
        panel(
          "Latest local Codex session",
          para(
            "Read aggregate counts from the most recently modified session on this machine. It may belong to another project.",
          ) +
            btn("audit", "Inspect usage") +
            '<div id="audit"></div>',
        ),
    );
  } else {
    render(
      panel(
        "Local result",
        para(report.shipped.join("\n") || "No completed items yet.") +
          pre(p.target),
      ) +
        panel(
          "Verification",
          pre(
            p.verification ||
              rows.map((x) => ({
                issue: x.id,
                commit: x.candidate,
                test: x.test,
                evidence: x.evidence,
              })),
          ),
        ) +
        panel("GitHub releases on this device", pre(await api("releases"))),
    );
  }
}
async function issue(k) {
  selected = p.issues[k];
  const x = selected;
  let html = para(x.reason) + "<h3>Definition of done</h3>" + list(x.criteria);
  if (x.needs.length) html += panel("Depends on", para(x.needs.join(", ")));
  if (p.mode === "mirror") {
    html +=
      "<h3>Independent checks</h3>" +
      list(x.human.map((i) => i.task)) +
      "<h3>Blockers & retests</h3>" +
      list(x.parked.map((i) => i.id + " — " + i.parked)) +
      para(x.delivered + " evidence links in " + x.tasks + " tasks");
  } else {
    html +=
      "<h3>Ownership</h3>" +
      pre(
        [x.branch, x.tree, ...x.files, x.candidate].filter(Boolean).join("\n"),
      );
    if (x.findings?.length) html += pre(x.findings);
    if (x.candidate)
      html += btn("diff", "Show changes") + '<div id="diff"></div>';
    if (x.state === "review")
      html +=
        "<h3>Observed evidence</h3>" +
        x.criteria
          .map(
            (c, i) =>
              "<label>" +
              esc(c) +
              '<input class="proof" placeholder="Observation or artifact ' +
              (i + 1) +
              '"></label>',
          )
          .join("") +
        '<div class="row">' +
        btn("accept", "Integrate this commit", "primary") +
        btn("refresh-base", "Refresh base") +
        "</div>";
    if (["blocked", "review", "ready"].includes(x.state))
      html +=
        '<textarea id="note" placeholder="Cause and concrete retest"></textarea>' +
        (x.state === "blocked"
          ? btn("retry", "Reopen")
          : x.state === "review"
            ? btn("reject", "Return to owner")
            : btn("park", "Park issue"));
    if (x.evidence) html += pre(x.evidence);
  }
  show(x.title, html);
}
document.addEventListener("click", async (e) => {
  const el = e.target.closest("button");
  if (!el) return;
  const [action, arg] = (el.dataset.action || el.id).split(":");
  if (action === "close") return modal.close();
  if (action === "new") return capture();
  if (action === "steer") return capture(true);
  if (action === "revise") {
    const raw = $("#raw").value;
    if (!raw.trim()) return notify("Describe a change.");
    modal.close();
    await job("steer", { raw });
    return;
  }
  if (action === "demo") {
    id = await api("demo");
    tab = "Overview";
  }
  if (action === "open") {
    id = arg;
    tab = "Overview";
  }
  if (action === "tab") tab = arg;
  if (action === "issue") return issue(arg);
  if (action === "run") return job("run", {});
  if (action === "build" || action === "plan") {
    const raw = $("#raw").value;
    if (!raw.trim()) return notify("Describe an outcome first.");
    modal.close();
    await job("capture", { raw });
    if (action === "build" && report.runnable) await job("run", {});
    return;
  }
  if (action === "audit") {
    $("#audit").innerHTML = pre(await api("context"));
    return;
  }
  if (action === "diff") {
    $("#diff").innerHTML = pre(await api("diff", { issue: selected.id }));
    return;
  }
  if (["park", "retry", "reject", "accept", "refresh-base"].includes(action)) {
    await api("decide", {
      issue: selected.id,
      action: action === "refresh-base" ? "refresh" : action,
      sha: selected.candidate,
      note: $("#note")?.value,
      evidence: [...document.querySelectorAll(".proof")].map((x) => x.value),
    });
    modal.close();
  }
  await load();
});
load();
