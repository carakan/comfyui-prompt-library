"""A prompt library for ComfyUI: categorize prompts once, switch them fast.

Entries live in one JSON file under the user directory
(`user/default/prompts/library.json`), so they survive ComfyUI updates
and can be edited or versioned by hand. The pick node turns an entry
into the two strings any sampler understands; the save node writes or
updates an entry from anywhere in a workflow.

`{a|b|c}` groups are resolved exactly like the SD.cpp sampler resolves
them (ComfyUI-Impact-Pack's wildcard engine when installed, otherwise a
local seeded expander), and weight syntax — `(word:1.5)` or `word:1.5` —
passes through untouched.
"""

import json
import os
import random
import re
import threading

import folder_paths
from comfy_api.latest import io

_LOCK = threading.RLock()


def library_path():
    return os.path.join(folder_paths.get_user_directory(), "default", "prompts", "library.json")


def load_library():
    path = library_path()
    if not os.path.isfile(path):
        return {"entries": []}
    try:
        with open(path, "r", encoding="utf-8") as handle:
            library = json.load(handle)
    except json.JSONDecodeError as error:
        print(f"[prompt-library] ignoring broken library file: {error}")
        return {"entries": []}
    if not isinstance(library, dict) or not isinstance(library.get("entries"), list):
        print("[prompt-library] ignoring malformed library file: expected an 'entries' list")
        return {"entries": []}
    return library


def save_library(library):
    # The library file may be a symlink into a repo that versions it. Writing
    # to the link and renaming over it would replace the link with a plain
    # file, so the write goes to the link target and the link survives.
    target = os.path.realpath(library_path())
    os.makedirs(os.path.dirname(target), exist_ok=True)
    tmp = f"{target}.tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(library, handle, indent=2, ensure_ascii=False)
        handle.write("\n")
    os.replace(tmp, target)


def entry_key(entry):
    return f"{entry['category']} / {entry['name']}"


def ordered_entries(library):
    """The entries in display order.

    Grouped by category, then by name, both sorted case-insensitively, so
    the order follows the entries themselves and never needs maintaining.
    """
    return sorted(library.get("entries", []),
                  key=lambda entry: (entry["category"].casefold(), entry["name"].casefold()))


PARTIAL_CATEGORY = "PartialPrompt"
PARTIAL_NONE = "(none)"
PARTIAL_SLOTS = tuple(f"partial_{index}" for index in range(1, 9))


def library_keys(include_partials=False):
    entries = ordered_entries(load_library())
    if not include_partials:
        entries = [entry for entry in entries
                   if entry.get("category") != PARTIAL_CATEGORY]
    return [entry_key(entry) for entry in entries]


def partial_entries():
    return [entry for entry in ordered_entries(load_library())
            if entry.get("category") == PARTIAL_CATEGORY]


def partial_names():
    return [entry["name"] for entry in partial_entries()]


def combine_partials(selected):
    """Join the chosen PartialPrompt entries into one positive/negative pair.

    Positives keep the selected slot order and are separated by a blank line,
    matching the section layout of the library prompts. Negatives are merged
    into one comma-separated list with case-insensitive duplicates removed.
    """
    by_name = {entry["name"]: entry for entry in partial_entries()}
    positives, negatives = [], []
    seen_names, seen_negatives = set(), set()
    for name in selected:
        if not name or name == PARTIAL_NONE or name in seen_names:
            continue
        seen_names.add(name)
        entry = by_name.get(name)
        if entry is None:
            available = ", ".join(by_name) or "none"
            raise RuntimeError(
                f"'{name}' is not a {PARTIAL_CATEGORY} entry "
                f"(available: {available}). "
                "Reload node definitions (R) after the library changed."
            )
        positive = (entry.get("positive") or "").strip()
        if positive:
            positives.append(positive)
        for part in re.split(r"[,\n]", entry.get("negative") or ""):
            item = part.strip(" .;")
            if item and item.casefold() not in seen_negatives:
                seen_negatives.add(item.casefold())
                negatives.append(item)
    return "\n\n".join(positives), ", ".join(negatives)


def _split_group(content):
    """Split the body of a brace group on the pipes outside nested groups."""
    parts = []
    depth = 0
    current = ""
    for char in content:
        if char == "{":
            depth += 1
            current += char
        elif char == "}":
            depth -= 1
            current += char
        elif char == "|" and depth == 0:
            parts.append(current)
            current = ""
        else:
            current += char
    parts.append(current)
    return parts


def _expand_groups(text, rng):
    """Keep one alternative of every {a|b|c} group in `text`.

    Nested groups work: {red|{blue|white}} picks red, blue or white. A group
    with a single option loses its braces, and a brace that never closes is
    left alone.
    """
    out = []
    index = 0
    length = len(text)
    while index < length:
        char = text[index]
        if char == "{":
            depth = 0
            end = index
            while end < length:
                if text[end] == "{":
                    depth += 1
                elif text[end] == "}":
                    depth -= 1
                    if depth == 0:
                        break
                end += 1
            if end >= length:
                out.append(text[index:])
                break
            chosen = rng.choice(_split_group(text[index + 1:end]))
            out.append(_expand_groups(chosen, rng))
            index = end + 1
        else:
            out.append(char)
            index += 1
    return "".join(out)


def randomize_prompt_groups(text, seed=None):
    rng = random.Random(seed) if seed is not None else random.Random()
    return _expand_groups(text, rng)


_wildcard_expander = None


def expand_prompt_groups(text, seed=None):
    """Resolve {a|b|c} groups in `text`.

    ComfyUI-Impact-Pack ships a seeded expander that also understands weights
    ({5::red|1::blue}) and wildcard files (__name__), so it is used when that
    pack is installed. The local expander keeps this node working without it.
    """
    global _wildcard_expander
    if _wildcard_expander is None:
        try:
            # Imported here, not at module scope: custom node packs are loaded
            # in filesystem order, so Impact Pack may not have put its modules
            # directory on sys.path yet.
            from impact.wildcards import process
            _wildcard_expander = process
        except ImportError:
            _wildcard_expander = randomize_prompt_groups
    return _wildcard_expander(text, seed)


class PromptLibraryPick(io.ComfyNode):
    """One library entry as the positive/negative strings every node takes."""

    @classmethod
    def define_schema(cls):
        keys = library_keys()
        return io.Schema(
            node_id="PromptLibraryPick",
            display_name="Prompt Library",
            category="prompt_library",
            inputs=[
                io.Combo.Input("prompt", options=keys or ["(library is empty)"],
                               default=keys[0] if keys else "(library is empty)"),
                io.Boolean.Input("expand_random", default=True,
                                 tooltip="Resolve {a|b|c} groups here. Turn off to pass them through untouched (the SD.cpp sampler then draws them itself)."),
                io.Int.Input("seed", default=0, min=0, max=0xffffffffffffffff,
                             control_after_generate=True,
                             tooltip="Draw of the {a|b|c} groups when expand_random is on. Use 'randomize' after generate for a new pick every run."),
            ],
            outputs=[
                io.String.Output("positive"),
                io.String.Output("negative"),
            ],
            hidden=[io.Hidden.extra_pnginfo],
        )

    @classmethod
    def execute(cls, prompt, expand_random, seed):
        for entry in load_library()["entries"]:
            if (entry_key(entry) == prompt
                    and entry.get("category") != PARTIAL_CATEGORY):
                break
        else:
            keys = ", ".join(library_keys()) or "none"
            raise RuntimeError(
                f"'{prompt}' is not in the prompt library (available: {keys}). "
                "Reload node definitions (R) after the library changed."
            )
        positive = entry.get("positive", "")
        negative = entry.get("negative", "")
        if expand_random:
            positive = expand_prompt_groups(positive, seed)
            negative = expand_prompt_groups(negative, seed)
        # SaveImage copies extra_pnginfo verbatim into the PNG; record the pair.
        extra = getattr(cls.hidden, "extra_pnginfo", None)
        if isinstance(extra, dict):
            extra["prompt_library"] = {"positive": positive, "negative": negative}
        return io.NodeOutput(positive, negative)


class PromptLibraryPartialPick(io.ComfyNode):
    """Combine up to eight PartialPrompt entries into one prompt pair."""

    @classmethod
    def define_schema(cls):
        names = partial_names()
        options = [PARTIAL_NONE] + names
        tooltip = ("Pick a PartialPrompt entry by name; '(none)' skips this slot. "
                   "Selected slots are joined in order, separated by a blank line.")
        return io.Schema(
            node_id="PromptLibraryPartialPick",
            display_name="Prompt Library Partials",
            category="prompt_library",
            inputs=[
                *[io.Combo.Input(slot, options=options, default=PARTIAL_NONE,
                                 tooltip=tooltip)
                  for slot in PARTIAL_SLOTS],
                io.Boolean.Input("expand_random", default=True,
                                 tooltip="Resolve {a|b|c} groups here. Turn off to pass them through untouched (the SD.cpp sampler then draws them itself)."),
                io.Int.Input("seed", default=0, min=0, max=0xffffffffffffffff,
                             control_after_generate=True,
                             tooltip="Draw of the {a|b|c} groups when expand_random is on. Use 'randomize' after generate for a new pick every run."),
            ],
            outputs=[
                io.String.Output("positive"),
                io.String.Output("negative"),
            ],
            hidden=[io.Hidden.extra_pnginfo],
        )

    @classmethod
    def execute(cls, partial_1, partial_2, partial_3, partial_4,
                partial_5, partial_6, partial_7, partial_8,
                expand_random, seed):
        positive, negative = combine_partials(
            [partial_1, partial_2, partial_3, partial_4,
             partial_5, partial_6, partial_7, partial_8])
        if expand_random:
            if positive:
                positive = expand_prompt_groups(positive, seed)
            if negative:
                negative = expand_prompt_groups(negative, seed)
        # SaveImage copies extra_pnginfo verbatim into the PNG; record the pair.
        extra = getattr(cls.hidden, "extra_pnginfo", None)
        if isinstance(extra, dict):
            extra["prompt_library"] = {"positive": positive, "negative": negative}
        return io.NodeOutput(positive, negative)


class PromptLibrarySave(io.ComfyNode):
    """Write one library entry, editing an existing one in place; output node."""

    @classmethod
    def define_schema(cls):
        options = ["(new entry)"] + library_keys(include_partials=True)
        return io.Schema(
            node_id="PromptLibrarySave",
            display_name="Save to Prompt Library",
            category="prompt_library",
            is_output_node=True,
            inputs=[
                io.Combo.Input("entry", options=options, default=options[0],
                               tooltip="Pick a saved entry to edit and its saved text fills the fields below. '(new entry)' leaves them untouched."),
                io.String.Input("category", default="",
                                placeholder="e.g. caporales"),
                io.String.Input("name", default="",
                                placeholder="e.g. qwen21 face turbo"),
                io.String.Input("positive", multiline=True, dynamic_prompts=False),
                io.String.Input("negative", multiline=True, dynamic_prompts=False),
            ],
        )

    @classmethod
    def execute(cls, entry, category, name, positive, negative):
        # `entry` only drives the frontend prefill; what lands in the library
        # is exactly the four fields below.
        category = category.strip()
        name = name.strip()
        if not category or not name:
            raise ValueError("prompt-library: category and name are required")
        if "/" in category:
            raise ValueError("prompt-library: category must not contain '/'")
        key = f"{category} / {name}"
        with _LOCK:
            library = load_library()
            entries = library["entries"]
            existing = next((e for e in entries if entry_key(e) == key), None)
            saved = {"category": category, "name": name,
                     "positive": positive, "negative": negative}
            if existing is not None:
                entries[entries.index(existing)] = saved
            else:
                entries.append(saved)
            library["entries"] = entries
            save_library(library)
        print(f"[prompt-library] saved '{key}'")
        return io.NodeOutput()


from aiohttp import web
from server import PromptServer


@PromptServer.instance.routes.get("/prompt_library/entries")
async def prompt_library_entries(request):
    """The whole library, in display order, for the node dropdowns."""
    library = load_library()
    return web.json_response({**library, "entries": ordered_entries(library)})
