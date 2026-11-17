"""<app>-wasm32.atz: an llvm test app of another project compiled for the wasm32 configuration (a WASI command run
by wasmtime, linked against wasi-libc): the app's own module, its first statement the configuration's selection
(`llvm_config.config_select`), so the target and every library it imports compile for wasm32."""

from ..collections import idmap_test, vec_test
from ..llvm.llvm_config import config_select
from ..memory import box_test
from ..root_mode import APP
from ..wasm import float_test_llvm, math_test_llvm, random_test_wasm, text_test_llvm

# app name -> (builder module, builder arguments)
PORTS = {
    "box-test": (box_test, ("llvm",)),
    "vec-test": (vec_test, (APP,)),
    "text-test": (text_test_llvm, ()),
    "float-test": (float_test_llvm, ()),
    "math-test": (math_test_llvm, ()),
    "random-test": (random_test_wasm, ("llvm",)),
    "idmap-test": (idmap_test, ("llvm",)),
}


def module(e, app):
    builder, args = PORTS[app]
    return [config_select(e, "wasm32"), *builder.module(e, *args)]
