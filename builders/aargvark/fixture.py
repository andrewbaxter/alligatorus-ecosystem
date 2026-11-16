"""Writing aargvark syntaxes in test builders: `Syn` appends the statements building one to a block, the aargvark.atz
import bound as `ag`; and the syntaxes the tests share (`ultrathon`, the readme example of the Rust crate, and
`tool`, which has every node kind, count, scope, list form, group and enum)."""

from ..eco_mb import p


class Syn:
    """Statements building a syntax `g` into `out`: levels and their nodes bound by Python names."""

    def __init__(self, e, out, ag="ag"):
        self.e = e
        self.out = out
        self.ag = ag
        out.append(e.let("g", e.call(e.fld(e.v(ag), "syntax", "new"), e.tup())))

    def _shape(self, tag, arg):
        e = self.e
        return e.call(e.fld(e.v(self.ag), "shape", tag), arg)

    def string(self):
        return self._shape("string", self.e.tup())

    def bool_(self):
        return self._shape("bool", self.e.tup())

    def int_(self, bits=32, signed=True):
        e = self.e
        return self._shape(
            "int", e.rec(p("signed", e.mb.as_(e.b(signed), e.mb.types_bool())), p("bits", e.int_of(bits)))
        )

    def float_(self, bits=64):
        return self._shape("float", self.e.rec(p("bits", self.e.int_of(bits))))

    def enum(self, name, choices, doc=""):
        e = self.e
        choice_t = e.fld(e.v(self.ag), "shape", "choice_type")
        return self._shape(
            "enum",
            e.rec(
                p("name", e.s(name)),
                p("doc", e.s(doc)),
                p("choices", e.list_new(choice_t, *[e.rec(p("name", e.s(c)), p("doc", e.s(""))) for c in choices])),
            ),
        )

    def pair(self, key, value):
        return self._shape("pair", self.e.tup(key, value))

    def list_(self, elem, sep):
        e = self.e
        return self._shape("list", e.rec(p("elem", elem), p("sep", e.s(sep))))

    def group(self, level):
        return self._shape("group", self.e.v(level))

    def level(self, bind, name, doc=""):
        e = self.e
        self.out.append(e.let(bind, e.call_m(e.v("g"), "level", e.rec(p("name", e.s(name)), p("doc", e.s(doc))))))

    def positional(self, level, name, shape, doc=""):
        e = self.e
        self.out.append(
            e.call_m(e.v(level), "positional", e.rec(p("name", e.s(name)), p("doc", e.s(doc)), p("shape", shape)))
        )

    def flag(self, level, name, value=None, count="optional", scope="inherited", short=None, doc=""):
        e = self.e
        shape_t = e.fld(e.v(self.ag), "shape", "type")
        opt_shape = e.call(e.mb.types_option(), shape_t)
        opt_str = e.call(e.mb.types_option(), e.mb.types_string())
        self.out.append(
            e.call_m(
                e.v(level),
                "flag",
                e.rec(
                    p("name", e.s(name)),
                    p("doc", e.s(doc)),
                    p(
                        "value",
                        e.call_m(opt_shape, "none", e.tup()) if value is None else e.call_m(opt_shape, "some", value),
                    ),
                    p("count", e.s(count)),
                    p("scope", e.s(scope)),
                    p(
                        "short",
                        e.call_m(opt_str, "none", e.tup()) if short is None else e.call_m(opt_str, "some", e.s(short)),
                    ),
                ),
            )
        )

    def subcommands(self, level, name, choices, doc=""):
        e = self.e
        level_t = e.fld(e.v(self.ag), "level", "type")
        self.out.append(
            e.call_m(
                e.v(level),
                "subcommands",
                e.rec(
                    p("name", e.s(name)),
                    p("doc", e.s(doc)),
                    p("choices", e.list_new(level_t, *[e.v(c) for c in choices])),
                ),
            )
        )

    def break_help(self, level):
        self.out.append(self.e.call_m(self.e.v(level), "break_help", self.e.tup()))

    def token_set(self, level, token):
        self.out.append(self.e.call_m(self.e.v(level), "token_set", self.e.s(token)))

    def finish(self, root, bind="spec"):
        e = self.e
        self.out.append(e.let(bind, e.call_m(e.v("g"), "finish", e.v(root))))


def ultrathon(e, out, ag="ag"):
    """The Rust crate's readme example (its subcommands break help, as the readme's `#[vark(break_help)]`); the spec
    bound as `spec`."""
    s = Syn(e, out, ag)
    s.level("top", "ultrathon", "This is an example of a command, with explanations taken from docstrings.")
    s.level("start", "start", "Start the server.")
    s.level("restart", "restart", "Restart the server.")
    s.level("stop", "stop", "Stop all tasks, then stop the server.")
    s.flag("top", "debug", doc="Enable verbose log output")
    s.flag("top", "config", value=s.string(), scope="level", doc="Path to servers config JSON")
    s.positional("top", "server_name", s.string(), "Name of server in config to run command on")
    s.subcommands("top", "command", ["start", "restart", "stop"])
    s.positional("restart", "message", s.string(), "Message to send users before restarting.")
    s.positional("stop", "message", s.string(), "Message to send users before stopping.")
    s.flag("stop", "force", doc="Force the server to stop even if there are pending tasks.")
    for level in ["start", "restart", "stop"]:
        s.break_help(level)
    s.finish("top")
    return s


def tool(e, out, ag="ag"):
    """Every node kind, count, scope, list form, group and enum; the spec bound as `spec`:

    tool [--verbose|-v] [--tag S]... [--define K=N]... [--limit N] <mode> <ports> <action>
      mode: red|green|blue; ports: uint16 comma list; --limit has the level scope (not past `action`)
    draw [--scale F] <size> <points>...      size a group `box` (<w> <h>, uint8), points groups `point`
      point: <x> <y> [--label S]              (int32)
    files --owner S [--recursive|-r] <follow> <env> <dirs>...
      follow: true|false; env: K=V comma list (a map); dirs: strings to the end; files breaks help
    """
    s = Syn(e, out, ag)
    s.level("top", "tool", "A tool.")
    s.level("draw", "draw", "Draw points.")
    s.level("box", "box", "A size.")
    s.level("point", "point", "A point.")
    s.level("files", "files", "List files.")
    s.flag("top", "verbose", short="v", doc="Say more")
    s.flag("top", "tag", value=s.string(), count="repeated", doc="Tags")
    s.flag("top", "define", value=s.pair(s.string(), s.int_()), count="repeated", scope="level", doc="Definitions")
    s.flag("top", "limit", value=s.int_(), scope="level", doc="A limit")
    s.positional("top", "mode", s.enum("color", ["red", "green", "blue"], "A color"), "The mode")
    s.positional("top", "ports", s.list_(s.int_(16, False), "comma"), "Ports")
    s.subcommands("top", "action", ["draw", "files"], "What to do")
    s.flag("draw", "scale", value=s.float_(), doc="Scale")
    s.positional("draw", "size", s.group("box"), "The size")
    s.positional("draw", "points", s.list_(s.group("point"), "space"), "The points")
    s.positional("box", "w", s.int_(8, False))
    s.positional("box", "h", s.int_(8, False))
    s.positional("point", "x", s.int_())
    s.positional("point", "y", s.int_())
    s.flag("point", "label", value=s.string(), doc="A label")
    s.flag("files", "owner", value=s.string(), count="required", doc="The owner")
    s.flag("files", "recursive", short="r", doc="Recurse")
    s.positional("files", "follow", s.bool_(), "Follow links")
    s.positional("files", "env", s.list_(s.pair(s.string(), s.string()), "comma"), "Environment")
    s.positional("files", "dirs", s.list_(s.string(), "space"), "Directories")
    s.break_help("files")
    s.finish("top")
    return s


def chat(e, out, ag="ag"):
    """A chat app's commands, typed after a prompt: subcommands whose tokens are `/join`, `/msg` and `/quit`; the spec
    bound as `spec`."""
    s = Syn(e, out, ag)
    s.level("top", "chat", "Chat commands.")
    s.level("join", "join", "Join a room.")
    s.level("msg", "msg", "Message someone.")
    s.level("quit", "quit", "Leave.")
    for level in ["join", "msg", "quit"]:
        s.token_set(level, "/" + level)
    s.subcommands("top", "command", ["join", "msg", "quit"])
    s.positional("join", "room", s.string(), "The room")
    s.positional("msg", "to", s.string(), "Who")
    s.positional("msg", "text", s.list_(s.string(), "space"), "What")
    s.flag("msg", "urgent", short="u", doc="Ring their bell")
    s.finish("top")
    return s


# The syntaxes `finish` must reject (or the builder at once): name -> statements over a `Syn`.
def _dup_node(s):
    s.level("top", "top")
    s.positional("top", "a", s.string())
    s.positional("top", "a", s.string())
    s.finish("top")


def _inherited_conflict(s):
    s.level("top", "top")
    s.level("sub", "sub")
    s.flag("top", "verbose")
    s.subcommands("top", "cmd", ["sub"])
    s.flag("sub", "verbose")
    s.finish("top")


def _sub_not_last(s):
    s.level("top", "top")
    s.level("sub", "sub")
    s.subcommands("top", "cmd", ["sub"])
    s.positional("top", "after", s.string())
    s.finish("top")


def _comma_of_lists(s):
    s.level("top", "top")
    s.positional("top", "a", s.list_(s.list_(s.int_(), "comma"), "comma"))
    s.finish("top")


def _space_then_positional(s):
    s.level("top", "top")
    s.positional("top", "files", s.list_(s.string(), "space"))
    s.positional("top", "last", s.string())
    s.finish("top")


def _pair_key(s):
    s.level("top", "top")
    s.flag("top", "define", value=s.pair(s.pair(s.string(), s.string()), s.string()), count="repeated")
    s.finish("top")


def _help_flag(s):
    s.level("top", "top")
    s.flag("top", "hide", short="h")
    s.finish("top")


def _reused_level(s):
    s.level("top", "top")
    s.level("pt", "pt")
    s.positional("pt", "x", s.int_())
    s.positional("top", "a", s.group("pt"))
    s.positional("top", "b", s.group("pt"))
    s.finish("top")


def _group_overlap(s):
    """A space list of groups whose last positional is a space list: its ints run into the next group's."""
    s.level("top", "top")
    s.level("pt", "pt")
    s.positional("pt", "x", s.int_())
    s.positional("pt", "more", s.list_(s.int_(), "space"))
    s.positional("top", "pts", s.list_(s.group("pt"), "space"))
    s.finish("top")


REJECTED = {
    "dup-node": _dup_node,
    "inherited-conflict": _inherited_conflict,
    "sub-not-last": _sub_not_last,
    "comma-of-lists": _comma_of_lists,
    "space-then-positional": _space_then_positional,
    "pair-key": _pair_key,
    "help-flag": _help_flag,
    "reused-level": _reused_level,
    "group-overlap": _group_overlap,
}
