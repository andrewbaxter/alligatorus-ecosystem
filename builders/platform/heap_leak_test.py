"""heap-leak-test-<route>.atz: the leaking controls of platform_linux_heap_check.atz's heap balance check, one per route
a library allocates through (registry.py `HEAP_LEAK_ROUTES`). Each app makes one value of its route and loses it, so one
or more of the library's blocks stay live past `main`, and the check must end the run with status 86 (tests/platform).
Nothing reads a lost block: an optimizer that knows the heap functions deletes such an allocation, and the check would
see nothing.

- `vec`: an i32 vec (vec_llvm.atz) with an element pushed (its buffer), forgotten (destructor_sys's `forget`);
- `box`: a box of an i32 (box_llvm.atz), forgotten;
- `shared`: a shared i32 (shared_llvm.atz, the count beside the value), forgotten;
- `record`: a heap record `{number: i32}` (record_llvm.atz), forgotten;
- `option`: a zeroed static place of an option of a box (option_llvm.atz) given a value twice through values.atz's
  `element_put` (which takes the place as empty), then taken out once: the first payload is overwritten, never dropped;
- `json`: a json writer into a byte vec (json_llvm.atz's `vec_writer`, a record owning the vec) with a piece written,
  forgotten;
- `executor`: a spawned coroutine task (executor_uv.atz) making a buffer (`buffer_new`) and forgetting it, the executor
  run to completion and torn down;
- `libc`: a path resolved by glibc into a block it allocates (`realpath(".", NULL)`: a shared library's allocation,
  counted through the executable's `malloc`), never freed;
- `uv`: a name resolved on libuv's thread pool (`executor.resolve`, its address list dropped), the executor run to
  completion but not torn down: what libuv keeps until `executor.teardown` (its thread pool) stays live."""

from .. import target_builder
from ..source_builder import entry
from ..llvm.kit import Kit
from ..root_mode import APP, platform_let, root_mode_finish
from ..uv import tasks


def module(builder, route):
    kit = Kit(builder)
    top = []
    kit.bind(top)
    top.append(builder.let("llvm_module", builder.call(kit.llvm("new"), builder.tuple())))
    top.append(builder.let("destructor", builder.import_local("destructor", "destructor_sys.atz")))
    top.append(builder.let("main_function_type", kit.function_type([], "type_i32")))
    use = builder.use

    def forget(name):
        return target_builder.sys_forget(builder, use(name), kit.lower_field("destructor", "forget_key"))

    def i32(number):
        return kit.number(number, "type_i32")

    def import_(name, project, file):
        top.append(builder.let(name, builder.import_local(project, file)))

    def type_of(name, library, element):
        top.append(builder.let(name, builder.call(builder.field(use(library), "type"), element)))

    if route in ["vec", "json"]:
        import_("vec", "vec", "vec_llvm.atz")
    if route in ["box", "option"]:
        import_("box", "box", "box_llvm.atz")
        type_of("box_i32", "box", use("type_i32"))
    if route == "vec":
        type_of("ints", "vec", use("type_i32"))
        body = [
            builder.let("lost", kit.library_call("ints", "new", builder.tuple())),
            kit.call_method(use("lost"), "push", i32(7)),
            forget("lost"),
        ]
    elif route == "box":
        body = [builder.let("lost", kit.library_call("box_i32", "new", i32(5))), forget("lost")]
    elif route == "shared":
        import_("shared", "shared", "shared_llvm.atz")
        type_of("shared_i32", "shared", use("type_i32"))
        body = [builder.let("lost", kit.library_call("shared_i32", "new", i32(5))), forget("lost")]
    elif route == "record":
        import_("record", "record", "record_llvm.atz")
        type_of(
            "record_i32", "record", builder.record(entry("fields", builder.record(entry("number", use("type_i32")))))
        )
        body = [
            builder.let("lost", kit.library_call("record_i32", "new", builder.record(entry("number", i32(5))))),
            forget("lost"),
        ]
    elif route == "option":
        import_("option", "option", "option_llvm.atz")
        import_("values", "values", "values.atz")
        type_of("option_box", "option", builder.field(use("box_i32"), "type"))
        top.append(builder.let("option_box_type", builder.field(use("option_box"), "type")))
        kit.global_zeroed(top, "cell", "option_box_type")

        def put(number):
            return kit.library_call(
                "values",
                "element_put",
                kit.at(kit.global_pointer("cell")),
                kit.some("option_box", kit.library_call("box_i32", "new", i32(number))),
            )

        body = [
            put(1),
            put(2),
            builder.let("lost", kit.library_call("values", "element_take", kit.at(kit.global_pointer("cell")))),
        ]
    elif route == "json":
        import_("json", "json", "json_llvm.atz")
        type_of("bytes", "vec", use("type_u8"))
        for function_name in ["new", "null"]:
            top.append(
                builder.let(
                    "json_writer_" + function_name,
                    builder.field(builder.field(use("json"), "vec_writer"), function_name),
                )
            )
        body = [
            builder.let("lost", kit.call("json_writer_new", kit.library_call("bytes", "new", builder.tuple()))),
            kit.call("json_writer_null", use("lost")),
            forget("lost"),
        ]
    elif route == "executor":
        tasks.bind_libraries(builder, kit, top)
        top.append(builder.let("type_loop", builder.field(builder.use("executor"), "loop")))
        top.append(builder.let("lose_function_type", kit.function_type(["type_loop", "type_i32"], "type_void")))
        io = tasks.Io(builder, kit)
        tasks.coroutine(
            builder,
            kit,
            top,
            "lose",
            ["loop", "argument"],
            "lose_function_type",
            builder.sequence(
                builder.let("buffer", io.executor_call("buffer_new", kit.number(16, "type_usize"))), forget("buffer")
            ),
        )
        # (the group is torn down when `group` drops at the end of `main`)
        body = [
            builder.let("group", io.executor_call("group", i32(1))),
            builder.let("loop", io.executor_call("loop_at", use("group"), i32(0))),
            tasks.spawn(builder, kit, "lose", use("loop"), io.executor_call("loop_clone", use("loop")), i32(0)),
            builder.let("left", io.executor_call("run", use("group"))),
        ]
    elif route == "libc":
        import_("libc", "libc", "libc_hosted.atz")
        kit.text(top, "dot_text", ".")
        body = [
            builder.let(
                "lost", kit.library_call("libc", "realpath", kit.c_string("dot_text"), kit.null("type_pointer_u8"))
            )
        ]
    elif route == "uv":
        tasks.bind_libraries(builder, kit, top)
        kit.text(top, "host_text", "127.0.0.1")
        top.append(builder.let("type_loop", builder.field(builder.use("executor"), "loop")))
        top.append(builder.let("look_function_type", kit.function_type(["type_loop", "type_i32"], "type_void")))
        io = tasks.Io(builder, kit)
        tasks.coroutine(
            builder,
            kit,
            top,
            "look",
            ["loop", "argument"],
            "look_function_type",
            builder.sequence(
                builder.let("host_buffer", io.text_buffer("host_text")),
                builder.let(
                    "resolved", io.resolve(use("host_buffer"), kit.number(80, "type_u16"), kit.number(5000, "type_u64"))
                ),
            ),
        )
        # the group forgotten: what libuv keeps until a teardown stays live (the route's leak)
        body = [
            builder.let("group", io.executor_call("group", i32(1))),
            builder.let("loop", io.executor_call("loop_at", use("group"), i32(0))),
            tasks.spawn(builder, kit, "look", use("loop"), io.executor_call("loop_clone", use("loop")), i32(0)),
            builder.let("left", io.executor_call("run", use("group"))),
            forget("group"),
        ]
    else:
        raise AssertionError(route)
    body.append(builder.return_(i32(0)))
    top.append(platform_let(builder))
    top.append(
        builder.let(
            "main",
            builder.call(
                builder.field(use("platform"), "main_function"),
                builder.record(
                    entry("module", use("llvm_module")),
                    entry("parameters", builder.tuple()),
                    entry("type", use("main_function_type")),
                    entry("body", builder.stage(builder.sequence(*body))),
                ),
            ),
        )
    )
    top.append(root_mode_finish(APP, builder, use("platform"), use("llvm_module")))
    return top
