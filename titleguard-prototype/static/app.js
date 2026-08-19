const elements = {
  form: document.querySelector("#verification-form"),
  title: document.querySelector("#title"),
  titleCount: document.querySelector("#title-count"),
  language: document.querySelector("#language"),
  periodicity: document.querySelector("#periodicity"),
  state: document.querySelector("#state"),
  verifyButton: document.querySelector("#verify-button"),
  serviceStatus: document.querySelector("#service-status"),
  registryCount: document.querySelector("#registry-count"),
  activeCount: document.querySelector("#active-count"),
  emptyResult: document.querySelector("#empty-result"),
  loadingResult: document.querySelector("#loading-result"),
  verificationResult: document.querySelector("#verification-result"),
  errorResult: document.querySelector("#error-result"),
  errorMessage: document.querySelector("#error-message"),
  decisionBadge: document.querySelector("#decision-badge"),
  reasonTitle: document.querySelector("#reason-title"),
  reasonDetail: document.querySelector("#reason-detail"),
  probabilityValue: document.querySelector("#probability-value"),
  probabilityBar: document.querySelector("#probability-bar"),
  similarityValue: document.querySelector("#similarity-value"),
  processingValue: document.querySelector("#processing-value"),
  confidenceValue: document.querySelector("#confidence-value"),
  ruleSection: document.querySelector("#rule-section"),
  ruleList: document.querySelector("#rule-list"),
  matches: document.querySelector("#matches"),
  matchCount: document.querySelector("#match-count"),
  suggestionList: document.querySelector("#suggestion-list"),
  methodNote: document.querySelector("#method-note"),
  editTitle: document.querySelector("#edit-title"),
  saveApplication: document.querySelector("#save-application"),
  applicationRows: document.querySelector("#application-rows"),
  refreshApplications: document.querySelector("#refresh-applications"),
  toast: document.querySelector("#toast"),
};

let latestPayload = null;
let latestResult = null;

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function formatNumber(value) {
  return new Intl.NumberFormat("en-IN").format(value);
}

function formatDate(value) {
  if (!value) return "—";
  return new Intl.DateTimeFormat("en-IN", {
    day: "2-digit",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  }).format(new Date(value));
}

function setView(view) {
  elements.emptyResult.hidden = view !== "empty";
  elements.loadingResult.hidden = view !== "loading";
  elements.verificationResult.hidden = view !== "result";
  elements.errorResult.hidden = view !== "error";
}

function populateSelect(select, values, firstLabel) {
  select.replaceChildren();
  values.forEach((value, index) => {
    const option = document.createElement("option");
    option.value = value;
    option.textContent = index === 0 && value === "" ? firstLabel : value;
    select.append(option);
  });
}

async function fetchJson(url, options = {}) {
  const response = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  let body = {};
  try {
    body = await response.json();
  } catch {
    body = {};
  }
  if (!response.ok) {
    throw new Error(body.detail || `Request failed with status ${response.status}.`);
  }
  return body;
}

async function loadConfig() {
  try {
    const config = await fetchJson("/api/config");
    elements.registryCount.textContent = formatNumber(config.registered_titles);
    elements.activeCount.textContent = formatNumber(config.active_applications);
    populateSelect(elements.language, config.languages, "Auto-detect");
    populateSelect(elements.periodicity, config.periodicities, "Select if known");
    populateSelect(elements.state, config.states, "Select if known");
    elements.serviceStatus.classList.add("ready");
    elements.serviceStatus.lastChild.textContent = " Registry ready";
  } catch (error) {
    elements.serviceStatus.lastChild.textContent = " Registry unavailable";
    showToast(error.message, true);
  }
}

function formPayload() {
  return {
    title: elements.title.value.trim(),
    language: elements.language.value,
    periodicity: elements.periodicity.value,
    state: elements.state.value,
  };
}

function decisionPresentation(decision) {
  if (decision === "REJECT") {
    return { label: "REJECTED", className: "reject" };
  }
  if (decision === "MANUAL_REVIEW") {
    return { label: "MANUAL REVIEW", className: "review" };
  }
  return { label: "LIKELY ACCEPTABLE", className: "acceptable" };
}

function renderResult(result) {
  latestResult = result;
  const presentation = decisionPresentation(result.decision);
  elements.decisionBadge.textContent = presentation.label;
  elements.decisionBadge.className = `decision-badge ${presentation.className}`;
  elements.reasonTitle.textContent = result.primary_reason.title;
  elements.reasonDetail.textContent = result.primary_reason.detail;
  elements.probabilityValue.textContent = `${result.approval_probability}%`;
  elements.probabilityBar.style.width = `${result.approval_probability}%`;
  elements.similarityValue.textContent = `${result.maximum_similarity}%`;
  elements.processingValue.textContent = `${result.processing_ms} ms`;
  elements.confidenceValue.textContent = result.confidence;
  elements.methodNote.textContent = result.method_note;

  elements.ruleList.replaceChildren();
  elements.ruleSection.hidden = result.rule_hits.length === 0;
  result.rule_hits.forEach((hit) => {
    const item = document.createElement("div");
    item.className = `rule-item ${hit.severity === "review" ? "review" : ""}`;
    item.innerHTML = `<strong>${escapeHtml(hit.label)}</strong><span>${escapeHtml(
      hit.detail,
    )}</span>`;
    elements.ruleList.append(item);
  });

  elements.matches.replaceChildren();
  elements.matchCount.textContent = result.matches.length
    ? `${result.matches.length} shown`
    : "None above retrieval threshold";
  if (!result.matches.length) {
    const empty = document.createElement("div");
    empty.className = "no-matches";
    empty.textContent = "No meaningful registered-title candidate was found.";
    elements.matches.append(empty);
  }
  result.matches.forEach((match) => {
    const item = document.createElement("article");
    item.className = "match";
    const metadata = [
      match.registration_number,
      match.language,
      match.state,
      match.source === "application" ? "Active application" : "",
    ]
      .filter(Boolean)
      .map((value) => `<span>${escapeHtml(value)}</span>`)
      .join("");
    const evidence = match.evidence
      .map((value) => `<span>${escapeHtml(value)}</span>`)
      .join("");
    item.innerHTML = `
      <div class="match-top">
        <div>
          <div class="match-title">${escapeHtml(match.title)}</div>
          <div class="match-meta">${metadata}</div>
        </div>
        <div class="match-score">${match.similarity}%</div>
      </div>
      <div class="match-evidence">${evidence}</div>
    `;
    elements.matches.append(item);
  });

  elements.suggestionList.replaceChildren();
  result.suggestions.forEach((suggestion) => {
    const item = document.createElement("li");
    item.textContent = suggestion;
    elements.suggestionList.append(item);
  });

  elements.saveApplication.textContent =
    result.decision === "REJECT"
      ? "Record demonstration result"
      : "Add to current applications";
  setView("result");
}

async function verify(event) {
  event?.preventDefault();
  const payload = formPayload();
  if (!payload.title) {
    elements.title.focus();
    return;
  }
  latestPayload = payload;
  elements.verifyButton.disabled = true;
  elements.verifyButton.firstElementChild.textContent = "Checking title…";
  setView("loading");
  try {
    const result = await fetchJson("/api/verify", {
      method: "POST",
      body: JSON.stringify(payload),
    });
    renderResult(result);
  } catch (error) {
    elements.errorMessage.textContent = error.message;
    setView("error");
  } finally {
    elements.verifyButton.disabled = false;
    elements.verifyButton.firstElementChild.textContent = "Check title";
  }
}

async function loadApplications() {
  try {
    const data = await fetchJson("/api/applications?limit=10");
    elements.activeCount.textContent = formatNumber(data.active_count);
    elements.applicationRows.replaceChildren();
    if (!data.items.length) {
      elements.applicationRows.innerHTML =
        '<tr><td colspan="6" class="table-empty">No prototype applications yet.</td></tr>';
      return;
    }
    data.items.forEach((application) => {
      const row = document.createElement("tr");
      const statusClass = application.status.toLowerCase().replaceAll("_", "-");
      row.innerHTML = `
        <td><strong>${escapeHtml(application.id)}</strong></td>
        <td>${escapeHtml(application.title)}</td>
        <td>${escapeHtml(
          [application.language, application.state].filter(Boolean).join(" / ") || "—",
        )}</td>
        <td>${escapeHtml(application.decision.replaceAll("_", " "))}<br>
          <small>${application.approval_probability}% estimated approval</small>
        </td>
        <td><span class="table-status ${statusClass}">${escapeHtml(
          application.status.replaceAll("_", " "),
        )}</span></td>
        <td>${escapeHtml(formatDate(application.created_at))}</td>
      `;
      elements.applicationRows.append(row);
    });
  } catch (error) {
    showToast(error.message, true);
  }
}

async function saveApplication() {
  if (!latestPayload || !latestResult) return;
  elements.saveApplication.disabled = true;
  try {
    const response = await fetchJson("/api/applications", {
      method: "POST",
      body: JSON.stringify({
        ...latestPayload,
        applicant_reference: "Interactive prototype user",
      }),
    });
    showToast(`${response.application.id}: ${response.application.message}`);
    await loadApplications();
    document.querySelector("#applications").scrollIntoView({ behavior: "smooth" });
  } catch (error) {
    showToast(error.message, true);
  } finally {
    elements.saveApplication.disabled = false;
  }
}

let toastTimer;
function showToast(message, error = false) {
  clearTimeout(toastTimer);
  elements.toast.textContent = message;
  elements.toast.style.borderLeftColor = error ? "var(--red)" : "var(--green)";
  elements.toast.hidden = false;
  toastTimer = setTimeout(() => {
    elements.toast.hidden = true;
  }, 4500);
}

elements.title.addEventListener("input", () => {
  elements.titleCount.textContent = elements.title.value.length;
});

elements.form.addEventListener("submit", verify);
elements.editTitle.addEventListener("click", () => {
  elements.title.focus();
  elements.title.select();
});
elements.saveApplication.addEventListener("click", saveApplication);
elements.refreshApplications.addEventListener("click", loadApplications);

document.querySelectorAll(".example").forEach((button) => {
  button.addEventListener("click", () => {
    elements.title.value = button.dataset.title;
    elements.titleCount.textContent = elements.title.value.length;
    elements.title.focus();
    verify();
  });
});

Promise.all([loadConfig(), loadApplications()]);

