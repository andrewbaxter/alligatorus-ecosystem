"""coro-dyn-llvm.atz: an erased, heap-allocated coroutine value on the llvm target, Rust's `Pin<Box<dyn Future<Output
= T>>>`: coroutines of different frame types with the same result and exception are one owned type, awaited through
function pointers.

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

from .. import target_mb as tm
from ..eco_mb import p
from ..memory import destructor, lifetimes
from ..target_mb import (
    a,
    and_b,
    errs_t,
    body,
    const_fn,
    conv,
    func_dep,
    graft,
    ident_of,
    is_equal,
    loc,
    lower_wrap,
    ok_cve,
    ret_m,
    ty,
    ty_desc,
    unwrap_cve_m,
    wrap_type,
    xx,
)
from .kit import Kit

FILE = "coro-dyn-llvm.atz"
# the header of a boxed coroutine's block: the three functions as `ptr(void)` and the frame's address
HDR_FIELDS = ["resume", "destroy", "result", "frame"]
# what `box` reads of the coroutine record (`coro.co_result_t`) and of the `type` result
BOX_SPEC = (
    "rec",
    [
        ("dyn", ("rec", [("type", "type"), ("sig", "type")])),
        (
            "co",
            (
                "rec",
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


def _llvm(e, name):
    """Host expression: the llvm export `name` in a host function's body."""
    return e.lower(e.fld(e.v("llvm"), name))


def _fn_parts(e, bind, ty_):
    """Host statements binding `bind` to the parts of the function type `ty_` (`llvm.h_fn_parts`; `bind + "_o"` the
    option)."""
    return [
        e.let(bind + "_o", e.call(_llvm(e, "h_fn_parts"), e.rec(p("xx", xx(e)), p("ty", ty_)))),
        e.let("__" + bind + "_some", e.fld(e.v(bind + "_o"), "is_some")),
    ]


def _fn_t(e, params, ret, throws):
    """Host expression: the llvm function type over the parameter types `params` (host expressions), the result `ret`
    and the exception `throws` (an option of a type)."""
    plist = e.list_new(ty(e), *params)
    return e.if_else(
        e.fld(throws, "is_some"),
        e.call(
            _llvm(e, "h_fn_throws"),
            e.rec(p("params", plist), p("ret", ret), p("throws", e.fld(throws, "value"))),
        ),
        e.call(_llvm(e, "h_fn"), e.rec(p("params", plist), p("ret", ret))),
    )


def _dep(e, name, params, fn_t, body_):
    """Host expression: the function dependency `name` (a string expression)."""
    return func_dep(e, _llvm(e, "h_func_dep"), name, params, fn_t, body_)


def _through(e, k2, h, part, fn_t):
    """Staged expression: the header `h`'s function `part` (a `ptr(void)`) as the function type `fn_t` (an
    expression at the staged depth) called on the header's frame."""
    return e.call(conv(e, k2.lof("llvm", "ptr_to_fn"), k2.fld(h, part), fn_t), k2.fld(h, "frame"))


def _type_body(e):
    """The host body of `coro_dyn.type(sig)`."""
    label = "coro_dyn.type"
    fail = tm.fail_ret(e)
    k2 = Kit(e, depth=2)

    def raw(d):
        return tm.sys_raw(e, d, k2.lof("destructor", "raw_key"))

    destroy = e.seq(
        _through(e, k2, e.v("self"), "destroy", k2.lo("destroy_fn_t")),
        k2.lib("heap", "free", k2.cast_to(e.v("self"), k2.lo("t_pv"))),
    )
    resume = e.seq(
        e.let("h", raw(e.v("d"))),
        e.ret(_through(e, k2, e.v("h"), "resume", k2.host("resume_fn_t"))),
    )
    result_value = e.seq(
        e.let("h", raw(e.v("d"))),
        e.ret(_through(e, k2, e.v("h"), "result", k2.host("result_fn_t"))),
    )
    result_void = e.seq(e.let("h", raw(e.v("d"))), _through(e, k2, e.v("h"), "result", k2.host("result_fn_t")))
    pv = e.lower(e.v("t_pv"))
    return body(
        e,
        *tm.const_type_arg(e, label, a(e, "argument"), "sig"),
        *_fn_parts(e, "fp", e.v("sig")),
        e.if_only(
            e.not_(e.v("__fp_some")),
            fail(e.cat(e.s(label + ": the signature must be an llvm function type, not "), ty_desc(e, e.v("sig")))),
        ),
        e.let("fp", e.fld(e.v("fp_o"), "value")),
        e.if_only(
            e.not_(e.eq(e.fld(e.fld(e.v("fp"), "params"), "len"), e.int_of(0))),
            fail(e.cat(e.s(label + ": the erased signature takes no parameters: "), ty_desc(e, e.v("sig")))),
        ),
        e.let("ret", e.fld(e.v("fp"), "ret")),
        e.let("throws", e.fld(e.v("fp"), "throws")),
        e.let("ident", ident_of(e, ty_desc(e, e.v("sig")))),
        e.let(
            "owned_r",
            e.call(
                e.lower(e.fld(e.v("destructor"), "h_type")),
                e.rec(p("under", e.lower(e.v("p_hdr"))), p("destroy", e.stage(destroy))),
            ),
        ),
        e.let("mut", e.fld(e.v("owned_r"), "mut")),
        e.let("none_t", e.opt_none(ty(e))),
        e.let("resume_fn_t", _fn_t(e, [pv], e.lower(e.v("t_i1")), e.v("throws"))),
        e.let("result_fn_t", _fn_t(e, [pv], e.v("ret"), e.v("none_t"))),
        e.let(
            "resume_dep",
            _dep(
                e,
                e.cat(e.s("coro_dyn_resume_"), e.v("ident")),
                ("d",),
                _fn_t(e, [e.v("mut")], e.lower(e.v("t_i1")), e.v("throws")),
                e.stage(resume),
            ),
        ),
        e.let(
            "result_dep",
            _dep(
                e,
                e.cat(e.s("coro_dyn_result_"), e.v("ident")),
                ("d",),
                _fn_t(e, [e.v("mut")], e.v("ret"), e.v("none_t")),
                e.if_else(
                    is_equal(e, xx(e), e.v("ret"), e.lower(e.v("t_void"))),
                    e.mb.as_(e.stage(result_void), e.mb.types_expr()),
                    e.mb.as_(e.stage(result_value), e.mb.types_expr()),
                ),
            ),
        ),
        e.let(
            "await",
            lower_wrap(
                e,
                e.call(
                    _llvm(e, "h_await"),
                    e.rec(
                        p("resume", wrap_type(e, e.v("resume_dep"))),
                        p("result", wrap_type(e, e.v("result_dep"))),
                    ),
                ),
            ),
        ),
        tm.const_result(
            e,
            ("type", e.fld(e.v("owned_r"), "type")),
            ("ref", e.fld(e.v("owned_r"), "ref")),
            ("mut", e.v("mut")),
            ("resume", e.v("resume_dep")),
            ("result", e.v("result_dep")),
            ("await", e.v("await")),
            ("sig", e.v("sig")),
        ),
    )


def _caught(e, label, expr):
    """Host expression: the value of `expr`, a call of a const function serving runtime arguments (it throws its
    errors, `module_must`): they leave the const function as its error result."""
    return e.mb.labeled(
        label,
        e.mb.try_catch_finally(
            e.seq(e.mb.return_to(label, expr)),
            ("__fe", errs_t(e), ret_m(e, e.eresult_errs(e.mb.types_cve(), e.v("__fe")))),
            None,
        ),
    )


def _skey(e, name):
    return e.mb.as_(e.s(name), e.mb.types_constkey())


def _host_cve(e, value):
    """Host expression: the constant code value of the host value `value` (errors leave the const function)."""
    return unwrap_cve_m(e, tm.const_eval_in(e, xx(e), loc(e), e.stage(e.lower(value))))


def _box_body(e):
    """The host body of `coro_dyn.box({dyn, co})`."""
    label = "coro_dyn.box"
    fail = tm.fail_ret(e)
    k2 = Kit(e, depth=2)
    v = e.v
    p_ = v("p")

    def hdr(part):
        return k2.fld(p_, "hdr", part)

    def fn_ptr(host_name):
        return conv(e, k2.lof("llvm", "fn_to_ptr"), k2.host(host_name), k2.lo("t_pv"))

    box = e.seq(
        e.let(
            "p",
            k2.cast_to(
                tm.alloc_or_trap(
                    e,
                    k2.lib("heap", "malloc", k2.sizeof(k2.host("blk_p"))),
                    k2.lof("llvm", "ptr_to_int"),
                    k2.lo("t_isize"),
                    e.call(k2.lof("llvm", "trap"), e.tup()),
                ),
                k2.host("blk_p"),
            ),
        ),
        *[k2.set(hdr(part), fn_ptr("co_" + part)) for part in HDR_FIELDS[:-1]],
        k2.set(
            hdr("frame"),
            k2.cast_to(conv(e, k2.lof("llvm", "addr_of"), k2.fld(p_, "frame"), k2.host("frame_p")), k2.lo("t_pv")),
        ),
        k2.lib("heap", "memcpy", hdr("frame"), k2.cast_to(v("fr"), k2.lo("t_pv")), k2.sizeof(k2.host("frame_p"))),
        e.ret(k2.cast_to(p_, k2.host("raw"))),
    )

    def field(key, ty_):
        return e.call(_llvm(e, "h_field"), e.rec(p("key", e.s(key)), p("ty", ty_)))

    def put(map_, key, cv):
        return e.call_m(v(map_), "put", e.tup(key, ok_cve(e, cv)))

    return body(
        e,
        *tm.const_arg(e, label, a(e, "argument"), BOX_SPEC, "__a"),
        e.let("dyn_t", e.fld(v("__a"), "dyn", "type")),
        e.let("dyn_sig", e.fld(v("__a"), "dyn", "sig")),
        e.let("co", e.fld(v("__a"), "co")),
        *_fn_parts(e, "dp", v("dyn_sig")),
        e.if_only(e.not_(v("__dp_some")), fail(label + ": dyn is not a coro_dyn.type result")),
        *_fn_parts(e, "cp", e.fld(v("co"), "ty")),
        e.if_only(e.not_(v("__cp_some")), fail(label + ": co is not a coroutine (its ty is not a function type)")),
        e.let("dp", e.fld(v("dp_o"), "value")),
        e.let("cp", e.fld(v("cp_o"), "value")),
        e.if_only(
            e.not_(
                and_b(
                    e,
                    is_equal(e, xx(e), e.fld(v("dp"), "ret"), e.fld(v("cp"), "ret")),
                    tm.opt_types_same(e, xx(e), e.fld(v("dp"), "throws"), e.fld(v("cp"), "throws")),
                )
            ),
            fail(
                e.cat(
                    e.s(label + ": the coroutine's signature "),
                    ty_desc(e, e.fld(v("co"), "ty")),
                    e.s(" does not fit the dyn's "),
                    ty_desc(e, v("dyn_sig")),
                )
            ),
        ),
        e.let("op", _caught(e, "__op", e.call(e.lower(e.fld(v("destructor"), "owner_parts")), v("dyn_t")))),
        e.let("raw", e.fld(v("op"), "raw")),
        e.let("frame_t", e.fld(v("co"), "frame_t")),
        e.let("frame_p", e.call(_llvm(e, "h_ptr"), v("frame_t"))),
        e.let(
            "blk_t",
            e.call(
                _llvm(e, "h_struct"),
                e.rec(
                    p("name", e.s("coro_dyn_blk")),
                    p(
                        "fields",
                        e.list_new(
                            e.lower(e.fld(v("llvm"), "field_t")),
                            field("hdr", e.lower(v("t_hdr"))),
                            field("frame", v("frame_t")),
                        ),
                    ),
                ),
            ),
        ),
        e.let("blk_p", e.call(_llvm(e, "h_ptr"), v("blk_t"))),
        *[e.let("co_" + part, e.fld(v("co"), part)) for part in HDR_FIELDS[:-1]],
        e.let(
            "box_dep",
            _dep(
                e,
                e.cat(e.s("coro_dyn_box_"), ident_of(e, ty_desc(e, v("frame_t")))),
                ("fr",),
                _fn_t(e, [v("frame_p")], v("raw"), e.opt_none(ty(e))),
                e.stage(box),
            ),
        ),
        e.let("init_t", wrap_type(e, e.fld(v("co"), "init"))),
        e.let(
            "boxer_o",
            e.call(
                _llvm(e, "h_coro_box"),
                e.rec(p("xx", xx(e)), p("init", v("init_t")), p("dep", wrap_type(e, v("box_dep")))),
            ),
        ),
        e.if_only(
            e.not_(e.fld(v("boxer_o"), "is_some")),
            fail(e.cat(e.s(label + ": co's init is not a coroutine's checked init: "), ty_desc(e, v("init_t")))),
        ),
        e.let("boxer", lower_wrap(e, e.fld(v("boxer_o"), "value"))),
        e.let(
            "owning",
            e.call(
                e.lower(e.fld(v("destructor"), "owning_of")),
                e.rec(p("own", e.fld(v("op"), "own")), p("new", v("boxer"))),
            ),
        ),
        # the lifetime function over the owning constructor: each parameter an input at its own level, the result
        # the dyn (holding the borrowed arguments' loans); `call_of`'s argument assembled as constants
        e.let("inputs", tm.parts_new(e)),
        tm.count_let(e, "ii"),
        e.foreach(
            e.fld(v("cp"), "params"),
            "pt",
            e.seq(
                e.let(
                    "inp",
                    _caught(
                        e,
                        "__inp",
                        e.call(
                            e.lower(e.fld(v("lifetimes"), "input")),
                            e.rec(p("level", e.fld(v("ii"), "v")), p("type", v("pt"))),
                        ),
                    ),
                ),
                put("inputs", tm.index_key(e, e.fld(v("ii"), "v")), _host_cve(e, v("inp"))),
                e.incr(e.fld(v("ii"), "v")),
            ),
        ),
        e.let("fields", tm.parts_new(e)),
        put("fields", _skey(e, "dep"), _host_cve(e, v("owning"))),
        put("fields", _skey(e, "params"), tm.record_target(e, v("inputs"))),
        put("fields", _skey(e, "ret"), _host_cve(e, v("dyn_t"))),
        e.let("arg_cv", tm.record_target(e, v("fields"))),
        e.ret(
            tm.const_eval_in(
                e,
                xx(e),
                loc(e),
                e.stage(e.call(k2.lof("lifetimes", "call_of"), graft(e, v("arg_cv")))),
            )
        ),
    )


def module(e):
    k = Kit(e)
    x = []
    k.bind(x)
    x.append(e.let("heap", e.import_local("libc", "libc-core.atz")))
    x.append(e.let("destructor", e.import_local("destructor", destructor.FILE_SYS)))
    x.append(e.let("lifetimes", e.import_local("lifetimes", lifetimes.FILE_SYS)))
    x.append(e.let("d", e.define()))
    x.append(e.option_type_let())
    x.append(e.let("t_hdr", k.struct_t("coro_dyn_hdr", [(f, "t_pv") for f in HDR_FIELDS])))
    x.append(e.let("p_hdr", k.ptr_t("t_hdr")))
    x.append(e.let("destroy_fn_t", k.fn_t(["t_pv"], "t_void")))
    const_fn(
        e,
        x,
        "type_b",
        "coro_dyn.type",
        _type_body(e),
        result=(
            "rec",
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
        arg="type",
    )
    const_fn(e, x, "box_b", "coro_dyn.box", _box_body(e), result="wrapper", arg=BOX_SPEC)
    x.append(e.finish(e.v("d")))
    x.append(e.ret(e.rec(p("type", e.fld(e.v("type_b"), "func")), p("box", e.fld(e.v("box_b"), "func")))))
    return x
