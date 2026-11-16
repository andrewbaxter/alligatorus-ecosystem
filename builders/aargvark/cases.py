"""The cases every target's aargvark test runs over the shared syntaxes (fixture.py: `u` the readme's, `t` tool's,
`c` chat's): parse cases (tokens, mode) per syntax, and line cases (syntax, text, cursor). Each target's test logs
the same text for them (aargvark-text.atz's `gen_debug` of each result), so one expected output serves all."""

# (syntax, tokens, mode) parse cases.
U_CASES = [
    (["prod", "start"], "run"),
    (["--debug", "prod", "stop", "bye", "--force"], "run"),
    (["prod", "--config", "c.json", "restart", "soon"], "run"),
    (["prod", "stop", "--config", "c.json", "m"], "run"),
    (["prod", "stop", "--debug", "m"], "run"),
    (["-h"], "run"),
    (["prod", "stop", "--help"], "run"),
    (["prod"], "run"),
    (["prod", "bogus"], "run"),
    (["prod", "start", "extra"], "run"),
    (["--debug", "--debug", "prod", "start"], "run"),
    (["prod", "--config"], "run"),
    ([], "complete_empty"),
    (["prod", "st"], "complete_partial"),
    (["prod", "--c"], "complete_partial"),
    (["prod", "stop", "m"], "complete_empty"),
    (["prod", "--config"], "complete_empty"),
]
T_CASES = [
    (["red", "80,443", "draw", "3", "4", "1", "2", "5", "6"], "run"),
    (
        [
            "-v",
            "green",
            "--tag",
            "a",
            "1",
            "--define",
            "x=5",
            "--tag",
            "b",
            "--define",
            "y=-2",
            "files",
            "--owner",
            "me",
        ]
        + ["true", "A=1,B=2", "d1", "-r", "d2"],
        "run",
    ),
    (["blue", "1", "draw", "--scale", "1.5", "2", "3", "7", "8", "--label", "p", "--verbose", "9", "10"], "run"),
    (["red", "1", "draw", "--limit", "3", "1", "1"], "run"),
    (["red", "1", "--limit", "3", "draw", "1", "1"], "run"),
    (["red", "1,x", "draw", "1", "1"], "run"),
    (["red", "70000", "draw", "1", "1"], "run"),
    (["red", "1", "files", "true", "A=1"], "run"),
    (["red", "1", "--define", "a=1", "--define", "a=2", "draw", "1", "1"], "run"),
    (["purple", "1", "draw", "1", "1"], "run"),
    (["red", "1", "draw", "1", "1", "--bogus"], "run"),
    (["red", "1", "files", "--owner", "a", "--owner", "b", "true", "X=1"], "run"),
    (["red", "1", "draw", "--scale", "x", "1", "1"], "run"),
    (["red", "1", "draw", "1", "1", "2", "-h"], "run"),
    (["-h"], "run"),
    (["red", "1", "files", "--owner", "o", "false", "K=V,K=W"], "run"),
    (["red", "1", "files", "--owner", "o", "false", "KV"], "run"),
    (["r"], "complete_partial"),
    (["red", "1"], "complete_empty"),
    (["red", "1", "draw", "1", "1"], "complete_empty"),
    (["red", "1", "files", "--owner", "x", "t"], "complete_partial"),
    (["red", "1", "draw", "1", "1", "2", "3", "--l"], "complete_partial"),
    ([], "complete_empty"),
]
C_CASES = [
    (["/join", "#rust"], "run"),
    (["/msg", "bob", "hello", "there", "-u"], "run"),
    (["/msg", "bob"], "run"),
    (["/quit"], "run"),
    (["/bogus"], "run"),
    (["-h"], "run"),
    (["/m"], "complete_partial"),
    (["/msg", "bob", "--"], "complete_partial"),
]
# (syntax, text, cursor) line cases, split with the syntax's line function; completions also parsed.
LINE_CASES = [
    ("u", "prod stop 'bye now'", -1),
    ("u", 'a "b \\" c" d\\ e', -1),
    ("u", "prod st", 7),
    ("u", "prod ", 5),
    ("u", "prod 'unclosed", -1),
    ("u", "prod 'un", 8),
    ("u", "a ''", -1),
    ("u", "prod stop", 4),
    ("u", "  --debug prod   stop  ", -1),
    ("c", "/msg bob hello world", -1),
    ("c", "/ms", 3),
    ("c", "/join ", 6),
]

# Each syntax's cases, by its prefix in the tests.
PARSE_CASES = [("u", U_CASES), ("t", T_CASES), ("c", C_CASES)]
