(() => {
  const svg = document.getElementById("bp");
  if (!svg) return;
  const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const INFO = {
    owners: ["Control owners", "Receive targeted evidence requests, reminders and period-specific follow-ups. Their answers are recorded as unverified claims, never as proof."],
    store: ["State store", "Items with versions, the append-only event log, and a content-addressed evidence vault. Every transition is a version-guarded update plus an event, in one transaction."],
    consultant: ["Consultant", "Works the escalation queue: approve the proposed verdict or override it with a reason. Overrides become regression tests pinned to evidence hashes."],
    planner: ["Planner (code)", "Turns the scope and NIST's OSCAL catalog into one work item per objective per system, with the bank's own parameter values filled in."],
    elicit: ["Elicitation (code)", "Requests evidence from owners matched by role, reminds silent ones, and sends a precise follow-up when evidence doesn't cover the period. Two rounds, then escalate."],
    router: ["Router (code)", "Structured evidence goes to deterministic checks; prose and text configs go to model judgment. Objectives marked 'judgment' never get SQL."],
    runner: ["Check runner (code)", "Binds evidence by structure and runs one read-only SQL query over the whole population, with file and network access disabled."],
    rules: ["Escalation (code)", "Versioned rules: high-severity findings, disagreement, invalid citations, unreviewed checks, low confidence, insufficient evidence and silent owners go to a person."],
    outputs: ["OSCAL + report", "NIST OSCAL Assessment Results and POA&M, validated against the official schemas, plus a readable report."],
    author: ["Check author (model)", "On a cold start, writes a set of SQL checks, one per evidence structure, once per objective. It never executes anything, and its checks stay untrusted until a person approves them."],
    assessor: ["Assessor (model)", "The maker. Judges prose and text configs from the objective, NIST guidance, retrieved policy sections and evidence; must cite verbatim quotes."],
    verifier: ["Verifier (model)", "The blind checker: same evidence, different prompt, different model, never sees the maker's answer. Disagreement escalates."],
    reviewer: ["Check reviewer (model)", "Reviews agent-written SQL: does it test the objective, and does it treat missing values as non-compliant?"],
    gateway: ["Model gateway", "The only door to a model: budget check, personal names masked, cache, retries with backoff, schema validation with one repair, and a trace of every call."],
    flash: ["deepseek-flash", "The maker model in the live run: 7 to 17 seconds per call."],
    pro: ["deepseek-v4-pro", "The checker model: a different model on purpose, to decorrelate errors. 18 to 46 seconds per call in the live run."],
  };
  const cap = document.getElementById("bp-cap");
  const pick = (n) => {
    const [t, d] = INFO[n.dataset.bp];
    svg.querySelectorAll(".bp-n").forEach((x) => x.classList.toggle("sel", x === n));
    cap.innerHTML = `<b>${t}.</b> ${d}`;
  };
  svg.querySelectorAll(".bp-n").forEach((n) => {
    n.addEventListener("click", () => pick(n));
    n.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick(n); } });
  });
  const counters = [...svg.querySelectorAll(".bp-count .n")];
  const finish = () => counters.forEach((c) => (c.textContent = c.dataset.to));
  if (reduce) { svg.pauseAnimations(); finish(); return; }
  const run = () => {
    const t0 = performance.now(), D = 4000;
    const tick = (t) => {
      const k = Math.min(1, (t - t0) / D);
      counters.forEach((c) => (c.textContent = Math.round(+c.dataset.to * k)));
      if (k < 1) requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
  };
  new IntersectionObserver((es, o) => { if (es.some((e) => e.isIntersecting)) { run(); o.disconnect(); } }, { threshold: .3 }).observe(svg);
})();
