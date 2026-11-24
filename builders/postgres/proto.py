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

from ..eco_mb import entry
from ..model import inarybay, inarybay_llvm, themodel, themodel_llvm
from ..model.gen import cf_impl
from ..model.iby_mirror import Mirror
from ..target_mb import body, const_eval_in, loc, ok_code_value, return_method, unwrap_code_value_method, xx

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


def _integer(protocol_mirror, scope, identifier, byte_count, signed=True):
    """A big endian int of the next `byte_count` bytes."""
    i = scope.int(identifier, BIG, signed)
    protocol_mirror.connect(scope.serial().fixed_range(identifier + "_r", byte_count).port(), i.input())
    return i.output()


def _string(scope, identifier):
    """A NUL-terminated string: the bytes before the terminator (consumed) as UTF-8."""
    bytes_ = scope.serial().delimited_bytes(identifier + "_b", NUL)
    return scope.string_utf8(identifier, bytes_.output()).output()


def _constant(scope, identifier, data):
    """The next `len(data)` bytes must be `data`."""
    scope.const_(identifier, scope.serial().fixed_range(identifier + "_r", len(data)).port(), data)


def _struct_object(protocol_mirror, scope, identifier, type_name, fields):
    """The scope's root: a struct `type_name` whose `fields` ((name, port), in order) are connected."""
    object_ = scope.object(identifier, type_name)
    scope.rust_root(object_.output())
    for name, port in fields:
        protocol_mirror.connect(port, object_.field(name))


def _string_struct_object(protocol_mirror, name, type_name, fields):
    """A body of NUL-terminated strings only."""
    scope = protocol_mirror.scope(name, name)
    _struct_object(
        protocol_mirror,
        scope,
        name + "_obj",
        type_name,
        [(field, _string(scope, f"{name}_{field}")) for field in fields],
    )


def schema(protocol_mirror):
    scope = protocol_mirror.scope("header", "header")
    _struct_object(
        protocol_mirror,
        scope,
        "header_obj",
        "Header",
        [
            ("type", _integer(protocol_mirror, scope, "header_type", 1, False)),
            ("len", _integer(protocol_mirror, scope, "header_len", 4)),
        ],
    )
    # the startup message's length prefix: no type byte
    scope = protocol_mirror.scope("startup_len", "startup_len")
    _struct_object(
        protocol_mirror,
        scope,
        "startup_len_obj",
        "StartupLen",
        [("len", _integer(protocol_mirror, scope, "startup_len_len", 4))],
    )
    # startup: version, the parameter pairs (user, database, client_encoding fixed to UTF8), the terminator
    scope = protocol_mirror.scope("startup", "startup")
    scope.const_("startup_version_c", _integer(protocol_mirror, scope, "startup_version", 4), PROTOCOL_VERSION)
    _constant(scope, "startup_user_k", b"user" + NUL)
    user = _string(scope, "startup_user")
    _constant(scope, "startup_database_k", b"database" + NUL)
    database = _string(scope, "startup_database")
    _constant(scope, "startup_encoding", b"client_encoding" + NUL + b"UTF8" + NUL + NUL)
    _struct_object(protocol_mirror, scope, "startup_obj", "Startup", [("user", user), ("database", database)])
    _string_struct_object(protocol_mirror, "password", "Password", ["password"])
    _string_struct_object(protocol_mirror, "query", "Query", ["query"])
    _string_struct_object(protocol_mirror, "parameter_status", "ParameterStatus", ["name", "value"])
    _string_struct_object(protocol_mirror, "command_complete", "CommandComplete", ["tag"])
    scope = protocol_mirror.scope("backend_key_data", "backend_key_data")
    _struct_object(
        protocol_mirror,
        scope,
        "bkd_obj",
        "BackendKeyData",
        [
            ("pid", _integer(protocol_mirror, scope, "bkd_pid", 4)),
            ("key", _integer(protocol_mirror, scope, "bkd_key", 4)),
        ],
    )
    scope = protocol_mirror.scope("ready_for_query", "ready_for_query")
    _struct_object(
        protocol_mirror,
        scope,
        "rfq_obj",
        "ReadyForQuery",
        [("status", _integer(protocol_mirror, scope, "rfq_status", 1, False))],
    )
    # authentication: a union on the code
    scope = protocol_mirror.scope("authentication", "authentication")
    code = _integer(protocol_mirror, scope, "auth_code", 4)
    enumeration = scope.serial().enum_("auth", "Authentication")
    protocol_mirror.connect(code, enumeration.tag())
    scope.rust_root(enumeration.output())
    enumeration.variant_unit("ok", AUTH_OK)
    enumeration.variant_unit("cleartext_password", AUTH_CLEARTEXT)
    md5 = enumeration.variant("auth_md5", "md5_password", AUTH_MD5)
    md5_object = md5.object("auth_md5_obj", "Md5Password")
    md5.rust_root(md5_object.output())
    protocol_mirror.connect(md5.serial().fixed_range("auth_md5_salt", 4).port(), md5_object.field("salt"))
    other, other_tag = enumeration.default("auth_other", "other")
    other_obj = other.object("auth_other_obj", "AuthenticationOther")
    other.rust_root(other_obj.output())
    protocol_mirror.connect(other_tag.output(), other_obj.field("code"))
    protocol_mirror.connect(other.serial().remaining_bytes("auth_other_data").output(), other_obj.field("data"))
    # row description: a counted array of fields
    scope = protocol_mirror.scope("row_description", "row_description")
    count = _integer(protocol_mirror, scope, "rd_count", 2)
    array, element = scope.serial().dynamic_array("rd_fields")
    protocol_mirror.connect(count, array.len())
    _struct_object(
        protocol_mirror,
        element,
        "rd_field",
        "Field",
        [
            ("name", _string(element, "rd_name")),
            ("table_oid", _integer(protocol_mirror, element, "rd_table_oid", 4)),
            ("column", _integer(protocol_mirror, element, "rd_column", 2)),
            ("type_oid", _integer(protocol_mirror, element, "rd_type_oid", 4)),
            ("type_len", _integer(protocol_mirror, element, "rd_type_len", 2)),
            ("type_mod", _integer(protocol_mirror, element, "rd_type_mod", 4)),
            ("format", _integer(protocol_mirror, element, "rd_format", 2)),
        ],
    )
    _struct_object(protocol_mirror, scope, "rd_obj", "RowDescription", [("fields", array.output())])
    # data row: a counted array of columns, each its length (-1: null) then its bytes
    scope = protocol_mirror.scope("data_row", "data_row")
    count = _integer(protocol_mirror, scope, "dr_count", 2)
    array, element = scope.serial().dynamic_array("dr_columns")
    protocol_mirror.connect(count, array.len())
    length = _integer(protocol_mirror, element, "dr_len", 4)
    enumeration = element.serial().enum_("dr_column", "Column")
    protocol_mirror.connect(length, enumeration.tag())
    element.rust_root(enumeration.output())
    enumeration.variant_unit("null", NULL_COLUMN)
    val, val_tag = enumeration.default("dr_value", "value")
    bytes_ = val.serial().dynamic_bytes("dr_bytes")
    protocol_mirror.connect(val_tag.output(), bytes_.len())
    val.rust_root(bytes_.output())
    _struct_object(protocol_mirror, scope, "dr_obj", "DataRow", [("columns", array.output())])
    # error and notice fields: coded strings to the end, the last one the code 0
    scope = protocol_mirror.scope("fields", "fields")
    array, element = scope.serial().remaining_array("ef_fields")
    code = _integer(protocol_mirror, element, "ef_code", 1, False)
    enumeration = element.serial().enum_("ef_field", "ErrorField")
    protocol_mirror.connect(code, enumeration.tag())
    element.rust_root(enumeration.output())
    enumeration.variant_unit("end", 0)
    field_value, field_tag = enumeration.default("ef_value", "field")
    _struct_object(
        protocol_mirror,
        field_value,
        "ef_value_obj",
        "ErrorFieldValue",
        [("code", field_tag.output()), ("value", _string(field_value, "ef_text"))],
    )
    _struct_object(protocol_mirror, scope, "ef_obj", "ErrorResponse", [("fields", array.output())])


def mirror(builder):
    """The schema's mirror, run (its statements made)."""
    protocol_mirror = Mirror(builder, "pg", None)
    statements = protocol_mirror.run(schema)
    return protocol_mirror, statements


def module(builder):
    top = [
        builder.let("tm", builder.import_local("tm", themodel.FILE)),
        builder.let("ib", builder.import_local("ib", inarybay.FILE)),
        builder.let("tml", builder.import_local("tml", themodel_llvm.FILE)),
        builder.let("ibl", builder.import_local("ibl", inarybay_llvm.FILE)),
        builder.let("d", builder.define()),
        builder.option_type_let(),
        builder.let(
            "setup_b", builder.call_method(builder.use("d"), "const_func", builder.string("postgres_proto.setup"))
        ),
    ]
    protocol_mirror, statements = mirror(builder)
    context_entries = [entry("xx", xx(builder)), entry("loc", loc(builder))]

    def host(lib, name, *fields):
        return unwrap_code_value_method(
            builder,
            builder.call(
                builder.lower(builder.field(builder.use(lib), name)), builder.record(*context_entries, *fields)
            ),
        )

    def list_ref(type_name):
        themodel = builder.use("tm")
        return builder.call(
            builder.field(themodel, "ref", "list"),
            builder.call(builder.field(themodel, "ref", "named"), protocol_mirror.h(type_name)),
        )

    lowered_statements = [
        builder.let("tm", builder.lower(builder.use("tm"))),
        builder.let("ib", builder.lower(builder.use("ib"))),
        *statements,
        builder.let("g_pg", host("tml", "build_h", entry("model", builder.use("pg_m")))),
        builder.let(
            "c_pg", host("ibl", "build_h", entry("schema", builder.use("pg_s")), entry("graph", builder.use("g_pg")))
        ),
        builder.let("fields_list", builder.call_method(builder.use("g_pg"), "list", list_ref("Field"))),
        builder.let("error_fields_list", builder.call_method(builder.use("g_pg"), "list", list_ref("ErrorField"))),
        builder.let(
            "rows_list", host("tml", "list_of", entry("graph", builder.use("g_pg")), entry("ref", list_ref("DataRow")))
        ),
    ]
    exports = [
        entry("graph", builder.use("g_pg")),
        entry("codec", builder.use("c_pg")),
        entry(
            "lists",
            builder.record(*[entry(name, builder.use(name + "_list")) for name in ["fields", "error_fields", "rows"]]),
        ),
        entry(
            "types",
            builder.record(
                *[
                    entry(name, builder.call_method(builder.use("g_pg"), "type", protocol_mirror.h(name)))
                    for name in [*protocol_mirror.records, *protocol_mirror.unions]
                ]
            ),
        ),
        entry(
            "variants",
            builder.record(
                *[
                    entry(f"{union}_{variant}", builder.use(f"pg_v_{union}_{variant}"))
                    for union, variants in protocol_mirror.unions.items()
                    for variant, _ in variants
                ]
            ),
        ),
    ]
    cf_impl(
        builder,
        top,
        "setup",
        body(
            builder,
            *lowered_statements,
            return_method(
                builder,
                ok_code_value(
                    builder,
                    unwrap_code_value_method(
                        builder,
                        const_eval_in(
                            builder, xx(builder), loc(builder), builder.stage(builder.lower(builder.record(*exports)))
                        ),
                    ),
                ),
            ),
        ),
    )
    top.append(builder.finish(builder.use("d")))
    top.append(builder.return_(builder.record(entry("setup", builder.field(builder.use("setup_b"), "func")))))
    return top
