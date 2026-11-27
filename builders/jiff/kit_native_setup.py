"""jiff_llvm_setup_<n>.atz (kit_native.SETUP_FILES): a part of jiff_llvm.atz's setup block, the types
(kit_native.setup_part), a file per architecture like jiff_llvm.atz."""

from . import kit_native


def module(builder, part):
    return kit_native.setup_part(builder, part)
