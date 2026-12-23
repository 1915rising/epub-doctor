import json
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from epub_doctor import check_file, main

CONTAINER = """<?xml version="1.0" encoding="utf-8"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles>
    <rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>
  </rootfiles>
</container>
"""

OPF2 = """<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://www.idpf.org/2007/opf" unique-identifier="bookid" version="2.0">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
    <dc:identifier id="bookid">urn:uuid:test</dc:identifier>
    <dc:title>Test Book</dc:title>
    <dc:language>en</dc:language>
  </metadata>
  <manifest>
    <item id="ch1" href="ch1.xhtml" media-type="application/xhtml+xml"/>
    <item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>
  </manifest>
  <spine toc="ncx">
    <itemref idref="ch1"/>
  </spine>
</package>
"""

OPF3 = """<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://www.idpf.org/2007/opf" unique-identifier="bookid" version="3.0">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
    <dc:identifier id="bookid">urn:uuid:test</dc:identifier>
    <dc:title>Test Book</dc:title>
    <dc:language>en</dc:language>
    <meta property="dcterms:modified">2024-01-01T00:00:00Z</meta>
  </metadata>
  <manifest>
    <item id="ch1" href="ch1.xhtml" media-type="application/xhtml+xml"/>
    <item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>
  </manifest>
  <spine>
    <itemref idref="ch1"/>
  </spine>
</package>
"""

CH1 = "<html xmlns='http://www.w3.org/1999/xhtml'><body><p>hi</p></body></html>"
NCX = "<ncx xmlns='http://www.daisy.org/z3986/2005/ncx/'><navMap/></ncx>"
NAV = "<html xmlns='http://www.w3.org/1999/xhtml'><body><nav/></body></html>"


def build(tmp_path, name="book.epub", opf=OPF2, container=CONTAINER,
          mimetype=b"application/epub+zip", mimetype_first=True,
          mimetype_compression=zipfile.ZIP_STORED, include_mimetype=True,
          extra=None, skip=(), opf_path="OEBPS/content.opf"):
    """Write a synthetic EPUB. Entries are added in a fixed order."""
    p = tmp_path / name
    entries = []
    if include_mimetype:
        entries.append(("mimetype", mimetype, mimetype_compression))
    entries.append(("META-INF/container.xml", container, zipfile.ZIP_DEFLATED))
    entries.append((opf_path, opf, zipfile.ZIP_DEFLATED))
    entries.append(("OEBPS/ch1.xhtml", CH1, zipfile.ZIP_DEFLATED))
    entries.append(("OEBPS/toc.ncx", NCX, zipfile.ZIP_DEFLATED))
    entries.append(("OEBPS/nav.xhtml", NAV, zipfile.ZIP_DEFLATED))
    if extra:
        entries.extend(extra)
    if not mimetype_first and include_mimetype:
        entries = entries[1:] + entries[:1]
    with zipfile.ZipFile(p, "w") as zf:
        for arcname, data, comp in entries:
            if arcname in skip:
                continue
            info = zipfile.ZipInfo(arcname)
            info.compress_type = comp
            zf.writestr(info, data)
    return p


def messages(issues):
    return " | ".join(i.message for i in issues)


def errors(issues):
    return [i for i in issues if i.level == "error"]


def warnings(issues):
    return [i for i in issues if i.level == "warning"]


# clean books

def test_clean_epub2_is_clean(tmp_path):
    summary, issues, fatal = check_file(build(tmp_path, skip=("OEBPS/nav.xhtml",)))
    assert not fatal
    assert errors(issues) == []
    assert summary["opf"] == "OEBPS/content.opf"
    assert summary["manifest_items"] == 2
    assert summary["spine_items"] == 1
    assert summary["has_ncx"] is True


def test_clean_epub3_nav_book_has_no_errors(tmp_path):
    summary, issues, fatal = check_file(build(
        tmp_path, opf=OPF3, skip=("OEBPS/toc.ncx",)))
    assert not fatal
    assert errors(issues) == []
    assert summary["has_nav"] is True
    assert summary["has_ncx"] is False


def test_clean_cli_exit_zero(tmp_path):
    p = build(tmp_path, skip=("OEBPS/nav.xhtml",))
    assert main([str(p)]) == 0


# not an EPUB / unreadable: exit 2 class

def test_not_a_zip_is_fatal(tmp_path):
    p = tmp_path / "book.epub"
    p.write_bytes(b"this is not a zip at all")
    _, issues, fatal = check_file(p)
    assert fatal
    assert "not a zip" in messages(issues)


def test_empty_file_is_fatal(tmp_path):
    p = tmp_path / "book.epub"
    p.write_bytes(b"")
    _, _, fatal = check_file(p)
    assert fatal


def test_plain_zip_without_epub_markers_is_fatal(tmp_path):
    p = tmp_path / "book.epub"
    with zipfile.ZipFile(p, "w") as zf:
        zf.writestr("hello.txt", "hello")
    _, _, fatal = check_file(p)
    assert fatal


def test_missing_file_cli_exit_two(tmp_path):
    assert main([str(tmp_path / "nope.epub")]) == 2


def test_not_a_zip_cli_exit_two(tmp_path):
    p = tmp_path / "book.epub"
    p.write_bytes(b"plain text")
    assert main([str(p)]) == 2


# mimetype defects

def test_mimetype_missing(tmp_path):
    _, issues, fatal = check_file(build(tmp_path, include_mimetype=False))
    assert not fatal
    assert "mimetype entry is missing" in messages(issues)


def test_mimetype_not_first(tmp_path):
    _, issues, _ = check_file(build(tmp_path, mimetype_first=False))
    assert "not the first entry" in messages(issues)


def test_mimetype_compressed(tmp_path):
    _, issues, _ = check_file(build(
        tmp_path, mimetype_compression=zipfile.ZIP_DEFLATED))
    assert "not stored" in messages(issues)


def test_mimetype_wrong_content(tmp_path):
    _, issues, _ = check_file(build(tmp_path, mimetype=b"text/plain"))
    assert "mimetype content" in messages(issues)


def test_mimetype_trailing_newline_is_wrong_content(tmp_path):
    _, issues, _ = check_file(build(tmp_path, mimetype=b"application/epub+zip\n"))
    assert "mimetype content" in messages(issues)


# container defects

def test_container_missing(tmp_path):
    _, issues, _ = check_file(build(tmp_path, skip=("META-INF/container.xml",)))
    assert "container.xml is missing" in messages(issues)


def test_container_malformed(tmp_path):
    _, issues, _ = check_file(build(tmp_path, container="<container><oops>"))
    assert "container.xml does not parse" in messages(issues)


def test_container_no_rootfile(tmp_path):
    bad = ("<?xml version='1.0'?>"
           "<container xmlns='urn:oasis:names:tc:opendocument:xmlns:container'>"
           "<rootfiles/></container>")
    _, issues, _ = check_file(build(tmp_path, container=bad))
    assert "no rootfile" in messages(issues)


def test_container_rootfile_not_in_archive(tmp_path):
    bad = CONTAINER.replace("OEBPS/content.opf", "OEBPS/missing.opf")
    _, issues, _ = check_file(build(tmp_path, container=bad))
    assert "not in the archive" in messages(issues)


# OPF defects

def test_opf_malformed(tmp_path):
    _, issues, _ = check_file(build(tmp_path, opf="<package><oops>"))
    assert "OPF does not parse" in messages(issues)


def test_opf_no_manifest(tmp_path):
    opf = OPF2.replace("<manifest>", "<x-manifest>").replace(
        "</manifest>", "</x-manifest>")
    _, issues, _ = check_file(build(tmp_path, opf=opf))
    assert "no manifest" in messages(issues)


def test_opf_no_spine(tmp_path):
    opf = OPF2.replace("<spine toc=\"ncx\">", "<x-spine>").replace(
        "</spine>", "</x-spine>")
    _, issues, _ = check_file(build(tmp_path, opf=opf))
    assert "no spine" in messages(issues)


# manifest and spine cross references

def test_manifest_href_missing_file(tmp_path):
    opf = OPF2.replace('href="ch1.xhtml"', 'href="gone.xhtml"')
    _, issues, _ = check_file(build(tmp_path, opf=opf))
    assert "gone.xhtml" in messages(issues)
    assert errors(issues)


def test_manifest_duplicate_id(tmp_path):
    opf = OPF2.replace(
        '<item id="ncx" href="toc.ncx"',
        '<item id="ch1" href="toc.ncx"')
    _, issues, _ = check_file(build(tmp_path, opf=opf))
    assert "duplicate id 'ch1'" in messages(issues)


def test_manifest_item_no_href(tmp_path):
    opf = OPF2.replace(' href="ch1.xhtml"', "")
    _, issues, _ = check_file(build(tmp_path, opf=opf))
    assert "has no href" in messages(issues)


def test_spine_idref_unknown(tmp_path):
    opf = OPF2.replace('idref="ch1"', 'idref="nope"')
    _, issues, _ = check_file(build(tmp_path, opf=opf))
    assert "spine idref 'nope'" in messages(issues)


def test_manifest_href_url_encoded_and_relative(tmp_path):
    opf = OPF2.replace('href="ch1.xhtml"', 'href="ch%31.xhtml"')
    _, issues, _ = check_file(build(tmp_path, skip=("OEBPS/nav.xhtml",), opf=opf))
    assert errors(issues) == []


# NCX / nav noting and unmanifested files: warnings, not errors

def test_no_ncx_no_nav_warns(tmp_path):
    opf = OPF2.replace(
        '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>', "")
    opf = opf.replace(' toc="ncx"', "")
    _, issues, _ = check_file(build(
        tmp_path, opf=opf, skip=("OEBPS/toc.ncx", "OEBPS/nav.xhtml")))
    assert errors(issues) == []
    assert "no NCX and no nav" in messages(issues)


def test_unmanifested_file_warns_but_passes(tmp_path):
    p = build(tmp_path, skip=("OEBPS/nav.xhtml",),
              extra=[("OEBPS/stray.txt", "stray", zipfile.ZIP_DEFLATED)])
    _, issues, _ = check_file(p)
    assert errors(issues) == []
    assert "not listed in the manifest" in messages(issues)
    assert main([str(p)]) == 0


def test_unmanifested_file_fails_under_strict(tmp_path):
    p = build(tmp_path, skip=("OEBPS/nav.xhtml",),
              extra=[("OEBPS/stray.txt", "stray", zipfile.ZIP_DEFLATED)])
    assert main(["--strict", str(p)]) == 1


def test_meta_inf_files_are_not_unmanifested(tmp_path):
    p = build(tmp_path, skip=("OEBPS/nav.xhtml",),
              extra=[("META-INF/encryption.xml", "<encryption/>",
                      zipfile.ZIP_DEFLATED)])
    _, issues, _ = check_file(p)
    assert "encryption.xml" not in messages(issues)


# CLI behaviour

def test_problem_book_cli_exit_one(tmp_path):
    p = build(tmp_path, mimetype=b"text/plain")
    assert main([str(p)]) == 1


def test_json_output(tmp_path, capsys):
    p = build(tmp_path, skip=("OEBPS/nav.xhtml",))
    assert main(["--format", "json", str(p)]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data[0]["summary"]["opf"] == "OEBPS/content.opf"
    assert data[0]["summary"]["has_ncx"] is True
    assert [i for i in data[0]["issues"] if i["level"] == "error"] == []


def test_folder_scan(tmp_path):
    build(tmp_path, skip=("OEBPS/nav.xhtml",))
    assert main([str(tmp_path)]) == 0


def test_folder_without_epubs_exit_two(tmp_path):
    assert main([str(tmp_path)]) == 2
