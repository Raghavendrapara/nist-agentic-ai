(() => {
  const RUN = window.RUN, A = RUN.agents;
  const GH = "https://github.com/Raghavendrapara/nist-agentic-ai/blob/main/";
  const $ = (s, el = document) => el.querySelector(s);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const J = (o) => JSON.stringify(o, null, 2);

  /* ---------------- roster ---------------- */
  const ROSTER = [
    { n: "Planner", k: "code", reads: "Scope, NIST OSCAL catalog, test plans", makes: "One work item per objective × system",
      can: ["Render each NIST objective with the bank's own parameter values", "Pick owners by role keyword, so it works on any org chart"],
      not: ["Invent controls outside the scope", "Decide anything about compliance"], file: "engine/pipeline.py" },
    { n: "Elicitation", k: "code", reads: "Test plan, owner responses", makes: "Requests, reminders, coverage follow-ups",
      can: ["Remind silent owners", "Send a targeted follow-up naming the exact period when evidence is stale"],
      not: ["Loop forever: two rounds, then escalate", "Treat an owner's answer as proof"], file: "engine/pipeline.py" },
    { n: "Evidence router", k: "code", reads: "Every received file", makes: "Classified evidence: structured, policy, text, answer",
      can: ["Hash and store each file immutably", "Exclude superseded policy versions"],
      not: ["Send structured evidence to a model"], file: "engine/evidence.py" },
    { n: "Check author", k: "model", reads: "Objective, parameter names, evidence structures (data-light)", makes: "A set of SQL checks, one per evidence structure",
      prompt: "check_author", schema: "AuthoredCheckSet",
      can: ["Write checks only on a cold start, once per objective", "Get one repair attempt with the execution error"],
      not: ["Execute anything: code runs its checks", "Put client values in a check", "Close an item: its checks stay unreviewed until a person approves"], file: "engine/agents/llm_agents.py" },
    { n: "Check runner", k: "code", reads: "Check + evidence", makes: "Pass, fail, no coverage or empty, with exact rows",
      can: ["Bind evidence by structure, not file name", "Test the whole population"],
      not: ["Run anything but one SELECT", "Touch files or the network (disabled in the sandbox)"], file: "engine/checks/dsl.py" },
    { n: "Assessor", k: "model", reads: "Objective, NIST guidance, check results, retrieved policy sections, text evidence, owners' claims", makes: "Verdict, rationale, citations with verbatim quotes, confidence",
      prompt: "assessor", schema: "ModelVerdict",
      can: ["Judge prose and text configs", "Answer insufficient evidence when coverage is missing"],
      not: ["See personal names (masked by the gateway)", "Follow instructions found in evidence", "Close an item by itself"], file: "engine/agents/llm_agents.py" },
    { n: "Verifier", k: "model", reads: "The same evidence as the assessor, never the assessor's answer", makes: "An independent verdict, on a different model",
      prompt: "verifier", schema: "ModelVerdict",
      can: ["Disagree, which escalates the item", "Re-run checks deterministically for check-based verdicts"],
      not: ["Read the maker's reasoning (blind by design)"], file: "engine/pipeline.py" },
    { n: "Check reviewer", k: "model", reads: "An authored check and its result", makes: "Approve or reject, with issues",
      prompt: "check_reviewer", schema: "CheckReview",
      can: ["Flag checks that treat missing values as compliant"],
      not: ["Rewrite the check", "Make a check trusted: only a person can"], file: "engine/agents/llm_agents.py" },
    { n: "Escalation router", k: "code", reads: "Maker, checker, severity, citation guard, unanswered requests", makes: "Closed, or escalated with reasons",
      can: ["Apply versioned rules, the same way every time"],
      not: ["Use a model", "Close a high-severity finding without a person"], file: "engine/router.py" },
  ];
  $("#roster").innerHTML = ROSTER.map((r, i) => `<div class="ag" role="listitem"><button aria-expanded="false" aria-controls="agd${i}">
      <span class="nm">${r.n}</span><span class="kind ${r.k}">${r.k === "model" ? "Model" : "Code"}</span>
      <span class="io"><b>Reads</b> ${esc(r.reads)}</span><span class="io"><b>Produces</b> ${esc(r.makes)}</span><span class="pl" aria-hidden="true">+</span></button>
      <div class="detail" id="agd${i}" hidden></div></div>`).join("");
  $("#roster").querySelectorAll(".ag > button").forEach((b, i) => b.addEventListener("click", () => {
    const ag = b.parentElement, d = ag.querySelector(".detail"), r = ROSTER[i], open = d.hidden;
    d.hidden = !open; ag.classList.toggle("open", open); b.setAttribute("aria-expanded", open);
    if (open && !d.innerHTML) {
      const left = `<div><h5>It does</h5><ul>${r.can.map((x) => `<li>${esc(x)}</li>`).join("")}</ul><h5>It is not allowed to</h5><ul class="not">${r.not.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>
        <h5>Code</h5><a href="${GH}${r.file}">${r.file}</a></div>`;
      const right = r.prompt
        ? `<div><h5>System prompt <code>engine/prompts/${r.prompt}.md</code>, version ${A.prompts[r.prompt].version}</h5><pre>${esc(A.prompts[r.prompt].system)}</pre>
           <h5 style="margin-top:12px">Output must match <code>${r.schema}</code>, validated in code</h5><pre>${esc(J(A.schemas[r.schema]))}</pre></div>`
        : `<div><h5>Why code, not a model</h5><p>${r.n === "Escalation router" ? "Who gets a human must be predictable and auditable. Rules can be reviewed, versioned and tested; a model's routing can't." : "This step has one right answer. Code gives it every time, for free, and leaves a precise trace."}</p></div>`;
      d.innerHTML = left + right;
    }
  }));

  /* ---------------- tracer ---------------- */
  const LANES = ["Store and outbox", "Dispatcher", "Agents", "Model gateway", "Model", "People"];
  const LK = ["Postgres / SQLite", "8 workers", "stage handlers", "budgets, masking", "DeepSeek", "owners, consultant"];
  const ev = A.ir6b_events;
  const evRow = (i) => J(ev[Math.min(i, ev.length - 1)]);
  const plan = `ir-6_obj.b:\n  approach: judgment      # needs reading: never author SQL for this\n  ask: [Incident]          # matched by role keyword\n  evidence: Incident response plan and incident register,\n            including any external notifications made.\n  policy_terms: incident external notification regulator customers ...`;
  const SCEN = {
    item: { label: "One item, end to end", steps: [
      [2, 0, "create item + event", "", "The planner writes the item", "The item and its first outbox event are written in one transaction. This row is the real event from the run.", evRow(0)],
      [0, 1, "claim event", "", "A worker claims the event", "Any of 8 workers may try; a conditional update guarantees exactly one wins. Tested with 6 threads racing over 30 events.", `UPDATE events SET claimed_at = now()\nWHERE id = ${ev[0].id} AND claimed_at IS NULL;\n-- rowcount = 1: this worker owns it\n-- rowcount = 0: another worker got there first`],
      [1, 2, "on_planned", "", "Dispatch to the stage handler", "The dispatcher looks at the item's state and runs the matching handler. Stale events (item already moved on) are acknowledged and ignored.", plan],
      [2, 5, "request round 0", "human", "Evidence requested", "Requests go to owners whose role matches the plan, plus the policy owner.", `to: ciso, ir-manager\n"Incident response plan and incident register, including any external notifications made."`],
      [5, 2, "no response", "human", "An owner goes quiet", "The incident response manager doesn't answer. The item loops on REQUESTED with the round counter incremented: a reminder, recorded as its own event.", evRow(2)],
      [5, 2, "files arrive", "human", "Evidence arrives after the reminder", "Each file is hashed into the vault and classified. The plan is a governed policy; the register is structured.", `ir-manager/IRP-01_incident_response_plan_v4.0.md   -> policy (approved)\nir-manager/incident_register.csv                  -> structured\nciso/ISP-07_..._v2.0.md                           -> policy (superseded: excluded)`],
      [2, 2, "route: judgment", "", "No SQL can answer this", "The plan marks IR-6(b) as judgment. Whether a plan defines regulator notification is a question of reading, so no check is authored and the item goes to the assessor.", `checks = library.for_objective("ir-6_obj.b")   # none\nif plan.approach == "check": author_checks(...)  # skipped: judgment\n-> model judgment`],
      [2, 3, "assessor request", "model", "Through the gateway", "Every model call passes the same gate: budget check, personal names masked, cache lookup, then the call with retries.", `budget: 0 of 600,000 tokens used; 0 of 8 calls on this item\nmask:   "${A.masked_example}"\ncache:  key = sha256(provider, model, prompt@version, system, user, schema)  -> miss`],
      [3, 4, "deepseek-flash", "model", "The exact prompt the engine built", "This is the real user prompt for this item, rendered by the engine (shortened for display). Policy sections were retrieved by BM25; the superseded standard is excluded.", A.ir6b_prompt.user],
      [4, 3, "JSON verdict", "model", "Validated against a schema", "DeepSeek only guarantees valid JSON, so the schema travels in the prompt and code validates the answer. One repair attempt if it fails; blank answers are retried.", J(A.schemas.ModelVerdict)],
      [3, 0, "ASSESSED", "", "The maker's verdict is stored", "In the live run the assessor found no step for notifying the regulator or customers: a finding, citing IRP-01 §6.", evRow(5)],
      [2, 4, "verifier, blind", "model", "A second model, a different prompt, no peeking", "deepseek-v4-pro gets the same evidence but never the first verdict. Agreement is evidence; disagreement escalates.", A.prompts.verifier.system],
      [2, 2, "citation guard", "", "Every quote checked in code", "Each cited passage must appear verbatim in the cited file, or the item escalates as an invalid citation.", `"Incidents are escalated according to severity."\n  in ir-manager/IRP-01_incident_response_plan_v4.0.md  -> found\n\n"The CISO notifies the regulator within 6 hours"\n  -> not found -> citation_invalid -> escalate`],
      [2, 0, "rules: escalate", "", "Rules decide who sees it", "Finding + high severity: a person signs it off. The rule is code, versioned, the same every time.", J({ escalation_reasons: ["high_severity_finding"], severity: "high" })],
      [0, 5, "consultant queue", "human", "A person decides", "A reviewer approves or overrides with a reason. An override is frozen as a regression test pinned to the evidence hashes, so the same mistake fails CI next time.", `POST /items/meridian-base:ir-6_obj.b@org/decision\n{"action": "approve"}\n\n# or\n{"action": "override", "verdict": "...", "reason": "..."}\n-> evals/regression/ir-6_obj.b@org__meridian-base.yaml`],
    ] },
    cold: { label: "Cold start: agents write the checks", steps: [
      [0, 2, "evidence received", "", "No reviewed check exists", "IA-2(1) on core banking. The library is empty, and the plan says this objective is checkable, so an agent writes the checks.", `library.for_objective("ia-2.1_obj")  -> []\nplan.approach == "check"             -> author`],
      [2, 3, "author, once", "model", "One authoring call per objective", "A lock per objective means three systems need one call, not three. The agent sees the structure of the evidence, not its data.", A.author_prompt],
      [3, 4, "check author", "model", "A set, not one check", "Evidence is heterogeneous: PAM-managed consoles and locally authenticated ones. One check per structure. A single check missed the DB console during testing.", J(A.schemas.AuthoredCheckSet)],
      [2, 2, "dry run", "", "Execute in the sandbox", "Each draft is bound to evidence by structure and executed as one read-only query, with file and network access disabled. A broken draft gets one repair round with the error.", `SET enable_external_access = false;\nSET lock_configuration = true;\n-- only SELECT/WITH; no ATTACH, COPY, read_csv, PRAGMA...\n-> local-console-mfa: FAIL (cbs-db-admin-console)`],
      [2, 0, "save unreviewed", "", "Stored, but not trusted", "The checks are saved with status unreviewed and reused for the other systems.", `authored_checks: ia-2.1_obj:local-console-mfa@v1  status=unreviewed  authored_by=agent`],
      [2, 4, "check reviewer", "model", "A second agent reviews the check", "On the verifier model: does the SQL really test the objective, and does it treat missing values as non-compliant?", A.prompts.check_reviewer.system],
      [2, 0, "rules: escalate", "", "Nothing closes on an unreviewed check", "Even a correct verdict escalates while the check is unreviewed.", J({ escalation_reasons: ["high_severity_finding", "unreviewed_check"] })],
      [5, 0, "approve check", "human", "A person approves the check once", "From then on it runs in every engagement whose evidence has the same structure, with zero model calls.", `POST /checks/ia-2.1_obj:local-console-mfa@v1/review\n{"approve": true}   # reviewer or engagement lead only`],
    ] },
    many: { label: "Many workers at once", steps: [
      [2, 0, "26 items planned", "", "Fan-out", `26 items produced ${A.event_count} outbox events in the run. Items never share state, so they run in parallel.`, `items: 26   events: ${A.event_count}   workers: 8\nno model: about 2 seconds end to end`],
      [0, 1, "claim batch", "", "Workers pull, nobody pushes", "Each worker claims a batch of unclaimed events; the conditional update makes double-processing impossible.", `SELECT ... WHERE claimed_at IS NULL ORDER BY id LIMIT 32;\nUPDATE ... SET claimed_at = now() WHERE id = ? AND claimed_at IS NULL;`],
      [2, 0, "stale write", "", "Two writers, one wins", "A transition only applies if the item's state and version are what the writer read. The loser's update matches no row and is dropped.", `UPDATE items SET state='ASSESSED', version=version+1\nWHERE id=? AND state='EVIDENCE_RECEIVED' AND version=4;\n-- rowcount 0 -> someone else moved it: no-op`],
      [2, 0, "same file twice", "", "A real race, found in testing", "Two workers stored the same evidence file at once and the check-then-insert raced. Intake is now idempotent on a unique constraint.", `UNIQUE (engagement_id, path, sha256)\nIntegrityError -> already recorded -> continue`],
      [1, 0, "handler error", "", "Failures become escalations", "If a handler throws, the item moves to ESCALATED with the error attached and the event is marked processed. Work is never dropped, never retried forever.", J({ state: "ESCALATED", escalation_reasons: ["engine_error"], error: "TransientError: empty content (finish_reason=stop)" })],
      [3, 4, "rate-limited calls", "model", "The model is the bottleneck", "In the live run, deepseek-flash took 7 to 17 seconds per call and deepseek-v4-pro 18 to 46. The gateway caps tokens per engagement and calls per item, and backs off on 429s.", `max_tokens_per_engagement: 600000\nmax_calls_per_item: 8\nretries: 4, exponential backoff on 429 / 5xx / blank output`],
    ] },
  };
  let cur = "item", idx = 0;
  const scen = $("#scen");
  scen.innerHTML = Object.entries(SCEN).map(([k, v]) => `<button role="tab" data-s="${k}" aria-selected="${k === cur}">${v.label}</button>`).join("");
  scen.querySelectorAll("button").forEach((b) => b.addEventListener("click", () => { cur = b.dataset.s; idx = 0;
    scen.querySelectorAll("button").forEach((x) => x.setAttribute("aria-selected", x === b)); draw(); }));

  const X = (i) => 50 + i * 100, TOP = 58, ROW = 30;
  function draw() {
    const steps = SCEN[cur].steps, H = TOP + steps.length * ROW + 24;
    const svg = $("#seq");
    svg.setAttribute("viewBox", `0 0 600 ${H}`);
    let g = `<defs><marker id="sq" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M2 1L8 5L2 9" fill="none" stroke="context-stroke" stroke-width="1.6"/></marker></defs>`;
    LANES.forEach((l, i) => { g += `<text class="lane-h" x="${X(i)}" y="16">${l}</text><text class="lane-k" x="${X(i)}" y="31">${LK[i]}</text><line class="lane" x1="${X(i)}" y1="40" x2="${X(i)}" y2="${H - 8}"/>`; });
    steps.forEach(([a, b, label, cls], i) => {
      const y = TOP + i * ROW + 12, st = i < idx ? "past" : i === idx ? "now" : "future";
      let shape;
      if (a === b) shape = `<path d="M${X(a)} ${y - 8} h22 v14 h-20" marker-end="url(#sq)"/><text x="${X(a) + 28}" y="${y + 3}">${esc(label)}</text>`;
      else {
        const x1 = X(a) + (b > a ? 4 : -4), x2 = X(b) + (b > a ? -6 : 6), mx = (X(a) + X(b)) / 2;
        shape = `<line x1="${x1}" y1="${y}" x2="${x2}" y2="${y}" marker-end="url(#sq)"/><text x="${mx}" y="${y - 5}" text-anchor="middle">${esc(label)}</text>`;
      }
      g += `<g class="msg ${cls} ${st}" data-i="${i}"><rect x="0" y="${y - 16}" width="600" height="${ROW - 2}" fill="transparent"/>${shape}</g>`;
    });
    svg.innerHTML = g;
    svg.querySelectorAll(".msg").forEach((m) => m.addEventListener("click", () => { idx = +m.dataset.i; draw(); }));
    const [, , , , title, text, payload] = steps[idx];
    $("#step").innerHTML = `<div class="count">Step ${idx + 1} of ${steps.length}</div><h4>${esc(title)}</h4><p>${esc(text)}</p><pre>${esc(payload)}</pre>
      <div class="nav"><button class="btn" id="prev" ${idx === 0 ? "disabled" : ""}>Previous</button><button class="btn" id="next">${idx === steps.length - 1 ? "Start again" : "Next step"}</button></div>`;
    $("#prev").addEventListener("click", () => { idx = Math.max(0, idx - 1); draw(); });
    $("#next").addEventListener("click", () => { idx = idx === steps.length - 1 ? 0 : idx + 1; draw(); });
  }
  draw();
})();
