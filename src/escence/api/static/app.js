const signInLink = document.getElementById("sign-in-link");
const authUser = document.getElementById("auth-user");
const authIdentity = document.getElementById("auth-identity");
const signOutButton = document.getElementById("sign-out-button");
const signedOut = document.getElementById("signed-out");
const appContent = document.getElementById("app-content");
const scanForm = document.getElementById("scan-form");
const videoInput = document.getElementById("video-input");
const fileName = document.getElementById("file-name");
const locationSelect = document.getElementById("location-select");
const providerSelect = document.getElementById("provider-select");
const tierSelect = document.getElementById("tier-select");
const noteInput = document.getElementById("note-input");
const scanButton = document.getElementById("scan-button");
const scanStatus = document.getElementById("scan-status");
const scanResult = document.getElementById("scan-result");
const scanList = document.getElementById("scan-list");
const scansCount = document.getElementById("scans-count");
const unseenList = document.getElementById("unseen-list");
const expiringList = document.getElementById("expiring-list");
const inventoryList = document.getElementById("inventory-list");
const inventoryCount = document.getElementById("inventory-count");
const refreshButton = document.getElementById("refresh-button");

let actionBusy = false;

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function formatValue(value, fallback = "unknown") {
  if (value === null || value === undefined || value === "") {
    return fallback;
  }
  return String(value).replaceAll("_", " ");
}

function basename(path) {
  const parts = String(path ?? "").split(/[\\/]/).filter(Boolean);
  return parts.length ? parts[parts.length - 1] : "video";
}

function warningsBlock(warnings) {
  if (!warnings || !warnings.length) {
    return "";
  }
  const items = warnings.map((warning) => `<li>${escapeHtml(warning)}</li>`).join("");
  return `<details class="warnings"><summary>Warnings (${warnings.length})</summary><ul>${items}</ul></details>`;
}

async function api(path, options = {}) {
  const response = await fetch(path, options);
  let payload = null;
  try {
    payload = await response.json();
  } catch {
    payload = null;
  }
  if (!response.ok) {
    const detail = payload && payload.detail ? payload.detail : null;
    let message;
    if (typeof detail === "string") {
      message = detail;
    } else if (detail && typeof detail === "object") {
      message = detail.message || detail.code;
    } else {
      message = response.statusText;
    }
    const error = new Error(message || `Request failed (${response.status})`);
    error.status = response.status;
    throw error;
  }
  return payload;
}

async function refreshAuth() {
  try {
    const me = await api("/auth/me");
    authIdentity.textContent = `${me.role || "member"} · ${me.household_id.slice(0, 8)}`;
    authUser.hidden = false;
    signInLink.hidden = true;
    signedOut.hidden = true;
    appContent.hidden = false;
    return true;
  } catch (error) {
    if (error.status !== 401) {
      scanStatus.textContent = `Could not check sign-in: ${error.message}`;
      scanStatus.className = "status error visible";
    }
    authUser.hidden = true;
    signInLink.hidden = false;
    signedOut.hidden = false;
    appContent.hidden = true;
    return false;
  }
}

function actionButtons(item) {
  if (item.status === "CONSUMED" || item.status === "WASTED") {
    return "";
  }
  const buttons = [];
  if (item.status === "UNSEEN") {
    buttons.push(
      `<button type="button" class="small ok" data-action="confirm" data-id="${escapeHtml(item.id)}">Still here</button>`
    );
  }
  buttons.push(
    `<button type="button" class="small warn" data-action="consumed" data-id="${escapeHtml(item.id)}">Consumed</button>`
  );
  buttons.push(
    `<button type="button" class="small danger" data-action="wasted" data-id="${escapeHtml(item.id)}">Wasted</button>`
  );
  return `<div class="actions">${buttons.join("")}</div>`;
}

function renderItem(item) {
  const resolved = item.status === "CONSUMED" || item.status === "WASTED";
  const meta = [
    `expires ${escapeHtml(formatValue(item.expires_at))}`,
    `location ${escapeHtml(formatValue(item.storage_location))}`,
    `storage ${escapeHtml(formatValue(item.storage_tip))}`,
    `missed ${escapeHtml(item.missed_scans ?? 0)}`,
  ];
  if (item.position_note) {
    meta.push(`position ${escapeHtml(item.position_note)}`);
  }
  if (item.quantity_note) {
    meta.push(`qty ${escapeHtml(item.quantity_note)}`);
  }
  return `
    <article class="item ${resolved ? "resolved" : ""}">
      <div class="item-main">
        <div class="item-title">
          <span>${escapeHtml(item.name)}</span>
          <span class="badge badge-${escapeHtml(item.status)}">${escapeHtml(item.status)}</span>
        </div>
        <div class="meta">${escapeHtml(item.label)} · ${meta.join(" · ")}</div>
      </div>
      ${actionButtons(item)}
    </article>
  `;
}

function renderList(container, items, emptyText) {
  if (!items.length) {
    container.innerHTML = `<p class="muted">${escapeHtml(emptyText)}</p>`;
    return;
  }
  container.innerHTML = items.map(renderItem).join("");
}

function renderInventory(items) {
  inventoryCount.textContent = `${items.length} item${items.length === 1 ? "" : "s"}`;
  renderList(inventoryList, items, "No inventory yet. Run a scan to get started.");
}

function renderScans(scans) {
  scansCount.textContent = `${scans.length} scan${scans.length === 1 ? "" : "s"}`;
  if (!scans.length) {
    scanList.innerHTML = `<p class="muted">No scans yet. Upload a video to begin.</p>`;
    return;
  }
  scanList.innerHTML = scans
    .map((scan) => {
      const created = scan.created_at ? new Date(scan.created_at).toLocaleString() : "unknown";
      const meta = [`tier ${escapeHtml(scan.tier)}`, `started ${escapeHtml(created)}`];
      if (scan.location) {
        meta.unshift(`location ${escapeHtml(scan.location)}`);
      }
      const videoUrl = `/scans/${encodeURIComponent(scan.scan_id)}/video`;
      const errorHtml =
        scan.status === "FAILED"
          ? `<div class="meta scan-error">Scan failed. Please try again.</div>`
          : "";
      return `
        <article class="item ${scan.status === "FAILED" ? "resolved" : ""}">
          <div class="item-main">
            <div class="item-title">
              <span>${escapeHtml(scan.video_name || basename(scan.video_path))}</span>
              <span class="badge badge-${escapeHtml(scan.status)}">${escapeHtml(scan.status)}</span>
            </div>
            <div class="meta">${meta.join(" · ")}</div>
            ${errorHtml}
            ${warningsBlock(scan.warnings)}
            <details class="video-preview">
              <summary>View uploaded video</summary>
              <video controls preload="metadata" src="${videoUrl}"></video>
            </details>
          </div>
        </article>
      `;
    })
    .join("");
}

function renderScanResult(data) {
  const observations = data.observations || [];
  const warnings = data.warnings || [];
  const warningHtml = warningsBlock(warnings);
  if (!observations.length) {
    scanResult.innerHTML = `<h3>Latest scan</h3><p class="muted">No items detected in this scan.</p>${warningHtml}`;
    return;
  }
  const rows = observations
    .map((obs) => {
      const meta = [];
      if (obs.location) meta.push(`position ${escapeHtml(obs.location)}`);
      if (obs.quantity_note) meta.push(`qty ${escapeHtml(obs.quantity_note)}`);
      if (obs.observed_expires_at) meta.push(`label date ${escapeHtml(obs.observed_expires_at)}`);
      if (obs.confidence !== null && obs.confidence !== undefined) {
        meta.push(`confidence ${escapeHtml(Number(obs.confidence).toFixed(2))}`);
      }
      return `
        <article class="item">
          <div class="item-main">
            <div class="item-title">${escapeHtml(obs.name)}</div>
            <div class="meta">${escapeHtml(meta.join(" · ") || "detected")}</div>
          </div>
        </article>
      `;
    })
    .join("");
  scanResult.innerHTML = `<h3>Latest scan</h3><div class="item-list">${rows}</div>${warningHtml}`;
}

async function refresh() {
  try {
    const [inventory, digest, scans] = await Promise.all([
      api("/inventory"),
      api("/digest"),
      api("/scans?limit=10"),
    ]);
    renderInventory(inventory);
    renderScans(scans);
    renderList(unseenList, digest.unseen, "Nothing unseen. Nice.");
    renderList(expiringList, digest.expiring_soon, "Nothing expiring soon.");
  } catch (error) {
    scanStatus.textContent = `Could not load data: ${error.message}`;
    scanStatus.className = "status error visible";
  }
}

async function handleAction(event) {
  const button = event.target.closest("button[data-action]");
  if (!button || actionBusy) {
    return;
  }
  const itemId = button.dataset.id;
  const action = button.dataset.action;
  actionBusy = true;
  document.querySelectorAll("button[data-action]").forEach((el) => {
    el.disabled = true;
  });

  try {
    if (action === "confirm") {
      await api(`/inventory/${encodeURIComponent(itemId)}/confirm`, { method: "POST" });
    } else {
      const status = action === "consumed" ? "CONSUMED" : "WASTED";
      await api(`/inventory/${encodeURIComponent(itemId)}/resolve`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status }),
      });
    }
    if (scanStatus.classList.contains("error")) {
      scanStatus.className = "status";
      scanStatus.textContent = "";
    }
    await refresh();
  } catch (error) {
    scanStatus.textContent = `Action failed: ${error.message}`;
    scanStatus.className = "status error visible";
  } finally {
    actionBusy = false;
    document.querySelectorAll("button[data-action]").forEach((el) => {
      el.disabled = false;
    });
  }
}

document.addEventListener("click", handleAction);

videoInput.addEventListener("change", () => {
  fileName.textContent = videoInput.files[0]?.name || "No file selected";
});

scanForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const file = videoInput.files[0];
  if (!file) {
    return;
  }

  if (!locationSelect.value) {
    scanStatus.textContent = "Choose a storage location first.";
    scanStatus.className = "status error visible";
    return;
  }
  const formData = new FormData();
  formData.append("video", file);
  formData.append("location", locationSelect.value);
  formData.append("tier", tierSelect.value);
  if (providerSelect.value) {
    formData.append("provider", providerSelect.value);
  }
  if (noteInput.value.trim()) {
    formData.append("note", noteInput.value.trim());
  }

  const started = Date.now();
  scanButton.disabled = true;
  scanButton.textContent = "Scanning…";
  scanStatus.className = "status visible";
  scanStatus.textContent = "Uploading and scanning...";
  scanResult.innerHTML = "";
  const timer = window.setInterval(() => {
    const seconds = Math.round((Date.now() - started) / 1000);
    scanStatus.textContent = `Scanning... ${seconds}s elapsed. Glimpse can take 1–2 minutes.`;
  }, 1000);

  try {
    const data = await api("/scans", { method: "POST", body: formData });
    const latency = (data.latency_ms / 1000).toFixed(1);
    scanStatus.textContent = `Scan complete in ${latency}s — ${data.observations.length} observation(s).`;
    scanStatus.className = "status success visible";
    renderScanResult(data);
    scanForm.reset();
    fileName.textContent = "No file selected";
    await refresh();
  } catch (error) {
    scanStatus.textContent = `Scan failed: ${error.message}`;
    scanStatus.className = "status error visible";
    await refresh();
  } finally {
    window.clearInterval(timer);
    scanButton.disabled = false;
    scanButton.textContent = "Run scan";
  }
});

refreshButton.addEventListener("click", refresh);

signOutButton.addEventListener("click", async () => {
  try {
    await api("/auth/logout", { method: "POST" });
  } finally {
    window.location = "/";
  }
});

(async () => {
  if (await refreshAuth()) {
    await refresh();
  }
})();
