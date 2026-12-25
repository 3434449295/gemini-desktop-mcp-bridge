importScripts("config.js", "actions.js");

const slotTabs = {};
const slotWindows = {};
let pollRunning = false;

function sleep(ms) {
  return new Promise((r) => setTimeout(r, ms));
}

function getSlotKey(cmd) {
  if (cmd && cmd.slot) return String(cmd.slot);
  return cmd && cmd.role === "sub" ? "sub" : "main";
}

function getSlotWindowRect(slot) {
  const bounds = (typeof RELAY_WINDOW_BOUNDS === "object" && RELAY_WINDOW_BOUNDS) || {};
  const isSub = slot === "sub" || String(slot || "").startsWith("sub:");
  const base = isSub
    ? (bounds.sub || { left: 160, top: 90, width: 1080, height: 820 })
    : (bounds.main || { left: 80, top: 60, width: 1080, height: 820 });
  const m = String(slot || "").match(/:w(\d+)$/);
  const offset = m ? Math.min(parseInt(m[1], 10) || 1, 5) * 32 : 0;
  return {
    left: Math.round(base.left + offset),
    top: Math.round(base.top + offset),
    width: Math.round(base.width),
    height: Math.round(base.height),
  };
}

function isTabClaimedByOther(tabId, selfSlot) {
  for (const [k, id] of Object.entries(slotTabs)) {
    if (k !== selfSlot && id === tabId) return true;
  }
  return false;
}

async function keepTabAwakeAndVisible(tabId, winId) {
  await chrome.tabs.update(tabId, { autoDiscardable: false }).catch(() => {});
  if (winId === undefined || winId === null) return;
  try {
    const win = await chrome.windows.get(winId, { populate: true });
    if (win && win.state === "minimized") {
      await chrome.windows.update(winId, { state: "normal", focused: false }).catch(() => {});
    }
    if (win && Array.isArray(win.tabs) && win.tabs.length === 1 && !win.tabs[0].active) {
      await chrome.tabs.update(tabId, { active: true }).catch(() => {});
    }
  } catch (e) {}
}

async function createRelayWindow(slot, opts) {
  const rect = getSlotWindowRect(slot);
  let win = null;
  try {
    win = await chrome.windows.create({
      ...opts,
      left: rect.left,
      top: rect.top,
      width: rect.width,
      height: rect.height,
      focused: false,
      type: "normal",
    });
  } catch (e) {
    win = await chrome.windows.create({
      ...opts,
      focused: false,
      type: "normal",
    });
  }
  if (win && win.id !== undefined) {
    slotWindows[slot] = win.id;
    // Windows multi-DPI creation can snap to primary monitor; reposition once onto target monitor.
    if (typeof win.left === "number" && rect.left >= 1900 && win.left < 1900) {
      await chrome.windows.update(win.id, {
        left: rect.left,
        top: rect.top,
        width: rect.width,
        height: rect.height,
        focused: false,
      }).catch(() => {});
    }
  }
  const tab = (win && Array.isArray(win.tabs) && win.tabs[0]) || null;
  if (tab && tab.id !== undefined) {
    await chrome.tabs.update(tab.id, { autoDiscardable: false }).catch(() => {});
  }
  return { win, tab };
}

function extractAppChatId(url) {
  const m = String(url || "").match(/https:\/\/gemini\.google\.com(?:\/u\/\d+)?\/app(?:\/([^/?#]+))?/i);
  return m ? (m[1] || "") : null;
}

async function waitTabComplete(tabId, timeoutMs = 20000, expectedUrl = "") {
  const deadline = Date.now() + timeoutMs;
  const startedAt = Date.now();
  const expectedChatId = expectedUrl ? extractAppChatId(expectedUrl) : null;
  while (Date.now() < deadline) {
    try {
      const tab = await chrome.tabs.get(tabId);
      if (tab && tab.status === "complete") return tab;
      const tabUrl = tab ? (tab.url || "") : "";
      const actualChatId = extractAppChatId(tabUrl);
      if (
        tab &&
        Date.now() - startedAt >= 800 &&
        actualChatId !== null &&
        (expectedChatId === null || actualChatId === expectedChatId)
      ) {
        const ready = await runMainAction(tabId, "has_editor_now", []).catch(() => false);
        if (ready) return tab;
      }
    } catch (e) {
      throw new Error("Gemini 标签页已关闭");
    }
    await sleep(250);
  }
  return await chrome.tabs.get(tabId);
}

async function ensureTab(slot, targetUrl) {
  const currentId = slotTabs[slot] ?? null;
  if (currentId !== null) {
    try {
      const tab = await chrome.tabs.get(currentId);
      if (tab && /^https:\/\/gemini\.google\.com\//i.test(tab.url || tab.pendingUrl || "")) {
        let winId = tab.windowId;
        try {
          const win = await chrome.windows.get(winId, { populate: true });
          if (win && Array.isArray(win.tabs) && win.tabs.length > 1) {
            const moved = await createRelayWindow(slot, { tabId: tab.id });
            if (moved.win && moved.win.id !== undefined) winId = moved.win.id;
          } else if (win) {
            slotWindows[slot] = win.id;
          }
        } catch (e) {}
        await keepTabAwakeAndVisible(tab.id, winId);
        if (tab.status !== "complete") await waitTabComplete(tab.id, 15000);
        const fresh = await chrome.tabs.get(tab.id);
        return { tabId: fresh.id, url: fresh.url || "" };
      }
    } catch (e) {
      delete slotTabs[slot];
      delete slotWindows[slot];
    }
  }

  const existing = (await chrome.tabs.query({ url: "https://gemini.google.com/*" }))
    .filter((t) => !isTabClaimedByOther(t.id, slot));

  // Prefer reusing an existing dedicated single-tab Gemini window (e.g. after extension reload).
  const singleTabCandidates = [];
  for (const t of existing) {
    try {
      const w = await chrome.windows.get(t.windowId, { populate: true });
      if (w && Array.isArray(w.tabs) && w.tabs.length === 1) {
        singleTabCandidates.push({ tab: t, win: w });
      }
    } catch (e) {}
  }
  const rect = getSlotWindowRect(slot);
  singleTabCandidates.sort((a, b) => {
    const aSec = (a.win.left || 0) >= 1900 ? 0 : 1;
    const bSec = (b.win.left || 0) >= 1900 ? 0 : 1;
    if (aSec !== bSec) return aSec - bSec;
    return Math.abs((a.win.left || 0) - rect.left) - Math.abs((b.win.left || 0) - rect.left);
  });
  if (singleTabCandidates.length > 0 && (slot === "main" || slot === "sub")) {
    const picked = singleTabCandidates[0];
    slotTabs[slot] = picked.tab.id;
    slotWindows[slot] = picked.win.id;
    const tooNarrow = (picked.win.width || 0) < 1024;
    const wrongMonitor = (picked.win.left || 0) < 1900 && rect.left >= 1900;
    if (wrongMonitor || tooNarrow) {
      await chrome.windows.update(picked.win.id, {
        left: rect.left,
        top: rect.top,
        width: rect.width,
        height: rect.height,
        state: "normal",
        focused: false,
      }).catch(() => {});
    }
    await keepTabAwakeAndVisible(picked.tab.id, picked.win.id);
    if (picked.tab.status !== "complete") await waitTabComplete(picked.tab.id, 15000);
    const fresh = await chrome.tabs.get(picked.tab.id);
    return { tabId: fresh.id, url: fresh.url || "" };
  }

  if (slot === "main") {
    const candidate = existing.find((t) => /\/app(\/|$)/i.test(t.url || "")) || existing[0];
    if (candidate) {
      const moved = await createRelayWindow(slot, { tabId: candidate.id });
      const tabId = (moved.tab && moved.tab.id) || candidate.id;
      slotTabs[slot] = tabId;
      await keepTabAwakeAndVisible(tabId, moved.win ? moved.win.id : candidate.windowId);
      if (candidate.status !== "complete") await waitTabComplete(tabId, 15000);
      const fresh = await chrome.tabs.get(tabId);
      return { tabId: fresh.id, url: fresh.url || "" };
    }
  }

  const created = await createRelayWindow(slot, { url: targetUrl || "https://gemini.google.com/app" });
  const createdTab = created.tab;
  if (!createdTab || createdTab.id === undefined) {
    throw new Error("无法创建 Gemini 独立窗口");
  }
  slotTabs[slot] = createdTab.id;
  await keepTabAwakeAndVisible(createdTab.id, created.win ? created.win.id : null);
  const ready = await waitTabComplete(createdTab.id, 20000);
  return { tabId: ready.id, url: ready.url || "" };
}

async function closeSlotTab(slot) {
  const tabId = slotTabs[slot];
  delete slotTabs[slot];
  delete slotWindows[slot];
  if (tabId !== undefined && tabId !== null) {
    try {
      await chrome.tabs.remove(tabId);
    } catch (e) {}
  }
  return { ok: true, closed: tabId !== undefined && tabId !== null };
}

async function gotoTab(role, url) {
  const info = await ensureTab(role, url);
  await chrome.tabs.update(info.tabId, { url });
  await sleep(200);
  const ready = await waitTabComplete(info.tabId, 20000, url);
  return { tabId: ready.id, url: ready.url || "" };
}

async function reloadTab(role) {
  const info = await ensureTab(role);
  await chrome.tabs.reload(info.tabId);
  await sleep(200);
  const ready = await waitTabComplete(info.tabId, 25000);
  return { tabId: ready.id, url: ready.url || "" };
}

async function runMainAction(tabId, action, args) {
  const runOnce = async () => {
    const res = await chrome.scripting.executeScript({
      target: { tabId },
      world: "MAIN",
      func: async (act, actArgs, ver) => {
        if (
          typeof globalThis.PAGE_ACTIONS !== "object" ||
          !globalThis.PAGE_ACTIONS ||
          globalThis.__dshRelayVer !== ver
        ) {
          return { __needInject: true };
        }
        const targetFn = globalThis.PAGE_ACTIONS[act];
        if (typeof targetFn !== "function") {
          throw new Error(`Unknown action: ${act}`);
        }
        return {
          __ok: true,
          value: await targetFn(...(Array.isArray(actArgs) ? actArgs : [])),
        };
      },
      args: [action, Array.isArray(args) ? args : [], EXT_VERSION],
    });
    if (res && res[0] && res[0].error) {
      throw new Error(res[0].error.message || JSON.stringify(res[0].error));
    }
    return res && res[0] ? res[0].result : null;
  };

  let out = await runOnce();
  if (out && out.__needInject) {
    await chrome.scripting.executeScript({
      target: { tabId },
      world: "MAIN",
      files: ["actions.js"],
    });
    await chrome.scripting.executeScript({
      target: { tabId },
      world: "MAIN",
      func: (ver) => {
        globalThis.__dshRelayVer = ver;
      },
      args: [EXT_VERSION],
    });
    out = await runOnce();
  }
  return out && out.__ok ? out.value : null;
}

async function swDismissOverlays(tabId) {
  for (let i = 0; i < 3; i++) {
    const has = await runMainAction(tabId, "has_overlay_now", []);
    if (!has) return true;
    await runMainAction(tabId, "dismiss_overlay_step", [false]);
    await sleep(160);
    const step = await runMainAction(tabId, "dismiss_overlay_step", [true]);
    if (step && step.done) return true;
    if (step && step.clicked) await sleep(180);
  }
  return true;
}

async function swWaitForEditor(tabId, timeoutSec) {
  const deadline = Date.now() + (timeoutSec || 8) * 1000;
  while (Date.now() < deadline) {
    if (await runMainAction(tabId, "has_editor_now", [])) return true;
    await sleep(150);
  }
  return false;
}

async function swClickNewChat(tabId) {
  const clicked = await runMainAction(tabId, "click_new_chat_now", []);
  if (!clicked) return false;
  for (let i = 0; i < 15; i++) {
    await sleep(150);
    if (await runMainAction(tabId, "is_new_chat_ready_now", [])) {
      await sleep(120);
      return true;
    }
  }
  return false;
}

async function cdpDispatchClick(tabId, x, y) {
  const rx = Math.round(x);
  const ry = Math.round(y);
  await chrome.debugger.sendCommand({ tabId }, "Input.dispatchMouseEvent", { type: "mouseMoved", x: rx, y: ry });
  await chrome.debugger.sendCommand({ tabId }, "Input.dispatchMouseEvent", { type: "mousePressed", x: rx, y: ry, button: "left", clickCount: 1 });
  await chrome.debugger.sendCommand({ tabId }, "Input.dispatchMouseEvent", { type: "mouseReleased", x: rx, y: ry, button: "left", clickCount: 1 });
}

async function cdpDispatchKey(tabId, key, code, vk, modifiers = 0, text = "") {
  const down = {
    type: text ? "keyDown" : "rawKeyDown",
    key,
    code,
    modifiers,
    windowsVirtualKeyCode: vk,
    nativeVirtualKeyCode: vk,
  };
  if (text) {
    down.text = text;
    down.unmodifiedText = text;
  }
  await chrome.debugger.sendCommand({ tabId }, "Input.dispatchKeyEvent", down);
  await chrome.debugger.sendCommand({ tabId }, "Input.dispatchKeyEvent", {
    type: "keyUp",
    key,
    code,
    modifiers,
    windowsVirtualKeyCode: vk,
    nativeVirtualKeyCode: vk,
  });
}

async function cdpClearOverlays(tabId) {
  for (let i = 0; i < 3; i++) {
    const hasOv = await runMainAction(tabId, "has_overlay_now", []).catch(() => false);
    if (!hasOv) return true;
    await cdpDispatchKey(tabId, "Escape", "Escape", 27, 0).catch(() => {});
    await sleep(120);
    const stillOv = await runMainAction(tabId, "has_overlay_now", []).catch(() => false);
    if (!stillOv) return true;
    await cdpDispatchClick(tabId, 12, 12).catch(() => {});
    await sleep(140);
  }
  return !(await runMainAction(tabId, "has_overlay_now", []).catch(() => false));
}

async function cdpFillPrompt(tabId, prompt) {
  if (!chrome.debugger) return false;
  let attached = false;
  try {
    await chrome.debugger.attach({ tabId }, "1.3");
    attached = true;
    await chrome.debugger.sendCommand({ tabId }, "Emulation.setFocusEmulationEnabled", { enabled: true }).catch(() => {});
    const pos = await runMainAction(tabId, "get_send_target", []);
    if (pos && pos.ed) {
      await cdpDispatchClick(tabId, pos.ed.x, pos.ed.y);
    }
    await cdpDispatchKey(tabId, "a", "KeyA", 65, 2);
    await cdpDispatchKey(tabId, "Backspace", "Backspace", 8, 0);
    await chrome.debugger.sendCommand({ tabId }, "Input.insertText", { text: String(prompt || "") });
    return true;
  } catch (e) {
    return false;
  } finally {
    if (attached) {
      try {
        await chrome.debugger.detach({ tabId });
      } catch (e) {}
    }
  }
}

async function swFillPrompt(tabId, prompt) {
  if (String(prompt || "").length <= 16000) {
    if (await cdpFillPrompt(tabId, prompt)) {
      if (await runMainAction(tabId, "has_editor_now", [])) {
        return true;
      }
    }
  }
  if (await runMainAction(tabId, "fill_prompt_now", [prompt])) return true;
  if (String(prompt || "").length > 16000) {
    await sleep(250);
    return !!(await runMainAction(tabId, "fill_prompt_now", [prompt]));
  }
  return false;
}

async function swWaitCleared(tabId, beforeCount, timeoutMs = 2500, beforeUserCount = -1, hadAttachment = false) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    if (await runMainAction(tabId, "check_submitted_now", [beforeCount, beforeUserCount, !!hadAttachment])) return true;
    await sleep(100);
  }
  return !!(await runMainAction(tabId, "check_submitted_now", [beforeCount, beforeUserCount, !!hadAttachment]));
}

async function cdpClickAndEnter(tabId, beforeCount, beforeUserCount = -1, hadAttachment = false) {
  if (!chrome.debugger) return { ok: false, clicked: false, entered: false };
  let attached = false;
  let clicked = false;
  let entered = false;
  try {
    await chrome.debugger.attach({ tabId }, "1.3");
    attached = true;
    // Gemini's new UI ignores clicks/Enter when the background tab lacks focus.
    await chrome.debugger.sendCommand({ tabId }, "Emulation.setFocusEmulationEnabled", { enabled: true }).catch(() => {});
    await cdpClearOverlays(tabId);
    const pos = await runMainAction(tabId, "get_send_target", []);
    if (pos && Number.isFinite(pos.x) && Number.isFinite(pos.y)) {
      await cdpDispatchClick(tabId, pos.x, pos.y);
      clicked = true;
      const clickWaitMs = hadAttachment ? 8000 : 1800;
      if (await swWaitCleared(tabId, beforeCount, clickWaitMs, beforeUserCount, hadAttachment)) {
        return { ok: true, clicked: true, entered: false };
      }
    }
    if (hadAttachment && (await runMainAction(tabId, "is_upload_busy", []).catch(() => false))) {
      return { ok: false, clicked: false, entered: false, uploadBusy: true };
    }
    if (await runMainAction(tabId, "check_submitted_now", [beforeCount, beforeUserCount, !!hadAttachment])) {
      return { ok: true, clicked, entered };
    }
    if (hadAttachment && clicked) {
      const rePos = await runMainAction(tabId, "get_send_target", []).catch(() => null);
      if (!rePos || !Number.isFinite(rePos.x)) {
        const lateOk = await swWaitCleared(tabId, beforeCount, 3000, beforeUserCount, true);
        return { ok: lateOk, clicked: true, entered: false };
      }
    }
    if (!(await runMainAction(tabId, "check_submitted_now", [beforeCount, beforeUserCount, !!hadAttachment]))) {
      if (pos && pos.ed) {
        await cdpDispatchClick(tabId, pos.ed.x, pos.ed.y);
        await sleep(80);
      }
      await cdpDispatchKey(tabId, "Enter", "Enter", 13, 0, "\r");
      entered = true;
      const enterWaitMs = hadAttachment ? 6000 : 2000;
      const ok = await swWaitCleared(tabId, beforeCount, enterWaitMs, beforeUserCount, hadAttachment);
      return { ok, clicked, entered };
    }
    return { ok: true, clicked, entered };
  } catch (e) {
    return { ok: false, clicked, entered };
  } finally {
    if (attached) {
      try {
        await chrome.debugger.detach({ tabId });
      } catch (e) {}
    }
  }
}

async function cdpFillAndSubmit(tabId, prompt, beforeCount, beforeUserCount = -1, hadAttachment = false) {
  if (!chrome.debugger) return { ok: false, clicked: false, entered: false };
  let attached = false;
  let clicked = false;
  let entered = false;
  try {
    await chrome.debugger.attach({ tabId }, "1.3");
    attached = true;
    await chrome.debugger.sendCommand({ tabId }, "Emulation.setFocusEmulationEnabled", { enabled: true }).catch(() => {});
    await cdpClearOverlays(tabId);
    const pos0 = await runMainAction(tabId, "get_send_target", []);
    if (!pos0 || !pos0.ed) return { ok: false, clicked: false, entered: false };
    await cdpDispatchClick(tabId, pos0.ed.x, pos0.ed.y);
    await cdpDispatchKey(tabId, "a", "KeyA", 65, 2);
    await cdpDispatchKey(tabId, "Backspace", "Backspace", 8, 0);
    const textStr = String(prompt || "");
    await chrome.debugger.sendCommand({ tabId }, "Input.insertText", { text: textStr });

    let pos = null;
    for (let i = 0; i < 6; i++) {
      await sleep(i === 0 ? 60 : 80);
      pos = await runMainAction(tabId, "get_send_target", []);
      if (pos && Number.isFinite(pos.x) && Number.isFinite(pos.y)) break;
    }
    if (textStr.trim() && (!pos || !pos.has_text)) {
      // Background/occluded new-chat windows may drop CDP Input.insertText; fall back to DOM insert before submitting.
      const domFilled = await runMainAction(tabId, "fill_prompt_now", [textStr]).catch(() => false);
      if (!domFilled) return { ok: false, clicked: false, entered: false };
      for (let i = 0; i < 5; i++) {
        await sleep(80);
        pos = await runMainAction(tabId, "get_send_target", []);
        if (pos && Number.isFinite(pos.x) && Number.isFinite(pos.y)) break;
      }
    }
    if (pos && Number.isFinite(pos.x) && Number.isFinite(pos.y)) {
      await cdpDispatchClick(tabId, pos.x, pos.y);
      clicked = true;
      // Video/file submissions take significantly longer than plain text before Gemini clears the composer.
      // Wait patiently for confirmation so we never fire a duplicate Enter/submit on top of an in-flight video send.
      const clickWaitMs = hadAttachment ? 8000 : 1800;
      if (await swWaitCleared(tabId, beforeCount, clickWaitMs, beforeUserCount, hadAttachment)) {
        return { ok: true, clicked: true, entered: false };
      }
    }
    if (hadAttachment && (await runMainAction(tabId, "is_upload_busy", []).catch(() => false))) {
      return { ok: false, clicked: false, entered: false, uploadBusy: true };
    }
    if (await runMainAction(tabId, "check_submitted_now", [beforeCount, beforeUserCount, !!hadAttachment])) {
      return { ok: true, clicked, entered };
    }
    if (hadAttachment && clicked) {
      const rePos = await runMainAction(tabId, "get_send_target", []).catch(() => null);
      if (!rePos || !Number.isFinite(rePos.x)) {
        const lateOk = await swWaitCleared(tabId, beforeCount, 3000, beforeUserCount, true);
        return { ok: lateOk, clicked: true, entered: false };
      }
    }
    if (pos && pos.ed) {
      await cdpDispatchClick(tabId, pos.ed.x, pos.ed.y);
      await sleep(60);
    }
    await cdpDispatchKey(tabId, "Enter", "Enter", 13, 0, "\r");
    entered = true;
    const enterWaitMs = hadAttachment ? 6000 : 1800;
    let ok = await swWaitCleared(tabId, beforeCount, enterWaitMs, beforeUserCount, hadAttachment);
    if (!ok) {
      // Fallback: if CDP click + Enter both left the text in the editor with an enabled Send button
      // (seen on freshly opened /app windows), trigger a direct DOM click on the Send button once.
      const stillReady = !hadAttachment || (
        !(await runMainAction(tabId, "is_upload_busy", []).catch(() => false)) &&
        !!(await runMainAction(tabId, "get_send_target", []).catch(() => null))?.x
      );
      if (stillReady) {
        const step = await runMainAction(tabId, "try_submit_step", [false, false]).catch(() => null);
        if (step && step.clicked) {
          ok = await swWaitCleared(tabId, beforeCount, hadAttachment ? 5000 : 2200, beforeUserCount, hadAttachment);
        }
      }
    }
    return { ok, clicked, entered };
  } catch (e) {
    return { ok: false, clicked, entered };
  } finally {
    if (attached) {
      try {
        await chrome.debugger.detach({ tabId });
      } catch (e) {}
    }
  }
}

async function swSubmitPrompt(tabId, beforeCount, hasFocus = null, beforeUserCount = -1, hadAttachment = false) {
  let focused = hasFocus;
  let attFlag = hadAttachment;
  let uCnt = beforeUserCount;
  if (focused === null || uCnt < 0) {
    const pre = await runMainAction(tabId, "pre_submit_check", [beforeCount, false, false]).catch(() => null);
    if (pre && pre.ok) {
      if (focused === null) focused = !!pre.has_focus;
      if (uCnt < 0 && Number.isFinite(pre.before_user_count)) uCnt = pre.before_user_count;
      if (!attFlag && (pre.preview_count || 0) > 0) attFlag = true;
    } else if (focused === null) {
      const info = await runMainAction(tabId, "inspect_input", []).catch(() => null);
      focused = !!(info && info.has_focus);
    }
  }
  const waitMs = attFlag ? 8000 : 1800;
  if (focused) {
    let clicked = false;
    for (let i = 0; i < 4; i++) {
      const step = await runMainAction(tabId, "try_submit_step", [i === 2, false]);
      if (step && step.clicked) {
        clicked = true;
        break;
      }
      await sleep(150);
    }
    if (!clicked) {
      if (attFlag && (await runMainAction(tabId, "is_upload_busy", []).catch(() => false))) {
        return false;
      }
      await runMainAction(tabId, "try_submit_step", [false, true]);
    }
    if (await swWaitCleared(tabId, beforeCount, waitMs, uCnt, attFlag)) return true;
    if (attFlag && clicked) return false;
  }

  const cdpRes = await cdpClickAndEnter(tabId, beforeCount, uCnt, attFlag);
  if (cdpRes && cdpRes.ok) return true;
  if (await swWaitCleared(tabId, beforeCount, 2000, uCnt, attFlag)) return true;
  if (attFlag || (cdpRes && (cdpRes.clicked || cdpRes.entered || cdpRes.uploadBusy))) {
    return false;
  }

  await runMainAction(tabId, "try_submit_step", [true, false]);
  await sleep(150);
  const cdpRes2 = await cdpClickAndEnter(tabId, beforeCount, uCnt, false);
  if (cdpRes2 && cdpRes2.ok) return true;
  return await swWaitCleared(tabId, beforeCount, 2500, uCnt, false);
}

async function swPrepareAndSubmit(tabId, prompt, beforeCount, checkStale, requireNewChat, expectedUrl) {
  const attempt = async () => {
    const pre = await runMainAction(tabId, "pre_submit_check", [beforeCount, checkStale, requireNewChat, expectedUrl || ""]);
    if (!pre || !pre.ok) {
      return { ok: false, error: (pre && pre.error) || "NOT_LOGGED_IN" };
    }
    if (pre.has_overlay) {
      await swDismissOverlays(tabId);
    }
    if (!pre.has_editor) {
      const ready = await swWaitForEditor(tabId, 8.0);
      if (!ready) return { ok: false, error: "NO_EDITOR" };
    }
    const curBefore = Number.isFinite(pre.before_count) ? pre.before_count : 0;
    const curBeforeUser = Number.isFinite(pre.before_user_count) ? pre.before_user_count : -1;
    const hadAttachment = (pre.preview_count || 0) > 0;
    if (hadAttachment && pre.upload_busy) {
      return { ok: false, before_count: curBefore, error: "SUBMIT_FAILED", attempted_submit: false };
    }
    if (String(prompt || "").length <= 16000) {
      const fast = await cdpFillAndSubmit(tabId, prompt, curBefore, curBeforeUser, hadAttachment);
      if (fast && fast.ok) {
        return { ok: true, before_count: curBefore, error: "" };
      }
      if (fast && (fast.clicked || fast.entered || fast.uploadBusy)) {
        if (await runMainAction(tabId, "check_submitted_now", [curBefore, curBeforeUser, hadAttachment]).catch(() => false)) {
          return { ok: true, before_count: curBefore, error: "" };
        }
        if (hadAttachment || fast.uploadBusy) {
          return {
            ok: false,
            before_count: curBefore,
            error: "SUBMIT_FAILED",
            attempted_submit: !!(fast.clicked || fast.entered),
          };
        }
        // For plain text where editor still holds the unsubmitted prompt, try one DOM submit fallback before failing.
        const domStep = await runMainAction(tabId, "try_submit_step", [true, false]).catch(() => null);
        if (domStep && domStep.clicked && (await swWaitCleared(tabId, curBefore, 2200, curBeforeUser, false))) {
          return { ok: true, before_count: curBefore, error: "" };
        }
        return {
          ok: false,
          before_count: curBefore,
          error: "SUBMIT_FAILED",
          attempted_submit: true,
        };
      }
    }
    const pasted = await swFillPrompt(tabId, prompt);
    if (!pasted) {
      return { ok: false, error: "FILL_FAILED", before_count: curBefore };
    }
    const submitted = await swSubmitPrompt(tabId, curBefore, !!pre.has_focus, curBeforeUser, hadAttachment);
    return {
      ok: !!submitted,
      before_count: curBefore,
      error: submitted ? "" : "SUBMIT_FAILED",
      attempted_submit: true,
    };
  };

  return await attempt();
}

async function swCaptureMedia(tabId, captureImgs = true, captureSvgs = true, responseIdx = -1) {
  try {
    const tab = await chrome.tabs.get(tabId);
    await keepTabAwakeAndVisible(tabId, tab ? tab.windowId : null);
  } catch (e) {}
  const prep = await runMainAction(tabId, "prepare_capture_targets", [
    captureImgs !== false,
    captureSvgs !== false,
    typeof responseIdx === "number" ? responseIdx : -1,
  ]);
  const out = Array.isArray(prep && prep.ready) ? [...prep.ready] : [];
  const targets = Array.isArray(prep && prep.targets) ? prep.targets : [];
  if (targets.length === 0) {
    return out;
  }
  if (!chrome.debugger) {
    await runMainAction(tabId, "cleanup_capture_targets", []).catch(() => {});
    return out;
  }
  let attached = false;
  try {
    await chrome.debugger.attach({ tabId }, "1.3");
    attached = true;
    for (const t of targets) {
      const rect = await runMainAction(tabId, "scroll_and_measure_capture_target", [t.id]);
      if (!rect || rect.width < 16 || rect.height < 16) continue;
      const shot = await chrome.debugger.sendCommand({ tabId }, "Page.captureScreenshot", {
        format: "png",
        clip: {
          x: rect.x,
          y: rect.y,
          width: rect.width,
          height: rect.height,
          scale: 1,
        },
      });
      if (shot && shot.data) {
        out.push({
          prefix: t.prefix || "img",
          data_url: `data:image/png;base64,${shot.data}`,
        });
      }
    }
  } catch (e) {
    console.warn("[dsh-relay] swCaptureMedia failed:", e && e.message ? e.message : e);
  } finally {
    await runMainAction(tabId, "cleanup_capture_targets", []).catch(() => {});
    if (attached) {
      await chrome.debugger.detach({ tabId }).catch(() => {});
    }
  }
  return out;
}

async function swSwitchMenuTargets(tabId, targets) {
  const list = Array.isArray(targets) ? targets.filter(Boolean) : targets ? [targets] : [];
  if (!list.length) return { ok: false, error: "未指定目标模型" };
  try {
    const tab = await chrome.tabs.get(tabId);
    await keepTabAwakeAndVisible(tabId, tab ? tab.windowId : null);
  } catch (e) {}

  const initial = await runMainAction(tabId, "inspect_model_menu", [list]).catch(() => null);
  if (initial && !initial.menu_open && initial.target_current) {
    return { ok: true, current: initial.current, thinking: initial.thinking };
  }

  if (!chrome.debugger) {
    return await runMainAction(tabId, "switch_menu_targets", [list]);
  }

  let attached = false;
  try {
    await chrome.debugger.attach({ tabId }, "1.3");
    attached = true;
    await chrome.debugger.sendCommand({ tabId }, "Emulation.setFocusEmulationEnabled", { enabled: true }).catch(() => {});

    const inspect = async () => await runMainAction(tabId, "inspect_model_menu", [list]);
    const closeMenu = async () => {
      const curSt = await inspect().catch(() => null);
      if (curSt && curSt.menu_open) {
        await cdpDispatchKey(tabId, "Escape", "Escape", 27, 0).catch(() => {});
        await sleep(120);
        const still = await inspect().catch(() => null);
        if (still && still.menu_open) {
          await cdpDispatchClick(tabId, 12, 12).catch(() => {});
          await sleep(100);
        }
      }
    };
    const openMenu = async () => {
      let st = await inspect();
      if (st && st.menu_open) return st;
      const deadline = Date.now() + 10000;
      while (Date.now() < deadline) {
        st = await inspect();
        if (st && st.menu_open) return st;
        if (st && st.button && Number.isFinite(st.button.x) && Number.isFinite(st.button.y)) {
          await cdpDispatchClick(tabId, st.button.x, st.button.y).catch(() => {});
          for (let j = 0; j < 10; j++) {
            await sleep(80);
            st = await inspect();
            if (st && st.menu_open) return st;
          }
        }
        const clickedDom = await runMainAction(tabId, "click_model_menu_button", []).catch(() => false);
        if (clickedDom) {
          for (let j = 0; j < 8; j++) {
            await sleep(90);
            st = await inspect();
            if (st && st.menu_open) return st;
          }
        }
        await sleep(300);
      }
      return await inspect();
    };

    const expandThinkingSubmenu = async (curSt) => {
      let st = curSt;
      if (!st || !st.menu_open || !st.thinking_trigger) return st;
      if (st.match && (st.match.status === "already" || st.match.status === "disabled" || st.match.visible)) {
        return st;
      }
      const trig = st.thinking_trigger;
      if (Number.isFinite(trig.x) && Number.isFinite(trig.y)) {
        await chrome.debugger.sendCommand({ tabId }, "Input.dispatchMouseEvent", { type: "mouseMoved", x: trig.x, y: trig.y }).catch(() => {});
        await sleep(120);
        st = await inspect();
        if (st && st.match && st.match.visible) return st;
        await cdpDispatchClick(tabId, trig.x, trig.y).catch(() => {});
        for (let j = 0; j < 10; j++) {
          await sleep(80);
          st = await inspect();
          if (st && st.match && st.match.visible) return st;
        }
      }
      if (Number.isFinite(trig.index)) {
        await runMainAction(tabId, "click_model_menu_item", [trig.index]).catch(() => false);
        for (let j = 0; j < 8; j++) {
          await sleep(80);
          st = await inspect();
          if (st && st.match && st.match.visible) return st;
        }
      }
      return st;
    };

    let state = await openMenu();
    if (!state || !state.menu_open) {
      return { ok: false, error: "未找到页面上的模型切换按钮", menu_failed: true };
    }

    for (let attempt = 0; attempt < 5; attempt++) {
      if (state && state.target_is_effort && !state.match && state.thinking_trigger) {
        state = await expandThinkingSubmenu(state);
      }
      if (state && state.match) break;
      if (state && state.item_count > 0 && attempt >= 1 && state.menu_open && !state.needs_expand) break;
      await sleep(150);
      state = await openMenu();
    }

    if (!state || !state.match) {
      await closeMenu();
      if (!state || !state.item_count) {
        return { ok: false, error: "未找到页面上的模型切换按钮", menu_failed: true };
      }
      return {
        ok: false,
        error: `未找到模型: ${list[0]}`,
        current: state.current || "",
        thinking: state.thinking || "",
      };
    }

    if (state.match.status === "disabled") {
      await closeMenu();
      return {
        ok: false,
        error: `模型 ${state.match.matched || list[0]} 当前不可用或已锁定`,
        current: state.current || "",
        thinking: state.thinking || "",
      };
    }

    if (state.match.status === "already") {
      await closeMenu();
      return { ok: true, current: state.current || "", thinking: state.thinking || state.match.label || "" };
    }

    const clickTarget = async (m, useDomFallback) => {
      if (!useDomFallback && Number.isFinite(m.x) && Number.isFinite(m.y)) {
        await cdpDispatchClick(tabId, m.x, m.y);
      } else {
        await runMainAction(tabId, "click_model_menu_item", [m.index]);
      }
    };

    if (state.target_is_effort) {
      let verified = null;
      for (let retry = 0; retry < 2; retry++) {
        let curState = retry === 0 ? state : await openMenu();
        if (curState && curState.menu_open && (!curState.match || !curState.match.visible) && curState.thinking_trigger) {
          curState = await expandThinkingSubmenu(curState);
        }
        if (!curState || !curState.menu_open || !curState.match) break;
        if (curState.match.status === "already" || curState.thinking_key === state.target_effort_key) {
          verified = curState;
          break;
        }
        await clickTarget(curState.match, retry === 1);
        await sleep(260);
        let after = await inspect();
        if (!after || !after.menu_open) {
          after = await openMenu();
        }
        if (after && after.thinking_key === state.target_effort_key) {
          verified = after;
          break;
        }
        verified = after;
      }
      await closeMenu();
      if (verified && verified.thinking_key === state.target_effort_key) {
        return {
          ok: true,
          current: verified.current || state.current || "",
          thinking: verified.thinking || state.match.label || "",
        };
      }
      return {
        ok: false,
        error: `切换推理强度未生效（页面仍为 ${(verified && verified.thinking) || state.thinking || "原档位"}）`,
        current: (verified && verified.current) || state.current || "",
        thinking: (verified && verified.thinking) || state.thinking || "",
      };
    }

    await clickTarget(state.match, false);
    let after = null;
    for (let i = 0; i < 6; i++) {
      await sleep(140);
      after = await inspect();
      if (after && (!after.menu_open || (after.current && after.current !== state.current))) break;
    }
    if (after && after.menu_open && after.current === state.current && after.match && after.match.status === "ok") {
      await clickTarget(after.match, true);
      for (let i = 0; i < 5; i++) {
        await sleep(140);
        after = await inspect();
        if (after && (!after.menu_open || (after.current && after.current !== state.current))) break;
      }
    }
    let observedThinking = (after && after.menu_open && after.thinking) ? after.thinking : "";
    if (!observedThinking) {
      const checkSt = await openMenu().catch(() => null);
      if (checkSt && checkSt.menu_open) {
        observedThinking = checkSt.thinking || "";
      }
    }
    await closeMenu();
    const finalSt = await inspect().catch(() => after || state);
    return {
      ok: true,
      current: (finalSt && finalSt.current) || (after && after.current) || state.current || "",
      thinking: observedThinking || (finalSt && finalSt.thinking) || "",
    };
  } catch (e) {
    return await runMainAction(tabId, "switch_menu_targets", [list]);
  } finally {
    if (attached) {
      await chrome.debugger.detach({ tabId }).catch(() => {});
    }
  }
}

async function swListModels(tabId) {
  try {
    const tab = await chrome.tabs.get(tabId);
    await keepTabAwakeAndVisible(tabId, tab ? tab.windowId : null);
  } catch (e) {}

  if (!chrome.debugger) {
    return await runMainAction(tabId, "list_models", []);
  }

  let attached = false;
  try {
    await chrome.debugger.attach({ tabId }, "1.3");
    attached = true;
    await chrome.debugger.sendCommand({ tabId }, "Emulation.setFocusEmulationEnabled", { enabled: true }).catch(() => {});

    const inspect = async () => await runMainAction(tabId, "inspect_model_menu", [[]]);
    const closeMenu = async () => {
      for (let k = 0; k < 2; k++) {
        const curSt = await inspect().catch(() => null);
        if (!curSt || !curSt.menu_open) break;
        await cdpDispatchKey(tabId, "Escape", "Escape", 27, 0).catch(() => {});
        await sleep(100);
      }
      const still = await inspect().catch(() => null);
      if (still && still.menu_open) {
        await cdpDispatchClick(tabId, 12, 12).catch(() => {});
        await sleep(100);
      }
    };

    let st = await inspect();
    if (!st || !st.menu_open) {
      const deadline = Date.now() + 5000;
      while (Date.now() < deadline) {
        st = await inspect();
        if (st && st.menu_open) break;
        if (st && st.button && Number.isFinite(st.button.x) && Number.isFinite(st.button.y)) {
          await cdpDispatchClick(tabId, st.button.x, st.button.y).catch(() => {});
          for (let j = 0; j < 8; j++) {
            await sleep(80);
            st = await inspect();
            if (st && st.menu_open) break;
          }
          if (st && st.menu_open) break;
        }
        const clickedDom = await runMainAction(tabId, "click_model_menu_button", []).catch(() => false);
        if (clickedDom) {
          for (let j = 0; j < 8; j++) {
            await sleep(80);
            st = await inspect();
            if (st && st.menu_open) break;
          }
          if (st && st.menu_open) break;
        }
        await sleep(200);
      }
    }

    if (!st || !st.menu_open) {
      const cur = (st && st.current) || (await runMainAction(tabId, "read_current_model", []).catch(() => "")) || "Gemini";
      return { ok: true, current: cur, thinking: (st && st.thinking) || "", models: [{ name: cur, desc: "当前模型", selected: true, kind: "model" }] };
    }

    let collected = await runMainAction(tabId, "collect_model_menu_items", []);
    if (collected && collected.thinking_count === 0 && st.thinking_trigger) {
      const trig = st.thinking_trigger;
      if (Number.isFinite(trig.x) && Number.isFinite(trig.y)) {
        await chrome.debugger.sendCommand({ tabId }, "Input.dispatchMouseEvent", { type: "mouseMoved", x: trig.x, y: trig.y }).catch(() => {});
        await sleep(120);
        collected = await runMainAction(tabId, "collect_model_menu_items", []);
        if (!collected || collected.thinking_count === 0) {
          await cdpDispatchClick(tabId, trig.x, trig.y).catch(() => {});
          for (let j = 0; j < 10; j++) {
            await sleep(80);
            collected = await runMainAction(tabId, "collect_model_menu_items", []);
            if (collected && collected.thinking_count > 0) break;
          }
        }
      }
      if ((!collected || collected.thinking_count === 0) && Number.isFinite(trig.index)) {
        await runMainAction(tabId, "click_model_menu_item", [trig.index]).catch(() => false);
        for (let j = 0; j < 8; j++) {
          await sleep(80);
          collected = await runMainAction(tabId, "collect_model_menu_items", []);
          if (collected && collected.thinking_count > 0) break;
        }
      }
    }
    await closeMenu();
    if (collected && collected.ok) {
      return {
        ok: true,
        current: collected.current || st.current || "Gemini",
        thinking: collected.thinking || st.thinking || "",
        models: collected.models || [],
      };
    }
    return await runMainAction(tabId, "list_models", []);
  } catch (e) {
    return await runMainAction(tabId, "list_models", []);
  } finally {
    if (attached) {
      await chrome.debugger.detach({ tabId }).catch(() => {});
    }
  }
}

async function execAction(role, action, args) {
  const list = Array.isArray(args) ? args : [];
  const info = await ensureTab(role);
  let value;
  if (action === "prepare_and_submit") {
    value = await swPrepareAndSubmit(info.tabId, list[0], list[1], list[2], list[3], list[4] || "");
  } else if (action === "submit_prompt") {
    value = await swSubmitPrompt(info.tabId, list[0]);
  } else if (action === "fill_prompt") {
    value = await swFillPrompt(info.tabId, list[0]);
  } else if (action === "wait_for_editor") {
    value = await swWaitForEditor(info.tabId, list[0]);
  } else if (action === "dismiss_overlays") {
    value = await swDismissOverlays(info.tabId);
  } else if (action === "click_new_chat") {
    value = await swClickNewChat(info.tabId);
  } else if (action === "capture_media") {
    value = await swCaptureMedia(info.tabId, list[0], list[1], list[2]);
  } else if (action === "switch_menu_targets") {
    value = await swSwitchMenuTargets(info.tabId, list[0]);
  } else if (action === "list_models") {
    value = await swListModels(info.tabId);
  } else {
    if (typeof PAGE_ACTIONS[action] !== "function") {
      throw new Error(`Unknown action: ${action}`);
    }
    value = await runMainAction(info.tabId, action, list);
  }
  const tab = await chrome.tabs.get(info.tabId);
  return { __url: tab.url || "", value };
}

async function blobToDataUrl(blob) {
  return await new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || ""));
    reader.onerror = () => reject(reader.error || new Error("读取文件失败"));
    reader.readAsDataURL(blob);
  });
}

async function fetchHubFileAsMeta(item) {
  const res = await fetch(`${RELAY_BASE}/api/ext/file/${encodeURIComponent(item.file_id)}`, {
    method: "GET",
    headers: { Authorization: `Bearer ${EXT_TOKEN}` },
    cache: "no-store",
  });
  if (!res.ok) {
    throw new Error(`拉取本地附件失败 (${res.status})`);
  }
  const blob = await res.blob();
  const dataUrl = await blobToDataUrl(blob);
  return {
    filename: item.filename || "file.bin",
    mime: item.mime || blob.type || "application/octet-stream",
    dataUrl,
    size: blob.size,
  };
}

async function uploadFiles(role, files) {
  const info = await ensureTab(role);
  const prepared = await Promise.all((files || []).map((f) => fetchHubFileAsMeta(f)));
  const totalBytes = prepared.reduce((acc, item) => acc + (item.size || 0), 0);
  if (prepared.length > 1 && totalBytes > 24 * 1024 * 1024) {
    for (const item of prepared) {
      const res = await chrome.scripting.executeScript({
        target: { tabId: info.tabId },
        world: "MAIN",
        func: PAGE_ACTIONS.set_files_input,
        args: [[{ filename: item.filename, mime: item.mime, dataUrl: item.dataUrl }]],
      });
      if (res && res[0] && res[0].error) {
        throw new Error(res[0].error.message || JSON.stringify(res[0].error));
      }
      const out = res && res[0] ? res[0].result : null;
      if (!out || !out.ok) return out || { ok: false, error: "文件上传脚本未返回" };
    }
    return { ok: true };
  }
  const argsList = prepared.map((item) => ({ filename: item.filename, mime: item.mime, dataUrl: item.dataUrl }));
  const res = await chrome.scripting.executeScript({
    target: { tabId: info.tabId },
    world: "MAIN",
    func: PAGE_ACTIONS.set_files_input,
    args: [argsList],
  });
  if (res && res[0] && res[0].error) {
    throw new Error(res[0].error.message || JSON.stringify(res[0].error));
  }
  const out = res && res[0] ? res[0].result : { ok: false, error: "文件上传脚本未返回" };
  if (out && out.ok && chrome.debugger) {
    const hasOv = await runMainAction(info.tabId, "has_overlay_now", []).catch(() => false);
    if (hasOv) {
      let attached = false;
      try {
        await chrome.debugger.attach({ tabId: info.tabId }, "1.3");
        attached = true;
        await cdpClearOverlays(info.tabId);
      } catch (e) {
      } finally {
        if (attached) await chrome.debugger.detach({ tabId: info.tabId }).catch(() => {});
      }
    }
  }
  return out;
}

async function uploadFile(role, filename, mime, b64) {
  const info = await ensureTab(role);
  const res = await chrome.scripting.executeScript({
    target: { tabId: info.tabId },
    world: "MAIN",
    func: PAGE_ACTIONS.set_files_input,
    args: [[{ filename, mime, b64 }]],
  });
  if (res && res[0] && res[0].error) {
    throw new Error(res[0].error.message || JSON.stringify(res[0].error));
  }
  const out = res && res[0] ? res[0].result : { ok: false, error: "文件上传脚本未返回" };
  if (out && out.ok && chrome.debugger) {
    const hasOv = await runMainAction(info.tabId, "has_overlay_now", []).catch(() => false);
    if (hasOv) {
      let attached = false;
      try {
        await chrome.debugger.attach({ tabId: info.tabId }, "1.3");
        attached = true;
        await cdpClearOverlays(info.tabId);
      } catch (e) {
      } finally {
        if (attached) await chrome.debugger.detach({ tabId: info.tabId }).catch(() => {});
      }
    }
  }
  return out;
}

async function sendResult(id, ok, result, error) {
  await fetch(`${RELAY_BASE}/api/ext/result`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${EXT_TOKEN}`,
    },
    body: JSON.stringify({ id, ok, result: ok ? result : null, error: ok ? "" : String(error || "error") }),
  });
}

async function handleCommand(cmd) {
  const slot = getSlotKey(cmd);
  try {
    let out;
    if (cmd.op === "ensure_tab") {
      out = await ensureTab(slot, cmd.url);
    } else if (cmd.op === "goto") {
      out = await gotoTab(slot, cmd.url);
    } else if (cmd.op === "reload") {
      out = await reloadTab(slot);
    } else if (cmd.op === "close_slot") {
      out = await closeSlotTab(cmd.slot || slot);
    } else if (cmd.op === "exec") {
      out = await execAction(slot, cmd.action, cmd.args);
    } else if (cmd.op === "upload_file") {
      out = await uploadFile(slot, cmd.filename, cmd.mime, cmd.b64);
    } else if (cmd.op === "upload_files") {
      out = await uploadFiles(slot, cmd.files);
    } else if (cmd.op === "reload_ext") {
      await sendResult(cmd.id, true, { reloading: true }, "");
      chrome.runtime.reload();
      return;
    } else {
      throw new Error(`Unsupported op: ${cmd.op}`);
    }
    await sendResult(cmd.id, true, out, "");
  } catch (e) {
    await sendResult(cmd.id, false, null, e && e.message ? e.message : String(e));
  }
}

async function startPollLoop() {
  if (pollRunning) return;
  pollRunning = true;
  let backoffMs = 1500;
  try {
    while (true) {
      try {
        const res = await fetch(`${RELAY_BASE}/api/ext/poll`, {
          method: "GET",
          headers: {
            Authorization: `Bearer ${EXT_TOKEN}`,
            "X-Ext-Version": EXT_VERSION,
          },
          cache: "no-store",
        });
        if (!res.ok) {
          await sleep(backoffMs);
          backoffMs = Math.min(backoffMs * 1.5, 6000);
          continue;
        }
        backoffMs = 1500;
        const data = await res.json();
        if (data && data.cmd && data.cmd.id) {
          void handleCommand(data.cmd);
        }
      } catch (e) {
        await sleep(backoffMs);
        backoffMs = Math.min(backoffMs * 1.5, 6000);
      }
    }
  } finally {
    pollRunning = false;
  }
}

function ensureKeepaliveAlarm() {
  chrome.alarms.create("relay_keepalive", { periodInMinutes: 0.5 });
}

chrome.runtime.onInstalled.addListener(() => {
  ensureKeepaliveAlarm();
  void startPollLoop();
});

chrome.runtime.onStartup.addListener(() => {
  ensureKeepaliveAlarm();
  void startPollLoop();
});

chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm && alarm.name === "relay_keepalive") {
    void startPollLoop();
  }
});

ensureKeepaliveAlarm();
void startPollLoop();
