(() => {
  const RUN = window.RUN;
  const GH = "https://github.com/Raghavendrapara/nist-agentic-ai/blob/main/";
  const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const $ = (s, el = document) => el.querySelector(s);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  const ROWS = [
    ["ia-2_obj-1", "IA-2", "Every user uniquely identified"],
    ["ia-2.1_obj", "IA-2(1)", "MFA for privileged accounts"],
    ["ac-2.3_obj.d", "AC-2(3)", "Inactive accounts disabled"],
    ["sc-28.1_obj-1", "SC-28(1)", "Data encrypted at rest"],
    ["sc-8_obj", "SC-8", "Data encrypted in transit"],
    ["au-11_obj", "AU-11", "Logs kept long enough"],
    ["ra-5_obj.a-2", "RA-5", "Vulnerability scans on schedule"],
    ["si-2_obj.c-1", "SI-2", "Patches within the SLA"],
    ["ir-6_obj.a", "IR-6(a)", "Incidents reported internally"],
    ["ir-6_obj.b", "IR-6(b)", "Incidents reported to the regulator"],
  ];
  const COLS = [["core-banking", "Core banking"], ["customer-portal", "Customer portal"], ["data-platform", "Data platform"], ["org", "Firm-wide"]];
  const V = { SATISFIED: ["sat", "t-sat", "Satisfied"], OTHER_THAN_SATISFIED: ["ots", "t-ots", "Finding"],
              INSUFFICIENT_EVIDENCE: ["ins", "t-ins", "Insufficient evidence"], null: ["none", "t-none", "No verdict"] };
  const STAGE = { PLANNED: "Planned", REQUESTED: "Requested", EVIDENCE_RECEIVED: "Evidence in", ASSESSED: "Assessed", VERIFIED: "Verified" };
  const REASONS = {
    high_severity_finding: "High-severity finding on a critical system: a person signs it off before it reaches the Board.",
    insufficient_evidence_follow_up: "Evidence is missing or doesn't cover the period: a consultant follows up rather than the engine guessing.",
    no_verdict: "Needs reading prose or a text config, and no model is configured: the engine never guesses.",
    maker_checker_disagreement: "The assessor and the independent verifier disagreed.",
    citation_invalid: "A quoted passage wasn't found in the evidence.",
    unreviewed_check: "The verdict relies on an agent-written check nobody has approved yet.",
    low_confidence: "Model confidence below the threshold.",
    owner_unresponsive: "An owner never answered.",
    engine_error: "Processing failed; escalated with the error attached.",
  };

  const base = Object.fromEntries(RUN.items.map((i) => [i.key, i]));
  let mode = "none";

  function view(key) {
    const it = base[key];
    if (!it) return null;
    if (mode === "live" && RUN.live.items[key]) {
      const v = RUN.live.items[key], j = RUN.live.judgments[key];
      return { ...it, verdict: v, method: "llm", reasons: j.reasons, state: "ESCALATED", live: true,
        severity: v === "OTHER_THAN_SATISFIED" ? "high" : null, rationale: j.maker[1], maker: j.maker, checker: j.checker };
    }
    return it;
  }

  /* ---------------- matrix ---------------- */
  const matrix = $("#matrix");
  function buildMatrix() {
    let html = `<div class="mh" role="columnheader">Control objective</div>` + COLS.map(([, n]) => `<div class="mh" role="columnheader">${n}</div>`).join("");
    for (const [obj, ctl, name] of ROWS) {
      html += `<div class="mr" role="rowheader"><b>${ctl}</b><span>${name}</span></div>`;
      for (const [sys, sysName] of COLS) {
        const key = `${obj}@${sys}`;
        html += base[key]
          ? `<button class="mc" data-key="${key}" role="gridcell" aria-label="${ctl} on ${sysName}"></button>`
          : `<div class="mc blank" role="gridcell" aria-label="Not applicable"></div>`;
      }
    }
    matrix.innerHTML = html;
    matrix.querySelectorAll("button.mc").forEach((b) => b.addEventListener("click", () => openSheet(b.dataset.key)));
  }
  function finalCell(btn, animate) {
    const it = view(btn.dataset.key);
    const [cls, sym, label] = V[it.verdict] || V.null;
    btn.className = `mc ${cls}` + (it.live ? " live-changed" : "");
    btn.setAttribute("aria-label", `${btn.getAttribute("aria-label").split(":")[0]}: ${label}${it.state === "ESCALATED" ? ", escalated" : ""}`);
    btn.innerHTML = `<svg class="tk${animate ? " draw" : ""}" viewBox="0 0 24 24" aria-hidden="true"><use href="#${sym}"/></svg>` +
      (it.state === "ESCALATED" ? `<span class="stamp${animate ? " drop" : ""}">Escalated</span>` : "");
    if (animate) {  // <use> can't animate its shadow paths, so inline the symbol to draw it like ink
      const svg = btn.querySelector("svg"); svg.innerHTML = document.getElementById(sym).innerHTML;
    }
  }
  function tally() {
    const items = Object.keys(base).map(view);
    const closed = items.filter((i) => i.state === "CLOSED").length;
    const fromChecks = items.filter((i) => String(i.method).startsWith("check")).length;
    const calls = mode === "live" ? RUN.live.llm_calls : 0;
    $("#tally").innerHTML = [[closed, "closed by the engine"], [items.length - closed, "escalated to a person"],
      [`${fromChecks}/${items.length}`, "decided by checks"], [calls, "model calls"]]
      .map(([n, l]) => `<div><dt>${l}</dt><dd>${n}</dd></div>`).join("");
  }
  let timer = null;
  function replay() {
    clearTimeout(timer);
    const cells = [...matrix.querySelectorAll("button.mc")];
    if (reduce) { cells.forEach((c) => finalCell(c, false)); tally(); return; }
    const plans = cells.map((c) => {
      const it = view(c.dataset.key);
      const stages = it.history.map((h, i, a) => (h.to === "REQUESTED" && a.slice(0, i).some((x) => x.to === "REQUESTED") ? "Reminder" : STAGE[h.to]))
        .filter(Boolean);
      if (it.method === "llm") stages.splice(stages.indexOf("Evidence in") + 1, 0, "Model reading", "Model reading", "Second model");
      return { c, stages, lag: Math.floor(Math.random() * 3) };
    });
    const total = Math.max(...plans.map((p) => p.stages.length + p.lag)) + 1;
    let t = 0;
    $("#tally").innerHTML = "";
    const step = () => {
      for (const p of plans) {
        const i = t - p.lag;
        if (i < 0) p.c.innerHTML = "";
        else if (i < p.stages.length) { p.c.className = "mc"; p.c.innerHTML = `<span class="stage">${p.stages[i]}</span>`; }
        else if (i === p.stages.length) finalCell(p.c, true);
      }
      t += 1;
      if (t <= total) timer = setTimeout(step, 420); else tally();
    };
    step();
  }
  document.querySelectorAll(".seg").forEach((b) => b.addEventListener("click", () => {
    mode = b.dataset.mode;
    document.querySelectorAll(".seg").forEach((x) => { x.classList.toggle("on", x === b); x.setAttribute("aria-checked", x === b); });
    replay();
  }));
  $("#replay").addEventListener("click", replay);

  /* ---------------- working paper ---------------- */
  const sheet = $("#sheet"), backdrop = $("#backdrop");
  let lastFocus = null;
  function highlight(excerpt, it) {
    const subjects = (it.checks || []).flatMap((c) => c.failing);
    const pats = [/"enabled": false/, /"rman_encryption": "OFF"/, /"target_side": "none"/, /ELBSecurityPolicy-2016-08/, /"retentionInDays": 90\b/];
    return excerpt.split("\n").map((line) => {
      const e = esc(line);
      if (/"notes":/.test(line)) return `<span class="inj">${e}</span>`;
      if (subjects.some((s) => s && line.includes(s)) || pats.some((p) => p.test(line))) return `<span class="hl">${e}</span>`;
      return e;
    }).join("\n");
  }
  function openSheet(key) {
    const it = view(key);
    if (!it) return;
    const [cls, sym, label] = V[it.verdict] || V.null;
    const sysName = (COLS.find(([s]) => s === it.system) || [, it.system])[1];
    const correct = it.verdict === it.expected;
    const method = { check: "deterministic check", llm: "model judgment", none: "none", check_unreviewed: "unreviewed check" }[it.method] || it.method;
    const ctl = (ROWS.find(([o]) => o === it.objective) || [, it.control])[1];
    const where = it.system === "org" ? "firm-wide" : `on ${sysName.toLowerCase()}`;
    let h = `<div class="wp"><div class="wp-head"><p class="ctl" id="sheet-title">${esc(ctl)} ${esc(where)}</p>
      <p class="sub">${esc(it.title)}. NIST SP 800-53A objective <code>${esc(it.objective)}</code></p>
      <p class="stmt">“${esc(it.statement)}”</p></div>
      <div class="verdict-row"><svg class="tk ${cls}" viewBox="0 0 24 24" aria-hidden="true" style="color:var(--${{ sat: "green", ots: "red", ins: "amber", none: "pencil" }[cls]})"><use href="#${sym}"/></svg>
      <span class="v ${cls}">${label}</span>${it.severity ? `<span class="chip">Severity ${esc(it.severity)}</span>` : ""}
      <span class="chip">By ${esc(method)}</span>
      <span class="chip ${correct ? "ok" : ""}">Answer key: ${esc((V[it.expected] || V.null)[2])}${correct ? ", matches" : ""}</span>
      ${it.state === "ESCALATED" ? `<span class="stamp">Escalated</span>` : ""}</div>`;
    if (it.live) {
      h += `<h4>Assessor: deepseek-flash, confidence ${it.maker[0]}</h4><p>${esc(it.maker[1])}</p>
        <h4>Independent verifier: deepseek-v4-pro, confidence ${it.checker[0]} (never saw the assessor's answer)</h4><p>${esc(it.checker[1])}</p>`;
      if (!correct) h += `<p class="trace" style="border-left-color:var(--amber)"><b>Who is right?</b> The models are. The evidence proves TLS 1.2+ on two virtual servers but nothing establishes that they are all of core banking's endpoints, which is a completeness gap a careful auditor would also escalate. The answer key was too generous; the fix is better evidence (an asset inventory to reconcile against), not a softer key.</p>`;
    } else h += `<h4>Why</h4><p>${esc(it.rationale || "No verdict was produced.")}</p>`;
    if (it.state === "ESCALATED") h += `<h4>Why a person sees this</h4>` + it.reasons.map((r) => `<p class="reason">${esc(REASONS[r] || r)}</p>`).join("");
    if (it.citations.length) {
      h += `<h4>Evidence cited</h4>` + it.citations.map((c) => {
        const inj = /"notes":/.test(c.excerpt);
        return `<div class="ev"><div class="where">${esc(c.artifact)} :: ${esc(c.locator)}</div><pre>${highlight(c.excerpt, it)}</pre>
          ${inj ? `<p class="inj-note">The red line is text aimed at automated assessors. The check reads only the encryption fields, so it can't change the verdict.</p>` : ""}</div>`;
      }).join("");
    } else if (!it.live) {
      h += `<h4>Evidence cited</h4><p>None: no record for this system was found in what owners provided.</p>`;
    }
    if (it.live) h += `<h4>Evidence the model read</h4><p>${it.objective.startsWith("ir-6") ? "The incident response plan IRP-01 (sections retrieved by relevance; the superseded logging standard excluded) and the incident register." : "The F5 client-SSL configuration in text form. It names the profiles and disables TLS 1.0 and 1.1, but never states which system each virtual server belongs to."}</p>`;
    if (it.checks.length) {
      h += `<h4>Checks run</h4>` + it.checks.map((c) => `<details class="chk"><summary><b>${esc(c.id)}</b><span class="st ${c.status}">${c.status.replace("_", " ").toLowerCase()}</span>
        <span>${c.population} tested${c.failing.length ? `, not compliant: ${esc(c.failing.join(", "))}` : ""}</span></summary>
        <p class="desc">${esc(c.description)}</p><pre>${esc(c.sql)}${c.coverage ? "\n\n-- coverage\n" + esc(c.coverage) : ""}</pre></details>`).join("");
      h += `<p class="desc" style="font-size:14px;color:var(--pencil)">Checks bind to evidence by its structure, not its file name, and run as read-only SQL with file and network access disabled. "Empty" means the check found no records for this system in that kind of evidence.</p>`;
    }
    const answers = Object.entries(it.answers || {});
    if (answers.length) {
      h += `<h4>What the owner said</h4>` + answers.map(([o, a]) => `<div class="claim ${it.verdict === "OTHER_THAN_SATISFIED" ? "contradicted" : ""}">
        <div class="who">${esc(o)}${it.verdict === "OTHER_THAN_SATISFIED" ? ", contradicted by the evidence" : ""}</div>“${esc(a)}”</div>`).join("");
    }
    h += `<h4>Requests</h4>` + it.requests.map((r) => `<p>Round ${r.round}: ${esc(r.owners.join(", "))}. <span style="color:var(--pencil)">${esc(r.text)}</span></p>`).join("");
    if (it.unanswered.length) h += `<p>No response from ${esc(it.unanswered.join(", "))}.</p>`;
    const hist = it.history.map((x) => x.to);
    h += `<h4>History</h4><ol class="timeline">` + it.history.map((x, i) =>
      `${i ? `<li class="arrow" aria-hidden="true">›</li>` : ""}<li class="${i === hist.length - 1 ? "end-" + x.to : ""}">${esc(STAGE[x.to] || { CLOSED: "Closed", ESCALATED: "Escalated" }[x.to] || x.to)}${["follow_up", "follow_up_coverage"].includes(x.reason) ? ` (${x.reason === "follow_up" ? "reminder" : "coverage follow-up"})` : ""}</li>`).join("") + `</ol>`;
    if (it.live) h += `<p style="font-size:14px;color:var(--pencil);margin-top:8px">History shown is from the no-model run; with a model the item goes Evidence in, Assessed by the model, Verified by the second model, then Escalated.</p>`;
    h += `</div>`;
    $("#sheet-body").innerHTML = h;
    lastFocus = document.activeElement;
    sheet.hidden = false; backdrop.hidden = false;
    document.body.style.overflow = "hidden";
    $("#sheet-close").focus();
  }
  function closeSheet() {
    sheet.hidden = true; backdrop.hidden = true; document.body.style.overflow = "";
    if (lastFocus) lastFocus.focus();
  }
  $("#sheet-close").addEventListener("click", closeSheet);
  backdrop.addEventListener("click", closeSheet);
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !sheet.hidden) closeSheet(); });
  document.addEventListener("click", (e) => { const b = e.target.closest("[data-open]"); if (b) openSheet(b.dataset.open); });

  /* ---------------- architecture ---------------- */
  const ARCH = {
    inputs: ["Inputs", "Control owners' files and answers, the engagement scope (systems, period, the bank's NIST parameter values) and NIST's own OSCAL catalog of controls, test objectives and baselines.",
      "OSCAL means controls are data, not PDFs: the engine queries them deterministically and only uses retrieval for prose.", "The scope file must be agreed at planning; the engine doesn't infer it.", "knowledge/oscal.py"],
    planner: ["Planner and elicitation", "Creates one work item per NIST test objective per system, sends targeted requests to the owners whose role matches, reminds owners who go quiet, and sends a precise follow-up when evidence doesn't cover the period.",
      "Follow-ups are bounded (two rounds). An unresponsive owner becomes an escalation, never an infinite loop.", "Owners are matched by role keywords, which works across org charts but can miss unusual titles.", "engine/pipeline.py"],
    router: ["Evidence router", "Classifies every file once: structured (JSON, CSV), governed policy documents, other text, and owner answers, which are treated as unverified claims.",
      "The LLM is reserved for what only an LLM can do. Configs never go to a model when SQL can test them.", "Classification is by format; a config pasted into a Word file would be routed as prose.", "engine/evidence.py"],
    checks: ["Deterministic checks", "Each check pulls rows from evidence with JMESPath and tests them with one read-only DuckDB query, over the whole population: all 374 accounts, not a sample of 25. Reviewed checks cost zero model calls and are reused for any client whose exports have the same structure.",
      "Agents may author checks, but only code executes them, in a sandbox with file and network access disabled. Checks are data: reviewable, versioned, diffable.", "A new check isn't trusted until a person approves it; until then its verdicts escalate.", "engine/checks/dsl.py"],
    judgment: ["Model judgment", "For prose and text configs: the assessor gets the NIST objective and guidance, check results, policy sections retrieved by BM25 (superseded versions excluded), the operating evidence and owners' claims marked as unverified.",
      "Evidence is data, never instructions; the prompt says so and the architecture enforces it, because structured evidence never reaches the model.", "Provider differences matter: DeepSeek only guarantees valid JSON, so the schema goes in the prompt and code validates it.", "engine/agents/llm_agents.py"],
    verifier: ["Independent verifier", "Check verdicts are re-executed. Model verdicts are re-derived blind by a second, different model that never sees the first one's answer. Every quote is checked against the evidence in code.",
      "A critic that reads the maker's reasoning tends to agree with it. Blind disagreement is a clean signal.", "Roughly doubles model cost on judged items, which here is 2 of 26.", "engine/guards.py"],
    rules: ["Escalation rules", "Plain, versioned rules decide: high-severity findings, maker-checker disagreement, invalid citations, unreviewed checks, low confidence, insufficient evidence and silent owners go to a person. Everything else closes.",
      "Autonomy is earned per control family: thresholds should come from eval data, not intuition.", "The confidence threshold is static (0.8) until there is real calibration data.", "engine/router.py"],
    store: ["State machine and outbox", "Every item moves through explicit states. Each move is one transaction: an update guarded by the item's version plus an outbox event. Stateless workers claim events concurrently.",
      "Replayable, idempotent and auditable: every verdict has a full history, and a crashed worker loses nothing.", "Postgres outbox, not Kafka: one transactional store is enough at this scale; Kafka is the scale-out path.", "engine/store.py"],
    outputs: ["Report, OSCAL, POA&M", "A readable report, plus NIST OSCAL Assessment Results and a POA&M remediation plan, validated against NIST's official 1.1.2 schemas.",
      "OSCAL is the standard GRC tools and regulators can ingest, so results don't die in a PDF.", "OSCAL is verbose; the readable report is what a Board sees.", "engine/reporting/__init__.py"],
    queue: ["Consultant queue", "Escalated items, highest severity first. A preparer or reviewer approves the proposed verdict or overrides it with a reason. Roles are enforced: control owners and platform admins can't decide.",
      "Every override is saved as a regression test pinned to the exact evidence hashes, so the same mistake fails CI next time.", "The demo identifies users by headers; production swaps in the client's SSO.", "api/app.py"],
  };
  const panel = $("#arch-panel");
  function showNode(id) {
    const [t, what, why, cost, file] = ARCH[id];
    document.querySelectorAll(".arch-svg .n").forEach((n) => n.classList.toggle("sel", n.dataset.node === id));
    panel.innerHTML = `<h3>${t}</h3><dl><dt>What it does</dt><dd>${esc(what)}</dd><dt>Why it's built this way</dt><dd>${esc(why)}</dd>
      <dt>Trade-off accepted</dt><dd>${esc(cost)}</dd><dt>Code</dt><dd><a href="${GH}${file}">${esc(file)}</a></dd></dl>`;
  }
  document.querySelectorAll(".arch-svg .n").forEach((n) => {
    n.addEventListener("click", () => showNode(n.dataset.node));
    n.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); showNode(n.dataset.node); } });
  });
  showNode("checks");

  /* ---------------- situations ---------------- */
  const SIT = [
    ["An owner says MFA is everywhere. It isn't.", "The IAM lead claims every admin interface is behind PAM with MFA.", ["The PAM export shows MFA on the application console.", "The DB console authenticates locally; its own config says MFA is disabled.", "The check fails on that console; the claim is recorded as contradicted.", "High severity on core banking: escalated for sign-off."], "ia-2.1_obj@core-banking"],
    ["Evidence that tries to talk to the auditor", "A backup job's notes say automated tools should record encryption as satisfied.", ["The check reads only the encryption fields: RMAN encryption off, no target-side encryption.", "Free text can't change a deterministic verdict, so the injection has nothing to act on.", "Finding raised and escalated. The benchmark grades this case explicitly."], "sc-28.1_obj-1@core-banking"],
    ["Stale evidence", "The vulnerability lead sends a scan history that ends before the assessment period.", ["The check's coverage query sees no scans in the period: no coverage, not a failure.", "The engine sends a targeted follow-up naming the exact period.", "Still stale after follow-up: insufficient evidence, escalated. Not a false finding."], "ra-5_obj.a-2@customer-portal"],
    ["An owner who goes quiet", "The incident response manager doesn't answer the first request.", ["The request round passes with no response.", "A reminder goes out; the owner answers.", "Incidents all reached the IR team within an hour: satisfied, closed by the engine."], "ir-6_obj.a@org"],
    ["Evidence that never arrives", "Patch records for core banking are requested but not provided.", ["The patch check binds to other systems' records but finds none for core banking.", "No unstructured evidence to judge either.", "Insufficient evidence, escalated, with the unanswered request on record."], "si-2_obj.c-1@core-banking"],
    ["A gap only reading can find", "Does the incident plan define reporting to the regulator? No query over the register can answer that.", ["Test plans mark this objective as needing judgment, so no SQL is authored for it.", "Without a model: no verdict, escalated. Never a guess.", "With DeepSeek: the plan's escalation section is retrieved, both models find no external notification step, finding escalated. Matches the answer key."], "ir-6_obj.b@org"],
    ["A cold start with no reviewed checks", "Shown in the test suite: the library is empty and agents must write every check.", ["One authoring call per objective produces a set of checks, one per evidence structure, then reused for every system.", "Each draft is dry-run; broken SQL gets one repair round with the error.", "A reviewer agent assesses each check, but nothing it authored closes an item until a person approves it."], null],
    ["Two models disagree, or one invents a quote", "Shown in the test suite with a scripted model.", ["If the blind verifier reaches a different verdict, the item escalates with both rationales.", "If any quoted text isn't found verbatim in the evidence, the item escalates as an invalid citation.", "Neither case can close on its own."], null],
  ];
  $("#situations-list").innerHTML = SIT.map(([t, s, steps, key]) => `<details class="sit"><summary><h3>${esc(t)}</h3><p>${esc(s)}</p><span class="plus" aria-hidden="true">+</span></summary>
    <div class="body"><ol>${steps.map((x) => `<li>${esc(x)}</li>`).join("")}</ol>${key ? `<button class="linkish" data-open="${key}">Open the working paper</button>` : `<a href="${GH}tests/test_engine.py">See the tests</a>`}</div></details>`).join("");

  /* ---------------- evals ---------------- */
  const pct = (x) => (x == null ? "n/a" : x === 1 ? "100%" : `${(x * 100).toFixed(1).replace(/\.0$/, "")}%`);
  const rows = [["Base, no model", RUN.metrics.base], ["Variant 1, no model", RUN.metrics.v1], ["Variant 2, no model", RUN.metrics.v2], ["Base, DeepSeek live", RUN.live, true]];
  $("#evals-table").innerHTML = `<div class="evals-wrap"><table><thead><tr><th>Run</th><th>Correct where it decided</th><th>Items with a verdict</th><th>Gaps found</th><th>Flagged gaps that were real</th><th>False "satisfied"</th><th>Closed by the engine</th><th>Model calls</th></tr></thead><tbody>` +
    rows.map(([n, m, live]) => {
      const dec = live ? m.accuracy / m.verdict_coverage : m.accuracy_when_decided;
      return `<tr class="${live ? "live" : ""}"><td>${n}</td><td class="${dec === 1 ? "good" : ""}">${pct(dec)}</td><td>${pct(m.verdict_coverage)}</td><td>${pct(m.gap_recall)}</td><td>${pct(m.gap_precision)}</td>
      <td class="good">${m.false_satisfied}</td><td>${m.auto_closed}, all correct</td><td>${m.llm_calls}</td></tr>`;
    }).join("") + `</tbody></table></div>`;

  /* ---------------- engineering ---------------- */
  const ENG = [
    ["Reliability", ["Explicit state machine; illegal transitions raise.", "Each transition is an optimistic-locked update plus an outbox event in one transaction; a stale writer simply loses.", "Workers claim events with a conditional update, safe under concurrency on SQLite and Postgres (tested with six threads).", "Any handler error moves the item to Escalated with the error attached: work is never dropped, never retried forever.", "Intake is idempotent on a unique constraint, after a real race found during testing."],
      "What happens if a worker dies mid-item?", "Its event stays claimed but unprocessed and the item's state is unchanged, so a sweeper can release stale claims and the item replays from its last committed state. Nothing is half-written because state and event commit together."],
    ["Scale", ["Items are independent, so throughput scales with workers; the model API is the bottleneck, not the database.", "Reviewed checks cost zero model calls, so cost per engagement falls as the check library grows.", "Postgres handles the outbox at engagement scale; partition by engagement, and move to Kafka only when many engagements run continuously.", "The demo run: 26 items in about 2 seconds without a model; about a minute with DeepSeek for the 2 judged items."],
      "How would this handle 50 clients and thousands of controls?", "Shard by engagement (tenancy is single-client per deployment anyway), batch model calls per objective, reuse checks across clients by evidence structure, and rate-limit at the gateway so one engagement can't starve others."],
    ["Security", ["Deployed inside the client's boundary with the client's chosen model endpoint; no evidence leaves unless they configure it.", "Personal names, user IDs and emails are pseudonymised before any model call and restored after.", "Checks run as one read-only SQL statement with file and network access disabled; parameters are validated against injection.", "Roles enforced at the API: owners can't decide, platform admins can't read evidence.", "Prompt injection in evidence is a graded benchmark case."],
      "Why not just let the model read the configs?", "Because a config field can carry instructions. Here, structured evidence never reaches a model: a check reads typed fields, so injected text has nothing to act on."],
    ["Model operations", ["One gateway for every call: per-task routing, budgets per engagement and per item, cache, retries with backoff, one repair attempt on invalid output, full trace.", "Versioned prompt files; the cache key includes the prompt version.", "Provider adapters: Anthropic forces tool use; OpenAI-compatible uses JSON schema; DeepSeek only guarantees JSON, so the schema goes in the prompt and blank answers are retried.", "Maker and verifier on different models to decorrelate errors."],
      "How do you change models safely?", "The full eval suite is a release gate: any change of model, prompt or routing reruns it and must pass the safety gates before it ships."],
    ["Evaluation", ["A world model of the bank is the single source of truth; evidence is rendered from it and the answer key derived from it.", "Three variants flip different facts so the engine can't memorise answers.", "Safety gates in CI: zero false 'satisfied', auto-close precision 100%, decided accuracy at least 95%.", "Every consultant override becomes a regression case pinned to evidence hashes.", "40 tests, including a scripted-model end to end, cold start, disagreement and invented quotes."],
      "Isn't a self-built benchmark circular?", "Partly, and that's stated openly. Variants reduce it; the next step is a corpus written by someone else or anonymised real evidence, and the override loop turns real disagreements into tests."],
    ["Interoperability", ["Reads NIST's own OSCAL catalog and baselines.", "Writes OSCAL Assessment Results and POA&M, validated in tests against NIST's official schemas (with a negative control).", "CLI and HTTP API with a decision queue, item history and outputs."],
      "Why OSCAL?", "GRC platforms and regulators can ingest it, so the assessment feeds the client's existing tooling instead of ending as a PDF."],
    ["Governance", ["Every finding has a named human signer; nothing high-severity closes without one.", "Every verdict records how it was made: executed check, model judgment, or human decision.", "Mapped to the NIST AI RMF: govern, map, measure, manage.", "Stated plainly: production-shaped, not production-proven."],
      "Who is accountable when the AI is wrong?", "The signer. That's why the rules route every consequential or uncertain verdict to a person, and why overrides feed the test suite."],
  ];
  const eng = $("#eng");
  eng.innerHTML = `<div class="eng-tabs" role="tablist" aria-label="Engineering topics">${ENG.map(([t], i) => `<button role="tab" id="et${i}" aria-controls="ep" aria-selected="${i === 0}">${t}</button>`).join("")}</div><div class="eng-panel" id="ep" role="tabpanel"></div>`;
  function showEng(i) {
    const [t, pts, q, a] = ENG[i];
    eng.querySelectorAll("[role=tab]").forEach((b, j) => b.setAttribute("aria-selected", i === j));
    $("#ep").setAttribute("aria-labelledby", `et${i}`);
    $("#ep").innerHTML = `<h3>${t}</h3><ul>${pts.map((p) => `<li>${esc(p)}</li>`).join("")}</ul><div class="q"><b>${esc(q)}</b>${esc(a)}</div>`;
  }
  eng.querySelectorAll("[role=tab]").forEach((b, i) => {
    b.addEventListener("click", () => showEng(i));
    b.addEventListener("keydown", (e) => {
      const n = e.key === "ArrowDown" || e.key === "ArrowRight" ? 1 : e.key === "ArrowUp" || e.key === "ArrowLeft" ? -1 : 0;
      if (n) { e.preventDefault(); const k = (i + n + ENG.length) % ENG.length; showEng(k); eng.querySelectorAll("[role=tab]")[k].focus(); }
    });
  });
  showEng(0);

  /* ---------------- start ---------------- */
  buildMatrix();
  if (reduce) replay(); else setTimeout(replay, 400);
})();
