"""vec_llvm.atz: growable arrays on a heap.

`vec.type(element)` yields `{type, ref, mut, new}` for a constant element type `element` (which must have values.atz's
`size` aspect):
- a vec is a pointer to a header of three pointer-sized cells: the data pointer, the length and the capacity (both
  `usize`, the triple's: llvm_arch.atz);
- `new()` yields an empty owned vec (destructor.atz) whose drop frees the data and the header: the only way a vec
  is made (the adopting type and the unowned handle type are not exported, so no pointer becomes a vec);
- on a vec value: `len`, `cap` are read-only places (readonly.atz: assigning one is a compile error, so the header
  cannot be desynchronized from the heap), and so is the raw storage (ptr(element), whose places are plain places of
  the element type), reached by the sys-only key `data_key` the implementation module vec_llvm_sys.atz exports
  (`v.[data_key]`: the sys layers alone, registry.py `SYS_IMPORTERS`; a plain `.data` is no field); `at(i)` is the
  element's in-place use (bounds-checked through slice.atz's `slice_index`: an index out of range traps); `push(x)`,
  `clear()` are methods; `pop()` is `some` of the last element taken off the vec, or `none` when the vec is empty
  (option.atz); `slice()` is the slice (slice.atz) of the current elements; `insert(i, x)` puts `x` at `i` (0 to the
  length; the elements from `i` shift up) and `remove(i)` takes element `i` out (the elements after it shift down) and
  yields it; `extend(s)` pushes the elements of the slice `s` in order (elements without a destructor only: a slice's
  elements are not taken).
- the elements are stored as themselves and handled through their type's element aspect (values.atz's
  `element_aspect`: a type without it is a plain place): `at(i)` and the slice's elements are the element's in-place use
  (an owned type's is a mutable borrow: usable as the under type, assignable with an owned value, which destroys the old
  one, never bindable), `push`/`insert` put the value (moving it: an owned temporary or binding), `pop`/`remove` take
  the element out (`pop` as an option owning it), shifting moves elements by take and put, and `clear()` and the owned
  vec's drop drop every element that drops (each taken out, then dropped). `zeroed(n)` grows the vec to `n` elements,
  the new ones all bits zero (elements without a destructor). `copy_within((to, from, count))` copies the `count`
  elements from `from` over those from `to` (the ranges may overlap) and `copy_from((at, s))` the slice `s`'s elements
  over those from `at`: both length-checked (a range past the length traps, as `at` does) and for elements without a
  destructor only (they duplicate elements). The methods and the helpers (`vec_<element>_at`, `_push`, `_pop`, `_clear`,
  `_slice`, `_grow`, `_free`, `_new`) are dependencies (`function_dependency`): a module gets each when its code first
  uses it, once. A method call is a call of its dependency. Memory comes from libc; an allocation that fails traps, as
  does growing past the capacity whose byte size fits `usize`. A byte vec plus the target's string conversion stands in
  for a growable string.
"""

from .. import target_builder

from ..memory import destructor, readonly
from ..core import errs, values
from ..source_builder import entry
from ..memory.destructor import (
    refuse_borrow_part,
    floor_none,
    floor_join,
    levels_dispatch,
    levels_implementation,
)
from ..target_builder import (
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
    tuple_elements_any,
    count_let,
    count_loop,
    fail_eresult,
    function_definition,
    function_implementation,
    int_type,
    loc_type,
    string_type,
    unwrap_method,
    xx_type,
    eval_type,
    type_description,
    staged_in,
    unwrap_code_value_method,
    lower_times,
    xx,
)

FILE = "vec_llvm.atz"
# The implementation, whose record adds the sys-only `data_key` to the public one (`type` alone): imported only by the
# sys layers (registry.py `SYS_IMPORTERS`).
FILE_SYS = "vec_llvm_sys.atz"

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
# How each method borrows the vec (values.atz's `method_kind_aspect`): accessors inherit the reference's kind and yield
# borrows.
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
TUPLE_ARGUMENTS = {
    "insert": ("__insert_arguments", 2),
    "copy_within": ("__copy_within_arguments", 3),
    "copy_from": ("__copy_from_arguments", 2),
}
# Stage depths. The dependencies are made in the const function's host body (so they are constants wherever they are
# lowered); their bodies are staged there, so a body sees the host locals one lower up and module-level values two
# up. The setup staged in the caller's context also sits one below the host body.
BODY_MODULE = 2
BODY_HOST = 1


def size_of(builder, label, type_expression, bind, fail=None):
    """Binds `bind` to the byte size of `type_expr` from values.atz's size aspect, else leaves by `fail(message)`
    (the error result by default)."""
    return layout_of(builder, label, type_expression, bind, "size_aspect", "size", "size", fail)


class _Target(TargetLlvm):
    """vec's target: the sibling libraries, the null reference as a host local, element addresses computed at a
    staging depth."""

    def imports(self, builder, out):
        super().imports(builder, out, heap=True, libraries=("slice", "option"))

    def host_lets(self, builder, out):
        """In the const function's host body: the null pointer reference (its type must be a constant there)."""
        out.append(
            builder.let(
                "null_pointer",
                builder.call(
                    builder.lower(builder.field(builder.use("lib"), "reference_function")),
                    builder.record(
                        entry("ref", builder.string("null")), entry("type", builder.lower(builder.use("pointer_void")))
                    ),
                ),
            )
        )

    def null(self, builder, depth):
        """The null pointer (in target code): the reference is the host local, one up from a body."""
        return lower_times(builder, builder.use("null_pointer"), BODY_HOST)

    def element_pointer_at(self, builder, base, index):
        """The address of element `index` of the array at `base` (a `ptr(element)`): `index` elements on."""
        return builder.module_builder.operator_add(base, index)


def _cell(builder, header, index, depth):
    """Header cell `index` (usize) of the vec whose header is `header`."""
    return header_cell(builder, header, index, "pointer_usize", depth)


def _data_cell(builder, header, depth):
    return header_cell(builder, header, 0, "pointer_pointer", depth)


def _grow_body(builder, target):
    """grow(vec, minimum_capacity): reallocate the data to hold at least minimum_capacity elements (doubling)."""
    module_depth = BODY_MODULE
    size = lower_times(builder, builder.use("element_size"), BODY_HOST)
    return builder.sequence(
        builder.let("old_capacity", _cell(builder, builder.use("vec"), CAPACITY_CELL, module_depth)),
        builder.let("doubled", builder.module_builder.operator_mul(builder.use("old_capacity"), builder.number(2))),
        builder.let(
            "capacity_at_least",
            builder.if_else(
                builder.module_builder.operator_gt(builder.use("doubled"), builder.use("minimum_capacity")),
                builder.use("doubled"),
                builder.use("minimum_capacity"),
            ),
        ),
        builder.let(
            "capacity",
            builder.if_else(
                builder.module_builder.operator_gt(builder.use("capacity_at_least"), builder.number(MINIMUM_CAPACITY)),
                builder.use("capacity_at_least"),
                builder.number(MINIMUM_CAPACITY),
            ),
        ),
        # The byte size must fit `usize`: a capacity past the largest size over the element size traps.
        builder.if_only(
            builder.module_builder.operator_gt(
                builder.use("capacity"),
                builder.module_builder.operator_div(
                    target.size_max(builder, module_depth), target.size(builder, size, module_depth)
                ),
            ),
            target.trap(builder, module_depth),
        ),
        builder.let(
            "fresh",
            target.malloc(builder, builder.module_builder.operator_mul(builder.use("capacity"), size), module_depth),
        ),
        builder.let("old", _data_cell(builder, builder.use("vec"), module_depth)),
        builder.if_only(
            builder.not_(builder.equal(builder.use("old"), target.null(builder, module_depth))),
            builder.sequence(
                target.memory_copy(
                    builder,
                    builder.use("fresh"),
                    builder.use("old"),
                    builder.module_builder.operator_mul(
                        _cell(builder, builder.use("vec"), LENGTH_CELL, module_depth), size
                    ),
                    module_depth,
                ),
                target.free(builder, builder.use("old"), module_depth),
            ),
        ),
        builder.module_builder.set(_data_cell(builder, builder.use("vec"), module_depth), builder.use("fresh")),
        builder.module_builder.set(
            _cell(builder, builder.use("vec"), CAPACITY_CELL, module_depth), builder.use("capacity")
        ),
    )


def _zeroed_body(builder, target):
    """zeroed(vec, count): the vec holds `count` elements, those past its length all bits zero (the element type's zero
    value, filled in one memory operation); `count` below the length traps (elements leave through `pop` and `clear`).
    """
    module_depth = BODY_MODULE
    host_depth = BODY_HOST
    size = lower_times(builder, builder.use("element_size"), host_depth)
    length = _cell(builder, builder.use("vec"), LENGTH_CELL, module_depth)
    return builder.sequence(
        builder.if_only(
            builder.module_builder.operator_lt(builder.use("count"), length), target.trap(builder, module_depth)
        ),
        builder.if_only(
            builder.module_builder.operator_gt(
                builder.use("count"), _cell(builder, builder.use("vec"), CAPACITY_CELL, module_depth)
            ),
            _call_dependency(builder, "grow", builder.use("vec"), builder.use("count")),
        ),
        target.memory_fill(
            builder,
            convert(
                builder,
                lower_times(builder, builder.use("pointer_cast"), host_depth),
                target.element_pointer_at(builder, _data(builder, builder.use("vec")), length),
                lower_times(builder, builder.use("pointer_void"), module_depth),
            ),
            builder.module_builder.operator_mul(
                builder.module_builder.operator_sub(builder.use("count"), length), size
            ),
            module_depth,
        ),
        builder.module_builder.set(length, builder.use("count")),
    )


def _free_body(builder, target):
    """free(vec): drops the elements (through `clear`), frees the data and the header."""
    module_depth = BODY_MODULE
    return builder.sequence(
        _call_dependency(builder, "method_clear", builder.use("vec")),
        builder.let("old", _data_cell(builder, builder.use("vec"), module_depth)),
        builder.if_only(
            builder.not_(builder.equal(builder.use("old"), target.null(builder, module_depth))),
            target.free(builder, builder.use("old"), module_depth),
        ),
        target.free(builder, builder.use("vec"), module_depth),
    )


def _new_body(builder, target):
    module_depth = BODY_MODULE
    return builder.sequence(
        builder.let(
            "header",
            target.malloc(builder, lower_times(builder, builder.use("header_size"), module_depth), module_depth),
        ),
        builder.module_builder.set(
            _data_cell(builder, builder.use("header"), module_depth), target.null(builder, module_depth)
        ),
        builder.module_builder.set(_cell(builder, builder.use("header"), LENGTH_CELL, module_depth), builder.number(0)),
        builder.module_builder.set(
            _cell(builder, builder.use("header"), CAPACITY_CELL, module_depth), builder.number(0)
        ),
        builder.return_(builder.use("header")),
    )


def _data(builder, vec, module_depth=BODY_MODULE, host_depth=BODY_HOST):
    """The data pointer of the vec `vec`, as `ptr(element)` (in a dependency body staged `module_depth` below the
    module and `host_depth` below its host locals)."""
    return convert(
        builder,
        lower_times(builder, builder.use("pointer_cast"), host_depth),
        _data_cell(builder, vec, module_depth),
        lower_times(builder, builder.use("pointer_element"), host_depth),
    )


def _call_dependency(builder, name, *arguments, host_depth=BODY_HOST):
    """A call of the dependency `name` (a host local, a callable type) in a dependency body."""
    return builder.call(
        lower_times(builder, builder.use(name), host_depth),
        arguments[0] if len(arguments) == 1 else builder.tuple(*arguments),
    )


def _at_body(builder, target, module_depth, host_depth):
    """at(vec, index) -> ptr(element): the address of element `index` (the `at` method uses its place through the
    element aspect); slice_index traps when it is out of range."""
    return builder.sequence(
        builder.return_(
            convert(
                builder,
                lower_times(builder, builder.use("pointer_cast"), host_depth),
                target.element_pointer_at(
                    builder,
                    _data(builder, builder.use("vec"), module_depth, host_depth),
                    _call_dependency(
                        builder,
                        "slice_index",
                        builder.use("index"),
                        _cell(builder, builder.use("vec"), LENGTH_CELL, module_depth),
                        host_depth=host_depth,
                    ),
                ),
                lower_times(builder, builder.use("pointer_element"), host_depth),
            )
        )
    )


def _element_operation(builder, operation, operand, module_depth):
    """In a dependency body staged `d` below the module: values.atz's element operation `op` (`element_put`,
    `element_take`) on `arg`."""
    return builder.call(lower_times(builder, builder.field(builder.use("values"), operation), module_depth), operand)


def _put(builder, place, value, module_depth=BODY_MODULE):
    return _element_operation(builder, "element_put", builder.tuple(place, value), module_depth)


def _take(builder, place, module_depth=BODY_MODULE):
    return _element_operation(builder, "element_take", place, module_depth)


def _push_body(builder, target):
    """push(vec, value): grow when full, put `value` at the length (moving it into the vec), count it."""
    module_depth = BODY_MODULE
    return builder.sequence(
        builder.if_only(
            builder.equal(
                _cell(builder, builder.use("vec"), LENGTH_CELL, module_depth),
                _cell(builder, builder.use("vec"), CAPACITY_CELL, module_depth),
            ),
            _call_dependency(
                builder,
                "grow",
                builder.use("vec"),
                builder.module_builder.operator_add(
                    _cell(builder, builder.use("vec"), LENGTH_CELL, module_depth), builder.number(1)
                ),
            ),
        ),
        _put(
            builder,
            target_builder.pointer_at(
                builder,
                _data(builder, builder.use("vec")),
                _cell(builder, builder.use("vec"), LENGTH_CELL, module_depth),
            ),
            builder.use("value"),
        ),
        builder.module_builder.set(
            _cell(builder, builder.use("vec"), LENGTH_CELL, module_depth),
            builder.module_builder.operator_add(
                _cell(builder, builder.use("vec"), LENGTH_CELL, module_depth), builder.number(1)
            ),
        ),
    )


def _pop_body(builder, target, module_depth, host_depth):
    """pop(vec) -> option: `some` of the last element (taken off the vec: the option owns it), or `none` of an empty
    vec. A block yields a value only through a return."""
    last = builder.module_builder.labeled(
        "pop",
        builder.sequence(
            builder.module_builder.set(
                _cell(builder, builder.use("vec"), LENGTH_CELL, module_depth),
                builder.module_builder.operator_sub(
                    _cell(builder, builder.use("vec"), LENGTH_CELL, module_depth), builder.number(1)
                ),
            ),
            builder.module_builder.return_to(
                "pop",
                target_builder.pointer_at(
                    builder,
                    _data(builder, builder.use("vec"), module_depth, host_depth),
                    _cell(builder, builder.use("vec"), LENGTH_CELL, module_depth),
                ),
            ),
        ),
    )
    return builder.sequence(
        builder.return_(
            builder.if_else(
                builder.equal(_cell(builder, builder.use("vec"), LENGTH_CELL, module_depth), builder.number(0)),
                _call_dependency(builder, "pop_option_none", builder.tuple(), host_depth=host_depth),
                _call_dependency(builder, "pop_option_some", _take(builder, last, module_depth), host_depth=host_depth),
            )
        )
    )


def _shift(builder, target, module_depth, label, start, stop, step):
    """A loop over `__j` from `start` while `stop(__j)` is false, running `step(__j)`."""
    return builder.sequence(
        builder.let("__index", start),
        builder.module_builder.labeled(
            label,
            builder.foreach(
                target.loop(builder, module_depth),
                "_",
                builder.sequence(
                    builder.if_only(stop(builder.use("__index")), builder.module_builder.return_label(label)),
                    step(builder.use("__index")),
                ),
            ),
        ),
    )


def _insert_body(builder, target):
    """insert(vec, index, value): `index` past the length traps; grow when full, move the elements from `index` up,
    put `value` at `index`."""
    module_depth = BODY_MODULE
    length = _cell(builder, builder.use("vec"), LENGTH_CELL, module_depth)

    def at(index):
        return target_builder.pointer_at(builder, _data(builder, builder.use("vec")), index)

    return builder.sequence(
        builder.if_only(
            builder.module_builder.operator_gt(builder.use("index"), length), target.trap(builder, module_depth)
        ),
        builder.if_only(
            builder.equal(length, _cell(builder, builder.use("vec"), CAPACITY_CELL, module_depth)),
            _call_dependency(
                builder, "grow", builder.use("vec"), builder.module_builder.operator_add(length, builder.number(1))
            ),
        ),
        _shift(
            builder,
            target,
            module_depth,
            "up",
            length,
            lambda index: builder.not_(builder.module_builder.operator_gt(index, builder.use("index"))),
            lambda index: builder.sequence(
                _put(
                    builder,
                    at(index),
                    _take(builder, at(builder.module_builder.operator_sub(index, builder.number(1)))),
                ),
                builder.module_builder.set(index, builder.module_builder.operator_sub(index, builder.number(1))),
            ),
        ),
        _put(builder, at(builder.use("index")), builder.use("value")),
        builder.module_builder.set(length, builder.module_builder.operator_add(length, builder.number(1))),
    )


def _remove_body(builder, target):
    """remove(vec, index) -> element: `index` out of range traps; the element taken out, the elements after it moved
    down. The taken element is put back into the last slot (the one the move down vacated) and returned taken from
    there: a taken value, not a binding of one (a function returns an owned binding only through `move()`)."""
    module_depth = BODY_MODULE
    length = _cell(builder, builder.use("vec"), LENGTH_CELL, module_depth)

    def at(index):
        return target_builder.pointer_at(builder, _data(builder, builder.use("vec")), index)

    return builder.sequence(
        builder.if_only(
            builder.not_(builder.module_builder.operator_lt(builder.use("index"), length)),
            target.trap(builder, module_depth),
        ),
        builder.let("__taken", _take(builder, at(builder.use("index")))),
        _shift(
            builder,
            target,
            module_depth,
            "down",
            builder.use("index"),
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
        _put(builder, at(length), builder.use("__taken")),
        builder.return_(_take(builder, at(length))),
    )


def _extend_body(builder, target, module_depth, host_depth):
    """extend(vec, elements): pushes the slice's elements in order."""
    return _shift(
        builder,
        target,
        module_depth,
        "extend",
        builder.module_builder.as_(builder.number(0), lower_times(builder, builder.use("usize"), host_depth)),
        lambda index: builder.not_(
            builder.module_builder.operator_lt(index, builder.field(builder.use("elements"), "len"))
        ),
        lambda index: builder.sequence(
            _call_dependency(
                builder,
                "method_push",
                builder.use("vec"),
                builder.call(builder.field(builder.use("elements"), "at"), index),
                host_depth=host_depth,
            ),
            builder.module_builder.set(index, builder.module_builder.operator_add(index, builder.number(1))),
        ),
    )


def _range_checked(builder, target, module_depth, at, count):
    """Statement: the range of `n` elements from `at` lies within the vec `v`'s length, else a trap (as `at` and a
    slice's `sub` do)."""
    length = _cell(builder, builder.use("vec"), LENGTH_CELL, module_depth)
    return builder.sequence(
        builder.if_only(builder.module_builder.operator_gt(at, length), target.trap(builder, module_depth)),
        builder.if_only(
            builder.module_builder.operator_gt(count, builder.module_builder.operator_sub(length, at)),
            target.trap(builder, module_depth),
        ),
    )


def _element_plain_pointer(builder, target, base, index, module_depth, host_depth):
    """The address of element `index` after `base` (a ptr(element)) as the plain pointer."""
    return convert(
        builder,
        lower_times(builder, builder.use("pointer_cast"), host_depth),
        target.element_pointer_at(builder, base, index),
        lower_times(builder, builder.use("pointer_void"), module_depth),
    )


def _copy_within_body(builder, target, module_depth, host_depth):
    """copy_within(vec, to_index, from_index, count): the `count` elements from `from_index` copied over the `count`
    from `to_index` (the ranges may overlap: one memory move), both within the length, else a trap."""
    size = lower_times(builder, builder.use("element_size"), host_depth)
    data = _data(builder, builder.use("vec"), module_depth, host_depth)
    return builder.sequence(
        _range_checked(builder, target, module_depth, builder.use("to_index"), builder.use("count")),
        _range_checked(builder, target, module_depth, builder.use("from_index"), builder.use("count")),
        target.memory_move(
            builder,
            _element_plain_pointer(builder, target, data, builder.use("to_index"), module_depth, host_depth),
            _element_plain_pointer(builder, target, data, builder.use("from_index"), module_depth, host_depth),
            builder.module_builder.operator_mul(builder.use("count"), size),
            module_depth,
        ),
    )


def _copy_from_body(builder, target, module_depth, host_depth):
    """copy_from(vec, at, elements): the slice `elements`'s elements copied over the elements from `at` (within the
    length, else a trap); the slice views other memory (one of this vec's own ranges would be `copy_within`)."""
    size = lower_times(builder, builder.use("element_size"), host_depth)
    return builder.sequence(
        builder.let("count", builder.field(builder.use("elements"), "len")),
        _range_checked(builder, target, module_depth, builder.use("at"), builder.use("count")),
        target.memory_copy(
            builder,
            _element_plain_pointer(
                builder,
                target,
                _data(builder, builder.use("vec"), module_depth, host_depth),
                builder.use("at"),
                module_depth,
                host_depth,
            ),
            convert(
                builder,
                lower_times(builder, builder.use("pointer_cast"), host_depth),
                builder.field(builder.use("elements"), "data"),
                lower_times(builder, builder.use("pointer_void"), module_depth),
            ),
            builder.module_builder.operator_mul(builder.use("count"), size),
            module_depth,
        ),
    )


def _drop_elements(builder, target, module_depth, host_depth):
    """A statement dropping every element (elements that drop): each is taken out into a binding whose drop drops
    it."""
    return builder.sequence(
        builder.let(
            "__index",
            builder.module_builder.as_(builder.number(0), lower_times(builder, builder.use("usize"), host_depth)),
        ),
        builder.module_builder.labeled(
            "drop_all",
            builder.foreach(
                target.loop(builder, module_depth),
                "_",
                builder.sequence(
                    builder.if_only(
                        builder.not_(
                            builder.module_builder.operator_lt(
                                builder.use("__index"), _cell(builder, builder.use("vec"), LENGTH_CELL, module_depth)
                            )
                        ),
                        builder.module_builder.return_label("drop_all"),
                    ),
                    builder.sequence(
                        builder.let(
                            "__dropped",
                            _take(
                                builder,
                                target_builder.pointer_at(
                                    builder,
                                    _data(builder, builder.use("vec"), module_depth, host_depth),
                                    builder.use("__index"),
                                ),
                                module_depth,
                            ),
                        )
                    ),
                    builder.module_builder.set(
                        builder.use("__index"),
                        builder.module_builder.operator_add(builder.use("__index"), builder.number(1)),
                    ),
                ),
            ),
        ),
    )


def _clear_body(builder, target):
    """clear(vec): drops the elements (when they drop) and empties the vec."""
    module_depth = BODY_MODULE
    emptied = builder.module_builder.set(
        _cell(builder, builder.use("vec"), LENGTH_CELL, module_depth), builder.number(0)
    )
    return builder.stage(
        builder.if_else(
            lower_times(builder, builder.use("element_drops"), BODY_HOST),
            builder.sequence(_drop_elements(builder, target, module_depth, BODY_HOST), emptied),
            builder.sequence(emptied),
        )
    )


def _slice_body(builder, target, module_depth, host_depth):
    """slice(vec) -> slice: the (data, len) tuple as the slice type over the elements."""
    return builder.sequence(
        builder.return_(
            builder.module_builder.as_(
                builder.tuple(
                    convert(
                        builder,
                        lower_times(builder, builder.use("pointer_cast"), host_depth),
                        _data(builder, builder.use("vec"), module_depth, host_depth),
                        lower_times(builder, builder.use("pointer_element"), host_depth),
                    ),
                    _cell(builder, builder.use("vec"), LENGTH_CELL, module_depth),
                ),
                lower_times(builder, builder.use("slice_of"), host_depth),
            )
        )
    )


# The dependencies defined in the const function's host body: (host local, name suffix, function type host local,
# parameter names, body maker).
# A body maker in STAGED makes the staged body itself (choosing between variants on the host).
HOST_DEPENDENCIES = [
    ("grow", "grow", "grow_type", ("vec", "minimum_capacity"), _grow_body),
    ("new", "new", "new_type", (), _new_body),
    ("method_push", "push", "push_type", ("vec", "value"), _push_body),
    ("method_insert", "insert", "insert_type", ("vec", "index", "value"), _insert_body),
    ("method_remove", "remove", "remove_type", ("vec", "index"), _remove_body),
    ("method_clear", "clear", "free_type", ("vec",), _clear_body),
    ("method_zeroed", "zeroed", "grow_type", ("vec", "count"), _zeroed_body),
    ("free_vec", "free", "free_type", ("vec",), _free_body),
]
STAGED = {"method_clear"}
# The dependencies defined in the setup (staged in the caller's context), whose bodies or types need the slice and
# option types of the elements (constants only there): (setup local, suffix, parameter names, body maker, type maker).
SETUP_DEPENDENCIES = [
    (
        "method_at",
        "at",
        ("vec", "index"),
        _at_body,
        lambda builder, function_type: function_type(
            [builder.use("pointer_void"), builder.use("usize")], builder.use("pointer_element")
        ),
    ),
    (
        "method_pop",
        "pop",
        ("vec",),
        _pop_body,
        lambda builder, function_type: function_type([builder.use("pointer_void")], builder.use("option_type")),
    ),
    (
        "method_slice",
        "slice",
        ("vec",),
        _slice_body,
        lambda builder, function_type: function_type([builder.use("pointer_void")], builder.use("slice_type")),
    ),
    (
        "method_extend",
        "extend",
        ("vec", "elements"),
        _extend_body,
        lambda builder, function_type: function_type(
            [builder.use("pointer_void"), builder.use("slice_type")], builder.use("void")
        ),
    ),
    (
        "method_copy_within",
        "copy_within",
        ("vec", "to_index", "from_index", "count"),
        _copy_within_body,
        lambda builder, function_type: function_type(
            [builder.use("pointer_void"), builder.use("usize"), builder.use("usize"), builder.use("usize")],
            builder.use("void"),
        ),
    ),
    (
        "method_copy_from",
        "copy_from",
        ("vec", "at", "elements"),
        _copy_from_body,
        lambda builder, function_type: function_type(
            [builder.use("pointer_void"), builder.use("usize"), builder.use("slice_type")], builder.use("void")
        ),
    ),
]
HOST_FUNCTION_TYPES = ["push_type", "insert_type", "remove_type"]
# The setup dependencies that copy elements out of a slice: present (an option's value) only for elements without a
# destructor, the methods using them refused for the others.
COPYING_DEPENDENCIES = {"method_extend", "method_copy_within", "method_copy_from"}
# What the vec type carries: the element and pointer types, the slice and option types of its elements, and its
# method dependencies.
FIELDS = [
    "floor",
    "element",
    "pointer_void",
    "pointer_usize",
    "pointer_pointer",
    "pointer_element",
    "slice_type",
    "slice_of",
    "option_type",
    "readonly_usize",
    "readonly_pointer_element",
    "element_drops",
    "method_at",
    "method_push",
    "method_pop",
    "method_clear",
    "method_slice",
    "method_insert",
    "method_remove",
    "method_extend",
    "method_zeroed",
    "method_copy_within",
    "method_copy_from",
]


def _dependencies(builder, target, out):
    """In the const function's host body: the dependencies for `element` (constants from here on)."""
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
                    builder.lower(builder.field(builder.use("lib"), "host_function_dependency")),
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
    for name in ["pointer_cast", "pointer_to_integer"]:
        out.append(builder.let(name, builder.lower(builder.use(name))))
    # Elements are stored as themselves; their type's element aspect does what a plain place would not
    # (values.atz's element_aspect).
    out.append(
        builder.let(
            "element_drops", has_aspect_type(builder, xx(builder), builder.use("element"), drop_aspect(builder))
        )
    )
    out.append(
        builder.let(
            "pointer_element",
            builder.call(builder.lower(builder.field(builder.use("lib"), "host_pointer")), builder.use("element")),
        )
    )
    for name, parameters, return_type in [
        (
            "push_type",
            [builder.lower(builder.use("pointer_void")), builder.use("element")],
            builder.lower(builder.use("void")),
        ),
        (
            "insert_type",
            [builder.lower(builder.use("pointer_void")), builder.use("usize"), builder.use("element")],
            builder.lower(builder.use("void")),
        ),
        ("remove_type", [builder.lower(builder.use("pointer_void")), builder.use("usize")], builder.use("element")),
    ]:
        out.append(
            builder.let(name, function_type_of(builder, builder.lower(builder.use("lib")), parameters, return_type))
        )


def _setup(builder, target, out):
    """In the const function's host body: the slice and option types of the elements (their const functions, run in
    the caller's context), the dependencies that need them, and the vec types over all of it; the result constant.
    """
    label = "vec.type"
    for name in ["pointer_void", "pointer_usize", "pointer_pointer", "void"]:
        out.append(builder.let(name, builder.lower(builder.use(name))))
    out += target_builder.macros_deferred(
        builder,
        label,
        (
            builder.field(builder.use("slice"), "type"),
            builder.lower(builder.use("element")),
            "element_slice",
            ["type", "of"],
            ["index"],
        ),
        # The option `pop` yields (owning the popped element).
        (
            builder.field(builder.use("option"), "type"),
            builder.lower(builder.use("element")),
            "pop_option",
            ["type"],
            ["some", "none"],
        ),
        # The places' types: read-only, so a user cannot desynchronize the length, capacity and data.
        *[
            (builder.field(builder.use("readonly"), "type"), builder.lower(builder.use(under)), name, None, ())
            for name, under in [("readonly_usize", "usize"), ("readonly_pointer_element", "pointer_element")]
        ],
    )
    for name, field_name in [("slice_type", "type"), ("slice_of", "of"), ("slice_index", "index")]:
        out.append(builder.let(name, builder.use("element_slice_" + field_name)))
    out.append(builder.let("option_type", builder.use("pop_option_type")))

    def function_type(parameters, return_type):
        return function_type_of(builder, builder.lower(builder.use("lib")), parameters, return_type)

    for local_name, suffix, parameters, body_maker, type_maker in SETUP_DEPENDENCIES:
        dependency = function_dependency(
            builder,
            builder.lower(builder.field(builder.use("lib"), "host_function_dependency")),
            builder.concatenate(builder.use("name"), builder.string("_" + suffix)),
            parameters,
            type_maker(builder, function_type),
            builder.stage(body_maker(builder, target, BODY_MODULE, BODY_HOST)),
        )
        if local_name in COPYING_DEPENDENCIES:
            # copies elements: only for elements without a destructor (absent otherwise, never built)
            dependency = builder.if_else(
                builder.use("element_drops"),
                builder.option_none(builder.module_builder.eval_value()),
                builder.option_some(builder.module_builder.eval_value(), dependency),
            )
        out.append(builder.let(local_name, dependency))
    out.append(
        builder.let(
            "raw",
            builder.module_builder.as_(
                builder.call(
                    builder.lower(builder.field(builder.use("vec_handle"), "new")),
                    builder.record(*[entry(field_name, builder.use(field_name)) for field_name in FIELDS]),
                ),
                builder.module_builder.eval_type(),
            ),
        )
    )
    out.append(
        builder.let(
            "owned",
            builder.call(
                builder.lower(builder.field(builder.use("destructor"), "host_owning_elements")),
                builder.record(
                    entry("under", builder.use("raw")),
                    entry(
                        "destroy",
                        builder.stage(builder.call(builder.lower(builder.use("free_vec")), builder.use("self"))),
                    ),
                    entry("new", builder.use("new")),
                    # the vec moves to another thread (is shared between threads) when its elements do
                    entry("elements", builder.list_new(eval_type(builder), builder.use("element"))),
                ),
            ),
        )
    )
    out.append(
        target_builder.const_result(
            builder,
            *[(field_name, builder.field(builder.use("owned"), field_name)) for field_name in ["type", "ref", "mut"]],
            ("new", builder.field(builder.use("owned"), "new")),
        )
    )


def tuple_elements_function(builder, statements, target):
    """Define `tuple_elements({xx, loc, value, count, label})`: the list of the element code values of the tuple
    `value`, else the error `label` (`value` no tuple, or not of `count` elements)."""
    statements.append(builder.let("code_value_list", builder.list_type(builder.module_builder.types_code_value())))
    list_type = builder.lower(builder.use("code_value_list"))
    function_definition(
        builder,
        statements,
        target,
        "tuple_elements",
        builder.record(
            entry("xx", xx_type(builder)),
            entry("loc", loc_type(builder)),
            entry("value", builder.module_builder.types_code_value()),
            entry("count", int_type(builder)),
            entry("label", string_type(builder)),
        ),
        builder.call(builder.module_builder.types_eresult(), builder.use("code_value_list")),
    )
    label = argument(builder, "label")
    function_implementation(
        builder,
        statements,
        "tuple_elements",
        body(
            builder,
            *tuple_elements_any(
                builder, label, argument(builder, "value"), "elements", fail_eresult(builder, list_type, loc(builder))
            ),
            count_let(builder, "elements_count"),
            count_loop(builder, "elements_count", builder.use("elements")),
            builder.if_only(
                builder.not_(
                    builder.equal(builder.field(builder.use("elements_count"), "value"), argument(builder, "count"))
                ),
                return_method(builder, builder.eresult_error(list_type, loc(builder), label)),
            ),
            builder.return_(builder.eresult_ok(list_type, builder.use("elements"))),
        ),
    )


def tuple_elements(builder, label, code_value, bind, count):
    """Statements binding `bind` to the `count` element code values of the tuple `code_value` (`tuple_elements_function`
    of the module), else leaving the method with the error `label`."""
    return [
        builder.let(
            bind,
            unwrap_method(
                builder,
                builder.call(
                    builder.lower(builder.use("tuple_elements")),
                    builder.record(
                        entry("xx", xx(builder)),
                        entry("loc", loc(builder)),
                        entry("value", code_value),
                        entry("count", builder.int_of(count)),
                        entry("label", builder.string(label)),
                    ),
                ),
                builder.module_builder.types_code_value(),
            ),
        )
    ]


def _vec_handle_type(builder, statements):
    """The unowned vec handle type: a pointer carrying the element type, the vec's places and its method
    dependencies."""
    # The method dependencies (`method_*`) are lowering wrappers.
    fields = [
        entry(
            field_name,
            (
                bool_type(builder)
                if field_name == "element_drops"
                else (
                    builder.field(builder.use("destructor"), "floor_type")
                    if field_name == "floor"
                    else (
                        builder.call(builder.module_builder.types_option(), builder.module_builder.eval_value())
                        if field_name in COPYING_DEPENDENCIES
                        else (
                            builder.module_builder.eval_value()
                            if field_name.startswith("method_")
                            else eval_type(builder)
                        )
                    )
                )
            ),
        )
        for field_name in FIELDS
    ]
    places = {
        "len": lambda self_as: builder.module_builder.as_(
            target_builder.pointer_at(builder, self_as("pointer_usize"), builder.number(LENGTH_CELL)),
            builder.lower(inner_field(builder, "readonly_usize")),
        ),
        "cap": lambda self_as: builder.module_builder.as_(
            target_builder.pointer_at(builder, self_as("pointer_usize"), builder.number(CAPACITY_CELL)),
            builder.lower(inner_field(builder, "readonly_usize")),
        ),
        "data": lambda self_as: builder.module_builder.as_(
            convert(
                builder,
                builder.lower(builder.use("pointer_cast")),
                target_builder.pointer_at(builder, self_as("pointer_pointer"), builder.number(0)),
                builder.lower(inner_field(builder, "pointer_element")),
            ),
            builder.lower(inner_field(builder, "readonly_pointer_element")),
        ),
    }
    handle_type(
        builder,
        statements,
        "vec_handle",
        "vec_handle_interface",
        "vec",
        fields,
        places,
        METHODS,
        under="pointer_void",
        description_expression=builder.concatenate(
            builder.string("vec("), type_description(builder, inner_field(builder, "element")), builder.string(")")
        ),
        identity="element",
        ptr_cast=builder.lower(builder.use("pointer_cast")),
        kinds=KINDS,
        extra_dispatch=[levels_dispatch(builder)],
        place_keys={"data": builder.lower(builder.use("data_key"))},
    )
    levels_implementation(builder, statements, "vec_handle")

    def dependency(kind):
        dependency_name = "method_" + kind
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
                builder.use("element_drops"),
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
                    builder.lower(builder.field(builder.use("values"), "element_use_function")),
                    builder.record(
                        entry("xx", xx(builder)),
                        entry("loc", loc(builder)),
                        entry(
                            "cv",
                            staged_in(
                                builder,
                                target_builder.pointer_at(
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
        "vec_handle",
        "vec_handle_interface",
        fields,
        METHODS,
        method_body,
        host=("at",),
        method_prelude={
            "insert": tuple_elements(
                builder, "vec: insert takes (index, value)", argument(builder, "argument"), "__insert_arguments", 2
            ),
            "extend": copying_refused("extend copies a slice's elements"),
            "copy_within": [
                *tuple_elements(
                    builder,
                    "vec: copy_within takes (to, from, count)",
                    argument(builder, "argument"),
                    "__copy_within_arguments",
                    3,
                ),
                *copying_refused("copy_within duplicates elements"),
            ],
            "copy_from": [
                *tuple_elements(
                    builder,
                    "vec: copy_from takes (at, slice)",
                    argument(builder, "argument"),
                    "__copy_from_arguments",
                    2,
                ),
                *copying_refused("copy_from copies a slice's elements"),
            ],
            "zeroed": [
                builder.if_only(
                    builder.use("element_drops"),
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
    statements.append(builder.let("definer", builder.define()))
    statements.append(builder.option_type_let())
    statements.append(builder.let("usize", builder.field(builder.use("lib"), "usize")))
    statements.append(builder.let("void", builder.field(builder.use("lib"), "void")))
    statements.append(
        builder.let("pointer_void", builder.call(builder.field(builder.use("lib"), "pointer"), builder.use("void")))
    )
    statements.append(
        builder.let("pointer_usize", builder.call(builder.field(builder.use("lib"), "pointer"), builder.use("usize")))
    )
    statements.append(
        builder.let(
            "header_size",
            builder.module_builder.operator_mul(target_builder.pointer_bytes(builder), builder.int_of(HEADER_CELLS)),
        )
    )
    for name in ["pointer_cast", "pointer_to_integer"]:
        statements.append(builder.let(name, builder.field(builder.use("lib"), name)))
    statements.append(
        builder.let(
            "pointer_pointer", builder.call(builder.field(builder.use("lib"), "pointer"), builder.use("pointer_void"))
        )
    )
    for name, parameters, return_type in [
        ("grow_type", ["pointer_void", "usize"], "void"),
        ("free_type", ["pointer_void"], "void"),
        ("new_type", [], "pointer_void"),
    ]:
        statements.append(
            builder.let(
                name,
                builder.call(
                    builder.field(builder.use("lib"), "function"),
                    builder.record(
                        entry(
                            "parameters", builder.tuple(*[builder.use(parameter_name) for parameter_name in parameters])
                        ),
                        entry("return_type", builder.use(return_type)),
                    ),
                ),
            )
        )
    tuple_elements_function(builder, statements, "vec")
    _vec_handle_type(builder, statements)
    parts = [
        builder.let("argument_value", argument(builder, "argument")),
        builder.if_only(
            builder.not_(code_value_has_value(builder, builder.use("argument_value"))),
            return_method(builder, error_code_value(builder, loc(builder), "vec.type: argument has no value")),
        ),
        *const_type_argument(builder, "vec.type", builder.use("argument_value"), "element"),
        # the element type's borrow and size checks: both errors together
        target_builder.gather_let(builder, "__type_checks"),
        refuse_borrow_part(
            builder,
            "vec.type",
            builder.string("the element type"),
            builder.use("element"),
            target_builder.fail_collect(builder, "__type_checks", builder.sequence()),
        ),
        target_builder.part_option(
            builder,
            "__type_checks",
            "element_size",
            target_builder.int_type(builder),
            lambda fail: size_of(builder, "vec.type", builder.use("element"), "element_size", fail),
        ),
        target_builder.fail_gathered(builder, "__type_checks", fail_return(builder)),
        target_builder.part_value(builder, "element_size"),
        builder.let(
            "floor", floor_join(builder, floor_none(builder), builder.use("element"), code_value_type(builder))
        ),
        builder.let(
            "name",
            builder.concatenate(
                builder.string("vec_"), identifier_of(builder, type_description(builder, builder.use("element")))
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
        "vec_function",
        "vec.type",
        body(builder, *parts),
        result=owner_result(("new", "wrapper")),
        argument_spec="type",
    )
    statements.append(builder.finish(builder.use("definer")))
    statements.append(
        builder.return_(
            builder.record(
                entry("type", builder.field(builder.use("vec_function"), "func")),
                entry("data_key", builder.use("data_key")),
            )
        )
    )

    return statements
