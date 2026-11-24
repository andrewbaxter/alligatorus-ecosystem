"""coverage-<lib>.atz: a coverage app per generic llvm collection and memory library (apps.py `coverage_app`): the
library instantiated with a plain element type (`i32`) and with one that drops (an owned vec of `i32`), then
`llvm.dependencies_check(())`, so a dependency an instance makes whose body does not compile fails the build although
nothing calls it. `LIBS` maps each mode to its library's binding and file (none for vec_llvm.atz: the app has it) and
the instances' arguments: `vec`, `slice`, `option`, `idmap`, `box`, `shared` and `cell` over one element type, `map`
over a key and a value type (the value the one that drops), `set` over an `i32` key, `record` over a record of fields
(one of them the dropping type)."""

from ..llvm.app import coverage_app
from ..source_builder import entry


def _of(builder, *names):
    return [builder.use(name) for name in names]


LIBRARIES = {
    "vec": ("vec", None, lambda builder: _of(builder, "type_i32", "owned_vector_type")),
    "slice": ("slice", "slice_llvm.atz", lambda builder: _of(builder, "type_i32", "owned_vector_type")),
    "option": ("option", "option_llvm.atz", lambda builder: _of(builder, "type_i32", "owned_vector_type")),
    "idmap": ("idmap", "idmap_llvm.atz", lambda builder: _of(builder, "type_i32", "owned_vector_type")),
    "map": (
        "map",
        "map_llvm.atz",
        lambda builder: [
            builder.tuple(builder.use("type_i32"), builder.use("type_i32")),
            builder.tuple(builder.use("type_i32"), builder.use("owned_vector_type")),
        ],
    ),
    "set": ("set", "set_llvm.atz", lambda builder: _of(builder, "type_i32")),
    "record": (
        "record",
        "record_llvm.atz",
        lambda builder: [
            builder.record(entry("fields", builder.record(entry("number", builder.use("type_i32"))))),
            builder.record(
                entry(
                    "fields",
                    builder.record(
                        entry("owned", builder.use("owned_vector_type")), entry("number", builder.use("type_i32"))
                    ),
                )
            ),
        ],
    ),
    "box": ("box", "box_llvm.atz", lambda builder: _of(builder, "type_i32", "owned_vector_type")),
    "shared": ("shared", "shared_llvm.atz", lambda builder: _of(builder, "type_i32", "owned_vector_type")),
    "cell": ("cell", "cell_llvm.atz", lambda builder: _of(builder, "type_i32", "owned_vector_type")),
}


def module(builder, library):
    name, file, arguments = LIBRARIES[library]
    return coverage_app(
        builder,
        [] if file is None else [(name, file)],
        [
            ("instance_" + str(i), builder.call(builder.field(builder.use(name), "type"), argument))
            for i, argument in enumerate(arguments(builder))
        ],
    )
