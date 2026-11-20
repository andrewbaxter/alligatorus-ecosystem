"""The wat target's type bindings for the modules building on it (the WASI apps, the wat tests): what a module
binds at its setup level once it has imported wat-2.0.atz as `wasm`."""


def bind_types(e, out):
    """The primitive types of the wat target bound as `wasm` as `t_<name>`, and the pointers `t_pv`, `t_pu8`,
    `t_pu32` and `t_pu64`."""
    for prim in ["i1", "i8", "i32", "i64", "u8", "u32", "u64", "f32", "f64", "void"]:
        out.append(e.let("t_" + prim, e.fld(e.v("wasm"), prim)))
    for prim in ["void", "u8", "u32", "u64"]:
        out.append(
            e.let(
                "t_p" + ("v" if prim == "void" else prim),
                e.call(e.fld(e.v("wasm"), "ptr"), e.v("t_" + prim)),
            )
        )
