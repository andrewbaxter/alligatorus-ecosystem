"""How an llvm app module ends: build an app (APP) or log the rendered IR (IR). An app binds its platform's layer
(`platform_let`): the layer defines the app's C entry point (`main_fn`) and builds the rendered module (`build`)."""

APP = "app"
IR = "ir"


def platform_let(e):
    """Binds `platform`: the platform layer of the app being built (registry.py `platform_of`: its triple's
    `PLATFORMS` layer, or its `PLATFORMS_TEST` layer)."""
    return e.let("platform", e.import_platform("platform"))


def root_mode_finish(mode, e, platform, ll):
    from . import target_mb as tm  # the registry imports the kits: target_mb (through eco_mb) imports the registry

    if mode == APP:
        return e.ret(e.call(e.fld(platform, "build"), tm.module_must(e, e.call_m0(ll, "render"))))
    if mode == IR:
        return e.call(e.mb.log(), e.fld(tm.module_must(e, e.call_m0(ll, "render")), "ir"))
    raise AssertionError(mode)
