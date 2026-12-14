// Cloned from the user-supplied multi-LoRA frontend.
// Resolve from ComfyUI's extension mount, whether this file is served directly
// from WEB_DIRECTORY or from its nested js/ directory in an existing node pack.
const moduleURL = new URL(import.meta.url);
const extensionMount = moduleURL.pathname.lastIndexOf("/extensions/");
if (extensionMount < 0) {
    throw new Error("Magik Extended Lora Loader: expected a ComfyUI extension URL.");
}
const comfyRoot = moduleURL.pathname.slice(0, extensionMount);
const PLACEHOLDER_URL = new URL("placeholder.svg", moduleURL).href;
const [{ app }, { api }] = await Promise.all([
    import(`${comfyRoot}/scripts/app.js`),
    import(`${comfyRoot}/scripts/api.js`),
]);

app.registerExtension({
    name: "Magik.ExtendedLoraLoader",

    async nodeCreated(node) {
        if (node.comfyClass !== "MagikExtendedLoraLoader") return;
        if (node.__multiLoraInitialized) return;

        node.__multiLoraInitialized = true;

        const createEmptyEntry = () => ({
            enabled: true,
            export: true,
            lora_name: "",
            strength_model: 1.0,
            description: "",
            triggers: "",
        });

        const normalizeEntry = (entry) => {
            const strength = parseFloat(entry?.strength_model);

            const result = {
                enabled: entry?.enabled !== false,
                export: entry?.export !== false,
                lora_name: typeof entry?.lora_name === "string" ? entry.lora_name : "",
                strength_model: Number.isFinite(strength) ? strength : 1.0,
                description: typeof entry?.description === "string" ? entry.description : "",
                triggers: typeof entry?.triggers === "string" ? entry.triggers : "",
            };

            if (typeof entry?.desc_height === "number" && entry.desc_height > 0) {
                result.desc_height = entry.desc_height;
            }

            if (typeof entry?.trig_height === "number" && entry.trig_height > 0) {
                result.trig_height = entry.trig_height;
            }

            return result;
        };

        if (!node.properties) node.properties = {};

        if (node.properties.custom_width === undefined) {
            node.properties.custom_width = 680;
        }

        if (node.properties.custom_height === undefined) {
            node.properties.custom_height = 480;
        }

        if (node.properties.multi_description === undefined) {
            node.properties.multi_description = "";
        }

        if (node.properties.columns === undefined) {
            node.properties.columns = 1;
        }

        if (node.properties.lora_color_root === undefined) {
            node.properties.lora_color_root = "";
        }

        if (!Array.isArray(node.properties.multi_loras) || node.properties.multi_loras.length === 0) {
            node.properties.multi_loras = [createEmptyEntry()];
        } else {
            node.properties.multi_loras = node.properties.multi_loras.map(normalizeEntry);
        }

        node.size = [node.properties.custom_width, node.properties.custom_height];

        const MIN_NODE_HEIGHT = 320;

        let loraOptions = [""];

        let autoSizeLock = false;
        let comboWidget = null;
        let syncedOnce = false;
        let lastWidgetVisible = null;

        let listWidget = node.widgets?.find((w) => w.name === "lora_list");

        if (!listWidget) {
            listWidget = node.addWidget("text", "lora_list", "[]", null, {});
        }

        listWidget.hidden = true;
        listWidget.serialize = true;

        if (listWidget.computeSize) {
            listWidget.computeSize = () => [0, 0];
        }

        const templateWidget =
            node.widgets?.find((w) => w.name === "lora_template") || null;

        if (templateWidget?.options?.values?.length) {
            loraOptions = [...templateWidget.options.values];

            if (!loraOptions.includes("")) {
                loraOptions.unshift("");
            }
        }

        function styleControl(el) {
            el.style.backgroundColor = "#1c1c1c";
            el.style.color = "#fff";
            el.style.border = "1px solid #444";
            el.style.borderRadius = "4px";
            el.style.padding = "3px 4px";
            el.style.fontFamily = "sans-serif";
            el.style.fontSize = "10px";
            el.style.lineHeight = "1.3";
            el.style.boxSizing = "border-box";
        }

        function styleSearchInput(el) {
            el.style.backgroundColor = "#2c2c2c";
            el.style.color = "#fff";
            el.style.border = "1px solid #555";
            el.style.borderRadius = "4px";
            el.style.padding = "3px 4px";
            el.style.fontFamily = "sans-serif";
            el.style.fontSize = "10px";
            el.style.lineHeight = "1.3";
            el.style.boxSizing = "border-box";
            el.style.marginBottom = "4px";
        }

        function styleButton(el) {
            el.style.backgroundColor = "#2b2b2b";
            el.style.color = "#ddd";
            el.style.border = "1px solid #555";
            el.style.borderRadius = "4px";
            el.style.cursor = "pointer";
            el.style.padding = "3px 8px";
            el.style.fontSize = "10px";
            el.style.boxSizing = "border-box";
        }

        function styleSmallBtn(el) {
            el.style.backgroundColor = "#2b2b2b";
            el.style.color = "#ddd";
            el.style.border = "1px solid #555";
            el.style.borderRadius = "4px";
            el.style.cursor = "pointer";
            el.style.padding = "3px 0";
            el.style.fontSize = "10px";
            el.style.width = "24px";
            el.style.flexShrink = "0";
            el.style.boxSizing = "border-box";
            el.style.textAlign = "center";
        }

        function fitTextarea(el, minHeight, maxHeight) {
            if (!el) return;

            el.style.height = "auto";

            let h = el.scrollHeight || minHeight;

            if (h < minHeight) h = minHeight;
            if (h > maxHeight) h = maxHeight;

            el.style.height = `${h}px`;
            el.style.overflowY = "auto";
        }

        function getFolderColor(loraName) {
            if (!loraName) return "#1a1a1a";

            const normName = loraName.replace(/\\/g, "/");
            const rawRoot = (node.properties.lora_color_root || "").trim();
            const normRoot = rawRoot.replace(/\\/g, "/").replace(/^\/+|\/+$/g, "");

            const nameParts = normName.split("/").filter((p) => p && p.length > 0);
            if (!nameParts.length) return "#1a1a1a";

            let colorKey = null;
            let matched = false;

            if (normRoot) {
                const rootParts = normRoot.split("/").filter((p) => p && p.length > 0);

                for (let n = rootParts.length; n >= 1; n--) {
                    const suffix = rootParts.slice(rootParts.length - n);
                    if (suffix.length > nameParts.length) continue;

                    let isMatch = true;
                    for (let i = 0; i < suffix.length; i++) {
                        if (nameParts[i] !== suffix[i]) {
                            isMatch = false;
                            break;
                        }
                    }

                    if (isMatch) {
                        matched = true;
                        const relParts = nameParts.slice(suffix.length);

                        if (relParts.length > 1) {
                            colorKey = relParts[0];
                        } else {
                            colorKey = suffix[suffix.length - 1];
                        }
                        break;
                    }
                }
            }

            if (!matched) {
                colorKey = nameParts.length > 1 ? nameParts[0] : "root";
            }

            if (!colorKey) colorKey = "root";

            let hash = 0;
            for (let i = 0; i < colorKey.length; i++) {
                hash = colorKey.charCodeAt(i) + ((hash << 5) - hash);
            }
            const h = Math.abs(hash) % 360;
            return `hsl(${h}, 25%, 16%)`;
        }

        const root = document.createElement("div");
        root.style.display = "flex";
        root.style.flexDirection = "column";
        root.style.gap = "8px";
        root.style.width = "100%";
        root.style.boxSizing = "border-box";
        root.style.padding = "6px 0";
        root.style.fontFamily = "sans-serif";
        root.style.fontSize = "10px";
        root.style.color = "#ddd";
        root.style.overflowX = "hidden";
        root.style.overflowY = "auto";

        const descArea = document.createElement("textarea");
        descArea.placeholder = "Common description...";
        descArea.value = node.properties.multi_description || "";
        styleControl(descArea);
        descArea.style.resize = "vertical";
        descArea.style.width = "100%";
        descArea.style.minHeight = "30px";
        descArea.style.overflowY = "auto";
        descArea.style.height = "52px";

        const toolbar = document.createElement("div");
        toolbar.style.display = "flex";
        toolbar.style.gap = "6px";
        toolbar.style.alignItems = "center";
        toolbar.style.flexWrap = "wrap";

        const addBtn = document.createElement("button");
        addBtn.type = "button";
        addBtn.textContent = "+ Add LoRA";
        styleButton(addBtn);

        const refreshBtn = document.createElement("button");
        refreshBtn.type = "button";
        refreshBtn.textContent = "Refresh LoRA list";
        styleButton(refreshBtn);

        const presetBar = document.createElement("div");
        presetBar.style.display = "flex";
        presetBar.style.gap = "6px";
        presetBar.style.alignItems = "center";
        presetBar.style.flexWrap = "wrap";

        const stackPresetSelect = document.createElement("select");
        styleControl(stackPresetSelect);
        stackPresetSelect.title = "Saved LoRA stack presets";
        stackPresetSelect.style.flex = "1";
        stackPresetSelect.style.minWidth = "140px";

        const loadPresetBtn = document.createElement("button");
        loadPresetBtn.type = "button";
        loadPresetBtn.textContent = "Load preset";
        loadPresetBtn.title = "Replace the current stack with the selected preset";
        styleButton(loadPresetBtn);

        const savePresetBtn = document.createElement("button");
        savePresetBtn.type = "button";
        savePresetBtn.textContent = "Save preset";
        savePresetBtn.title = "Save the current stack as a preset";
        styleButton(savePresetBtn);

        const deletePresetBtn = document.createElement("button");
        deletePresetBtn.type = "button";
        deletePresetBtn.textContent = "Delete preset";
        deletePresetBtn.title = "Delete the selected preset";
        styleButton(deletePresetBtn);

        presetBar.appendChild(stackPresetSelect);
        presetBar.appendChild(loadPresetBtn);
        presetBar.appendChild(savePresetBtn);
        presetBar.appendChild(deletePresetBtn);

        const list = document.createElement("div");
        list.style.display = "flex";
        list.style.flexDirection = "column";
        list.style.gap = "6px";

        root.appendChild(descArea);
        root.appendChild(presetBar);

        toolbar.appendChild(addBtn);
        toolbar.appendChild(refreshBtn);

        const columnsLabel = document.createElement("label");
        columnsLabel.textContent = "Columns";
        columnsLabel.style.color = "#aaa";
        columnsLabel.style.fontSize = "10px";
        columnsLabel.style.alignSelf = "center";

        const columnsSelect = document.createElement("select");
        styleControl(columnsSelect);
        columnsSelect.title = "Number of columns for the LoRA cards";

        for (const n of [1, 2, 3, 4]) {
            const opt = document.createElement("option");
            opt.value = String(n);
            opt.textContent = String(n);
            columnsSelect.appendChild(opt);
        }

        columnsSelect.addEventListener("change", () => {
            node.properties.columns = parseInt(columnsSelect.value, 10) || 1;
            applyColumns();
            requestSync();
        });

        const colorRootBtn = document.createElement("button");
        colorRootBtn.type = "button";
        styleButton(colorRootBtn);
        colorRootBtn.title = "Set the root folder for color coding (relative to the loras directory, or an absolute path)";

        function updateColorRootBtn() {
            const rootVal = node.properties.lora_color_root;
            colorRootBtn.textContent = rootVal ? `📁 ${rootVal}` : "📁 Set Color Root";
        }
        updateColorRootBtn();

        colorRootBtn.addEventListener("click", () => {
            const current = node.properties.lora_color_root || "";
            const newRoot = window.prompt(
                "Enter root folder for color coding (e.g. 'MINIMAX' or an absolute path ending in 'MINIMAX/'):",
                current
            );
            if (newRoot !== null) {
                node.properties.lora_color_root = newRoot.trim();
                updateColorRootBtn();

                const scrollTop = root.scrollTop;
                renderList();
                root.scrollTop = scrollTop;
                syncHidden();
                node.setDirtyCanvas(true);
            }
        });

        function syncToolbarState() {
            const cols = Math.min(4, Math.max(1, parseInt(node.properties.columns, 10) || 1));
            columnsSelect.value = String(cols);
            updateColorRootBtn();
        }

        toolbar.appendChild(columnsLabel);
        toolbar.appendChild(columnsSelect);
        toolbar.appendChild(colorRootBtn);

        root.appendChild(toolbar);
        root.appendChild(list);

        comboWidget = node.addDOMWidget(
            "multi_layout",
            "CUSTOM_MULTI_LAYOUT",
            root,
            {
                serialize: false,
            }
        );

        function applySavedDescHeight() {
            const h = node.properties.multi_desc_height;

            if (typeof h === "number" && h > 30) {
                descArea.style.height = `${h}px`;
            }
        }

        function writeHiddenState() {
            if (listWidget) {
                listWidget.value = JSON.stringify(node.properties.multi_loras || []);
            }
        }

        function syncHidden() {
            writeHiddenState();
            node.setDirtyCanvas(true);
        }

        function requestSync() {
            requestAnimationFrame(() => syncHeight());
        }

        function isWidgetVisible() {
            const el = comboWidget?.element;

            if (!el) return false;
            if (!el.offsetParent) return false;
            if (el.offsetHeight === 0) return false;

            return true;
        }

        const textareaMetaMap = new WeakMap();

        const textareaResizeObserver = new ResizeObserver((obsEntries) => {
            if (!isWidgetVisible()) return;

            for (const obsEntry of obsEntries) {
                const el = obsEntry.target;
                const h = el.offsetHeight;

                if (h < 20) continue;

                if (el === descArea) {
                    node.properties.multi_desc_height = h;
                } else {
                    const meta = textareaMetaMap.get(el);

                    if (meta) {
                        meta.entry[meta.key] = h;
                    }
                }
            }

            requestSync();
        });

        textareaResizeObserver.observe(descArea);

        function syncHeight() {
            if (!comboWidget?.element) return;
            if (!isWidgetVisible()) return;

            root.style.height = "auto";

            const contentHeight = Math.max(
                140,
                root.scrollHeight || 0,
                root.offsetHeight || 0
            );

            const topOffset = comboWidget.y || 90;
            const needed = Math.max(
                MIN_NODE_HEIGHT,
                topOffset + contentHeight + 26
            );

            comboWidget.element.style.height = `${contentHeight}px`;
            root.style.height = `${contentHeight}px`;

            if (!autoSizeLock && Math.abs(node.size[1] - needed) > 2) {
                autoSizeLock = true;
                node.setSize([Math.max(520, node.size[0]), needed]);
                autoSizeLock = false;
            }

            node.properties.custom_width = node.size[0];
            node.properties.custom_height = node.size[1];

            node.setDirtyCanvas(true);
        }

        function fillSelect(select, selected) {
            select.innerHTML = "";

            const selectedValue = selected || "";
            const options = [...loraOptions];

            if (selectedValue && !options.includes(selectedValue)) {
                options.push(selectedValue);
            }

            for (const value of options) {
                const opt = document.createElement("option");
                opt.value = value;
                opt.textContent = value === "" ? "(no LoRA)" : value;
                select.appendChild(opt);
            }

            select.value = selectedValue;

            if (select.value !== selectedValue) {
                for (const opt of select.options) {
                    if (opt.value === selectedValue) {
                        select.value = selectedValue;
                        break;
                    }
                }
            }
        }

        function hideServiceWidgets() {
            ["lora_list", "lora_template"].forEach((name) => {
                const w = node.widgets?.find((w) => w.name === name);

                if (w) {
                    w.hidden = true;

                    if (w.computeSize) {
                        w.computeSize = () => [0, 0];
                    }

                    if (w.element) {
                        w.element.style.display = "none";
                    }
                }
            });
        }

        async function fetchLoraOptions() {
            try {
                const response = await api.fetchApi("/object_info/MagikExtendedLoraLoader");
                if (!response.ok) return;

                const data = await response.json();
                const values =
                    data?.MagikExtendedLoraLoader?.input?.required?.lora_template?.[0];

                if (Array.isArray(values) && values.length) {
                    loraOptions = values.includes("") ? [...values] : ["", ...values];

                    if (templateWidget) {
                        templateWidget.options = templateWidget.options || {};
                        templateWidget.options.values = loraOptions;
                    }

                    renderList();
                    syncHidden();
                    requestSync();
                }
            } catch (error) {
                console.error("Failed to refresh LoRA list:", error);
            }
        }

        const DRAG_THRESHOLD_PX = 5;
        let pendingDragStart = null;
        let dragIndex = null;
        let dragPointerActive = false;
        let draggedRowElement = null;
        let placeholder = null;

        const currentRows = () =>
            [...list.children].filter(
                (c) => c !== placeholder && c !== draggedRowElement
            );

        function createPlaceholder(width, height) {
            const p = document.createElement("div");
            p.style.width = `${width}px`;
            p.style.height = `${height}px`;
            p.style.backgroundColor = "rgba(74, 158, 255, 0.1)";
            p.style.border = "2px dashed #4a9eff";
            p.style.borderRadius = "6px";
            p.style.boxSizing = "border-box";
            p.style.pointerEvents = "none";
            return p;
        }

        function getInsertionIndex(clientX, clientY) {
            const rows = currentRows();
            if (!rows.length) return 0;

            const isGrid = list.style.display === "grid";
            let minDistance = Infinity;
            let bestIndex = 0;

            for (let i = 0; i < rows.length; i++) {
                const rect = rows[i].getBoundingClientRect();

                let dx = 0;
                let dy = 0;
                if (clientX < rect.left) dx = rect.left - clientX;
                else if (clientX > rect.right) dx = clientX - rect.right;

                if (clientY < rect.top) dy = rect.top - clientY;
                else if (clientY > rect.bottom) dy = clientY - rect.bottom;

                const dist = Math.hypot(dx, dy);

                if (dist < minDistance) {
                    minDistance = dist;

                    if (isGrid) {
                        if (clientY < rect.top) {
                            // above the card -> insert before it
                            bestIndex = i;
                        } else if (clientY > rect.bottom) {
                            // below the card -> insert after it
                            bestIndex = i + 1;
                        } else if (clientX < rect.left + rect.width / 2) {
                            bestIndex = i;
                        } else {
                            bestIndex = i + 1;
                        }
                    } else {
                        if (clientY < rect.top + rect.height / 2) {
                            bestIndex = i;
                        } else {
                            bestIndex = i + 1;
                        }
                    }
                }
            }

            return bestIndex;
        }

        const onDragPointerMove = (e) => {
            if (pendingDragStart && !dragPointerActive) {
                const dx = e.clientX - pendingDragStart.x;
                const dy = e.clientY - pendingDragStart.y;
                if (Math.hypot(dx, dy) < DRAG_THRESHOLD_PX) {
                    return;
                }

                dragIndex = pendingDragStart.idx;
                draggedRowElement = pendingDragStart.row;
                dragPointerActive = true;

                const rect = draggedRowElement.getBoundingClientRect();
                placeholder = createPlaceholder(rect.width, rect.height);
                list.insertBefore(placeholder, draggedRowElement);
                draggedRowElement.style.display = "none";

                pendingDragStart = null;
            }

            if (!dragPointerActive || dragIndex === null) return;
            e.preventDefault();

            const insertIdx = getInsertionIndex(e.clientX, e.clientY);
            const rows = currentRows();

            if (insertIdx < rows.length) {
                if (rows[insertIdx].previousSibling !== placeholder) {
                    list.insertBefore(placeholder, rows[insertIdx]);
                }
            } else {
                if (list.lastChild !== placeholder) {
                    list.appendChild(placeholder);
                }
            }
        };

        const onDragPointerUp = (e) => {
            pendingDragStart = null;

            if (!dragPointerActive) return;
            dragPointerActive = false;

            if (placeholder && draggedRowElement) {
                const insertIdx = getInsertionIndex(e.clientX, e.clientY);
                const arr = node.properties.multi_loras;

                if (insertIdx !== dragIndex) {
                    const item = arr.splice(dragIndex, 1)[0];
                    arr.splice(insertIdx, 0, item);
                    syncHidden();

                    const scrollTop = root.scrollTop;
                    renderList();
                    root.scrollTop = scrollTop;
                } else {
                    placeholder.remove();
                    draggedRowElement.style.display = "";
                }
            }

            dragIndex = null;
            draggedRowElement = null;
            placeholder = null;
        };

        function applyRowState(row, entry) {
            if (entry.enabled) {
                row.style.opacity = "1";
                row.style.filter = "none";

                const bgColor = getFolderColor(entry.lora_name);
                row.style.backgroundColor = bgColor;
                row.style.border = "1px solid #363636";
            } else {
                row.style.opacity = "0.38";
                row.style.filter = "grayscale(0.85)";
                row.style.backgroundColor = "#0d0d0d";
                row.style.border = "1px solid #222";
            }
        }

        function createRow(entry) {
            entry.enabled = entry.enabled !== false;

            entry.lora_name = entry.lora_name || "";

            entry.strength_model = Number.isFinite(parseFloat(entry.strength_model))
                ? parseFloat(entry.strength_model)
                : 1.0;

            entry.description = typeof entry.description === "string"
                ? entry.description
                : "";

            entry.triggers = typeof entry.triggers === "string"
                ? entry.triggers
                : "";

            const row = document.createElement("div");
            row.style.display = "flex";
            row.style.flexDirection = "column";
            row.style.gap = "6px";
            row.style.padding = "6px";
            row.style.borderRadius = "6px";
            row.style.boxSizing = "border-box";

            row.__entry = entry;
            applyRowState(row, entry);

            const topLine = document.createElement("div");
            topLine.style.display = "flex";
            topLine.style.gap = "4px";
            topLine.style.alignItems = "stretch";
            topLine.style.flexWrap = "wrap";
            topLine.style.width = "100%";

            const enable = document.createElement("input");
            enable.type = "checkbox";
            enable.checked = entry.enabled;
            enable.title = "Enable/Disable";
            enable.style.cursor = "pointer";
            enable.style.flexShrink = "0";
            enable.style.alignSelf = "center";
            enable.style.width = "36px";
            enable.style.height = "36px";

            const dropdownContainer = document.createElement("div");
            dropdownContainer.style.display = "flex";
            dropdownContainer.style.flexDirection = "column";
            dropdownContainer.style.gap = "4px";
            dropdownContainer.style.flex = "1";
            dropdownContainer.style.minWidth = "140px";

            const searchInput = document.createElement("input");
            searchInput.type = "text";
            searchInput.placeholder = "Search LoRAs...";
            searchInput.title = "Filter LoRA list by name";
            styleSearchInput(searchInput);
            searchInput.style.width = "100%";
            searchInput.style.marginBottom = "0";

            const select = document.createElement("select");
            select.style.flex = "1";
            select.style.minWidth = "140px";
            select.title = "LoRA name";
            styleControl(select);

            searchInput.addEventListener("input", (e) => {
                const searchTerm = e.target.value.toLowerCase();
                const options = select.options;
                const previousValue = select.value;

                let firstMatchFound = false;

                for (let i = 0; i < options.length; i++) {
                    const optionText = options[i].textContent.toLowerCase();
                    if (optionText.includes(searchTerm)) {
                        options[i].style.display = "";

                        if (!firstMatchFound && searchTerm) {
                            select.value = options[i].value;
                            firstMatchFound = true;
                        }
                    } else {
                        options[i].style.display = "none";
                    }
                }

                if (!firstMatchFound && searchTerm) {
                    select.selectedIndex = -1;
                }

                if (select.value !== previousValue) {
                    applySelection();
                }
            });

            select.addEventListener("change", (e) => {
                if (searchInput.value !== "") {
                    searchInput.value = "";
                    const options = select.options;
                    for (let i = 0; i < options.length; i++) {
                        options[i].style.display = "";
                    }
                }
            });

            dropdownContainer.appendChild(searchInput);
            dropdownContainer.appendChild(select);

            topLine.appendChild(enable);
            topLine.appendChild(dropdownContainer);

            fillSelect(select, entry.lora_name);

            const strength = document.createElement("input");
            strength.type = "number";
            strength.step = "0.01";
            strength.value = entry.strength_model;
            strength.title = "Strength";
            styleControl(strength);
            strength.style.width = "68px";
            strength.style.flexShrink = "0";

            const grip = document.createElement("div");
            grip.textContent = "⠿";
            grip.title = "Drag to reorder";
            grip.style.cursor = "grab";
            grip.style.width = "16px";
            grip.style.flexShrink = "0";
            grip.style.textAlign = "center";
            grip.style.fontSize = "14px";
            grip.style.lineHeight = "1";
            grip.style.color = "#888";
            grip.style.userSelect = "none";
            grip.style.alignSelf = "center";

            const removeBtn = document.createElement("button");
            removeBtn.type = "button";
            removeBtn.textContent = "✕";
            removeBtn.title = "Remove";
            styleSmallBtn(removeBtn);
            removeBtn.style.width = "26px";

            topLine.appendChild(grip);
            topLine.appendChild(strength);
            topLine.appendChild(removeBtn);

            const strengthBar = document.createElement("div");
            strengthBar.style.display = "flex";
            strengthBar.style.gap = "3px";
            strengthBar.style.flexWrap = "wrap";
            strengthBar.style.alignItems = "center";
            strengthBar.title = "Click: set strength · Shift+click: add to current strength";

            const strengthSteps = [0.05, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0];

            for (const step of strengthSteps) {
                const stepBtn = document.createElement("button");
                stepBtn.type = "button";
                stepBtn.textContent = step === 0.05 ? "0.05" : step.toFixed(1);
                stepBtn.title = `Strength ${stepBtn.textContent} (Shift+click to add)`;
                styleSmallBtn(stepBtn);
                stepBtn.style.width = "34px";

                stepBtn.addEventListener("click", (e) => {
                    const current = parseFloat(entry.strength_model);
                    let next = e.shiftKey ? (Number.isFinite(current) ? current : 0) + step : step;
                    next = Math.round(next * 100) / 100;

                    entry.strength_model = next;
                    strength.value = next;
                    syncHidden();
                });

                strengthBar.appendChild(stepBtn);
            }

            const midLine = document.createElement("div");
            midLine.style.display = "flex";
            midLine.style.flexDirection = "row";
            midLine.style.gap = "8px";
            midLine.style.alignItems = "stretch";
            midLine.style.flexWrap = "wrap";
            midLine.style.width = "100%";

            const rowTrigArea = document.createElement("textarea");
            rowTrigArea.placeholder = "Trigger words...\nOne line or multiple lines.";
            rowTrigArea.value = entry.triggers;
            styleControl(rowTrigArea);
            rowTrigArea.style.resize = "vertical";
            rowTrigArea.style.flex = "1 1 200px";
            rowTrigArea.style.minWidth = "0";
            rowTrigArea.style.minHeight = "30px";
            rowTrigArea.style.overflowY = "auto";

            if (entry.trig_height && entry.trig_height > 30) {
                rowTrigArea.style.height = `${entry.trig_height}px`;
            } else {
                rowTrigArea.style.height = "42px";
            }

            midLine.appendChild(strengthBar);
            midLine.appendChild(rowTrigArea);

            const previewWrap = document.createElement("div");
            previewWrap.style.display = "none";
            previewWrap.style.width = "100%";
            previewWrap.style.position = "relative";
            previewWrap.style.marginTop = "4px";

            const previewStrip = document.createElement("div");
            previewStrip.classList.add("magik-preview-strip");
            previewStrip.style.display = "flex";
            previewStrip.style.flexDirection = "row";
            previewStrip.style.gap = "6px";
            previewStrip.style.alignItems = "center";
            previewStrip.style.width = "100%";
            previewStrip.style.overflowX = "auto";
            previewStrip.style.overflowY = "visible";
            previewStrip.style.paddingBottom = "4px";
            previewStrip.style.boxSizing = "border-box";

            const linkBtn = document.createElement("button");
            linkBtn.type = "button";
            linkBtn.textContent = "🔗";
            linkBtn.title = "Open source link";
            styleSmallBtn(linkBtn);
            linkBtn.style.position = "absolute";
            linkBtn.style.top = "2px";
            linkBtn.style.right = "2px";
            linkBtn.style.width = "22px";
            linkBtn.style.display = "none";

            const exportBtn = document.createElement("button");
            exportBtn.type = "button";
            exportBtn.textContent = "⇧";
            exportBtn.title = "Toggle this LoRA in the export output";
            styleSmallBtn(exportBtn);
            exportBtn.style.position = "absolute";
            exportBtn.style.top = "26px";
            exportBtn.style.right = "2px";
            exportBtn.style.width = "22px";
            exportBtn.style.display = "none";

            function updateExportBtn() {
                const on = entry.export !== false;
                exportBtn.style.backgroundColor = on ? "#2f6db3" : "#2b2b2b";
                exportBtn.style.borderColor = on ? "#4a9eff" : "#555";
                exportBtn.style.color = on ? "#fff" : "#ddd";
            }

            const fileInput = document.createElement("input");
            fileInput.type = "file";
            fileInput.accept = "image/*,video/*";
            fileInput.multiple = true;
            fileInput.style.display = "none";

            previewWrap.appendChild(previewStrip);
            previewWrap.appendChild(linkBtn);
            previewWrap.appendChild(exportBtn);

            function previewURL(name, index, token) {
                return api.apiURL(
                    `/magik_extended_lora_loader/get_lora_preview?name=${encodeURIComponent(name)}&index=${index}&t=${token || Date.now().toString()}`
                );
            }

            let draggedPreviewIndex = null;

            function makeThumb(name, p) {
                const cell = document.createElement("div");
                cell.dataset.previewCell = "true";
                cell.style.position = "relative";
                cell.style.flex = "0 0 auto";
                cell.addEventListener("pointerdown", (e) => e.stopPropagation());

                let media;

                if (p.kind === "video") {
                    media = document.createElement("video");
                    media.controls = true;
                    media.autoplay = true;
                    media.muted = true;
                    media.loop = true;
                    media.preload = "auto";
                    media.src = previewURL(name, p.index, p.token);
                } else {
                    media = document.createElement("img");
                    media.src = p.kind === "image" ? previewURL(name, p.index, p.token) : PLACEHOLDER_URL;
                    media.onerror = () => {
                        media.src = PLACEHOLDER_URL;
                    };
                }

                media.style.width = "96px";
                media.style.height = "144px";
                media.style.objectFit = "cover";
                media.style.borderRadius = "6px";
                media.style.border = "1px solid #333";
                media.style.backgroundColor = "#151515";
                media.style.cursor = "pointer";
                media.style.display = "block";
                media.title = "Click to add another preview image/video";

                media.addEventListener("click", (e) => {
                    e.stopPropagation();
                    fileInput.click();
                });

                cell.appendChild(media);

                if (p.custom && p.file) {
                    const removePreviewBtn = document.createElement("button");
                    removePreviewBtn.type = "button";
                    removePreviewBtn.textContent = "✕";
                    removePreviewBtn.title = "Remove this preview";
                    styleSmallBtn(removePreviewBtn);
                    removePreviewBtn.style.position = "absolute";
                    removePreviewBtn.style.top = "2px";
                    removePreviewBtn.style.right = "2px";
                    removePreviewBtn.style.width = "22px";
                    removePreviewBtn.style.backgroundColor = "rgba(0,0,0,0.6)";
                    removePreviewBtn.style.borderColor = "rgba(255,255,255,0.2)";

                    removePreviewBtn.addEventListener("click", async (e) => {
                        e.stopPropagation();
                        if (!confirm("Remove this preview image/video?")) return;

                        try {
                            const response = await api.fetchApi(
                                `/magik_extended_lora_loader/set_lora_preview?name=${encodeURIComponent(name)}&file=${encodeURIComponent(p.file)}`,
                                { method: "DELETE" }
                            );

                            if (!response.ok) {
                                notify("error", `Failed to remove preview: ${await readError(response)}`);
                                return;
                            }

                            await refreshPreview();
                        } catch (error) {
                            console.error("Failed to remove preview:", error);
                            notify("error", "Failed to remove preview (see console)");
                        }
                    });

                    cell.appendChild(removePreviewBtn);

                    cell.draggable = true;
                    cell.dataset.custom = "true";
                    cell.dataset.file = p.file;
                    cell.dataset.index = p.index;

                    cell.addEventListener('dragstart', (e) => {
                        draggedPreviewIndex = p.index;
                        e.dataTransfer.effectAllowed = 'move';
                        cell.style.opacity = "0.5";
                        e.stopPropagation();
                    });
                    cell.addEventListener('dragend', () => {
                        draggedPreviewIndex = null;
                        cell.style.opacity = "1";
                        cell.style.outline = "none";
                    });
                    cell.addEventListener('dragover', (e) => {
                        e.preventDefault();
                        e.stopPropagation();
                        e.dataTransfer.dropEffect = 'move';
                        cell.style.outline = "2px solid #4a9eff";
                        cell.style.outlineOffset = "2px";
                    });
                    cell.addEventListener('dragleave', (e) => {
                        cell.style.outline = "none";
                    });
                    cell.addEventListener('drop', async (e) => {
                        e.preventDefault();
                        e.stopPropagation();
                        cell.style.outline = "none";

                        const targetIndex = p.index;
                        if (draggedPreviewIndex !== null && draggedPreviewIndex !== targetIndex) {
                            const customCells = Array.from(previewStrip.children).filter(c => c.dataset.custom === "true");
                            const fromIdx = customCells.findIndex(c => parseInt(c.dataset.index) === draggedPreviewIndex);
                            const toIdx = customCells.findIndex(c => parseInt(c.dataset.index) === targetIndex);

                            if (fromIdx !== -1 && toIdx !== -1) {
                                const [moved] = customCells.splice(fromIdx, 1);
                                customCells.splice(toIdx, 0, moved);

                                const fileNames = customCells.map(c => c.dataset.file);
                                try {
                                    const response = await api.fetchApi(
                                        `/magik_extended_lora_loader/reorder_lora_preview?name=${encodeURIComponent(name)}`,
                                        {
                                            method: "POST",
                                            headers: { "Content-Type": "application/json" },
                                            body: JSON.stringify({ files: fileNames })
                                        }
                                    );
                                    if (response.ok) {
                                        await refreshPreview();
                                    } else {
                                        notify("error", "Failed to reorder previews");
                                    }
                                } catch (err) {
                                    console.error("Failed to reorder previews:", err);
                                }
                            }
                        }
                    });
                } else {
                    cell.dataset.custom = "false";
                }

                return cell;
            }

            function makeAddCell() {
                const cell = document.createElement("div");
                cell.dataset.previewCell = "true";
                cell.textContent = "+";
                cell.title = "Add preview image(s)/video(s)";
                cell.style.flex = "0 0 auto";
                cell.style.width = "40px";
                cell.style.height = "144px";
                cell.style.display = "flex";
                cell.style.alignItems = "center";
                cell.style.justifyContent = "center";
                cell.style.border = "1px dashed #555";
                cell.style.borderRadius = "6px";
                cell.style.color = "#888";
                cell.style.fontSize = "18px";
                cell.style.cursor = "pointer";
                cell.style.boxSizing = "border-box";
                cell.addEventListener("click", (e) => {
                    e.stopPropagation();
                    fileInput.click();
                });
                return cell;
            }

            async function refreshPreview() {
                const name = select.value;

                previewStrip.innerHTML = "";

                if (!name) {
                    previewWrap.style.display = "none";
                    return;
                }

                let previews = [];

                try {
                    const resp = await api.fetchApi(
                        `/magik_extended_lora_loader/get_lora_preview?name=${encodeURIComponent(name)}&info=1`
                    );

                    if (resp.ok) {
                        const meta = await resp.json();

                        if (Array.isArray(meta.previews) && meta.previews.length) {
                            previews = meta.previews;
                        } else if (meta.kind) {
                            previews = [{ index: 0, kind: meta.kind, custom: meta.custom, token: "" }];
                        }
                    }
                } catch (error) {
                    console.error("Failed to fetch preview info:", error);
                }

                if (select.value !== name) return;

                if (!previews.length) {
                    previews = [{ index: 0, kind: null, custom: false, token: "" }];
                }

                for (const p of previews) {
                    previewStrip.appendChild(makeThumb(name, p));
                }

                previewStrip.appendChild(makeAddCell());

                previewWrap.style.display = "block";
                linkBtn.style.display = "block";
                exportBtn.style.display = "block";
                updateExportBtn();
                requestSync();
            }

            row.appendChild(topLine);
            row.appendChild(midLine);
            row.appendChild(previewWrap);
            row.appendChild(fileInput);

            refreshPreview();

            textareaMetaMap.set(rowTrigArea, { entry, key: "trig_height" });

            textareaResizeObserver.observe(rowTrigArea);

            linkBtn.addEventListener("click", async (e) => {
                e.stopPropagation();

                const name = select.value;
                if (!name) return;

                try {
                    const response = await api.fetchApi(
                        `/magik_extended_lora_loader/get_lora_link?name=${encodeURIComponent(name)}`
                    );

                    if (response.ok) {
                        const data = await response.json();

                        if (data.url && /^https?:\/\//i.test(data.url)) {
                            window.open(data.url, "_blank", "noopener,noreferrer");
                        }
                    }
                } catch (error) {
                    console.error("Failed to open LoRA link:", error);
                }
            });

            exportBtn.addEventListener("click", (e) => {
                e.stopPropagation();
                entry.export = entry.export === false;
                updateExportBtn();
                syncHidden();
            });

            // Multi-upload fix: snapshot the FileList into a real array BEFORE
            // clearing the input, because input.value = "" empties the live
            // FileList object that input.files points to.
            fileInput.addEventListener("change", async () => {
                const name = select.value;
                const filesArr = fileInput.files ? Array.from(fileInput.files) : [];
                fileInput.value = "";

                if (!name || filesArr.length === 0) return;

                const form = new FormData();
                for (const file of filesArr) {
                    form.append("file", file);
                }

                try {
                    const response = await api.fetchApi(
                        `/magik_extended_lora_loader/set_lora_preview?name=${encodeURIComponent(name)}`,
                        { method: "POST", body: form }
                    );

                    if (!response.ok) {
                        notify("error", `Failed to save previews: ${await readError(response)}`);
                        return;
                    }

                    notify("success", `${filesArr.length} preview(s) saved for ${name}`);
                    await refreshPreview();
                } catch (error) {
                    console.error("Failed to save previews:", error);
                    notify("error", "Failed to save previews (see console)");
                }
            });

            enable.addEventListener("change", () => {
                entry.enabled = enable.checked;
                applyRowState(row, entry);
                syncHidden();
            });

            const applySelection = () => {
                entry.lora_name = select.value;
                applyRowState(row, entry);
                refreshPreview();
                syncHidden();
            };

            select.addEventListener("change", applySelection);

            strength.addEventListener("input", () => {
                const val = parseFloat(strength.value);

                if (Number.isFinite(val)) {
                    entry.strength_model = val;
                }

                syncHidden();
            });

            const prepareDrag = (e) => {
                if (e.button !== 0) return;
                const idx = currentRows().indexOf(row);
                if (idx < 0) return;

                e.preventDefault();
                e.stopPropagation();

                pendingDragStart = { x: e.clientX, y: e.clientY, idx, row };
            };

            grip.addEventListener("pointerdown", prepareDrag);

            row.style.cursor = "grab";
            row.addEventListener("pointerdown", (e) => {
                if (e.target.closest("input, select, button, textarea, label, a, img, video, [data-preview-cell='true']")) return;
                prepareDrag(e);
            });

            rowTrigArea.addEventListener("input", () => {
                entry.triggers = rowTrigArea.value;
                syncHidden();
                requestSync();
            });

            removeBtn.addEventListener("click", () => {
                const idx = node.properties.multi_loras.indexOf(entry);
                if (idx >= 0) {
                    node.properties.multi_loras.splice(idx, 1);
                }
                renderList();
                syncHidden();
            });

            setTimeout(() => {
                if (!entry.trig_height) {
                    fitTextarea(rowTrigArea, 42, 160);
                }
            }, 0);

            return row;
        }

        function applyColumns() {
            const cols = Math.min(4, Math.max(1, parseInt(node.properties.columns, 10) || 1));

            if (cols === 1) {
                list.style.display = "flex";
                list.style.flexDirection = "column";
                list.style.gridTemplateColumns = "";
            } else {
                list.style.display = "grid";
                list.style.gridTemplateColumns = `repeat(${cols}, minmax(0, 1fr))`;
            }
        }

        function renderList() {
            list.querySelectorAll("textarea").forEach((el) => textareaResizeObserver.unobserve(el));
            list.innerHTML = "";

            node.properties.multi_loras.forEach((entry) => {
                const row = createRow(entry);
                list.appendChild(row);
            });

            requestSync();
        }

        const PRESETS_URL = "/magik_extended_lora_loader/stack_presets";
        let stackPresetNames = [];

        function notify(severity, detail) {
            try {
                app.extensionManager.toast.add({
                    severity,
                    summary: "Magik Extended Lora Loader",
                    detail,
                    life: 4000,
                });
                return;
            } catch (e) {
                // older frontends have no toast API
            }

            if (severity === "error") {
                console.error(`[MagikExtendedLoraLoader] ${detail}`);
                window.alert(detail);
            } else {
                console.warn(`[MagikExtendedLoraLoader] ${detail}`);
            }
        }

        async function readError(response) {
            try {
                const text = await response.text();
                return text || `HTTP ${response.status}`;
            } catch (e) {
                return `HTTP ${response.status}`;
            }
        }

        function setPresetButtonsDisabled(disabled) {
            loadPresetBtn.disabled = disabled;
            savePresetBtn.disabled = disabled;
            deletePresetBtn.disabled = disabled;
        }

        function fillStackPresetSelect(selected) {
            stackPresetSelect.innerHTML = "";

            const placeholder = document.createElement("option");
            placeholder.value = "";
            placeholder.textContent = "(select preset)";
            stackPresetSelect.appendChild(placeholder);

            for (const name of stackPresetNames) {
                const opt = document.createElement("option");
                opt.value = name;
                opt.textContent = name;
                stackPresetSelect.appendChild(opt);
            }

            stackPresetSelect.value =
                selected && stackPresetNames.includes(selected) ? selected : "";
        }

        async function fetchStackPresetNames(selected) {
            try {
                const response = await api.fetchApi(PRESETS_URL);

                if (!response.ok) {
                    notify("error", `Failed to list presets: ${await readError(response)}`);
                    return;
                }

                const data = await response.json();

                stackPresetNames = Array.isArray(data?.presets)
                    ? data.presets.map((x) => String(x))
                    : [];

                fillStackPresetSelect(selected ?? stackPresetSelect.value);
            } catch (error) {
                console.error("Failed to list stack presets:", error);
            }
        }

        async function saveStackPreset() {
            const name = (window.prompt("Preset name:", stackPresetSelect.value || "") || "").trim();
            if (!name) return;

            if (stackPresetNames.includes(name) && !window.confirm(`Overwrite preset "${name}"?`)) {
                return;
            }

            setPresetButtonsDisabled(true);

            try {
                const response = await api.fetchApi(PRESETS_URL, {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({
                        name,
                        preset: {
                            description: node.properties.multi_description || "",
                            loras: node.properties.multi_loras || [],
                        },
                    }),
                });

                if (!response.ok) {
                    notify("error", `Failed to save preset: ${await readError(response)}`);
                    return;
                }

                await fetchStackPresetNames(name);
                notify("success", `Preset "${name}" saved`);
            } catch (error) {
                console.error("Failed to save stack preset:", error);
                notify("error", "Failed to save preset (see console)");
            } finally {
                setPresetButtonsDisabled(false);
            }
        }

        async function loadStackPreset() {
            const name = stackPresetSelect.value;

            if (!name) {
                notify("warn", "Select a preset to load first");
                return;
            }

            setPresetButtonsDisabled(true);

            try {
                const response = await api.fetchApi(
                    `${PRESETS_URL}?name=${encodeURIComponent(name)}`
                );

                if (!response.ok) {
                    notify("error", `Failed to load preset: ${await readError(response)}`);
                    return;
                }

                const data = await response.json();
                const preset = data?.preset;

                if (!preset || !Array.isArray(preset.loras)) {
                    notify("error", `Preset "${name}" is malformed`);
                    return;
                }

                const loras = preset.loras.map(normalizeEntry);

                node.properties.multi_loras = loras.length ? loras : [createEmptyEntry()];
                node.properties.multi_description =
                    typeof preset.description === "string" ? preset.description : "";

                descArea.value = node.properties.multi_description;

                renderList();
                syncHidden();
                requestSync();

                const missing = [
                    ...new Set(
                        loras
                            .map((e) => e.lora_name)
                            .filter((n) => n && !loraOptions.includes(n))
                    ),
                ];

                if (missing.length) {
                    notify("warn", `LoRA file(s) not found: ${missing.join(", ")}`);
                }
            } catch (error) {
                console.error("Failed to load stack preset:", error);
                notify("error", "Failed to load preset (see console)");
            } finally {
                setPresetButtonsDisabled(false);
            }
        }

        async function deleteStackPreset() {
            const name = stackPresetSelect.value;

            if (!name) {
                notify("warn", "Select a preset to delete first");
                return;
            }

            if (!window.confirm(`Delete preset "${name}"?`)) return;

            setPresetButtonsDisabled(true);

            try {
                const response = await api.fetchApi(
                    `${PRESETS_URL}?name=${encodeURIComponent(name)}`,
                    { method: "DELETE" }
                );

                if (!response.ok) {
                    notify("error", `Failed to delete preset: ${await readError(response)}`);
                    return;
                }

                await fetchStackPresetNames("");
            } catch (error) {
                console.error("Failed to delete stack preset:", error);
                notify("error", "Failed to delete preset (see console)");
            } finally {
                setPresetButtonsDisabled(false);
            }
        }

        loadPresetBtn.addEventListener("click", loadStackPreset);
        savePresetBtn.addEventListener("click", saveStackPreset);
        deletePresetBtn.addEventListener("click", deleteStackPreset);

        descArea.addEventListener("input", () => {
            node.properties.multi_description = descArea.value;
            node.setDirtyCanvas(true);
        });

        addBtn.addEventListener("click", () => {
            const arr = node.properties.multi_loras;
            const newEntry = createEmptyEntry();

            if (arr.length > 0) {
                const lastEntry = arr[arr.length - 1];

                if (lastEntry.lora_name) {
                    newEntry.lora_name = lastEntry.lora_name;
                }
            }

            arr.push(newEntry);

            renderList();
            syncHidden();
        });

        refreshBtn.addEventListener("click", async () => {
            refreshBtn.disabled = true;
            await fetchLoraOptions();
            refreshBtn.disabled = false;
        });

        root.addEventListener(
            "wheel",
            (e) => {
                const target = e.target;

                if (target.closest(".magik-preview-strip")) {
                    e.stopPropagation();
                    return;
                }

                let shouldZoom = true;

                if (target.tagName === "TEXTAREA") {
                    const atTop = target.scrollTop === 0;
                    const atBottom =
                        target.scrollTop + target.clientHeight >=
                        target.scrollHeight - 1;

                    if (e.deltaY < 0 && !atTop) {
                        shouldZoom = false;
                    } else if (e.deltaY > 0 && !atBottom) {
                        shouldZoom = false;
                    }
                }

                if (shouldZoom) {
                    const listAtTop = root.scrollTop <= 0;
                    const listAtBottom =
                        root.scrollTop + root.clientHeight >=
                        root.scrollHeight - 1;

                    if (e.deltaY < 0 && !listAtTop) {
                        shouldZoom = false;
                    } else if (e.deltaY > 0 && !listAtBottom) {
                        shouldZoom = false;
                    }
                }

                if (shouldZoom) {
                    app.canvas.canvas.dispatchEvent(
                        new WheelEvent("wheel", {
                            deltaX: e.deltaX,
                            deltaY: e.deltaY,
                            deltaZ: e.deltaZ,
                            deltaMode: e.deltaMode,
                            ctrlKey: e.ctrlKey,
                            altKey: e.altKey,
                            shiftKey: e.shiftKey,
                            metaKey: e.metaKey,
                            clientX: e.clientX,
                            clientY: e.clientY,
                            screenX: e.screenX,
                            screenY: e.screenY,
                            bubbles: true,
                            cancelable: true,
                        })
                    );

                    e.preventDefault();
                }
            },
            { passive: false }
        );

        let isPanning = false;
        let lastMouseX = 0;
        let lastMouseY = 0;

        root.addEventListener("mousedown", (e) => {
            if (e.button === 1) {
                isPanning = true;
                lastMouseX = e.clientX;
                lastMouseY = e.clientY;
                e.preventDefault();
            }
        });

        const onMouseMove = (e) => {
            if (!isPanning) return;

            const deltaX = e.clientX - lastMouseX;
            const deltaY = e.clientY - lastMouseY;

            app.canvas.ds.offset[0] += deltaX / app.canvas.ds.scale;
            app.canvas.ds.offset[1] += deltaY / app.canvas.ds.scale;

            lastMouseX = e.clientX;
            lastMouseY = e.clientY;

            app.canvas.setDirty(true, true);
            e.preventDefault();
        };

        const onMouseUp = (e) => {
            if (isPanning && e.button === 1) {
                isPanning = false;
                e.preventDefault();
            }
        };

        window.addEventListener("mousemove", onMouseMove);
        window.addEventListener("mouseup", onMouseUp);
        window.addEventListener("pointermove", onDragPointerMove);
        window.addEventListener("pointerup", onDragPointerUp);
        window.addEventListener("pointercancel", onDragPointerUp);

        const oldOnRemoved = node.onRemoved;

        node.onRemoved = function () {
            if (oldOnRemoved) oldOnRemoved.apply(this, arguments);

            window.removeEventListener("mousemove", onMouseMove);
            window.removeEventListener("mouseup", onMouseUp);
            window.removeEventListener("pointermove", onDragPointerMove);
            window.removeEventListener("pointerup", onDragPointerUp);
            window.removeEventListener("pointercancel", onDragPointerUp);

            textareaResizeObserver.disconnect();
        };

        const originalComputeSize = node.computeSize;

        node.computeSize = function () {
            const res = originalComputeSize
                ? originalComputeSize.apply(this, arguments)
                : [0, 0];

            if (!Array.isArray(res)) {
                return [node.properties.custom_width, MIN_NODE_HEIGHT];
            }

            if (res[0] < 520) {
                res[0] = Math.max(res[0], 520);
            }

            if (res[1] < MIN_NODE_HEIGHT) {
                res[1] = MIN_NODE_HEIGHT;
            }

            return res;
        };

        const originalOnResize = node.onResize;

        node.onResize = function (size) {
            if (originalOnResize) originalOnResize.apply(this, arguments);

            if (autoSizeLock) return;

            if (size && size[0] && size[1]) {
                if (size[1] < MIN_NODE_HEIGHT) {
                    autoSizeLock = true;
                    size[1] = MIN_NODE_HEIGHT;
                    this.setSize(size);
                    autoSizeLock = false;
                }

                node.properties.custom_width = size[0];
                node.properties.custom_height = size[1];

                requestSync();
            }
        };

        const originalOnDrawForeground = node.onDrawForeground;

        node.onDrawForeground = function (ctx) {
            if (originalOnDrawForeground) {
                originalOnDrawForeground.apply(this, arguments);
            }

            const visible = isWidgetVisible();

            if (!syncedOnce) {
                syncedOnce = true;
                applySavedDescHeight();
                requestSync();
            } else if (visible && lastWidgetVisible === false) {
                applySavedDescHeight();
                requestSync();
            }

            lastWidgetVisible = visible;
        };

        const originalOnConfigure = node.onConfigure;

        node.onConfigure = function () {
            if (originalOnConfigure) {
                originalOnConfigure.apply(this, arguments);
            }

            setTimeout(() => {
                if (listWidget?.value) {
                    try {
                        const parsed = JSON.parse(listWidget.value);

                        if (Array.isArray(parsed)) {
                            node.properties.multi_loras = parsed.map(normalizeEntry);
                        }
                    } catch (e) {
                        // ignore broken JSON
                    }
                }

                if (
                    !Array.isArray(node.properties.multi_loras) ||
                    node.properties.multi_loras.length === 0
                ) {
                    node.properties.multi_loras = [createEmptyEntry()];
                }

                if (node.properties.lora_color_root === undefined) {
                    node.properties.lora_color_root = "";
                }

                descArea.value = node.properties.multi_description || "";

                applySavedDescHeight();
                hideServiceWidgets();
                syncToolbarState();
                applyColumns();
                renderList();
                syncHidden();
                requestSync();
            }, 100);
        };

        const originalSerialize = node.serialize;

        node.serialize = function () {
            writeHiddenState();

            return originalSerialize
                ? originalSerialize.apply(this, arguments)
                : {};
        };

        setTimeout(async () => {
            hideServiceWidgets();

            if (templateWidget?.options?.values?.length) {
                loraOptions = [...templateWidget.options.values];

                if (!loraOptions.includes("")) {
                    loraOptions.unshift("");
                }
            } else {
                await fetchLoraOptions();
            }

            await fetchStackPresetNames();

            if (
                listWidget?.value &&
                typeof listWidget.value === "string" &&
                listWidget.value.trim() !== "" &&
                listWidget.value.trim() !== "[]"
            ) {
                try {
                    const parsed = JSON.parse(listWidget.value);

                    if (Array.isArray(parsed)) {
                        node.properties.multi_loras = parsed.map(normalizeEntry);
                    }
                } catch (e) {
                    // ignore broken JSON
                }
            }

            if (
                !Array.isArray(node.properties.multi_loras) ||
                node.properties.multi_loras.length === 0
            ) {
                node.properties.multi_loras = [createEmptyEntry()];
            }

            if (node.properties.lora_color_root === undefined) {
                node.properties.lora_color_root = "";
            }

            descArea.value = node.properties.multi_description || "";

            applySavedDescHeight();
            syncToolbarState();
            applyColumns();
            renderList();
            syncHidden();
            requestSync();
        }, 250);
    },
});