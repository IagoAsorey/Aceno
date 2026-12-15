(() => {
  "use strict";

  /* --------------------------------------------------------------------------
   * Application State & DOM References
   * ----------------------------------------------------------------------- */

  // Client-side draft state; edits remain in memory until Save is clicked.
  const state = {
    catalog: null,
    actionsByName: new Map(),
    gesturesByName: new Map(),
    savedJson: "[]",
    draft: [],
    handFilter: "All",
    saving: false,
    previewAvailable: false,
    previewOpen: false,
  };

  const PREVIEW_STORAGE_KEY = "aceno.previewOpen";

  const HAND_COLUMNS = {
    Left: "Left Hand",
    Right: "Right Hand",
    Any: "Both Hands",
  };

  const els = {
    configPath: document.getElementById("config-path"),
    dirtyBadge: document.getElementById("dirty-badge"),
    discardBtn: document.getElementById("discard-btn"),
    saveBtn: document.getElementById("save-btn"),
    globalErrors: document.getElementById("global-errors"),
    handTabs: document.getElementById("hand-tabs"),
    previewAccordion: document.getElementById("preview-accordion"),
    previewToggleBtn: document.getElementById("preview-toggle-btn"),
    previewToggleState: document.getElementById("preview-toggle-state"),
    bindingsList: document.getElementById("bindings-list"),
    previewPanel: document.getElementById("preview-panel"),
    previewStatusDot: document.getElementById("preview-status-dot"),
    previewStream: document.getElementById("preview-stream"),
    previewPlaceholder: document.getElementById("preview-placeholder"),
    toast: document.getElementById("toast"),
  };

  let toastTimer = null;
  let previewDisconnectTimer = null;
  let previewStatusTimer = null;

  /* --------------------------------------------------------------------------
   * Catalog & State Helpers
   * ----------------------------------------------------------------------- */

  function deepClone(obj) {
    return JSON.parse(JSON.stringify(obj));
  }

  function rebuildCatalogIndex(catalog) {
    state.catalog = catalog;
    state.actionsByName = new Map(catalog.actions.map((a) => [a.name, a]));
    state.gesturesByName = new Map(catalog.gestures.map((g) => [g.name, g]));
  }

  function actionByName(name) {
    return state.actionsByName.get(name) || null;
  }

  function gestureByName(name) {
    return state.gesturesByName.get(name) || null;
  }

  function gesturesForKind(kind) {
    return state.catalog.gestures.filter((g) => g.kind === kind);
  }

  function countActiveFingers(fingers) {
    if (!Array.isArray(fingers)) return 0;
    return fingers.reduce((acc, v) => acc + (v ? 1 : 0), 0);
  }

  function isDirty() {
    return JSON.stringify(state.draft) !== state.savedJson;
  }

  function escapeHtml(text) {
    const div = document.createElement("div");
    div.textContent = text;
    return div.innerHTML;
  }

  async function parseJsonResponse(response) {
    const raw = await response.text();
    try {
      return JSON.parse(raw);
    } catch (_) {
      throw new Error(`Unexpected server response (HTTP ${response.status}).`);
    }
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

  /* --------------------------------------------------------------------------
   * Client-Side Validation (mirrors src/ui/web/catalog.py)
   * ----------------------------------------------------------------------- */

  /**
   * Validates the full draft binding list before allowing Save.
   * Returns both per-card error lists and a deduplicated global summary.
   */
  function validateDraft() {
    const perRuleErrors = new Map();
    const globalErrors = [];
    const seen = new Map();

    state.draft.forEach((rule, idx) => {
      const ruleErrs = [];
      const actionMeta = actionByName(rule.action);
      const gestureMeta = gestureByName(rule.gesture);

      const actionLabel = actionMeta ? actionMeta.label : rule.action;
      const gestureLabel = gestureMeta ? gestureMeta.label : rule.gesture;

      if (!actionMeta) {
        ruleErrs.push(`Unknown action: '${rule.action}'.`);
      }
      if (!gestureMeta) {
        ruleErrs.push(`Unknown gesture: '${rule.gesture}'.`);
      }
      if (actionMeta && gestureMeta && actionMeta.kind !== gestureMeta.kind) {
        ruleErrs.push(`'${actionLabel}' requires a ${actionMeta.kind} gesture.`);
      }

      const activeFingers = countActiveFingers(rule.fingers);
      if (activeFingers === 0) {
        ruleErrs.push("Select at least one finger.");
      } else if (gestureMeta && gestureMeta.family === "pinch") {
        // Pinch distance calculation always compares Thumb against at least one other finger.
        if (!rule.fingers[0] || activeFingers < 2) {
          ruleErrs.push("Pinch gestures require Thumb and at least one other finger.");
        }
      }

      const key = `${rule.hand}|${rule.gesture}|${(rule.fingers || []).join(",")}`;
      if (seen.has(key)) {
        const firstIdx = seen.get(key);
        const dupMsg = `Duplicate binding (${rule.hand}, ${gestureLabel}, [${rule.fingers.join(", ")}]).`;
        ruleErrs.push(dupMsg);
        const prevErrs = perRuleErrors.get(firstIdx) || [];
        if (!prevErrs.includes(dupMsg)) {
          prevErrs.push(dupMsg);
        }
        perRuleErrors.set(firstIdx, prevErrs);
      } else {
        seen.set(key, idx);
      }

      const movement = gestureMeta?.movement;
      if (movement && rule.threshold !== null && rule.threshold !== undefined) {
        const val = Number(rule.threshold);
        if (
          !Number.isFinite(val) ||
          val < movement.min_threshold - 1e-6 ||
          val > movement.max_threshold + 1e-6
        ) {
          ruleErrs.push(
            `Threshold must be between ${movement.min_threshold} and ${movement.max_threshold}.`
          );
        }
      }

      if (actionMeta?.step && rule.step !== null && rule.step !== undefined) {
        const s = Number(rule.step);
        if (!Number.isInteger(s) || s < actionMeta.step.min || s > actionMeta.step.max) {
          ruleErrs.push(
            `Step must be an integer between ${actionMeta.step.min} and ${actionMeta.step.max}.`
          );
        }
      }

      if (ruleErrs.length > 0) {
        perRuleErrors.set(idx, ruleErrs);
        globalErrors.push(`${rule.hand} · ${actionLabel}: ${ruleErrs[0]}`);
      }
    });

    return { perRuleErrors, globalErrors };
  }

  function renderGroupedSelect(items, { selectedValue, getGroupKey, getGroupTitle, fallbackText }) {
    const select = document.createElement("select");
    const groups = new Map();

    for (const item of items) {
      const key = getGroupKey(item);
      if (!groups.has(key)) {
        groups.set(key, {
          title: getGroupTitle(item, key),
          entries: [],
        });
      }
      groups.get(key).entries.push(item);
    }

    for (const bucket of groups.values()) {
      const optgroup = document.createElement("optgroup");
      optgroup.label = bucket.title;
      for (const item of bucket.entries) {
        const opt = document.createElement("option");
        opt.value = item.name;
        opt.textContent = item.label;
        if (item.name === selectedValue) {
          opt.selected = true;
        }
        optgroup.appendChild(opt);
      }
      select.appendChild(optgroup);
    }

    if (!items.some((item) => item.name === selectedValue)) {
      const opt = document.createElement("option");
      opt.value = selectedValue;
      opt.textContent = fallbackText;
      opt.selected = true;
      select.prepend(opt);
    }
    return select;
  }

  function renderActionSelect(selectedAction) {
    return renderGroupedSelect(state.catalog.actions, {
      selectedValue: selectedAction,
      getGroupKey: (act) => act.category || "other",
      getGroupTitle: (act, key) => act.category_label || key,
      fallbackText: `${selectedAction} (unknown)`,
    });
  }

  function renderGestureSelect(selectedGesture, kind) {
    return renderGroupedSelect(gesturesForKind(kind), {
      selectedValue: selectedGesture,
      getGroupKey: (gesture) => gesture.family || "other",
      getGroupTitle: (gesture, key) => gesture.family_label || key,
      fallbackText: `${selectedGesture} (incompatible)`,
    });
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

    els.dirtyBadge.textContent = dirty ? "Unsaved" : "Saved";
    els.dirtyBadge.className = dirty
      ? "status-pill is-dirty"
      : "status-pill is-clean";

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

  const SVG_NS = "http://www.w3.org/2000/svg";

  // Vector paths in a 140x160 coordinate space representing the Right hand (and Both/Any default).
  // Mirrored horizontally for "Left" so each hand matches the webcam perspective.
  const FINGER_PATHS = [
    {
      // Thumb (index 0)
      poseActive: "M 45 126 L 20 92 C 15 85 17 77 24 75 C 30 73 36 77 39 83 L 49 108 Z",
      poseFolded: "M 44 124 L 44 108 C 44 102 51 99 57 102 L 70 109 C 75 112 76 119 72 124 C 68 128 60 128 54 126 Z",
      pinchActive: "M 45 122 C 26 102 25 74 39 57 C 43 52 50 55 49 61 C 48 66 41 72 41 84 C 41 96 46 106 50 116 Z",
      pinchInactive: "M 45 124 L 24 96 C 19 90 21 82 27 80 C 33 78 39 82 42 88 L 49 109 Z",
    },
    {
      // Index (index 1)
      poseActive: "M 47 78 L 47 26 C 47 18 60 18 60 26 L 60 78 Z",
      poseFolded: "M 47 74 L 47 97 C 47 104 60 104 60 97 L 60 74 Z",
      pinchActive: "M 48 77 L 49 66 L 43 61 C 39 59 40 51 45 48 C 54 42 62 52 60 77 Z",
      pinchInactive: "M 47 78 L 47 26 C 47 18 60 18 60 26 L 60 78 Z",
    },
    {
      // Middle (index 2)
      poseActive: "M 63 77 L 63 18 C 63 10 76 10 76 18 L 76 77 Z",
      poseFolded: "M 63 74 L 63 99 C 63 106 76 106 76 99 L 76 74 Z",
      pinchActive: "M 64 76 C 62 58 56 48 46 53 C 41 55 42 46 47 43 C 61 36 77 50 76 76 Z",
      pinchInactive: "M 63 77 L 63 18 C 63 10 76 10 76 18 L 76 77 Z",
    },
    {
      // Ring (index 3)
      poseActive: "M 79 78 L 79 25 C 79 17 92 17 92 25 L 92 78 Z",
      poseFolded: "M 79 74 L 79 97 C 79 104 92 104 92 97 L 92 74 Z",
      pinchActive: "M 80 77 C 77 60 68 50 56 51 C 51 51 51 43 57 41 C 74 37 92 50 92 77 Z",
      pinchInactive: "M 79 78 L 79 25 C 79 17 92 17 92 25 L 92 78 Z",
    },
    {
      // Pinky (index 4)
      poseActive: "M 95 83 L 95 39 C 95 31 107 31 107 39 L 107 83 Z",
      poseFolded: "M 95 79 L 95 99 C 95 106 107 106 107 99 L 107 79 Z",
      pinchActive: "M 95 82 C 92 66 82 57 70 57 C 65 57 65 49 71 48 C 87 45 106 58 106 82 Z",
      pinchInactive: "M 95 83 L 95 39 C 95 31 107 31 107 39 L 107 83 Z",
    },
  ];

  const PALM_PATH =
    "M 54 144 C 46 144 43 132 42 118 L 41 96 C 41 82 47 75 56 74 L 95 74 C 103 75 108 82 108 92 L 106 126 C 105 138 100 144 92 144 Z";

  /**
   * Builds an interactive SVG hand for toggling the 5-finger mask.
   * Pose gestures show active fingers extended vs folded; pinch gestures curl active fingers together.
   */
  function createHandSvg(rule, family) {
    const svg = document.createElementNS(SVG_NS, "svg");
    svg.setAttribute("viewBox", "0 0 140 160");
    svg.setAttribute("class", "hand-svg");
    svg.setAttribute("role", "group");
    svg.setAttribute("aria-label", "Interactive hand finger selector");

    const handGroup = document.createElementNS(SVG_NS, "g");
    if (rule.hand === "Left") {
      handGroup.setAttribute("transform", "translate(140 0) scale(-1 1)");
    }

    const palm = document.createElementNS(SVG_NS, "path");
    palm.setAttribute("d", PALM_PATH);
    palm.setAttribute("class", "hand-palm");
    handGroup.appendChild(palm);

    const isPinch = family === "pinch";

    FINGER_PATHS.forEach((geom, fingerIdx) => {
      const active = Boolean(rule.fingers[fingerIdx]);
      const fingerMeta = state.catalog.fingers[fingerIdx];
      const label = fingerMeta ? fingerMeta.label : `Finger ${fingerIdx + 1}`;

      const fingerGroup = document.createElementNS(SVG_NS, "g");
      const stateClass = active ? "is-active" : isPinch ? "" : "is-folded";
      fingerGroup.setAttribute("class", stateClass ? `svg-finger ${stateClass}` : "svg-finger");
      fingerGroup.setAttribute("role", "button");
      fingerGroup.setAttribute("tabindex", "0");
      fingerGroup.setAttribute("aria-label", label);
      fingerGroup.setAttribute("aria-pressed", String(active));

      const tooltip = document.createElementNS(SVG_NS, "title");
      tooltip.textContent = label;
      fingerGroup.appendChild(tooltip);

      const path = document.createElementNS(SVG_NS, "path");
      const d = isPinch
        ? active
          ? geom.pinchActive
          : geom.pinchInactive
        : active
          ? geom.poseActive
          : geom.poseFolded;
      path.setAttribute("d", d);
      path.setAttribute("class", "finger-shape");
      fingerGroup.appendChild(path);

      const toggleFinger = () => {
        rule.fingers[fingerIdx] = rule.fingers[fingerIdx] ? 0 : 1;
        render();
      };

      fingerGroup.addEventListener("click", toggleFinger);
      fingerGroup.addEventListener("keydown", (ev) => {
        if (ev.key === "Enter" || ev.key === " ") {
          ev.preventDefault();
          toggleFinger();
        }
      });

      handGroup.appendChild(fingerGroup);
    });

    const activeCount = countActiveFingers(rule.fingers);
    if (isPinch && rule.fingers[0] && activeCount >= 2) {
      const ring = document.createElementNS(SVG_NS, "circle");
      ring.setAttribute("cx", "44");
      ring.setAttribute("cy", "56");
      ring.setAttribute("r", "8");
      ring.setAttribute("class", "pinch-ring");

      const dot = document.createElementNS(SVG_NS, "circle");
      dot.setAttribute("cx", "44");
      dot.setAttribute("cy", "56");
      dot.setAttribute("r", "3");
      dot.setAttribute("class", "pinch-dot");

      handGroup.append(ring, dot);
    }

    svg.appendChild(handGroup);
    return svg;
  }

  function formatThresholdReadout(value, movementMeta, isDefault) {
    const num = Number(value);
    const suffix = isDefault ? " (default)" : "";
    if (movementMeta.kind === "wheel") {
      const deg = Math.round((num * 180) / Math.PI);
      return `${deg}\u00B0 (${num.toFixed(2)} rad)${suffix}`;
    }
    return `${num.toFixed(3)}${suffix}`;
  }

  /**
   * Builds per-binding axis movement controls: travel threshold slider
   * and an inline gradual action step input when supported by the action.
   */
  function createAxisTuningSection(rule, actionMeta, gestureMeta) {
    const movement = gestureMeta?.movement;
    if (!movement) return null;

    const hasStep = Boolean(actionMeta?.step);
    const section = document.createElement("div");
    section.className = `axis-tuning${hasStep ? " has-step" : ""}`;

    // 1. Travel (displacement / angle threshold) slider
    const travelRow = document.createElement("div");
    travelRow.className = "tuning-row";

    const currentThreshold =
      rule.threshold !== null && rule.threshold !== undefined
        ? Number(rule.threshold)
        : Number(movement.default_threshold);

    const labelRow = document.createElement("div");
    labelRow.className = "tuning-label-row";
    const travelLabel = document.createElement("span");
    travelLabel.textContent = movement.kind === "wheel" ? "Rotation" : "Travel";
    const readout = document.createElement("span");
    readout.className = "tuning-readout";
    readout.textContent = formatThresholdReadout(
      currentThreshold,
      movement,
      rule.threshold === null || rule.threshold === undefined
    );
    labelRow.append(travelLabel, readout);

    const slider = document.createElement("input");
    slider.type = "range";
    slider.className = "tuning-slider";
    slider.min = String(movement.min_threshold);
    slider.max = String(movement.max_threshold);
    slider.step = String(movement.step_threshold);
    slider.value = String(currentThreshold);

    slider.addEventListener("input", () => {
      const val = Number(slider.value);
      const isDefault = Math.abs(val - Number(movement.default_threshold)) <= 1e-6;
      rule.threshold = isDefault ? null : Number(val.toFixed(4));
      readout.textContent = formatThresholdReadout(val, movement, isDefault);
      updateHeaderState(validateDraft().globalErrors);
    });
    slider.addEventListener("change", () => render());

    const hints = document.createElement("div");
    hints.className = "tuning-scale-hints";
    const shortHint = document.createElement("span");
    shortHint.textContent = "Short";
    const longHint = document.createElement("span");
    longHint.textContent = "Long";
    hints.append(shortHint, longHint);

    travelRow.append(labelRow, slider, hints);
    section.appendChild(travelRow);

    // 2. Inline action Step (%) aligned beside the slider
    if (hasStep) {
      const stepSpec = actionMeta.step;
      const stepWrap = document.createElement("label");
      stepWrap.className = "step-control";

      const stepLabel = document.createElement("span");
      stepLabel.textContent = "Step";

      const inputWrap = document.createElement("div");
      inputWrap.className = "step-input-wrap";

      const stepInput = document.createElement("input");
      stepInput.type = "number";
      stepInput.className = "step-input";
      stepInput.min = String(stepSpec.min);
      stepInput.max = String(stepSpec.max);
      stepInput.step = "1";
      const activeStep =
        rule.step !== null && rule.step !== undefined ? rule.step : stepSpec.default;
      stepInput.value = String(activeStep);

      stepInput.addEventListener("input", () => {
        if (stepInput.value === "") {
          rule.step = null;
        } else {
          const parsed = Number(stepInput.value);
          rule.step = parsed === stepSpec.default ? null : parsed;
        }
        updateHeaderState(validateDraft().globalErrors);
      });

      stepInput.addEventListener("change", () => {
        if (stepInput.value === "") {
          rule.step = null;
        } else {
          const clamped = Math.max(
            stepSpec.min,
            Math.min(stepSpec.max, Math.round(Number(stepInput.value) || stepSpec.default))
          );
          rule.step = clamped === stepSpec.default ? null : clamped;
        }
        render();
      });

      const unitSpan = document.createElement("span");
      unitSpan.className = "step-unit";
      unitSpan.textContent = stepSpec.unit || "";

      inputWrap.append(stepInput, unitSpan);
      stepWrap.append(stepLabel, inputWrap);
      section.appendChild(stepWrap);
    }

    return section;
  }

  /**
   * Builds the DOM card for a single binding rule inside a hand column.
   * Layout: interactive SVG hand + mask on the left, Action/Gesture dropdowns and Remove on the right.
   */
  function createBindingCard(rule, idx, ruleErrs) {
    const actionMeta = actionByName(rule.action);
    const gestureMeta = gestureByName(rule.gesture);
    const kind = actionMeta ? actionMeta.kind : "single";
    const family = gestureMeta ? gestureMeta.family : "pose";

    const card = document.createElement("article");
    card.className = `binding-card is-draggable${ruleErrs.length > 0 ? " has-error" : ""}`;
    card.dataset.hand = rule.hand;
    card.addEventListener("pointerdown", (ev) => startCardDrag(ev, card, idx));

    const body = document.createElement("div");
    body.className = "card-body";

    // Left pane: interactive SVG hand with [thumb, index, middle, ring, pinky] mask underneath
    const handPane = document.createElement("div");
    handPane.className = "card-hand-pane";
    const handSvg = createHandSvg(rule, family);
    const maskCode = document.createElement("code");
    maskCode.className = "mask-code";
    maskCode.textContent = `[${rule.fingers.join(", ")}]`;
    handPane.append(handSvg, maskCode);

    // Right pane: stacked Action (with Axis/Single badge) & Gesture (with Invert button), plus Remove
    const controlsPane = document.createElement("div");
    controlsPane.className = "card-controls-pane";

    const fields = document.createElement("div");
    fields.className = "card-fields";

    const actionField = document.createElement("div");
    actionField.className = "field";
    const actionHeader = document.createElement("div");
    actionHeader.className = "field-header";
    const actionLabel = document.createElement("label");
    actionLabel.htmlFor = `action-select-${idx}`;
    actionLabel.textContent = "Action";
    const badge = document.createElement("span");
    badge.className = `kind-badge is-${kind}`;
    badge.textContent = kind === "axis" ? "Axis" : "Single";
    actionHeader.append(actionLabel, badge);

    const actionSelect = renderActionSelect(rule.action);
    actionSelect.id = `action-select-${idx}`;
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
          rule.threshold = null;
        }
      }
      if (targetKind !== "axis") {
        rule.invert = false;
        rule.threshold = null;
        rule.step = null;
      } else if (!nextAction?.step) {
        rule.step = null;
      }
      render();
    });
    actionField.append(actionHeader, actionSelect);

    const gestureField = document.createElement("div");
    gestureField.className = "field";
    const gestureHeader = document.createElement("div");
    gestureHeader.className = "field-header";
    const gestureLabel = document.createElement("label");
    gestureLabel.htmlFor = `gesture-select-${idx}`;
    gestureLabel.textContent = "Gesture";
    gestureHeader.appendChild(gestureLabel);

    if (kind === "axis") {
      const invertBtn = document.createElement("button");
      invertBtn.type = "button";
      invertBtn.className = `invert-btn${rule.invert ? " is-active" : ""}`;
      invertBtn.setAttribute("aria-pressed", String(Boolean(rule.invert)));
      invertBtn.textContent = rule.invert ? "Inverted" : "Invert";

      if (actionMeta) {
        const posDir = (gestureMeta?.positive_event?.split("_").pop() || "+").toUpperCase();
        const negDir = (gestureMeta?.negative_event?.split("_").pop() || "-").toUpperCase();
        const posTarget = rule.invert ? actionMeta.negative_label : actionMeta.positive_label;
        const negTarget = rule.invert ? actionMeta.positive_label : actionMeta.negative_label;
        const dirTooltip = `${posDir} -> ${posTarget} | ${negDir} -> ${negTarget}`;
        invertBtn.dataset.tooltip = dirTooltip;
        invertBtn.setAttribute("aria-label", `Invert direction (${dirTooltip})`);
      }

      invertBtn.addEventListener("click", () => {
        rule.invert = !rule.invert;
        render();
      });
      gestureHeader.appendChild(invertBtn);
    }

    const gestureSelect = renderGestureSelect(rule.gesture, kind);
    gestureSelect.id = `gesture-select-${idx}`;
    gestureSelect.addEventListener("change", (ev) => {
      const prevGesture = gestureByName(rule.gesture);
      rule.gesture = ev.target.value;
      const nextGesture = gestureByName(rule.gesture);
      if (prevGesture?.movement?.kind !== nextGesture?.movement?.kind) {
        rule.threshold = null;
      }
      if (nextGesture && nextGesture.family === "pinch") {
        const activeCount = countActiveFingers(rule.fingers);
        if (!rule.fingers[0] || activeCount < 2) {
          rule.fingers = [...nextGesture.default_fingers];
        }
      }
      render();
    });
    gestureField.append(gestureHeader, gestureSelect);

    fields.append(actionField, gestureField);

    if (kind === "axis") {
      const tuningSection = createAxisTuningSection(rule, actionMeta, gestureMeta);
      if (tuningSection) {
        fields.appendChild(tuningSection);
      }
    }

    const bottomRow = document.createElement("div");
    bottomRow.className = "card-bottom-row";

    const deleteBtn = document.createElement("button");
    deleteBtn.type = "button";
    deleteBtn.className = "btn btn-danger-ghost btn-remove";
    deleteBtn.textContent = "Remove";
    deleteBtn.addEventListener("click", () => {
      state.draft.splice(idx, 1);
      render();
    });
    bottomRow.appendChild(deleteBtn);

    controlsPane.append(fields, bottomRow);
    body.append(handPane, controlsPane);
    card.appendChild(body);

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
    if (targetEl && targetEl.closest("select, button, input, label, option, .svg-finger")) {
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
  function createHandColumn(handId, title, entries, perRuleErrors) {
    const column = document.createElement("section");
    column.className = "hand-column";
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
    if (!state.catalog) return;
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
        createHandColumn("Left", HAND_COLUMNS.Left, entriesByHand.Left, perRuleErrors),
        createHandColumn("Right", HAND_COLUMNS.Right, entriesByHand.Right, perRuleErrors)
      );
      els.bindingsList.append(
        splitRow,
        createHandColumn("Any", HAND_COLUMNS.Any, entriesByHand.Any, perRuleErrors)
      );
      return;
    }

    const selectedTitle = HAND_COLUMNS[state.handFilter] || state.handFilter;
    const selectedEntries = entriesByHand[state.handFilter] || [];
    els.bindingsList.appendChild(
      createHandColumn(state.handFilter, selectedTitle, selectedEntries, perRuleErrors)
    );
  }

  function addBinding(targetHand = null) {
    if (!state.catalog) return;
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
      threshold: null,
      step: null,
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
      const data = await parseJsonResponse(response);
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

  /* --------------------------------------------------------------------------
   * Camera Preview Stream & Initialization
   * ----------------------------------------------------------------------- */

  function stopPreviewStatusPoll() {
    if (previewStatusTimer) {
      clearInterval(previewStatusTimer);
      previewStatusTimer = null;
    }
  }

  function applyCameraStatus(status, message) {
    if (!state.previewAvailable || !state.previewOpen) return;
    if (status === "waiting" || status === "disabled") {
      els.previewStream.classList.add("hidden");
      els.previewStatusDot.classList.remove("is-live");
      els.previewPlaceholder.textContent =
        message || "Camera unavailable. Retrying automatically...";
      els.previewPlaceholder.classList.remove("hidden");
    } else if (status === "active") {
      if (!els.previewStream.getAttribute("src")) {
        els.previewStream.src = `/api/video?t=${Date.now()}`;
      } else if (
        els.previewStream.classList.contains("hidden") &&
        els.previewStream.complete &&
        els.previewStream.naturalWidth > 0
      ) {
        els.previewStream.classList.remove("hidden");
        els.previewPlaceholder.classList.add("hidden");
        els.previewStatusDot.classList.add("is-live");
      }
    }
  }

  async function pollCameraStatus() {
    if (!state.previewAvailable || !state.previewOpen) return;
    try {
      const response = await fetch("/api/status");
      if (!response.ok) return;
      const data = await response.json();
      if (data.ok) {
        applyCameraStatus(data.camera_status, data.camera_message);
      }
    } catch (_) {
      // Ignore transient network errors during shutdown/reload.
    }
  }

  function startPreviewStatusPoll() {
    stopPreviewStatusPoll();
    pollCameraStatus();
    previewStatusTimer = setInterval(pollCameraStatus, 2500);
  }

  function disconnectPreviewStream() {
    stopPreviewStatusPoll();
    if (previewDisconnectTimer) {
      clearTimeout(previewDisconnectTimer);
      previewDisconnectTimer = null;
    }
    els.previewStream.src = "";
    els.previewStream.removeAttribute("src");
    els.previewStream.classList.add("hidden");
    els.previewPlaceholder.classList.remove("hidden");
    els.previewStatusDot.classList.remove("is-live");
  }

  function setPreviewOpen(open, { persist = true, immediate = false } = {}) {
    const shouldOpen = Boolean(state.previewAvailable && open);
    state.previewOpen = shouldOpen;

    if (previewDisconnectTimer) {
      clearTimeout(previewDisconnectTimer);
      previewDisconnectTimer = null;
    }

    els.previewAccordion.classList.toggle("is-open", shouldOpen);
    els.previewToggleBtn.setAttribute("aria-expanded", String(shouldOpen));
    els.previewPanel.setAttribute("aria-hidden", String(!shouldOpen));
    if (state.previewAvailable) {
      els.previewToggleState.textContent = shouldOpen ? "On" : "Off";
    }

    if (shouldOpen) {
      els.previewStatusDot.classList.remove("is-live");
      els.previewPlaceholder.textContent = "Connecting to camera...";
      els.previewPlaceholder.classList.remove("hidden");
      els.previewStream.classList.add("hidden");
      // Unique query parameter prevents browsers from reusing a cached/closed multipart stream.
      els.previewStream.src = `/api/video?t=${Date.now()}`;
      startPreviewStatusPoll();
    } else if (immediate) {
      disconnectPreviewStream();
    } else {
      stopPreviewStatusPoll();
      // Wait for the collapse transition to finish before closing the MJPEG socket.
      previewDisconnectTimer = setTimeout(() => {
        previewDisconnectTimer = null;
        if (!state.previewOpen) {
          disconnectPreviewStream();
        }
      }, 220);
    }

    if (persist && state.previewAvailable) {
      try {
        localStorage.setItem(PREVIEW_STORAGE_KEY, String(shouldOpen));
      } catch (_) {
        // Ignore storage restrictions (e.g. private browsing modes).
      }
    }
  }

  async function init() {
    try {
      const response = await fetch("/api/state");
      const data = await parseJsonResponse(response);
      if (!response.ok || !data.ok) {
        throw new Error((data.errors || ["Failed to load configuration state."]).join(" "));
      }
      rebuildCatalogIndex(data.catalog);
      state.draft = deepClone(data.bindings);
      state.savedJson = JSON.stringify(data.bindings);
      state.previewAvailable = Boolean(data.preview_available);
      els.configPath.textContent = data.config_path;

      if (!state.previewAvailable) {
        els.previewToggleBtn.disabled = true;
        els.previewToggleBtn.title = "Camera preview is unavailable in --edit mode (start Aceno with --ui)";
        els.previewToggleState.textContent = "Unavailable";
        setPreviewOpen(false, { persist: false, immediate: true });
      } else {
        els.previewToggleBtn.disabled = false;
        els.previewToggleBtn.title = "Toggle live camera preview";
        let storedPref = null;
        try {
          storedPref = localStorage.getItem(PREVIEW_STORAGE_KEY);
        } catch (_) {
          storedPref = null;
        }
        const initialOpen = data.preview_default_on ? storedPref !== "false" : false;
        setPreviewOpen(initialOpen, { persist: false, immediate: true });
      }

      render();
    } catch (err) {
      els.globalErrors.classList.remove("hidden");
      els.globalErrors.textContent = `Failed to initialize UI: ${err.message}`;
    }
  }

  els.discardBtn.addEventListener("click", discardChanges);
  els.saveBtn.addEventListener("click", saveChanges);

  els.previewToggleBtn.addEventListener("click", () => {
    if (!state.previewAvailable) return;
    setPreviewOpen(!state.previewOpen);
  });

  els.previewStream.addEventListener("load", () => {
    if (!state.previewOpen) return;
    els.previewStream.classList.remove("hidden");
    els.previewPlaceholder.classList.add("hidden");
    els.previewStatusDot.classList.add("is-live");
  });

  els.previewStream.addEventListener("error", () => {
    // Ignore errors fired when we intentionally clear src to close the MJPEG socket.
    if (!state.previewOpen || !els.previewStream.getAttribute("src")) {
      return;
    }
    els.previewStream.classList.add("hidden");
    els.previewPlaceholder.textContent =
      "Camera stream disconnected. Toggle preview off and on to reconnect.";
    els.previewPlaceholder.classList.remove("hidden");
    els.previewStatusDot.classList.remove("is-live");
  });

  els.handTabs.addEventListener("click", (ev) => {
    const btn = ev.target.closest("[data-hand]");
    if (!btn) return;
    state.handFilter = btn.getAttribute("data-hand");
    els.handTabs.querySelectorAll(".tab-btn").forEach((el) => {
      el.classList.toggle("is-active", el === btn);
    });
    render();
  });

  window.addEventListener("pagehide", () => {
    disconnectPreviewStream();
  });

  window.addEventListener("beforeunload", (ev) => {
    if (isDirty()) {
      ev.preventDefault();
      ev.returnValue = "";
    }
  });

  init();
})();
