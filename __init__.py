from .nodes import PromptLibraryPartialPick, PromptLibraryPick, PromptLibrarySave
from .resolution import TurboSigmasResolution

NODE_CLASS_MAPPINGS = {
    "PromptLibraryPick": PromptLibraryPick,
    "PromptLibraryPartialPick": PromptLibraryPartialPick,
    "PromptLibrarySave": PromptLibrarySave,
    "TurboSigmasResolution": TurboSigmasResolution,
}

WEB_DIRECTORY = "./web"
