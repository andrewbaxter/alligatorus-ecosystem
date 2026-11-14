"""postgres-proto.atz: the PostgreSQL frontend/backend protocol (version 3.0) as an inarybay.atz schema over a
themodel.atz model, generated for the llvm target (inarybay-llvm.atz): the constant function `setup(())` builds the
model, the schema, the graph (themodel-llvm) and the codec (inarybay-llvm) in its body and yields them with the
types, as constants: `{graph, codec, types, variants, lists}` (`types` the llvm type of each model type by name,
`variants` each union's variant handles as `<Union>_<variant>`, `lists` the vecinfos `fields`, `error_fields` and
`rows` of `list(Field)`, `list(ErrorField)` and `list(DataRow)`: what postgres.atz's results and errors hold).

Every message but the startup is a type byte and a big endian i32 length counting itself and the body; the schema
has one top-level scope per message *body* (its prefix the message's name), so a client frames: it reads the five
header bytes (`header`: `Header{type, len}`), then `len - 4` body bytes, and hands those to the body's reader; it
writes a body and prepends the header. Strings are NUL-terminated UTF-8 (the terminator consumed, not part of the
value); ints are big endian.

Backend bodies (the type byte in parentheses):
- `authentication` (R): `Authentication`, a union on the i32 code: `ok` (0), `cleartext_password` (3),
  `md5_password` (5, `Md5Password{salt: bytes}`, 4 bytes), `other` for any other code (`AuthenticationOther{code,
  data: bytes}`, the rest of the body);
- `parameter_status` (S): `ParameterStatus{name, value}`; `backend_key_data` (K): `BackendKeyData{pid, key}` (i32s);
  `ready_for_query` (Z): `ReadyForQuery{status: u8}` ('I', 'T' or 'E'); `command_complete` (C):
  `CommandComplete{tag}`;
- `row_description` (T): `RowDescription{fields: list(Field)}`, an i16 count then each `Field{name, table_oid: i32,
  column: i16, type_oid: i32, type_len: i16, type_mod: i32, format: i16}`;
- `data_row` (D): `DataRow{columns: list(Column)}`, an i16 count then each column's i32 length: `Column` is the
  union `null` (length -1) or `value` (the bytes of that length);
- `fields` (E and N: an ErrorResponse and a NoticeResponse share it): `ErrorResponse{fields: list(ErrorField)}`,
  each field a u8 code: `ErrorField` is `end` (0, the last element) or `field` (`ErrorFieldValue{code: u8, value}`);
  codes are the protocol's ('S' severity, 'C' SQLSTATE, 'M' message, ...).
Frontend bodies:
- `startup_len` (the startup message's prefix: no type byte): `StartupLen{len}`; `startup`: `Startup{user,
  database}`: the protocol version 196608 (3.0), `user`, `database` and `client_encoding` `UTF8` as parameter pairs,
  then the terminating NUL;
- `password` (p): `Password{password}`; `query` (Q): `Query{query}`.
Messages without a body (Terminate 'X', EmptyQueryResponse 'I', ...) have no scope: a header alone.
Every scope reads and writes (a test writes backend messages).
"""

from ..eco_mb import p
from ..model import inarybay, inarybay_llvm, themodel, themodel_llvm
from ..model.gen import cf_impl
from ..model.iby_mirror import Mirror
from ..target_mb import body, const_eval_in, loc, ok_cve, ret_m, unwrap_cve_m, xx

FILE = "postgres-proto.atz"

BIG = "big"
NUL = b"\0"
PROTOCOL_VERSION = 196608

# message name -> type byte (the client dispatches received messages by name over these)
BACKEND = {
    "authentication": ord("R"),
    "parameter_status": ord("S"),
    "backend_key_data": ord("K"),
    "ready_for_query": ord("Z"),
    "command_complete": ord("C"),
    "row_description": ord("T"),
    "data_row": ord("D"),
    "error_response": ord("E"),
    "notice_response": ord("N"),
    "empty_query_response": ord("I"),
}
FRONTEND = {"password": ord("p"), "query": ord("Q"), "terminate": ord("X")}
AUTH_OK, AUTH_CLEARTEXT, AUTH_MD5 = 0, 3, 5
NULL_COLUMN = -1


def _int(m, scope, id_, nbytes, signed=True):
    """A big endian int of the next `nbytes` bytes."""
    i = scope.int(id_, BIG, signed)
    m.connect(scope.serial().fixed_range(id_ + "_r", nbytes).port(), i.input())
    return i.output()


def _string(scope, id_):
    """A NUL-terminated string: the bytes before the terminator (consumed) as UTF-8."""
    b = scope.serial().delimited_bytes(id_ + "_b", NUL)
    return scope.string_utf8(id_, b.output()).output()


def _const(scope, id_, data):
    """The next `len(data)` bytes must be `data`."""
    scope.const_(id_, scope.serial().fixed_range(id_ + "_r", len(data)).port(), data)


def _struct(m, scope, id_, type_name, fields):
    """The scope's root: a struct `type_name` whose `fields` ((name, port), in order) are connected."""
    obj = scope.object(id_, type_name)
    scope.rust_root(obj.output())
    for name, port in fields:
        m.connect(port, obj.field(name))


def _string_struct(m, name, type_name, fields):
    """A body of NUL-terminated strings only."""
    s = m.scope(name, name)
    _struct(m, s, name + "_obj", type_name, [(f, _string(s, f"{name}_{f}")) for f in fields])


def schema(m):
    s = m.scope("header", "header")
    _struct(
        m,
        s,
        "header_obj",
        "Header",
        [("type", _int(m, s, "header_type", 1, False)), ("len", _int(m, s, "header_len", 4))],
    )
    # the startup message's length prefix: no type byte
    s = m.scope("startup_len", "startup_len")
    _struct(m, s, "startup_len_obj", "StartupLen", [("len", _int(m, s, "startup_len_len", 4))])
    # startup: version, the parameter pairs (user, database, client_encoding fixed to UTF8), the terminator
    s = m.scope("startup", "startup")
    s.const_("startup_version_c", _int(m, s, "startup_version", 4), PROTOCOL_VERSION)
    _const(s, "startup_user_k", b"user" + NUL)
    user = _string(s, "startup_user")
    _const(s, "startup_database_k", b"database" + NUL)
    database = _string(s, "startup_database")
    _const(s, "startup_encoding", b"client_encoding" + NUL + b"UTF8" + NUL + NUL)
    _struct(m, s, "startup_obj", "Startup", [("user", user), ("database", database)])
    _string_struct(m, "password", "Password", ["password"])
    _string_struct(m, "query", "Query", ["query"])
    _string_struct(m, "parameter_status", "ParameterStatus", ["name", "value"])
    _string_struct(m, "command_complete", "CommandComplete", ["tag"])
    s = m.scope("backend_key_data", "backend_key_data")
    _struct(m, s, "bkd_obj", "BackendKeyData", [("pid", _int(m, s, "bkd_pid", 4)), ("key", _int(m, s, "bkd_key", 4))])
    s = m.scope("ready_for_query", "ready_for_query")
    _struct(m, s, "rfq_obj", "ReadyForQuery", [("status", _int(m, s, "rfq_status", 1, False))])
    # authentication: a union on the code
    s = m.scope("authentication", "authentication")
    code = _int(m, s, "auth_code", 4)
    en = s.serial().enum_("auth", "Authentication")
    m.connect(code, en.tag())
    s.rust_root(en.output())
    en.variant_unit("ok", AUTH_OK)
    en.variant_unit("cleartext_password", AUTH_CLEARTEXT)
    md5 = en.variant("auth_md5", "md5_password", AUTH_MD5)
    md5_obj = md5.object("auth_md5_obj", "Md5Password")
    md5.rust_root(md5_obj.output())
    m.connect(md5.serial().fixed_range("auth_md5_salt", 4).port(), md5_obj.field("salt"))
    other, other_tag = en.default("auth_other", "other")
    other_obj = other.object("auth_other_obj", "AuthenticationOther")
    other.rust_root(other_obj.output())
    m.connect(other_tag.output(), other_obj.field("code"))
    m.connect(other.serial().remaining_bytes("auth_other_data").output(), other_obj.field("data"))
    # row description: a counted array of fields
    s = m.scope("row_description", "row_description")
    count = _int(m, s, "rd_count", 2)
    arr, el = s.serial().dynamic_array("rd_fields")
    m.connect(count, arr.len())
    _struct(
        m,
        el,
        "rd_field",
        "Field",
        [
            ("name", _string(el, "rd_name")),
            ("table_oid", _int(m, el, "rd_table_oid", 4)),
            ("column", _int(m, el, "rd_column", 2)),
            ("type_oid", _int(m, el, "rd_type_oid", 4)),
            ("type_len", _int(m, el, "rd_type_len", 2)),
            ("type_mod", _int(m, el, "rd_type_mod", 4)),
            ("format", _int(m, el, "rd_format", 2)),
        ],
    )
    _struct(m, s, "rd_obj", "RowDescription", [("fields", arr.output())])
    # data row: a counted array of columns, each its length (-1: null) then its bytes
    s = m.scope("data_row", "data_row")
    count = _int(m, s, "dr_count", 2)
    arr, el = s.serial().dynamic_array("dr_columns")
    m.connect(count, arr.len())
    ln = _int(m, el, "dr_len", 4)
    en = el.serial().enum_("dr_column", "Column")
    m.connect(ln, en.tag())
    el.rust_root(en.output())
    en.variant_unit("null", NULL_COLUMN)
    val, val_tag = en.default("dr_value", "value")
    b = val.serial().dynamic_bytes("dr_bytes")
    m.connect(val_tag.output(), b.len())
    val.rust_root(b.output())
    _struct(m, s, "dr_obj", "DataRow", [("columns", arr.output())])
    # error and notice fields: coded strings to the end, the last one the code 0
    s = m.scope("fields", "fields")
    arr, el = s.serial().remaining_array("ef_fields")
    code = _int(m, el, "ef_code", 1, False)
    en = el.serial().enum_("ef_field", "ErrorField")
    m.connect(code, en.tag())
    el.rust_root(en.output())
    en.variant_unit("end", 0)
    fv, ftag = en.default("ef_value", "field")
    _struct(m, fv, "ef_value_obj", "ErrorFieldValue", [("code", ftag.output()), ("value", _string(fv, "ef_text"))])
    _struct(m, s, "ef_obj", "ErrorResponse", [("fields", arr.output())])


def mirror(e):
    """The schema's mirror, run (its statements made)."""
    m = Mirror(e, "pg", None)
    stmts = m.run(schema)
    return m, stmts


def module(e):
    top = [
        e.let("tm", e.import_local("tm", themodel.FILE)),
        e.let("ib", e.import_local("ib", inarybay.FILE)),
        e.let("tml", e.import_local("tml", themodel_llvm.FILE)),
        e.let("ibl", e.import_local("ibl", inarybay_llvm.FILE)),
        e.let("d", e.define()),
        e.option_type_let(),
        e.let("setup_b", e.call_m(e.v("d"), "const_func", e.s("postgres_proto.setup"))),
    ]
    m, stmts = mirror(e)
    xl = [p("xx", xx(e)), p("loc", loc(e))]

    def host(lib, name, *fields):
        return unwrap_cve_m(e, e.call(e.lower(e.fld(e.v(lib), name)), e.rec(*xl, *fields)))

    def list_ref(type_name):
        tm = e.v("tm")
        return e.call(e.fld(tm, "ref", "list"), e.call(e.fld(tm, "ref", "named"), m.h(type_name)))

    blk = [
        e.let("tm", e.lower(e.v("tm"))),
        e.let("ib", e.lower(e.v("ib"))),
        *stmts,
        e.let("g_pg", host("tml", "build_h", p("model", e.v("pg_m")))),
        e.let("c_pg", host("ibl", "build_h", p("schema", e.v("pg_s")), p("graph", e.v("g_pg")))),
        e.let("fields_list", e.call_m(e.v("g_pg"), "list", list_ref("Field"))),
        e.let("error_fields_list", e.call_m(e.v("g_pg"), "list", list_ref("ErrorField"))),
        e.let("rows_list", host("tml", "list_of", p("graph", e.v("g_pg")), p("ref", list_ref("DataRow")))),
    ]
    exports = [
        p("graph", e.v("g_pg")),
        p("codec", e.v("c_pg")),
        p(
            "lists",
            e.rec(*[p(n, e.v(n + "_list")) for n in ["fields", "error_fields", "rows"]]),
        ),
        p(
            "types",
            e.rec(*[p(n, e.call_m(e.v("g_pg"), "type", m.h(n))) for n in [*m.records, *m.unions]]),
        ),
        p(
            "variants",
            e.rec(*[p(f"{u}_{v}", e.v(f"pg_v_{u}_{v}")) for u, vs in m.unions.items() for v, _ in vs]),
        ),
    ]
    cf_impl(
        e,
        top,
        "setup",
        body(
            e,
            *blk,
            ret_m(e, ok_cve(e, unwrap_cve_m(e, const_eval_in(e, xx(e), loc(e), e.stage(e.lower(e.rec(*exports))))))),
        ),
    )
    top.append(e.finish(e.v("d")))
    top.append(e.ret(e.rec(p("setup", e.fld(e.v("setup_b"), "func")))))
    return top
