const authUser = document.getElementById("auth-user");
const authIdentity = document.getElementById("auth-identity");
const householdNameInput = document.getElementById("household-name-input");
const saveHouseholdNameButton = document.getElementById("save-household-name-button");
const householdNameStatus = document.getElementById("household-name-status");
const clearHouseholdButton = document.getElementById("clear-household-button");
const deleteAccountButton = document.getElementById("delete-account-button");
const deleteHouseholdButton = document.getElementById("delete-household-button");
const signOutButton = document.getElementById("sign-out-button");
const inviteSection = document.getElementById("invite-section");
const inviteForm = document.getElementById("invite-form");
const inviteEmailInput = document.getElementById("invite-email-input");
const inviteButton = document.getElementById("invite-button");
const inviteStatus = document.getElementById("invite-status");
const inviteResult = document.getElementById("invite-result");
const inviteResultEmail = document.getElementById("invite-result-email");
const inviteLinkInput = document.getElementById("invite-link-input");
const copyInviteButton = document.getElementById("copy-invite-button");
const signedOut = document.getElementById("signed-out");
const appContent = document.getElementById("app-content");
const scanForm = document.getElementById("scan-form");
const videoInput = document.getElementById("video-input");
const fileName = document.getElementById("file-name");
const locationSelect = document.getElementById("location-select");
const newLocationInput = document.getElementById("new-location-input");
const newLocationKindSelect = document.getElementById("new-location-kind");
const addLocationButton = document.getElementById("add-location-button");
const locationStatus = document.getElementById("location-status");
const timezoneInput = document.getElementById("timezone-input");
const saveTimezoneButton = document.getElementById("save-timezone-button");
const providerSelect = document.getElementById("provider-select");
const tierSelect = document.getElementById("tier-select");
const noteInput = document.getElementById("note-input");
const scanButton = document.getElementById("scan-button");
const scanStatus = document.getElementById("scan-status");
const scanResult = document.getElementById("scan-result");
const scanList = document.getElementById("scan-list");
const scansCount = document.getElementById("scans-count");
const todayQuestionsBlock = document.getElementById("today-questions-block");
const todayQuestions = document.getElementById("today-questions");
const todayEmpty = document.getElementById("today-empty");
const todayUseBlock = document.getElementById("today-use-block");
const todayUseList = document.getElementById("today-use-list");
const startScanButton = document.getElementById("start-scan-button");
const shoppingList = document.getElementById("shopping-list");
const shoppingForm = document.getElementById("shopping-form");
const shoppingInput = document.getElementById("shopping-input");
const shoppingAddButton = document.getElementById("shopping-add-button");
const shoppingStatus = document.getElementById("shopping-status");
const shareShoppingButton = document.getElementById("share-shopping-button");
const mealPreferencesButton = document.getElementById("meal-preferences-button");
const mealPreferencesSummary = document.getElementById("meal-preferences-summary");
const mealTypeFilters = document.getElementById("meal-type-filters");
const mealIdeasList = document.getElementById("meal-ideas-list");
const mealStatus = document.getElementById("meal-status");
const mealPreferencesDialog = document.getElementById("meal-preferences-dialog");
const mealPreferencesForm = document.getElementById("meal-preferences-form");
const mealDietSelect = document.getElementById("meal-diet-select");
const mealPrepSelect = document.getElementById("meal-prep-select");
const mealAvoidInput = document.getElementById("meal-avoid-input");
const mealPreferencesError = document.getElementById("meal-preferences-error");
const inventoryList = document.getElementById("inventory-list");
const inventoryCount = document.getElementById("inventory-count");

let actionBusy = false;
let locations = [];
let scanMode = "sync";
let currentHouseholdId = "";
let currentRole = "member";
let currentTimezone = "UTC";
let timezoneAutoAttempted = false;
let shoppingItems = [];
let mealPreferences = {
  diet: "any",
  cuisines: [],
  meal_types: ["breakfast", "lunch", "dinner"],
  avoid_ingredients: [],
  max_prep_minutes: 45,
};
let mealIdeas = [];
let mealFilter = "";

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

function formatLocation(value) {
  const text = String(value ?? "").replaceAll("_", " ").trim();
  if (!text) {
    return "Unassigned";
  }
  return text.replace(/\b\w/g, (letter) => letter.toUpperCase());
}

function isResolved(item) {
  return item.status === "CONSUMED" || item.status === "WASTED";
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
    scanMode = me.scan_mode || "sync";
    currentHouseholdId = me.household_id || "";
    currentRole = me.role || "member";
    currentTimezone = me.timezone || "UTC";
    authIdentity.textContent = currentRole;
    householdNameInput.value = me.household_name || "Household";
    householdNameInput.disabled = currentRole !== "owner";
    saveHouseholdNameButton.hidden = currentRole !== "owner";
    timezoneInput.value = currentTimezone;
    timezoneInput.disabled = currentRole !== "owner";
    saveTimezoneButton.hidden = currentRole !== "owner";
    inviteSection.hidden = currentRole !== "owner";
    clearHouseholdButton.hidden = currentRole !== "owner";
    deleteHouseholdButton.hidden = currentRole !== "owner";
    authUser.hidden = false;
    signedOut.hidden = true;
    appContent.hidden = false;
    detectBrowserTimezone();
    return true;
  } catch (error) {
    if (error.status !== 401) {
      scanStatus.textContent = `Could not check sign-in: ${error.message}`;
      scanStatus.className = "status error visible";
    }
    authUser.hidden = true;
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
    `<button type="button" class="small warn" data-action="consumed" data-id="${escapeHtml(item.id)}" title="Used or eaten">Consumed</button>`
  );
  buttons.push(
    `<button type="button" class="small danger" data-action="wasted" data-id="${escapeHtml(item.id)}" title="Tossed, spoiled, or discarded">Wasted</button>`
  );
  return `<div class="actions">${buttons.join("")}</div>`;
}

function formatItemName(value) {
  const text = String(value ?? "").trim();
  if (!text) {
    return "";
  }
  return text.charAt(0).toUpperCase() + text.slice(1);
}

function formatQuantity(item) {
  const raw = String(item.quantity_note ?? "").trim();
  if (!raw) {
    return "";
  }
  if (/^\d+$/.test(raw)) {
    const count = Number(raw);
    return count > 1 ? `${count} left` : "";
  }
  return raw;
}

function expiryDate(item) {
  if (!item.expires_at) {
    return null;
  }
  const parts = String(item.expires_at).split("-").map(Number);
  if (parts.length !== 3 || parts.some((part) => Number.isNaN(part))) {
    return null;
  }
  return new Date(parts[0], parts[1] - 1, parts[2]);
}

function daysUntilExpiry(item) {
  const expiry = expiryDate(item);
  if (!expiry) {
    return null;
  }
  const now = new Date();
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  return Math.round((expiry - today) / 86400000);
}

function formatRelativeTime(value) {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return "recently";
  }
  const minutes = Math.max(0, Math.floor((Date.now() - date.getTime()) / 60000));
  if (minutes < 1) {
    return "just now";
  }
  if (minutes < 60) {
    return `${minutes} minute${minutes === 1 ? "" : "s"} ago`;
  }
  const hours = Math.floor(minutes / 60);
  if (hours < 24) {
    return `${hours} hour${hours === 1 ? "" : "s"} ago`;
  }
  const days = Math.floor(hours / 24);
  if (days < 7) {
    return `${days} day${days === 1 ? "" : "s"} ago`;
  }
  return date.toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

function formatItemExpiry(item) {
  const expiry = expiryDate(item);
  if (!expiry) {
    return "";
  }
  const days = daysUntilExpiry(item);
  const formatted = expiry.toLocaleDateString(undefined, {
    month: "short",
    day: "numeric",
  });
  if (item.expiry_source === "label") {
    return `label says ${formatted}`;
  }
  if (days < 0) {
    return `past date (${formatted})`;
  }
  if (days === 0) {
    return "use today";
  }
  if (days === 1) {
    return "use soon";
  }
  if (days < 7) {
    return `about ${days} days left`;
  }
  const weeks = Math.round(days / 7);
  return `about ${weeks} week${weeks === 1 ? "" : "s"} left`;
}

function renderItem(item, { showLocation = true, unidentified = false } = {}) {
  const resolved = isResolved(item);
  const meta = [];
  const quantity = formatQuantity(item);
  if (quantity) {
    meta.push(escapeHtml(quantity));
  }
  if (item.brand && !unidentified) {
    meta.push(escapeHtml(item.brand));
  }
  if (showLocation && item.storage_location) {
    meta.push(escapeHtml(formatLocation(item.storage_location)));
  }
  const displayName = unidentified ? "Unidentified item" : formatItemName(item.name);
  const expiry = formatItemExpiry(item);
  const statusBadge =
    item.status !== "PRESENT"
      ? `<span class="badge badge-${escapeHtml(item.status)}">${escapeHtml(item.status)}</span>`
      : "";
  return `
    <article class="item ${resolved ? "resolved" : ""}">
      <div class="item-main">
        <div class="item-title">
          <span>${escapeHtml(displayName)}</span>
          ${expiry ? `<span class="item-expiry">· ${escapeHtml(expiry)}</span>` : ""}
          ${statusBadge}
        </div>
        ${meta.length ? `<div class="meta">${meta.join(" · ")}</div>` : ""}
      </div>
      ${unidentified ? "" : actionButtons(item)}
    </article>
  `;
}

function renderList(container, items, emptyText, options = {}) {
  if (!items.length) {
    container.innerHTML = `<p class="muted">${escapeHtml(emptyText)}</p>`;
    return;
  }
  container.innerHTML = items.map((item) => renderItem(item, options)).join("");
}

function renderKitchenItem(item) {
  const expiry = formatItemExpiry(item);
  const meta = [];
  const quantity = formatQuantity(item);
  if (quantity) {
    meta.push(escapeHtml(quantity));
  }
  if (item.brand) {
    meta.push(escapeHtml(item.brand));
  }
  const statusBadge =
    item.status !== "PRESENT"
      ? `<span class="badge badge-${escapeHtml(item.status)}">${escapeHtml(item.status)}</span>`
      : "";
  return `
    <details class="kitchen-item">
      <summary class="kitchen-summary">
        <span class="kitchen-summary-main">
          <span class="item-name">${escapeHtml(formatItemName(item.name))}</span>
          ${expiry ? `<span class="item-expiry">· ${escapeHtml(expiry)}</span>` : ""}
        </span>
        ${statusBadge}
      </summary>
      <div class="kitchen-body">
        ${meta.length ? `<div class="meta">${meta.join(" · ")}</div>` : ""}
        ${actionButtons(item)}
      </div>
    </details>
  `;
}

function renderInventory(items, configuredLocations, scans = []) {
  const allActive = items.filter((item) => !isResolved(item));
  const active = allActive.filter((item) => item.identified !== false);
  const unidentified = allActive.filter((item) => item.identified === false);
  const resolved = items.filter(isResolved);
  inventoryCount.textContent = `${allActive.length} active item${allActive.length === 1 ? "" : "s"}`;

  if (!items.length) {
    inventoryList.innerHTML = `<p class="muted">No inventory yet. Run a scan to get started.</p>`;
    return;
  }

  const latestScanByLocation = new Map();
  for (const scan of scans || []) {
    if (
      scan.status === "COMPLETED" &&
      scan.location &&
      !latestScanByLocation.has(scan.location)
    ) {
      latestScanByLocation.set(scan.location, scan);
    }
  }

  const groups = new Map(configuredLocations.map((name) => [name, []]));
  const unassigned = [];
  for (const item of active) {
    const key = item.storage_location || "";
    if (groups.has(key)) {
      groups.get(key).push(item);
    } else {
      unassigned.push(item);
    }
  }

  for (const [name, groupItems] of groups) {
    groups.set(name, sortForKitchen(groupItems));
  }
  const unassignedSorted = sortForKitchen(unassigned);
  const entries = [...groups.entries()];
  const visibleEntries = active.length
    ? entries.filter(([, groupItems]) => groupItems.length > 0)
    : entries;
  const sections = visibleEntries.map(([location, groupItems]) => {
    const displayLocation = formatLocation(location);
    const latestScan = latestScanByLocation.get(location);
    const freshness = latestScan
      ? `${displayLocation} scanned ${formatRelativeTime(latestScan.created_at)}`
      : `${displayLocation} not scanned yet`;
    const body = groupItems.length
      ? groupItems.map(renderKitchenItem).join("")
      : `<p class="muted location-empty">Nothing here yet.</p>`;
    return `
      <section class="location-section">
        <div class="location-head">
          <div>
            <h3>${escapeHtml(displayLocation)}</h3>
            <span class="location-freshness">${escapeHtml(freshness)}</span>
          </div>
          <span class="location-count">${groupItems.length}</span>
        </div>
        <div class="item-list">${body}</div>
      </section>
    `;
  });

  if (unassigned.length) {
    sections.push(`
      <section class="location-section">
        <div class="location-head">
          <h3>Unassigned</h3>
          <span class="location-count">${unassigned.length}</span>
        </div>
        <div class="item-list">
          ${unassignedSorted.map((item) => renderItem(item, { showLocation: false })).join("")}
        </div>
      </section>
    `);
  }

  if (unidentified.length) {
    sections.push(`
      <details class="resolved-panel unidentified-panel">
        <summary>${unidentified.length} thing${unidentified.length === 1 ? "" : "s"} we couldn’t identify</summary>
        <div class="item-list">
          ${unidentified
            .map((item) => renderItem(item, { showLocation: true, unidentified: true }))
            .join("")}
        </div>
      </details>
    `);
  }

  if (resolved.length) {
    sections.push(`
      <details class="resolved-panel">
        <summary>Resolved items (${resolved.length})</summary>
        <div class="item-list">
          ${resolved.map((item) => renderItem(item)).join("")}
        </div>
      </details>
    `);
  }

  inventoryList.innerHTML = sections.join("");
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
      const location = scan.location ? formatLocation(scan.location) : "Unknown location";
      const videoUrl = `/scans/${encodeURIComponent(scan.scan_id)}/video`;
      const errorHtml =
        scan.status === "FAILED"
          ? `<div class="meta scan-error">Scan failed. Please try again.</div>`
          : "";
      const videoHtml =
        scan.video_available === false
          ? `<div class="meta">Video removed after the retention period.</div>`
          : `
            <details class="video-preview">
              <summary>View uploaded video</summary>
              <video controls preload="metadata" src="${videoUrl}"></video>
            </details>
          `;
      const active = ["AWAITING_UPLOAD", "QUEUED", "PROCESSING"].includes(scan.status);
      const deleteHtml = active
        ? ""
        : `<div class="scan-actions">
            <button type="button" class="small danger" data-delete-scan="${escapeHtml(scan.scan_id)}">Delete scan</button>
          </div>`;
      return `
        <details class="scan-row ${scan.status === "FAILED" ? "failed" : ""}">
          <summary class="scan-summary">
            <span class="scan-summary-main">
              <span class="scan-name">${escapeHtml(scan.video_name || basename(scan.video_path))}</span>
              <span class="meta">${escapeHtml(location)} · ${escapeHtml(created)}</span>
            </span>
            <span class="badge badge-${escapeHtml(scan.status)}">${escapeHtml(scan.status)}</span>
          </summary>
          <div class="scan-body">
            <div class="meta">tier ${escapeHtml(scan.tier)}</div>
            ${errorHtml}
            ${warningsBlock(scan.warnings)}
            ${videoHtml}
            ${deleteHtml}
          </div>
        </details>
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

function sortForKitchen(items) {
  return [...items].sort((a, b) => {
    const aKey = a.expires_at || "9999-12-31";
    const bKey = b.expires_at || "9999-12-31";
    return aKey.localeCompare(bKey) || a.name.localeCompare(b.name);
  });
}

function todayActions(item) {
  return `
    <div class="actions today-actions">
      <button type="button" class="small ok" data-action="consumed" data-id="${escapeHtml(item.id)}" title="Used or eaten">Used it</button>
      <details class="item-menu">
        <summary aria-label="More actions" title="More actions">…</summary>
        <div class="item-menu-panel">
          <button type="button" class="small danger" data-action="wasted" data-id="${escapeHtml(item.id)}">Tossed</button>
        </div>
      </details>
    </div>
  `;
}

function todayRow(item, extraMeta = "") {
  const expiry = formatItemExpiry(item);
  const meta = [];
  const quantity = formatQuantity(item);
  if (quantity) {
    meta.push(escapeHtml(quantity));
  }
  if (item.storage_location) {
    meta.push(escapeHtml(formatLocation(item.storage_location)));
  }
  if (extraMeta) {
    meta.push(escapeHtml(extraMeta));
  }
  return `
    <article class="item today-item">
      <div class="item-main">
        <div class="item-title">
          <span>${escapeHtml(formatItemName(item.name))}</span>
          ${expiry ? `<span class="item-expiry">· ${escapeHtml(expiry)}</span>` : ""}
        </div>
        ${meta.length ? `<div class="meta">${meta.join(" · ")}</div>` : ""}
      </div>
      ${todayActions(item)}
    </article>
  `;
}

function renderToday(inventory, digest) {
  const questionRows = [];
  for (const item of digest.auto_resolved || []) {
    questionRows.push(`
      <article class="item resolved">
        <div class="item-main">
          <div class="item-title"><span>${escapeHtml(formatItemName(item.name))}</span></div>
          <div class="meta">We think you finished this. Undo if it’s still there.</div>
        </div>
        <div class="actions">
          <button type="button" class="small ok" data-action="confirm" data-id="${escapeHtml(item.id)}">Undo</button>
        </div>
      </article>
    `);
  }
  for (const item of digest.questions || []) {
    questionRows.push(`
      <article class="item">
        <div class="item-main">
          <div class="item-title">
            <span>${escapeHtml(formatItemName(item.name))}</span>
            ${formatItemExpiry(item) ? `<span class="item-expiry">· ${escapeHtml(formatItemExpiry(item))}</span>` : ""}
          </div>
          <div class="meta">Past its date — did you use it or toss it?</div>
        </div>
        ${todayActions(item)}
      </article>
    `);
  }
  todayQuestionsBlock.hidden = questionRows.length === 0;
  todayQuestions.innerHTML = questionRows.join("");

  const active = inventory.filter(
    (item) => !isResolved(item) && item.identified !== false && !item.pending_question
  );
  const dated = active
    .map((item) => ({ item, days: daysUntilExpiry(item) }))
    .filter((entry) => entry.days !== null);
  const urgent = dated
    .filter((entry) => entry.days <= 3)
    .sort((a, b) => a.days - b.days || a.item.name.localeCompare(b.item.name))
    .slice(0, 5);
  const isEmpty = inventory.length === 0;
  todayEmpty.hidden = !isEmpty;
  todayUseBlock.hidden = isEmpty && questionRows.length === 0;

  if (urgent.length) {
    todayUseList.innerHTML = urgent.map((entry) => todayRow(entry.item)).join("");
  } else if (dated.length) {
    const next = [...dated].sort(
      (a, b) => a.days - b.days || a.item.name.localeCompare(b.item.name)
    )[0];
    const dayLabel = `${next.days} day${next.days === 1 ? "" : "s"}`;
    todayUseList.innerHTML = `<p class="muted today-next">Nothing urgent. ${escapeHtml(
      formatItemName(next.item.name)
    )} is next, in ${dayLabel}.</p>`;
  } else if (!isEmpty) {
    todayUseList.innerHTML = `<p class="muted today-next">Nothing urgent right now.</p>`;
  } else {
    todayUseList.innerHTML = "";
  }
}

function relativeDayLabel(value) {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return "recently";
  }
  const now = new Date();
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const day = new Date(date.getFullYear(), date.getMonth(), date.getDate());
  const days = Math.round((today - day) / 86400000);
  if (days <= 0) {
    return "today";
  }
  if (days === 1) {
    return "yesterday";
  }
  return `${days} days ago`;
}

function shoppingReason(entry) {
  const when = relativeDayLabel(entry.created_at);
  if (entry.last_outcome === "used") {
    return `finished ${when}`;
  }
  if (entry.last_outcome === "wasted") {
    return `tossed ${when} — buy less?`;
  }
  if (entry.last_outcome === "low") {
    return "running low";
  }
  return "";
}

function renderShopping(items) {
  shoppingItems = items || [];
  if (!shoppingItems.length) {
    shoppingList.innerHTML = `<p class="muted">Nothing on the list yet. Add something below or finish an item.</p>`;
    return;
  }
  shoppingList.innerHTML = shoppingItems
    .map((entry) => {
      const reason = shoppingReason(entry);
      const displayName = formatItemName(entry.name);
      return `
        <article class="item shopping-item">
          <div class="shopping-main">
            <input type="checkbox" class="shopping-check" data-shopping-action="purchased" data-id="${escapeHtml(entry.id)}" aria-label="Mark ${escapeHtml(displayName)} as purchased">
            <div class="item-main">
              <div class="item-title"><span>${escapeHtml(displayName)}</span></div>
              ${reason ? `<div class="meta">${escapeHtml(reason)}</div>` : ""}
            </div>
          </div>
          <details class="item-menu">
            <summary aria-label="More actions" title="More actions">…</summary>
            <div class="item-menu-panel">
              <button type="button" class="small ghost" data-shopping-action="dismissed" data-id="${escapeHtml(entry.id)}">Dismiss</button>
            </div>
          </details>
        </article>
      `;
    })
    .join("");
}

const DIET_LABELS = {
  any: "Any diet",
  vegetarian: "Vegetarian",
  vegan: "Vegan",
  mediterranean: "Mediterranean",
  high_protein: "High protein",
  light: "Light",
};

const CUISINE_LABELS = {
  indian: "Indian",
  mediterranean: "Mediterranean",
  american: "American",
};

const MEAL_LABELS = {
  breakfast: "Breakfast",
  lunch: "Lunch",
  dinner: "Dinner",
};

function formatMealPreferences(prefs) {
  const parts = [DIET_LABELS[prefs.diet] || "Any diet"];
  if (prefs.cuisines && prefs.cuisines.length) {
    parts.push(prefs.cuisines.map((item) => CUISINE_LABELS[item] || formatItemName(item)).join(", "));
  } else {
    parts.push("Any cuisine");
  }
  if (prefs.meal_types && prefs.meal_types.length) {
    parts.push(prefs.meal_types.map((item) => MEAL_LABELS[item] || item).join(", "));
  }
  parts.push(`up to ${prefs.max_prep_minutes} min`);
  if (prefs.avoid_ingredients && prefs.avoid_ingredients.length) {
    parts.push(`avoiding ${prefs.avoid_ingredients.join(", ")}`);
  }
  return parts.join(" · ");
}

function formatMealExpiry(days) {
  if (days === null || days === undefined) {
    return "";
  }
  if (days <= 0) {
    return "use today";
  }
  if (days === 1) {
    return "use soon";
  }
  return `in ${days} days`;
}

function setMealStatus(message, kind = "") {
  mealStatus.textContent = message;
  mealStatus.className = `status${message ? ` visible ${kind}`.trimEnd() : ""}`;
}

function renderMealIdeas(prefs, ideas) {
  mealPreferences = prefs;
  mealIdeas = ideas || [];
  mealPreferencesSummary.textContent = formatMealPreferences(mealPreferences);
  mealTypeFilters.querySelectorAll("[data-meal-filter]").forEach((button) => {
    button.classList.toggle("active", button.dataset.mealFilter === mealFilter);
  });

  if (!mealIdeas.length) {
    mealIdeasList.innerHTML = `<p class="muted">No ideas match your kitchen and preferences yet. Add a few items or loosen your preferences.</p>`;
    return;
  }

  mealIdeasList.innerHTML = mealIdeas
    .map((idea) => {
      const uses = idea.uses || [];
      const missing = idea.missing_ingredients || [];
      const usesText = uses.length
        ? uses
            .map((use) => {
              const expiry = formatMealExpiry(use.days_until_expiry);
              return `${escapeHtml(formatItemName(use.ingredient))}${expiry ? ` (${escapeHtml(expiry)})` : ""}`;
            })
            .join(", ")
        : "Nothing from your kitchen yet";
      const missingText = missing.length
        ? missing.map((item) => escapeHtml(formatItemName(item))).join(", ")
        : "Nothing missing";
      const meta = [
        `${idea.prep_minutes} min`,
        ...(idea.cuisines || []).map((item) => CUISINE_LABELS[item] || formatItemName(item)),
        ...(idea.diet_tags || [])
          .filter((tag) => tag !== "vegetarian" || idea.diet_tags.length === 1)
          .slice(0, 2)
          .map((tag) => DIET_LABELS[tag] || formatItemName(tag)),
      ].join(" · ");
      const steps = (idea.steps || []).map((step) => `<li>${escapeHtml(step)}</li>`).join("");
      const addButton = missing.length
        ? `<button type="button" class="btn secondary small" data-meal-add="${escapeHtml(idea.recipe_id)}">Add missing to shopping</button>`
        : `<span class="meal-added">Ready to cook</span>`;
      return `
        <article class="meal-idea">
          <div>
            <h3>${escapeHtml(idea.title)}</h3>
            <p class="meal-meta">${escapeHtml(meta)}</p>
          </div>
          <p class="meal-uses"><strong>Uses:</strong> ${usesText}</p>
          <p class="meal-missing"><strong>Missing:</strong> ${missingText}</p>
          <details>
            <summary>How to make it</summary>
            <ol>${steps}</ol>
          </details>
          <div class="meal-actions">${addButton}</div>
        </article>
      `;
    })
    .join("");
}

function populateMealPreferencesForm() {
  mealDietSelect.value = mealPreferences.diet || "any";
  mealPrepSelect.value = String(mealPreferences.max_prep_minutes || 45);
  mealAvoidInput.value = (mealPreferences.avoid_ingredients || []).join(", ");
  const cuisines = new Set(mealPreferences.cuisines || []);
  const mealTypes = new Set(mealPreferences.meal_types || []);
  mealPreferencesForm.querySelectorAll('input[name="meal-cuisine"]').forEach((input) => {
    input.checked = cuisines.has(input.value);
  });
  mealPreferencesForm.querySelectorAll('input[name="meal-type"]').forEach((input) => {
    input.checked = mealTypes.has(input.value);
  });
  mealPreferencesError.hidden = true;
}

function openMealPreferencesDialog() {
  populateMealPreferencesForm();
  if (typeof mealPreferencesDialog.showModal === "function") {
    mealPreferencesDialog.showModal();
  } else {
    mealPreferencesDialog.setAttribute("open", "");
  }
}

function closeMealPreferencesDialog() {
  if (typeof mealPreferencesDialog.close === "function") {
    mealPreferencesDialog.close();
  } else {
    mealPreferencesDialog.removeAttribute("open");
  }
}

async function refresh() {
  try {
    const mealIdeasUrl = `/meal-ideas?limit=3${mealFilter ? `&meal=${encodeURIComponent(mealFilter)}` : ""}`;
    const [inventory, digest, scans, locationData, shopping, preferences, ideas] = await Promise.all([
      api("/inventory"),
      api("/digest"),
      api("/scans?limit=10"),
      api("/locations"),
      api("/shopping-list"),
      api("/meal-preferences"),
      api(mealIdeasUrl),
    ]);
    locations = (locationData || []).map((location) => location.name);
    renderLocationOptions();
    renderToday(inventory, digest);
    renderShopping(shopping);
    renderMealIdeas(preferences, ideas);
    renderInventory(inventory, locations, scans);
    renderScans(scans);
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

const LOCATION_STORAGE_KEY = "escence.lastLocation";

function saveLastLocation(value) {
  if (!value) {
    return;
  }
  try {
    window.localStorage.setItem(LOCATION_STORAGE_KEY, value);
  } catch {
    // Ignore storage access failures.
  }
}

function restoreLastLocation() {
  try {
    const saved = window.localStorage.getItem(LOCATION_STORAGE_KEY);
    if (saved && locations.includes(saved)) {
      locationSelect.value = saved;
    }
  } catch {
    // Ignore storage access failures (private browsing etc.).
  }
}

function renderLocationOptions() {
  const previous = locationSelect.value;
  const options = locations
    .map((name) => `<option value="${escapeHtml(name)}">${escapeHtml(formatLocation(name))}</option>`)
    .join("");
  const placeholder = locations.length
    ? "Select a location"
    : "No locations yet — add one below";
  locationSelect.innerHTML = `<option value="" disabled>${placeholder}</option>${options}`;
  locationSelect.value = "";
  if (previous && locations.includes(previous)) {
    locationSelect.value = previous;
  } else {
    restoreLastLocation();
  }
}

async function addLocation() {
  const name = newLocationInput.value.trim();
  if (!name) {
    locationStatus.textContent = "Enter a location name first.";
    locationStatus.className = "status error visible";
    return;
  }
  addLocationButton.disabled = true;
  locationStatus.textContent = "Adding location…";
  locationStatus.className = "status visible";
  try {
    const created = await api("/locations", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name, kind: newLocationKindSelect.value }),
    });
    newLocationInput.value = "";
    await refresh();
    if (locations.includes(created.name)) {
      locationSelect.value = created.name;
      saveLastLocation(created.name);
    }
    locationStatus.textContent = `${formatLocation(created.name)} added.`;
    locationStatus.className = "status success visible";
  } catch (error) {
    locationStatus.textContent = `Could not add location: ${error.message}`;
    locationStatus.className = "status error visible";
  } finally {
    addLocationButton.disabled = false;
  }
}

async function detectBrowserTimezone() {
  if (timezoneAutoAttempted || currentTimezone !== "UTC" || !currentHouseholdId) {
    return;
  }
  timezoneAutoAttempted = true;
  const browserTimezone = Intl.DateTimeFormat().resolvedOptions().timeZone;
  if (!browserTimezone || browserTimezone === "UTC") {
    return;
  }
  try {
    const updated = await api(
      `/households/${encodeURIComponent(currentHouseholdId)}/timezone`,
      {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ timezone: browserTimezone, auto: true }),
      }
    );
    currentTimezone = updated.timezone;
    timezoneInput.value = currentTimezone;
  } catch {
    // Leave the UTC default if detection fails.
  }
}

async function saveTimezone() {
  const timezone = timezoneInput.value.trim();
  if (!timezone || !currentHouseholdId) {
    return;
  }
  saveTimezoneButton.disabled = true;
  saveTimezoneButton.textContent = "Saving…";
  try {
    const updated = await api(
      `/households/${encodeURIComponent(currentHouseholdId)}/timezone`,
      {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ timezone }),
      }
    );
    currentTimezone = updated.timezone;
    timezoneInput.value = currentTimezone;
    saveTimezoneButton.textContent = "Saved";
    window.setTimeout(() => {
      saveTimezoneButton.textContent = "Save";
    }, 1500);
  } catch (error) {
    window.alert(`Could not save timezone: ${error.message}`);
    saveTimezoneButton.textContent = "Save";
  } finally {
    saveTimezoneButton.disabled = false;
  }
}

saveTimezoneButton.addEventListener("click", saveTimezone);
timezoneInput.addEventListener("keydown", (event) => {
  if (event.key === "Enter") {
    event.preventDefault();
    saveTimezone();
  }
});

locationSelect.addEventListener("change", () => {
  saveLastLocation(locationSelect.value);
});

addLocationButton.addEventListener("click", addLocation);
newLocationInput.addEventListener("keydown", (event) => {
  if (event.key === "Enter") {
    event.preventDefault();
    addLocation();
  }
});

videoInput.addEventListener("change", () => {
  fileName.textContent = videoInput.files[0]?.name || "No file selected";
});

async function uploadQueuedScan(file, formData, setProgress) {
  formData.append("video_name", file.name);
  formData.append("content_type", file.type || "");
  const queued = await api("/scans", { method: "POST", body: formData });
  setProgress("Uploading video");
  const uploadResponse = await fetch(queued.upload_url, {
    method: queued.upload_method || "PUT",
    headers: queued.upload_headers || {},
    body: file,
  });
  if (!uploadResponse.ok) {
    throw new Error(`Upload failed (${uploadResponse.status})`);
  }
  setProgress("Queued for scanning");
  await api(`/scans/${encodeURIComponent(queued.scan_id)}/complete`, {
    method: "POST",
  });
  const deadline = Date.now() + 10 * 60 * 1000;
  while (Date.now() < deadline) {
    const scan = await api(`/scans/${encodeURIComponent(queued.scan_id)}`);
    if (scan.status === "COMPLETED") {
      return scan;
    }
    if (scan.status === "FAILED") {
      throw new Error("Scan failed. Please try again.");
    }
    setProgress("Scanning");
    await new Promise((resolve) => window.setTimeout(resolve, 2000));
  }
  throw new Error("Scan timed out. Please try again.");
}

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
  if (scanMode !== "queue") {
    formData.append("video", file);
  }
  formData.append("location", locationSelect.value);
  formData.append("tier", tierSelect.value);
  if (providerSelect.value) {
    formData.append("provider", providerSelect.value);
  }
  if (noteInput.value.trim()) {
    formData.append("note", noteInput.value.trim());
  }

  const started = Date.now();
  let progressLabel = scanMode === "queue" ? "Requesting upload" : "Scanning";
  const setProgress = (label) => {
    progressLabel = label;
  };
  scanButton.disabled = true;
  scanButton.textContent = scanMode === "queue" ? "Uploading…" : "Scanning…";
  scanStatus.className = "status visible";
  scanStatus.textContent = scanMode === "queue" ? "Preparing upload..." : "Uploading and scanning...";
  scanResult.innerHTML = "";
  const timer = window.setInterval(() => {
    const seconds = Math.round((Date.now() - started) / 1000);
    scanStatus.textContent = `${progressLabel}... ${seconds}s elapsed.`;
  }, 1000);

  try {
    let data;
    if (scanMode === "queue") {
      data = await uploadQueuedScan(file, formData, setProgress);
      const observations = data.observations || [];
      scanStatus.textContent = `Scan complete — ${observations.length} observation(s).`;
    } else {
      data = await api("/scans", { method: "POST", body: formData });
      const latency = (data.latency_ms / 1000).toFixed(1);
      scanStatus.textContent = `Scan complete in ${latency}s — ${data.observations.length} observation(s).`;
    }
    window.clearInterval(timer);
    scanStatus.className = "status success visible";
    renderScanResult(data);
    scanForm.reset();
    restoreLastLocation();
    fileName.textContent = "No file selected";
    await refresh();
  } catch (error) {
    window.clearInterval(timer);
    scanStatus.textContent = `Scan failed: ${error.message}`;
    scanStatus.className = "status error visible";
    await refresh();
  } finally {
    window.clearInterval(timer);
    scanButton.disabled = false;
    scanButton.textContent = "Scan";
  }
});

startScanButton.addEventListener("click", () => {
  document.getElementById("scan-section").scrollIntoView({ behavior: "smooth", block: "start" });
  videoInput.click();
});

shoppingForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const name = shoppingInput.value.trim();
  if (!name) {
    return;
  }
  shoppingAddButton.disabled = true;
  try {
    await api("/shopping-list", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name }),
    });
    shoppingInput.value = "";
    await refresh();
  } catch (error) {
    shoppingStatus.textContent = `Could not add item: ${error.message}`;
    shoppingStatus.className = "status error visible";
  } finally {
    shoppingAddButton.disabled = false;
  }
});

async function updateShoppingItem(control) {
  if (!control || actionBusy) {
    return;
  }
  actionBusy = true;
  control.disabled = true;
  try {
    await api(`/shopping-list/${encodeURIComponent(control.dataset.id)}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ status: control.dataset.shoppingAction }),
    });
    await refresh();
  } catch (error) {
    shoppingStatus.textContent = `Could not update list: ${error.message}`;
    shoppingStatus.className = "status error visible";
  } finally {
    actionBusy = false;
  }
}

document.addEventListener("click", (event) => {
  const button = event.target.closest("button[data-shopping-action]");
  if (button) {
    updateShoppingItem(button);
  }
});

document.addEventListener("change", (event) => {
  const checkbox = event.target.closest("input[data-shopping-action]");
  if (checkbox) {
    updateShoppingItem(checkbox);
  }
});

shareShoppingButton.addEventListener("click", async () => {
  if (!shoppingItems.length) {
    shoppingStatus.textContent = "The shopping list is empty.";
    shoppingStatus.className = "status visible";
    return;
  }
  const text = `Shopping list\n${shoppingItems.map((entry) => `- ${entry.name}`).join("\n")}`;
  if (navigator.share) {
    try {
      await navigator.share({ title: "Escence shopping list", text });
      return;
    } catch (error) {
      if (error && error.name === "AbortError") {
        return;
      }
    }
  }
  copyText(text, shareShoppingButton);
  shoppingStatus.textContent = "Shopping list copied to clipboard.";
  shoppingStatus.className = "status success visible";
});

document.addEventListener("click", async (event) => {
  const button = event.target.closest("button[data-delete-scan]");
  if (!button || actionBusy) {
    return;
  }
  if (!window.confirm("Delete this scan and its stored video/model data? Inventory items will stay.")) {
    return;
  }
  const scanId = button.dataset.deleteScan;
  actionBusy = true;
  button.disabled = true;
  try {
    await api(`/scans/${encodeURIComponent(scanId)}`, { method: "DELETE" });
    await refresh();
  } catch (error) {
    scanStatus.textContent = `Could not delete scan: ${error.message}`;
    scanStatus.className = "status error visible";
  } finally {
    actionBusy = false;
    button.disabled = false;
  }
});

async function copyText(value, button, input = null) {
  if (!value) {
    return;
  }
  let copied = false;
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(value);
      copied = true;
    }
  } catch {
    copied = false;
  }
  if (!copied) {
    try {
      if (input) {
        input.focus();
        input.select();
        copied = document.execCommand("copy");
      } else {
        const helper = document.createElement("textarea");
        helper.value = value;
        helper.style.position = "fixed";
        helper.style.opacity = "0";
        document.body.appendChild(helper);
        helper.select();
        copied = document.execCommand("copy");
        helper.remove();
      }
    } catch {
      copied = false;
    }
  }
  if (copied) {
    const original = button.textContent;
    button.textContent = "Copied";
    window.setTimeout(() => {
      button.textContent = original;
    }, 1500);
  } else {
    if (input) {
      input.focus();
      input.select();
    }
    button.textContent = "Select & copy";
    window.setTimeout(() => {
      button.textContent = input ? "Copy link" : "Copy";
    }, 2000);
  }
}

async function saveHouseholdName() {
  const name = householdNameInput.value.trim();
  if (!name || !currentHouseholdId) {
    householdNameStatus.textContent = "Enter a household name.";
    householdNameStatus.className = "status error visible";
    return;
  }
  saveHouseholdNameButton.disabled = true;
  saveHouseholdNameButton.textContent = "Saving…";
  try {
    const updated = await api(
      `/households/${encodeURIComponent(currentHouseholdId)}/name`,
      {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name }),
      }
    );
    householdNameInput.value = updated.name;
    householdNameStatus.textContent = "Household name saved.";
    householdNameStatus.className = "status success visible";
  } catch (error) {
    householdNameStatus.textContent = `Could not save household name: ${error.message}`;
    householdNameStatus.className = "status error visible";
  } finally {
    saveHouseholdNameButton.disabled = false;
    saveHouseholdNameButton.textContent = "Save";
  }
}

saveHouseholdNameButton.addEventListener("click", saveHouseholdName);
householdNameInput.addEventListener("keydown", (event) => {
  if (event.key === "Enter") {
    event.preventDefault();
    saveHouseholdName();
  }
});

copyInviteButton.addEventListener("click", () => {
  copyText(inviteLinkInput.value, copyInviteButton, inviteLinkInput);
});

inviteForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const email = inviteEmailInput.value.trim();
  if (!email || !currentHouseholdId) {
    inviteStatus.textContent = "Enter the email address of the person you want to invite.";
    inviteStatus.className = "status error visible";
    return;
  }
  inviteButton.disabled = true;
  inviteButton.textContent = "Generating…";
  inviteResult.hidden = true;
  inviteStatus.textContent = "Generating invite…";
  inviteStatus.className = "status visible";
  try {
    const invite = await api(
      `/households/${encodeURIComponent(currentHouseholdId)}/invites`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email }),
      }
    );
    inviteResultEmail.textContent = invite.email;
    inviteLinkInput.value = invite.invite_url;
    inviteResult.hidden = false;
    inviteStatus.textContent = `Invite ready. Send this link to ${invite.email}; it expires in ${invite.expires_in_days} days.`;
    inviteStatus.className = "status success visible";
    inviteEmailInput.value = "";
  } catch (error) {
    inviteStatus.textContent = `Could not create invite: ${error.message}`;
    inviteStatus.className = "status error visible";
  } finally {
    inviteButton.disabled = false;
    inviteButton.textContent = "Generate invite";
  }
});

async function confirmDestructiveAction(message, word = "DELETE") {
  const answer = window.prompt(`${message}\n\nType ${word} to confirm.`);
  return answer === word;
}

clearHouseholdButton.addEventListener("click", async () => {
  const confirmed = await confirmDestructiveAction(
    "Clear all inventory, scans, videos, and shopping-list entries for this household? Your household, locations, and meal preferences stay.",
    "CLEAR"
  );
  if (!confirmed) {
    return;
  }
  clearHouseholdButton.disabled = true;
  try {
    await api(`/households/${encodeURIComponent(currentHouseholdId)}/data`, {
      method: "DELETE",
    });
    window.location.reload();
  } catch (error) {
    window.alert(`Could not start fresh: ${error.message}`);
    clearHouseholdButton.disabled = false;
  }
});

deleteAccountButton.addEventListener("click", async () => {
  const confirmed = await confirmDestructiveAction(
    "Delete your account permanently? If you are the only household member, the household and all its data will also be deleted."
  );
  if (!confirmed) {
    return;
  }
  deleteAccountButton.disabled = true;
  try {
    await api("/auth/account", { method: "DELETE" });
    window.location = "/";
  } catch (error) {
    window.alert(`Could not delete account: ${error.message}`);
    deleteAccountButton.disabled = false;
  }
});

deleteHouseholdButton.addEventListener("click", async () => {
  const confirmed = await confirmDestructiveAction(
    "Delete the entire household and all inventory, scans, videos, and model data? This cannot be undone."
  );
  if (!confirmed) {
    return;
  }
  deleteHouseholdButton.disabled = true;
  try {
    await api(`/households/${encodeURIComponent(currentHouseholdId)}`, {
      method: "DELETE",
    });
    window.location = "/";
  } catch (error) {
    window.alert(`Could not delete household: ${error.message}`);
    deleteHouseholdButton.disabled = false;
  }
});

signOutButton.addEventListener("click", async () => {
  try {
    await api("/auth/logout", { method: "POST" });
  } finally {
    window.location = "/";
  }
});

mealPreferencesButton.addEventListener("click", openMealPreferencesDialog);

document.querySelectorAll("[data-close-meal-prefs]").forEach((button) => {
  button.addEventListener("click", closeMealPreferencesDialog);
});

mealPreferencesDialog.addEventListener("click", (event) => {
  if (event.target === mealPreferencesDialog) {
    closeMealPreferencesDialog();
  }
});

mealTypeFilters.addEventListener("click", (event) => {
  const button = event.target.closest("button[data-meal-filter]");
  if (!button || button.dataset.mealFilter === mealFilter) {
    return;
  }
  mealFilter = button.dataset.mealFilter || "";
  setMealStatus("");
  refresh();
});

mealIdeasList.addEventListener("click", async (event) => {
  const button = event.target.closest("button[data-meal-add]");
  if (!button) {
    return;
  }
  const recipeId = button.dataset.mealAdd;
  button.disabled = true;
  button.textContent = "Adding…";
  try {
    const added = await api(`/meal-ideas/${encodeURIComponent(recipeId)}/add-missing`, {
      method: "POST",
    });
    const count = (added || []).length;
    setMealStatus(
      count
        ? `Added ${count} item${count === 1 ? "" : "s"} to your shopping list.`
        : "Nothing missing—your kitchen already has what this recipe needs.",
      "success"
    );
    await refresh();
  } catch (error) {
    setMealStatus(`Could not add missing items: ${error.message}`, "error");
    button.disabled = false;
    button.textContent = "Add missing to shopping";
  }
});

mealPreferencesForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const cuisines = Array.from(
    mealPreferencesForm.querySelectorAll('input[name="meal-cuisine"]:checked')
  ).map((input) => input.value);
  const mealTypes = Array.from(
    mealPreferencesForm.querySelectorAll('input[name="meal-type"]:checked')
  ).map((input) => input.value);
  if (!mealTypes.length) {
    mealPreferencesError.hidden = false;
    return;
  }
  mealPreferencesError.hidden = true;
  const payload = {
    diet: mealDietSelect.value,
    cuisines,
    meal_types: mealTypes,
    avoid_ingredients: mealAvoidInput.value
      .split(",")
      .map((part) => part.trim())
      .filter(Boolean),
    max_prep_minutes: Number(mealPrepSelect.value),
  };
  const submitButton = mealPreferencesForm.querySelector('button[type="submit"]');
  submitButton.disabled = true;
  submitButton.textContent = "Saving…";
  try {
    await api("/meal-preferences", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    closeMealPreferencesDialog();
    mealFilter = "";
    setMealStatus("Meal preferences saved.", "success");
    await refresh();
  } catch (error) {
    mealPreferencesError.textContent = `Could not save preferences: ${error.message}`;
    mealPreferencesError.hidden = false;
  } finally {
    submitButton.disabled = false;
    submitButton.textContent = "Save preferences";
  }
});

restoreLastLocation();

window.setInterval(() => {
  if (!document.hidden && !appContent.hidden && !actionBusy) {
    refresh();
  }
}, 30000);

document.addEventListener("visibilitychange", () => {
  if (!document.hidden && !appContent.hidden && !actionBusy) {
    refresh();
  }
});

(async () => {
  if (await refreshAuth()) {
    await refresh();
  }
})();
