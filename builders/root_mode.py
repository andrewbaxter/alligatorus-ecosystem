"""How an llvm app module ends: build an executable (APP) or log the rendered IR (IR)."""

APP = "app"
IR = "ir"


def root_mode_finish(mode, e, llvm, ll):
    from . import target_mb as tm  # the registry imports the kits: target_mb (through eco_mb) imports the registry

    if mode == APP:
        return e.ret(e.call(e.fld(llvm, "build"), tm.module_must(e, e.call_m0(ll, "render"))))
    if mode == IR:
        return e.call(e.mb.log(), e.fld(tm.module_must(e, e.call_m0(ll, "render")), "ir"))
    raise AssertionError(mode)
