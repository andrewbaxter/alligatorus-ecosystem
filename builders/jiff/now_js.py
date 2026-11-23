"""The now area's kit functions (now.py) on the js kit (kit_js.py), over node's facilities: the clock is
`Date.now()` (milliseconds); there is no monotonic clock (jiff's `js` feature has none: its cache never holds); `TZ`
is `process.env.TZ` (node decodes the environment as UTF-8), encoded back to UTF-8; the platform's zone is the name
`new Intl.DateTimeFormat().resolvedOptions().timeZone` (jiff's `wasm_js` `sys::get`: none unless a string); no link
nor file is read (no file system). The cache cell (jiff's `CACHE`) is the realm's global property
`globalThis.jiff_system_cache`, undefined while empty (never set: there is no monotonic clock, so every entry has
expired; memory is managed)."""

from ..eco_mb import p

# the global holding the cache entry
CACHE_GLOBAL = "globalThis.jiff_system_cache"


def _js(e, name):
    return e.fld(e.v("js"), name)


def _fn_t(e, params, ret):
    return e.call(_js(e, "fn"), e.rec(p("params", e.tup(*params)), p("ret", ret)))


def _global(e, x, bind, name, ty):
    x.append(e.let(bind, e.call(_js(e, "global_fn"), e.rec(p("name", e.s(name)), p("ty", ty)))))


def decls(e, x, js_object):
    """The declarations of node's API the bodies use (after the kit's structs and unions); `js_object` is the kit's
    declared object type (kit_js.py: `(e, x, bind, name, fields, methods)`)."""
    string_or_undefined = e.call(
        _js(e, "union"), e.rec(p("string", _js(e, "string")), p("undefined", _js(e, "undefined")))
    )
    x.append(e.let("now_string_or_undefined", string_or_undefined))
    _global(e, x, "now_date_now", "Date.now", _fn_t(e, [], _js(e, "number")))
    js_object(e, x, "now_env_t", "NodeJS_ProcessEnv", [p("TZ", e.v("now_string_or_undefined"))], [])
    _global(e, x, "now_env", "process.env", e.v("now_env_t"))
    js_object(
        e, x, "now_resolved_t", "ResolvedDateTimeFormatOptions", [p("timeZone", e.v("now_string_or_undefined"))], []
    )
    js_object(e, x, "now_dtf_t", "Intl_DateTimeFormat", [], [p("resolvedOptions", _fn_t(e, [], e.v("now_resolved_t")))])
    ctor = e.call(_js(e, "ctor"), e.rec(p("params", e.tup()), p("ret", e.v("now_dtf_t"))))
    _global(e, x, "now_dtf_new", "Intl.DateTimeFormat", ctor)
    cache_t = e.call(_js(e, "union"), e.rec(p("set", e.v("s_system_cache")), p("undefined", _js(e, "undefined"))))
    x.append(e.let("now_cache_t", cache_t))
    _global(e, x, "now_cache", CACHE_GLOBAL, e.v("now_cache_t"))


def bodies(e, body):
    """{kit function name: thunk of its body statements}."""
    v = e.v

    def lo(name):
        return e.lower(v(name))

    def union(name, variant, payload=None):
        u = body.union(name)
        return e.mb.as_(e.call(e.fld(u, variant), e.tup() if payload is None else payload), e.fld(u, "type"))

    def some(ty, value):
        return e.call(e.fld(body.option(ty), "some"), value)

    def none(ty):
        return e.call(e.fld(body.option(ty), "none"), e.tup())

    def encode(s):
        return e.call_m(e.call(lo("enc_new"), e.tup()), "encode", s)

    def clock():
        return [e.ret(union("n_system_clock_reading", "millis", e.call(lo("now_date_now"), e.tup())))]

    def env_tz():
        tz = e.match_of(
            e.fld(lo("now_env"), "TZ"),
            "tz",
            None,
            ("string", union("n_system_env_reading", "value", encode(v("tz")))),
            ("undefined", union("n_system_env_reading", "unset")),
        )
        return [e.ret(tz)]

    def zone_default():
        options = e.call_m(e.call(lo("now_dtf_new"), e.tup()), "resolvedOptions", e.tup())
        name = e.match_of(
            e.fld(options, "timeZone"),
            "name",
            None,
            ("string", union("n_system_zone_default_kind", "name", encode(v("name")))),
            ("undefined", union("n_system_zone_default_kind", "none")),
        )
        return [e.ret(name)]

    def held():
        """The cell's entry as an option."""
        return e.match_of(
            lo("now_cache"),
            "held",
            None,
            ("set", some("system_cache", v("held"))),
            ("undefined", none("system_cache")),
        )

    def empty():
        """The cell's `undefined`."""
        undefined = e.mb.as_(e.tup(), e.lower(e.fld(v("js"), "undefined")))
        return e.mb.as_(undefined, lo("now_cache_t"))

    def cache_take():
        return [e.let("old", held()), e.mb.set(lo("now_cache"), empty()), e.ret(v("old"))]

    def cache_replace():
        return [
            e.let("old", held()),
            e.mb.set(lo("now_cache"), e.mb.as_(v("entry"), lo("now_cache_t"))),
            e.ret(v("old")),
        ]

    return {
        "system_clock": clock,
        "system_monotonic": lambda: [e.ret(none("system_clock_reading"))],
        "system_env_tz": env_tz,
        "system_zone_default": zone_default,
        "system_read_link": lambda: [e.ret(none("bytes_buf"))],
        "system_read_file": lambda: [e.ret(none("bytes_buf"))],
        "system_cache_take": cache_take,
        "system_cache_replace": cache_replace,
    }
