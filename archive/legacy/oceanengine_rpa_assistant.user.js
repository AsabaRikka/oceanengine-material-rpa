// ==UserScript==
// @name         巨量引擎素材起量RPA助手
// @namespace    https://local.codex/
// @version      1.3.1
// @description  按账户ID顺序批量创建素材起量任务。
// @match        https://ad.oceanengine.com/*
// @grant        none
// ==/UserScript==

(function () {
  "use strict";

  const CONFIG = {
    projectKeyword: "ubmax-我真没想逆袭啊-xhy",
    materialScaleText: "素材起量",
    newTaskText: "新建任务",
    newTaskDialogTitle: "新建素材起量调控任务",
    allMaterialText: "全部素材",
    budgetLabel: "起量预算",
    durationLabel: "调控时长",
    successText: "任务创建成功",
    failureText: "创建失败",
    viewDataText: "查看数据",
    defaultBudget: "99999",
    defaultDuration: "24",
    manageUrlPrefix: "https://ad.oceanengine.com/ad/web/std/manage?aadvid=",
    storageKey: "oe-rpa-assistant-v3",
  };

  const PANEL_ID = "oe-rpa-panel";
  const STYLE_ID = "oe-rpa-style";
  const HIGHLIGHT_CLASS = "oe-rpa-highlight";

  let activeRun = readHashState() || loadStoredRun();
  let stepStartedAt = 0;

  injectStyle();
  const panel = createPanel();
  document.body.appendChild(panel);
  hydratePanel();
  renderProgress();

  if (activeRun && activeRun.autoContinue) {
    window.setTimeout(() => continueRun().catch(handleFatalError), 800);
  }

  function createPanel() {
    const root = document.createElement("section");
    root.id = PANEL_ID;
    root.innerHTML = `
      <div class="oe-rpa-header">
        <div>
          <div class="oe-rpa-title">素材起量RPA助手</div>
          <div class="oe-rpa-subtitle">输入账户ID后依次执行，灰色新建任务自动跳过</div>
        </div>
        <button type="button" class="oe-rpa-icon" data-action="toggle">收起</button>
      </div>
      <div class="oe-rpa-body">
        <label class="oe-rpa-label">
          账户ID列表
          <textarea class="oe-rpa-textarea" data-field="accounts" placeholder="每行一个账户ID，例如：
1868934908137162
1868935056731210
1868934691983956"></textarea>
        </label>
        <div class="oe-rpa-grid">
          <label class="oe-rpa-label">
            起量预算
            <input class="oe-rpa-input" data-field="budget" value="${CONFIG.defaultBudget}" />
          </label>
          <label class="oe-rpa-label">
            调控时长
            <input class="oe-rpa-input" data-field="duration" value="${CONFIG.defaultDuration}" />
          </label>
        </div>
        <div class="oe-rpa-actions">
          <button type="button" data-action="start">开始执行</button>
          <button type="button" data-action="resume" class="oe-rpa-secondary">继续当前任务</button>
          <button type="button" data-action="clear" class="oe-rpa-secondary">清空进度</button>
        </div>
        <div class="oe-rpa-current" data-role="current">等待开始</div>
        <div class="oe-rpa-progress" data-role="progress"></div>
        <div class="oe-rpa-log" data-role="log"></div>
      </div>
    `;

    root.querySelector('[data-action="toggle"]').addEventListener("click", () => {
      root.classList.toggle("is-collapsed");
      root.querySelector('[data-action="toggle"]').textContent = root.classList.contains("is-collapsed") ? "展开" : "收起";
    });
    root.querySelector('[data-action="start"]').addEventListener("click", startFromPanel);
    root.querySelector('[data-action="resume"]').addEventListener("click", () => continueRun().catch(handleFatalError));
    root.querySelector('[data-action="clear"]').addEventListener("click", clearRun);
    root.querySelectorAll("textarea, input").forEach((field) => {
      field.addEventListener("change", savePanelDefaults);
      field.addEventListener("blur", savePanelDefaults);
    });

    return root;
  }

  function injectStyle() {
    if (document.getElementById(STYLE_ID)) return;
    const style = document.createElement("style");
    style.id = STYLE_ID;
    style.textContent = `
      #${PANEL_ID} {
        position: fixed;
        right: 16px;
        bottom: 16px;
        z-index: 2147483647;
        width: 380px;
        max-height: min(760px, calc(100vh - 32px));
        display: flex;
        flex-direction: column;
        overflow: hidden;
        color: #172033;
        background: #ffffff;
        border: 1px solid #d8e1ec;
        border-radius: 10px;
        box-shadow: 0 18px 40px rgba(25, 42, 70, 0.18);
        font: 13px/1.5 -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      }
      #${PANEL_ID}.is-collapsed .oe-rpa-body {
        display: none;
      }
      #${PANEL_ID} .oe-rpa-header {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 12px;
        padding: 12px 14px;
        background: #f5f8fc;
        border-bottom: 1px solid #e5edf6;
      }
      #${PANEL_ID} .oe-rpa-title {
        font-size: 15px;
        font-weight: 700;
      }
      #${PANEL_ID} .oe-rpa-subtitle {
        margin-top: 2px;
        color: #607086;
        font-size: 12px;
      }
      #${PANEL_ID} .oe-rpa-body {
        overflow: auto;
        padding: 12px 14px 14px;
      }
      #${PANEL_ID} .oe-rpa-label {
        display: grid;
        gap: 6px;
        color: #37465c;
        font-weight: 650;
      }
      #${PANEL_ID} .oe-rpa-textarea,
      #${PANEL_ID} .oe-rpa-input {
        width: 100%;
        box-sizing: border-box;
        border: 1px solid #ccd7e5;
        border-radius: 8px;
        padding: 8px 10px;
        color: #152033;
        background: #fff;
        font: inherit;
        font-weight: 500;
      }
      #${PANEL_ID} .oe-rpa-textarea {
        min-height: 104px;
        resize: vertical;
      }
      #${PANEL_ID} .oe-rpa-grid {
        display: grid;
        grid-template-columns: 1fr 1fr;
        gap: 10px;
        margin-top: 10px;
      }
      #${PANEL_ID} .oe-rpa-actions {
        display: grid;
        grid-template-columns: 1fr 1fr 1fr;
        gap: 8px;
        margin-top: 12px;
      }
      #${PANEL_ID} button {
        border: 0;
        border-radius: 8px;
        padding: 8px 10px;
        cursor: pointer;
        background: #1769e0;
        color: #ffffff;
        font: inherit;
        font-weight: 700;
      }
      #${PANEL_ID} button.oe-rpa-secondary,
      #${PANEL_ID} .oe-rpa-icon {
        background: #eef3f8;
        color: #2f4662;
      }
      #${PANEL_ID} .oe-rpa-current {
        margin-top: 12px;
        padding: 8px 10px;
        border-radius: 8px;
        background: #f7f9fc;
        color: #2d405a;
        font-weight: 650;
      }
      #${PANEL_ID} .oe-rpa-progress {
        display: grid;
        gap: 6px;
        margin-top: 10px;
      }
      #${PANEL_ID} .oe-rpa-item {
        border: 1px solid #e1e8f1;
        border-radius: 8px;
        padding: 8px 10px;
        background: #fff;
      }
      #${PANEL_ID} .oe-rpa-item-title {
        display: flex;
        justify-content: space-between;
        gap: 8px;
        font-weight: 700;
      }
      #${PANEL_ID} .oe-rpa-item-meta {
        margin-top: 4px;
        color: #607086;
        font-size: 12px;
      }
      #${PANEL_ID} .oe-rpa-status-running { color: #1769e0; }
      #${PANEL_ID} .oe-rpa-status-done { color: #16833a; }
      #${PANEL_ID} .oe-rpa-status-skip { color: #a36a00; }
      #${PANEL_ID} .oe-rpa-status-error { color: #bd2d2d; }
      #${PANEL_ID} .oe-rpa-log {
        max-height: 150px;
        overflow: auto;
        margin-top: 10px;
        padding: 8px 10px;
        border-radius: 8px;
        background: #101827;
        color: #dbe6f3;
        white-space: pre-wrap;
        font-size: 12px;
      }
      .${HIGHLIGHT_CLASS} {
        outline: 2px solid #1769e0 !important;
        outline-offset: 2px !important;
      }
    `;
    document.head.appendChild(style);
  }

  async function startFromPanel() {
    const accounts = parseAccountInput(getField("accounts").value);
    if (!accounts.length) {
      setCurrent("请先输入账户ID，每行一个。");
      return;
    }

    activeRun = {
      autoContinue: true,
      createdAt: Date.now(),
      budget: normalizeText(getField("budget").value) || CONFIG.defaultBudget,
      duration: normalizeText(getField("duration").value) || CONFIG.defaultDuration,
      queue: accounts.map((value) => ({
        input: value,
        accountId: value,
        phase: "opening",
        status: "等待中",
        steps: [],
      })),
      index: 0,
    };

    saveRun();
    renderProgress();
    await continueRun();
  }

  async function continueRun() {
    if (!activeRun) {
      setCurrent("没有正在执行的任务。");
      return;
    }

    const item = activeRun.queue[activeRun.index];
    if (!item) {
      setCurrent("全部账户已处理完成。");
      activeRun.autoContinue = false;
      saveRun();
      renderProgress();
      return;
    }

    if (item.phase === "opening") {
      openManagePage(item);
      return;
    }

    if (isManagePage() && item.phase === "processing") {
      completeOpenLinkStep(item);
      await processManagePage(item);
      activeRun.index += 1;
      saveRun();
      renderProgress();

      const next = activeRun.queue[activeRun.index];
      if (next) {
        openManagePage(next);
      } else {
        activeRun.autoContinue = false;
        saveRun();
        setCurrent("全部账户已处理完成。");
      }
      return;
    }

    openManagePage(item);
  }

  async function processManagePage(item) {
    item.status = "执行中";
    renderProgress();

    const scaleOpened = await runTimedStep(item, "打开素材起量菜单", async () => {
      await openMaterialScaleMenu();
      return true;
    });
    if (!scaleOpened) return;

    const canCreate = await runTimedStep(item, "检查新建任务是否可点", async () => {
      const state = getNewTaskMenuState();
      if (!state.exists) throw new Error("没有找到新建任务");
      return !state.disabled;
    });
    if (!canCreate) {
      item.status = "已跳过";
      addStep(item, "跳过账户", "跳过", "新建任务为灰色，不执行该账户");
      renderProgress();
      return;
    }

    const createdDialog = await runTimedStep(item, "点击新建任务", async () => {
      const menu = getNewTaskMenuState();
      if (!menu.exists || menu.disabled) return false;
      flash(menu.element);
      strongClickElement(menu.element);
      await waitForElement(() => findVisibleTextElement(CONFIG.newTaskDialogTitle), {
        timeoutMs: 10000,
        label: CONFIG.newTaskDialogTitle,
      });
      return true;
    });
    if (!createdDialog) {
      item.status = "已跳过";
      addStep(item, "跳过账户", "跳过", "新建任务不可点击");
      renderProgress();
      return;
    }

    await runTimedStep(item, "选择全部素材", async () => {
      const allMaterial = await waitForElement(() => findClickableByExactText(CONFIG.allMaterialText), {
        timeoutMs: 10000,
        label: CONFIG.allMaterialText,
      });
      flash(allMaterial);
      clickElement(allMaterial);
      await delay(250);
    });

    await runTimedStep(item, `填写预算 ${activeRun.budget}`, async () => {
      const budgetInput = await waitForElement(() => findInputAfterLabel(CONFIG.budgetLabel), {
        timeoutMs: 10000,
        label: CONFIG.budgetLabel,
      });
      fillInput(budgetInput, activeRun.budget);
    });

    await runTimedStep(item, `填写调控时长 ${activeRun.duration}`, async () => {
      const durationInput = await waitForElement(() => findInputAfterLabel(CONFIG.durationLabel), {
        timeoutMs: 10000,
        label: CONFIG.durationLabel,
      });
      fillInput(durationInput, activeRun.duration);
    });

    await runTimedStep(item, "点击确定并等待结果", async () => {
      const confirmButton = await waitForElement(() => findClickableByExactText("确定"), {
        timeoutMs: 10000,
        label: "确定",
      });
      flash(confirmButton);
      clickElement(confirmButton);
      await waitForTaskSubmitResult();
    });

    item.status = "已完成";
    renderProgress();
  }

  async function runTimedStep(item, stepName, action) {
    stepStartedAt = Date.now();
    setCurrent(`${displayAccount(item)}：${stepName}...`);
    addStep(item, stepName, "进行中", "");
    renderProgress();

    try {
      const result = await action();
      updateLastStep(item, "完成", Date.now() - stepStartedAt, "");
      renderProgress();
      return result;
    } catch (error) {
      item.status = "失败";
      updateLastStep(item, "失败", Date.now() - stepStartedAt, error.message);
      renderProgress();
      throw error;
    }
  }

  function addStep(item, name, status, note) {
    item.steps.push({
      name,
      status,
      note: note || "",
      elapsedMs: 0,
      at: Date.now(),
    });
  }

  function updateLastStep(item, status, elapsedMs, note) {
    const step = item.steps[item.steps.length - 1];
    if (!step) return;
    step.status = status;
    step.elapsedMs = elapsedMs;
    step.note = note || "";
  }

  function openManagePage(item) {
    if (!item.accountId) throw new Error(`账户缺少ID：${item.input}`);
    const url = `${CONFIG.manageUrlPrefix}${item.accountId}`;
    item.status = "跳转中";
    item.phase = "processing";
    item.openStartedAt = Date.now();
    addStep(item, "打开账户链接", "进行中", url);
    setCurrent(`${displayAccount(item)}：打开账户链接...`);
    renderProgress();
    saveRun();
    location.href = withRunHash(url);
  }

  async function openMaterialScaleMenu() {
    let lastError = "";
    for (let attempt = 1; attempt <= 3; attempt += 1) {
      closeVisibleDropdowns();
      const scaleButton = await waitForElement(findMaterialScaleButton, {
        timeoutMs: 20000,
        label: CONFIG.materialScaleText,
      });
      scaleButton.scrollIntoView({ block: "center", inline: "center" });
      await delay(250);
      flash(scaleButton);

      if (attempt === 1) {
        clickElement(scaleButton);
      } else if (attempt === 2) {
        strongClickElement(scaleButton);
      } else {
        clickByCenterPoint(scaleButton);
        await delay(150);
        focusAndPressEnter(scaleButton);
      }

      const menuReady = await waitForMenuOpen(3500);
      if (menuReady) return true;
      lastError = `第 ${attempt} 次点击后未出现“${CONFIG.newTaskText}”菜单项；${getDropdownDebugInfo(scaleButton)}`;
    }
    throw new Error(lastError || `没有打开${CONFIG.materialScaleText}菜单`);
  }

  async function waitForMenuOpen(timeoutMs) {
    const startedAt = Date.now();
    while (Date.now() - startedAt < timeoutMs) {
      if (findMenuItemByExactText(CONFIG.newTaskText) || findMenuItemByExactText(CONFIG.viewDataText)) return true;
      await delay(150);
    }
    return false;
  }

  function completeOpenLinkStep(item) {
    const step = (item.steps || []).find((entry) => entry.name === "打开账户链接" && entry.status === "进行中");
    if (!step) return;
    step.status = "完成";
    step.elapsedMs = item.openStartedAt ? Date.now() - item.openStartedAt : 0;
    step.note = `${CONFIG.manageUrlPrefix}${item.accountId}`;
    delete item.openStartedAt;
    saveRun();
    renderProgress();
  }

  function findMaterialScaleButton() {
    const rows = Array.from(document.querySelectorAll("[role='row'], tr, .arco-table-tr, [class*='table-row'], .ovui-tr"));
    const projectRow = rows.find((row) => normalizeText(row.textContent).includes(CONFIG.projectKeyword));
    const scope = projectRow || document;
    const dropdown = Array.from(scope.querySelectorAll('[data-auto-id="oc-dropdown"], .oc-dropdown-wrapper'))
      .find((item) => normalizeText(item.textContent) === CONFIG.materialScaleText && isVisible(item));
    if (dropdown) {
      const button = dropdown.querySelector('button[data-auto-id="OCDropdownButton"], button, [role="button"]');
      if (button && isVisible(button)) return button;
    }

    const buttons = Array.from(scope.querySelectorAll('button[data-auto-id="OCDropdownButton"], button, [role="button"]'));
    const buttonHit = buttons.find((item) => normalizeText(item.textContent) === CONFIG.materialScaleText && isVisible(item));
    if (buttonHit) return buttonHit;

    const candidates = Array.from(scope.querySelectorAll("button, [role='button'], a, span, div"));
    const hit = candidates.find((item) => normalizeText(item.textContent) === CONFIG.materialScaleText && isVisible(item));
    return hit ? closestClickable(hit) : findClickableByExactText(CONFIG.materialScaleText);
  }

  function getNewTaskMenuState() {
    const item = findMenuItemByExactText(CONFIG.newTaskText);
    if (!item) return { exists: false, disabled: true, element: null };
    const style = window.getComputedStyle(item);
    const className = String(item.className || "");
    const disabled =
      item.disabled === true ||
      item.getAttribute("aria-disabled") === "true" ||
      className.toLowerCase().includes("disabled") ||
      style.cursor === "not-allowed";
    return { exists: true, disabled, element: item };
  }

  function findMenuItemByExactText(text) {
    const visiblePoppers = Array.from(document.querySelectorAll('.ovui-dropdown__popper--show, .ovui-dropdown-content, [role="menu"], [class*="dropdown"][class*="show"]'))
      .filter(isVisible);
    const scopes = visiblePoppers.length ? visiblePoppers : [document];

    for (const scope of scopes) {
      const exactOceanItem = Array.from(scope.querySelectorAll('[data-auto-id^="OCDropdownItem_"], .ovui-dropdown-item, [role="menuitem"], li, button, [role="button"]'))
        .find((item) => normalizeText(item.textContent) === text && isVisible(item));
      if (exactOceanItem) return exactOceanItem;
    }

    const candidates = Array.from(document.querySelectorAll('[data-auto-id^="OCDropdownItem_"], .ovui-dropdown-item, button, [role="button"], li, div, span'));
    return candidates.find((item) => normalizeText(item.textContent) === text && isVisible(item)) || null;
  }

  function findClickableByExactText(text) {
    const textElement = findVisibleTextElement(text);
    return textElement ? closestClickable(textElement) : null;
  }

  function closestClickable(element) {
    return element.closest("button, [role='button'], a") || element;
  }

  function findInputAfterLabel(labelText) {
    const label = findVisibleTextElement(labelText);
    if (!label) return null;

    const root = label.closest(".arco-form-item, .ant-form-item, [class*='form-item'], [class*='FormItem']") || label.parentElement;
    const scopedInput = root ? Array.from(root.querySelectorAll("input")).find(isEditableInput) : null;
    if (scopedInput) return scopedInput;

    const allInputs = Array.from(document.querySelectorAll("input")).filter(isEditableInput);
    const labelRect = label.getBoundingClientRect();
    return allInputs.find((input) => {
      const rect = input.getBoundingClientRect();
      return rect.top >= labelRect.top - 8 && rect.left > labelRect.left;
    }) || null;
  }

  async function waitForTaskSubmitResult() {
    const startedAt = Date.now();
    while (Date.now() - startedAt < 20000) {
      const success = findTextContains(CONFIG.successText);
      if (success) return success;

      const failure = findTextContains(CONFIG.failureText);
      if (failure) throw new Error(normalizeText(failure.textContent) || CONFIG.failureText);

      const dialog = findVisibleTextElement(CONFIG.newTaskDialogTitle);
      if (!dialog) return document.body;

      await delay(300);
    }
    throw new Error(`没有确认到提交结果：${CONFIG.successText}`);
  }

  function findTextContains(text) {
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_ELEMENT);
    let current = walker.currentNode;
    while (current) {
      if (current instanceof HTMLElement && isVisible(current) && normalizeText(current.textContent).includes(text)) {
        return current;
      }
      current = walker.nextNode();
    }
    return null;
  }

  function findVisibleTextElement(text) {
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_ELEMENT);
    let current = walker.currentNode;
    while (current) {
      if (current instanceof HTMLElement && isVisible(current) && normalizeText(current.textContent) === text) {
        return current;
      }
      current = walker.nextNode();
    }
    return null;
  }

  async function waitForElement(getter, options) {
    const timeoutMs = options.timeoutMs || 10000;
    const startedAt = Date.now();
    while (Date.now() - startedAt < timeoutMs) {
      const element = getter();
      if (element && isVisible(element)) return element;
      await delay(250);
    }
    throw new Error(`找不到元素：${options.label || "未知元素"}`);
  }

  function fillInput(input, value) {
    input.focus();
    input.value = "";
    input.dispatchEvent(new Event("input", { bubbles: true }));
    input.value = value;
    input.dispatchEvent(new Event("input", { bubbles: true }));
    input.dispatchEvent(new Event("change", { bubbles: true }));
  }

  function clickElement(element) {
    const rect = element.getBoundingClientRect();
    const options = {
      bubbles: true,
      cancelable: true,
      view: window,
      clientX: rect.left + rect.width / 2,
      clientY: rect.top + rect.height / 2,
    };
    element.dispatchEvent(new MouseEvent("mouseover", options));
    element.dispatchEvent(new MouseEvent("mousedown", options));
    element.dispatchEvent(new MouseEvent("mouseup", options));
    element.dispatchEvent(new MouseEvent("click", options));
  }

  function strongClickElement(element) {
    const target = clickablePointTarget(element);
    const rect = target.getBoundingClientRect();
    const options = {
      bubbles: true,
      cancelable: true,
      composed: true,
      view: window,
      clientX: rect.left + rect.width / 2,
      clientY: rect.top + rect.height / 2,
      pointerId: 1,
      pointerType: "mouse",
      isPrimary: true,
      button: 0,
      buttons: 1,
    };

    target.dispatchEvent(new PointerEvent("pointerover", options));
    target.dispatchEvent(new PointerEvent("pointerenter", options));
    target.dispatchEvent(new MouseEvent("mouseover", options));
    target.dispatchEvent(new PointerEvent("pointerdown", options));
    target.dispatchEvent(new MouseEvent("mousedown", options));
    target.dispatchEvent(new PointerEvent("pointerup", { ...options, buttons: 0 }));
    target.dispatchEvent(new MouseEvent("mouseup", { ...options, buttons: 0 }));
    target.dispatchEvent(new MouseEvent("click", { ...options, buttons: 0 }));

    if (typeof target.click === "function") target.click();
  }

  function clickByCenterPoint(element) {
    const rect = element.getBoundingClientRect();
    const x = rect.left + rect.width / 2;
    const y = rect.top + rect.height / 2;
    const pointTarget = document.elementFromPoint(x, y);
    strongClickElement(pointTarget instanceof HTMLElement ? pointTarget : element);
  }

  function focusAndPressEnter(element) {
    const target = clickablePointTarget(element);
    if (typeof target.focus === "function") target.focus();
    target.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", code: "Enter", bubbles: true, cancelable: true }));
    target.dispatchEvent(new KeyboardEvent("keyup", { key: "Enter", code: "Enter", bubbles: true, cancelable: true }));
  }

  function clickablePointTarget(element) {
    return element.closest('button[data-auto-id="OCDropdownButton"], button, [role="button"], .ovui-dropdown-item, .ovui-btn, [class*="button"], [class*="dropdown"]') || element;
  }

  function closeVisibleDropdowns() {
    if (!document.querySelector(".ovui-dropdown__popper--show")) return;
    document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", code: "Escape", bubbles: true, cancelable: true }));
    document.dispatchEvent(new KeyboardEvent("keyup", { key: "Escape", code: "Escape", bubbles: true, cancelable: true }));
  }

  function getDropdownDebugInfo(button) {
    const rect = button && button.getBoundingClientRect ? button.getBoundingClientRect() : null;
    const buttonInfo = rect
      ? `按钮坐标 x=${Math.round(rect.left)}, y=${Math.round(rect.top)}, w=${Math.round(rect.width)}, h=${Math.round(rect.height)}`
      : "未取得按钮坐标";
    const visibleItems = Array.from(document.querySelectorAll('[data-auto-id^="OCDropdownItem_"], .ovui-dropdown-item, .ovui-dropdown__popper--show'))
      .filter(isVisible)
      .map((item) => normalizeText(item.textContent))
      .filter(Boolean)
      .slice(0, 6)
      .join(" / ");
    return `${buttonInfo}；当前可见下拉项：${visibleItems || "无"}`;
  }

  function flash(element) {
    element.classList.add(HIGHLIGHT_CLASS);
    window.setTimeout(() => element.classList.remove(HIGHLIGHT_CLASS), 1200);
  }

  function isEditableInput(element) {
    return element instanceof HTMLInputElement && !element.disabled && !element.readOnly && isVisible(element);
  }

  function isVisible(element) {
    if (!(element instanceof HTMLElement)) return false;
    const rect = element.getBoundingClientRect();
    const style = window.getComputedStyle(element);
    return rect.width > 0 && rect.height > 0 && style.visibility !== "hidden" && style.display !== "none";
  }

  function parseAccountInput(value) {
    return String(value || "")
      .split(/[\n,，;；\s]+/)
      .map((item) => item.trim())
      .filter(Boolean)
      .filter((item) => /^\d+$/.test(item));
  }

  function renderProgress() {
    const progress = panel.querySelector('[data-role="progress"]');
    if (!progress) return;
    if (!activeRun || !Array.isArray(activeRun.queue) || !activeRun.queue.length) {
      progress.innerHTML = "";
      return;
    }

    progress.innerHTML = activeRun.queue
      .map((item, index) => {
        const statusClass = statusClassName(item.status);
        const title = `${index + 1}. ${escapeHtml(displayAccount(item))}`;
        const steps = (item.steps || [])
          .map((step) => `${escapeHtml(step.name)}：${escapeHtml(step.status)}${step.elapsedMs ? `，耗时 ${formatMs(step.elapsedMs)}` : ""}${step.note ? `，${escapeHtml(step.note)}` : ""}`)
          .join("<br>");
        return `
          <div class="oe-rpa-item">
            <div class="oe-rpa-item-title">
              <span>${title}</span>
              <span class="${statusClass}">${escapeHtml(item.status || "等待中")}</span>
            </div>
            <div class="oe-rpa-item-meta">${steps || "尚未开始"}</div>
          </div>
        `;
      })
      .join("");
  }

  function setCurrent(text) {
    const current = panel.querySelector('[data-role="current"]');
    if (current) current.textContent = text;
    appendLog(text);
  }

  function appendLog(text) {
    const log = panel.querySelector('[data-role="log"]');
    if (!log) return;
    const time = new Date().toLocaleTimeString();
    log.textContent = `[${time}] ${text}\n${log.textContent}`;
  }

  function statusClassName(status) {
    if (status === "执行中" || status === "跳转中") return "oe-rpa-status-running";
    if (status === "已完成") return "oe-rpa-status-done";
    if (status === "已跳过") return "oe-rpa-status-skip";
    if (status === "失败") return "oe-rpa-status-error";
    return "";
  }

  function displayAccount(item) {
    return item.accountId || item.input || "未知账户";
  }

  function formatMs(ms) {
    if (ms < 1000) return `${ms}ms`;
    return `${(ms / 1000).toFixed(1)}秒`;
  }

  function hydratePanel() {
    const defaults = loadDefaults();
    getField("accounts").value = defaults.accounts || "";
    getField("budget").value = defaults.budget || CONFIG.defaultBudget;
    getField("duration").value = defaults.duration || CONFIG.defaultDuration;
  }

  function savePanelDefaults() {
    localStorage.setItem(
      `${CONFIG.storageKey}:defaults`,
      JSON.stringify({
        accounts: getField("accounts").value,
        budget: getField("budget").value,
        duration: getField("duration").value,
      })
    );
  }

  function loadDefaults() {
    try {
      return JSON.parse(localStorage.getItem(`${CONFIG.storageKey}:defaults`) || "{}");
    } catch {
      return {};
    }
  }

  function saveRun() {
    if (!activeRun) return;
    sessionStorage.setItem(CONFIG.storageKey, JSON.stringify(activeRun));
    localStorage.setItem(CONFIG.storageKey, JSON.stringify(activeRun));
  }

  function loadStoredRun() {
    try {
      return JSON.parse(sessionStorage.getItem(CONFIG.storageKey) || localStorage.getItem(CONFIG.storageKey) || "null");
    } catch {
      return null;
    }
  }

  function clearRun() {
    activeRun = null;
    sessionStorage.removeItem(CONFIG.storageKey);
    localStorage.removeItem(CONFIG.storageKey);
    history.replaceState(null, "", location.pathname + location.search);
    setCurrent("进度已清空。");
    renderProgress();
  }

  function readHashState() {
    const match = location.hash.match(/oe-rpa=([^&]+)/);
    if (!match) return null;
    try {
      return JSON.parse(decodeURIComponent(match[1]));
    } catch {
      return null;
    }
  }

  function withRunHash(url) {
    saveRun();
    const cleanUrl = String(url).split("#")[0];
    return `${cleanUrl}#oe-rpa=${encodeURIComponent(JSON.stringify(activeRun))}`;
  }

  function getField(name) {
    return panel.querySelector(`[data-field="${name}"]`);
  }

  function isManagePage() {
    return location.hostname === "ad.oceanengine.com" && location.pathname.includes("/ad/web/std/manage");
  }

  function handleFatalError(error) {
    const item = activeRun && activeRun.queue ? activeRun.queue[activeRun.index] : null;
    if (item) item.status = "失败";
    setCurrent(`执行失败：${error.message}`);
    appendLog(error.stack || error.message);
    saveRun();
    renderProgress();
  }

  function escapeHtml(value) {
    return String(value || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function normalizeText(value) {
    return String(value || "").replace(/\s+/g, " ").trim();
  }

  function delay(ms) {
    return new Promise((resolve) => window.setTimeout(resolve, ms));
  }
})();
