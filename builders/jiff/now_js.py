"""The now area's kit functions (now.py) on the js kit (kit_js.py), over node's facilities: the clock is
`Date.now()` (milliseconds); there is no monotonic clock (jiff's `js` feature has none: its cache never holds); `TZ`
is `process.env.TZ` (node decodes the environment as UTF-8), encoded back to UTF-8; the platform's zone is the name
`new Intl.DateTimeFormat().resolvedOptions().timeZone` (jiff's `wasm_js` `sys::get`: none unless a string); no link
nor file is read (no file system). The cache cell (jiff's `CACHE`) is the realm's global property
`globalThis.jiff_system_cache`, undefined while empty (never set: there is no monotonic clock, so every entry has
expired; memory is managed)."""

from ..eco_mb import entry

# the global holding the cache entry
CACHE_GLOBAL = "globalThis.jiff_system_cache"


def _js(builder, name):
    return builder.field(builder.use("js"), name)


def _fn_t(builder, params, ret):
    return builder.call(_js(builder, "fn"), builder.record(entry("params", builder.tuple(*params)), entry("ret", ret)))


def _global(builder, x, bind, name, ty):
    x.append(
        builder.let(
            bind,
            builder.call(
                _js(builder, "global_fn"), builder.record(entry("name", builder.string(name)), entry("ty", ty))
            ),
        )
    )


def decls(builder, x, js_object):
    """The declarations of node's API the bodies use (after the kit's structs and unions); `js_object` is the kit's
    declared object type (kit_js.py: `(e, x, bind, name, fields, methods)`)."""
    string_or_undefined = builder.call(
        _js(builder, "union"),
        builder.record(entry("string", _js(builder, "string")), entry("undefined", _js(builder, "undefined"))),
    )
    x.append(builder.let("now_string_or_undefined", string_or_undefined))
    _global(builder, x, "now_date_now", "Date.now", _fn_t(builder, [], _js(builder, "number")))
    js_object(builder, x, "now_env_t", "NodeJS_ProcessEnv", [entry("TZ", builder.use("now_string_or_undefined"))], [])
    _global(builder, x, "now_env", "process.env", builder.use("now_env_t"))
    js_object(
        builder,
        x,
        "now_resolved_t",
        "ResolvedDateTimeFormatOptions",
        [entry("timeZone", builder.use("now_string_or_undefined"))],
        [],
    )
    js_object(
        builder,
        x,
        "now_dtf_t",
        "Intl_DateTimeFormat",
        [],
        [entry("resolvedOptions", _fn_t(builder, [], builder.use("now_resolved_t")))],
    )
    ctor = builder.call(
        _js(builder, "ctor"), builder.record(entry("params", builder.tuple()), entry("ret", builder.use("now_dtf_t")))
    )
    _global(builder, x, "now_dtf_new", "Intl.DateTimeFormat", ctor)
    cache_t = builder.call(
        _js(builder, "union"),
        builder.record(entry("set", builder.use("s_system_cache")), entry("undefined", _js(builder, "undefined"))),
    )
    x.append(builder.let("now_cache_t", cache_t))
    _global(builder, x, "now_cache", CACHE_GLOBAL, builder.use("now_cache_t"))


def bodies(builder, body):
    """{kit function name: thunk of its body statements}."""
    v = builder.use

    def lo(name):
        return builder.lower(v(name))

    def union(name, variant, payload=None):
        u = body.union(name)
        return builder.module_builder.as_(
            builder.call(builder.field(u, variant), builder.tuple() if payload is None else payload),
            builder.field(u, "type"),
        )

    def some(ty, value):
        return builder.call(builder.field(body.option(ty), "some"), value)

    def none(ty):
        return builder.call(builder.field(body.option(ty), "none"), builder.tuple())

    def encode(s):
        return builder.call_method(builder.call(lo("enc_new"), builder.tuple()), "encode", s)

    def clock():
        return [
            builder.return_(
                union("n_system_clock_reading", "millis", builder.call(lo("now_date_now"), builder.tuple()))
            )
        ]

    def env_tz():
        tz = builder.match_of(
            builder.field(lo("now_env"), "TZ"),
            "tz",
            None,
            ("string", union("n_system_env_reading", "value", encode(v("tz")))),
            ("undefined", union("n_system_env_reading", "unset")),
        )
        return [builder.return_(tz)]

    def zone_default():
        options = builder.call_method(
            builder.call(lo("now_dtf_new"), builder.tuple()), "resolvedOptions", builder.tuple()
        )
        name = builder.match_of(
            builder.field(options, "timeZone"),
            "name",
            None,
            ("string", union("n_system_zone_default_kind", "name", encode(v("name")))),
            ("undefined", union("n_system_zone_default_kind", "none")),
        )
        return [builder.return_(name)]

    def held():
        """The cell's entry as an option."""
        return builder.match_of(
            lo("now_cache"),
            "held",
            None,
            ("set", some("system_cache", v("held"))),
            ("undefined", none("system_cache")),
        )

    def empty():
        """The cell's `undefined`."""
        undefined = builder.module_builder.as_(builder.tuple(), builder.lower(builder.field(v("js"), "undefined")))
        return builder.module_builder.as_(undefined, lo("now_cache_t"))

    def cache_take():
        return [
            builder.let("old", held()),
            builder.module_builder.set(lo("now_cache"), empty()),
            builder.return_(v("old")),
        ]

    def cache_replace():
        return [
            builder.let("old", held()),
            builder.module_builder.set(lo("now_cache"), builder.module_builder.as_(v("entry"), lo("now_cache_t"))),
            builder.return_(v("old")),
        ]

    return {
        "system_clock": clock,
        "system_monotonic": lambda: [builder.return_(none("system_clock_reading"))],
        "system_env_tz": env_tz,
        "system_zone_default": zone_default,
        "system_read_link": lambda: [builder.return_(none("bytes_buf"))],
        "system_read_file": lambda: [builder.return_(none("bytes_buf"))],
        "system_cache_take": cache_take,
        "system_cache_replace": cache_replace,
    }
