"""Case-spec helpers shared by the good-ormning `<dialect>_spec.py` case lists."""


def rename_versions(swap, reverse):
    """The crate test's `rename_versions`."""
    first_name, second_name, third_name = ("c", "b", "a") if reverse else ("a", "b", "c")
    first_version = [
        ("table", "t"),
        ("field", "t", first_name, ("i32",)),
        ("field", "t", second_name, ("i32",)),
        ("index", "t", "i" + first_name, [first_name], False, None),
        ("index", "t", "i" + second_name, [second_name], False, None),
        ("table", "t" + first_name),
        ("field", "t" + first_name, "x", ("i32",)),
        ("table", "t" + second_name),
        ("field", "t" + second_name, "x", ("i32",)),
    ]
    if swap:
        second_version = [
            ("table", "t"),
            ("field", "t", first_name, ("i32", ("renamed", second_name))),
            ("field", "t", second_name, ("i32", ("renamed", first_name))),
            ("index", "t", "i" + first_name, [first_name], False, "i" + second_name),
            ("index", "t", "i" + second_name, [second_name], False, "i" + first_name),
            ("table", "t" + first_name, "t" + second_name),
            ("field", "t" + first_name, "x", ("i32",)),
            ("table", "t" + second_name, "t" + first_name),
            ("field", "t" + second_name, "x", ("i32",)),
        ]
    else:
        second_version = [
            ("table", "t"),
            ("field", "t", second_name, ("i32", ("renamed", first_name))),
            ("field", "t", third_name, ("i32", ("renamed", second_name))),
            ("index", "t", "i" + second_name, [second_name], False, "i" + first_name),
            ("index", "t", "i" + third_name, [third_name], False, "i" + second_name),
            ("table", "t" + second_name, "t" + first_name),
            ("field", "t" + second_name, "x", ("i32",)),
            ("table", "t" + third_name, "t" + second_name),
            ("field", "t" + third_name, "x", ("i32",)),
        ]
    return [first_version, second_version]
