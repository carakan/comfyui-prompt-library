from .nodes import PromptLibraryPick, PromptLibrarySave
from .resolution import TurboSigmasResolution

NODE_CLASS_MAPPINGS = {
    "PromptLibraryPick": PromptLibraryPick,
    "PromptLibrarySave": PromptLibrarySave,
    "TurboSigmasResolution": TurboSigmasResolution,
}

WEB_DIRECTORY = "./web"
