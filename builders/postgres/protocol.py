"""postgres_protocol.atz: the PostgreSQL frontend/backend protocol (version 3.0) as an inarybay.atz schema over a
themodel.atz model, generated for the llvm target (inarybay_llvm.atz): the constant function `setup(())` builds the
model, the schema, the graph (themodel_llvm) and the codec (inarybay_llvm) in its body and yields them with the
types, as constants: `{graph, codec, types, variants, lists}` (`types` the llvm type of each model type by name,
`variants` each union's variant handles as `<Union>_<variant>`, `lists` the vector information objects `fields`,
`error_fields` and `rows` of `list(Field)`, `list(ErrorField)` and `list(DataRow)`: what postgres.atz's results and
errors hold).

Every message but the startup is a type byte and a big endian i32 length counting itself and the body; the schema
has one top-level scope per message *body* (its prefix the message's name), so a client frames: it reads the five
header bytes (`header`: `Header{type, length}`), then `length - 4` body bytes, and hands those to the body's reader; it
writes a body and prepends the header. Strings are NUL-terminated UTF-8 (the terminator consumed, not part of the
value); ints are big endian.

Backend bodies (the type byte in parentheses):
- `authentication` (R): `Authentication`, a union on the i32 code: `ok` (0), `cleartext_password` (3),
  `md5_password` (5, `Md5Password{salt: bytes}`, 4 bytes), `other` for any other code (`AuthenticationOther{code,
  data: bytes}`, the rest of the body);
- `parameter_status` (S): `ParameterStatus{name, value}`; `backend_key_data` (K): `BackendKeyData{process_id, key}`
  (i32s); `ready_for_query` (Z): `ReadyForQuery{status: u8}` ('I', 'T' or 'E'); `command_complete` (C):
  `CommandComplete{tag}`;
- `row_description` (T): `RowDescription{fields: list(Field)}`, an i16 count then each `Field{name, table_oid: i32,
  column: i16, type_oid: i32, type_size: i16, type_modifier: i32, format: i16}`;
- `data_row` (D): `DataRow{columns: list(Column)}`, an i16 count then each column's i32 length: `Column` is the
  union `null` (length -1) or `value` (the bytes of that length);
- `fields` (E and N: an ErrorResponse and a NoticeResponse share it): `ErrorResponse{fields: list(ErrorField)}`,
  each field a u8 code: `ErrorField` is `end` (0, the last element) or `field` (`ErrorFieldValue{code: u8, value}`);
  codes are the protocol's ('S' severity, 'C' SQLSTATE, 'M' message, ...).
Frontend bodies:
- `startup_length` (the startup message's prefix: no type byte): `StartupLength{length}`; `startup`: `Startup{user,
  database}`: the protocol version 196608 (3.0), `user`, `database` and `client_encoding` `UTF8` as parameter pairs,
  then the terminating NUL;
- `password` (p): `Password{password}`; `query` (Q): `Query{query}`.
Messages without a body (Terminate 'X', EmptyQueryResponse 'I', ...) have no scope: a header alone.
Every scope reads and writes (a test writes backend messages).
"""

from ..source_builder import entry
from ..model import inarybay, inarybay_llvm, themodel, themodel_llvm
from ..model.gen import constant_function_implementation
from ..model.inarybay_mirror import Mirror
from ..target_builder import body, const_eval_in, loc, ok_code_value, return_method, unwrap_code_value_method, xx

FILE = "postgres_protocol.atz"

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
    protocol_mirror.connect(scope.serial().fixed_range(identifier + "_range", byte_count).port(), i.input())
    return i.output()


def _string(scope, identifier):
    """A NUL-terminated string: the bytes before the terminator (consumed) as UTF-8."""
    bytes_ = scope.serial().delimited_bytes(identifier + "_bytes", NUL)
    return scope.string_utf8(identifier, bytes_.output()).output()


def _constant(scope, identifier, data):
    """The next `len(data)` bytes must be `data`."""
    scope.const_(identifier, scope.serial().fixed_range(identifier + "_range", len(data)).port(), data)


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
        name + "_object",
        type_name,
        [(field, _string(scope, f"{name}_{field}")) for field in fields],
    )


def schema(protocol_mirror):
    scope = protocol_mirror.scope("header", "header")
    _struct_object(
        protocol_mirror,
        scope,
        "header_object",
        "Header",
        [
            ("type", _integer(protocol_mirror, scope, "header_type", 1, False)),
            ("length", _integer(protocol_mirror, scope, "header_length", 4)),
        ],
    )
    # the startup message's length prefix: no type byte
    scope = protocol_mirror.scope("startup_length", "startup_length")
    _struct_object(
        protocol_mirror,
        scope,
        "startup_length_object",
        "StartupLength",
        [("length", _integer(protocol_mirror, scope, "startup_length_length", 4))],
    )
    # startup: version, the parameter pairs (user, database, client_encoding fixed to UTF8), the terminator
    scope = protocol_mirror.scope("startup", "startup")
    scope.const_("startup_version_constant", _integer(protocol_mirror, scope, "startup_version", 4), PROTOCOL_VERSION)
    _constant(scope, "startup_user_key", b"user" + NUL)
    user = _string(scope, "startup_user")
    _constant(scope, "startup_database_key", b"database" + NUL)
    database = _string(scope, "startup_database")
    _constant(scope, "startup_encoding", b"client_encoding" + NUL + b"UTF8" + NUL + NUL)
    _struct_object(protocol_mirror, scope, "startup_object", "Startup", [("user", user), ("database", database)])
    _string_struct_object(protocol_mirror, "password", "Password", ["password"])
    _string_struct_object(protocol_mirror, "query", "Query", ["query"])
    _string_struct_object(protocol_mirror, "parameter_status", "ParameterStatus", ["name", "value"])
    _string_struct_object(protocol_mirror, "command_complete", "CommandComplete", ["tag"])
    scope = protocol_mirror.scope("backend_key_data", "backend_key_data")
    _struct_object(
        protocol_mirror,
        scope,
        "backend_key_data_object",
        "BackendKeyData",
        [
            ("process_id", _integer(protocol_mirror, scope, "backend_key_data_process_id", 4)),
            ("key", _integer(protocol_mirror, scope, "backend_key_data_key", 4)),
        ],
    )
    scope = protocol_mirror.scope("ready_for_query", "ready_for_query")
    _struct_object(
        protocol_mirror,
        scope,
        "ready_for_query_object",
        "ReadyForQuery",
        [("status", _integer(protocol_mirror, scope, "ready_for_query_status", 1, False))],
    )
    # authentication: a union on the code
    scope = protocol_mirror.scope("authentication", "authentication")
    code = _integer(protocol_mirror, scope, "authentication_code", 4)
    enumeration = scope.serial().enum_("authentication_union", "Authentication")
    protocol_mirror.connect(code, enumeration.tag())
    scope.rust_root(enumeration.output())
    enumeration.variant_unit("ok", AUTH_OK)
    enumeration.variant_unit("cleartext_password", AUTH_CLEARTEXT)
    md5 = enumeration.variant("authentication_md5", "md5_password", AUTH_MD5)
    md5_object = md5.object("authentication_md5_object", "Md5Password")
    md5.rust_root(md5_object.output())
    protocol_mirror.connect(md5.serial().fixed_range("authentication_md5_salt", 4).port(), md5_object.field("salt"))
    other, other_tag = enumeration.default("authentication_other", "other")
    other_object = other.object("authentication_other_object", "AuthenticationOther")
    other.rust_root(other_object.output())
    protocol_mirror.connect(other_tag.output(), other_object.field("code"))
    protocol_mirror.connect(
        other.serial().remaining_bytes("authentication_other_data").output(), other_object.field("data")
    )
    # row description: a counted array of fields
    scope = protocol_mirror.scope("row_description", "row_description")
    count = _integer(protocol_mirror, scope, "row_description_count", 2)
    array, element = scope.serial().dynamic_array("row_description_fields")
    protocol_mirror.connect(count, array.len())
    _struct_object(
        protocol_mirror,
        element,
        "row_description_field",
        "Field",
        [
            ("name", _string(element, "row_description_name")),
            ("table_oid", _integer(protocol_mirror, element, "row_description_table_oid", 4)),
            ("column", _integer(protocol_mirror, element, "row_description_column", 2)),
            ("type_oid", _integer(protocol_mirror, element, "row_description_type_oid", 4)),
            ("type_size", _integer(protocol_mirror, element, "row_description_type_size", 2)),
            ("type_modifier", _integer(protocol_mirror, element, "row_description_type_modifier", 4)),
            ("format", _integer(protocol_mirror, element, "row_description_format", 2)),
        ],
    )
    _struct_object(protocol_mirror, scope, "row_description_object", "RowDescription", [("fields", array.output())])
    # data row: a counted array of columns, each its length (-1: null) then its bytes
    scope = protocol_mirror.scope("data_row", "data_row")
    count = _integer(protocol_mirror, scope, "data_row_count", 2)
    array, element = scope.serial().dynamic_array("data_row_columns")
    protocol_mirror.connect(count, array.len())
    length = _integer(protocol_mirror, element, "data_row_length", 4)
    enumeration = element.serial().enum_("data_row_column", "Column")
    protocol_mirror.connect(length, enumeration.tag())
    element.rust_root(enumeration.output())
    enumeration.variant_unit("null", NULL_COLUMN)
    value_variant, value_tag = enumeration.default("data_row_value", "value")
    bytes_ = value_variant.serial().dynamic_bytes("data_row_bytes")
    protocol_mirror.connect(value_tag.output(), bytes_.len())
    value_variant.rust_root(bytes_.output())
    _struct_object(protocol_mirror, scope, "data_row_object", "DataRow", [("columns", array.output())])
    # error and notice fields: coded strings to the end, the last one the code 0
    scope = protocol_mirror.scope("fields", "fields")
    array, element = scope.serial().remaining_array("error_fields")
    code = _integer(protocol_mirror, element, "error_field_code", 1, False)
    enumeration = element.serial().enum_("error_field", "ErrorField")
    protocol_mirror.connect(code, enumeration.tag())
    element.rust_root(enumeration.output())
    enumeration.variant_unit("end", 0)
    field_value, field_tag = enumeration.default("error_field_value", "field")
    _struct_object(
        protocol_mirror,
        field_value,
        "error_field_value_object",
        "ErrorFieldValue",
        [("code", field_tag.output()), ("value", _string(field_value, "error_field_text"))],
    )
    _struct_object(protocol_mirror, scope, "error_response_object", "ErrorResponse", [("fields", array.output())])


def mirror(builder):
    """The schema's mirror, run (its statements made)."""
    protocol_mirror = Mirror(builder, "protocol", None)
    statements = protocol_mirror.run(schema)
    return protocol_mirror, statements


def module(builder):
    top = [
        builder.let("themodel", builder.import_local("themodel", themodel.FILE)),
        builder.let("inarybay", builder.import_local("inarybay", inarybay.FILE)),
        builder.let("themodel_llvm", builder.import_local("themodel_llvm", themodel_llvm.FILE)),
        builder.let("inarybay_llvm", builder.import_local("inarybay_llvm", inarybay_llvm.FILE)),
        builder.let("definer", builder.define()),
        builder.option_type_let(),
        builder.let(
            "setup_definition",
            builder.call_method(builder.use("definer"), "const_func", builder.string("postgres_proto.setup")),
        ),
    ]
    protocol_mirror, statements = mirror(builder)
    context_entries = [entry("xx", xx(builder)), entry("loc", loc(builder))]

    def host(library, name, *fields):
        return unwrap_code_value_method(
            builder,
            builder.call(
                builder.lower(builder.field(builder.use(library), name)), builder.record(*context_entries, *fields)
            ),
        )

    def list_ref(type_name):
        themodel = builder.use("themodel")
        return builder.call(
            builder.field(themodel, "ref", "list"),
            builder.call(builder.field(themodel, "ref", "named"), protocol_mirror.handle(type_name)),
        )

    lowered_statements = [
        builder.let("themodel", builder.lower(builder.use("themodel"))),
        builder.let("inarybay", builder.lower(builder.use("inarybay"))),
        *statements,
        builder.let(
            "protocol_graph", host("themodel_llvm", "build_host", entry("model", builder.use("protocol_model")))
        ),
        builder.let(
            "protocol_codec",
            host(
                "inarybay_llvm",
                "build_host",
                entry("schema", builder.use("protocol_schema")),
                entry("graph", builder.use("protocol_graph")),
            ),
        ),
        builder.let("fields_list", builder.call_method(builder.use("protocol_graph"), "list", list_ref("Field"))),
        builder.let(
            "error_fields_list", builder.call_method(builder.use("protocol_graph"), "list", list_ref("ErrorField"))
        ),
        builder.let(
            "rows_list",
            host(
                "themodel_llvm",
                "list_of",
                entry("graph", builder.use("protocol_graph")),
                entry("ref", list_ref("DataRow")),
            ),
        ),
    ]
    exports = [
        entry("graph", builder.use("protocol_graph")),
        entry("codec", builder.use("protocol_codec")),
        entry(
            "lists",
            builder.record(*[entry(name, builder.use(name + "_list")) for name in ["fields", "error_fields", "rows"]]),
        ),
        entry(
            "types",
            builder.record(
                *[
                    entry(
                        name, builder.call_method(builder.use("protocol_graph"), "type", protocol_mirror.handle(name))
                    )
                    for name in [*protocol_mirror.records, *protocol_mirror.unions]
                ]
            ),
        ),
        entry(
            "variants",
            builder.record(
                *[
                    entry(f"{union}_{variant}", builder.use(f"protocol_variant_{union}_{variant}"))
                    for union, variants in protocol_mirror.unions.items()
                    for variant, _ in variants
                ]
            ),
        ),
    ]
    constant_function_implementation(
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
    top.append(builder.finish(builder.use("definer")))
    top.append(builder.return_(builder.record(entry("setup", builder.field(builder.use("setup_definition"), "func")))))
    return top
