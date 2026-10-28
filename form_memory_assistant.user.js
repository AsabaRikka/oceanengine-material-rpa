// ==UserScript==
// @name         Input History Suggest
// @namespace    https://local.codex/
// @version      0.4.0
// @description  Show previous text values as a small dropdown near inputs.
// @match        *://*/*
// @grant        none
// ==/UserScript==

(function () {
  "use strict";

  const STORAGE_KEY = "input-history-suggest-v2";
  const MAX_ITEMS_PER_FIELD = 8;
  const PANEL_ID = "ihs-panel";
  const STYLE_ID = "ihs-style";

  let store = loadStore();
  let activeInput = null;
  let activeKey = "";
  let editingIndex = -1;

  injectStyle();
  const panel = createPanel();
  document.body.appendChild(panel);

  document.addEventListener("focusin", onFocusIn, true);
  document.addEventListener("input", onInput, true);
  document.addEventListener("keydown", onKeyDown, true);
  document.addEventListener("mousedown", onDocumentMouseDown, true);

  function loadStore() {
    try {
      const raw = localStorage.getItem(STORAGE_KEY);
      const parsed = raw ? JSON.parse(raw) : {};
      return parsed && typeof parsed === "object" ? parsed : {};
    } catch {
      return {};
    }
  }

  function saveStore() {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(store));
  }

  function injectStyle() {
    if (document.getElementById(STYLE_ID)) return;
    const style = document.createElement("style");
    style.id = STYLE_ID;
    style.textContent = `
      #${PANEL_ID} {
        position: fixed;
        z-index: 2147483647;
        min-width: 240px;
        max-width: 380px;
        background: #ffffff;
        border: 1px solid #cfd9e6;
        border-radius: 12px;
        box-shadow: 0 12px 30px rgba(23, 43, 77, 0.18);
        padding: 6px;
        display: none;
      }
      #${PANEL_ID}.show {
        display: block;
      }
      .ihs-head {
        padding: 6px 8px 8px;
        font-size: 12px;
        color: #5b6b80;
      }
      .ihs-list {
        display: grid;
        gap: 4px;
      }
      .ihs-row {
        display: grid;
        grid-template-columns: 1fr auto auto;
        gap: 4px;
        align-items: center;
      }
      .ihs-item {
        border: 0;
        background: #f4f8fc;
        color: #10243e;
        text-align: left;
        padding: 8px 10px;
        border-radius: 8px;
        cursor: pointer;
        font-size: 13px;
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
      }
      .ihs-item:hover {
        background: #dcecff;
      }
      .ihs-mini {
        border: 0;
        background: #eef3f8;
        color: #35506d;
        border-radius: 8px;
        cursor: pointer;
        font-size: 12px;
        padding: 8px 8px;
      }
      .ihs-mini-danger {
        background: #fff1f1;
        color: #9a2f2f;
      }
      .ihs-empty {
        padding: 8px 10px;
        font-size: 12px;
        color: #7a889b;
      }
      .ihs-editor {
        display: grid;
        gap: 6px;
        padding: 8px 4px 4px;
      }
      .ihs-editor.hidden {
        display: none;
      }
      .ihs-editor-input {
        width: 100%;
        border: 1px solid #cfd9e6;
        border-radius: 8px;
        padding: 8px 10px;
        font-size: 13px;
        min-height: 88px;
        resize: vertical;
        font-family: inherit;
      }
      .ihs-editor-actions {
        display: flex;
        justify-content: flex-end;
        gap: 6px;
      }
      .ihs-foot {
        display: flex;
        justify-content: space-between;
        gap: 8px;
        padding: 8px 4px 2px;
      }
      .ihs-link {
        border: 0;
        background: transparent;
        color: #2b6cb0;
        cursor: pointer;
        font-size: 12px;
        padding: 2px 4px;
      }
    `;
    document.head.appendChild(style);
  }

  function createPanel() {
    const root = document.createElement("div");
    root.id = PANEL_ID;
    root.innerHTML = `
      <div class="ihs-head">历史输入建议</div>
      <div class="ihs-list"></div>
      <div class="ihs-empty">这个输入框还没有历史记录</div>
      <div class="ihs-editor hidden">
        <textarea class="ihs-editor-input" placeholder="编辑历史值，支持换行"></textarea>
        <div class="ihs-editor-actions">
          <button class="ihs-mini ihs-cancel-edit" type="button">取消</button>
          <button class="ihs-mini" type="button">保存</button>
        </div>
      </div>
      <div class="ihs-foot">
        <button class="ihs-link ihs-clear-field" type="button">清空当前字段</button>
        <button class="ihs-link ihs-close" type="button">关闭</button>
      </div>
    `;

    root.querySelector(".ihs-close").addEventListener("click", hidePanel);
    root.querySelector(".ihs-clear-field").addEventListener("click", () => {
      if (!activeKey) return;
      delete store[activeKey];
      saveStore();
      closeEditor();
      renderSuggestions([]);
    });
    root.querySelector(".ihs-cancel-edit").addEventListener("click", closeEditor);
    root.querySelector(".ihs-editor-actions .ihs-mini:last-child").addEventListener("click", saveEditedItem);

    return root;
  }

  function onFocusIn(event) {
    const input = getSupportedInput(event.target);
    if (!input) {
      if (!panel.contains(event.target)) hidePanel();
      return;
    }

    activeInput = input;
    activeKey = getFieldKey(input);
    editingIndex = -1;
    positionPanel(input);
    updateSuggestions();
  }

  function onInput(event) {
    const input = getSupportedInput(event.target);
    if (!input || input !== activeInput) return;
    updateSuggestions(input.value);
  }

  function onKeyDown(event) {
    if (panel.contains(event.target)) {
      if (
        event.key === "Enter" &&
        event.target.classList.contains("ihs-editor-input") &&
        (event.ctrlKey || event.metaKey)
      ) {
        event.preventDefault();
        saveEditedItem();
      } else if (event.key === "Escape") {
        event.preventDefault();
        closeEditor();
      }
      return;
    }

    const input = getSupportedInput(event.target);
    if (!input) return;

    if (event.key === "Enter") {
      rememberValue(input);
      hidePanel();
      return;
    }

    if (event.key === "Escape") {
      hidePanel();
    }
  }

  function onDocumentMouseDown(event) {
    const target = event.target;
    if (panel.contains(target)) return;

    const input = getSupportedInput(target);
    if (!input) {
      rememberActiveValue();
      hidePanel();
    }
  }

  function getSupportedInput(target) {
    if (!(target instanceof HTMLInputElement || target instanceof HTMLTextAreaElement)) return null;
    if (panel.contains(target)) return null;
    if (target instanceof HTMLInputElement) {
      const type = (target.type || "text").toLowerCase();
      if (!["text", "number", "search", "email", "tel", "url"].includes(type)) return null;
    }
    if (target.readOnly || target.disabled) return null;
    return target;
  }

  function getFieldKey(input) {
    const label = inferLabel(input);
    const parts = [
      location.host,
      location.pathname,
      normalize(label),
      normalize(input.name),
      normalize(input.id),
      normalize(input.placeholder),
      input.tagName.toLowerCase(),
      input.type || "text",
    ].filter(Boolean);
    return parts.join("::");
  }

  function inferLabel(input) {
    if (input.id) {
      const explicit = document.querySelector(`label[for="${cssEscape(input.id)}"]`);
      if (explicit) {
        const text = normalizeVisibleText(explicit.textContent);
        if (text) return text;
      }
    }

    const formItem = input.closest(".arco-form-item, .ant-form-item, .byted-form-item, [class*='form-item']");
    if (formItem) {
      const label = formItem.querySelector("label, .arco-form-label-item, .ant-form-item-label, [class*='label']");
      if (label) {
        const text = normalizeVisibleText(label.textContent);
        if (looksLikeFieldLabel(text)) return text;
      }
    }

    const nearby = findNearbyLabel(input);
    if (nearby) return nearby;

    const wrapper = input.closest("label");
    if (wrapper) {
      const text = normalizeVisibleText(wrapper.textContent);
      if (text) return text;
    }

    return input.getAttribute("aria-label") || input.placeholder || "";
  }

  function findNearbyLabel(input) {
    const formItem = input.closest(".arco-form-item, .ant-form-item, .byted-form-item, [class*='form-item']");
    if (formItem) {
      const hit = pickLabelFromContainer(formItem, input);
      if (hit) return hit;
    }

    let current = input.parentElement;
    for (let depth = 0; current && depth < 4; depth += 1, current = current.parentElement) {
      const hit = pickLabelFromContainer(current, input);
      if (hit) return hit;
    }

    return "";
  }

  function pickLabelFromContainer(container, input) {
    const candidates = Array.from(container.children || []);
    for (const node of candidates) {
      if (!(node instanceof HTMLElement) || node.contains(input)) continue;
      const text = normalizeVisibleText(node.textContent);
      if (looksLikeFieldLabel(text)) return text;
    }
    return "";
  }

  function looksLikeFieldLabel(text) {
    if (!text) return false;
    if (text.length > 20) return false;
    if (/请输入|建议|元|不限|请选择/.test(text)) return false;
    return /[\u4e00-\u9fa5A-Za-z]/.test(text);
  }

  function normalize(value) {
    return String(value || "").replace(/\s+/g, " ").trim().toLowerCase();
  }

  function normalizeVisibleText(value) {
    return String(value || "").replace(/\s+/g, " ").trim();
  }

  function updateSuggestions(keyword = "") {
    const items = (store[activeKey] || []).filter(Boolean);
    const filtered = keyword
      ? items.filter((item) => item.toLowerCase().includes(keyword.toLowerCase()))
      : items;
    renderSuggestions(filtered);
    if (activeInput) positionPanel(activeInput);
  }

  function renderSuggestions(items) {
    const list = panel.querySelector(".ihs-list");
    const empty = panel.querySelector(".ihs-empty");
    list.innerHTML = "";

    if (!items.length) {
      empty.style.display = "block";
      panel.classList.add("show");
      closeEditor();
      return;
    }

    empty.style.display = "none";
    const source = store[activeKey] || [];
    for (const item of items.slice(0, MAX_ITEMS_PER_FIELD)) {
      const realIndex = source.indexOf(item);
      const row = document.createElement("div");
      row.className = "ihs-row";

      const pick = document.createElement("button");
      pick.type = "button";
      pick.className = "ihs-item";
      pick.textContent = item;
      pick.title = item;
      pick.addEventListener("mousedown", (event) => {
        event.preventDefault();
        fillValue(item);
      });

      const edit = document.createElement("button");
      edit.type = "button";
      edit.className = "ihs-mini";
      edit.textContent = "编辑";
      edit.addEventListener("mousedown", (event) => {
        event.preventDefault();
        openEditor(realIndex, item);
      });

      const remove = document.createElement("button");
      remove.type = "button";
      remove.className = "ihs-mini ihs-mini-danger";
      remove.textContent = "删";
      remove.addEventListener("mousedown", (event) => {
        event.preventDefault();
        deleteItem(realIndex);
      });

      row.appendChild(pick);
      row.appendChild(edit);
      row.appendChild(remove);
      list.appendChild(row);
    }

    panel.classList.add("show");
  }

  function openEditor(index, value) {
    editingIndex = index;
    const editor = panel.querySelector(".ihs-editor");
    const input = panel.querySelector(".ihs-editor-input");
    input.value = value;
    editor.classList.remove("hidden");
    input.focus();
    input.select();
  }

  function closeEditor() {
    editingIndex = -1;
    panel.querySelector(".ihs-editor").classList.add("hidden");
    panel.querySelector(".ihs-editor-input").value = "";
  }

  function saveEditedItem() {
    if (!activeKey || editingIndex < 0) return;
    const editorInput = panel.querySelector(".ihs-editor-input");
    const value = String(editorInput.value || "").trim();
    if (!value) return;

    const items = Array.isArray(store[activeKey]) ? [...store[activeKey]] : [];
    items.splice(editingIndex, 1, value);
    store[activeKey] = dedupe(items).slice(0, MAX_ITEMS_PER_FIELD);
    saveStore();
    closeEditor();
    updateSuggestions(activeInput ? activeInput.value : "");
  }

  function deleteItem(index) {
    if (!activeKey || index < 0) return;
    const items = Array.isArray(store[activeKey]) ? [...store[activeKey]] : [];
    items.splice(index, 1);
    store[activeKey] = items;
    if (!items.length) delete store[activeKey];
    saveStore();
    closeEditor();
    updateSuggestions(activeInput ? activeInput.value : "");
  }

  function fillValue(value) {
    if (!activeInput) return;
    activeInput.focus();
    activeInput.value = value;
    activeInput.dispatchEvent(new Event("input", { bubbles: true }));
    activeInput.dispatchEvent(new Event("change", { bubbles: true }));
    rememberValue(activeInput);
    hidePanel();
  }

  function rememberActiveValue() {
    if (activeInput) rememberValue(activeInput);
  }

  function rememberValue(input) {
    const value = String(input.value || "").trim();
    if (!value) return;
    const key = getFieldKey(input);
    const existing = Array.isArray(store[key]) ? store[key] : [];
    const next = [value, ...existing.filter((item) => item !== value)].slice(0, MAX_ITEMS_PER_FIELD);
    store[key] = next;
    saveStore();
  }

  function dedupe(items) {
    const result = [];
    const seen = new Set();
    for (const item of items) {
      if (!item || seen.has(item)) continue;
      seen.add(item);
      result.push(item);
    }
    return result;
  }

  function positionPanel(input) {
    const rect = input.getBoundingClientRect();
    const width = Math.max(rect.width + 80, 240);
    const top = Math.min(window.innerHeight - 20, rect.bottom + 6);
    const left = Math.min(window.innerWidth - width - 12, Math.max(12, rect.left));

    panel.style.width = `${Math.min(width, 380)}px`;
    panel.style.top = `${top}px`;
    panel.style.left = `${left}px`;
  }

  function hidePanel() {
    closeEditor();
    panel.classList.remove("show");
  }

  function cssEscape(value) {
    if (window.CSS && typeof window.CSS.escape === "function") return window.CSS.escape(value);
    return String(value).replace(/["\\]/g, "\\$&");
  }
})();
