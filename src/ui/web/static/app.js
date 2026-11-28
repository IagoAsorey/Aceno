(() => {
  "use strict";

  const state = {
    catalog: null,
    savedJson: "[]",
    draft: [],
    handFilter: "All",
    saving: false,
  };

  const els = {
    configPath: document.getElementById("config-path"),
    dirtyBadge: document.getElementById("dirty-badge"),
    addBtn: document.getElementById("add-btn"),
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

  function validateDraft() {
    const perRuleErrors = new Map();
    const globalErrors = [];
    const seen = new Map();

    state.draft.forEach((rule, idx) => {
      const ruleErrs = [];
      const actionMeta = actionByName(rule.action);
      const gestureMeta = gestureByName(rule.gesture);

      if (!actionMeta) {
        ruleErrs.push(`Acción desconocida: '${rule.action}'.`);
      }
      if (!gestureMeta) {
        ruleErrs.push(`Gesto desconocido: '${rule.gesture}'.`);
      }
      if (actionMeta && gestureMeta && actionMeta.kind !== gestureMeta.kind) {
        const expected = actionMeta.kind === "axis" ? "eje" : "puntual";
        ruleErrs.push(`'${rule.action}' requiere un gesto de tipo ${expected}.`);
      }

      const sum = Array.isArray(rule.fingers)
        ? rule.fingers.reduce((acc, v) => acc + (v ? 1 : 0), 0)
        : 0;
      if (sum === 0) {
        ruleErrs.push("Selecciona al menos un dedo.");
      } else if (gestureMeta && gestureMeta.family === "pinch") {
        if (!rule.fingers[0] || sum < 2) {
          ruleErrs.push("Los gestos de pellizco requieren el Pulgar y al menos otro dedo.");
        }
      }

      const key = `${rule.hand}|${rule.gesture}|${(rule.fingers || []).join(",")}`;
      if (seen.has(key)) {
        const firstIdx = seen.get(key);
        const dupMsg = `Enlace duplicado con #${firstIdx + 1} (${rule.hand}, ${rule.gesture}, [${rule.fingers.join(", ")}]).`;
        ruleErrs.push(dupMsg);
        const prevErrs = perRuleErrors.get(firstIdx) || [];
        prevErrs.push(`Duplicado con #${idx + 1}.`);
        perRuleErrors.set(firstIdx, prevErrs);
      } else {
        seen.set(key, idx);
      }

      if (ruleErrs.length > 0) {
        perRuleErrors.set(idx, ruleErrs);
        globalErrors.push(`Enlace #${idx + 1}: ${ruleErrs[0]}`);
      }
    });

    return { perRuleErrors, globalErrors };
  }

  function renderActionSelect(selectedAction) {
    const select = document.createElement("select");
    const groups = [
      { key: "axis", title: "Acciones de eje (bidireccionales)" },
      { key: "single", title: "Acciones puntuales" },
      { key: "axis_alias", title: "Alias individuales de eje" },
      { key: "engine", title: "Motor" },
    ];

    for (const grp of groups) {
      const items = state.catalog.actions.filter((a) => a.group === grp.key);
      if (items.length === 0) continue;
      const optgroup = document.createElement("optgroup");
      optgroup.label = grp.title;
      for (const act of items) {
        const opt = document.createElement("option");
        opt.value = act.name;
        const suffix = act.parent_axis ? ` [eje: ${act.parent_axis}]` : "";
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
      opt.textContent = `${selectedAction} (desconocida)`;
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
    els.dirtyBadge.textContent = dirty ? "Cambios sin guardar" : "Guardado";
    els.dirtyBadge.className = `status-pill ${dirty ? "is-dirty" : "is-clean"}`;
    els.discardBtn.disabled = !dirty || state.saving;
    els.saveBtn.disabled = !dirty || globalErrors.length > 0 || state.saving;
    els.saveBtn.textContent = state.saving ? "Guardando..." : "Guardar";

    if (globalErrors.length > 0) {
      els.globalErrors.classList.remove("hidden");
      els.globalErrors.innerHTML =
        "<strong>Revisa antes de guardar:</strong><ul>" +
        globalErrors.map((err) => `<li>${escapeHtml(err)}</li>`).join("") +
        "</ul>";
    } else {
      els.globalErrors.classList.add("hidden");
      els.globalErrors.textContent = "";
    }
  }

  function escapeHtml(text) {
    const div = document.createElement("div");
    div.textContent = text;
    return div.innerHTML;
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

  function render() {
    const { perRuleErrors, globalErrors } = validateDraft();
    updateHandCounts();
    updateHeaderState(globalErrors);

    els.bindingsList.innerHTML = "";
    const visibleIndices = state.draft
      .map((rule, idx) => ({ rule, idx }))
      .filter(({ rule }) => state.handFilter === "All" || rule.hand === state.handFilter);

    if (visibleIndices.length === 0) {
      const empty = document.createElement("div");
      empty.className = "empty-state";
      empty.textContent =
        state.draft.length === 0
          ? "No hay enlaces configurados. Pulsa '+ Añadir enlace' para crear uno."
          : "No hay enlaces para el filtro de mano seleccionado.";
      els.bindingsList.appendChild(empty);
      return;
    }

    for (const { rule, idx } of visibleIndices) {
      const actionMeta = actionByName(rule.action);
      const kind = actionMeta ? actionMeta.kind : "single";
      const ruleErrs = perRuleErrors.get(idx) || [];

      const card = document.createElement("article");
      card.className = `binding-card${ruleErrs.length > 0 ? " has-error" : ""}`;

      // Header
      const header = document.createElement("div");
      header.className = "card-header";

      const title = document.createElement("div");
      title.className = "card-title";
      const indexSpan = document.createElement("span");
      indexSpan.textContent = `Enlace #${idx + 1}`;
      const badge = document.createElement("span");
      badge.className = `kind-badge is-${kind}`;
      badge.textContent = kind === "axis" ? "Eje" : "Puntual";
      title.append(indexSpan, badge);

      const deleteBtn = document.createElement("button");
      deleteBtn.type = "button";
      deleteBtn.className = "btn btn-danger-ghost";
      deleteBtn.textContent = "Eliminar";
      deleteBtn.addEventListener("click", () => {
        state.draft.splice(idx, 1);
        render();
      });

      header.append(title, deleteBtn);

      // Grid: hand, action, gesture
      const grid = document.createElement("div");
      grid.className = "card-grid";

      const handField = document.createElement("div");
      handField.className = "field";
      const handLabel = document.createElement("label");
      handLabel.textContent = "Mano";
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
      actionLabel.textContent = "Acción";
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
      gestureLabel.textContent = "Gesto";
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

      // Footer: fingers + invert
      const footer = document.createElement("div");
      footer.className = "card-footer";

      const fingersBlock = document.createElement("div");
      fingersBlock.className = "fingers-block";
      const fingersLabel = document.createElement("span");
      fingersLabel.className = "fingers-label";
      fingersLabel.textContent = "Dedos:";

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
        invertText.textContent = "Invertir dirección";
        invertLabel.append(checkbox, invertText);

        const dirPreview = document.createElement("span");
        dirPreview.className = "direction-preview";
        if (actionMeta) {
          const posTarget = rule.invert ? actionMeta.negative_label : actionMeta.positive_label;
          const negTarget = rule.invert ? actionMeta.positive_label : actionMeta.negative_label;
          dirPreview.textContent = `+ → ${posTarget} | - → ${negTarget}`;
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

      els.bindingsList.appendChild(card);
    }
  }

  function addBinding() {
    const defaultHand = state.handFilter === "All" ? "Right" : state.handFilter;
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
        const msg = (data.errors || ["Error al guardar la configuración."]).join(" ");
        showToast(msg, "error");
        return;
      }
      state.draft = deepClone(data.bindings);
      state.savedJson = JSON.stringify(data.bindings);
      showToast(`Guardado y aplicado (${data.saved_count} enlaces).`, "ok");
    } catch (err) {
      showToast(`Error de red: ${err.message}`, "error");
    } finally {
      state.saving = false;
      render();
    }
  }

  function discardChanges() {
    if (!isDirty()) return;
    state.draft = JSON.parse(state.savedJson);
    showToast("Cambios descartados.", "ok");
    render();
  }

  async function init() {
    try {
      const response = await fetch("/api/state");
      const data = await response.json();
      if (!response.ok || !data.ok) {
        throw new Error((data.errors || ["No se pudo cargar el estado."]).join(" "));
      }
      state.catalog = data.catalog;
      state.draft = deepClone(data.bindings);
      state.savedJson = JSON.stringify(data.bindings);
      els.configPath.textContent = data.config_path;
      render();
    } catch (err) {
      els.globalErrors.classList.remove("hidden");
      els.globalErrors.textContent = `Error inicializando la interfaz: ${err.message}`;
    }
  }

  els.addBtn.addEventListener("click", addBinding);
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
