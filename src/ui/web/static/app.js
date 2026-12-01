(() => {
  "use strict";

  // Client-side draft state; changes are kept in memory until Save is clicked.
  const state = {
    catalog: null,
    savedJson: "[]",
    draft: [],
    handFilter: "All",
    saving: false,
  };

  const HAND_COLUMNS = {
    Left: "Left Hand",
    Right: "Right Hand",
    Any: "Both Hands",
  };

  const els = {
    configPath: document.getElementById("config-path"),
    dirtyBadge: document.getElementById("dirty-badge"),
    dirtyActions: document.getElementById("dirty-actions"),
    discardBtn: document.getElementById("discard-btn"),
    saveBtn: document.getElementById("save-btn"),
    globalErrors: document.getElementById("global-errors"),
    handTabs: document.getElementById("hand-tabs"),
    bindingsList: document.getElementById("bindings-list"),
    toast: document.getElementById("toast"),
  };

  let toastTimer = null;

  function deepClone(obj) {
    return JSON.parse(JSON.stringify(obj));
  }

  function actionByName(name) {
    return state.catalog.actions.find((a) => a.name === name) || null;
  }

  function gestureByName(name) {
    return state.catalog.gestures.find((g) => g.name === name) || null;
  }

  function gesturesForKind(kind) {
    return state.catalog.gestures.filter((g) => g.kind === kind);
  }

  function isDirty() {
    return JSON.stringify(state.draft) !== state.savedJson;
  }

  function escapeHtml(text) {
    const div = document.createElement("div");
    div.textContent = text;
    return div.innerHTML;
  }

  function showToast(message, type = "ok") {
    if (toastTimer) {
      clearTimeout(toastTimer);
    }
    els.toast.textContent = message;
    els.toast.className = `toast is-${type}`;
    toastTimer = setTimeout(() => {
      els.toast.className = "toast hidden";
    }, 3200);
  }

  /**
   * Validates the full draft binding list before allowing Save.
   * Mirrors the server-side rules in src/ui/web/catalog.py.
   */
  function validateDraft() {
    const perRuleErrors = new Map();
    const globalErrors = [];
    const seen = new Map();

    state.draft.forEach((rule, idx) => {
      const ruleErrs = [];
      const actionMeta = actionByName(rule.action);
      const gestureMeta = gestureByName(rule.gesture);

      if (!actionMeta) {
        ruleErrs.push(`Unknown action: '${rule.action}'.`);
      }
      if (!gestureMeta) {
        ruleErrs.push(`Unknown gesture: '${rule.gesture}'.`);
      }
      if (actionMeta && gestureMeta && actionMeta.kind !== gestureMeta.kind) {
        ruleErrs.push(`'${rule.action}' requires a ${actionMeta.kind} gesture.`);
      }

      const sum = Array.isArray(rule.fingers)
        ? rule.fingers.reduce((acc, v) => acc + (v ? 1 : 0), 0)
        : 0;
      if (sum === 0) {
        ruleErrs.push("Select at least one finger.");
      } else if (gestureMeta && gestureMeta.family === "pinch") {
        // Pinch distance calculation always compares Thumb against at least one other finger.
        if (!rule.fingers[0] || sum < 2) {
          ruleErrs.push("Pinch gestures require Thumb and at least one other finger.");
        }
      }

      const key = `${rule.hand}|${rule.gesture}|${(rule.fingers || []).join(",")}`;
      if (seen.has(key)) {
        const firstIdx = seen.get(key);
        const dupMsg = `Duplicate binding with #${firstIdx + 1} (${rule.hand}, ${rule.gesture}, [${rule.fingers.join(", ")}]).`;
        ruleErrs.push(dupMsg);
        const prevErrs = perRuleErrors.get(firstIdx) || [];
        prevErrs.push(`Duplicate with #${idx + 1}.`);
        perRuleErrors.set(firstIdx, prevErrs);
      } else {
        seen.set(key, idx);
      }

      if (ruleErrs.length > 0) {
        perRuleErrors.set(idx, ruleErrs);
        globalErrors.push(`Binding #${idx + 1}: ${ruleErrs[0]}`);
      }
    });

    return { perRuleErrors, globalErrors };
  }

  function renderActionSelect(selectedAction) {
    const select = document.createElement("select");
    const groups = [
      { key: "axis", title: "Axis actions (bidirectional)" },
      { key: "single", title: "Single actions" },
      { key: "axis_alias", title: "Axis individual aliases" },
      { key: "engine", title: "Engine" },
    ];

    for (const grp of groups) {
      const items = state.catalog.actions.filter((a) => a.group === grp.key);
      if (items.length === 0) continue;
      const optgroup = document.createElement("optgroup");
      optgroup.label = grp.title;
      for (const act of items) {
        const opt = document.createElement("option");
        opt.value = act.name;
        const suffix = act.parent_axis ? ` [axis: ${act.parent_axis}]` : "";
        opt.textContent = `${act.name} — ${act.label}${suffix}`;
        if (act.name === selectedAction) {
          opt.selected = true;
        }
        optgroup.appendChild(opt);
      }
      select.appendChild(optgroup);
    }

    if (!actionByName(selectedAction)) {
      const opt = document.createElement("option");
      opt.value = selectedAction;
      opt.textContent = `${selectedAction} (unknown)`;
      opt.selected = true;
      select.prepend(opt);
    }
    return select;
  }

  function renderGestureSelect(selectedGesture, kind) {
    const select = document.createElement("select");
    const compatible = gesturesForKind(kind);

    for (const gesture of compatible) {
      const opt = document.createElement("option");
      opt.value = gesture.name;
      opt.textContent = `${gesture.label} (${gesture.name})`;
      if (gesture.name === selectedGesture) {
        opt.selected = true;
      }
      select.appendChild(opt);
    }

    if (!compatible.some((g) => g.name === selectedGesture)) {
      const opt = document.createElement("option");
      opt.value = selectedGesture;
      opt.textContent = `${selectedGesture} (incompatible)`;
      opt.selected = true;
      select.prepend(opt);
    }
    return select;
  }

  function updateHandCounts() {
    const counts = { All: state.draft.length, Right: 0, Left: 0, Any: 0 };
    for (const rule of state.draft) {
      if (Object.prototype.hasOwnProperty.call(counts, rule.hand)) {
        counts[rule.hand] += 1;
      }
    }
    els.handTabs.querySelectorAll("[data-count-for]").forEach((badge) => {
      const key = badge.getAttribute("data-count-for");
      badge.textContent = String(counts[key] ?? 0);
    });
  }

  function updateHeaderState(globalErrors) {
    const dirty = isDirty();
    const showActions = dirty || state.saving;

    els.dirtyBadge.textContent = "Saved";
    els.dirtyBadge.className = "topbar-status status-pill is-clean";
    els.dirtyBadge.classList.toggle("hidden", showActions);

    // Show Discard and Save only when there are unsaved changes (or a save is in flight).
    els.dirtyActions.classList.toggle("hidden", !showActions);
    els.discardBtn.disabled = !dirty || state.saving;
    els.saveBtn.disabled = !dirty || globalErrors.length > 0 || state.saving;
    els.saveBtn.textContent = state.saving ? "Saving..." : "Save";

    if (globalErrors.length > 0) {
      els.globalErrors.classList.remove("hidden");
      els.globalErrors.innerHTML =
        "<strong>Review before saving:</strong><ul>" +
        globalErrors.map((err) => `<li>${escapeHtml(err)}</li>`).join("") +
        "</ul>";
    } else {
      els.globalErrors.classList.add("hidden");
      els.globalErrors.textContent = "";
    }
  }

  function pickCompatibleGesture(currentGesture, targetKind) {
    const currentMeta = gestureByName(currentGesture);
    const desiredFamily = currentMeta ? currentMeta.family : "pose";
    const candidates = gesturesForKind(targetKind);
    return (
      candidates.find((g) => g.family === desiredFamily) ||
      candidates[0] ||
      null
    );
  }

  /**
   * Builds the DOM card for a single binding rule in #bindings-list.
   * Edit this function to customize what fields or controls appear in each list row.
   */
  function createBindingCard(rule, idx, ruleErrs) {
    const actionMeta = actionByName(rule.action);
    const kind = actionMeta ? actionMeta.kind : "single";

    const card = document.createElement("article");
    card.className = `binding-card is-draggable${ruleErrs.length > 0 ? " has-error" : ""}`;
    card.dataset.index = String(idx);
    card.addEventListener("pointerdown", (ev) => startCardDrag(ev, card, idx));

    // Card header: drag handle, index, action kind badge (Axis / Single), and Remove button
    const header = document.createElement("div");
    header.className = "card-header";

    const title = document.createElement("div");
    title.className = "card-title";
    const dragHandle = document.createElement("span");
    dragHandle.className = "drag-handle";
    dragHandle.title = "Drag to move to another hand";
    dragHandle.setAttribute("aria-hidden", "true");
    dragHandle.textContent = "\u22EE\u22EE";
    const indexSpan = document.createElement("span");
    indexSpan.textContent = `Binding #${idx + 1}`;
    const badge = document.createElement("span");
    badge.className = `kind-badge is-${kind}`;
    badge.textContent = kind === "axis" ? "Axis" : "Single";
    title.append(dragHandle, indexSpan, badge);

    const deleteBtn = document.createElement("button");
    deleteBtn.type = "button";
    deleteBtn.className = "btn btn-danger-ghost";
    deleteBtn.textContent = "Remove";
    deleteBtn.addEventListener("click", () => {
      state.draft.splice(idx, 1);
      render();
    });

    header.append(title, deleteBtn);

    // Card grid: Hand, Action, and Gesture dropdowns
    const grid = document.createElement("div");
    grid.className = "card-grid";

    const handField = document.createElement("div");
    handField.className = "field";
    const handLabel = document.createElement("label");
    handLabel.textContent = "Hand";
    const handSelect = document.createElement("select");
    for (const h of state.catalog.hands) {
      const opt = document.createElement("option");
      opt.value = h.id;
      opt.textContent = h.label;
      if (h.id === rule.hand) opt.selected = true;
      handSelect.appendChild(opt);
    }
    handSelect.addEventListener("change", (ev) => {
      rule.hand = ev.target.value;
      render();
    });
    handField.append(handLabel, handSelect);

    const actionField = document.createElement("div");
    actionField.className = "field";
    const actionLabel = document.createElement("label");
    actionLabel.textContent = "Action";
    const actionSelect = renderActionSelect(rule.action);
    actionSelect.addEventListener("change", (ev) => {
      rule.action = ev.target.value;
      const nextAction = actionByName(rule.action);
      const targetKind = nextAction ? nextAction.kind : "single";
      const currentGesture = gestureByName(rule.gesture);
      if (!currentGesture || currentGesture.kind !== targetKind) {
        const replacement = pickCompatibleGesture(rule.gesture, targetKind);
        if (replacement) {
          rule.gesture = replacement.name;
          rule.fingers = [...replacement.default_fingers];
        }
      }
      if (targetKind !== "axis") {
        rule.invert = false;
      }
      render();
    });
    actionField.append(actionLabel, actionSelect);

    const gestureField = document.createElement("div");
    gestureField.className = "field";
    const gestureLabel = document.createElement("label");
    gestureLabel.textContent = "Gesture";
    const gestureSelect = renderGestureSelect(rule.gesture, kind);
    gestureSelect.addEventListener("change", (ev) => {
      rule.gesture = ev.target.value;
      const nextGesture = gestureByName(rule.gesture);
      if (nextGesture && nextGesture.family === "pinch") {
        const activeCount = rule.fingers.reduce((acc, v) => acc + (v ? 1 : 0), 0);
        if (!rule.fingers[0] || activeCount < 2) {
          rule.fingers = [...nextGesture.default_fingers];
        }
      }
      render();
    });
    gestureField.append(gestureLabel, gestureSelect);

    grid.append(handField, actionField, gestureField);

    // Card footer: 5-finger mask toggles and optional axis inversion control
    const footer = document.createElement("div");
    footer.className = "card-footer";

    const fingersBlock = document.createElement("div");
    fingersBlock.className = "fingers-block";
    const fingersLabel = document.createElement("span");
    fingersLabel.className = "fingers-label";
    fingersLabel.textContent = "Fingers:";

    const fingerStrip = document.createElement("div");
    fingerStrip.className = "finger-strip";
    state.catalog.fingers.forEach((fingerMeta, fingerIdx) => {
      const btn = document.createElement("button");
      btn.type = "button";
      const active = Boolean(rule.fingers[fingerIdx]);
      btn.className = `finger-btn${active ? " is-on" : ""}`;
      btn.setAttribute("aria-pressed", String(active));
      btn.textContent = fingerMeta.label;
      btn.addEventListener("click", () => {
        rule.fingers[fingerIdx] = rule.fingers[fingerIdx] ? 0 : 1;
        render();
      });
      fingerStrip.appendChild(btn);
    });

    const maskCode = document.createElement("code");
    maskCode.className = "mask-code";
    maskCode.textContent = `[${rule.fingers.join(", ")}]`;

    fingersBlock.append(fingersLabel, fingerStrip, maskCode);
    footer.appendChild(fingersBlock);

    if (kind === "axis") {
      const axisOptions = document.createElement("div");
      axisOptions.className = "axis-options";

      const invertLabel = document.createElement("label");
      invertLabel.className = "invert-toggle";
      const checkbox = document.createElement("input");
      checkbox.type = "checkbox";
      checkbox.checked = Boolean(rule.invert);
      checkbox.addEventListener("change", (ev) => {
        rule.invert = ev.target.checked;
        render();
      });
      const invertText = document.createElement("span");
      invertText.textContent = "Invert direction";
      invertLabel.append(checkbox, invertText);

      const dirPreview = document.createElement("span");
      dirPreview.className = "direction-preview";
      if (actionMeta) {
        const posTarget = rule.invert ? actionMeta.negative_label : actionMeta.positive_label;
        const negTarget = rule.invert ? actionMeta.positive_label : actionMeta.negative_label;
        dirPreview.textContent = `+ -> ${posTarget} | - -> ${negTarget}`;
      }

      axisOptions.append(invertLabel, dirPreview);
      footer.appendChild(axisOptions);
    }

    card.append(header, grid, footer);

    if (ruleErrs.length > 0) {
      const errDiv = document.createElement("div");
      errDiv.className = "card-error";
      errDiv.textContent = ruleErrs.join(" ");
      card.appendChild(errDiv);
    }

    return card;
  }

  /**
   * Starts pointer-based card dragging without blocking mouse-wheel scrolling.
   * Uses a floating ghost clone, scroll hit-testing, and viewport-edge auto-scroll.
   */
  function startCardDrag(startEv, card, idx) {
    if (startEv.button !== 0) return;

    const targetEl = startEv.target instanceof Element ? startEv.target : startEv.target?.parentElement;
    if (targetEl && targetEl.closest("select, button, input, label, option")) {
      return;
    }

    const DRAG_THRESHOLD_PX = 6;
    const EDGE_SCROLL_PX = 72;
    const MAX_SCROLL_PX = 14;

    const startX = startEv.clientX;
    const startY = startEv.clientY;
    const rect = card.getBoundingClientRect();
    const offsetX = startX - rect.left;
    const offsetY = startY - rect.top;

    let lastX = startX;
    let lastY = startY;
    let active = false;
    let ghost = null;
    let hoveredTarget = null;
    let rafId = null;

    function findDropTargetAtPoint(clientX, clientY) {
      const elements = document.elementsFromPoint(clientX, clientY);
      for (const el of elements) {
        if (!(el instanceof Element)) continue;

        const tab = el.closest(".tab-btn[data-hand]");
        if (tab) {
          const hand = tab.getAttribute("data-hand");
          if (hand === "Left" || hand === "Right" || hand === "Any") {
            return { element: tab, hand };
          }
        }

        if (el.classList.contains("hand-column") && el.dataset.handColumn) {
          return { element: el, hand: el.dataset.handColumn };
        }
      }
      return null;
    }

    function updateHoveredTarget(clientX, clientY) {
      const nextTarget = findDropTargetAtPoint(clientX, clientY);
      const prevEl = hoveredTarget ? hoveredTarget.element : null;
      const nextEl = nextTarget ? nextTarget.element : null;
      if (prevEl !== nextEl) {
        if (prevEl) {
          prevEl.classList.remove("is-drag-over");
        }
        hoveredTarget = nextTarget;
        if (nextEl) {
          nextEl.classList.add("is-drag-over");
        }
      } else {
        hoveredTarget = nextTarget;
      }
    }

    function updateGhostPosition(clientX, clientY) {
      if (!ghost) return;
      const x = Math.round(clientX - offsetX);
      const y = Math.round(clientY - offsetY);
      ghost.style.transform = `translate3d(${x}px, ${y}px, 0)`;
    }

    function autoScrollStep() {
      if (!active) return;

      let deltaY = 0;
      if (lastY < EDGE_SCROLL_PX) {
        deltaY = -Math.ceil(((EDGE_SCROLL_PX - lastY) / EDGE_SCROLL_PX) * MAX_SCROLL_PX);
      } else if (window.innerHeight - lastY < EDGE_SCROLL_PX) {
        const dist = window.innerHeight - lastY;
        deltaY = Math.ceil(((EDGE_SCROLL_PX - Math.max(0, dist)) / EDGE_SCROLL_PX) * MAX_SCROLL_PX);
      }

      if (deltaY !== 0) {
        window.scrollBy(0, deltaY);
        updateHoveredTarget(lastX, lastY);
      }
      rafId = requestAnimationFrame(autoScrollStep);
    }

    function activateDrag() {
      active = true;
      window.getSelection()?.removeAllRanges();
      document.body.classList.add("is-dragging-card");
      card.classList.add("is-dragging");

      ghost = card.cloneNode(true);
      ghost.classList.remove("is-dragging", "is-draggable");
      ghost.classList.add("drag-ghost");
      ghost.style.width = `${rect.width}px`;

      // Sync current <select> values onto the cloned ghost card.
      const origSelects = card.querySelectorAll("select");
      const cloneSelects = ghost.querySelectorAll("select");
      origSelects.forEach((sel, i) => {
        if (cloneSelects[i]) {
          cloneSelects[i].selectedIndex = sel.selectedIndex;
        }
      });

      document.body.appendChild(ghost);
      updateGhostPosition(lastX, lastY);
      updateHoveredTarget(lastX, lastY);
      rafId = requestAnimationFrame(autoScrollStep);
    }

    function cleanup() {
      window.removeEventListener("pointermove", onPointerMove);
      window.removeEventListener("pointerup", onPointerUp);
      window.removeEventListener("pointercancel", onCancel);
      window.removeEventListener("scroll", onScroll, { passive: true });
      window.removeEventListener("keydown", onKeyDown);
      window.removeEventListener("blur", onCancel);

      if (rafId !== null) {
        cancelAnimationFrame(rafId);
        rafId = null;
      }
      if (ghost) {
        ghost.remove();
        ghost = null;
      }
      if (hoveredTarget) {
        hoveredTarget.element.classList.remove("is-drag-over");
        hoveredTarget = null;
      }
      card.classList.remove("is-dragging");
      document.body.classList.remove("is-dragging-card");
    }

    function onPointerMove(moveEv) {
      lastX = moveEv.clientX;
      lastY = moveEv.clientY;

      if (!active) {
        if (Math.hypot(lastX - startX, lastY - startY) < DRAG_THRESHOLD_PX) {
          return;
        }
        activateDrag();
      }

      moveEv.preventDefault();
      updateGhostPosition(lastX, lastY);
      updateHoveredTarget(lastX, lastY);
    }

    function onScroll() {
      if (!active) return;
      updateHoveredTarget(lastX, lastY);
    }

    function onPointerUp(upEv) {
      if (!active) {
        cleanup();
        return;
      }

      updateHoveredTarget(upEv.clientX, upEv.clientY);
      const targetHand = hoveredTarget ? hoveredTarget.hand : null;
      cleanup();

      if (targetHand && state.draft[idx] && state.draft[idx].hand !== targetHand) {
        state.draft[idx].hand = targetHand;
        if (state.handFilter !== "All" && state.handFilter !== targetHand) {
          showToast(`Moved binding to ${HAND_COLUMNS[targetHand] || targetHand}.`, "ok");
        }
        render();
      }
    }

    function onKeyDown(keyEv) {
      if (keyEv.key === "Escape") {
        cleanup();
      }
    }

    function onCancel() {
      cleanup();
    }

    window.addEventListener("pointermove", onPointerMove, { passive: false });
    window.addEventListener("pointerup", onPointerUp);
    window.addEventListener("pointercancel", onCancel);
    window.addEventListener("scroll", onScroll, { passive: true });
    window.addEventListener("keydown", onKeyDown);
    window.addEventListener("blur", onCancel);
  }

  /**
   * Renders one droppable hand column ("Left", "Right", or "Any") with its cards
   * and a per-column "+ Add binding" button.
   */
  function createHandColumn(handId, title, entries, perRuleErrors, layoutVariant) {
    const column = document.createElement("section");
    column.className = `hand-column hand-column--${layoutVariant}`;
    column.dataset.handColumn = handId;

    const header = document.createElement("div");
    header.className = "column-header";
    const heading = document.createElement("h2");
    heading.textContent = title;
    const countBadge = document.createElement("span");
    countBadge.className = "tab-count";
    countBadge.textContent = String(entries.length);
    header.append(heading, countBadge);

    const cardsWrap = document.createElement("div");
    cardsWrap.className = "column-cards";

    if (entries.length === 0) {
      const empty = document.createElement("div");
      empty.className = "column-empty";
      empty.textContent = `No bindings yet. Drag a card here or click "+ Add binding" below.`;
      cardsWrap.appendChild(empty);
    } else {
      for (const { rule, idx } of entries) {
        const ruleErrs = perRuleErrors.get(idx) || [];
        cardsWrap.appendChild(createBindingCard(rule, idx, ruleErrs));
      }
    }

    const addColumnBtn = document.createElement("button");
    addColumnBtn.type = "button";
    addColumnBtn.className = "btn btn-secondary column-add-btn";
    addColumnBtn.textContent = "+ Add binding";
    addColumnBtn.addEventListener("click", () => addBinding(handId));

    column.append(header, cardsWrap, addColumnBtn);
    return column;
  }

  function render() {
    const { perRuleErrors, globalErrors } = validateDraft();
    updateHandCounts();
    updateHeaderState(globalErrors);

    els.bindingsList.innerHTML = "";
    const entriesByHand = { Left: [], Right: [], Any: [] };
    state.draft.forEach((rule, idx) => {
      if (Object.prototype.hasOwnProperty.call(entriesByHand, rule.hand)) {
        entriesByHand[rule.hand].push({ rule, idx });
      }
    });

    if (state.handFilter === "All") {
      const splitRow = document.createElement("div");
      splitRow.className = "board-split";
      splitRow.append(
        createHandColumn("Left", HAND_COLUMNS.Left, entriesByHand.Left, perRuleErrors, "half"),
        createHandColumn("Right", HAND_COLUMNS.Right, entriesByHand.Right, perRuleErrors, "half")
      );
      els.bindingsList.append(
        splitRow,
        createHandColumn("Any", HAND_COLUMNS.Any, entriesByHand.Any, perRuleErrors, "full")
      );
      return;
    }

    const selectedTitle = HAND_COLUMNS[state.handFilter] || state.handFilter;
    const selectedEntries = entriesByHand[state.handFilter] || [];
    els.bindingsList.appendChild(
      createHandColumn(state.handFilter, selectedTitle, selectedEntries, perRuleErrors, "full")
    );
  }

  function addBinding(targetHand = null) {
    const fallbackHand = state.handFilter === "All" ? "Right" : state.handFilter;
    const defaultHand = targetHand || fallbackHand;
    const defaultAction =
      state.catalog.actions.find((a) => a.kind === "single") ||
      state.catalog.actions[0];
    const defaultGesture = gesturesForKind(defaultAction.kind)[0];

    state.draft.push({
      hand: defaultHand,
      gesture: defaultGesture.name,
      fingers: [...defaultGesture.default_fingers],
      action: defaultAction.name,
      invert: false,
    });
    render();
  }

  async function saveChanges() {
    const { globalErrors } = validateDraft();
    if (globalErrors.length > 0 || state.saving) {
      return;
    }

    state.saving = true;
    render();
    try {
      const response = await fetch("/api/bindings", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ bindings: state.draft }),
      });
      const data = await response.json();
      if (!response.ok || !data.ok) {
        const msg = (data.errors || ["Failed to save configuration."]).join(" ");
        showToast(msg, "error");
        return;
      }
      state.draft = deepClone(data.bindings);
      state.savedJson = JSON.stringify(data.bindings);
      showToast(`Saved and applied (${data.saved_count} bindings).`, "ok");
    } catch (err) {
      showToast(`Network error: ${err.message}`, "error");
    } finally {
      state.saving = false;
      render();
    }
  }

  function discardChanges() {
    if (!isDirty()) return;
    state.draft = JSON.parse(state.savedJson);
    showToast("Changes discarded.", "ok");
    render();
  }

  async function init() {
    try {
      const response = await fetch("/api/state");
      const data = await response.json();
      if (!response.ok || !data.ok) {
        throw new Error((data.errors || ["Failed to load configuration state."]).join(" "));
      }
      state.catalog = data.catalog;
      state.draft = deepClone(data.bindings);
      state.savedJson = JSON.stringify(data.bindings);
      els.configPath.textContent = data.config_path;
      render();
    } catch (err) {
      els.globalErrors.classList.remove("hidden");
      els.globalErrors.textContent = `Failed to initialize UI: ${err.message}`;
    }
  }

  els.discardBtn.addEventListener("click", discardChanges);
  els.saveBtn.addEventListener("click", saveChanges);

  els.handTabs.addEventListener("click", (ev) => {
    const btn = ev.target.closest("[data-hand]");
    if (!btn) return;
    state.handFilter = btn.getAttribute("data-hand");
    els.handTabs.querySelectorAll(".tab-btn").forEach((el) => {
      el.classList.toggle("is-active", el === btn);
    });
    render();
  });

  window.addEventListener("beforeunload", (ev) => {
    if (isDirty()) {
      ev.preventDefault();
      ev.returnValue = "";
    }
  });

  init();
})();
