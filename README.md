# ComfyUI Prompt Library

A small prompt repository with four nodes under **prompt_library**:

- **Prompt Library** (`PromptLibraryPick`) — pick one entry from a dropdown
  (`category / name`) and connect its two outputs anywhere a prompt goes:
  the SD.cpp sampler's `prompt`/`negative_prompt`, CLIP Text Encode, or any
  other node with string inputs. `PartialPrompt` entries are excluded; use
  **Prompt Library Partials** for those.
- **Prompt Library Partials** (`PromptLibraryPartialPick`) — eight dropdowns
  (`partial_1` … `partial_8`) that load only entries with
  `"category": "PartialPrompt"`. Each dropdown shows the entry `name` alone
  (no `PartialPrompt /` prefix) plus `(none)` to skip a slot. Selected
  positives are joined in slot order
  with a blank line between them; negatives are merged into one
  comma-separated list with case-insensitive duplicates removed. It has the
  same `expand_random` and `seed` widgets as the pick node.
- **Save to Prompt Library** (`PromptLibrarySave`) — an output node that
  writes an entry from `category`, `name`, `positive`, `negative`. Pick a
  saved entry in its `entry` dropdown first: its saved text fills the
  fields, so an edit starts from the old text instead of losing it.
  `(new entry)` leaves the fields as they are. Queue it alone (blank
  workflow, or bypass SaveImage) to save without rendering.
- **Turbo Sigmas (Resolution Selector)** (`TurboSigmasResolution`) — the
  core Resolution Selector (aspect ratio, megapixel target, rounding) plus
  the sigma schedule the distilled turbo models need: the raw nodes from
  `base_sigmas` are shifted for the calculated resolution
  (`mu = 0.5 + 0.4·(tokens−256)/(8192−256)`, `tokens = (W/16)·(H/16)`) and
  leave as a comma-separated list for a sampler's `sigmas` input. The
  schedule follows the resolution instead of being frozen at one size.

Storage is one human-editable file:
`user/default/prompts/library.json` (`{"entries": [{category, name,
positive, negative}]}`). Delete or edit entries by editing it.

## Order

The entries are grouped by `category` and then by `name`, both sorted
case-insensitively. The order comes from the entries themselves, so adding,
renaming or deleting one needs no other edit. The pick node's dropdown and
the save node's dropdown both follow it, so a changed library shows up in
both without an R reload.

## Partial prompts

Split a prompt into reusable pieces and store each piece as its own
`PartialPrompt` entry (the Save node accepts `PartialPrompt` as the
category; the category name is exact). For example, save entries with these
names under `PartialPrompt`:

```
Subject - portrait
Face - warm smile
Background - smoke studio
Face and body identity
```

Then pick them in the eight slots of **Prompt Library Partials**; the
dropdowns list only those names, without a `PartialPrompt /` prefix. Slots
are concatenated in slot order, so put Subject first, then Face, Background
and the identity block. The node does not reorder sections and does not strip
section labels; keep the `Subject:`, `Face:`, `Background:` and
`Face and body identity:` prefixes in each partial's `positive`. The main
**Prompt Library** dropdown is filtered to non-`PartialPrompt` entries; the
Save node's `entry` dropdown still lists every entry, partials included.

## Prompt sections

Each entry's `positive` is written in labelled sections, one per paragraph:

```
Subject: framing, pose, costume, hair, body
Face: makeup, eyes, jewellery, skin
Background: the scene, the light, the photography
Face identity: the reference-image instruction (only where there is one)
```

The labels are plain text in the prompt, so they read as one flowing
description to the sampler. Keep the section order; the pick node passes
the text through as it is.

## The file may be a symlink

`library.json` can be a symlink into a repo that versions it. The save node
writes through the link to its target, so the link survives; the target gets
the new content.

## Randomization and weights

- `{a|b|c}` groups: with `expand_random` on (default) the node resolves
  them itself using the same engine as the SD.cpp sampler — Impact Pack's
  wildcard processor when installed (nested groups, `{5::red|1::blue}`
  weights, `__wildcard__` files), otherwise a local seeded expander. The
  `seed` widget's *control_after_generate* set to `randomize` gives a new
  pick every run. With `expand_random` off the braces pass through
  untouched and the SD.cpp sampler draws them with its own seed.
- ComfyUI weight syntax (`(word:1.5)`, `word:1.5`) always passes through
  untouched.

## Notes

- The save node refreshes its own `entry` dropdown after saving. The pick
  node's dropdown needs a node-definitions reload (**R**) to see new entries.
- Categories are free text; only rule: no `/` (it would blur the
  `category / name` display key).
