"""The now area's kit functions (now.py) on the js kit (kit_js.py), over node's facilities: the clock is
`Date.now()` (milliseconds); there is no monotonic clock (jiff's `js` feature has none: its cache never holds); `TZ`
is `process.env.TZ` (node decodes the environment as UTF-8), encoded back to UTF-8; the platform's zone is the name
`new Intl.DateTimeFormat().resolvedOptions().timeZone` (jiff's `wasm_js` `sys::get`: none unless a string); no link
nor file is read (no file system). The cache cell (jiff's `CACHE`) is the realm's global property
`globalThis.jiff_system_cache`, undefined while empty (never set: there is no monotonic clock, so every entry has
expired; memory is managed)."""

from ..source_builder import entry

# the global holding the cache entry
CACHE_GLOBAL = "globalThis.jiff_system_cache"


def _js(builder, name):
    return builder.field(builder.use("js"), name)


def _function_type(builder, parameters, return_type):
    return builder.call(
        _js(builder, "function"),
        builder.record(entry("parameters", builder.tuple(*parameters)), entry("return_type", return_type)),
    )


def _global(builder, statements, bind, name, type_):
    statements.append(
        builder.let(
            bind,
            builder.call(
                _js(builder, "global_function"),
                builder.record(entry("name", builder.string(name)), entry("type", type_)),
            ),
        )
    )


def declarations(builder, statements, js_object):
    """The declarations of node's API the bodies use (after the kit's structs and unions); `js_object` is the kit's
    declared object type (kit_js.py: `(builder, statements, bind, name, fields, methods)`)."""
    string_or_undefined = builder.call(
        _js(builder, "union"),
        builder.record(entry("string", _js(builder, "string")), entry("undefined", _js(builder, "undefined"))),
    )
    statements.append(builder.let("now_string_or_undefined", string_or_undefined))
    _global(builder, statements, "now_date_now", "Date.now", _function_type(builder, [], _js(builder, "number")))
    js_object(
        builder,
        statements,
        "now_environment_type",
        "NodeJS_ProcessEnv",
        [entry("TZ", builder.use("now_string_or_undefined"))],
        [],
    )
    _global(builder, statements, "now_environment", "process.env", builder.use("now_environment_type"))
    js_object(
        builder,
        statements,
        "now_resolved_options_type",
        "ResolvedDateTimeFormatOptions",
        [entry("timeZone", builder.use("now_string_or_undefined"))],
        [],
    )
    js_object(
        builder,
        statements,
        "now_date_time_format_type",
        "Intl_DateTimeFormat",
        [],
        [entry("resolvedOptions", _function_type(builder, [], builder.use("now_resolved_options_type")))],
    )
    constructor = builder.call(
        _js(builder, "constructor"),
        builder.record(
            entry("parameters", builder.tuple()), entry("return_type", builder.use("now_date_time_format_type"))
        ),
    )
    _global(builder, statements, "now_date_time_format_new", "Intl.DateTimeFormat", constructor)
    cache_type = builder.call(
        _js(builder, "union"),
        builder.record(entry("set", builder.use("struct_system_cache")), entry("undefined", _js(builder, "undefined"))),
    )
    statements.append(builder.let("now_cache_type", cache_type))
    _global(builder, statements, "now_cache", CACHE_GLOBAL, builder.use("now_cache_type"))


def bodies(builder, body):
    """{kit function name: thunk of its body statements}."""
    use = builder.use

    def lower_use(name):
        return builder.lower(use(name))

    def union(name, variant, payload=None):
        union_value = body.union(name)
        return builder.module_builder.as_(
            builder.call(builder.field(union_value, variant), builder.tuple() if payload is None else payload),
            builder.field(union_value, "type"),
        )

    def some(type_, value):
        return builder.call(builder.field(body.option(type_), "some"), value)

    def none(type_):
        return builder.call(builder.field(body.option(type_), "none"), builder.tuple())

    def encode(string):
        return builder.call_method(builder.call(lower_use("encoder_new"), builder.tuple()), "encode", string)

    def clock():
        return [
            builder.return_(
                union("enum_system_clock_reading", "millis", builder.call(lower_use("now_date_now"), builder.tuple()))
            )
        ]

    def environment_time_zone():
        tz = builder.match_of(
            builder.field(lower_use("now_environment"), "TZ"),
            "tz",
            None,
            ("string", union("enum_system_env_reading", "value", encode(use("tz")))),
            ("undefined", union("enum_system_env_reading", "unset")),
        )
        return [builder.return_(tz)]

    def zone_default():
        options = builder.call_method(
            builder.call(lower_use("now_date_time_format_new"), builder.tuple()), "resolvedOptions", builder.tuple()
        )
        name = builder.match_of(
            builder.field(options, "timeZone"),
            "name",
            None,
            ("string", union("enum_system_zone_default_kind", "name", encode(use("name")))),
            ("undefined", union("enum_system_zone_default_kind", "none")),
        )
        return [builder.return_(name)]

    def held():
        """The cell's entry as an option."""
        return builder.match_of(
            lower_use("now_cache"),
            "held",
            None,
            ("set", some("system_cache", use("held"))),
            ("undefined", none("system_cache")),
        )

    def empty():
        """The cell's `undefined`."""
        undefined = builder.module_builder.as_(builder.tuple(), builder.lower(builder.field(use("js"), "undefined")))
        return builder.module_builder.as_(undefined, lower_use("now_cache_type"))

    def cache_take():
        return [
            builder.let("old", held()),
            builder.module_builder.set(lower_use("now_cache"), empty()),
            builder.return_(use("old")),
        ]

    def cache_replace():
        return [
            builder.let("old", held()),
            builder.module_builder.set(
                lower_use("now_cache"), builder.module_builder.as_(use("entry"), lower_use("now_cache_type"))
            ),
            builder.return_(use("old")),
        ]

    return {
        "system_clock": clock,
        "system_monotonic": lambda: [builder.return_(none("system_clock_reading"))],
        "system_env_tz": environment_time_zone,
        "system_zone_default": zone_default,
        "system_read_link": lambda: [builder.return_(none("bytes_buffer"))],
        "system_read_file": lambda: [builder.return_(none("bytes_buffer"))],
        "system_cache_take": cache_take,
        "system_cache_replace": cache_replace,
    }
