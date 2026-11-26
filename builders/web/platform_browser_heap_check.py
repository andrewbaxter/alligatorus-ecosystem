"""platform_browser_heap_check.atz: the test platform layer of a browser app (registry.py `PLATFORMS_TEST`, the
platform of every wasm32-unknown-unknown app but the production ones): platform_browser.atz's layer
(platform_browser.layer) linking crt_browser_heap_check.atz, which counts the app's live heap blocks and exports
`heap_live()` to the host, the app's IR compiled through `opt` (platform/heap_check.py `OPTIMIZER_ARGUMENTS`: the heap
functions unknown to the optimizer, as platform_linux_heap_check.atz has it: knowing them, it deletes an allocation
nothing reads, and the leak with it; so every allocation the code makes is a call the count sees) and `llc` under the
module's ABI. A test reads `heap_live()` at an end point of its own (the app back at rest with nothing left to own:
zero).

What it does not check: the host holds the instance, so the count is read only where a test reads it; an app that
never reaches a point of rest (an animation running for ever) has no end point."""

from ..platform import heap_check
from . import crt_browser_heap_check, platform_browser

# The app's IR compiled by `opt` and `llc` (platform_browser.LINK's `{app}`).
APP_HEAPCHECK = (
    "opt " + " ".join(heap_check.OPTIMIZER_ARGUMENTS) + " app.ll -o app.bc\n"
    f"llc -O2 -filetype=obj -target-abi={platform_browser.MULTIVALUE_ABI} app.bc -o app.o"
)


def module(builder, triple):
    return platform_browser.layer(builder, triple, crt_browser_heap_check.FILE, APP_HEAPCHECK)
