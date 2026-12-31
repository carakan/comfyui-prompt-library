#!/usr/bin/env python3
"""Check the prompt library pick, partial pick and save nodes.

The main pick node must only expose non-PartialPrompt entries; PartialPrompt
entries belong to the eight partial slots. The partial node joins the chosen
positives in slot order and merges negatives into one deduplicated list.

Run it from the ComfyUI directory:

    ./venv/bin/python custom_nodes/comfyui-prompt-library/tests/test_prompt_library.py
"""

import importlib.util
import json
import os
import sys
import tempfile
import types
import unittest
from unittest import mock

PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
COMFY = os.path.dirname(os.path.dirname(PLUGIN))
if COMFY not in sys.path:
    sys.path.insert(0, COMFY)

# nodes.py registers aiohttp routes on PromptServer at import time. Outside a
# running ComfyUI server the singleton does not exist, so provide a minimal
# stand-in before loading the module.
routes = types.SimpleNamespace(get=lambda path: (lambda handler: handler))
fake_server = types.ModuleType("server")
fake_server.PromptServer = type(
    "PromptServer", (), {"instance": types.SimpleNamespace(routes=routes)})
sys.modules["server"] = fake_server

_spec = importlib.util.spec_from_file_location(
    "prompt_library_nodes", os.path.join(PLUGIN, "nodes.py"))
nodes = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(nodes)

BASE_LIBRARY = {
    "entries": [
        {"category": "PartialPrompt", "name": "Subject - portrait",
         "positive": "Subject: portrait of a {red|blue} woman",
         "negative": "bad hands, blurry"},
        {"category": "PartialPrompt", "name": "Face - warm",
         "positive": "Face: warm smile",
         "negative": "Blurry, closed eyes"},
        {"category": "PartialPrompt", "name": "Background",
         "positive": "Background: smoke studio", "negative": "clutter"},
        {"category": "Morenada", "name": "Nude bowler hat",
         "positive": "Subject: full prompt", "negative": "dress"},
        {"category": "Caporales", "name": "Skirt",
         "positive": "Subject: other", "negative": "hat"},
    ]
}
ALL_KEYS = [
    "Caporales / Skirt",
    "Morenada / Nude bowler hat",
    "PartialPrompt / Background",
    "PartialPrompt / Face - warm",
    "PartialPrompt / Subject - portrait",
]
PICK_KEYS = ALL_KEYS[:2]
PARTIAL_NAMES = ["Background", "Face - warm", "Subject - portrait"]


class LibraryTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "library.json")
        with open(self.path, "w", encoding="utf-8") as handle:
            json.dump(BASE_LIBRARY, handle)
        self.patch = mock.patch.object(
            nodes, "library_path", return_value=self.path)
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def run_partial(self, *picks, expand=False, seed=0):
        slots = list(picks) + [nodes.PARTIAL_NONE] * (8 - len(picks))
        output = nodes.PromptLibraryPartialPick.execute(*slots, expand, seed)
        return output.args


class PartialPromptTest(LibraryTestCase):
    def test_partial_names_are_only_the_partial_category(self):
        self.assertEqual(nodes.partial_names(), PARTIAL_NAMES)

    def test_schema_has_eight_partial_slots(self):
        schema = nodes.PromptLibraryPartialPick.define_schema()
        self.assertEqual(
            [item.id for item in schema.inputs],
            [f"partial_{index}" for index in range(1, 9)]
            + ["expand_random", "seed"])
        expected = [nodes.PARTIAL_NONE] + PARTIAL_NAMES
        for item in schema.inputs[:8]:
            self.assertEqual(item.options, expected)
            self.assertFalse(
                any(option.startswith(f"{nodes.PARTIAL_CATEGORY} / ")
                    for option in item.options))
            self.assertEqual(item.default, nodes.PARTIAL_NONE)
        self.assertEqual(
            [item.id for item in schema.outputs], ["positive", "negative"])

    def test_combines_positives_in_slot_order_and_merges_negatives(self):
        subject, face, background = PARTIAL_NAMES[2], PARTIAL_NAMES[1], PARTIAL_NAMES[0]
        positive, negative = nodes.combine_partials([
            nodes.PARTIAL_NONE, subject, face, nodes.PARTIAL_NONE,
            subject, background, "", None,
        ])
        self.assertEqual(
            positive,
            "Subject: portrait of a {red|blue} woman\n\n"
            "Face: warm smile\n\n"
            "Background: smoke studio")
        self.assertEqual(negative, "bad hands, blurry, closed eyes, clutter")

    def test_execute_passes_selected_entries_without_expanding(self):
        subject, face, background = PARTIAL_NAMES[2], PARTIAL_NAMES[1], PARTIAL_NAMES[0]
        positive, negative = self.run_partial(subject, face, background)
        self.assertIn("{red|blue}", positive)
        self.assertEqual(negative, "bad hands, blurry, closed eyes, clutter")

    def test_execute_expands_groups_with_a_seeded_expander(self):
        subject = PARTIAL_NAMES[2]
        first = self.run_partial(subject, expand=True, seed=4)
        second = self.run_partial(subject, expand=True, seed=4)
        self.assertEqual(first, second)
        self.assertNotIn("{", first[0])
        self.assertRegex(first[0], r"^Subject: portrait of a (red|blue) woman$")

    def test_empty_selection_outputs_empty_strings(self):
        self.assertEqual(self.run_partial(), ("", ""))
        self.assertEqual(nodes.combine_partials([]), ("", ""))

    def test_missing_partial_raises(self):
        with self.assertRaisesRegex(RuntimeError, "PartialPrompt"):
            nodes.combine_partials(["Gone"])
        with self.assertRaisesRegex(RuntimeError, "PartialPrompt"):
            nodes.combine_partials(["PartialPrompt / Background"])


class PngInfoStorageTest(LibraryTestCase):
    """The resolved pair must reach extra_pnginfo so SaveImage stamps it."""

    def record_with(self, node, info):
        node.hidden = types.SimpleNamespace(extra_pnginfo=info)
        self.addCleanup(setattr, node, "hidden", None)

    def test_partial_pick_records_the_resolved_pair(self):
        info = {}
        self.record_with(nodes.PromptLibraryPartialPick, info)
        subject, face = PARTIAL_NAMES[2], PARTIAL_NAMES[1]
        positive, negative = self.run_partial(subject, face)
        self.assertEqual(info["prompt_library"],
                         {"positive": positive, "negative": negative})
        self.assertIn("{red|blue}", info["prompt_library"]["positive"])
        self.assertEqual(info["prompt_library"]["negative"],
                         "bad hands, blurry, closed eyes")

    def test_partial_pick_records_the_expanded_pair(self):
        info = {}
        self.record_with(nodes.PromptLibraryPartialPick, info)
        self.run_partial(PARTIAL_NAMES[2], expand=True, seed=4)
        stored = info["prompt_library"]["positive"]
        self.assertNotIn("{", stored)
        self.assertRegex(stored, r"^Subject: portrait of a (red|blue) woman$")

    def test_pick_records_the_entry_pair(self):
        info = {}
        self.record_with(nodes.PromptLibraryPick, info)
        nodes.PromptLibraryPick.execute("Morenada / Nude bowler hat", False, 0)
        self.assertEqual(info["prompt_library"],
                         {"positive": "Subject: full prompt", "negative": "dress"})

    def test_execute_without_pnginfo_does_not_raise(self):
        # cls.hidden stays None when no client supplied extra_pnginfo.
        self.run_partial(PARTIAL_NAMES[0])
        nodes.PromptLibraryPick.execute("Morenada / Nude bowler hat", False, 0)

    def test_prompt_nodes_request_extra_pnginfo(self):
        for node in (nodes.PromptLibraryPick, nodes.PromptLibraryPartialPick):
            schema = node.define_schema()
            self.assertEqual([h.name for h in schema.hidden], ["extra_pnginfo"])


class PromptLibraryFilterTest(LibraryTestCase):
    def test_library_keys_hide_partials_by_default(self):
        self.assertEqual(nodes.library_keys(), PICK_KEYS)
        self.assertEqual(nodes.library_keys(include_partials=True), ALL_KEYS)

    def test_pick_schema_options_exclude_partials(self):
        schema = nodes.PromptLibraryPick.define_schema()
        combo = schema.inputs[0]
        self.assertEqual(combo.options, PICK_KEYS)
        self.assertEqual(combo.default, PICK_KEYS[0])

    def test_pick_execute_loads_normal_entries_and_rejects_partials(self):
        positive, negative = nodes.PromptLibraryPick.execute(
            "Morenada / Nude bowler hat", False, 0).args
        self.assertEqual(positive, "Subject: full prompt")
        self.assertEqual(negative, "dress")
        with self.assertRaisesRegex(RuntimeError, "not in the prompt library"):
            nodes.PromptLibraryPick.execute("PartialPrompt / Background", False, 0)

    def test_save_schema_still_lists_partials(self):
        options = nodes.PromptLibrarySave.define_schema().inputs[0].options
        self.assertEqual(options[0], "(new entry)")
        self.assertEqual(options[1:], ALL_KEYS)
        self.assertIn("PartialPrompt / Background", options)


if __name__ == "__main__":
    unittest.main(verbosity=2)
