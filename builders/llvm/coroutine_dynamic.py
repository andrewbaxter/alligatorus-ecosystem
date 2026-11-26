"""coroutine_dynamic_llvm.atz: an erased, heap-allocated coroutine value on the llvm target, Rust's `Pin<Box<dyn
Future<Output = T>>>`: coroutines of different frame types with the same result and exception are one owned type,
awaited through function pointers.

`coroutine_dynamic.type(signature)` takes the erased signature `signature`, an llvm function type WITHOUT parameters
(`llvm.function({parameters: (), return_type})` or `llvm.function_throws({parameters: (), return_type, throws})`:
the one encoding of a result and an exception), and yields `{type, ref, mut, resume, result, await, signature}`:
- `type` is the owned type (destructor.atz) of a boxed coroutine, `ref` and `mut` its borrow types; its under is a
  pointer to the heap block's header `{resume, destroy, result, frame}`: the coroutine's three functions as
  `pointer(void)` function pointers and the address of its frame, which follows the header in the same block (the frame
  type is erased; one allocation per box);
- `resume(dynamic: mut) -> i1` resumes the boxed coroutine once through its stored function (true once complete; it
  throws what the signature throws) and `result(dynamic: mut) -> return_type` moves its result out once complete (a trap
  otherwise, as a frame's `result`; nothing for a void signature), both function dependencies;
- `await` is the `await` of the two (llvm's `type_await`, the same value a coroutine's own `await` is): its call on a
  dynamic resumes it until it completes, suspending the awaiting coroutine after each step, then yields the result and
  throws what the signature throws. On an OWNED dynamic (a `box` call's temporary, or a binding's `.move()`) the await
  consumes it: the dynamic is bound for the await and dropped as it ends, so this is the awaited call
  (`coroutine.call(arguments)`) of an erased coroutine, and destroying the awaiter while suspended there destroys the
  boxed frame first (the glue drops the binding). On a borrow (`await(dynamic as dynamic.mut)`) the holder keeps the
  dynamic and drops it later;
- `signature` is the signature back. Dropping a dynamic (bound or a temporary) runs the boxed coroutine's `destroy` on
  its frame (which drops what a suspended frame holds; a finished or consumed frame needs nothing) and frees the block.
  A finished coroutine whose result was never taken does not drop the result (a frame's own semantics: the result is the
  awaiter's; `await` always takes it). Errors (the caller's compile errors): a `signature` that is not a function type,
  or one with parameters.

`coroutine_dynamic.box({dynamic, coroutine})` takes a `type` result `dynamic` and a coroutine `coroutine`
(`llvm.coroutine_function`'s or `coroutine_dependency`'s record) whose declared type has `dynamic`'s result and
exception (else the caller's compile error, naming both; a `coroutine` whose `init` is not a coroutine's checked init is
one too, naming the type), and yields the boxing function: `box(arguments)` (the coroutine's arguments, as its `new`
takes them) makes the frame in the caller's function over the coroutine's `init` (the arguments convert to the
parameters as a call's do), allocates the block, fills the header and moves the frame's bytes into it (a frame never
resumed moves as memory, Rust's `Box::pin`), and yields the owned dynamic (destructor.atz's owning constructor: nothing
adopts at the call site; the allocator is libc's, a failed allocation traps). The boxing function is a lifetime function
(lifetimes.atz's `call_of`, each parameter an input): an argument passed as a borrow is lent to the dynamic, which holds
a loan on the borrowed binding at the parameter's kind for as long as it lives (bound, moved, carried out of a block),
ending when it is dropped or consumed by an `await`; so the borrowed place cannot be used against that kind, dropped or
moved while the dynamic is alive, and the dynamic cannot outlive it (a value holding loans only converts to a type
holding them: it is not stored or returned as a plain dynamic). This is the only escape a coroutine's borrowed argument
has besides the awaited call: the frame's `new` refuses it, the box bounds it by the dynamic. A function returning a
dynamic (`function((arguments)) -> dynamic.type`, a declared function or dependency) is stored as a function pointer
(`llvm.function_to_pointer` to `pointer(function_type)`), held in an option, matched and called through
`llvm.pointer_to_function`: a dynamic callback yielding an erased coroutine.
"""

from .. import target_builder
from ..source_builder import entry
from ..memory import destructor, lifetimes
from ..target_builder import (
    argument,
    and_bool,
    errors_type,
    body,
    const_function,
    convert,
    function_dependency,
    graft,
    identifier_of,
    is_equal,
    loc,
    lower_wrapper,
    ok_code_value,
    return_method,
    eval_type,
    type_description,
    unwrap_code_value_method,
    wrapper_type,
    xx,
)
from .kit import Kit

FILE = "coroutine_dynamic_llvm.atz"
# the header of a boxed coroutine's block: the three functions as `pointer(void)` and the frame's address
HEADER_FIELDS = ["resume", "destroy", "result", "frame"]
# what `box` reads of the coroutine record (`coroutine.py's result record`) and of the `type` result
BOX_SPEC = (
    "record",
    [
        ("dynamic", ("record", [("type", "type"), ("signature", "type")])),
        (
            "coroutine",
            (
                "record",
                [
                    ("frame_type", "type"),
                    ("init", "wrapper"),
                    ("resume", "wrapper"),
                    ("destroy", "wrapper"),
                    ("result", "wrapper"),
                    ("type", "type"),
                ],
            ),
        ),
    ],
)


def _llvm(builder, name):
    """Host expression: the llvm export `name` in a host function's body."""
    return builder.lower(builder.field(builder.use("llvm"), name))


def _function_parts(builder, bind, type_):
    """Host statements binding `bind` to the parts of the function type `type_` (`llvm.host_function_parts`; `bind +
    "_option"` the option)."""
    return [
        builder.let(
            bind + "_option",
            builder.call(
                _llvm(builder, "host_function_parts"), builder.record(entry("xx", xx(builder)), entry("type", type_))
            ),
        ),
        builder.let("__" + bind + "_some", builder.field(builder.use(bind + "_option"), "is_some")),
    ]


def _function_type(builder, parameters, result, throws):
    """Host expression: the llvm function type over the parameter types `parameters` (host expressions), the result
    `result` and the exception `throws` (an option of a type)."""
    parameter_list = builder.list_new(eval_type(builder), *parameters)
    return builder.if_else(
        builder.field(throws, "is_some"),
        builder.call(
            _llvm(builder, "host_function_throws"),
            builder.record(
                entry("parameters", parameter_list),
                entry("return_type", result),
                entry("throws", builder.field(throws, "value")),
            ),
        ),
        builder.call(
            _llvm(builder, "host_function"),
            builder.record(entry("parameters", parameter_list), entry("return_type", result)),
        ),
    )


def _dependency(builder, name, parameters, function_type, body_):
    """Host expression: the function dependency `name` (a string expression)."""
    return function_dependency(
        builder, _llvm(builder, "host_function_dependency"), name, parameters, function_type, body_
    )


def _through(builder, kit, header, part, function_type):
    """Staged expression: the header `header`'s function `part` (a `pointer(void)`) as the function type `function_type`
    (an expression at the staged depth) called on the header's frame."""
    return builder.call(
        convert(builder, kit.lower_field("llvm", "pointer_to_function"), kit.field(header, part), function_type),
        kit.field(header, "frame"),
    )


def _type_body(builder):
    """The host body of `coroutine_dynamic.type(signature)`."""
    label = "coroutine_dynamic.type"
    fail = target_builder.fail_return(builder)
    kit = Kit(builder, depth=2)

    def raw(value):
        return target_builder.sys_raw(builder, value, kit.lower_field("destructor", "raw_key"))

    destroy = builder.sequence(
        _through(builder, kit, builder.use("self"), "destroy", kit.lower_use("destroy_function_type")),
        kit.library_call("heap", "free", kit.cast_to(builder.use("self"), kit.lower_use("type_pointer_void"))),
    )
    resume = builder.sequence(
        builder.let("header", raw(builder.use("dynamic"))),
        builder.return_(_through(builder, kit, builder.use("header"), "resume", kit.host("resume_function_type"))),
    )
    result_value = builder.sequence(
        builder.let("header", raw(builder.use("dynamic"))),
        builder.return_(_through(builder, kit, builder.use("header"), "result", kit.host("result_function_type"))),
    )
    result_void = builder.sequence(
        builder.let("header", raw(builder.use("dynamic"))),
        _through(builder, kit, builder.use("header"), "result", kit.host("result_function_type")),
    )
    pointer_void = builder.lower(builder.use("type_pointer_void"))
    return body(
        builder,
        *target_builder.const_type_argument(builder, label, argument(builder, "argument"), "signature"),
        *_function_parts(builder, "signature_parts", builder.use("signature")),
        builder.if_only(
            builder.not_(builder.use("__signature_parts_some")),
            fail(
                builder.concatenate(
                    builder.string(label + ": the signature must be an llvm function type, not "),
                    type_description(builder, builder.use("signature")),
                )
            ),
        ),
        builder.let("signature_parts", builder.field(builder.use("signature_parts_option"), "value")),
        builder.if_only(
            builder.not_(
                builder.equal(
                    builder.field(builder.field(builder.use("signature_parts"), "parameters"), "len"), builder.int_of(0)
                )
            ),
            fail(
                builder.concatenate(
                    builder.string(label + ": the erased signature takes no parameters: "),
                    type_description(builder, builder.use("signature")),
                )
            ),
        ),
        builder.let("return_type", builder.field(builder.use("signature_parts"), "return_type")),
        builder.let("throws", builder.field(builder.use("signature_parts"), "throws")),
        builder.let("identifier", identifier_of(builder, type_description(builder, builder.use("signature")))),
        builder.let(
            "owned_result",
            builder.call(
                builder.lower(builder.field(builder.use("destructor"), "host_type")),
                builder.record(
                    entry("under", builder.lower(builder.use("header_pointer_type"))),
                    entry("destroy", builder.stage(destroy)),
                ),
            ),
        ),
        builder.let("mut", builder.field(builder.use("owned_result"), "mut")),
        builder.let("no_type", builder.option_none(eval_type(builder))),
        builder.let(
            "resume_function_type",
            _function_type(builder, [pointer_void], builder.lower(builder.use("type_i1")), builder.use("throws")),
        ),
        builder.let(
            "result_function_type",
            _function_type(builder, [pointer_void], builder.use("return_type"), builder.use("no_type")),
        ),
        builder.let(
            "resume_dependency",
            _dependency(
                builder,
                builder.concatenate(builder.string("coroutine_dynamic_resume_"), builder.use("identifier")),
                ("dynamic",),
                _function_type(
                    builder, [builder.use("mut")], builder.lower(builder.use("type_i1")), builder.use("throws")
                ),
                builder.stage(resume),
            ),
        ),
        builder.let(
            "result_dependency",
            _dependency(
                builder,
                builder.concatenate(builder.string("coroutine_dynamic_result_"), builder.use("identifier")),
                ("dynamic",),
                _function_type(builder, [builder.use("mut")], builder.use("return_type"), builder.use("no_type")),
                builder.if_else(
                    is_equal(builder, xx(builder), builder.use("return_type"), builder.lower(builder.use("type_void"))),
                    builder.module_builder.as_(builder.stage(result_void), builder.module_builder.types_expr()),
                    builder.module_builder.as_(builder.stage(result_value), builder.module_builder.types_expr()),
                ),
            ),
        ),
        builder.let(
            "await",
            lower_wrapper(
                builder,
                builder.call(
                    _llvm(builder, "host_await"),
                    builder.record(
                        entry("resume", wrapper_type(builder, builder.use("resume_dependency"))),
                        entry("result", wrapper_type(builder, builder.use("result_dependency"))),
                    ),
                ),
            ),
        ),
        target_builder.const_result(
            builder,
            ("type", builder.field(builder.use("owned_result"), "type")),
            ("ref", builder.field(builder.use("owned_result"), "ref")),
            ("mut", builder.use("mut")),
            ("resume", builder.use("resume_dependency")),
            ("result", builder.use("result_dependency")),
            ("await", builder.use("await")),
            ("signature", builder.use("signature")),
        ),
    )


def _caught(builder, label, expr):
    """Host expression: the value of `expr`, a call of a const function serving dynamic arguments (it throws its
    errors, `module_must`): they leave the const function as its error result."""
    return builder.module_builder.labeled(
        label,
        builder.module_builder.try_catch_finally(
            builder.sequence(builder.module_builder.return_to(label, expr)),
            (
                "__failure",
                errors_type(builder),
                return_method(
                    builder, builder.eresult_errors(builder.module_builder.types_code_value(), builder.use("__failure"))
                ),
            ),
            None,
        ),
    )


def _string_key(builder, name):
    return builder.module_builder.as_(builder.string(name), builder.module_builder.types_constkey())


def _host_code_value(builder, value):
    """Host expression: the constant code value of the host value `value` (errors leave the const function)."""
    return unwrap_code_value_method(
        builder, target_builder.const_eval_in(builder, xx(builder), loc(builder), builder.stage(builder.lower(value)))
    )


def _box_body(builder):
    """The host body of `coroutine_dynamic.box({dynamic, coroutine})`."""
    label = "coroutine_dynamic.box"
    fail = target_builder.fail_return(builder)
    kit = Kit(builder, depth=2)
    use = builder.use
    block_pointer = use("block")

    def header(part):
        return kit.field(block_pointer, "header", part)

    def function_pointer(host_name):
        return convert(
            builder,
            kit.lower_field("llvm", "function_to_pointer"),
            kit.host(host_name),
            kit.lower_use("type_pointer_void"),
        )

    box = builder.sequence(
        builder.let(
            "block",
            kit.cast_to(
                target_builder.allocate_or_trap(
                    builder,
                    kit.library_call("heap", "malloc", kit.size_of(kit.host("block_pointer_type"))),
                    kit.lower_field("llvm", "pointer_to_integer"),
                    kit.lower_use("type_isize"),
                    builder.call(kit.lower_field("llvm", "trap"), builder.tuple()),
                ),
                kit.host("block_pointer_type"),
            ),
        ),
        *[kit.set(header(part), function_pointer("coroutine_" + part)) for part in HEADER_FIELDS[:-1]],
        kit.set(
            header("frame"),
            kit.cast_to(
                convert(
                    builder,
                    kit.lower_field("llvm", "address_of"),
                    kit.field(block_pointer, "frame"),
                    kit.host("frame_pointer_type"),
                ),
                kit.lower_use("type_pointer_void"),
            ),
        ),
        kit.library_call(
            "heap",
            "memcpy",
            header("frame"),
            kit.cast_to(use("frame"), kit.lower_use("type_pointer_void")),
            kit.size_of(kit.host("frame_pointer_type")),
        ),
        builder.return_(kit.cast_to(block_pointer, kit.host("raw"))),
    )

    def field(key, type_):
        return builder.call(
            _llvm(builder, "host_field"), builder.record(entry("key", builder.string(key)), entry("type", type_))
        )

    def put(map_name, key, code_value):
        return builder.call_method(use(map_name), "put", builder.tuple(key, ok_code_value(builder, code_value)))

    return body(
        builder,
        *target_builder.const_argument(builder, label, argument(builder, "argument"), BOX_SPEC, "__argument"),
        builder.let("dynamic_type", builder.field(use("__argument"), "dynamic", "type")),
        builder.let("dynamic_signature", builder.field(use("__argument"), "dynamic", "signature")),
        builder.let("coroutine", builder.field(use("__argument"), "coroutine")),
        *_function_parts(builder, "dynamic_parts", use("dynamic_signature")),
        builder.if_only(
            builder.not_(use("__dynamic_parts_some")), fail(label + ": dynamic is not a coroutine_dynamic.type result")
        ),
        *_function_parts(builder, "coroutine_parts", builder.field(use("coroutine"), "type")),
        builder.if_only(
            builder.not_(use("__coroutine_parts_some")),
            fail(label + ": coroutine is not a coroutine (its type is not a function type)"),
        ),
        builder.let("dynamic_parts", builder.field(use("dynamic_parts_option"), "value")),
        builder.let("coroutine_parts", builder.field(use("coroutine_parts_option"), "value")),
        builder.if_only(
            builder.not_(
                and_bool(
                    builder,
                    is_equal(
                        builder,
                        xx(builder),
                        builder.field(use("dynamic_parts"), "return_type"),
                        builder.field(use("coroutine_parts"), "return_type"),
                    ),
                    target_builder.option_types_same(
                        builder,
                        xx(builder),
                        builder.field(use("dynamic_parts"), "throws"),
                        builder.field(use("coroutine_parts"), "throws"),
                    ),
                )
            ),
            fail(
                builder.concatenate(
                    builder.string(label + ": the coroutine's signature "),
                    type_description(builder, builder.field(use("coroutine"), "type")),
                    builder.string(" does not fit the dynamic's "),
                    type_description(builder, use("dynamic_signature")),
                )
            ),
        ),
        builder.let(
            "owner_parts",
            _caught(
                builder,
                "__owner_parts",
                builder.call(builder.lower(builder.field(use("destructor"), "owner_parts")), use("dynamic_type")),
            ),
        ),
        builder.let("raw", builder.field(use("owner_parts"), "raw")),
        builder.let("frame_type", builder.field(use("coroutine"), "frame_type")),
        builder.let("frame_pointer_type", builder.call(_llvm(builder, "host_pointer"), use("frame_type"))),
        builder.let(
            "block_type",
            builder.call(
                _llvm(builder, "host_struct"),
                builder.record(
                    entry("name", builder.string("coroutine_dynamic_block")),
                    entry(
                        "fields",
                        builder.list_new(
                            builder.lower(builder.field(use("llvm"), "field_type")),
                            field("header", builder.lower(use("header_type"))),
                            field("frame", use("frame_type")),
                        ),
                    ),
                ),
            ),
        ),
        builder.let("block_pointer_type", builder.call(_llvm(builder, "host_pointer"), use("block_type"))),
        *[builder.let("coroutine_" + part, builder.field(use("coroutine"), part)) for part in HEADER_FIELDS[:-1]],
        builder.let(
            "box_dependency",
            _dependency(
                builder,
                builder.concatenate(
                    builder.string("coroutine_dynamic_box_"),
                    identifier_of(builder, type_description(builder, use("frame_type"))),
                ),
                ("frame",),
                _function_type(
                    builder, [use("frame_pointer_type")], use("raw"), builder.option_none(eval_type(builder))
                ),
                builder.stage(box),
            ),
        ),
        builder.let("init_type", wrapper_type(builder, builder.field(use("coroutine"), "init"))),
        builder.let(
            "boxer_option",
            builder.call(
                _llvm(builder, "host_coroutine_box"),
                builder.record(
                    entry("xx", xx(builder)),
                    entry("init", use("init_type")),
                    entry("dependency", wrapper_type(builder, use("box_dependency"))),
                ),
            ),
        ),
        builder.if_only(
            builder.not_(builder.field(use("boxer_option"), "is_some")),
            fail(
                builder.concatenate(
                    builder.string(label + ": coroutine's init is not a coroutine's checked init: "),
                    type_description(builder, use("init_type")),
                )
            ),
        ),
        builder.let("boxer", lower_wrapper(builder, builder.field(use("boxer_option"), "value"))),
        builder.let(
            "owning",
            builder.call(
                builder.lower(builder.field(use("destructor"), "owning_of")),
                builder.record(entry("own", builder.field(use("owner_parts"), "own")), entry("new", use("boxer"))),
            ),
        ),
        # the lifetime function over the owning constructor: each parameter an input at its own level, the result
        # the dynamic (holding the borrowed arguments' loans); `call_of`'s argument assembled as constants
        builder.let("inputs", target_builder.parts_new(builder)),
        target_builder.count_let(builder, "input_index"),
        builder.foreach(
            builder.field(use("coroutine_parts"), "parameters"),
            "parameter_type",
            builder.sequence(
                builder.let(
                    "input",
                    _caught(
                        builder,
                        "__input",
                        builder.call(
                            builder.lower(builder.field(use("lifetimes"), "input")),
                            builder.record(
                                entry("level", builder.field(use("input_index"), "value")),
                                entry("type", use("parameter_type")),
                            ),
                        ),
                    ),
                ),
                put(
                    "inputs",
                    target_builder.index_key(builder, builder.field(use("input_index"), "value")),
                    _host_code_value(builder, use("input")),
                ),
                builder.increment(builder.field(use("input_index"), "value")),
            ),
        ),
        builder.let("fields", target_builder.parts_new(builder)),
        put("fields", _string_key(builder, "dependency"), _host_code_value(builder, use("owning"))),
        put("fields", _string_key(builder, "parameters"), target_builder.record_target(builder, use("inputs"))),
        put("fields", _string_key(builder, "return_type"), _host_code_value(builder, use("dynamic_type"))),
        builder.let("argument_code_value", target_builder.record_target(builder, use("fields"))),
        builder.return_(
            target_builder.const_eval_in(
                builder,
                xx(builder),
                loc(builder),
                builder.stage(
                    builder.call(kit.lower_field("lifetimes", "call_of"), graft(builder, use("argument_code_value")))
                ),
            )
        ),
    )


def module(builder):
    kit = Kit(builder)
    top = []
    kit.bind(top)
    top.append(builder.let("heap", builder.import_local("libc", "libc_core.atz")))
    top.append(builder.let("destructor", builder.import_local("destructor", destructor.FILE_SYS)))
    top.append(builder.let("lifetimes", builder.import_local("lifetimes", lifetimes.FILE_SYS)))
    top.append(builder.let("definer", builder.define()))
    top.append(builder.option_type_let())
    top.append(
        builder.let(
            "header_type",
            kit.struct_type("coroutine_dynamic_header", [(f, "type_pointer_void") for f in HEADER_FIELDS]),
        )
    )
    top.append(builder.let("header_pointer_type", kit.pointer_type("header_type")))
    top.append(builder.let("destroy_function_type", kit.function_type(["type_pointer_void"], "type_void")))
    const_function(
        builder,
        top,
        "type_definition",
        "coroutine_dynamic.type",
        _type_body(builder),
        result=(
            "record",
            [
                ("type", "type"),
                ("ref", "type"),
                ("mut", "type"),
                ("resume", "wrapper"),
                ("result", "wrapper"),
                ("await", "wrapper"),
                ("signature", "type"),
            ],
        ),
        argument_spec="type",
    )
    const_function(
        builder,
        top,
        "box_definition",
        "coroutine_dynamic.box",
        _box_body(builder),
        result="wrapper",
        argument_spec=BOX_SPEC,
    )
    top.append(builder.finish(builder.use("definer")))
    top.append(
        builder.return_(
            builder.record(
                entry("type", builder.field(builder.use("type_definition"), "func")),
                entry("box", builder.field(builder.use("box_definition"), "func")),
            )
        )
    )
    return top
