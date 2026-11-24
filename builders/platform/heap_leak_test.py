"""heap-leak-test-<route>.atz: the leaking controls of platform-linux-heapcheck.atz's heap balance check, one per route
a library allocates through (registry.py `HEAP_LEAK_ROUTES`). Each app makes one value of its route and loses it, so one
or more of the library's blocks stay live past `main`, and the check must end the run with status 86 (tests/platform).
Nothing reads a lost block: an optimizer that knows the heap functions deletes such an allocation, and the check would
see nothing.

- `vec`: an i32 vec (vec-llvm.atz) with an element pushed (its buffer), forgotten (destructor-sys's `forget`);
- `box`: a box of an i32 (box-llvm.atz), forgotten;
- `shared`: a shared i32 (shared-llvm.atz, the count beside the value), forgotten;
- `record`: a heap record `{n: i32}` (record-llvm.atz), forgotten;
- `option`: a zeroed static place of an option of a box (option-llvm.atz) given a value twice through values.atz's
  `elem_put` (which takes the place as empty), then taken out once: the first payload is overwritten, never dropped;
- `json`: a json writer into a byte vec (json-llvm.atz's `vec_writer`, a record owning the vec) with a piece written,
  forgotten;
- `executor`: a spawned coroutine task (executor-uv.atz) making a buffer (`buf_new`) and forgetting it, the executor
  run to completion and torn down;
- `libc`: a path resolved by glibc into a block it allocates (`realpath(".", NULL)`: a shared library's allocation,
  counted through the executable's `malloc`), never freed;
- `uv`: a name resolved on libuv's thread pool (`ex.resolve`, its address list dropped), the executor run to
  completion but not torn down: what libuv keeps until `ex.teardown` (its thread pool) stays live."""

from .. import target_mb as tm
from ..eco_mb import p
from ..llvm.kit import Kit
from ..root_mode import APP, platform_let, root_mode_finish
from ..uv import tasks


def module(e, route):
    k = Kit(e)
    top = []
    k.bind(top)
    top.append(e.let("ll", e.call(k.llvm("new"), e.tup())))
    top.append(e.let("destructor", e.import_local("destructor", "destructor-sys.atz")))
    top.append(e.let("main_fn_t", k.fn_t([], "t_i32")))
    v = e.v

    def forget(name):
        return tm.sys_forget(e, v(name), k.lof("destructor", "forget_key"))

    def i32(n):
        return k.num(n, "t_i32")

    def import_(name, project, file):
        top.append(e.let(name, e.import_local(project, file)))

    def type_of(name, lib, elem):
        top.append(e.let(name, e.call(e.fld(v(lib), "type"), elem)))

    if route in ["vec", "json"]:
        import_("vec", "vec", "vec-llvm.atz")
    if route in ["box", "option"]:
        import_("box", "box", "box-llvm.atz")
        type_of("bi", "box", v("t_i32"))
    if route == "vec":
        type_of("ints", "vec", v("t_i32"))
        body = [e.let("x", k.lib("ints", "new", e.tup())), k.m(v("x"), "push", i32(7)), forget("x")]
    elif route == "box":
        body = [e.let("x", k.lib("bi", "new", i32(5))), forget("x")]
    elif route == "shared":
        import_("shared", "shared", "shared-llvm.atz")
        type_of("si", "shared", v("t_i32"))
        body = [e.let("x", k.lib("si", "new", i32(5))), forget("x")]
    elif route == "record":
        import_("record", "record", "record-llvm.atz")
        type_of("ri", "record", e.rec(p("fields", e.rec(p("n", v("t_i32"))))))
        body = [e.let("x", k.lib("ri", "new", e.rec(p("n", i32(5))))), forget("x")]
    elif route == "option":
        import_("option", "option", "option-llvm.atz")
        import_("values", "values", "values.atz")
        type_of("ob", "option", e.fld(v("bi"), "type"))
        top.append(e.let("t_ob", e.fld(v("ob"), "type")))
        k.global_(top, "cell", "t_ob")

        def put(n):
            return k.lib("values", "elem_put", k.at(k.gptr("cell")), k.some("ob", k.lib("bi", "new", i32(n))))

        body = [put(1), put(2), e.let("x", k.lib("values", "elem_take", k.at(k.gptr("cell"))))]
    elif route == "json":
        import_("json", "json", "json-llvm.atz")
        type_of("bytes", "vec", v("t_u8"))
        for f in ["new", "null"]:
            top.append(e.let("jw_" + f, e.fld(e.fld(v("json"), "vec_writer"), f)))
        body = [e.let("x", k.call("jw_new", k.lib("bytes", "new", e.tup()))), k.call("jw_null", v("x")), forget("x")]
    elif route == "executor":
        tasks.bind_libs(e, k, top)
        top.append(e.let("t_loop", e.fld(e.v("ex"), "loop")))
        top.append(e.let("lose_fn_t", k.fn_t(["t_loop", "t_i32"], "t_void")))
        io = tasks.Io(e, k)
        tasks.coro(
            e,
            k,
            top,
            "lose",
            ["l", "n"],
            "lose_fn_t",
            e.seq(e.let("b", io.ex("buf_new", k.num(16, "t_usize"))), forget("b")),
        )
        # (the group is torn down when `g` drops at the end of `main`)
        body = [
            e.let("g", io.ex("group", i32(1))),
            e.let("l0", io.ex("loop_at", v("g"), i32(0))),
            tasks.spawn(e, k, "lose", v("l0"), io.ex("loop_clone", v("l0")), i32(0)),
            e.let("left", io.ex("run", v("g"))),
        ]
    elif route == "libc":
        import_("c", "libc", "libc-hosted.atz")
        k.text(top, "s_dot", ".")
        body = [e.let("x", k.lib("c", "realpath", k.cstr("s_dot"), k.null("t_pu8")))]
    elif route == "uv":
        tasks.bind_libs(e, k, top)
        k.text(top, "s_host", "127.0.0.1")
        top.append(e.let("t_loop", e.fld(e.v("ex"), "loop")))
        top.append(e.let("look_fn_t", k.fn_t(["t_loop", "t_i32"], "t_void")))
        io = tasks.Io(e, k)
        tasks.coro(
            e,
            k,
            top,
            "look",
            ["l", "n"],
            "look_fn_t",
            e.seq(
                e.let("h", io.text_buf("s_host")),
                e.let("r", io.resolve(v("h"), k.num(80, "t_u16"), k.num(5000, "t_u64"))),
            ),
        )
        # the group forgotten: what libuv keeps until a teardown stays live (the route's leak)
        body = [
            e.let("g", io.ex("group", i32(1))),
            e.let("l0", io.ex("loop_at", v("g"), i32(0))),
            tasks.spawn(e, k, "look", v("l0"), io.ex("loop_clone", v("l0")), i32(0)),
            e.let("left", io.ex("run", v("g"))),
            forget("g"),
        ]
    else:
        raise AssertionError(route)
    body.append(e.ret(i32(0)))
    top.append(platform_let(e))
    top.append(
        e.let(
            "main",
            e.call(
                e.fld(v("platform"), "main_fn"),
                e.rec(
                    p("mod", v("ll")),
                    p("params", e.tup()),
                    p("ty", v("main_fn_t")),
                    p("body", e.stage(e.seq(*body))),
                ),
            ),
        )
    )
    top.append(root_mode_finish(APP, e, v("platform"), v("ll")))
    return top
