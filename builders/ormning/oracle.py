"""The Rust programs printing what the original crate (good-ormning-core 0.8.1) makes of the `<dialect>_spec.py`
cases: the `.expected` files of tests/ormning/.

    python3 -m builders.ormning.oracle DIALECT DIR CRATE_SRC     (from the ecosystem root)

writes a cargo project into DIR depending on the crate source at CRATE_SRC (an unpacked good-ormning-core-0.8.1), its
program made by `<dialect>_oracle.main_rust()`; `cargo run` in DIR prints the expected log of the dialect's test module
(`== <case>` headers separate the cases)."""

import importlib
import json
import sys
from pathlib import Path


def rust_string(text):
    return json.dumps(text)


CARGO = """[package]
name = "orm-oracle"
version = "0.1.0"
edition = "2021"

[[bin]]
name = "oracle"
path = "src/main.rs"

[dependencies]
good-ormning-core = { path = "%s", features = ["chrono"] }
chrono = "0.4"
rpds = "1"
"""


def main():
    dialect = sys.argv[1]
    out = Path(sys.argv[2])
    crate = sys.argv[3]
    (out / "src").mkdir(parents=True, exist_ok=True)
    (out / "Cargo.toml").write_text(CARGO % crate)
    module = importlib.import_module(__package__ + "." + dialect + "_oracle")
    (out / "src" / "main.rs").write_text(module.main_rust())


if __name__ == "__main__":
    main()
