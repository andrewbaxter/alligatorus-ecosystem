"""<app>-wasm32.atz: an llvm test app of another project compiled for the wasm32 configuration (a WASI command run
by wasmtime, linked against wasi-libc): the app's own module, its first statement the configuration's selection
(`llvm_config.config_select`), so the target and every library it imports compile for wasm32."""

from ..collections import (
    closure_test,
    hashmap_test,
    idmap_test,
    iface_tagged_test,
    orec_test,
    owned_test,
    record_test,
    union_test,
    vec_test,
)
from ..json import json_echo, json_two
from ..llvm.llvm_config import config_select
from ..memory import borrow_ref_test, box_test, leveled_test, loans_test
from ..root_mode import APP
from ..wasm import float_test_llvm, math_test_llvm, random_test, text_test_llvm

# app name -> (builder module, builder arguments)
PORTS = {
    "box-test": (box_test, ()),
    "box-trap-rw": (box_test, ("rw",)),
    "box-trap-wr": (box_test, ("wr",)),
    "box-trap-ww": (box_test, ("ww",)),
    "borrow-ref-test": (borrow_ref_test, ()),
    "loans-test": (loans_test, ()),
    "vec-test": (vec_test, (APP,)),
    "closure-test": (closure_test, ()),
    "hashmap-test": (hashmap_test, ()),
    "iface-tagged-test": (iface_tagged_test, ()),
    "orec-test": (orec_test, ()),
    "owned-test": (owned_test, ()),
    "record-test": (record_test, ()),
    "union-test": (union_test, ()),
    "text-test": (text_test_llvm, ()),
    "float-test": (float_test_llvm, ()),
    "math-test": (math_test_llvm, ()),
    "random-test": (random_test, ()),
    "json-echo": (json_echo, ()),
    "json-two": (json_two, ()),
    "idmap-test": (idmap_test, ()),
    "leveled-test": (leveled_test, (APP,)),
}


def module(e, app):
    builder, args = PORTS[app]
    return [config_select(e, "wasm32"), *builder.module(e, *args)]
