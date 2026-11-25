"""coroutine_dyn_llvm.atz: an erased, heap-allocated coroutine value on the llvm target, Rust's `Pin<Box<dyn
Future<Output = T>>>`: coroutines of different frame types with the same result and exception are one owned type,
awaited through function pointers.

`coro_dyn.type(sig)` takes the erased signature `sig`, an llvm function type WITHOUT parameters (`llvm.fn({params: (),
ret})` or `llvm.fn_throws({params: (), ret, throws})`: the one encoding of a result and an exception), and yields
`{type, ref, mut, resume, result, await, sig}`:
- `type` is the owned type (destructor.atz) of a boxed coroutine, `ref` and `mut` its borrow types; its under is a
  pointer to the heap block's header `{resume, destroy, result, frame}`: the coroutine's three functions as `ptr(void)`
  function pointers and the address of its frame, which follows the header in the same block (the frame type is
  erased; one allocation per box);
- `resume(d: mut) -> i1` resumes the boxed coroutine once through its stored function (true once complete; it throws
  what the signature throws) and `result(d: mut) -> ret` moves its result out once complete (a trap otherwise, as a
  frame's `result`; nothing for a void signature), both function dependencies;
- `await` is the `await` of the two (llvm's `lawait_t`, the same value a coroutine's own `await` is): its call on a
  dyn resumes it until it completes, suspending the awaiting coroutine after each step, then yields the result and
  throws what the signature throws. On an OWNED dyn (a `box` call's temporary, or a binding's `.move()`) the await
  consumes it: the dyn is bound for the await and dropped as it ends, so this is the awaited call (`co.call(args)`) of
  an erased coroutine, and destroying the awaiter while suspended there destroys the boxed frame first (the glue drops
  the binding). On a borrow (`await(d as dyn.mut)`) the holder keeps the dyn and drops it later;
- `sig` is the signature back.
Dropping a dyn (bound or a temporary) runs the boxed coroutine's `destroy` on its frame (which drops what a suspended
frame holds; a finished or consumed frame needs nothing) and frees the block. A finished coroutine whose result was
never taken does not drop the result (a frame's own semantics: the result is the awaiter's; `await` always takes it).
Errors (the caller's compile errors): a `sig` that is not a function type, or one with parameters.

`coro_dyn.box({dyn, co})` takes a `type` result `dyn` and a coroutine `co` (`llvm.coro_fn`'s or `coro_dep`'s record)
whose declared type has `dyn`'s result and exception (else the caller's compile error, naming both; a `co` whose `init`
is not a coroutine's checked init is one too, naming the type), and yields the boxing function: `box(args)` (the
coroutine's arguments, as its `new` takes them) makes the frame in the caller's function over the coroutine's `init`
(the arguments convert to the parameters as a call's do), allocates the block,
fills the header and moves the frame's bytes into it (a frame never resumed moves as memory, Rust's `Box::pin`), and
yields the owned dyn (destructor.atz's owning constructor: nothing adopts at the call site; the allocator is libc's,
a failed allocation traps). The boxing function is a lifetime function (lifetimes.atz's `call_of`, each parameter an
input): an argument passed as a borrow is lent to the dyn, which holds a loan on the borrowed binding at the
parameter's kind for as long as it lives (bound, moved, carried out of a block), ending when it is dropped or consumed
by an `await`; so the borrowed place cannot be used against that kind, dropped or moved while the dyn is alive, and
the dyn cannot outlive it (a value holding loans only converts to a type holding them: it is not stored or returned
as a plain dyn). This is the only escape a coroutine's borrowed argument has besides the awaited call: the frame's
`new` refuses it, the box bounds it by the dyn.
A function returning a dyn (`fn((args)) -> dyn.type`, a declared function or dependency) is stored as a function
pointer (`llvm.fn_to_ptr` to `ptr(fn_t)`), held in an option, matched and called through `llvm.ptr_to_fn`: a
runtime callback yielding an erased coroutine.
"""

from .. import target_builder as target_builder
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

FILE = "coroutine_dyn_llvm.atz"
# the header of a boxed coroutine's block: the three functions as `ptr(void)` and the frame's address
HEADER_FIELDS = ["resume", "destroy", "result", "frame"]
# what `box` reads of the coroutine record (`coro.co_result_t`) and of the `type` result
BOX_SPEC = (
    "record",
    [
        ("dyn", ("record", [("type", "type"), ("sig", "type")])),
        (
            "co",
            (
                "record",
                [
                    ("frame_t", "type"),
                    ("init", "wrapper"),
                    ("resume", "wrapper"),
                    ("destroy", "wrapper"),
                    ("result", "wrapper"),
                    ("ty", "type"),
                ],
            ),
        ),
    ],
)


def _llvm(builder, name):
    """Host expression: the llvm export `name` in a host function's body."""
    return builder.lower(builder.field(builder.use("llvm"), name))


def _function_parts(builder, bind, type_):
    """Host statements binding `bind` to the parts of the function type `ty_` (`llvm.h_fn_parts`; `bind + "_o"` the
    option)."""
    return [
        builder.let(
            bind + "_o",
            builder.call(_llvm(builder, "h_fn_parts"), builder.record(entry("xx", xx(builder)), entry("ty", type_))),
        ),
        builder.let("__" + bind + "_some", builder.field(builder.use(bind + "_o"), "is_some")),
    ]


def _function_type(builder, parameters, result, throws):
    """Host expression: the llvm function type over the parameter types `params` (host expressions), the result `ret`
    and the exception `throws` (an option of a type)."""
    parameter_list = builder.list_new(eval_type(builder), *parameters)
    return builder.if_else(
        builder.field(throws, "is_some"),
        builder.call(
            _llvm(builder, "h_fn_throws"),
            builder.record(
                entry("parameters", parameter_list),
                entry("ret", result),
                entry("throws", builder.field(throws, "value")),
            ),
        ),
        builder.call(
            _llvm(builder, "host_function"), builder.record(entry("parameters", parameter_list), entry("ret", result))
        ),
    )


def _dependency(builder, name, parameters, function_type, body_):
    """Host expression: the function dependency `name` (a string expression)."""
    return function_dependency(
        builder, _llvm(builder, "host_function_dependency"), name, parameters, function_type, body_
    )


def _through(builder, kit, header, part, function_type):
    """Staged expression: the header `h`'s function `part` (a `ptr(void)`) as the function type `fn_t` (an
    expression at the staged depth) called on the header's frame."""
    return builder.call(
        convert(builder, kit.lower_field("llvm", "pointer_to_function"), kit.field(header, part), function_type),
        kit.field(header, "frame"),
    )


def _type_body(builder):
    """The host body of `coro_dyn.type(sig)`."""
    label = "coro_dyn.type"
    fail = target_builder.fail_return(builder)
    kit = Kit(builder, depth=2)

    def raw(value):
        return target_builder.sys_raw(builder, value, kit.lower_field("destructor", "raw_key"))

    destroy = builder.sequence(
        _through(builder, kit, builder.use("self"), "destroy", kit.lower_use("destroy_fn_t")),
        kit.library_call("heap", "free", kit.cast_to(builder.use("self"), kit.lower_use("type_pointer_void"))),
    )
    resume = builder.sequence(
        builder.let("h", raw(builder.use("d"))),
        builder.return_(_through(builder, kit, builder.use("h"), "resume", kit.host("resume_function_type"))),
    )
    result_value = builder.sequence(
        builder.let("h", raw(builder.use("d"))),
        builder.return_(_through(builder, kit, builder.use("h"), "result", kit.host("result_fn_t"))),
    )
    result_void = builder.sequence(
        builder.let("h", raw(builder.use("d"))),
        _through(builder, kit, builder.use("h"), "result", kit.host("result_fn_t")),
    )
    pointer_void = builder.lower(builder.use("type_pointer_void"))
    return body(
        builder,
        *target_builder.const_type_argument(builder, label, argument(builder, "argument"), "sig"),
        *_function_parts(builder, "fp", builder.use("sig")),
        builder.if_only(
            builder.not_(builder.use("__fp_some")),
            fail(
                builder.concatenate(
                    builder.string(label + ": the signature must be an llvm function type, not "),
                    type_description(builder, builder.use("sig")),
                )
            ),
        ),
        builder.let("fp", builder.field(builder.use("fp_o"), "value")),
        builder.if_only(
            builder.not_(
                builder.equal(builder.field(builder.field(builder.use("fp"), "parameters"), "len"), builder.int_of(0))
            ),
            fail(
                builder.concatenate(
                    builder.string(label + ": the erased signature takes no parameters: "),
                    type_description(builder, builder.use("sig")),
                )
            ),
        ),
        builder.let("ret", builder.field(builder.use("fp"), "ret")),
        builder.let("throws", builder.field(builder.use("fp"), "throws")),
        builder.let("ident", identifier_of(builder, type_description(builder, builder.use("sig")))),
        builder.let(
            "owned_r",
            builder.call(
                builder.lower(builder.field(builder.use("destructor"), "host_type")),
                builder.record(
                    entry("under", builder.lower(builder.use("p_hdr"))), entry("destroy", builder.stage(destroy))
                ),
            ),
        ),
        builder.let("mut", builder.field(builder.use("owned_r"), "mut")),
        builder.let("none_t", builder.option_none(eval_type(builder))),
        builder.let(
            "resume_function_type",
            _function_type(builder, [pointer_void], builder.lower(builder.use("type_i1")), builder.use("throws")),
        ),
        builder.let("result_fn_t", _function_type(builder, [pointer_void], builder.use("ret"), builder.use("none_t"))),
        builder.let(
            "resume_dep",
            _dependency(
                builder,
                builder.concatenate(builder.string("coro_dyn_resume_"), builder.use("ident")),
                ("d",),
                _function_type(
                    builder, [builder.use("mut")], builder.lower(builder.use("type_i1")), builder.use("throws")
                ),
                builder.stage(resume),
            ),
        ),
        builder.let(
            "result_dep",
            _dependency(
                builder,
                builder.concatenate(builder.string("coro_dyn_result_"), builder.use("ident")),
                ("d",),
                _function_type(builder, [builder.use("mut")], builder.use("ret"), builder.use("none_t")),
                builder.if_else(
                    is_equal(builder, xx(builder), builder.use("ret"), builder.lower(builder.use("type_void"))),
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
                    _llvm(builder, "h_await"),
                    builder.record(
                        entry("resume", wrapper_type(builder, builder.use("resume_dep"))),
                        entry("result", wrapper_type(builder, builder.use("result_dep"))),
                    ),
                ),
            ),
        ),
        target_builder.const_result(
            builder,
            ("type", builder.field(builder.use("owned_r"), "type")),
            ("ref", builder.field(builder.use("owned_r"), "ref")),
            ("mut", builder.use("mut")),
            ("resume", builder.use("resume_dep")),
            ("result", builder.use("result_dep")),
            ("await", builder.use("await")),
            ("sig", builder.use("sig")),
        ),
    )


def _caught(builder, label, expr):
    """Host expression: the value of `expr`, a call of a const function serving runtime arguments (it throws its
    errors, `module_must`): they leave the const function as its error result."""
    return builder.module_builder.labeled(
        label,
        builder.module_builder.try_catch_finally(
            builder.sequence(builder.module_builder.return_to(label, expr)),
            (
                "__fe",
                errors_type(builder),
                return_method(
                    builder, builder.eresult_errors(builder.module_builder.types_code_value(), builder.use("__fe"))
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
    """The host body of `coro_dyn.box({dyn, co})`."""
    label = "coro_dyn.box"
    fail = target_builder.fail_return(builder)
    kit = Kit(builder, depth=2)
    use = builder.use
    block_pointer = use("p")

    def header(part):
        return kit.field(block_pointer, "hdr", part)

    def function_pointer(host_name):
        return convert(
            builder,
            kit.lower_field("llvm", "function_to_pointer"),
            kit.host(host_name),
            kit.lower_use("type_pointer_void"),
        )

    box = builder.sequence(
        builder.let(
            "p",
            kit.cast_to(
                target_builder.allocate_or_trap(
                    builder,
                    kit.library_call("heap", "malloc", kit.size_of(kit.host("blk_p"))),
                    kit.lower_field("llvm", "pointer_to_integer"),
                    kit.lower_use("type_isize"),
                    builder.call(kit.lower_field("llvm", "trap"), builder.tuple()),
                ),
                kit.host("blk_p"),
            ),
        ),
        *[kit.set(header(part), function_pointer("co_" + part)) for part in HEADER_FIELDS[:-1]],
        kit.set(
            header("frame"),
            kit.cast_to(
                convert(
                    builder,
                    kit.lower_field("llvm", "address_of"),
                    kit.field(block_pointer, "frame"),
                    kit.host("frame_p"),
                ),
                kit.lower_use("type_pointer_void"),
            ),
        ),
        kit.library_call(
            "heap",
            "memcpy",
            header("frame"),
            kit.cast_to(use("fr"), kit.lower_use("type_pointer_void")),
            kit.size_of(kit.host("frame_p")),
        ),
        builder.return_(kit.cast_to(block_pointer, kit.host("raw"))),
    )

    def field(key, type_):
        return builder.call(
            _llvm(builder, "host_field"), builder.record(entry("key", builder.string(key)), entry("ty", type_))
        )

    def put(map_name, key, code_value):
        return builder.call_method(use(map_name), "put", builder.tuple(key, ok_code_value(builder, code_value)))

    return body(
        builder,
        *target_builder.const_argument(builder, label, argument(builder, "argument"), BOX_SPEC, "__a"),
        builder.let("dyn_t", builder.field(use("__a"), "dyn", "type")),
        builder.let("dyn_sig", builder.field(use("__a"), "dyn", "sig")),
        builder.let("co", builder.field(use("__a"), "co")),
        *_function_parts(builder, "dp", use("dyn_sig")),
        builder.if_only(builder.not_(use("__dp_some")), fail(label + ": dyn is not a coro_dyn.type result")),
        *_function_parts(builder, "cp", builder.field(use("co"), "ty")),
        builder.if_only(
            builder.not_(use("__cp_some")), fail(label + ": co is not a coroutine (its ty is not a function type)")
        ),
        builder.let("dp", builder.field(use("dp_o"), "value")),
        builder.let("cp", builder.field(use("cp_o"), "value")),
        builder.if_only(
            builder.not_(
                and_bool(
                    builder,
                    is_equal(builder, xx(builder), builder.field(use("dp"), "ret"), builder.field(use("cp"), "ret")),
                    target_builder.opt_types_same(
                        builder, xx(builder), builder.field(use("dp"), "throws"), builder.field(use("cp"), "throws")
                    ),
                )
            ),
            fail(
                builder.concatenate(
                    builder.string(label + ": the coroutine's signature "),
                    type_description(builder, builder.field(use("co"), "ty")),
                    builder.string(" does not fit the dyn's "),
                    type_description(builder, use("dyn_sig")),
                )
            ),
        ),
        builder.let(
            "op",
            _caught(
                builder,
                "__op",
                builder.call(builder.lower(builder.field(use("destructor"), "owner_parts")), use("dyn_t")),
            ),
        ),
        builder.let("raw", builder.field(use("op"), "raw")),
        builder.let("frame_type", builder.field(use("co"), "frame_type")),
        builder.let("frame_p", builder.call(_llvm(builder, "h_ptr"), use("frame_type"))),
        builder.let(
            "block_type",
            builder.call(
                _llvm(builder, "h_struct"),
                builder.record(
                    entry("name", builder.string("coro_dyn_blk")),
                    entry(
                        "fields",
                        builder.list_new(
                            builder.lower(builder.field(use("llvm"), "field_type")),
                            field("hdr", builder.lower(use("t_hdr"))),
                            field("frame", use("frame_type")),
                        ),
                    ),
                ),
            ),
        ),
        builder.let("blk_p", builder.call(_llvm(builder, "h_ptr"), use("block_type"))),
        *[builder.let("co_" + part, builder.field(use("co"), part)) for part in HEADER_FIELDS[:-1]],
        builder.let(
            "box_dep",
            _dependency(
                builder,
                builder.concatenate(
                    builder.string("coro_dyn_box_"),
                    identifier_of(builder, type_description(builder, use("frame_type"))),
                ),
                ("fr",),
                _function_type(builder, [use("frame_p")], use("raw"), builder.option_none(eval_type(builder))),
                builder.stage(box),
            ),
        ),
        builder.let("init_t", wrapper_type(builder, builder.field(use("co"), "init"))),
        builder.let(
            "boxer_o",
            builder.call(
                _llvm(builder, "h_coro_box"),
                builder.record(
                    entry("xx", xx(builder)),
                    entry("init", use("init_t")),
                    entry("dep", wrapper_type(builder, use("box_dep"))),
                ),
            ),
        ),
        builder.if_only(
            builder.not_(builder.field(use("boxer_o"), "is_some")),
            fail(
                builder.concatenate(
                    builder.string(label + ": co's init is not a coroutine's checked init: "),
                    type_description(builder, use("init_t")),
                )
            ),
        ),
        builder.let("boxer", lower_wrapper(builder, builder.field(use("boxer_o"), "value"))),
        builder.let(
            "owning",
            builder.call(
                builder.lower(builder.field(use("destructor"), "owning_of")),
                builder.record(entry("own", builder.field(use("op"), "own")), entry("new", use("boxer"))),
            ),
        ),
        # the lifetime function over the owning constructor: each parameter an input at its own level, the result
        # the dyn (holding the borrowed arguments' loans); `call_of`'s argument assembled as constants
        builder.let("inputs", target_builder.parts_new(builder)),
        target_builder.count_let(builder, "ii"),
        builder.foreach(
            builder.field(use("cp"), "parameters"),
            "pt",
            builder.sequence(
                builder.let(
                    "inp",
                    _caught(
                        builder,
                        "__inp",
                        builder.call(
                            builder.lower(builder.field(use("lifetimes"), "input")),
                            builder.record(entry("level", builder.field(use("ii"), "v")), entry("type", use("pt"))),
                        ),
                    ),
                ),
                put(
                    "inputs",
                    target_builder.index_key(builder, builder.field(use("ii"), "v")),
                    _host_code_value(builder, use("inp")),
                ),
                builder.increment(builder.field(use("ii"), "v")),
            ),
        ),
        builder.let("fields", target_builder.parts_new(builder)),
        put("fields", _string_key(builder, "dep"), _host_code_value(builder, use("owning"))),
        put("fields", _string_key(builder, "parameters"), target_builder.record_target(builder, use("inputs"))),
        put("fields", _string_key(builder, "ret"), _host_code_value(builder, use("dyn_t"))),
        builder.let("arg_cv", target_builder.record_target(builder, use("fields"))),
        builder.return_(
            target_builder.const_eval_in(
                builder,
                xx(builder),
                loc(builder),
                builder.stage(builder.call(kit.lower_field("lifetimes", "call_of"), graft(builder, use("arg_cv")))),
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
    top.append(builder.let("d", builder.define()))
    top.append(builder.option_type_let())
    top.append(builder.let("t_hdr", kit.struct_type("coro_dyn_hdr", [(f, "t_pv") for f in HEADER_FIELDS])))
    top.append(builder.let("p_hdr", kit.pointer_type("t_hdr")))
    top.append(builder.let("destroy_fn_t", kit.function_type(["t_pv"], "type_void")))
    const_function(
        builder,
        top,
        "type_b",
        "coro_dyn.type",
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
                ("sig", "type"),
            ],
        ),
        argument_spec="type",
    )
    const_function(
        builder, top, "box_definition", "coro_dyn.box", _box_body(builder), result="wrapper", argument_spec=BOX_SPEC
    )
    top.append(builder.finish(builder.use("d")))
    top.append(
        builder.return_(
            builder.record(
                entry("type", builder.field(builder.use("type_b"), "func")),
                entry("box", builder.field(builder.use("box_definition"), "func")),
            )
        )
    )
    return top
