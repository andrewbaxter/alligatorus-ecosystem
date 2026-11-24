"""The bundled time zone database's build (tzdb.py): the IANA sources compiled by zic_compiler.py's `zic_compile` and
arranged as jiff_tzdb arranges its table. Dynamic-only (`KITS`): it runs as jiff_tzdb.atz compiles, once (over
jiff_dynamic_build.atz, kit_dynamic.FILE_BUILD); jiff_tzdb.atz flattens the result into the three
primitive lists every kit reads (tzdb_module.flat_lets): the dynamic kit as constants, the others as data.

`tzdb_bundle_compile(files)`: the outputs of `zic_compile(files)` sorted by name ASCII case-insensitively (jiff_tzdb's
order, which its binary search needs; zic's is by bytes), each name's TZif data stored once per distinct content (a
link's data is its target's, so links share it; jiff_tzdb dedups its data the same way): `names` and `index` (the
`tzifs` entry of each name) in that order, `tzifs` in the order of their first name."""

from .spec import list_, struct
from .text import TEXT
from .tzif import BYTES
from .zicc_lang import zicc_function

KITS = ["dynamic"]

LIST_TEXT = list_(TEXT)
LIST_BYTES = list_(BYTES)
LIST_I64 = list_("i64")
struct("tzdb_bundle", ("names", LIST_TEXT), ("tzifs", LIST_BYTES), ("index", LIST_I64))

zicc_function(
    "tzdb_bundle_sorted(outputs: list_zicc_output) -> list_i64",
    r"""
    // the outputs' indices ordered by name, ASCII case-insensitively (a bottom-up merge sort)
    let count = len(outputs);
    let order = newlist(i64);
    let merged = newlist(i64);
    for fill (let i = 0; i < count; i = i + 1) { push(order, i); push(merged, i); }
    for widths (let width = 1; width < count; width = width * 2) {
        for runs (let run_start = 0; run_start < count; run_start = run_start + 2 * width) {
            let run_middle = run_start + width < count ? run_start + width : count;
            let run_end = run_start + 2 * width < count ? run_start + 2 * width : count;
            let left = run_start;
            let right = run_middle;
            for merge (let position = run_start; position < run_end; position = position + 1) {
                let first = left < run_middle
                    && (right >= run_end
                        || tzdb_cmp_ignore_ascii_case(outputs[order[left]].name, outputs[order[right]].name) <= 0i8);
                if (first) {
                    merged[position] = order[left];
                    left = left + 1;
                } else {
                    merged[position] = order[right];
                    right = right + 1;
                }
            }
        }
        for back (let i = 0; i < count; i = i + 1) { order[i] = merged[i]; }
    }
    return order;
    """,
)

zicc_function(
    "tzdb_bundle_compile(files: list_text) -> tzdb_bundle !",
    r"""
    let outputs = zic_compile(files);
    let order = tzdb_bundle_sorted(outputs);
    let names = newlist(text);
    let tzifs = newlist(bytes);
    let index = newlist(i64);
    for each (let i = 0; i < len(order); i = i + 1) {
        let output = outputs[order[i]];
        push(names, output.name);
        // the stored data with the same bytes, else this one's, stored
        let found = block find {
            for stored (let j = 0; j < len(tzifs); j = j + 1) {
                if (bytes_equal(tzifs[j], output.tzif)) { yield find j; }
            }
            push(tzifs, output.tzif);
            yield find len(tzifs) - 1;
        };
        push(index, found);
    }
    return tzdb_bundle{names: names, tzifs: tzifs, index: index};
    """,
)


CASES = []
