"""Resolution selection plus the shifted sigma schedule the turbo models need.

The distilled Qwen-Image schedules are defined by raw sigma nodes that get
shifted by the resolution: the shift depends on the token count of the image,
so a schedule that is right for 1024x1024 is wrong for 1024x1536. ComfyUI's
ViggleTurboSigmas node does that shift at runtime; sd.cpp takes the schedule
as plain numbers, so it has to be computed before the request goes out.

This node inherits the core Resolution Selector (same aspect ratios, same
megapixel target, same rounding) and adds the shifted schedule for whatever
resolution it calculates.
"""

import math

from comfy_api.latest import io
from comfy_extras.nodes_resolution import AspectRatio, ResolutionSelector

DEFAULT_BASE_SIGMAS = "1.0, 0.9375, 0.875, 0.75, 0.5, 0.25, 0.0"


def shift_sigmas(base_sigmas, width, height):
    """Shift the raw sigma nodes for a resolution.

    mu = 0.5 + 0.4 * (tokens - 256) / (8192 - 256), tokens = (W/16) * (H/16)
    sigma = exp(mu) / (exp(mu) + (1/t - 1)) for every node t. A zero node is
    the end of the schedule and stays zero.
    """
    tokens = (width / 16.0) * (height / 16.0)
    mu = 0.5 + 0.4 * (tokens - 256.0) / (8192.0 - 256.0)
    exp_mu = math.exp(mu)
    values = []
    for part in base_sigmas.split(","):
        part = part.strip()
        if not part:
            continue
        node = float(part)
        if node <= 0.0:
            values.append(0.0)
            continue
        values.append(exp_mu / (exp_mu + (1.0 / node - 1.0)))
    return ",".join(f"{value:.6f}" for value in values)


class TurboSigmasResolution(ResolutionSelector):
    """Resolution Selector plus the shifted sigma schedule for that size."""

    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="TurboSigmasResolution",
            display_name="Turbo Sigmas (Resolution Selector)",
            category="prompt_library",
            description="Calculates width and height like the Resolution Selector and adds the "
                        "shifted sigma schedule the turbo models need for that resolution.",
            inputs=[
                io.Combo.Input(
                    "aspect_ratio",
                    options=AspectRatio,
                    default=AspectRatio.SQUARE,
                    tooltip="The aspect ratio for the output dimensions.",
                ),
                io.Float.Input(
                    "megapixels",
                    default=1.0,
                    min=0.1,
                    max=16.0,
                    step=0.01,
                    tooltip="Target total megapixels. 1.0 MP = 1024x1024 for square.",
                ),
                io.ResolutionPreview.Input(
                    "preview",
                    tooltip="Live preview of the calculated output resolution.",
                ),
                io.Int.Input(
                    id="multiple",
                    default=8,
                    min=8,
                    max=128,
                    step=4,
                    tooltip="Nearest multiple of the result to set the selected resolution to.",
                    advanced=True,
                ),
                io.String.Input(
                    "base_sigmas",
                    default=DEFAULT_BASE_SIGMAS,
                    multiline=False,
                    tooltip="Raw (unshifted) sigma nodes. They are shifted for the calculated resolution, "
                            "so the same list works at any size.",
                ),
            ],
            outputs=[
                io.Int.Output(
                    "width", tooltip="Calculated width in pixels multiplied by the selected multiple."
                ),
                io.Int.Output(
                    "height", tooltip="Calculated height in pixels multiplied by the selected multiple."
                ),
                io.String.Output(
                    "sigmas", tooltip="Shifted sigma schedule, comma separated, ready for the sampler."
                ),
            ],
        )

    @classmethod
    def execute(cls, aspect_ratio, megapixels, multiple, preview=None,
                base_sigmas=DEFAULT_BASE_SIGMAS):
        result = ResolutionSelector.execute(aspect_ratio, megapixels, multiple, preview)
        width, height = result[0], result[1]
        return io.NodeOutput(width, height, shift_sigmas(base_sigmas, width, height))
