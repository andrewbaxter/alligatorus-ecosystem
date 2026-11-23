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
from ..eco_mb import entry
from ..llvm.kit import Kit
from ..root_mode import APP, platform_let, root_mode_finish
from ..uv import tasks


def module(builder, route):
    kit = Kit(builder)
    top = []
    kit.bind(top)
    top.append(builder.let("ll", builder.call(kit.llvm("new"), builder.tuple())))
    top.append(builder.let("destructor", builder.import_local("destructor", "destructor-sys.atz")))
    top.append(builder.let("main_fn_t", kit.fn_t([], "t_i32")))
    use = builder.use

    def forget(name):
        return tm.sys_forget(builder, use(name), kit.lof("destructor", "forget_key"))

    def i32(number):
        return kit.num(number, "t_i32")

    def import_(name, project, file):
        top.append(builder.let(name, builder.import_local(project, file)))

    def type_of(name, library, element):
        top.append(builder.let(name, builder.call(builder.field(use(library), "type"), element)))

    if route in ["vec", "json"]:
        import_("vec", "vec", "vec-llvm.atz")
    if route in ["box", "option"]:
        import_("box", "box", "box-llvm.atz")
        type_of("bi", "box", use("t_i32"))
    if route == "vec":
        type_of("ints", "vec", use("t_i32"))
        body = [builder.let("x", kit.lib("ints", "new", builder.tuple())), kit.m(use("x"), "push", i32(7)), forget("x")]
    elif route == "box":
        body = [builder.let("x", kit.lib("bi", "new", i32(5))), forget("x")]
    elif route == "shared":
        import_("shared", "shared", "shared-llvm.atz")
        type_of("si", "shared", use("t_i32"))
        body = [builder.let("x", kit.lib("si", "new", i32(5))), forget("x")]
    elif route == "record":
        import_("record", "record", "record-llvm.atz")
        type_of("ri", "record", builder.record(entry("fields", builder.record(entry("n", use("t_i32"))))))
        body = [builder.let("x", kit.lib("ri", "new", builder.record(entry("n", i32(5))))), forget("x")]
    elif route == "option":
        import_("option", "option", "option-llvm.atz")
        import_("values", "values", "values.atz")
        type_of("ob", "option", builder.field(use("bi"), "type"))
        top.append(builder.let("t_ob", builder.field(use("ob"), "type")))
        kit.global_(top, "cell", "t_ob")

        def put(number):
            return kit.lib(
                "values", "elem_put", kit.at(kit.gptr("cell")), kit.some("ob", kit.lib("bi", "new", i32(number)))
            )

        body = [put(1), put(2), builder.let("x", kit.lib("values", "elem_take", kit.at(kit.gptr("cell"))))]
    elif route == "json":
        import_("json", "json", "json-llvm.atz")
        type_of("bytes", "vec", use("t_u8"))
        for function_name in ["new", "null"]:
            top.append(
                builder.let(
                    "jw_" + function_name, builder.field(builder.field(use("json"), "vec_writer"), function_name)
                )
            )
        body = [
            builder.let("x", kit.call("jw_new", kit.lib("bytes", "new", builder.tuple()))),
            kit.call("jw_null", use("x")),
            forget("x"),
        ]
    elif route == "executor":
        tasks.bind_libs(builder, kit, top)
        top.append(builder.let("lose_fn_t", kit.fn_t(["t_i32"], "t_void")))
        io = tasks.Io(builder, kit)
        tasks.coro(
            builder,
            kit,
            top,
            "lose",
            ["n"],
            "lose_fn_t",
            builder.sequence(builder.let("b", io.ex("buf_new", kit.num(16, "t_usize"))), forget("b")),
        )
        body = [
            tasks.spawn(builder, kit, "lose", i32(0)),
            builder.let("left", io.ex("run", builder.tuple())),
            io.ex("teardown", builder.tuple()),
        ]
    elif route == "libc":
        import_("c", "libc", "libc-hosted.atz")
        kit.text(top, "s_dot", ".")
        body = [builder.let("x", kit.lib("c", "realpath", kit.cstr("s_dot"), kit.null("t_pu8")))]
    elif route == "uv":
        tasks.bind_libs(builder, kit, top)
        kit.text(top, "s_host", "127.0.0.1")
        top.append(builder.let("look_fn_t", kit.fn_t(["t_i32"], "t_void")))
        io = tasks.Io(builder, kit)
        tasks.coro(
            builder,
            kit,
            top,
            "look",
            ["n"],
            "look_fn_t",
            builder.sequence(
                builder.let("h", io.text_buf("s_host")),
                builder.let("r", io.resolve(use("h"), kit.num(80, "t_u16"), kit.num(5000, "t_u64"))),
            ),
        )
        body = [tasks.spawn(builder, kit, "look", i32(0)), builder.let("left", io.ex("run", builder.tuple()))]
    else:
        raise AssertionError(route)
    body.append(builder.return_(i32(0)))
    top.append(platform_let(builder))
    top.append(
        builder.let(
            "main",
            builder.call(
                builder.field(use("platform"), "main_fn"),
                builder.record(
                    entry("mod", use("ll")),
                    entry("params", builder.tuple()),
                    entry("ty", use("main_fn_t")),
                    entry("body", builder.stage(builder.sequence(*body))),
                ),
            ),
        )
    )
    top.append(root_mode_finish(APP, builder, use("platform"), use("ll")))
    return top
