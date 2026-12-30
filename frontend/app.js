(() => {
  const cfg = window.EDXSO_CONFIG || { apiBaseUrl: "/api", environmentLabel: "Fictional Assessment Demo" };
  const API_BASE = (cfg.apiBaseUrl || "/api").replace(/\/+$/, "");

  const state = {
    token: sessionStorage.getItem("edxso_token") || "",
    authMode: "login",
    user: null,
    jobs: [],
    ledger: [],
    selectedJobId: null,
    pollTimer: null,
  };

  const envBadge = document.getElementById("envBadge");
  const sessionBar = document.getElementById("sessionBar");
  const availCredits = document.getElementById("availCredits");
  const reservedCredits = document.getElementById("reservedCredits");
  const userEmail = document.getElementById("userEmail");
  const logoutBtn = document.getElementById("logoutBtn");

  const authView = document.getElementById("authView");
  const studioView = document.getElementById("studioView");
  const tabLogin = document.getElementById("tabLogin");
  const tabRegister = document.getElementById("tabRegister");
  const authHeading = document.getElementById("authHeading");
  const authForm = document.getElementById("authForm");
  const fullNameGroup = document.getElementById("fullNameGroup");
  const authName = document.getElementById("authName");
  const authEmail = document.getElementById("authEmail");
  const authPassword = document.getElementById("authPassword");
  const authNotice = document.getElementById("authNotice");
  const authSubmitBtn = document.getElementById("authSubmitBtn");

  const generateForm = document.getElementById("generateForm");
  const productName = document.getElementById("productName");
  const targetAudience = document.getElementById("targetAudience");
  const promptText = document.getElementById("promptText");
  const idemKeyInput = document.getElementById("idemKeyInput");
  const regenKeyBtn = document.getElementById("regenKeyBtn");
  const submitJobBtn = document.getElementById("submitJobBtn");
  const formFeedback = document.getElementById("formFeedback");
  const studioBanner = document.getElementById("studioBanner");

  const escrowSteps = document.getElementById("escrowSteps");
  const selectedJobBadge = document.getElementById("selectedJobBadge");
  const refreshBtn = document.getElementById("refreshBtn");
  const jobDetailBar = document.getElementById("jobDetailBar");
  const jobsTbody = document.getElementById("jobsTbody");
  const ledgerTbody = document.getElementById("ledgerTbody");
  const ledgerCount = document.getElementById("ledgerCount");

  if (cfg.environmentLabel) {
    envBadge.textContent = cfg.environmentLabel;
  }

  function newIdempotencyKey() {
    if (window.crypto && typeof window.crypto.randomUUID === "function") {
      return "studio-" + window.crypto.randomUUID();
    }
    return "studio-" + Date.now() + "-" + Math.random().toString(16).slice(2, 10);
  }

  function reportClientFailure(kind, targetUrl, detail) {
    try {
      const payload = JSON.stringify({ kind, target_url: String(targetUrl), detail: String(detail).slice(0, 400) });
      if (navigator.sendBeacon) {
        navigator.sendBeacon("/api/telemetry/client-error", new Blob([payload], { type: "application/json" }));
      }
    } catch (_err) {
      // ignore beacon errors
    }
  }

  async function apiFetch(path, options = {}) {
    const url = `${API_BASE}${path}`;
    const headers = new Headers(options.headers || {});
    if (options.body && !headers.has("Content-Type")) {
      headers.set("Content-Type", "application/json");
    }
    if (state.token) {
      headers.set("Authorization", `Bearer ${state.token}`);
    }

    let resp;
    try {
      resp = await fetch(url, { ...options, headers });
    } catch (err) {
      reportClientFailure("api_unreachable", url, err && err.message ? err.message : "Network error");
      throw new Error(`Could not reach ${url}. Verify network connectivity and API origin configuration.`);
    }

    let data = null;
    try {
      data = await resp.json();
    } catch (_err) {
      data = null;
    }

    if (resp.status === 401 && state.token) {
      clearSession();
      throw new Error("Session expired. Please sign in again.");
    }

    if (!resp.ok) {
      const detail = (data && data.detail) || `Request failed with HTTP ${resp.status}`;
      throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
    }

    return data;
  }

  function showBox(el, text, variant) {
    if (!text) {
      el.hidden = true;
      el.textContent = "";
      el.className = "alert-box";
      return;
    }
    el.hidden = false;
    el.textContent = text;
    el.className = `alert-box is-${variant || "info"}`;
  }

  function clearSession() {
    state.token = "";
    state.user = null;
    state.jobs = [];
    state.ledger = [];
    state.selectedJobId = null;
    sessionStorage.removeItem("edxso_token");
    if (state.pollTimer) {
      clearInterval(state.pollTimer);
      state.pollTimer = null;
    }
    renderAuthVisibility();
  }

  function renderAuthVisibility() {
    const loggedIn = Boolean(state.token);
    authView.hidden = loggedIn;
    studioView.hidden = !loggedIn;
    sessionBar.hidden = !loggedIn;
  }

  function setAuthMode(mode) {
    state.authMode = mode;
    const isReg = mode === "register";
    tabLogin.classList.toggle("is-active", !isReg);
    tabLogin.setAttribute("aria-selected", String(!isReg));
    tabRegister.classList.toggle("is-active", isReg);
    tabRegister.setAttribute("aria-selected", String(isReg));
    fullNameGroup.hidden = !isReg;
    authName.required = isReg;
    authHeading.textContent = isReg ? "Create an EDXSO Studio Account" : "Sign in to EDXSO Studio";
    authSubmitBtn.textContent = isReg ? "Create account (10 trial credits)" : "Sign in";
    authPassword.setAttribute("autocomplete", isReg ? "new-password" : "current-password");
    showBox(authNotice, "", "info");
  }

  function shortId(id) {
    if (!id) return "-";
    const s = String(id);
    return s.length > 12 ? `${s.slice(0, 6)}…${s.slice(-4)}` : s;
  }

  function statusMarkup(status) {
    if (status === "running") {
      return `<span class="status-pill status-running"><span class="status-marker" aria-hidden="true"></span>Running</span>`;
    }
    if (status === "succeeded") {
      return `<span class="status-pill status-succeeded">Succeeded</span>`;
    }
    if (status === "failed") {
      return `<span class="status-pill status-failed">Failed · Refunded</span>`;
    }
    return `<span class="status-pill status-queued">Queued</span>`;
  }

  function updateEscrowStrip(job) {
    const nodes = escrowSteps.querySelectorAll(".escrow-step");
    nodes.forEach((n) => n.classList.remove("is-active", "is-done", "is-refunded"));

    if (!job) {
      selectedJobBadge.textContent = "No active job selected";
      return;
    }

    selectedJobBadge.textContent = `Job ${shortId(job.job_id)} · ${job.status.toUpperCase()}`;
    const [stepReserve, stepRender, stepSettle] = nodes;

    if (job.status === "queued") {
      stepReserve.classList.add("is-done");
      stepRender.classList.add("is-active");
    } else if (job.status === "running") {
      stepReserve.classList.add("is-done");
      stepRender.classList.add("is-active");
    } else if (job.status === "succeeded") {
      stepReserve.classList.add("is-done");
      stepRender.classList.add("is-done");
      stepSettle.classList.add("is-done");
    } else if (job.status === "failed") {
      stepReserve.classList.add("is-done");
      stepRender.classList.add("is-refunded");
      stepSettle.classList.add("is-refunded");
    }
  }

  function renderJobDetail(job) {
    if (!job) {
      jobDetailBar.hidden = true;
      jobDetailBar.innerHTML = "";
      return;
    }
    jobDetailBar.hidden = false;
    jobDetailBar.replaceChildren();

    const left = document.createElement("div");
    const strong = document.createElement("strong");
    strong.textContent = job.product_name;
    const meta = document.createElement("span");
    meta.className = "mono";
    meta.textContent = ` (${job.job_id})`;
    left.append(strong, meta);

    const right = document.createElement("div");
    if (job.status === "succeeded" && job.result_summary && job.result_summary.asset_ref) {
      right.textContent = `Output: ${job.result_summary.resolution} · ${job.result_summary.asset_ref}`;
    } else if (job.status === "failed" && job.error_message) {
      right.textContent = `Refunded: ${job.error_message}`;
    } else {
      right.textContent = `Target: ${job.target_audience} · Simulated ${job.simulated_duration_sec}s render`;
    }

    jobDetailBar.append(left, right);
  }

  function renderJobs() {
    jobsTbody.replaceChildren();

    if (!state.jobs.length) {
      const tr = document.createElement("tr");
      const td = document.createElement("td");
      td.colSpan = 5;
      td.className = "empty-cell";
      td.textContent = "No video jobs yet. Complete the brief form on the left to reserve 1 credit and queue your first render.";
      tr.appendChild(td);
      jobsTbody.appendChild(tr);
      updateEscrowStrip(null);
      renderJobDetail(null);
      return;
    }

    if (!state.selectedJobId || !state.jobs.some((j) => j.job_id === state.selectedJobId)) {
      state.selectedJobId = state.jobs[0].job_id;
    }

    let selectedJob = null;
    for (const job of state.jobs) {
      const tr = document.createElement("tr");
      tr.dataset.jobId = job.job_id;
      tr.tabIndex = 0;
      if (job.job_id === state.selectedJobId) {
        tr.classList.add("is-selected");
        selectedJob = job;
      }

      const idTd = document.createElement("td");
      idTd.className = "mono";
      idTd.textContent = shortId(job.job_id);
      idTd.title = job.job_id;

      const prodTd = document.createElement("td");
      prodTd.textContent = job.product_name;

      const stTd = document.createElement("td");
      stTd.innerHTML = statusMarkup(job.status);

      const attTd = document.createElement("td");
      attTd.className = "mono";
      attTd.textContent = `${job.attempts} / ${job.max_attempts}`;

      const durTd = document.createElement("td");
      durTd.className = "mono";
      durTd.textContent = `${job.simulated_duration_sec}s`;

      tr.append(idTd, prodTd, stTd, attTd, durTd);

      const onSelect = () => {
        state.selectedJobId = job.job_id;
        renderJobs();
        renderLedger();
      };
      tr.addEventListener("click", onSelect);
      tr.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          onSelect();
        }
      });

      jobsTbody.appendChild(tr);
    }

    updateEscrowStrip(selectedJob);
    renderJobDetail(selectedJob);
  }

  function formatLedgerAmount(entry) {
    if (entry.entry_type === "reserve") return "-1 avail / +1 held";
    if (entry.entry_type === "capture") return "-1 held (settled)";
    if (entry.entry_type === "release") return "+1 avail / -1 held";
    return `+${entry.amount} avail`;
  }

  function renderLedger() {
    ledgerTbody.replaceChildren();
    ledgerCount.textContent = `${state.ledger.length} ${state.ledger.length === 1 ? "entry" : "entries"}`;

    if (!state.ledger.length) {
      const tr = document.createElement("tr");
      const td = document.createElement("td");
      td.colSpan = 5;
      td.className = "empty-cell";
      td.textContent = "Ledger entries appear here as credits are granted, reserved, captured, or released.";
      tr.appendChild(td);
      ledgerTbody.appendChild(tr);
      return;
    }

    for (const entry of state.ledger) {
      const tr = document.createElement("tr");
      if (state.selectedJobId && entry.job_id === state.selectedJobId) {
        tr.classList.add("is-selected");
      }

      const idTd = document.createElement("td");
      idTd.className = "mono";
      idTd.textContent = `#${entry.id}`;

      const typeTd = document.createElement("td");
      const tag = document.createElement("span");
      tag.className = `ledger-tag ledger-${entry.entry_type}`;
      tag.textContent = entry.entry_type;
      typeTd.appendChild(tag);

      const jobTd = document.createElement("td");
      jobTd.className = "mono";
      jobTd.textContent = shortId(entry.job_id);

      const amtTd = document.createElement("td");
      amtTd.className = "mono";
      amtTd.textContent = formatLedgerAmount(entry);

      const noteTd = document.createElement("td");
      noteTd.textContent = entry.note || entry.reference;

      tr.append(idTd, typeTd, jobTd, amtTd, noteTd);
      ledgerTbody.appendChild(tr);
    }
  }

  function showLoadingSkeletons() {
    jobsTbody.replaceChildren();
    for (let i = 0; i < 3; i += 1) {
      const tr = document.createElement("tr");
      for (let c = 0; c < 5; c += 1) {
        const td = document.createElement("td");
        const bar = document.createElement("div");
        bar.className = "skeleton-line";
        td.appendChild(bar);
        tr.appendChild(td);
      }
      jobsTbody.appendChild(tr);
    }
  }

  async function refreshWorkspace() {
    if (!state.token) return;
    try {
      const [me, jobsRes] = await Promise.all([apiFetch("/me"), apiFetch("/jobs")]);
      state.user = me.user;
      state.ledger = me.recent_ledger || [];
      state.jobs = jobsRes.jobs || [];

      userEmail.textContent = me.user.email;
      availCredits.textContent = String(me.credits.available);
      reservedCredits.textContent = String(me.credits.reserved);
      showBox(studioBanner, "", "info");

      renderJobs();
      renderLedger();
      syncPolling();
    } catch (err) {
      showBox(studioBanner, err.message, "error");
    }
  }

  function syncPolling() {
    const hasOpen = state.jobs.some((j) => j.status === "queued" || j.status === "running");
    if (hasOpen && !state.pollTimer) {
      state.pollTimer = setInterval(refreshWorkspace, 3000);
    } else if (!hasOpen && state.pollTimer) {
      clearInterval(state.pollTimer);
      state.pollTimer = null;
    }
  }

  tabLogin.addEventListener("click", () => setAuthMode("login"));
  tabRegister.addEventListener("click", () => setAuthMode("register"));

  document.querySelectorAll("[data-prefill]").forEach((btn) => {
    btn.addEventListener("click", () => {
      setAuthMode("login");
      authEmail.value = btn.getAttribute("data-prefill") || "";
      authPassword.focus();
    });
  });

  authForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    showBox(authNotice, "", "info");
    authSubmitBtn.disabled = true;

    try {
      const endpoint = state.authMode === "register" ? "/auth/register" : "/auth/login";
      const body =
        state.authMode === "register"
          ? { email: authEmail.value, full_name: authName.value, password: authPassword.value }
          : { email: authEmail.value, password: authPassword.value };

      const res = await apiFetch(endpoint, { method: "POST", body: JSON.stringify(body) });
      state.token = res.access_token;
      sessionStorage.setItem("edxso_token", state.token);
      idemKeyInput.value = newIdempotencyKey();
      renderAuthVisibility();
      showLoadingSkeletons();
      await refreshWorkspace();
    } catch (err) {
      showBox(authNotice, err.message, "error");
    } finally {
      authSubmitBtn.disabled = false;
    }
  });

  logoutBtn.addEventListener("click", clearSession);
  refreshBtn.addEventListener("click", refreshWorkspace);
  regenKeyBtn.addEventListener("click", () => {
    idemKeyInput.value = newIdempotencyKey();
  });

  generateForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    showBox(formFeedback, "", "info");

    const nameVal = productName.value.trim();
    const promptVal = promptText.value.trim();
    if (nameVal.length < 2) {
      showBox(formFeedback, "Enter a product or program name (at least 2 characters).", "error");
      productName.focus();
      return;
    }
    if (promptVal.length < 10) {
      showBox(formFeedback, "Enter a brief prompt of at least 10 characters.", "error");
      promptText.focus();
      return;
    }

    const idemKey = (idemKeyInput.value || "").trim() || newIdempotencyKey();
    idemKeyInput.value = idemKey;
    submitJobBtn.disabled = true;
    submitJobBtn.textContent = "Reserving credit & queueing...";

    try {
      const res = await apiFetch("/generate", {
        method: "POST",
        headers: { "Idempotency-Key": idemKey },
        body: JSON.stringify({
          product_name: nameVal,
          target_audience: targetAudience.value,
          prompt: promptVal,
        }),
      });

      state.selectedJobId = res.job_id;
      if (res.replayed) {
        showBox(
          formFeedback,
          `Idempotent replay: returned existing job ${shortId(res.job_id)} without charging a second credit.`,
          "info"
        );
      } else {
        showBox(
          formFeedback,
          `Job ${shortId(res.job_id)} queued. 1 credit held in reserve until rendering succeeds.`,
          "success"
        );
        productName.value = "";
        promptText.value = "";
        idemKeyInput.value = newIdempotencyKey();
      }
      await refreshWorkspace();
    } catch (err) {
      showBox(formFeedback, err.message, "error");
    } finally {
      submitJobBtn.disabled = false;
      submitJobBtn.textContent = "Reserve 1 Credit & Queue Video";
    }
  });

  renderAuthVisibility();
  if (state.token) {
    idemKeyInput.value = newIdempotencyKey();
    showLoadingSkeletons();
    refreshWorkspace();
  }
})();
