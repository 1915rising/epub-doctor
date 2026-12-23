# epub-doctor

A stdlib-only Python CLI that sanity-checks EPUB files before they
go into a reader, a store, a pipeline, or a bug report. It catches
the packaging mistakes that make readers fail with unhelpful errors
or quietly drop content: a compressed mimetype, a container that
points at a missing package document, manifest entries for files
that are not in the archive, and spine references to items that do
not exist.

## Usage

```bash
python3 epub_doctor.py book.epub
python3 epub_doctor.py books/
python3 epub_doctor.py --format json book.epub
python3 epub_doctor.py --strict book.epub
```

Folders are scanned recursively for `.epub` files.

## Checks

- The file is a readable zip archive.
- A `mimetype` entry is present, is the first entry in the archive,
  is stored (not compressed), and its content is exactly
  `application/epub+zip`.
- `META-INF/container.xml` is present, parses as XML, and its
  rootfile points at a file that is in the archive.
- The OPF package document parses as XML and has a manifest and a
  spine.
- Every manifest item has an id and an href, ids are not duplicated,
  and every href (URL-decoded and resolved relative to the OPF)
  points at a file in the archive.
- Every spine itemref resolves to a manifest item id.
- NCX and nav presence is noted in the summary. Having neither is a
  warning, and so is having only one of the two.
- Files in the archive that no manifest item points at are warnings.
  The mimetype entry, the OPF itself, and everything under
  `META-INF/` are not counted here.

Errors fail the run. Warnings are reported but do not fail the run
unless `--strict` is given.

## Exit codes

- `0` - no errors (warnings may still be printed)
- `1` - at least one error in a readable archive, or any warning
  under `--strict`
- `2` - the input is not an EPUB or cannot be read: a missing file,
  an empty file, a file that is not a zip archive, or a zip with no
  EPUB markers (no mimetype entry and no container.xml)

## Tests

```bash
python3 -m pytest tests
```

The tests build small synthetic EPUBs in a temp folder, one clean
EPUB 2 book with an NCX and one clean EPUB 3 book with a nav
document, then break one thing at a time: each mimetype defect, each
container defect, malformed OPF, dangling manifest hrefs, duplicate
manifest ids, unknown spine idrefs, unmanifested files, and the CLI
exit codes and JSON output.

## Tested envelope

- Python 3.10+ on Linux, standard library only, no dependencies.
- Verified against synthetic EPUB 2 (NCX) and EPUB 3 (nav) fixtures
  built by the test suite. It has not been run against a large
  catalogue of real-world books.
- This is a structural packaging checker, not a full EPUB
  validator: it does not check metadata completeness, content
  document validity, CSS, media overlays, encryption, signatures,
  or reading-system conformance, and it does not follow external
  references.
- It reads files only. It does not modify, convert, or repair EPUB
  files.

## License

MIT
