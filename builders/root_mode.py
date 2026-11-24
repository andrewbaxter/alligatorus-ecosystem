"""How an llvm app module ends (registry.py `APP`, `IR`: the mode argument of the builders taking one): build an app
(APP) or log the rendered IR (IR). An app binds its platform's layer (`platform_let`): the layer defines the app's C
entry point (`main_function`) and builds the rendered module (`build`)."""

from . import target_builder
from .registry import APP, IR


def platform_let(builder):
    """Binds `platform`: the platform layer of the app being built (registry.py `platform_of`: its triple's
    `PLATFORMS` layer, or its `PLATFORMS_TEST` layer)."""
    return builder.let("platform", builder.import_platform("platform"))


def root_mode_finish(mode, builder, platform, llvm_module):
    if mode == APP:
        return builder.return_(
            builder.call(
                builder.field(platform, "build"),
                target_builder.module_must(builder, builder.call_method_no_argument(llvm_module, "render")),
            )
        )
    if mode == IR:
        return builder.call(
            builder.module_builder.log(),
            builder.field(
                target_builder.module_must(builder, builder.call_method_no_argument(llvm_module, "render")), "ir"
            ),
        )
    raise AssertionError(mode)
