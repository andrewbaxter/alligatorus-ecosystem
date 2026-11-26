# Compression: inflate, CRC-32 and a zip reader

Project `compress` (`builders/compress/`, `code/compress/`, `tests/compress/`): dynamic-target libraries over
`list(ubyte)` (the representation the jvm class file decoder takes, so a class read out of a jar feeds it with no
conversion). Written for the java target's jar dependencies (a jar is opened, its central directory read, its
`.class` entries inflated and decoded; `app` re-emits dependency entries verbatim), usable by anything else that
meets a deflate stream or a zip.

Errors are thrown, never panicked: each module has `error.type` (`{kind, offset}`, `offset` the input byte reached),
`error.kind_type` (a union with a variant per failure, its payload what that failure knows), `error.kind_name(kind)`
and `error.text(err)` for people. Tests match the kind structurally, never the text.

## crc32.atz

`crc32(bytes)` -> uint: the zip and PNG polynomial over a 256-entry table made once at the module level.
jvm-jar.atz imports and re-exports it (the writer and the reader share one primitive).

## inflate.atz

`inflate(bytes)` -> bytes: RFC 1951 raw deflate (no zlib or gzip header), every block through the final one: stored,
fixed Huffman and dynamic Huffman blocks (the code length code with repeat codes 16/17/18, the 29 length and 30
distance codes with their extra bits, copies overlapping their own output). A port of zlib's puff: canonical codes as
a count per length plus the symbols in code order, decoded a bit at a time, a `state` object holding the bit buffer,
the input position and the output, the block decoders being functions over it. zlib's acceptance rules: a code set
must be complete unless it is a single code of length one; the code length code must be complete.

Error kinds: `truncated`, `block_type`, `stored_length`, `code_counts`, `code_lengths`, `oversubscribed`,
`incomplete`, `bad_code`, `distance {distance, available}`.

Not done: no zlib/gzip wrappers (Adler-32, gzip header), no streaming (the whole input is a list, the whole output is
returned), no deflate (compression): the writers emit stored entries/blocks.

## zip-read.atz

Reads an archive from its end, as zip readers do: `entries(bytes)` -> map(str, entry) finds the end of central
directory record (scanning back over a comment), reads the central directory and yields each `entry {name, method,
flags, crc: uint, csize, usize, local_offset, extra_len, comment_len}` by name in directory order.
`entry_raw((bytes, entry))` -> bytes is the data as stored (located through the local header's own name and extra
lengths): with `method`, `crc`, `csize` and `usize` it is everything a writer needs to re-emit the entry without
inflating. `entry_bytes((bytes, entry))` -> bytes decodes it (method 0 as it is, method 8 through inflate.atz) and
checks `usize` and the CRC-32. Data descriptors are never read (the directory holds every size and CRC).

Error kinds: `truncated`, `no_end_record`, `zip64`, `split` (multi-disk), `signature`, `encrypted`, `method
{method}`, `size`, `crc {expected, found}`, `name` (not UTF-8, or repeated), `inflate {error}` (inflate.atz's).

Not supported, by design (captured errors): ZIP64 (sizes, offsets or counts at their sentinels, or a ZIP64 end record
locator), encryption (general purpose flag bit 0), multi-disk archives, any method but 0 and 8, archives over
2^31 - 1 bytes.

## Tests

| test | what |
|---|---|
| `tests/compress/inflate-test.att` | streams made by Python's zlib as the module is built (stored, fixed, dynamic, several blocks with a sync flush, the empty input) decoded and compared (bytes and CRC-32); malformed streams (reserved block type, truncated, bad stored length, over-subscribed and incomplete code sets, a copy from before the output) each failing with the expected kind |
| `tests/compress/zip-read-test.att` | the committed jar `tests/compress/zip-read-fixture.jar` (`javac` + `jar`: deflated class, manifest, resource, stored directories) and a zipfile-made archive with a comment, every entry's stored and decoded data compared with Python's reading; the jar damaged twelve ways, each failing with the expected kind |

The builders embed the fixtures as hex string constants decoded as the module compiles (`builders/compress/test_utilities.py`);
the zlib-made streams depend on the building Python's zlib output (a different zlib would regenerate the modules).
