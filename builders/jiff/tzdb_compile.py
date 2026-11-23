"""The bundled time zone database's build (tzdb.py): the IANA sources compiled by zic_compiler.py's `zic_compile` and
arranged as jiff-tzdb arranges its table. Dynamic-only (`KITS`): it runs as jiff-tzdb.atz compiles, once (over
jiff-dynamic-build.atz, kit_dynamic.FILE_BUILD); jiff-tzdb.atz flattens the result into the three
primitive lists every kit reads (tzdb_module.flat_lets): the dynamic kit as constants, the others as data.

`tzdb_bundle_compile(files)`: the outputs of `zic_compile(files)` sorted by name ASCII case-insensitively (jiff-tzdb's
order, which its binary search needs; zic's is by bytes), each name's TZif data stored once per distinct content (a
link's data is its target's, so links share it; jiff-tzdb dedups its data the same way): `names` and `index` (the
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
    "tzdb_bundle_sorted(out: list_zicc_output) -> list_i64",
    r"""
    // the outputs' indices ordered by name, ASCII case-insensitively (a bottom-up merge sort)
    let n = len(out);
    let idx = newlist(i64);
    let tmp = newlist(i64);
    for fill (let i = 0; i < n; i = i + 1) { push(idx, i); push(tmp, i); }
    for widths (let w = 1; w < n; w = w * 2) {
        for runs (let lo = 0; lo < n; lo = lo + 2 * w) {
            let mid = lo + w < n ? lo + w : n;
            let hi = lo + 2 * w < n ? lo + 2 * w : n;
            let a = lo;
            let b = mid;
            for merge (let k = lo; k < hi; k = k + 1) {
                let first = a < mid
                    && (b >= hi || tzdb_cmp_ignore_ascii_case(out[idx[a]].name, out[idx[b]].name) <= 0i8);
                if (first) { tmp[k] = idx[a]; a = a + 1; } else { tmp[k] = idx[b]; b = b + 1; }
            }
        }
        for back (let i = 0; i < n; i = i + 1) { idx[i] = tmp[i]; }
    }
    return idx;
    """,
)

zicc_function(
    "tzdb_bundle_compile(files: list_text) -> tzdb_bundle !",
    r"""
    let out = zic_compile(files);
    let order = tzdb_bundle_sorted(out);
    let names = newlist(text);
    let tzifs = newlist(bytes);
    let index = newlist(i64);
    for each (let i = 0; i < len(order); i = i + 1) {
        let o = out[order[i]];
        push(names, o.name);
        // the stored data with the same bytes, else this one's, stored
        let found = block find {
            for stored (let j = 0; j < len(tzifs); j = j + 1) {
                if (bytes_eq(tzifs[j], o.tzif)) { yield find j; }
            }
            push(tzifs, o.tzif);
            yield find len(tzifs) - 1;
        };
        push(index, found);
    }
    return tzdb_bundle{names: names, tzifs: tzifs, index: index};
    """,
)


CASES = []
