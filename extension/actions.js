/* Self-contained MAIN-world page actions for chrome.scripting.executeScript. */
var PAGE_ACTIONS = (globalThis.PAGE_ACTIONS = {
  is_logged_in: function () {
    const btns = Array.from(document.querySelectorAll("a, button"));
    const hasSignIn = btns.some((el) => {
      const t = (el.innerText || "").trim();
      return t === "Sign in" || t === "登录" || t === "登入";
    });
    const hasEditor = !!document.querySelector(
      '[data-test-id="prompt-input"][contenteditable="true"], rich-textarea [contenteditable="true"], div.ql-editor[contenteditable="true"], [role="textbox"][contenteditable="true"], textarea'
    );
    return !hasSignIn || hasEditor;
  },

  _response_selector: function () {
    return 'model-response, [data-test-id="model-response"], [data-testid="model-response"]';
  },

  _user_query_selector: function () {
    return 'user-query, [data-test-id="user-query"], [data-testid="user-query"]';
  },

  _query_responses: function () {
    return Array.from(document.querySelectorAll(PAGE_ACTIONS._response_selector()));
  },

  _query_user_queries: function () {
    return Array.from(document.querySelectorAll(PAGE_ACTIONS._user_query_selector()));
  },

  _in_menu_container: function (el) {
    return !!(el && el.closest && (el.closest(".cdk-overlay-pane") || el.closest("[data-base-ui-portal]")));
  },

  _model_button_selectors: function () {
    return [
      'button[data-test-id="bard-mode-menu-button"]',
      "bard-mode-switcher button",
      '[data-test-id="model-selector-button"]',
      'button[aria-label*="model" i]',
      'button[aria-label*="mode" i]',
      'button[aria-label*="模型"]',
      'button[aria-label*="模式"]',
    ];
  },

  _svg_block_selector: function () {
    return 'svg-code-block, genui-sandbox, [data-testid="svg-code-block"], [data-test-id="svg-code-block"]';
  },

  _gen_img_selector: function () {
    return 'generated-image, single-image, .generated-image, [data-testid="image-media-container"], [data-test-id="image-media-container"]';
  },

  _is_model_token: function (raw) {
    const s = String(raw || "").trim();
    if (!s) return false;
    return /^[A-Za-z][A-Za-z0-9.+-]{0,24}$/.test(s)
      || /^Gemini\s+\S+/i.test(s)
      || /^(自動|自动|Auto)$/i.test(s)
      || /^[\u4e00-\u9fff]{1,2}$/.test(s);
  },

  _model_label: function (line) {
    const text = (line || "")
      .replace(/\s+/g, " ")
      .replace(/\s*(keyboard_arrow_down|arrow_drop_down|expand_more)\s*$/i, "")
      .trim();
    // Unwrap optional "Gemini" prefix and effort suffix without hardcoding model codenames.
    const m = text.match(/^(?:Gemini\s*[·:：]?\s*)?([A-Za-z][A-Za-z0-9.+-]*|[\u4e00-\u9fff]{1,2})(?:(?:\s*[·:：]?\s*(低|中等|中|高))|(?:\s*[·:：]\s*|\s+)(Low|Medium|High))?$/i);
    if (m && m[1]) {
      return { name: m[1], thinking: m[2] || m[3] || "" };
    }
    return { name: text, thinking: "" };
  },

  _parse_menu_title_desc: function (lines) {
    const filtered = (lines || []).filter((x) => x && !/^(全新|new)$/i.test(x));
    const list = filtered.length ? filtered : (lines || []);
    if (!list.length) return { name: "", desc: "" };
    const first = PAGE_ACTIONS._model_label(list[0]).name;
    if (list.length >= 2 && !PAGE_ACTIONS._is_model_token(first)) {
      const last = PAGE_ACTIONS._model_label(list[list.length - 1]).name;
      if (PAGE_ACTIONS._is_model_token(last)) {
        return { name: last, desc: list.slice(0, -1).join(" ") };
      }
    }
    return { name: first, desc: list.slice(1).join(" ") };
  },

  _read_model_button: function () {
    let button = null;
    for (const s of PAGE_ACTIONS._model_button_selectors()) {
      for (const el of document.querySelectorAll(s)) {
        const r = el.getBoundingClientRect();
        if (r.width <= 0 || r.height <= 0 || el.closest('[aria-hidden="true"]')) continue;
        button = { x: Math.round(r.left + r.width / 2), y: Math.round(r.top + r.height / 2) };
        const rawLines = (el.innerText || "")
          .split("\n")
          .map((x) => x.replace(/\s*(keyboard_arrow_down|arrow_drop_down|expand_more)\s*$/i, "").trim())
          .filter((x) => x && !/^(keyboard_arrow_down|arrow_drop_down|expand_more)$/i.test(x));
        if (!rawLines.length) {
          const aria = el.getAttribute && el.getAttribute("aria-label") || "";
          const am = aria.match(/(?:所選模型|所选模型|selected model|current model)\s*[:：]\s*(.+)$/i);
          if (am && am[1]) rawLines.push(am[1].trim());
        }
        if (!rawLines.length) continue;
        const lines = rawLines.slice();
        if (/^Gemini$/i.test(lines[0]) && PAGE_ACTIONS._is_model_token(PAGE_ACTIONS._model_label(lines[1]).name)) {
          lines.shift();
        }
        const label = PAGE_ACTIONS._model_label(lines[0]);
        const thinking = label.thinking || (/^(低|中等|中|高|Low|Medium|High)$/i.test(lines[1] || "") ? lines[1] : "");
        return { ...label, thinking, button };
      }
    }
    return { name: "", thinking: "", button };
  },

  read_current_model: function () {
    return PAGE_ACTIONS._read_model_button().name;
  },

  is_generating: function () {
    const els = document.querySelectorAll(
      'button[aria-label*="Stop" i], button[aria-label*="停止"], button[data-test-id*="stop" i], button.stop-button, mat-icon[fonticon="stop"], .stop-icon'
    );
    for (const el of els) {
      if (el.disabled || el.getAttribute("aria-disabled") === "true" || el.closest('[aria-hidden="true"]')) continue;
      const rect = el.getBoundingClientRect();
      const style = window.getComputedStyle(el);
      if (rect.width > 0 && rect.height > 0 && style.visibility !== "hidden" && style.display !== "none" && style.opacity !== "0") {
        return true;
      }
    }
    const mrs = PAGE_ACTIONS._query_responses();
    if (mrs.length > 0) {
      const lastMr = mrs[mrs.length - 1];
      const turnStatus = lastMr.getAttribute && String(lastMr.getAttribute("data-turn-status") || "").trim();
      if (turnStatus && !/^(settled|complete|completed|done|error|failed|stopped|cancelled|canceled|aborted)$/i.test(turnStatus)) {
        return true;
      }
      const genBox = lastMr.querySelector(PAGE_ACTIONS._gen_img_selector());
      if (genBox) {
        const im = genBox.querySelector("img");
        if (!im || !im.complete || (im.naturalWidth || 0) < 40) return true;
      }
      for (const sp of lastMr.querySelectorAll('mat-progress-spinner, [role="progressbar"], [aria-busy="true"]')) {
        const sr = sp.getBoundingClientRect();
        if (sr.width > 0 && sr.height > 0) return true;
      }
    }
    return false;
  },

  _is_btn_disabled: function (btn) {
    if (!btn) return true;
    const cls = String(btn.className || "");
    return !!btn.disabled || btn.getAttribute("aria-disabled") === "true" || /\b(disabled|mat-mdc-button-disabled)\b/i.test(cls);
  },

  _is_feedback_btn: function (btn) {
    const label = ((btn.getAttribute("aria-label") || "") + " " + (btn.innerText || "")).toLowerCase();
    return /feedback|意見回饋|意见反馈|反馈/.test(label);
  },

  _query_input_roots: function () {
    const roots = Array.from(document.querySelectorAll("input-area-v2, .input-area-container, .bottom-container"));
    if (roots.length) return roots;
    const ed = PAGE_ACTIONS._find_editor();
    const form = ed && ed.closest ? ed.closest("form") : null;
    if (form) return [form];
    return [document];
  },

  is_upload_busy: function () {
    const progSels = [
      "uploader mat-progress-spinner",
      'uploader [role="progressbar"]',
      "uploader-file-preview mat-progress-spinner",
      'uploader-file-preview [role="progressbar"]',
      "file-preview mat-progress-spinner",
      'file-preview [role="progressbar"]',
      "input-area-v2 mat-progress-spinner",
      'input-area-v2 [role="progressbar"]',
      'input-area-v2 [aria-label*="Uploading" i]',
      'input-area-v2 [aria-label*="Processing" i]',
      'input-area-v2 [aria-label*="上傳中"]',
      'input-area-v2 [aria-label*="上传中"]',
      ".file-preview-container mat-progress-spinner",
      '.file-preview-container [role="progressbar"]',
    ].join(", ");
    for (const root of PAGE_ACTIONS._query_input_roots()) {
      for (const el of root.querySelectorAll('mat-progress-spinner, [role="progressbar"], [aria-label*="Uploading" i], [aria-label*="Processing" i], [aria-label*="上傳中"], [aria-label*="上传中"]')) {
        const r = el.getBoundingClientRect();
        if (r.width > 0 && r.height > 0) return true;
      }
    }
    for (const el of document.querySelectorAll(progSels)) {
      const r = el.getBoundingClientRect();
      if (r.width > 0 && r.height > 0) return true;
    }
    const sendSels = [
      'button[data-test-id="send-button"]',
      "button.send-button",
      'button[aria-label*="Send" i]',
      'button[aria-label*="Submit" i]',
      'button[aria-label*="发送"]',
      'button[aria-label*="發送"]',
      'button[aria-label*="傳送"]',
      'button[aria-label*="传送"]',
      'button[aria-label*="送出"]',
      'button[aria-label*="提交"]',
    ].join(", ");
    for (const root of PAGE_ACTIONS._query_input_roots()) {
      for (const btn of root.querySelectorAll(sendSels)) {
        if (PAGE_ACTIONS._is_feedback_btn(btn)) continue;
        const r = btn.getBoundingClientRect();
        if (r.width <= 0 || r.height <= 0) continue;
        if (PAGE_ACTIONS._is_btn_disabled(btn)) return true;
      }
      for (const icon of root.querySelectorAll('mat-icon[fonticon="send"], mat-icon[data-mat-icon-name="send"]')) {
        const btn = icon.closest("button");
        if (!btn || PAGE_ACTIONS._is_feedback_btn(btn)) continue;
        const r = btn.getBoundingClientRect();
        if (r.width <= 0 || r.height <= 0) continue;
        if (PAGE_ACTIONS._is_btn_disabled(btn)) return true;
      }
    }
    const ed = PAGE_ACTIONS._find_editor();
    if (ed && (ed.innerText || "").trim() && !PAGE_ACTIONS._find_send_button()) {
      return true;
    }
    return false;
  },

  get_upload_state: function () {
    let previewCount = 0;
    const seen = new Set();
    for (const root of PAGE_ACTIONS._query_input_roots()) {
      for (const p of root.querySelectorAll('uploader-file-preview, file-preview, .file-preview-container, [data-test-id*="file-preview"]')) {
        if (seen.has(p)) continue;
        seen.add(p);
        const r = p.getBoundingClientRect();
        if (r.width > 0 && r.height > 0) previewCount += 1;
      }
    }
    return {
      busy: PAGE_ACTIONS.is_upload_busy(),
      preview_count: previewCount,
    };
  },

  has_overlay_now: function () {
    for (const el of document.querySelectorAll('.cdk-overlay-backdrop, .cdk-overlay-pane dialog, .cdk-overlay-pane [role="dialog"], [data-base-ui-portal] dialog, [data-base-ui-portal] [role="dialog"]')) {
      const r = el.getBoundingClientRect();
      const cs = window.getComputedStyle(el);
      if (r.width > 0 && r.height > 0 && cs.visibility !== "hidden" && cs.display !== "none" && cs.pointerEvents !== "none") {
        return true;
      }
    }
    return false;
  },

  dismiss_overlay_step: function (clickFallback) {
    if (!PAGE_ACTIONS.has_overlay_now()) return { done: true, clicked: false };
    document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", code: "Escape", keyCode: 27, bubbles: true }));
    if (!clickFallback) return { done: !PAGE_ACTIONS.has_overlay_now(), clicked: false };
    let clicked = false;
    const pane = document.querySelector('.cdk-overlay-pane, [data-base-ui-portal] [role="dialog"], [data-base-ui-portal] dialog');
    if (pane) {
      for (const b of pane.querySelectorAll("button")) {
        const r = b.getBoundingClientRect();
        if (r.width <= 0 || r.height <= 0) continue;
        const label = ((b.getAttribute("aria-label") || "") + " " + (b.innerText || "")).toLowerCase();
        if (/close|dismiss|cancel|not now|no thanks|got it|關閉|关闭|取消|知道了|暫時不要|暂时不要/.test(label)) {
          b.click();
          clicked = true;
          break;
        }
      }
    }
    if (!clicked) {
      for (const bd of document.querySelectorAll(".cdk-overlay-backdrop")) {
        const r = bd.getBoundingClientRect();
        if (r.width > 0 && r.height > 0) {
          bd.click();
          clicked = true;
          break;
        }
      }
    }
    return { done: !PAGE_ACTIONS.has_overlay_now(), clicked };
  },

  dismiss_overlays: async function () {
    for (let i = 0; i < 3; i++) {
      if (!PAGE_ACTIONS.has_overlay_now()) return true;
      PAGE_ACTIONS.dismiss_overlay_step(false);
      await new Promise((r) => setTimeout(r, 180));
      const step = PAGE_ACTIONS.dismiss_overlay_step(true);
      if (step.clicked) await new Promise((r) => setTimeout(r, 200));
    }
    return true;
  },

  collect_model_menu_items: function () {
    const norm = (s) => String(s || "").replace(/\s+/g, " ").trim();
    const cleanLines = (raw) =>
      String(raw || "")
        .split("\n")
        .map((x) => norm(x))
        .filter((x) => x && !/^(check|check_small|check_circle|done|radio_button_checked|lock|lock_outline|chevron_right|arrow_right|keyboard_arrow_right|keyboard_arrow_down|arrow_drop_down|expand_more)$/i.test(x));
    const isSelectedNode = (n) => {
      const ariaChecked = n.getAttribute("aria-checked") === "true" || n.getAttribute("aria-selected") === "true";
      const cls = (n.className || "") + " " + (n.getAttribute("class") || "");
      const icons = Array.from(n.querySelectorAll('mat-icon, [class*="icon"], [aria-hidden="true"]'));
      const iconTextCheck = icons.some((ic) => /^(check|check_small|check_circle|done|radio_button_checked)$/i.test((ic.textContent || "").trim()));
      return ariaChecked || /\b(selected|active|is-selected|mdc-list-item--selected)\b/i.test(cls)
        || !!n.querySelector('[fonticon="check"], [fonticon="check_circle"], [data-mat-icon-name="check"], .check-icon, .selected-icon')
        || iconTextCheck;
    };
    const hasLockMarker = (n) => {
      const ariaDesc = (n.getAttribute && n.getAttribute("aria-description")) || "";
      const tid = (n.getAttribute && (n.getAttribute("data-test-id") || n.getAttribute("data-testid"))) || "";
      const icons = Array.from(n.querySelectorAll('mat-icon, [class*="icon"], [aria-hidden="true"]'));
      const iconLock = icons.some((ic) => /^(lock|lock_outline)$/i.test((ic.textContent || "").trim()));
      return !!n.querySelector('[fonticon="lock"], [fonticon="lock_outline"], [data-mat-icon-name="lock"], .lock-icon')
        || iconLock
        || /locked|upgrade to unlock|已鎖定|已锁定|升級以解鎖|升级以解锁/i.test(ariaDesc)
        || /(^|[-_])upsell/i.test(tid);
    };
    const isDisabledNode = (n, txt) => {
      const ariaDisabled = n.getAttribute("aria-disabled") === "true" || n.hasAttribute("disabled") || !!n.disabled;
      const cls = (n.className || "") + " " + (n.getAttribute("class") || "");
      const hasDisabledCls = /\b(disabled|is-disabled|locked|unavailable|mat-mdc-menu-item-disabled|mdc-list-item--disabled)\b/i.test(cls);
      return ariaDisabled || hasDisabledCls || hasLockMarker(n) || /(不可用|已锁定|已鎖定|暂不可用|暫不可用|需升级|需升級|Locked|Unavailable)/i.test(txt);
    };
    const parseThinkingLabel = (name, desc) => {
      const m = name.match(/^(低|中等|中|高|Low|Medium|High)\s+(.+)$/i);
      if (m && !desc) {
        return { name: m[1], desc: m[2] };
      }
      return { name, desc };
    };

    const current = PAGE_ACTIONS._read_model_button();
    const cur = current.name || "Gemini";
    const out = [];
    const nodes = Array.from(document.querySelectorAll(
      '[role="menuitem"], [role="menuitemradio"], .mat-mdc-menu-item, button.bard-mode-list-button, [role="option"]'
    )).filter((n) => PAGE_ACTIONS._in_menu_container(n));
    let triggerThinking = "";
    for (const n of nodes) {
      const txt = (n.innerText || n.textContent || "").trim();
      if (!txt) continue;
      const lines = cleanLines(txt);
      const parsedTitle = PAGE_ACTIONS._parse_menu_title_desc(lines);
      let name = parsedTitle.name;
      let desc = parsedTitle.desc;
      if (!name) continue;
      const fullClean = lines.join(" ");
      const headerMatch = fullClean.match(/^(思考程度|思考深度|Thinking|Reasoning)(?:\s+(低|中等|中|高|Low|Medium|High))?$/i);
      if (headerMatch) {
        name = headerMatch[1];
        if (headerMatch[2] && !triggerThinking) triggerThinking = headerMatch[2];
        if (!out.some((x) => x.kind === "header" && x.name === name)) {
          out.push({ name, desc: "", is_header: true, kind: "header", selected: false, disabled: false, locked: false });
        }
        continue;
      }
      const isThinkingItem = /^(低|中|中等|高|Low|Medium|High)(\s|$)/i.test(name);
      if (isThinkingItem) {
        const parsed = parseThinkingLabel(name, desc);
        name = parsed.name;
        desc = parsed.desc;
      }
      if (out.some((x) => x.name === name && x.kind === (isThinkingItem ? "thinking" : "model"))) continue;
      const disabled = isDisabledNode(n, txt);
      const selected = disabled ? false : isSelectedNode(n);
      out.push({
        name,
        desc,
        is_header: false,
        kind: isThinkingItem ? "thinking" : "model",
        selected,
        disabled,
        locked: hasLockMarker(n) || disabled,
      });
    }
    const thinkingItems = out.filter((x) => x.kind === "thinking");
    const thinkingSel = thinkingItems.find((x) => x.selected)?.name || triggerThinking || current.thinking;
    return {
      ok: true,
      current: cur,
      thinking: thinkingSel,
      thinking_count: thinkingItems.length,
      models: out.length ? out : [{ name: cur, desc: "当前模型", selected: true, kind: "model", disabled: false, locked: false }],
    };
  },

  list_models: async function () {
    const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
    const isMenuOpen = () => {
      for (const el of document.querySelectorAll(
        'button.bard-mode-list-button, [role="menuitem"], [role="menuitemradio"], [role="option"]'
      )) {
        if (!PAGE_ACTIONS._in_menu_container(el)) continue;
        const r = el.getBoundingClientRect();
        if (r.width > 0 && r.height > 0) return true;
      }
      return false;
    };
    const openMenu = async () => {
      if (isMenuOpen()) return true;
      for (const s of PAGE_ACTIONS._model_button_selectors()) {
        for (const el of document.querySelectorAll(s)) {
          const r = el.getBoundingClientRect();
          if (r.width > 0 && r.height > 0) {
            el.click();
            for (let j = 0; j < 12; j++) {
              if (isMenuOpen()) return true;
              await sleep(100);
            }
          }
        }
      }
      return false;
    };

    const current = PAGE_ACTIONS._read_model_button();
    const cur = current.name || "Gemini";
    if (!(await openMenu())) {
      return { ok: true, current: cur, thinking: current.thinking, models: [{ name: cur, desc: "当前模型", selected: true, kind: "model" }] };
    }
    try {
      let res = PAGE_ACTIONS.collect_model_menu_items();
      if (res.thinking_count === 0) {
        const st = PAGE_ACTIONS.inspect_model_menu([]);
        if (st && st.thinking_trigger && Number.isFinite(st.thinking_trigger.index)) {
          PAGE_ACTIONS.click_model_menu_item(st.thinking_trigger.index);
          for (let j = 0; j < 8; j++) {
            await sleep(100);
            res = PAGE_ACTIONS.collect_model_menu_items();
            if (res.thinking_count > 0) break;
          }
        }
      }
      return { ok: true, current: res.current, thinking: res.thinking, models: res.models };
    } finally {
      document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", code: "Escape", keyCode: 27, bubbles: true }));
    }
  },
  inspect_model_menu: function (targets) {
    const norm = (s) => (s || "").replace(/\s+/g, " ").trim();
    const menuSelector = '[role="menuitem"], [role="menuitemradio"], .mat-mdc-menu-item, button.bard-mode-list-button, [role="option"]';
    const extractEffortKey = (s) => {
      const t = norm(s);
      if (!t) return "";
      if (/^(低|快速高效|low)(\s|[·(（]|$)/i.test(t)) return "low";
      if (/^(中等|中|適中|适中|medium)(\s|[·(（]|$)/i.test(t)) return "medium";
      if (/^(高|詳盡|详尽|high)(\s|[·(（]|$)/i.test(t)) return "high";
      return "";
    };
    const isDisabledNode = (n) => {
      const cls = (n.className || "") + " " + (n.getAttribute("class") || "");
      const ariaDesc = (n.getAttribute && n.getAttribute("aria-description")) || "";
      const tid = (n.getAttribute && (n.getAttribute("data-test-id") || n.getAttribute("data-testid"))) || "";
      const icons = Array.from(n.querySelectorAll('mat-icon, [class*="icon"], [aria-hidden="true"]'));
      const iconLock = icons.some((ic) => /^(lock|lock_outline)$/i.test((ic.textContent || "").trim()));
      return !!n.querySelector('[fonticon="lock"], [fonticon="lock_outline"], [data-mat-icon-name="lock"]')
        || iconLock
        || /locked|upgrade to unlock|已鎖定|已锁定|升級以解鎖|升级以解锁/i.test(ariaDesc)
        || /(^|[-_])upsell/i.test(tid)
        || !!n.disabled || n.hasAttribute("disabled") || n.getAttribute("aria-disabled") === "true"
        || /\b(disabled|is-disabled|locked|unavailable|mat-mdc-menu-item-disabled|mdc-list-item--disabled)\b/i.test(cls);
    };
    const isSelectedNode = (n) => {
      const ariaChecked = n.getAttribute("aria-checked") === "true" || n.getAttribute("aria-selected") === "true";
      const cls = (n.className || "") + " " + (n.getAttribute("class") || "");
      const icons = Array.from(n.querySelectorAll('mat-icon, [class*="icon"], [aria-hidden="true"]'));
      const iconTextCheck = icons.some((ic) => /^(check|check_small|check_circle|done|radio_button_checked)$/i.test((ic.textContent || "").trim()));
      return ariaChecked || /\b(selected|active|is-selected|mdc-list-item--selected)\b/i.test(cls)
        || !!n.querySelector('[fonticon="check"], [fonticon="check_circle"], [data-mat-icon-name="check"], .check-icon, .selected-icon')
        || iconTextCheck;
    };
    const cleanLines = (raw) =>
      String(raw || "")
        .split("\n")
        .map((x) => norm(x))
        .filter((x) => x && !/^(check|check_small|check_circle|done|radio_button_checked|lock|lock_outline|chevron_right|arrow_right|keyboard_arrow_right|keyboard_arrow_down|arrow_drop_down|expand_more)$/i.test(x));

    const { name: cur, button, thinking: buttonThinking } = PAGE_ACTIONS._read_model_button();

    const allOverlayNodes = Array.from(document.querySelectorAll(menuSelector)).filter(
      (el) => PAGE_ACTIONS._in_menu_container(el)
    );
    const overlayNodes = allOverlayNodes.filter((el) => {
      const r = el.getBoundingClientRect();
      return r.width > 0 && r.height > 0;
    });
    const menuOpen = overlayNodes.length > 0;
    let thinking = "";
    let thinkingKey = "";
    for (const n of allOverlayNodes) {
      const lines = cleanLines(n.innerText || "");
      const full = lines.join(" ");
      const headerMatch = full.match(/^(思考程度|思考深度|Thinking|Reasoning)(?:\s+(低|中等|中|高|Low|Medium|High))?$/i);
      if (headerMatch) continue;
      const line0 = lines[0] || "";
      const ek = extractEffortKey(line0) || extractEffortKey(full);
      if (ek && isSelectedNode(n)) {
        thinking = line0.split(/\s+/)[0] || "";
        thinkingKey = ek;
        break;
      }
    }

    let thinkingTrigger = null;
    for (let idx = 0; idx < overlayNodes.length; idx++) {
      const n = overlayNodes[idx];
      const lines = cleanLines(n.innerText || "");
      const full = lines.join(" ");
      const headerMatch = full.match(/^(思考程度|思考深度|Thinking|Reasoning)(?:\s+(低|中等|中|高|Low|Medium|High))?$/i);
      if (headerMatch) {
        if (!thinkingKey && headerMatch[2]) {
          thinking = headerMatch[2];
          thinkingKey = extractEffortKey(headerMatch[2]);
        }
        const r = n.getBoundingClientRect();
        const hp = n.getAttribute("aria-haspopup");
        thinkingTrigger = {
          x: Math.round(r.left + r.width / 2),
          y: Math.round(r.top + r.height / 2),
          expanded: n.getAttribute("aria-expanded") === "true",
          hasPopup: hp === "true" || hp === "menu",
          index: idx,
        };
        break;
      }
    }

    if (!thinkingKey) {
      thinking = buttonThinking;
      thinkingKey = extractEffortKey(thinking);
    }

    const list = Array.isArray(targets) ? targets : targets ? [targets] : [];
    const targetEffortKey = list.map((t) => extractEffortKey(t)).find(Boolean) || "";
    const targetIsEffort = !!targetEffortKey;
    let match = null;
    let fallback = null;
    let needsExpand = false;

    if (menuOpen && list.length > 0) {
      for (const target of list) {
        const tNorm = norm(target);
        if (!tNorm) continue;
        const tLower = tNorm.toLowerCase();
        const tHead = tLower.split(" ")[0];
        const tEffort = extractEffortKey(tNorm);
        const isAsciiWord = /^[a-z0-9]+$/i.test(tLower);

        for (let idx = 0; idx < overlayNodes.length; idx++) {
          const n = overlayNodes[idx];
          const raw = n.innerText || "";
          const lines = cleanLines(raw);
          if (!lines.length) continue;
          const parsedTitle = PAGE_ACTIONS._parse_menu_title_desc(lines);
          const firstLine = parsedTitle.name;
          const restLine = parsedTitle.desc;
          const full = lines.join(" ");
          const firstLower = firstLine.toLowerCase();
          const restLower = restLine.toLowerCase();
          const fullLower = full.toLowerCase();
          const isHeader = /^(思考程度|思考深度|Thinking|Reasoning)(?:\s+(低|中等|中|高|Low|Medium|High))?$/i.test(full);
          if (isHeader) continue;

          const nodeEffort = extractEffortKey(firstLine) || extractEffortKey(full);
          const rect = n.getBoundingClientRect();
          const makeHit = (status) => ({
            status,
            matched: tNorm,
            label: nodeEffort ? (firstLine.split(/\s+/)[0] || tNorm.split(/\s+/)[0]) : firstLine,
            effort_key: nodeEffort,
            x: Math.round(rect.left + rect.width / 2),
            y: Math.round(rect.top + rect.height / 2),
            index: idx,
            visible: true,
          });

          if (tEffort) {
            if (nodeEffort === tEffort) {
              if (isDisabledNode(n)) { match = makeHit("disabled"); break; }
              if (isSelectedNode(n)) { match = makeHit("already"); break; }
              match = makeHit("ok");
              break;
            }
            continue;
          }

          if (nodeEffort) continue;
          const words = raw.toLowerCase().split(/[^a-z0-9]+/).filter(Boolean);
          const exact = firstLower === tLower;
          if (exact) {
            if (isDisabledNode(n)) { match = makeHit("disabled"); break; }
            match = makeHit("ok");
            break;
          }
          // Don't select a different model because its description mentions a codename.
          const tokenTarget = /^[A-Za-z][A-Za-z0-9.+-]*$/i.test(tNorm);
          if (!fallback && !tokenTarget && (restLower === tLower || fullLower === tLower ||
              (isAsciiWord && words.includes(tLower)) || firstLower.startsWith(tHead) || fullLower.includes(tLower))) {
            fallback = makeHit(isDisabledNode(n) ? "disabled" : "ok");
          }
        }
        if (match) break;

        if (tEffort && !match) {
          for (const n of allOverlayNodes) {
            const lines = cleanLines(n.innerText || "");
            if (!lines.length) continue;
            const firstLine = lines[0];
            const nodeEffort = extractEffortKey(firstLine) || extractEffortKey(lines.join(" "));
            if (nodeEffort === tEffort) {
              const label = firstLine.split(/\s+/)[0] || tNorm.split(/\s+/)[0];
              if (isDisabledNode(n)) {
                match = { status: "disabled", matched: tNorm, label, effort_key: nodeEffort, visible: false };
              } else if (isSelectedNode(n)) {
                match = { status: "already", matched: tNorm, label, effort_key: nodeEffort, visible: false };
              } else {
                needsExpand = true;
              }
              break;
            }
          }
          if (match || needsExpand) break;
        }
      }
      if (!match && fallback) match = fallback;
    }

    return {
      current: cur,
      menu_open: menuOpen,
      button,
      thinking,
      thinking_key: thinkingKey,
      thinking_trigger: thinkingTrigger,
      needs_expand: needsExpand,
      item_count: overlayNodes.length,
      target_is_effort: targetIsEffort,
      target_effort_key: targetEffortKey,
      match,
      target_current: targetIsEffort ? thinkingKey === targetEffortKey :
        !!cur && list.some((t) => norm(t).toLowerCase() === cur.toLowerCase()),
    };
  },

  click_model_menu_button: function () {
    for (const s of PAGE_ACTIONS._model_button_selectors()) {
      for (const el of document.querySelectorAll(s)) {
        const r = el.getBoundingClientRect();
        if (r.width > 0 && r.height > 0) {
          el.click();
          return true;
        }
      }
    }
    return false;
  },

  click_model_menu_item: function (idx) {
    const menuSelector = '[role="menuitem"], [role="menuitemradio"], .mat-mdc-menu-item, button.bard-mode-list-button, [role="option"]';
    const overlayNodes = Array.from(document.querySelectorAll(menuSelector)).filter((el) => {
      const r = el.getBoundingClientRect();
      return r.width > 0 && r.height > 0 && PAGE_ACTIONS._in_menu_container(el);
    });
    const node = overlayNodes[idx];
    if (!node) return false;
    node.click();
    return true;
  },

  switch_menu_targets: async function (targets) {
    const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
    const openMenu = async () => {
      const st = globalThis.PAGE_ACTIONS.inspect_model_menu(targets);
      if (st.menu_open) return true;
      if (!globalThis.PAGE_ACTIONS.click_model_menu_button()) return false;
      for (let j = 0; j < 12; j++) {
        if (globalThis.PAGE_ACTIONS.inspect_model_menu(targets).menu_open) return true;
        await sleep(100);
      }
      return false;
    };

    const initial = PAGE_ACTIONS.inspect_model_menu(targets);
    if (!initial.menu_open && initial.target_current) {
      return { ok: true, current: initial.current, thinking: initial.thinking };
    }
    let opened = await openMenu();
    const deadline = Date.now() + 12000;
    while (!opened && Date.now() < deadline) {
      await sleep(400);
      opened = await openMenu();
    }
    if (!opened) return { ok: false, error: "未找到页面上的模型切换按钮", menu_failed: true };

    let state = null;
    try {
      for (let attempt = 0; attempt < 5; attempt++) {
        await sleep(attempt === 0 ? 180 : 220);
        if (!globalThis.PAGE_ACTIONS.inspect_model_menu(targets).menu_open && !(await openMenu())) continue;
        state = globalThis.PAGE_ACTIONS.inspect_model_menu(targets);
        if (state.match) break;
        if (state.item_count > 0 && attempt >= 1 && state.menu_open) break;
      }
      if (!state || !state.match) {
        if (!state || !state.item_count) return { ok: false, error: "未找到页面上的模型切换按钮", menu_failed: true };
        return { ok: false, error: `未找到模型: ${targets[0]}`, current: state.current, thinking: state.thinking };
      }
      if (state.match.status === "disabled") {
        return { ok: false, error: `模型 ${state.match.matched || targets[0]} 当前不可用或已锁定`, current: state.current, thinking: state.thinking };
      }
      if (state.match.status === "already") {
        return { ok: true, current: state.current, thinking: state.thinking || state.match.label };
      }
      globalThis.PAGE_ACTIONS.click_model_menu_item(state.match.index);
      await sleep(250);
      let after = globalThis.PAGE_ACTIONS.inspect_model_menu(targets);
      if (state.target_is_effort) {
        if (!after.menu_open && (await openMenu())) {
          await sleep(150);
          after = globalThis.PAGE_ACTIONS.inspect_model_menu(targets);
        }
        if (after.thinking_key !== state.target_effort_key) {
          return {
            ok: false,
            error: `切换推理强度未生效（页面仍为 ${after.thinking || "原档位"}）`,
            current: after.current,
            thinking: after.thinking,
          };
        }
        return { ok: true, current: after.current, thinking: after.thinking || state.match.label };
      }
      return { ok: true, current: after.current, thinking: after.thinking || state.thinking };
    } finally {
      if (globalThis.PAGE_ACTIONS.inspect_model_menu(targets).menu_open) {
        document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", code: "Escape", keyCode: 27, bubbles: true }));
      }
    }
  },

  get_usage_raw: async function (prefix) {
    const wiz = window.WIZ_global_data || {};
    const at = wiz.SNlM0e || "";
    const bl = wiz.cfb2h || "";
    const sid = wiz.FdrFJe || "";
    if (!at) return { ok: false, error: "未获取到会话令牌" };
    const params = new URLSearchParams({
      rpcids: "jSf9Qc",
      "source-path": prefix + "/usage",
      hl: document.documentElement.lang || "zh-TW",
      rt: "c",
    });
    if (bl) params.set("bl", bl);
    if (sid) params.set("f.sid", sid);
    const body = new URLSearchParams({
      "f.req": JSON.stringify([[["jSf9Qc", "[]", null, "generic"]]]),
      at,
    });
    const res = await fetch(prefix + "/_/BardChatUi/data/batchexecute?" + params.toString(), {
      method: "POST",
      credentials: "include",
      headers: {
        "content-type": "application/x-www-form-urlencoded;charset=UTF-8",
        "x-same-domain": "1",
      },
      body: body.toString(),
    });
    return { ok: res.ok, status: res.status, text: await res.text() };
  },

  click_stop: function () {
    const els = document.querySelectorAll(
      'button[aria-label*="Stop" i], button[aria-label*="停止"], button[data-test-id*="stop" i], button.stop-button, mat-icon[fonticon="stop"], .stop-icon'
    );
    for (const el of els) {
      const rect = el.getBoundingClientRect();
      const style = window.getComputedStyle(el);
      if (rect.width > 0 && rect.height > 0 && style.visibility !== "hidden" && style.display !== "none") {
        (el.closest("button") || el).click();
        return true;
      }
    }
    return false;
  },
  _find_editor: function () {
    for (const s of ['[data-test-id="prompt-input"][contenteditable="true"]', 'rich-textarea [contenteditable="true"]', 'div.ql-editor[contenteditable="true"]', '[role="textbox"][contenteditable="true"]']) {
      for (const el of document.querySelectorAll(s)) {
        const r = el.getBoundingClientRect();
        if (r.width > 0 && r.height > 0) return el;
      }
    }
    return null;
  },

  _place_selection: function (el, selectAll) {
    try { el.focus({ preventScroll: true }); } catch (e) { el.focus(); }
    const sel = window.getSelection();
    if (!sel) return;
    const range = document.createRange();
    range.selectNodeContents(el);
    if (!selectAll) range.collapse(false);
    sel.removeAllRanges();
    sel.addRange(range);
  },

  _find_send_button: function () {
    const sels = [
      'button[data-test-id="send-button"]',
      "button.send-button",
      'button[aria-label*="Send" i]',
      'button[aria-label*="Submit" i]',
      'button[aria-label*="发送"]',
      'button[aria-label*="發送"]',
      'button[aria-label*="傳送"]',
      'button[aria-label*="传送"]',
      'button[aria-label*="送出"]',
      'button[aria-label*="提交"]',
    ];
    for (const root of PAGE_ACTIONS._query_input_roots()) {
      for (const s of sels) {
        for (const btn of root.querySelectorAll(s)) {
          if (PAGE_ACTIONS._is_feedback_btn(btn)) continue;
          const r = btn.getBoundingClientRect();
          if (r.width > 0 && r.height > 0 && !PAGE_ACTIONS._is_btn_disabled(btn)) return btn;
        }
      }
      for (const icon of root.querySelectorAll('mat-icon[fonticon="send"], mat-icon[data-mat-icon-name="send"]')) {
        const btn = icon.closest("button");
        if (!btn || PAGE_ACTIONS._is_feedback_btn(btn)) continue;
        const r = btn.getBoundingClientRect();
        if (r.width > 0 && r.height > 0 && !PAGE_ACTIONS._is_btn_disabled(btn)) return btn;
      }
    }
    return null;
  },

  click_new_chat_now: function () {
    const sels = [
      'a[data-test-id="new-chat-button"]',
      'button[data-test-id="new-chat-button"]',
      'button[aria-label*="New chat" i]',
      'button[aria-label*="发起新对话"]',
      'button[aria-label*="新对话"]',
      'button[aria-label*="發起新對話"]',
      'button[aria-label*="新對話"]',
      'a[href$="/app"]',
      'a[href$="/app/"]',
    ];
    for (const s of sels) {
      for (const el of document.querySelectorAll(s)) {
        const r = el.getBoundingClientRect();
        if (r.width <= 0 || r.height <= 0) continue;
        el.click();
        return true;
      }
    }
    return false;
  },

  is_new_chat_ready_now: function () {
    return /^(\/u\/\d+)?\/app\/?$/.test(location.pathname) &&
      PAGE_ACTIONS._query_responses().length === 0 &&
      !!PAGE_ACTIONS._find_editor();
  },

  has_editor_now: function () {
    return !!PAGE_ACTIONS._find_editor();
  },

  response_count_now: function () {
    return PAGE_ACTIONS._query_responses().length;
  },

  inspect_input: function () {
    const ed = PAGE_ACTIONS._find_editor();
    const btns = [];
    const inputBtns = [];
    for (const root of PAGE_ACTIONS._query_input_roots()) {
      for (const b of root.querySelectorAll("button")) inputBtns.push(b);
    }
    const extraBtns = document.querySelectorAll("toolbox-drawer button, button.send-button, button[data-test-id='send-button']");
    const seenBtn = new Set();
    for (const b of [...inputBtns, ...extraBtns]) {
      if (seenBtn.has(b)) continue;
      seenBtn.add(b);
      const r = b.getBoundingClientRect();
      if (r.width > 0 && r.height > 0) {
        btns.push({
          text: (b.innerText || "").trim().slice(0, 40),
          aria: b.getAttribute("aria-label") || "",
          testId: b.getAttribute("data-test-id") || "",
          disabled: !!b.disabled,
          ariaDisabled: b.getAttribute("aria-disabled") || "",
          cls: String(b.className || "").slice(0, 80),
        });
      }
    }
    const toasts = [];
    for (const t of document.querySelectorAll('.mat-mdc-snack-bar-label, mat-snack-bar-container, [role="alert"], .error-message, uploader-file-preview, file-preview')) {
      const r = t.getBoundingClientRect();
      const txt = (t.innerText || "").replace(/\s+/g, " ").trim();
      if (r.width > 0 && r.height > 0 && txt && !toasts.includes(txt)) {
        toasts.push(txt.slice(0, 160));
      }
    }
    const fileInputs = Array.from(document.querySelectorAll('input[type="file"]')).map((inp) => ({
      accept: inp.getAttribute("accept") || "",
      multiple: !!inp.multiple,
      name: inp.getAttribute("name") || "",
      cls: String(inp.className || "").slice(0, 60),
    }));
    const sendBtn = PAGE_ACTIONS._find_send_button();
    let sendBtnInfo = null;
    if (sendBtn) {
      const sr = sendBtn.getBoundingClientRect();
      const hit = document.elementFromPoint(sr.left + sr.width / 2, sr.top + sr.height / 2);
      const cs = window.getComputedStyle(sendBtn);
      sendBtnInfo = {
        aria: sendBtn.getAttribute("aria-label") || "",
        testId: sendBtn.getAttribute("data-test-id") || "",
        disabled: !!sendBtn.disabled,
        ariaDisabled: sendBtn.getAttribute("aria-disabled") || "",
        cls: String(sendBtn.className || "").slice(0, 80),
        pe: cs.pointerEvents,
        op: cs.opacity,
        vis: cs.visibility,
        hit: hit ? (hit.tagName + " " + (hit.getAttribute("aria-label") || String(hit.className || "").slice(0, 50))) : "",
      };
    }
    const previews = [];
    for (const p of document.querySelectorAll('uploader-file-preview, file-preview, .file-preview-container, [data-test-id*="file-preview"], [data-test-id*="uploader"]')) {
      const pr = p.getBoundingClientRect();
      if (pr.width <= 0 || pr.height <= 0) continue;
      previews.push({
        tag: p.tagName,
        cls: String(p.className || "").slice(0, 60),
        text: (p.innerText || "").replace(/\s+/g, " ").trim().slice(0, 120),
        spinners: p.querySelectorAll('mat-progress-spinner, [role="progressbar"], svg').length,
      });
    }
    const recentResponses = [];
    const mrs = PAGE_ACTIONS._query_responses();
    const uqs = PAGE_ACTIONS._query_user_queries();
    const startIdx = Math.max(0, mrs.length - 5);
    for (let i = startIdx; i < mrs.length; i++) {
      const mr = mrs[i];
      recentResponses.push({
        idx: i,
        imgs_count: mr.querySelectorAll("img").length,
        has_svg: !!mr.querySelector(PAGE_ACTIONS._svg_block_selector()),
        iframes_count: mr.querySelectorAll("iframe").length,
        text_head: (mr.innerText || "").replace(/\s+/g, " ").trim().slice(0, 80),
      });
    }
    const turns = [];
    const maxTurns = Math.max(uqs.length, mrs.length);
    const turnStart = Math.max(0, maxTurns - 8);
    for (let i = turnStart; i < maxTurns; i++) {
      const uq = uqs[i] || null;
      const mr = mrs[i] || null;
      const cont = (uq && uq.closest(".conversation-container, [id]")) || (mr && mr.closest(".conversation-container, [id]")) || null;
      const uqTxt = uq ? (uq.textContent || "").replace(/\s+/g, " ").trim().slice(0, 120) : "";
      const mrTxt = mr ? (mr.textContent || "").replace(/\s+/g, " ").trim().slice(0, 120) : "";
      turns.push({
        idx: i,
        cid: cont ? (cont.id || "") : "",
        user_text: uqTxt,
        user_files: uq ? uq.querySelectorAll('.file-preview-container, uploader-file-preview, file-preview, video, img').length : 0,
        mr_len: mr ? (mr.textContent || "").trim().length : -1,
        mr_head: mrTxt,
      });
    }
    return {
      editor_tag: ed ? ed.tagName : "",
      editor_text: ed ? (ed.innerText || "").slice(0, 80) : "",
      has_focus: document.hasFocus(),
      vis_state: document.visibilityState,
      win: { w: window.innerWidth, h: window.innerHeight, dpr: window.devicePixelRatio },
      send_target: PAGE_ACTIONS.get_send_target(),
      upload_state: PAGE_ACTIONS.get_upload_state(),
      send_btn_found: !!sendBtn,
      send_btn_info: sendBtnInfo,
      upload_busy: PAGE_ACTIONS.is_upload_busy(),
      has_overlay: PAGE_ACTIONS.has_overlay_now(),
      toasts,
      previews,
      file_inputs: fileInputs,
      btns,
      recent_responses: recentResponses,
      turns,
    };
  },

  fill_prompt_now: function (prompt) {
    const ed = PAGE_ACTIONS._find_editor();
    if (!ed) return false;
    const setDomParagraphs = (el, value) => {
      const frag = document.createDocumentFragment();
      const lines = value.split("\n");
      for (const line of lines) {
        const p = document.createElement("p");
        p.append(line ? document.createTextNode(line) : document.createElement("br"));
        frag.append(p);
      }
      el.classList.remove("ql-blank");
      el.replaceChildren(frag);
      PAGE_ACTIONS._place_selection(el, false);
      el.dispatchEvent(new InputEvent("beforeinput", { bubbles: true, cancelable: true, inputType: "insertFromPaste", data: value }));
      el.dispatchEvent(new InputEvent("input", { bubbles: true, inputType: "insertFromPaste", data: value }));
      el.dispatchEvent(new Event("input", { bubbles: true }));
      el.dispatchEvent(new Event("change", { bubbles: true }));
      return lines.join("");
    };

    PAGE_ACTIONS._place_selection(ed, false);
    ed.click();
    if ((ed.innerText || "").trim()) {
      PAGE_ACTIONS._place_selection(ed, true);
      document.execCommand("delete", false, null);
      if ((ed.innerText || "").trim()) {
        ed.replaceChildren(document.createElement("p"));
        ed.classList.add("ql-blank");
        ed.dispatchEvent(new InputEvent("input", { bubbles: true, inputType: "deleteContentBackward" }));
      }
    }

    if (prompt.length > 16000) {
      const expected = setDomParagraphs(ed, prompt);
      return ed.textContent === expected;
    }

    PAGE_ACTIONS._place_selection(ed, false);
    document.execCommand("insertText", false, prompt);
    ed.classList.remove("ql-blank");
    ed.dispatchEvent(new InputEvent("input", { bubbles: true, inputType: "insertText", data: prompt }));
    if ((ed.innerText || "").trim()) return true;

    setDomParagraphs(ed, prompt);
    return !!(ed.innerText || "").trim();
  },

  try_submit_step: function (doNudge, doEnter) {
    const ed = PAGE_ACTIONS._find_editor();
    if (doNudge && ed) {
      PAGE_ACTIONS._place_selection(ed, false);
      ed.classList.remove("ql-blank");
      if (document.execCommand("insertText", false, " ")) {
        document.execCommand("delete", false, null);
      } else if ((ed.innerText || "").trim()) {
        ed.dispatchEvent(new InputEvent("beforeinput", { bubbles: true, cancelable: true, inputType: "insertText", data: " " }));
        ed.dispatchEvent(new InputEvent("input", { bubbles: true, inputType: "insertText", data: " " }));
      }
      ed.dispatchEvent(new Event("input", { bubbles: true }));
      ed.dispatchEvent(new KeyboardEvent("keyup", { key: " ", bubbles: true }));
    }
    const btn = PAGE_ACTIONS._find_send_button();
    if (btn) {
      try { btn.focus({ preventScroll: true }); } catch (e) {}
      const r = btn.getBoundingClientRect();
      const cx = r.left + r.width / 2;
      const cy = r.top + r.height / 2;
      btn.dispatchEvent(new PointerEvent("pointerdown", { bubbles: true, cancelable: true, view: window, clientX: cx, clientY: cy, pointerId: 1, pointerType: "mouse", isPrimary: true, button: 0, buttons: 1 }));
      btn.dispatchEvent(new MouseEvent("mousedown", { bubbles: true, cancelable: true, view: window, clientX: cx, clientY: cy, button: 0, buttons: 1 }));
      btn.dispatchEvent(new PointerEvent("pointerup", { bubbles: true, cancelable: true, view: window, clientX: cx, clientY: cy, pointerId: 1, pointerType: "mouse", isPrimary: true, button: 0, buttons: 0 }));
      btn.dispatchEvent(new MouseEvent("mouseup", { bubbles: true, cancelable: true, view: window, clientX: cx, clientY: cy, button: 0, buttons: 0 }));
      btn.click();
      return { clicked: true };
    }
    if (doEnter && ed) {
      try { ed.focus({ preventScroll: true }); } catch (e) { ed.focus(); }
      for (const evType of ["keydown", "keypress", "keyup"]) {
        ed.dispatchEvent(new KeyboardEvent(evType, { key: "Enter", code: "Enter", keyCode: 13, which: 13, bubbles: true, cancelable: true }));
      }
      return { clicked: false, enter: true };
    }
    return { clicked: false };
  },

  check_submitted_now: function (beforeCount, beforeUserCount, hadAttachment) {
    if (PAGE_ACTIONS._query_responses().length > beforeCount) return true;
    if (
      typeof beforeUserCount === "number" &&
      beforeUserCount >= 0 &&
      PAGE_ACTIONS._query_user_queries().length > beforeUserCount
    ) {
      return true;
    }
    if (PAGE_ACTIONS.is_generating()) return true;
    const ed = PAGE_ACTIONS._find_editor();
    if (!ed || !(ed.innerText || "").trim()) return true;
    if (hadAttachment && PAGE_ACTIONS.get_upload_state().preview_count === 0) return true;
    return false;
  },

  get_send_target: function () {
    const btn = PAGE_ACTIONS._find_send_button();
    const ed = PAGE_ACTIONS._find_editor();
    if (ed) PAGE_ACTIONS._place_selection(ed, false);
    const hasText = !!(ed && (ed.innerText || "").trim());
    const edRect = ed ? ed.getBoundingClientRect() : null;
    const edPos = (edRect && edRect.width > 0 && edRect.height > 0)
      ? { x: edRect.left + edRect.width / 2, y: edRect.top + edRect.height / 2 }
      : null;
    if (!btn) return { ed: edPos, has_text: hasText };
    const r = btn.getBoundingClientRect();
    if (r.width <= 0 || r.height <= 0) return { ed: edPos, has_text: hasText };
    return {
      x: r.left + r.width / 2,
      y: r.top + r.height / 2,
      ed: edPos,
      has_text: hasText,
    };
  },

  _check_reused_chat_target: function (beforeCount, curBefore, requireNewChat, expectedUrl) {
    const pathKey = (u) => {
      const m = String(u || "").match(/(?:^|\/\/[^/]+)(\/u\/\d+)?\/app\/([^/?#]+)/i);
      return m ? ((m[1] || "") + "/app/" + m[2]).toLowerCase() : "";
    };
    const hasChatId = /\/app\/[^/]+/i.test(location.pathname);
    const expKey = pathKey(expectedUrl);
    if (expKey && pathKey(location.pathname) !== expKey) {
      return { ok: false, error: "REUSED_CHAT_NOT_READY", before_count: 0 };
    }
    const isReusedFastCheck = !requireNewChat && (typeof beforeCount === "number" && beforeCount < 0);
    if ((isReusedFastCheck || (!requireNewChat && hasChatId)) && (!hasChatId || curBefore === 0)) {
      return { ok: false, error: "REUSED_CHAT_NOT_READY", before_count: 0 };
    }
    return null;
  },

  pre_submit_check: function (beforeCount, checkStale, requireNewChat, expectedUrl) {
    if (!PAGE_ACTIONS.is_logged_in()) {
      return { ok: false, error: "NOT_LOGGED_IN" };
    }
    if (requireNewChat && /\/app\/[^/]+/i.test(location.pathname)) {
      return { ok: false, error: "NEED_NEW_CHAT" };
    }
    if (checkStale && PAGE_ACTIONS.is_generating()) {
      return { ok: false, error: "STALE_GENERATING" };
    }
    const curBefore = (typeof beforeCount === "number" && beforeCount >= 0)
      ? beforeCount
      : PAGE_ACTIONS._query_responses().length;
    const targetErr = PAGE_ACTIONS._check_reused_chat_target(beforeCount, curBefore, requireNewChat, expectedUrl);
    if (targetErr) return targetErr;
    const uploadSt = PAGE_ACTIONS.get_upload_state();
    return {
      ok: true,
      has_overlay: PAGE_ACTIONS.has_overlay_now(),
      has_editor: !!PAGE_ACTIONS._find_editor(),
      before_count: curBefore,
      before_user_count: PAGE_ACTIONS._query_user_queries().length,
      preview_count: uploadSt ? uploadSt.preview_count : 0,
      upload_busy: !!(uploadSt && uploadSt.busy),
      has_focus: document.hasFocus(),
      vis_state: document.visibilityState,
    };
  },
  _parse_single_response: async function (root) {
    if (!root) return null;
    async function svgBlockToMd(node) {
      const codeEl = node.querySelector("pre code, pre, code");
      if (codeEl && (codeEl.textContent || "").includes("<svg")) {
        return "\n\n```svg\n" + codeEl.textContent.trim() + "\n```\n\n";
      }
      const svgs = Array.from(node.querySelectorAll("svg")).filter((s) => !s.closest("button, .svg-toolbar, mat-icon, gem-icon"));
      if (svgs.length > 0) return "\n\n```svg\n" + svgs[0].outerHTML + "\n```\n\n";
      const img = node.querySelector("img");
      if (img && img.src) {
        try {
          const txt = await (await fetch(img.src)).text();
          if (txt && txt.includes("<svg")) return "\n\n```svg\n" + txt.trim() + "\n```\n\n";
        } catch (e) {}
      }
      const ifr = node.querySelector("iframe");
      if (ifr) {
        try {
          const isvg = ifr.contentDocument && ifr.contentDocument.querySelector("svg");
          if (isvg) return "\n\n```svg\n" + isvg.outerHTML + "\n```\n\n";
        } catch (e) {}
        try {
          const sd = ifr.getAttribute("srcdoc") || "";
          if (sd) {
            const doc = new DOMParser().parseFromString(sd, "text/html");
            const bsvg = doc && doc.body && doc.body.querySelector("svg");
            if (bsvg) return "\n\n```svg\n" + bsvg.outerHTML + "\n```\n\n";
          }
        } catch (e) {}
      }
      return "";
    }
    async function nodeToMd(node, listCtx = null) {
      if (!node) return "";
      if (node.nodeType === 3) return node.nodeValue || "";
      if (node.nodeType !== 1) return "";
      const tag = node.tagName.toLowerCase();
      if (tag === "style" || tag === "script" || tag === "button" || tag === "mat-icon" || tag === "model-thoughts" || tag === "thinking-overlay" || tag === "response-actions") return "";
      if (node.hasAttribute && (node.hasAttribute("data-hide-from-message-actions") || node.getAttribute("role") === "toolbar")) return "";
      const tid = node.getAttribute && (node.getAttribute("data-testid") || node.getAttribute("data-test-id")) || "";
      if (tid === "chat-response-action-bar" || tid === "response-language-live-region" || tid === "user-turn-actions" || tid === "svg-toolbar" || tid === "image-media-container") return "";
      const clsList = node.classList;
      if (clsList && (clsList.contains("thoughts-container") || clsList.contains("thinking-summary") || clsList.contains("thought-header") || clsList.contains("response-footer") || clsList.contains("model-response-toolbar") || clsList.contains("citation-container"))) return "";
      const getTex = (el) => {
        const dm = el.getAttribute && el.getAttribute("data-math");
        if (dm) return dm.trim();
        const ann = el.querySelector && el.querySelector('annotation[encoding="application/x-tex"]');
        return ann && ann.textContent ? ann.textContent.trim() : "";
      };
      if (tag === "math-block" || (clsList && (clsList.contains("math-block") || clsList.contains("katex-display")))) {
        const tex = getTex(node);
        if (tex) return "\n\n$$\n" + tex + "\n$$\n\n";
      }
      if (tag === "math-inline" || (clsList && (clsList.contains("math-inline") || clsList.contains("katex"))) || tag === "math") {
        const tex = getTex(node);
        if (tex) return "$" + tex + "$";
      }
      if (tag === "svg-code-block" || tag === "genui-sandbox" || tid === "svg-code-block") return await svgBlockToMd(node);
      if (tag === "code-block" || tid === "code-block" || (tag === "pre" && !(node.closest && node.closest('code-block, [data-testid="code-block"], [data-test-id="code-block"]')))) {
        const langEl = node.querySelector && node.querySelector(".code-block-decoration span, .language-label, [data-suppress-highlight-to-ask] span");
        let lang = langEl ? (langEl.innerText || langEl.textContent || "").trim().toLowerCase() : "";
        if (!lang && node.querySelector) {
          const reg = node.querySelector('[role="region"][aria-label]');
          if (reg) lang = String(reg.getAttribute("aria-label") || "").trim().toLowerCase();
        }
        const codeEl = (node.querySelector && (node.querySelector('[data-testid="code-content"], [data-test-id="code-content"], code') || node.querySelector("pre"))) || node;
        if (!lang && codeEl && codeEl.className) {
          const m = String(codeEl.className).match(/language-([a-z0-9_+-]+)/i);
          if (m) lang = m[1].toLowerCase();
        }
        if (/^(content_copy|download|arrow_circle_down|code)$/.test(lang) || !/^[a-z0-9_+#.-]{1,24}$/i.test(lang)) {
          lang = "";
        }
        const codeText = (codeEl ? codeEl.textContent : node.textContent) || "";
        return "\n\n```" + lang + "\n" + codeText.replace(/^\n+|\n+$/g, "") + "\n```\n\n";
      }
      if (tag === "svg") {
        if (node.getAttribute && node.getAttribute("aria-hidden") === "true") return "";
        const rect = node.getBoundingClientRect();
        if (rect.width >= 48 || rect.height >= 48) return "\n\n```svg\n" + node.outerHTML + "\n```\n\n";
        return "";
      }
      if (tag === "code") return "`" + (node.textContent || "") + "`";
      if (tag === "br") return "\n";
      if (tag === "hr") return "\n---\n";
      if (tag === "ul" || tag === "ol") {
        const depth = listCtx ? listCtx.depth + 1 : 0;
        let childCtx;
        if (tag === "ol") {
          const reversed = !!(node.hasAttribute && node.hasAttribute("reversed"));
          const startAttr = node.getAttribute && node.getAttribute("start");
          let start = startAttr !== null && startAttr !== "" ? parseInt(startAttr, 10) : NaN;
          if (!Number.isFinite(start)) {
            if (reversed) {
              const liNodes = Array.from(node.children || node.childNodes || []).filter(
                (c) => c && c.nodeType === 1 && c.tagName && c.tagName.toLowerCase() === "li"
              );
              start = liNodes.length || 1;
            } else {
              start = 1;
            }
          }
          childCtx = { ordered: true, nextIndex: start, step: reversed ? -1 : 1, depth };
        } else {
          childCtx = { ordered: false, depth };
        }
        let children = "";
        for (const ch of Array.from(node.childNodes || [])) {
          if (ch && ch.nodeType === 3 && !(ch.nodeValue || "").trim()) continue;
          children += await nodeToMd(ch, childCtx);
        }
        return listCtx ? "\n" + children : "\n" + children + "\n";
      }
      if (tag === "li") {
        const ctx = listCtx || { ordered: false, depth: 0 };
        const indent = "  ".repeat(ctx.depth || 0);
        let marker = "- ";
        if (ctx.ordered) {
          let idx = ctx.nextIndex;
          const valAttr = node.getAttribute && node.getAttribute("value");
          if (valAttr !== null && valAttr !== "") {
            const parsed = parseInt(valAttr, 10);
            if (Number.isFinite(parsed)) idx = parsed;
          }
          ctx.nextIndex = idx + (ctx.step || 1);
          marker = idx + ". ";
        }
        const innerCtx = { ordered: false, depth: ctx.depth || 0 };
        let children = "";
        for (const ch of Array.from(node.childNodes || [])) children += await nodeToMd(ch, innerCtx);
        const body = children.replace(/^\n+/, "").replace(/\n+$/, "");
        if (!body) return "";
        return indent + marker + body + "\n";
      }
      let children = "";
      for (const ch of Array.from(node.childNodes || [])) children += await nodeToMd(ch, listCtx);
      if (tag === "p" || tag === "div") return children ? children + "\n\n" : "";
      if (/^h[1-6]$/.test(tag)) return "\n" + "#".repeat(parseInt(tag[1], 10)) + " " + children.trim() + "\n\n";
      if (tag === "strong" || tag === "b") return "**" + children + "**";
      if (tag === "em" || tag === "i") return "*" + children + "*";
      if (tag === "blockquote") return "\n" + children.trim().split("\n").map((l) => "> " + l).join("\n") + "\n\n";
      if (tag === "a") {
        const href = node.getAttribute("href") || "";
        return href ? "[" + children.trim() + "](" + href + ")" : children;
      }
      if (tag === "tr") {
        const cells = [];
        for (const c of Array.from(node.children)) cells.push((await nodeToMd(c)).trim().replace(/\n+/g, " "));
        return "| " + cells.join(" | ") + " |\n";
      }
      if (tag === "table") {
        const rows = children.trim().split("\n").filter(Boolean);
        if (rows.length >= 2 && !/^\|\s*[-:]+/.test(rows[1])) {
          const colCnt = Math.max(1, rows[0].split("|").length - 2);
          rows.splice(1, 0, "| " + Array(colCnt).fill("---").join(" | ") + " |");
        }
        return "\n\n" + rows.join("\n") + "\n\n";
      }
      return children;
    }

    const imgs = [];
    for (const im of root.querySelectorAll("img")) {
      const src = im.currentSrc || im.src || "";
      if (!src || im.closest(PAGE_ACTIONS._svg_block_selector())) continue;
      const w = im.naturalWidth || im.width || 0;
      const h = im.naturalHeight || im.height || 0;
      if (src.startsWith("data:image/svg+xml")) {
        if ((w < 48 && h < 48) || im.closest("button, mat-icon, gem-icon, response-actions")) continue;
      } else if (w < 100 && h < 100) {
        continue;
      }
      if (!imgs.includes(src)) imgs.push(src);
    }
    const hasSvgBlock = !!root.querySelector(PAGE_ACTIONS._svg_block_selector());
    const hasGeneratedImg = !!root.querySelector(PAGE_ACTIONS._gen_img_selector() + ", img.image");
    const stripFallbackText = (el) => {
      if (!el || typeof el.cloneNode !== "function") return "";
      const copy = el.cloneNode(true);
      if (copy.querySelectorAll) {
        for (const noise of copy.querySelectorAll('[data-hide-from-message-actions], [data-testid="chat-response-action-bar"], [data-testid="svg-toolbar"], [data-testid="image-media-container"], [data-testid="response-language-live-region"], [data-testid="user-turn-actions"], [role="toolbar"], button, mat-icon, model-thoughts, thinking-overlay, response-actions')) {
          if (noise.parentNode) noise.parentNode.removeChild(noise);
        }
      }
      return (copy.innerText || copy.textContent || "").replace(/\s+/g, " ").trim();
    };
    const mds = Array.from(root.querySelectorAll("message-content, .markdown")).filter((el) => {
      let p = el.parentElement;
      while (p && p !== root) {
        if (p.matches && p.matches("message-content, .markdown")) return false;
        p = p.parentElement;
      }
      return true;
    });
    let txt = "";
    if (mds.length > 0) {
      const parts = [];
      for (const md of mds) {
        let part = (await nodeToMd(md)).replace(/\n{3,}/g, "\n\n").trim();
        if (!part && !hasSvgBlock && !hasGeneratedImg && imgs.length === 0) part = stripFallbackText(md);
        if (part) parts.push(part);
      }
      txt = parts.join("\n\n");
    } else if (!PAGE_ACTIONS.is_generating()) {
      txt = (await nodeToMd(root)).replace(/\n{3,}/g, "\n\n").trim();
      if (!txt && !hasSvgBlock && !hasGeneratedImg && imgs.length === 0) txt = stripFallbackText(root);
    }
    const mergeAdjacentBold = (md) => {
      if (!md || !md.includes("****")) return md;
      return md.split(/(```[\s\S]*?```|`[^`\n]*`)/g).map((seg, i) => {
        if (i % 2 === 1 || !seg.includes("****")) return seg;
        return seg.split("\n").map((line) => {
          if (/^\s*\*{3,}\s*$/.test(line)) return line;
          return line.replace(/([^\n*])\*{4}(?=[^\n*])/g, "$1");
        }).join("\n");
      }).join("");
    };
    txt = mergeAdjacentBold(txt);
    const liveTh = root.querySelector('[data-test-id="thinking-overlay-content"]');
    const thEl = liveTh || root.querySelector("thinking-overlay, model-thoughts, .thinking-summary, .thought-header");
    let thought = thEl ? (liveTh ? (liveTh.innerText || "").replace(/\s+/g, " ").trim() : (thEl.innerText || "").trim().split("\n").filter(Boolean)[0] || "") : "";
    if (/^(顯示思考過程|显示思考过程|Show thinking|Thinking)$/i.test(thought)) thought = "";
    return { text: txt, thought, images: imgs, has_svg_block: hasSvgBlock, has_generated_img: hasGeneratedImg };
  },
  get_responses: async function () {
    const mrs = PAGE_ACTIONS._query_responses();
    const out = [];
    for (const root of mrs) {
      const item = await PAGE_ACTIONS._parse_single_response(root);
      if (item) out.push(item);
    }
    return out;
  },

  fetch_image_data_url: async function (url) {
    try {
      const imgs = Array.from(document.querySelectorAll("img"));
      const im = imgs.find((x) => (x.currentSrc || x.src) === url);
      if (im && im.complete && (im.naturalWidth || im.width) > 0) {
        try {
          const c = document.createElement("canvas");
          c.width = im.naturalWidth || im.width;
          c.height = im.naturalHeight || im.height;
          c.getContext("2d").drawImage(im, 0, 0);
          return c.toDataURL("image/png");
        } catch (e) {}
      }
      const res = await fetch(url, { credentials: "include" });
      if (!res.ok) return "";
      const blob = await res.blob();
      return await new Promise((resolve) => {
        const fr = new FileReader();
        fr.onloadend = () => resolve(String(fr.result || ""));
        fr.readAsDataURL(blob);
      });
    } catch (e) {
      return "";
    }
  },

  cleanup_capture_targets: function () {
    for (const el of document.querySelectorAll("[data-dsh-cap-id]")) {
      el.removeAttribute("data-dsh-cap-id");
    }
    for (const el of document.querySelectorAll("[data-dsh-cap-hidden]")) {
      const prev = el.getAttribute("data-dsh-cap-hidden");
      el.removeAttribute("data-dsh-cap-hidden");
      if (prev && prev !== "__empty__") {
        el.style.visibility = prev;
      } else {
        el.style.removeProperty("visibility");
      }
    }
    return true;
  },

  prepare_capture_targets: function (captureImgs = true, captureSvgs = true, responseIdx = -1) {
    PAGE_ACTIONS.cleanup_capture_targets();
    const ready = [];
    const targets = [];
    const mrs = PAGE_ACTIONS._query_responses();
    if (!mrs.length) return { ready, targets };
    const idx = (typeof responseIdx === "number" && responseIdx >= 0 && responseIdx < mrs.length)
      ? responseIdx
      : (mrs.length - 1);
    const last = mrs[idx];
    let nextId = 0;
    const addTarget = (el, prefix) => {
      if (!el) return;
      const id = String(nextId++);
      el.setAttribute("data-dsh-cap-id", id);
      targets.push({ id, prefix });
    };

    if (captureImgs !== false) {
      const seenImgs = new Set();
      const candidates = Array.from(last.querySelectorAll(
        'generated-image img, single-image img, .generated-image img, [data-testid="image-media-container"] img, [data-test-id="image-media-container"] img, img.image'
      ));
      if (candidates.length === 0) {
        for (const im of last.querySelectorAll("img")) {
          if (im.closest("button.mat-mdc-icon-button, mat-icon, gem-icon, response-actions, svg-code-block, genui-sandbox, [data-testid='svg-code-block'], [data-test-id='svg-code-block'], [data-hide-from-message-actions], [data-testid='chat-response-action-bar']")) continue;
          const w = im.naturalWidth || im.width || 0;
          const h = im.naturalHeight || im.height || 0;
          if (w >= 100 || h >= 100) candidates.push(im);
        }
      }
      for (const im of candidates) {
        if (seenImgs.has(im)) continue;
        seenImgs.add(im);
        if (!im.complete || !(im.naturalWidth || im.width)) continue;
        let exported = "";
        try {
          const c = document.createElement("canvas");
          c.width = im.naturalWidth || im.width;
          c.height = im.naturalHeight || im.height;
          c.getContext("2d").drawImage(im, 0, 0);
          exported = c.toDataURL("image/png");
        } catch (e) {}
        if (exported && exported.startsWith("data:image/")) {
          ready.push({ prefix: "img", data_url: exported });
        } else {
          const r = im.getBoundingClientRect();
          if (r.width >= 24 && r.height >= 24) {
            addTarget(im, "img");
          }
        }
      }
    }

    if (captureSvgs !== false) {
      const blocks = Array.from(last.querySelectorAll(PAGE_ACTIONS._svg_block_selector())).filter((el) => {
        const tag = el.tagName.toLowerCase();
        return !(tag === "genui-sandbox" && el.closest('svg-code-block, [data-testid="svg-code-block"], [data-test-id="svg-code-block"]'));
      });
      for (const blk of blocks) {
        const inner = blk.querySelector('[data-testid="svg-preview-container"] iframe, [data-test-id="svg-preview-container"] iframe, genui-sandbox iframe, iframe, [data-testid="svg-preview-container"], [data-test-id="svg-preview-container"], .svg-content, .svg-preview, canvas, img');
        let targetEl = blk;
        if (inner) {
          const ir = inner.getBoundingClientRect();
          if (ir.width >= 24 && ir.height >= 24) targetEl = inner;
          else if (inner.matches && inner.matches('[data-testid="svg-preview-container"], [data-test-id="svg-preview-container"], iframe')) targetEl = inner;
        }
        addTarget(targetEl, "svg");
      }
      if (blocks.length === 0) {
        for (const s of last.querySelectorAll("svg")) {
          if (s.closest("button, .svg-toolbar, mat-icon, gem-icon, response-actions, thinking-overlay, model-thoughts, svg-code-block, genui-sandbox, [data-testid='svg-code-block'], [data-test-id='svg-code-block'], [data-hide-from-message-actions], [data-testid='chat-response-action-bar']")) continue;
          if (s.getAttribute && s.getAttribute("aria-hidden") === "true") continue;
          const r = s.getBoundingClientRect();
          if (r.width >= 48 || r.height >= 48) {
            addTarget(s, "svg");
          }
        }
      }
    }
    return { ready, targets };
  },

  scroll_and_measure_capture_target: async function (capId) {
    const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
    const hideEl = (node) => {
      if (!node || !node.style || node.hasAttribute("data-dsh-cap-hidden")) return;
      node.setAttribute("data-dsh-cap-hidden", node.style.visibility || "__empty__");
      node.style.setProperty("visibility", "hidden", "important");
    };
    const rootEl = document.querySelector('[data-dsh-cap-id="' + String(capId) + '"]');
    if (!rootEl) return null;

    let el = rootEl;
    const isSvgTarget = !!(el.closest && el.closest(PAGE_ACTIONS._svg_block_selector()));
    if (isSvgTarget) {
      const deadline = Date.now() + 3500;
      while (Date.now() < deadline) {
        const innerFrame = el.tagName.toLowerCase() === "iframe"
          ? el
          : (el.querySelector && el.querySelector("iframe, svg, canvas, img"));
        if (innerFrame) {
          const ir = innerFrame.getBoundingClientRect();
          if (ir.width >= 24 && ir.height >= 24) {
            el = innerFrame;
            break;
          }
        }
        await sleep(200);
      }
    }

    const imgBox = el.closest && el.closest('[data-testid="image-media-container"], [data-test-id="image-media-container"]');
    if (imgBox) {
      for (const ch of Array.from(imgBox.children)) {
        if (!ch.contains(el)) hideEl(ch);
      }
    }
    for (const overlay of document.querySelectorAll('[data-testid="svg-toolbar"], [data-test-id="svg-toolbar"], [data-testid="chat-response-action-bar"], [data-test-id="chat-response-action-bar"]')) {
      hideEl(overlay);
    }
    const respRoot = el.closest && el.closest(PAGE_ACTIONS._response_selector());
    if (respRoot) {
      for (const noisy of respRoot.querySelectorAll("[data-hide-from-message-actions]")) {
        if (!noisy.contains(el)) hideEl(noisy);
      }
    }

    try {
      el.scrollIntoView({ block: "center", inline: "nearest", behavior: "instant" });
    } catch (e) {
      try {
        el.scrollIntoView({ block: "center", inline: "nearest" });
      } catch (e2) {}
    }
    const isCrossOriginSvgFrame = el.tagName.toLowerCase() === "iframe" && /scf\.usercontent\.goog|svg-code-block/i.test(el.getAttribute("src") || "");
    await sleep(isCrossOriginSvgFrame ? 800 : 300);
    if (document.visibilityState === "visible" && typeof requestAnimationFrame === "function") {
      await Promise.race([
        new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))),
        sleep(150),
      ]);
    }
    const r = el.getBoundingClientRect();
    const vw = window.innerWidth || 1080;
    const vh = window.innerHeight || 820;
    const inset = (r.width > 20 && r.height > 20 && el.tagName.toLowerCase() === "img") ? 1 : 0;
    const x = Math.max(0, Math.floor(r.left + inset));
    const y = Math.max(0, Math.floor(r.top + inset));
    const right = Math.min(vw, Math.ceil(r.right - inset));
    const bottom = Math.min(vh, Math.ceil(r.bottom - inset));
    const width = right - x;
    const height = bottom - y;
    if (width < 16 || height < 16) return null;
    return { x, y, width, height };
  },

  capture_media: async function (captureImgs = true, captureSvgs = true) {
    const prep = PAGE_ACTIONS.prepare_capture_targets(captureImgs, captureSvgs);
    PAGE_ACTIONS.cleanup_capture_targets();
    return prep.ready;
  },

  set_files_input: async function (filesMeta) {
    const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
    const list = Array.isArray(filesMeta) ? filesMeta : [];
    if (!list.length) return { ok: true };
    const files = await Promise.all(list.map(async (item) => {
      let blob;
      if (item.dataUrl) {
        blob = await (await fetch(item.dataUrl)).blob();
      } else {
        const bin = atob(item.b64 || "");
        const bytes = new Uint8Array(bin.length);
        for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
        blob = new Blob([bytes], { type: item.mime || "application/octet-stream" });
      }
      return new File([blob], item.filename || "file.bin", { type: item.mime || blob.type || "application/octet-stream" });
    }));
    const isMediaFile = (f) => {
      const m = String((f && f.type) || "").toLowerCase();
      if (m.startsWith("image/") || m.startsWith("video/")) return true;
      return /\.(mp4|mov|m4v|mkv|webm|avi|3gp|jpg|jpeg|png|webp|gif|bmp|heic|heif)$/i.test(String((f && f.name) || ""));
    };
    const pickInputForFile = (inputs, f) => {
      const nonDir = Array.from(inputs).filter((el) => {
        if (!el) return false;
        return !(el.webkitdirectory || (el.hasAttribute && (el.hasAttribute("webkitdirectory") || el.hasAttribute("directory"))));
      });
      const arr = nonDir.length ? nonDir : Array.from(inputs);
      if (arr.length <= 1) return arr[0] || null;
      const m = String((f && f.type) || "").toLowerCase();
      const fname = String((f && f.name) || "");
      const isImg = m.startsWith("image/") || /\.(jpg|jpeg|png|webp|gif|bmp|heic|heif)$/i.test(fname);
      const isVid = m.startsWith("video/") || /\.(mp4|mov|m4v|mkv|webm|avi|3gp)$/i.test(fname);
      const generalInp = arr.find((el) => !(el.getAttribute("accept") || "").trim() && el.multiple)
        || arr.find((el) => !(el.getAttribute("accept") || "").trim());
      const videoInp = arr.find((el) => /video\/\*/i.test(el.getAttribute("accept") || ""));
      const imgInp = arr.find((el) => /image\/\*/i.test(el.getAttribute("accept") || ""));
      const docInp = arr.find((el) => /\.pdf|\.txt|\.docx/i.test(el.getAttribute("accept") || ""));
      if (isVid) return videoInp || generalInp || arr[0];
      if (isImg) return generalInp || imgInp || arr[0];
      return docInp || generalInp || arr[0];
    };
    const applyFiles = async () => {
      const inputs = document.querySelectorAll('input[type="file"]');
      if (!inputs.length) return false;
      const mediaBatch = files.filter((f) => isMediaFile(f));
      const docBatch = files.filter((f) => !isMediaFile(f));
      const groups = [mediaBatch, docBatch].filter((g) => g.length > 0);
      for (let gIdx = 0; gIdx < groups.length; gIdx++) {
        const grp = groups[gIdx];
        const curInputs = document.querySelectorAll('input[type="file"]');
        const inp = pickInputForFile(curInputs.length ? curInputs : inputs, grp[0]);
        if (!inp) return false;
        if (grp.length === 1 || inp.multiple) {
          const dt = new DataTransfer();
          for (const f of grp) dt.items.add(f);
          inp.files = dt.files;
          inp.dispatchEvent(new Event("input", { bubbles: true }));
          inp.dispatchEvent(new Event("change", { bubbles: true }));
        } else {
          for (let i = 0; i < grp.length; i++) {
            const latestInputs = document.querySelectorAll('input[type="file"]');
            const target = pickInputForFile(latestInputs.length ? latestInputs : inputs, grp[i]) || inp;
            const dt = new DataTransfer();
            dt.items.add(grp[i]);
            target.files = dt.files;
            target.dispatchEvent(new Event("input", { bubbles: true }));
            target.dispatchEvent(new Event("change", { bubbles: true }));
            if (i + 1 < grp.length) await sleep(180);
          }
        }
        if (gIdx + 1 < groups.length) await sleep(220);
      }
      return true;
    };
    if (await applyFiles()) {
      await sleep(300);
      if (PAGE_ACTIONS.has_overlay_now()) {
        await PAGE_ACTIONS.dismiss_overlays();
      }
      return { ok: true };
    }
    const addSels = [
      'button[aria-label*="工具和上傳"]',
      'button[aria-label*="工具和上传"]',
      'button[aria-label*="輸入選單"]',
      'button[aria-label*="输入菜单"]',
      'button[aria-label*="上傳與工具"]',
      'button[aria-label*="上传和工具"]',
      'button[aria-label*="Upload" i]',
      'button[aria-label*="Add file" i]',
      'button[aria-label*="Attach" i]',
      'button[aria-label*="Open upload" i]',
      'button[aria-label*="上传"]',
      'button[aria-label*="上傳"]',
      'button[aria-label*="Tools" i]',
      'button[aria-label*="工具"]',
      'button[data-test-id*="upload" i]',
      "uploader button",
      "button.upload-card-button",
    ];
    for (const s of addSels) {
      const btn = Array.from(document.querySelectorAll(s)).find((el) => {
        const r = el.getBoundingClientRect();
        return r.width > 0 && r.height > 0;
      });
      if (!btn) continue;
      btn.click();
      await sleep(350);
      if (await applyFiles()) {
        document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", code: "Escape", keyCode: 27, bubbles: true }));
        await sleep(300);
        if (PAGE_ACTIONS.has_overlay_now()) {
          await PAGE_ACTIONS.dismiss_overlays();
        }
        return { ok: true };
      }
      document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", code: "Escape", keyCode: 27, bubbles: true }));
    }
    return { ok: false, error: "未找到 Gemini 文件上传控件" };
  },

  set_file_input: async function (filename, mime, b64) {
    return await PAGE_ACTIONS.set_files_input([{ filename, mime, b64 }]);
  },

  prepare_and_submit: async function (prompt, beforeCount, checkStale, requireNewChat, expectedUrl) {
    if (!PAGE_ACTIONS.is_logged_in()) {
      return { ok: false, error: "NOT_LOGGED_IN" };
    }
    if (requireNewChat && /\/app\/[^/]+/i.test(location.pathname)) {
      return { ok: false, error: "NEED_NEW_CHAT" };
    }
    if (checkStale && PAGE_ACTIONS.is_generating()) {
      return { ok: false, error: "STALE_GENERATING" };
    }
    const preBefore = (typeof beforeCount === "number" && beforeCount >= 0)
      ? beforeCount
      : PAGE_ACTIONS._query_responses().length;
    const targetErr = PAGE_ACTIONS._check_reused_chat_target(beforeCount, preBefore, requireNewChat, expectedUrl);
    if (targetErr) return targetErr;
    await PAGE_ACTIONS.dismiss_overlays();
    const ready = await PAGE_ACTIONS.wait_for_editor(8.0);
    if (!ready) {
      return { ok: false, error: "NO_EDITOR" };
    }
    const curBefore = (typeof beforeCount === "number" && beforeCount >= 0)
      ? beforeCount
      : PAGE_ACTIONS._query_responses().length;
    const pasted = await PAGE_ACTIONS.fill_prompt(prompt);
    if (!pasted) {
      return { ok: false, error: "FILL_FAILED", before_count: curBefore };
    }
    const submitted = await PAGE_ACTIONS.submit_prompt(curBefore);
    return {
      ok: !!submitted,
      before_count: curBefore,
      error: submitted ? "" : "SUBMIT_FAILED",
    };
  },

  poll_response_state: async function () {
    const generating = PAGE_ACTIONS.is_generating();
    const responses = await PAGE_ACTIONS.get_responses();
    return {
      generating: !!generating,
      responses: Array.isArray(responses) ? responses : [],
    };
  },

  _handle_mcp_banner: function (root, autoAllowConnector) {
    if (!root) return { state: "none" };
    const scope = (root.closest && root.closest("div.conversation-container")) || root;
    const banners = Array.from(scope.querySelectorAll(".gem-banner-container, gem-banner-container"));
    const isVis = (el) => {
      if (!el) return false;
      const r = el.getBoundingClientRect();
      const s = window.getComputedStyle(el);
      return r.width > 0 && r.height > 0 && s.visibility !== "hidden" && s.display !== "none" && s.opacity !== "0";
    };
    const banner = banners.find(isVis);
    if (!banner) return { state: "none" };
    if (banner.dataset && banner.dataset.relayClicked === "1") {
      const clickedAt = Number(banner.dataset.relayClickedAt || 0);
      if (Date.now() - clickedAt < 15000) {
        return { state: "waiting" };
      }
      return { state: "none" };
    }
    const btns = Array.from(banner.querySelectorAll('button, [role="button"]')).filter((b) => isVis(b) && !PAGE_ACTIONS._is_btn_disabled(b));
    const btnText = (b) => String((b.innerText || b.textContent || b.getAttribute("aria-label") || "")).trim();
    const denyBtn = btns.find((b) => /^(拒絕|拒绝|不允許|不允许|Decline|Deny|Don't allow)$/i.test(btnText(b)));
    const allowBtn =
      btns.find((b) => /^(一律允許|一律允许|Always allow)$/i.test(btnText(b)))
      || btns.find((b) => /^(允許|允许|允許一次|允许一次|Allow|Allow once)$/i.test(btnText(b)));
    if (!denyBtn || !allowBtn) return { state: "none" };
    const hdr = banner.querySelector(".header-text") || banner.querySelector('h1, h2, h3, [role="heading"]');
    const connName = hdr ? String(hdr.innerText || hdr.textContent || "").trim() : "";
    const target = String(autoAllowConnector || "").trim().replace(/^@+/, "").trim();
    if (target && connName === target) {
      if (banner.dataset) {
        banner.dataset.relayClicked = "1";
        banner.dataset.relayClickedAt = String(Date.now());
      }
      allowBtn.click();
      return { state: "allowed", connector: connName };
    }
    return { state: "banner", connector: connName };
  },

  poll_latest_response_state: async function (autoAllowConnector) {
    const generating = PAGE_ACTIONS.is_generating();
    const mrs = PAGE_ACTIONS._query_responses();
    const count = mrs.length;
    if (count > 0) {
      const bannerInfo = PAGE_ACTIONS._handle_mcp_banner(mrs[count - 1], autoAllowConnector);
      if (bannerInfo.state === "allowed") {
        return { generating: true, count, latest: null, mcp_allowed: true, mcp_banner: true };
      }
      if (bannerInfo.state === "waiting") {
        return { generating: true, count, latest: null, mcp_waiting: true };
      }
      if (bannerInfo.state === "banner") {
        return { generating: true, count, latest: null, mcp_banner: true };
      }
    }
    const latest = count > 0 ? await PAGE_ACTIONS._parse_single_response(mrs[count - 1]) : null;
    return {
      generating: !!generating,
      count,
      latest,
    };
  },
});
