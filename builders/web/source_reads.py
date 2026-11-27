"""File reads as const functions: a source spec takes constant arguments, so a module reading many files of one source
calls a const function per file (`read(path)`) whose body, at the caller's compile, stages the read of that one file
with its path lowered in as a constant; the read itself runs where the call is, as the expression written there would.
"""

from .. import target_builder
from ..source_builder import _z_base_32, entry

READS = "source_reads"


def _read_function(builder, out, name, argument_spec, handle, bytes_type):
    """The const function `<READS>.<name>` over a constant argument of `argument_spec`: the code of the bytes (as
    `bytes_type()`) of the file `handle(argument)` opens (`argument`, the argument lowered into the staged read)."""
    target_builder.const_function(
        builder,
        out,
        name + "_definition",
        READS + "." + name,
        target_builder.body(
            builder,
            *target_builder.const_argument(
                builder, READS + "." + name, target_builder.argument(builder, "argument"), argument_spec, "__read"
            ),
            builder.return_(
                target_builder.const_eval_in(
                    builder,
                    target_builder.xx(builder),
                    target_builder.loc(builder),
                    builder.stage(
                        builder.module_builder.as_(
                            builder.file_bytes(handle(builder.lower(builder.use("__read")))), bytes_type()
                        )
                    ),
                ),
            ),
        ),
    )


def git(builder, url, commit, bytes_type):
    """A reader of the git repository `url` at `commit` (`block`): called with a file's path (a/b/c)."""

    def handle(path):
        module_builder = builder.module_builder
        spec = module_builder.source_git(module_builder.string(url), module_builder.string(commit))
        return module_builder.open_(module_builder.source_entry(spec, path))

    return lambda out, name: _read_function(builder, out, name, "string", handle, bytes_type)


def http(builder, bytes_type):
    """A reader of remote files (`block`): called with `http_argument`'s record of a file's url and SHA-256 digest."""

    def handle(argument):
        module_builder = builder.module_builder
        hash_ = module_builder.call(
            module_builder.builtin("source", "sha256"),
            module_builder.call(module_builder.builtin("zbase32", "decode"), builder.field(argument, "digest")),
        )
        return module_builder.open_(
            module_builder.call(
                module_builder.builtin("source", "remote", "http"),
                module_builder.tuple([builder.field(argument, "url"), hash_]),
            )
        )

    return lambda out, name: _read_function(
        builder, out, name, ("record", [("url", "string"), ("digest", "string")]), handle, bytes_type
    )


def http_argument(builder, url, sha256):
    """The argument of an `http` reader: the remote file at `url` whose SHA-256 digest is `sha256` (hex)."""
    return builder.record(
        entry("url", builder.string(url)), entry("digest", builder.string(_z_base_32(bytes.fromhex(sha256))))
    )


def block(builder, out, readers):
    """Binds `<READS>` in `out`: the record of the const functions `readers` ((name, `git`/`http` reader) pairs) define,
    made one stage below (a const function is called at the level above the one defining it)."""
    statements = [builder.let("definer", builder.define())]
    for name, reader in readers:
        reader(statements, name)
    statements.append(builder.finish(builder.use("definer")))
    functions = [entry(name, builder.field(builder.use(name + "_definition"), "func")) for name, _ in readers]
    out.append(
        builder.let(READS, builder.lower(builder.sequence(*statements, builder.return_(builder.record(*functions)))))
    )


def read(builder, name, argument):
    """The bytes the reader `name` reads for `argument`."""
    return builder.call(builder.field(builder.use(READS), name), argument)
