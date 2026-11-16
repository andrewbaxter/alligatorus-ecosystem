"""aargvark.atz: command-line syntaxes as data, and the parsers generated from them, the target-agnostic core of the
aargvark layers (aargvark-js.atz, aargvark-wasm.atz, aargvark-llvm.atz). The inverse of the Rust crate aargvark (which
derives a syntax from a data type): a syntax is described with its documentation, checked to parse unambiguously, and
`finish` derives its data types (types.py: declared structs, unions and enums over value types, which each layer
lays out as its target's own types) and what a layer needs to generate one function that parses, completes and
yields help. Pure data: nothing prints, exits or acts. Used for argv, and for the commands typed into a readline app
(aargvark-line.atz splits a line; a level's token can be any text, as a chat's `/join`). Rendering is
aargvark-text.atz's (help, the error report, completion lines, the debug text of any value; styling from ansi.atz),
and the environment a layer's (its `main`: node's argv, WASI's `args_get`/`environ_get`, libc's `main` and
`getenv`; printing, exit statuses, shell completion).

The builder (host functions on the dynamic target; misuse panics):
- `syntax.new(())` -> `g`; `g.level({name, doc})` -> a level (names are identifiers `[a-z][a-z0-9_]*` without `__`
  or a trailing `_`, unique in the syntax: a level is a declared struct, so its name is a type name);
  `level.token_set(text)`: the token choosing the level as a subcommand (its name by default; `/join` for a chat's
  commands);
  `level.break_help(())`: in the help of the levels above it the level shows as `...`, with no section of its own
  nor of anything below it (the Rust crate's `break_help`, to keep a large command line's help short; its own help
  is whole);
- on a level (each yields the node; node names are identifiers, unique in the level, a field each):
  - `positional({name, doc, shape})`: one value, required, positionals taken in declaration order;
  - `flag({name, doc, value, count, scope, short})`: the token `--name` (`_` as `-`), or `-<short>` (one letter);
    `value` an option of a shape (none: a value-less flag, a bool); `count` `optional` (an option of the value; a
    value-less flag is a bool), `required` (the value, an error when absent) or `repeated` (a list, or a map when
    the value is a pair); `scope` `inherited` (accepted anywhere below the level too, binding the level's field) or
    `level` (accepted only in the level's own content, not past its subcommand). A value is always the next token
    (no `--name=value`); `--help`/`-h` are reserved;
  - `subcommands({name, doc, choices})`: one of the choice levels, by its name token (a union of the model, a
    variant per choice carrying its struct): the level's last positional, at most one;
- `shape.string(())`, `shape.bool(())` (`true`/`false`), `shape.int({signed, bits})` (`-?[0-9]+`, range-checked),
  `shape.float({bits})` (`-?[0-9]+(.[0-9]+)?([eE][+-]?[0-9]+)?`), `shape.enum({name, doc, choices})` (a union of
  payload-less variants, `choices` records `{name, doc}` of `shape.choice_type`), `shape.pair((key, value))` (one
  token `k=v` split at the first `=`, the key a string, int, float or bool: a repeated flag's value or a list's
  element, making a map), `shape.list({elem, sep})` (`comma`: one token split at `,`, of scalars, enums or pairs;
  `space`: a positional taking tokens while they can start an element, possibly none), `shape.group(level)` (a
  positional, or a space list's element, whose value is the level's struct: its positionals and flags, starting at
  its first positional's token);
- `g.finish(root)` -> the spec, after checking (each a panic naming the levels and nodes): every level reachable
  from the root and used once (never inside itself); in every level the accepted flags (its own, its ancestors'
  in scope) have distinct tokens; subcommands last, none in a group; a group starts with a positional taking one
  token; shapes only where they are allowed (above); no enum choice is an accepted flag's token; and no space list
  is followed by something its elements could be read as (the next positionals up to one taking a token, and past
  a group's end what follows the group).

How a command line is read: in a level, a token equal to an accepted flag (the level's own, an ancestor's
`inherited` one, or one of the enclosing levels' up to the nearest subcommand: a group's content is its parent's)
is that flag; `-h`/`--help` stops with the level's help; any other token is the next positional's (so `-5` is a
value; a flag of no level in scope is too). A space list moves on when a token cannot start its element; a group
ends when its positionals are taken and the token is not one of its flags. Past the tokens, each level's struct is
assembled: a positional, subcommand or required flag still unset is an error, the first in the level's order.

The spec: `root()`, `decls()` (the declared types: the levels' structs, the subcommands' unions (`<level>_<node>`),
the enums, and the fixed types: `aargvark_result` (`value` the root's struct, `help` an `aargvark_help`, `complete` a
list of strings, `error` an `aargvark_error` `{at, expected}`, `expected` one of `value{node, shape}`, `subcommand`
(the tokens), `end`, `flag_once`, `flag_required`, `key_once` (the flag or key)), `aargvark_mode` (`run`,
`complete_empty`: completing a new token after the tokens, `complete_partial`: the last token, partly typed),
`aargvark_help` (`usage`, `description`, `entries` (positionals then accepted flags: `name`, `shape`,
`description`, `optional`, `origin`, an inherited flag's level), `children` (the subcommands: `name`,
`description`, `pattern`, `...` for one that breaks help), `sections` (`aargvark_help_section`: each level below
through groups and subcommands, depth first, unless it breaks help: `name`, `pattern`, `description`, `entries`
(its positionals, then its own flags)): help expands, as the Rust crate's does, and `break_help` cuts it),
`aargvark_line` and `aargvark_line_result` (aargvark-line.atz's)), `levels()`, `site(level)` (`kind` root, subcommand
or group, `words`, `accepted`, `follow` and `help`, the level's help as host data), `struct(level)`, `field(node)`,
`union(node)`, `enum(shape)`, `choice(level)` (a choice's member), `fixed(name)` (a fixed type), `shape_ref(shape)`
and `state_ref(node)` (value types), `state()` (the parse state's fields: `{key, ref}`). The description types are
exported: `vt` (the value types and their constructors), `decl`, `member`, `vt_text` and `decls_text` (types.py).

The generator: a layer makes `parser.new({spec, target, types, state_t, int_t, str_t, bool_t})` (its layout as a
plain object handed back to its ops, the target type of each declared type by its id, the parse state's type over
`spec.state()`, the target's int, string and bool) and calls `gen_parse((parser, ops, tokens, mode))` in a function
body: the code of the parse, `aargvark_result.value` of the root's struct, help, completion and errors leaving the
parse (a return to its block: no exceptions). The candidates of a completion are the values that can come at the
cursor (the choices of a subcommand, enum or bool, and of what may follow a space list or a group) then the
accepted flags' tokens, those starting with the cursor token's prefix (none for a new token).

`ops` (`parser.OPS`) is a record of the layer's constant functions over `(parser, layout, ...)`, each composing code
over the target's values (a `ref` is the value type the op works on, a `vr` a union member):
- strings: `str(text)` (a constant: a new string), `str_len(s)`, `code_at(s, i)`, `index_of(s, x)`,
  `slice(s, from, to)` and `split(s, x)` (new strings), `starts_with(s, x)`, `str_eq(s, x)`, `cat(s, x)` (a new
  string; `s` may be consumed), `str_value(s)` (a stored copy of a string);
- lists and maps, by index: `list_new(ref)`, `list_len(ref, l)`, `list_at(ref, l, i)` (the element where it is),
  `map_new(ref)`, `map_put(ref, m, k, v)`, `map_has(ref, m, k)`, `map_len(ref, m)`, `map_key_at(ref, m, i)`,
  `map_value_at(ref, m, i)` (a map keeps insertion order); a push is the list's own `push`;
- numbers: `parse_int(ref, s)` and `parse_float(ref, s)` (an option of the ref's number from a token already lexed
  in its syntax: none out of range), `num_text(ref, v)`;
- `some(ref, v)` and `none(ref)` (an option of the ref, the element type), `variant(vr, pl)` (a union value),
  `take(ref, v)` (`v`, a binding of the ref's type, moved out of it: a layer of owned values moves it, a layer of
  references yields it), `borrow(ref, v)` (`v` to bind or match and read where it is: a layer of owned values
  yields a string, list, map or option that is a place as its shared borrow, anything else as it is; a layer of
  references yields it).
A layer of owned values reads a string operand where it is (a place) and binds one that is a temporary; the core
moves every value it consumes (`take`) and keeps the parse state whole (a field taken out is assigned its first
value again).
"""

from . import parser, syntax

FILE = "aargvark.atz"


def module(e):
    top = []
    top.append(e.let("d", e.define()))
    top.append(e.option_type_let())
    syntax.build(e, top)
    parser.declare(e, top)
    parser.build(e, top)
    top.append(e.finish(e.v("d")))
    top.append(e.ret(e.rec(*syntax.exports(e), *parser.exports(e))))
    return top
