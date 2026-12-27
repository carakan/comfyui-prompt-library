import { app } from "../../../scripts/app.js";

// Save-to-Prompt-Library: picking an entry in the `entry` dropdown fills the
// category/name/positive/negative widgets with the saved text, so editing
// starts from what is already there instead of losing it.
//
// The frontend commits a combo choice through BaseWidget.setValue(), which
// calls node.onWidgetChanged() after setting the new value - that is the hook
// used here. After the node saves, its dropdown is refreshed from the server
// through the api's "executed" event, so a new entry shows up without an R
// reload.
//
// The pick node's dropdown follows the order the server sends, which is the
// entries grouped by category and then by name; the same refresh applies it
// here, so a changed library shows up in both dropdowns without an R reload.

const NEW = "(new entry)";
const PARTIAL_CATEGORY = "PartialPrompt";
const PARTIAL_NONE = "(none)";

async function entries(api) {
    const res = await api.fetchApi("/prompt_library/entries");
    return (await res.json()).entries || [];
}

function keyOf(entry) {
    return `${entry.category} / ${entry.name}`;
}

function fillFields(node, key, api) {
    const split = key.indexOf(" / ");
    if (split < 0) return;
    const category = key.slice(0, split);
    const name = key.slice(split + 3);
    entries(api).then((list) => {
        const hit = list.find((e) => e.category === category && e.name === name);
        if (!hit) return;
        for (const field of ["category", "name", "positive", "negative"]) {
            const widget = node.widgets.find((w) => w.name === field);
            if (widget) widget.value = hit[field] ?? "";
        }
    });
}

function refreshOptions(node, api) {
    entries(api).then((list) => {
        const combo = node.widgets?.find((w) => w.name === "entry");
        if (!combo?.options) return;
        combo.options.values = [NEW, ...list.map(keyOf)];
        if (!combo.options.values.includes(combo.value)) {
            combo.value = NEW;
        }
        node.graph?.canvas?.setDirty(true);
    });
}

// The partials node's eight dropdowns: only PartialPrompt entries, in the
// order the server sends, with "(none)" to skip a slot.
function refreshPartialOptions(node, api) {
    entries(api).then((list) => {
        const values = [PARTIAL_NONE, ...list
            .filter((entry) => entry.category === PARTIAL_CATEGORY)
            .map((entry) => entry.name)];
        for (const widget of node.widgets ?? []) {
            if (!widget.name?.startsWith("partial_") || !widget.options) continue;
            widget.options.values = values;
            if (!values.includes(widget.value)) {
                widget.value = PARTIAL_NONE;
            }
        }
        node.graph?.canvas?.setDirty(true);
    });
}

// The pick node's own dropdown, without PartialPrompt entries, in the order
// the server sends.
function refreshPickOptions(node, api) {
    entries(api).then((list) => {
        const combo = node.widgets?.find((w) => w.name === "prompt");
        if (!combo?.options) return;
        const values = list
            .filter((entry) => entry.category !== PARTIAL_CATEGORY)
            .map(keyOf);
        if (values.length === 0) return;
        combo.options.values = values;
        if (!values.includes(combo.value)) {
            combo.value = values[0];
        }
        node.graph?.canvas?.setDirty(true);
    });
}

app.registerExtension({
    name: "comfyui-prompt-library",
    async beforeRegisterNodeDef(nodeType, nodeData, app) {
        const isSave = nodeData?.name === "PromptLibrarySave";
        const isPick = nodeData?.name === "PromptLibraryPick";
        const isPartial = nodeData?.name === "PromptLibraryPartialPick";
        if (!isSave && !isPick && !isPartial) return;

        // The app's own api instance is the one the frontend dispatches on.
        const api = app.api;

        const onNodeCreated = nodeType.prototype.onNodeCreated;
        nodeType.prototype.onNodeCreated = function () {
            const result = onNodeCreated?.apply(this, arguments);
            if (isPick) {
                refreshPickOptions(this, api);
            } else if (isPartial) {
                refreshPartialOptions(this, api);
            }
            const previous = this.onWidgetChanged;
            this.onWidgetChanged = function (widgetName, value, oldValue, widget) {
                previous?.apply(this, arguments);
                const name = widget?.name ?? widgetName;
                if (isSave && name === "entry" && value && value !== NEW) {
                    fillFields(this, value, api);
                }
            };
            return result;
        };

        // After the node saves, refresh its entry dropdown so a newly saved
        // entry shows up without reloading node definitions.
        api.addEventListener("executed", (event) => {
            const detail = event?.detail ?? event;
            const id = detail?.node;
            const node = id === undefined || id === null
                ? null
                : app.graph?.getNodeById?.(Number(id)) ?? app.graph?.nodes?.find((n) => String(n.id) === String(id));
            if (!node) return;
            if (node.type === "PromptLibrarySave") {
                refreshOptions(node, api);
                for (const other of app.graph?.nodes ?? []) {
                    if (other.type === "PromptLibraryPartialPick") {
                        refreshPartialOptions(other, api);
                    }
                }
            } else if (node.type === "PromptLibraryPick") {
                refreshPickOptions(node, api);
            } else if (node.type === "PromptLibraryPartialPick") {
                refreshPartialOptions(node, api);
            }
        });
    },
});
