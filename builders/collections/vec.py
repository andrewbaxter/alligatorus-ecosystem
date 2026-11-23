"""vec-llvm.atz: growable arrays on a heap.

`vec.type(elem)` yields `{type, ref, mut, new}` for a constant element type `elem` (which must have values.atz's
`size` aspect):
- a vec is a pointer to a header of three pointer-sized cells: the data pointer, the length and the capacity (both
  `usize`, the triple's: llvm-arch.atz);
- `new()` yields an empty owned vec (destructor.atz) whose drop frees the data and the header: the only way a vec
  is made (the adopting type and the unowned handle type are not exported, so no pointer becomes a vec);
- on a vec value: `len`, `cap` are read-only places (readonly.atz: assigning one is a compile error, so the header
  cannot be desynchronized from the heap), and so is the raw storage (ptr(elem), whose places are plain places of
  the element type), reached by the sys-only key `data_key` the implementation module vec-llvm-sys.atz exports
  (`v.[data_key]`: the sys layers alone, registry.py `SYS_IMPORTERS`; a plain `.data` is no field); `at(i)` is the
  element's in-place use (bounds-checked through slice.atz's `slice_idx`: an index out of range traps); `push(x)`,
  `clear()` are methods; `pop()` is `some` of the last element taken off the vec, or `none` when the vec is empty
  (option.atz); `slice()` is the slice (slice.atz) of the current elements; `insert(i, x)` puts `x` at `i` (0 to the
  length; the elements from `i` shift up) and `remove(i)` takes element `i` out (the elements after it shift down) and
  yields it; `extend(s)` pushes the elements of the slice `s` in order (elements without a destructor only: a slice's
  elements are not taken).
- the elements are stored as themselves and handled through their type's element aspect (values.atz's
  `elem_i`: a type without it is a plain place): `at(i)` and the slice's elements are the element's in-place use (an
  owned type's is a mutable borrow: usable as the under type, assignable with an owned value, which destroys the old
  one, never bindable), `push`/`insert` put the value (moving it: an owned temporary or binding), `pop`/`remove` take
  the element out (`pop` as an option owning it), shifting moves elements by take and put, and `clear()` and the
  owned vec's drop drop every element that drops (each taken out, then dropped).
`zeroed(n)` grows the vec to `n` elements, the new ones all bits zero (elements without a destructor).
`copy_within((dst, src, n))` copies the `n` elements from `src` over those from `dst` (the ranges may overlap) and
`copy_from((at, s))` the slice `s`'s elements over those from `at`: both length-checked (a range past the length
traps, as `at` does) and for elements without a destructor only (they duplicate elements).
The methods and the helpers (`vec_<elem>_at`, `_push`, `_pop`, `_clear`, `_slice`, `_grow`, `_free`, `_new`) are
dependencies (`func_dep`): a module gets each when its code first uses it, once. A method call is a call of its
dependency. Memory comes from libc; an allocation that fails traps, as does growing
past the capacity whose byte size fits `usize`. A byte vec plus the target's string conversion
stands in for a growable string.
"""

from .. import target_mb as tm

from ..memory import destructor, readonly
from ..core import errs, values
from ..eco_mb import entry
from ..memory.destructor import (
    refuse_borrow_part,
    floor_none,
    floor_join,
    levels_dispatch,
    levels_impl,
)
from ..target_mb import (
    bind_value_aspects,
    fresh_unique,
    drop_aspect,
    TargetLlvm,
    layout_of,
    owner_result,
    argument,
    body,
    bool_type,
    const_function,
    const_type_argument,
    convert,
    code_value_has_value,
    code_value_type,
    error_code_value,
    fail_return,
    function_type_of,
    function_dependency,
    header_cell,
    graft,
    handle_methods,
    handle_type,
    has_aspect_type,
    identifier_of,
    inner_field,
    loc,
    return_method,
    self_value,
    tuple_elements,
    eval_type,
    type_description,
    staged_in,
    unwrap_code_value_method,
    lower_times,
    xx,
)

FILE = "vec-llvm.atz"
# The implementation, whose record adds the sys-only `data_key` to the public one (`type` alone): imported only by the
# sys layers (registry.py `SYS_IMPORTERS`).
FILE_SYS = "vec-llvm-sys.atz"

# The header's cells (each as wide as a pointer: the data pointer, then `usize` cells).
HEADER_CELLS = 3
LENGTH_CELL = 1
CAPACITY_CELL = 2
MINIMUM_CAPACITY = 4

METHODS = [
    "at",
    "push",
    "pop",
    "clear",
    "slice",
    "insert",
    "remove",
    "extend",
    "zeroed",
    "copy_within",
    "copy_from",
]
# How each method borrows the vec (values.atz's `mkind_i`): accessors inherit the reference's kind and yield borrows.
KINDS = {
    "at": ("inherit", "borrow"),
    "push": ("mut", "value"),
    "pop": ("mut", "value"),
    "clear": ("mut", "value"),
    "slice": ("shared", "value"),
    "insert": ("mut", "value"),
    "remove": ("mut", "value"),
    "extend": ("mut", "value"),
    "zeroed": ("mut", "value"),
    "copy_within": ("mut", "value"),
    "copy_from": ("mut", "value"),
}
# the methods whose argument is a tuple: the host local its elements bind to, and their count
TUPLE_ARGUMENTS = {"insert": ("__ins", 2), "copy_within": ("__cw", 3), "copy_from": ("__cf", 2)}
# Stage depths. The dependencies are made in the const function's host body (so they are constants wherever they are
# lowered); their bodies are staged there, so a body sees the host locals one lower up and module-level values two
# up. The setup staged in the caller's context also sits one below the host body.
BODY_MODULE = 2
BODY_HOST = 1


def size_of(builder, label, type_expression, bind, fail=None):
    """Binds `bind` to the byte size of `type_expr` from values.atz's size aspect, else leaves by `fail(message)`
    (the error result by default)."""
    return layout_of(builder, label, type_expression, bind, "size_i", "size", "size", fail)


class _Target(TargetLlvm):
    """vec's target: the sibling libraries, the null reference as a host local, element addresses computed at a
    staging depth."""

    def imports(self, builder, out):
        super().imports(builder, out, heap=True, libs=("slice", "option"))

    def host_lets(self, builder, out):
        """In the const function's host body: the null pointer reference (its type must be a constant there)."""
        out.append(
            builder.let(
                "null_v",
                builder.call(
                    builder.lower(builder.field(builder.use("lib"), "ref_fn")),
                    builder.record(entry("ref", builder.string("null")), entry("ty", builder.lower(builder.use("pv")))),
                ),
            )
        )

    def null(self, builder, depth):
        """The null pointer (in target code): the reference is the host local, one up from a body."""
        return lower_times(builder, builder.use("null_v"), BODY_HOST)

    def element_pointer_at(self, builder, base, index):
        """The address of element `idx` of the array at `base` (a `ptr(elem)`): `idx` elements on."""
        return builder.module_builder.operator_add(base, index)


def _cell(builder, header, index, depth):
    """Header cell `index` (usize) of the vec whose header is `h`."""
    return header_cell(builder, header, index, "pusize", depth)


def _data_cell(builder, header, depth):
    return header_cell(builder, header, 0, "ppv", depth)


def _grow_body(builder, target):
    """grow(v, min_cap): reallocate the data to hold at least min_cap elements (doubling)."""
    module_depth = BODY_MODULE
    size = lower_times(builder, builder.use("elem_size"), BODY_HOST)
    return builder.sequence(
        builder.let("old_cap", _cell(builder, builder.use("v"), CAPACITY_CELL, module_depth)),
        builder.let("doubled", builder.module_builder.operator_mul(builder.use("old_cap"), builder.number(2))),
        builder.let(
            "cap1",
            builder.if_else(
                builder.module_builder.operator_gt(builder.use("doubled"), builder.use("min_cap")),
                builder.use("doubled"),
                builder.use("min_cap"),
            ),
        ),
        builder.let(
            "cap",
            builder.if_else(
                builder.module_builder.operator_gt(builder.use("cap1"), builder.number(MINIMUM_CAPACITY)),
                builder.use("cap1"),
                builder.number(MINIMUM_CAPACITY),
            ),
        ),
        # The byte size must fit `usize`: a capacity past the largest size over the element size traps.
        builder.if_only(
            builder.module_builder.operator_gt(
                builder.use("cap"),
                builder.module_builder.operator_div(
                    target.size_max(builder, module_depth), target.size(builder, size, module_depth)
                ),
            ),
            target.trap(builder, module_depth),
        ),
        builder.let(
            "fresh", target.malloc(builder, builder.module_builder.operator_mul(builder.use("cap"), size), module_depth)
        ),
        builder.let("old", _data_cell(builder, builder.use("v"), module_depth)),
        builder.if_only(
            builder.not_(builder.equal(builder.use("old"), target.null(builder, module_depth))),
            builder.sequence(
                target.mem_copy(
                    builder,
                    builder.use("fresh"),
                    builder.use("old"),
                    builder.module_builder.operator_mul(
                        _cell(builder, builder.use("v"), LENGTH_CELL, module_depth), size
                    ),
                    module_depth,
                ),
                target.free(builder, builder.use("old"), module_depth),
            ),
        ),
        builder.module_builder.set(_data_cell(builder, builder.use("v"), module_depth), builder.use("fresh")),
        builder.module_builder.set(_cell(builder, builder.use("v"), CAPACITY_CELL, module_depth), builder.use("cap")),
    )


def _zeroed_body(builder, target):
    """zeroed(v, n): the vec holds `n` elements, those past its length all bits zero (the element type's zero value,
    filled in one memory operation); `n` below the length traps (elements leave through `pop` and `clear`).
    """
    module_depth = BODY_MODULE
    host_depth = BODY_HOST
    size = lower_times(builder, builder.use("elem_size"), host_depth)
    length = _cell(builder, builder.use("v"), LENGTH_CELL, module_depth)
    return builder.sequence(
        builder.if_only(
            builder.module_builder.operator_lt(builder.use("n"), length), target.trap(builder, module_depth)
        ),
        builder.if_only(
            builder.module_builder.operator_gt(
                builder.use("n"), _cell(builder, builder.use("v"), CAPACITY_CELL, module_depth)
            ),
            _call_dependency(builder, "grow", builder.use("v"), builder.use("n")),
        ),
        target.mem_fill(
            builder,
            convert(
                builder,
                lower_times(builder, builder.use("ptr_cast"), host_depth),
                target.element_pointer_at(builder, _data(builder, builder.use("v")), length),
                lower_times(builder, builder.use("pv"), module_depth),
            ),
            builder.module_builder.operator_mul(builder.module_builder.operator_sub(builder.use("n"), length), size),
            module_depth,
        ),
        builder.module_builder.set(length, builder.use("n")),
    )


def _free_body(builder, target):
    """free(v): drops the elements (through `clear`), frees the data and the header."""
    module_depth = BODY_MODULE
    return builder.sequence(
        _call_dependency(builder, "m_clear", builder.use("v")),
        builder.let("old", _data_cell(builder, builder.use("v"), module_depth)),
        builder.if_only(
            builder.not_(builder.equal(builder.use("old"), target.null(builder, module_depth))),
            target.free(builder, builder.use("old"), module_depth),
        ),
        target.free(builder, builder.use("v"), module_depth),
    )


def _new_body(builder, target):
    module_depth = BODY_MODULE
    return builder.sequence(
        builder.let(
            "h", target.malloc(builder, lower_times(builder, builder.use("header_size"), module_depth), module_depth)
        ),
        builder.module_builder.set(
            _data_cell(builder, builder.use("h"), module_depth), target.null(builder, module_depth)
        ),
        builder.module_builder.set(_cell(builder, builder.use("h"), LENGTH_CELL, module_depth), builder.number(0)),
        builder.module_builder.set(_cell(builder, builder.use("h"), CAPACITY_CELL, module_depth), builder.number(0)),
        builder.return_(builder.use("h")),
    )


def _data(builder, vec, module_depth=BODY_MODULE, host_depth=BODY_HOST):
    """The data pointer of the vec `v`, as `ptr(elem)` (in a dependency body staged `dm` below the module and `dh`
    below its host locals)."""
    return convert(
        builder,
        lower_times(builder, builder.use("ptr_cast"), host_depth),
        _data_cell(builder, vec, module_depth),
        lower_times(builder, builder.use("pelem"), host_depth),
    )


def _call_dependency(builder, name, *arguments, host_depth=BODY_HOST):
    """A call of the dependency `name` (a host local, a callable type) in a dependency body."""
    return builder.call(
        lower_times(builder, builder.use(name), host_depth),
        arguments[0] if len(arguments) == 1 else builder.tuple(*arguments),
    )


def _at_body(builder, target, module_depth, host_depth):
    """at(v, i) -> ptr(elem): the address of element `i` (the `at` method uses its place through the element
    aspect); slice_idx traps when it is out of range."""
    return builder.sequence(
        builder.return_(
            convert(
                builder,
                lower_times(builder, builder.use("ptr_cast"), host_depth),
                target.element_pointer_at(
                    builder,
                    _data(builder, builder.use("v"), module_depth, host_depth),
                    _call_dependency(
                        builder,
                        "slice_idx",
                        builder.use("i"),
                        _cell(builder, builder.use("v"), LENGTH_CELL, module_depth),
                        host_depth=host_depth,
                    ),
                ),
                lower_times(builder, builder.use("pelem"), host_depth),
            )
        )
    )


def _element_operation(builder, operation, operand, module_depth):
    """In a dependency body staged `d` below the module: values.atz's element operation `op` (`elem_put`,
    `elem_take`) on `arg`."""
    return builder.call(lower_times(builder, builder.field(builder.use("values"), operation), module_depth), operand)


def _put(builder, place, value, module_depth=BODY_MODULE):
    return _element_operation(builder, "elem_put", builder.tuple(place, value), module_depth)


def _take(builder, place, module_depth=BODY_MODULE):
    return _element_operation(builder, "elem_take", place, module_depth)


def _push_body(builder, target):
    """push(v, x): grow when full, put `x` at the length (moving it into the vec), count it."""
    module_depth = BODY_MODULE
    return builder.sequence(
        builder.if_only(
            builder.equal(
                _cell(builder, builder.use("v"), LENGTH_CELL, module_depth),
                _cell(builder, builder.use("v"), CAPACITY_CELL, module_depth),
            ),
            _call_dependency(
                builder,
                "grow",
                builder.use("v"),
                builder.module_builder.operator_add(
                    _cell(builder, builder.use("v"), LENGTH_CELL, module_depth), builder.number(1)
                ),
            ),
        ),
        _put(
            builder,
            tm.pointer_at(
                builder, _data(builder, builder.use("v")), _cell(builder, builder.use("v"), LENGTH_CELL, module_depth)
            ),
            builder.use("x"),
        ),
        builder.module_builder.set(
            _cell(builder, builder.use("v"), LENGTH_CELL, module_depth),
            builder.module_builder.operator_add(
                _cell(builder, builder.use("v"), LENGTH_CELL, module_depth), builder.number(1)
            ),
        ),
    )


def _pop_body(builder, target, module_depth, host_depth):
    """pop(v) -> option: `some` of the last element (taken off the vec: the option owns it), or `none` of an empty
    vec. A block yields a value only through a return."""
    last = builder.module_builder.labeled(
        "pop",
        builder.sequence(
            builder.module_builder.set(
                _cell(builder, builder.use("v"), LENGTH_CELL, module_depth),
                builder.module_builder.operator_sub(
                    _cell(builder, builder.use("v"), LENGTH_CELL, module_depth), builder.number(1)
                ),
            ),
            builder.module_builder.return_to(
                "pop",
                tm.pointer_at(
                    builder,
                    _data(builder, builder.use("v"), module_depth, host_depth),
                    _cell(builder, builder.use("v"), LENGTH_CELL, module_depth),
                ),
            ),
        ),
    )
    return builder.sequence(
        builder.return_(
            builder.if_else(
                builder.equal(_cell(builder, builder.use("v"), LENGTH_CELL, module_depth), builder.number(0)),
                _call_dependency(builder, "opt_none", builder.tuple(), host_depth=host_depth),
                _call_dependency(builder, "opt_some", _take(builder, last, module_depth), host_depth=host_depth),
            )
        )
    )


def _shift(builder, target, module_depth, label, start, stop, step):
    """A loop over `__j` from `start` while `stop(__j)` is false, running `step(__j)`."""
    return builder.sequence(
        builder.let("__j", start),
        builder.module_builder.labeled(
            label,
            builder.foreach(
                target.loop(builder, module_depth),
                "_",
                builder.sequence(
                    builder.if_only(stop(builder.use("__j")), builder.module_builder.return_label(label)),
                    step(builder.use("__j")),
                ),
            ),
        ),
    )


def _insert_body(builder, target):
    """insert(v, i, x): `i` past the length traps; grow when full, move the elements from `i` up, put `x` at `i`."""
    module_depth = BODY_MODULE
    length = _cell(builder, builder.use("v"), LENGTH_CELL, module_depth)

    def at(index):
        return tm.pointer_at(builder, _data(builder, builder.use("v")), index)

    return builder.sequence(
        builder.if_only(
            builder.module_builder.operator_gt(builder.use("i"), length), target.trap(builder, module_depth)
        ),
        builder.if_only(
            builder.equal(length, _cell(builder, builder.use("v"), CAPACITY_CELL, module_depth)),
            _call_dependency(
                builder, "grow", builder.use("v"), builder.module_builder.operator_add(length, builder.number(1))
            ),
        ),
        _shift(
            builder,
            target,
            module_depth,
            "up",
            length,
            lambda index: builder.not_(builder.module_builder.operator_gt(index, builder.use("i"))),
            lambda index: builder.sequence(
                _put(
                    builder,
                    at(index),
                    _take(builder, at(builder.module_builder.operator_sub(index, builder.number(1)))),
                ),
                builder.module_builder.set(index, builder.module_builder.operator_sub(index, builder.number(1))),
            ),
        ),
        _put(builder, at(builder.use("i")), builder.use("x")),
        builder.module_builder.set(length, builder.module_builder.operator_add(length, builder.number(1))),
    )


def _remove_body(builder, target):
    """remove(v, i) -> elem: `i` out of range traps; the element taken out, the elements after it moved down. The
    taken element is put back into the last slot (the one the move down vacated) and returned taken from there: a
    taken value, not a binding of one (a function returns an owned binding only through `move()`)."""
    module_depth = BODY_MODULE
    length = _cell(builder, builder.use("v"), LENGTH_CELL, module_depth)

    def at(index):
        return tm.pointer_at(builder, _data(builder, builder.use("v")), index)

    return builder.sequence(
        builder.if_only(
            builder.not_(builder.module_builder.operator_lt(builder.use("i"), length)),
            target.trap(builder, module_depth),
        ),
        builder.let("__t", _take(builder, at(builder.use("i")))),
        _shift(
            builder,
            target,
            module_depth,
            "down",
            builder.use("i"),
            lambda index: builder.not_(
                builder.module_builder.operator_lt(
                    index, builder.module_builder.operator_sub(length, builder.number(1))
                )
            ),
            lambda index: builder.sequence(
                _put(
                    builder,
                    at(index),
                    _take(builder, at(builder.module_builder.operator_add(index, builder.number(1)))),
                ),
                builder.module_builder.set(index, builder.module_builder.operator_add(index, builder.number(1))),
            ),
        ),
        builder.module_builder.set(length, builder.module_builder.operator_sub(length, builder.number(1))),
        _put(builder, at(length), builder.use("__t")),
        builder.return_(_take(builder, at(length))),
    )


def _extend_body(builder, target, module_depth, host_depth):
    """extend(v, s): pushes the slice's elements in order."""
    return _shift(
        builder,
        target,
        module_depth,
        "ext",
        builder.module_builder.as_(builder.number(0), lower_times(builder, builder.use("usize"), host_depth)),
        lambda index: builder.not_(builder.module_builder.operator_lt(index, builder.field(builder.use("s"), "len"))),
        lambda index: builder.sequence(
            _call_dependency(
                builder,
                "m_push",
                builder.use("v"),
                builder.call(builder.field(builder.use("s"), "at"), index),
                host_depth=host_depth,
            ),
            builder.module_builder.set(index, builder.module_builder.operator_add(index, builder.number(1))),
        ),
    )


def _range_checked(builder, target, module_depth, at, count):
    """Statement: the range of `n` elements from `at` lies within the vec `v`'s length, else a trap (as `at` and a
    slice's `sub` do)."""
    length = _cell(builder, builder.use("v"), LENGTH_CELL, module_depth)
    return builder.sequence(
        builder.if_only(builder.module_builder.operator_gt(at, length), target.trap(builder, module_depth)),
        builder.if_only(
            builder.module_builder.operator_gt(count, builder.module_builder.operator_sub(length, at)),
            target.trap(builder, module_depth),
        ),
    )


def _element_plain_pointer(builder, target, base, index, module_depth, host_depth):
    """The address of element `idx` after `base` (a ptr(elem)) as the plain pointer."""
    return convert(
        builder,
        lower_times(builder, builder.use("ptr_cast"), host_depth),
        target.element_pointer_at(builder, base, index),
        lower_times(builder, builder.use("pv"), module_depth),
    )


def _copy_within_body(builder, target, module_depth, host_depth):
    """copy_within(v, dst, src, n): the `n` elements from `src` copied over the `n` from `dst` (the ranges may
    overlap: one memory move), both within the length, else a trap."""
    size = lower_times(builder, builder.use("elem_size"), host_depth)
    data = _data(builder, builder.use("v"), module_depth, host_depth)
    return builder.sequence(
        _range_checked(builder, target, module_depth, builder.use("dst"), builder.use("n")),
        _range_checked(builder, target, module_depth, builder.use("src"), builder.use("n")),
        target.mem_move(
            builder,
            _element_plain_pointer(builder, target, data, builder.use("dst"), module_depth, host_depth),
            _element_plain_pointer(builder, target, data, builder.use("src"), module_depth, host_depth),
            builder.module_builder.operator_mul(builder.use("n"), size),
            module_depth,
        ),
    )


def _copy_from_body(builder, target, module_depth, host_depth):
    """copy_from(v, at, s): the slice `s`'s elements copied over the elements from `at` (within the length, else a
    trap); the slice views other memory (one of this vec's own ranges would be `copy_within`)."""
    size = lower_times(builder, builder.use("elem_size"), host_depth)
    return builder.sequence(
        builder.let("n", builder.field(builder.use("s"), "len")),
        _range_checked(builder, target, module_depth, builder.use("at"), builder.use("n")),
        target.mem_copy(
            builder,
            _element_plain_pointer(
                builder,
                target,
                _data(builder, builder.use("v"), module_depth, host_depth),
                builder.use("at"),
                module_depth,
                host_depth,
            ),
            convert(
                builder,
                lower_times(builder, builder.use("ptr_cast"), host_depth),
                builder.field(builder.use("s"), "data"),
                lower_times(builder, builder.use("pv"), module_depth),
            ),
            builder.module_builder.operator_mul(builder.use("n"), size),
            module_depth,
        ),
    )


def _drop_elements(builder, target, module_depth, host_depth):
    """A statement dropping every element (elements that drop): each is taken out into a binding whose drop drops
    it."""
    return builder.sequence(
        builder.let(
            "__i", builder.module_builder.as_(builder.number(0), lower_times(builder, builder.use("usize"), host_depth))
        ),
        builder.module_builder.labeled(
            "dr",
            builder.foreach(
                target.loop(builder, module_depth),
                "_",
                builder.sequence(
                    builder.if_only(
                        builder.not_(
                            builder.module_builder.operator_lt(
                                builder.use("__i"), _cell(builder, builder.use("v"), LENGTH_CELL, module_depth)
                            )
                        ),
                        builder.module_builder.return_label("dr"),
                    ),
                    builder.sequence(
                        builder.let(
                            "__o",
                            _take(
                                builder,
                                tm.pointer_at(
                                    builder,
                                    _data(builder, builder.use("v"), module_depth, host_depth),
                                    builder.use("__i"),
                                ),
                                module_depth,
                            ),
                        )
                    ),
                    builder.module_builder.set(
                        builder.use("__i"), builder.module_builder.operator_add(builder.use("__i"), builder.number(1))
                    ),
                ),
            ),
        ),
    )


def _clear_body(builder, target):
    """clear(v): drops the elements (when they drop) and empties the vec."""
    module_depth = BODY_MODULE
    emptied = builder.module_builder.set(_cell(builder, builder.use("v"), LENGTH_CELL, module_depth), builder.number(0))
    return builder.stage(
        builder.if_else(
            lower_times(builder, builder.use("elem_drops"), BODY_HOST),
            builder.sequence(_drop_elements(builder, target, module_depth, BODY_HOST), emptied),
            builder.sequence(emptied),
        )
    )


def _slice_body(builder, target, module_depth, host_depth):
    """slice(v) -> slice: the (data, len) tuple as the slice type over the elements."""
    return builder.sequence(
        builder.return_(
            builder.module_builder.as_(
                builder.tuple(
                    convert(
                        builder,
                        lower_times(builder, builder.use("ptr_cast"), host_depth),
                        _data(builder, builder.use("v"), module_depth, host_depth),
                        lower_times(builder, builder.use("pelem"), host_depth),
                    ),
                    _cell(builder, builder.use("v"), LENGTH_CELL, module_depth),
                ),
                lower_times(builder, builder.use("slice_of"), host_depth),
            )
        )
    )


# The dependencies defined in the const function's host body: (host local, name suffix, function type host local,
# parameter names, body maker).
# A body maker in STAGED makes the staged body itself (choosing between variants on the host).
HOST_DEPENDENCIES = [
    ("grow", "grow", "grow_t", ("v", "min_cap"), _grow_body),
    ("new", "new", "new_t", (), _new_body),
    ("m_push", "push", "push_t", ("v", "x"), _push_body),
    ("m_insert", "insert", "insert_t", ("v", "i", "x"), _insert_body),
    ("m_remove", "remove", "remove_t", ("v", "i"), _remove_body),
    ("m_clear", "clear", "free_t", ("v",), _clear_body),
    ("m_zeroed", "zeroed", "grow_t", ("v", "n"), _zeroed_body),
    ("free_vec", "free", "free_t", ("v",), _free_body),
]
STAGED = {"m_clear"}
# The dependencies defined in the setup (staged in the caller's context), whose bodies or types need the slice and
# option types of the elements (constants only there): (setup local, suffix, parameter names, body maker, type maker).
SETUP_DEPENDENCIES = [
    (
        "m_at",
        "at",
        ("v", "i"),
        _at_body,
        lambda builder, function_type: function_type([builder.use("pv"), builder.use("usize")], builder.use("pelem")),
    ),
    (
        "m_pop",
        "pop",
        ("v",),
        _pop_body,
        lambda builder, function_type: function_type([builder.use("pv")], builder.use("opt_t")),
    ),
    (
        "m_slice",
        "slice",
        ("v",),
        _slice_body,
        lambda builder, function_type: function_type([builder.use("pv")], builder.use("slice_t")),
    ),
    (
        "m_extend",
        "extend",
        ("v", "s"),
        _extend_body,
        lambda builder, function_type: function_type([builder.use("pv"), builder.use("slice_t")], builder.use("void")),
    ),
    (
        "m_copy_within",
        "copy_within",
        ("v", "dst", "src", "n"),
        _copy_within_body,
        lambda builder, function_type: function_type(
            [builder.use("pv"), builder.use("usize"), builder.use("usize"), builder.use("usize")], builder.use("void")
        ),
    ),
    (
        "m_copy_from",
        "copy_from",
        ("v", "at", "s"),
        _copy_from_body,
        lambda builder, function_type: function_type(
            [builder.use("pv"), builder.use("usize"), builder.use("slice_t")], builder.use("void")
        ),
    ),
]
HOST_FUNCTION_TYPES = ["push_t", "insert_t", "remove_t"]
# The setup dependencies that copy elements out of a slice: present (an option's value) only for elements without a
# destructor, the methods using them refused for the others.
COPYING_DEPENDENCIES = {"m_extend", "m_copy_within", "m_copy_from"}
# What the vec type carries: the element and pointer types, the slice and option types of its elements, and its
# method dependencies.
FIELDS = [
    "floor",
    "elem",
    "pv",
    "pusize",
    "ppv",
    "pelem",
    "slice_t",
    "slice_of",
    "opt_t",
    "ro_usize",
    "ro_pelem",
    "elem_drops",
    "m_at",
    "m_push",
    "m_pop",
    "m_clear",
    "m_slice",
    "m_insert",
    "m_remove",
    "m_extend",
    "m_zeroed",
    "m_copy_within",
    "m_copy_from",
]


def _dependencies(builder, target, out):
    """In the const function's host body: the dependencies for `elem` (constants from here on)."""
    for local_name, suffix, function_type_name, parameters, body_maker in HOST_DEPENDENCIES:
        type_ = (
            builder.use(function_type_name)
            if function_type_name in HOST_FUNCTION_TYPES
            else builder.lower(builder.use(function_type_name))
        )
        dependency_body = body_maker(builder, target)
        out.append(
            builder.let(
                local_name,
                function_dependency(
                    builder,
                    builder.lower(builder.field(builder.use("lib"), "h_func_dep")),
                    builder.concatenate(builder.use("name"), builder.string("_" + suffix)),
                    parameters,
                    type_,
                    dependency_body if local_name in STAGED else builder.stage(dependency_body),
                ),
            )
        )


def _host_types(builder, out):
    """In the const function's host body: the element-dependent types and function types."""
    out.append(builder.let("usize", builder.lower(builder.use("usize"))))
    for name in ["ptr_cast", "ptr_to_int"]:
        out.append(builder.let(name, builder.lower(builder.use(name))))
    # Elements are stored as themselves; their type's element aspect does what a plain place would not
    # (values.atz's elem_i).
    out.append(
        builder.let("elem_drops", has_aspect_type(builder, xx(builder), builder.use("elem"), drop_aspect(builder)))
    )
    out.append(
        builder.let(
            "pelem", builder.call(builder.lower(builder.field(builder.use("lib"), "h_ptr")), builder.use("elem"))
        )
    )
    for name, parameters, return_type in [
        ("push_t", [builder.lower(builder.use("pv")), builder.use("elem")], builder.lower(builder.use("void"))),
        (
            "insert_t",
            [builder.lower(builder.use("pv")), builder.use("usize"), builder.use("elem")],
            builder.lower(builder.use("void")),
        ),
        ("remove_t", [builder.lower(builder.use("pv")), builder.use("usize")], builder.use("elem")),
    ]:
        out.append(
            builder.let(name, function_type_of(builder, builder.lower(builder.use("lib")), parameters, return_type))
        )


def _setup(builder, target, out):
    """In the const function's host body: the slice and option types of the elements (their const functions, run in
    the caller's context), the dependencies that need them, and the vec types over all of it; the result constant.
    """
    label = "vec.type"
    for name in ["pv", "pusize", "ppv", "void"]:
        out.append(builder.let(name, builder.lower(builder.use(name))))
    out += tm.macros_deferred(
        builder,
        label,
        (
            builder.field(builder.use("slice"), "type"),
            builder.lower(builder.use("elem")),
            "sl",
            ["type", "of"],
            ["idx"],
        ),
        # The option `pop` yields (owning the popped element).
        (
            builder.field(builder.use("option"), "type"),
            builder.lower(builder.use("elem")),
            "opt",
            ["type"],
            ["some", "none"],
        ),
        # The places' types: read-only, so a user cannot desynchronize the length, capacity and data.
        *[
            (builder.field(builder.use("readonly"), "type"), builder.lower(builder.use(under)), name, None, ())
            for name, under in [("ro_usize", "usize"), ("ro_pelem", "pelem")]
        ],
    )
    for name, field_name in [("slice_t", "type"), ("slice_of", "of"), ("slice_idx", "idx")]:
        out.append(builder.let(name, builder.use("sl_" + field_name)))
    out.append(builder.let("opt_t", builder.use("opt_type")))

    def function_type(parameters, return_type):
        return function_type_of(builder, builder.lower(builder.use("lib")), parameters, return_type)

    for local_name, suffix, parameters, body_maker, type_maker in SETUP_DEPENDENCIES:
        dependency = function_dependency(
            builder,
            builder.lower(builder.field(builder.use("lib"), "h_func_dep")),
            builder.concatenate(builder.use("name"), builder.string("_" + suffix)),
            parameters,
            type_maker(builder, function_type),
            builder.stage(body_maker(builder, target, BODY_MODULE, BODY_HOST)),
        )
        if local_name in COPYING_DEPENDENCIES:
            # copies elements: only for elements without a destructor (absent otherwise, never built)
            dependency = builder.if_else(
                builder.use("elem_drops"),
                builder.option_none(builder.module_builder.eval_value()),
                builder.option_some(builder.module_builder.eval_value(), dependency),
            )
        out.append(builder.let(local_name, dependency))
    out.append(
        builder.let(
            "raw",
            builder.module_builder.as_(
                builder.call(
                    builder.lower(builder.field(builder.use("vt"), "new")),
                    builder.record(*[entry(field_name, builder.use(field_name)) for field_name in FIELDS]),
                ),
                builder.module_builder.eval_type(),
            ),
        )
    )
    out.append(
        builder.let(
            "owned_r",
            builder.call(
                builder.lower(builder.field(builder.use("destructor"), "h_owning")),
                builder.record(
                    entry("under", builder.use("raw")),
                    entry(
                        "destroy",
                        builder.stage(builder.call(builder.lower(builder.use("free_vec")), builder.use("self"))),
                    ),
                    entry("new", builder.use("new")),
                ),
            ),
        )
    )
    out.append(
        tm.const_result(
            builder,
            *[(field_name, builder.field(builder.use("owned_r"), field_name)) for field_name in ["type", "ref", "mut"]],
            ("new", builder.field(builder.use("owned_r"), "new")),
        )
    )


def _vec_handle_type(builder, statements):
    """The unowned vec handle type: a pointer carrying the element type, the vec's places and its method
    dependencies."""
    # The method dependencies (`m_*`) are lowering wrappers.
    fields = [
        entry(
            field_name,
            (
                bool_type(builder)
                if field_name == "elem_drops"
                else (
                    builder.field(builder.use("destructor"), "floor_t")
                    if field_name == "floor"
                    else (
                        builder.call(builder.module_builder.types_option(), builder.module_builder.eval_value())
                        if field_name in COPYING_DEPENDENCIES
                        else builder.module_builder.eval_value() if field_name.startswith("m_") else eval_type(builder)
                    )
                )
            ),
        )
        for field_name in FIELDS
    ]
    places = {
        "len": lambda self_as: builder.module_builder.as_(
            tm.pointer_at(builder, self_as("pusize"), builder.number(LENGTH_CELL)),
            builder.lower(inner_field(builder, "ro_usize")),
        ),
        "cap": lambda self_as: builder.module_builder.as_(
            tm.pointer_at(builder, self_as("pusize"), builder.number(CAPACITY_CELL)),
            builder.lower(inner_field(builder, "ro_usize")),
        ),
        "data": lambda self_as: builder.module_builder.as_(
            convert(
                builder,
                builder.lower(builder.use("ptr_cast")),
                tm.pointer_at(builder, self_as("ppv"), builder.number(0)),
                builder.lower(inner_field(builder, "pelem")),
            ),
            builder.lower(inner_field(builder, "ro_pelem")),
        ),
    }
    handle_type(
        builder,
        statements,
        "vt",
        "vt_m",
        "vec",
        fields,
        places,
        METHODS,
        under="pv",
        description_expression=builder.concatenate(
            builder.string("vec("), type_description(builder, inner_field(builder, "elem")), builder.string(")")
        ),
        identity="elem",
        ptr_cast=builder.lower(builder.use("ptr_cast")),
        kinds=KINDS,
        extra_dispatch=[levels_dispatch(builder)],
        place_keys={"data": builder.lower(builder.use("data_key"))},
    )
    levels_impl(builder, statements, "vt")

    def dependency(kind):
        dependency_name = "m_" + kind
        # a copying dependency is present whenever its method passed the prelude (elements without a destructor)
        return builder.lower(
            builder.field(builder.use(dependency_name), "value")
            if dependency_name in COPYING_DEPENDENCIES
            else builder.use(dependency_name)
        )

    def copying_refused(what):
        """Host statements: the method (`what` it does) refused for elements with a destructor."""
        return [
            builder.if_only(
                builder.use("elem_drops"),
                return_method(
                    builder,
                    error_code_value(builder, loc(builder), "vec: " + what + ": not for elements with a destructor"),
                ),
            )
        ]

    def method_body(kind):
        if kind == "at":
            # the element's place, used through its type's element aspect (host: the code value itself)
            return unwrap_code_value_method(
                builder,
                builder.call(
                    builder.lower(builder.field(builder.use("values"), "elem_use_fn")),
                    builder.record(
                        entry("xx", xx(builder)),
                        entry("loc", loc(builder)),
                        entry(
                            "cv",
                            staged_in(
                                builder,
                                tm.pointer_at(
                                    builder,
                                    builder.call(
                                        dependency(kind),
                                        builder.tuple(
                                            self_value(builder), graft(builder, argument(builder, "argument"))
                                        ),
                                    ),
                                    builder.number(0),
                                ),
                            ),
                        ),
                    ),
                ),
            )
        if kind in ("push", "extend", "zeroed"):
            return builder.call(
                dependency(kind), builder.tuple(self_value(builder), graft(builder, argument(builder, "argument")))
            )
        if kind in TUPLE_ARGUMENTS:
            bind, count = TUPLE_ARGUMENTS[kind]
            return builder.call(
                dependency(kind),
                builder.tuple(
                    self_value(builder),
                    *[
                        graft(builder, builder.call_method(builder.use(bind), "get", builder.int_of(i)))
                        for i in range(count)
                    ],
                ),
            )
        if kind == "remove":
            return builder.call(
                dependency(kind), builder.tuple(self_value(builder), graft(builder, argument(builder, "argument")))
            )
        return builder.call(dependency(kind), self_value(builder))

    handle_methods(
        builder,
        statements,
        "vt",
        "vt_m",
        fields,
        METHODS,
        method_body,
        host=("at",),
        method_prelude={
            "insert": tuple_elements(
                builder, "vec: insert takes (index, value)", argument(builder, "argument"), "__ins", 2
            ),
            "extend": copying_refused("extend copies a slice's elements"),
            "copy_within": [
                *tuple_elements(
                    builder, "vec: copy_within takes (dst, src, n)", argument(builder, "argument"), "__cw", 3
                ),
                *copying_refused("copy_within duplicates elements"),
            ],
            "copy_from": [
                *tuple_elements(builder, "vec: copy_from takes (at, slice)", argument(builder, "argument"), "__cf", 2),
                *copying_refused("copy_from copies a slice's elements"),
            ],
            "zeroed": [
                builder.if_only(
                    builder.use("elem_drops"),
                    return_method(
                        builder,
                        error_code_value(
                            builder,
                            loc(builder),
                            "vec: zeroed fills with the element's zero: not for elements with a destructor",
                        ),
                    ),
                )
            ],
        },
    )


def module(builder, variant="public"):
    if variant == "public":
        return [
            builder.let("sys", builder.import_local("vec_sys", FILE_SYS)),
            builder.return_(builder.record(entry("type", builder.field(builder.use("sys"), "type")))),
        ]
    target = _Target()
    statements = []
    target.imports(builder, statements)
    # the key of the sys-only `data` place (a unique the sys surface exports: no other key is it)
    statements.append(builder.let("data_key", fresh_unique(builder)))
    statements.append(builder.let("destructor", builder.import_local("destructor", destructor.FILE_SYS)))
    statements.append(builder.let("readonly", builder.import_local("readonly", readonly.FILE)))
    statements.append(builder.let("values", builder.import_local("values", values.FILE)))
    bind_value_aspects(builder, statements)
    statements.append(builder.let("errs", builder.import_local("errs", errs.FILE)))
    statements.append(builder.let("d", builder.define()))
    statements.append(builder.option_type_let())
    statements.append(builder.let("usize", builder.field(builder.use("lib"), "usize")))
    statements.append(builder.let("void", builder.field(builder.use("lib"), "void")))
    statements.append(builder.let("pv", builder.call(builder.field(builder.use("lib"), "ptr"), builder.use("void"))))
    statements.append(
        builder.let("pusize", builder.call(builder.field(builder.use("lib"), "ptr"), builder.use("usize")))
    )
    statements.append(
        builder.let(
            "header_size", builder.module_builder.operator_mul(tm.pointer_bytes(builder), builder.int_of(HEADER_CELLS))
        )
    )
    for name in ["ptr_cast", "ptr_to_int"]:
        statements.append(builder.let(name, builder.field(builder.use("lib"), name)))
    statements.append(builder.let("ppv", builder.call(builder.field(builder.use("lib"), "ptr"), builder.use("pv"))))
    for name, parameters, return_type in [
        ("grow_t", ["pv", "usize"], "void"),
        ("free_t", ["pv"], "void"),
        ("new_t", [], "pv"),
    ]:
        statements.append(
            builder.let(
                name,
                builder.call(
                    builder.field(builder.use("lib"), "fn"),
                    builder.record(
                        entry("params", builder.tuple(*[builder.use(parameter_name) for parameter_name in parameters])),
                        entry("ret", builder.use(return_type)),
                    ),
                ),
            )
        )
    _vec_handle_type(builder, statements)
    parts = [
        builder.let("argv", argument(builder, "argument")),
        builder.if_only(
            builder.not_(code_value_has_value(builder, builder.use("argv"))),
            return_method(builder, error_code_value(builder, loc(builder), "vec.type: argument has no value")),
        ),
        *const_type_argument(builder, "vec.type", builder.use("argv"), "elem"),
        # the element type's borrow and size checks: both errors together
        tm.gather_let(builder, "__tc"),
        refuse_borrow_part(
            builder,
            "vec.type",
            builder.string("the element type"),
            builder.use("elem"),
            tm.fail_collect(builder, "__tc", builder.sequence()),
        ),
        tm.part_option(
            builder,
            "__tc",
            "elem_size",
            tm.int_type(builder),
            lambda fail: size_of(builder, "vec.type", builder.use("elem"), "elem_size", fail),
        ),
        tm.fail_gathered(builder, "__tc", fail_return(builder)),
        tm.part_value(builder, "elem_size"),
        builder.let("floor", floor_join(builder, floor_none(builder), builder.use("elem"), code_value_type(builder))),
        builder.let(
            "name",
            builder.concatenate(
                builder.string("vec_"), identifier_of(builder, type_description(builder, builder.use("elem")))
            ),
        ),
    ]
    target.host_lets(builder, parts)
    _host_types(builder, parts)
    _dependencies(builder, target, parts)
    _setup(builder, target, parts)
    const_function(
        builder,
        statements,
        "vec_b",
        "vec.type",
        body(builder, *parts),
        result=owner_result(("new", "wrapper")),
        arg="type",
    )
    statements.append(builder.finish(builder.use("d")))
    statements.append(
        builder.return_(
            builder.record(
                entry("type", builder.field(builder.use("vec_b"), "func")), entry("data_key", builder.use("data_key"))
            )
        )
    )

    return statements
