"""Case-spec helpers shared by the good-ormning `<dialect>_spec.py` case lists."""


def rename_versions(swap, reverse):
    """The crate test's `rename_versions`."""
    n0, n1, n2 = ("c", "b", "a") if reverse else ("a", "b", "c")
    v0 = [
        ("table", "t"),
        ("field", "t", n0, ("i32",)),
        ("field", "t", n1, ("i32",)),
        ("index", "t", "i" + n0, [n0], False, None),
        ("index", "t", "i" + n1, [n1], False, None),
        ("table", "t" + n0),
        ("field", "t" + n0, "x", ("i32",)),
        ("table", "t" + n1),
        ("field", "t" + n1, "x", ("i32",)),
    ]
    if swap:
        v1 = [
            ("table", "t"),
            ("field", "t", n0, ("i32", ("renamed", n1))),
            ("field", "t", n1, ("i32", ("renamed", n0))),
            ("index", "t", "i" + n0, [n0], False, "i" + n1),
            ("index", "t", "i" + n1, [n1], False, "i" + n0),
            ("table", "t" + n0, "t" + n1),
            ("field", "t" + n0, "x", ("i32",)),
            ("table", "t" + n1, "t" + n0),
            ("field", "t" + n1, "x", ("i32",)),
        ]
    else:
        v1 = [
            ("table", "t"),
            ("field", "t", n1, ("i32", ("renamed", n0))),
            ("field", "t", n2, ("i32", ("renamed", n1))),
            ("index", "t", "i" + n1, [n1], False, "i" + n0),
            ("index", "t", "i" + n2, [n2], False, "i" + n1),
            ("table", "t" + n1, "t" + n0),
            ("field", "t" + n1, "x", ("i32",)),
            ("table", "t" + n2, "t" + n1),
            ("field", "t" + n2, "x", ("i32",)),
        ]
    return [v0, v1]
