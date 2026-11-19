"""platform-browser-heapcheck.atz: the test platform layer of a browser app (registry.py `PLATFORMS_TEST`, the
platform of every wasm32-unknown-unknown app but the production ones): platform-browser.atz with a heap balance
check (its `heapcheck` variant). The app's module links crt-browser-heapcheck.atz, which counts the app's live heap
blocks and exports `heap_live()` to the host, and its IR is optimized with the heap functions unknown to the
optimizer, so every allocation the code makes is a call the count sees. A test reads `heap_live()` at an end point of
its own (the app back at rest with nothing left to own: zero).

What it does not check: the host holds the instance, so the count is read only where a test reads it; an app that
never reaches a point of rest (an animation running for ever) has no end point."""

from . import platform_browser


def module(e, triple):
    return platform_browser.module(e, triple, True)
