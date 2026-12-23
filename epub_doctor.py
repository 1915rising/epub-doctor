#!/usr/bin/env python3
"""Sanity-check EPUB files.

Stdlib only. Validates the zip container, the mimetype entry, the
container.xml rootfile pointer, the OPF package document, manifest
and spine cross references, and notes NCX and nav presence. Files
inside the archive that no manifest item points at are warnings.

Exit codes: 0 means no errors, 1 means problems were found in a
readable archive, 2 means the input is not an EPUB or cannot be
read at all.
"""
import argparse
import json
import posixpath
import sys
import urllib.parse
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

MIMETYPE = b"application/epub+zip"
CONTAINER = "META-INF/container.xml"


class Issue:
    def __init__(self, level, message):
        self.level = level
        self.message = message

    def to_dict(self):
        return {"level": self.level, "message": self.message}


def _local(tag):
    return tag.rsplit("}", 1)[-1]


def _find_child(elem, name):
    for child in elem.iter():
        if _local(child.tag) == name:
            return child
    return None


def _resolve(opf_dir, href):
    decoded = urllib.parse.unquote(href)
    decoded = decoded.split("#", 1)[0]
    if not decoded:
        return ""
    if decoded.startswith("/"):
        return posixpath.normpath(decoded.lstrip("/"))
    if opf_dir:
        return posixpath.normpath(posixpath.join(opf_dir, decoded))
    return posixpath.normpath(decoded)


def check_file(path):
    issues = []
    summary = {
        "file": str(path),
        "opf": None,
        "manifest_items": 0,
        "spine_items": 0,
        "files": 0,
        "has_ncx": False,
        "has_nav": False,
    }
    try:
        raw = Path(path).read_bytes()
    except OSError as exc:
        issues.append(Issue("error", f"cannot read file: {exc}"))
        return summary, issues, True
    if not raw:
        issues.append(Issue("error", "file is empty"))
        return summary, issues, True
    try:
        zf = zipfile.ZipFile(path)
    except zipfile.BadZipFile:
        issues.append(Issue("error", "not a zip archive"))
        return summary, issues, True
    except OSError as exc:
        issues.append(Issue("error", f"cannot read file: {exc}"))
        return summary, issues, True

    with zf:
        infos = zf.infolist()
        names = [i.filename for i in infos]
        name_set = set(names)
        summary["files"] = len([n for n in names if not n.endswith("/")])
        if len(names) != len(name_set):
            issues.append(Issue("warning", "archive has duplicate entries"))

        # mimetype: present, first, stored, exact content
        if "mimetype" not in name_set:
            issues.append(Issue("error", "mimetype entry is missing"))
        else:
            info = zf.getinfo("mimetype")
            if not infos or infos[0].filename != "mimetype":
                issues.append(Issue("error", "mimetype entry is not the first entry"))
            if info.compress_type != zipfile.ZIP_STORED:
                issues.append(Issue("error", "mimetype entry is not stored (it is compressed)"))
            try:
                content = zf.read("mimetype")
            except Exception as exc:
                issues.append(Issue("error", f"mimetype entry cannot be read: {exc}"))
                content = None
            if content is not None and content != MIMETYPE:
                issues.append(Issue(
                    "error", "mimetype content is not exactly 'application/epub+zip'"))

        # container.xml and its rootfile
        opf_path = None
        if CONTAINER not in name_set:
            issues.append(Issue("error", "META-INF/container.xml is missing"))
        else:
            try:
                container_root = ET.fromstring(zf.read(CONTAINER))
            except ET.ParseError as exc:
                issues.append(Issue("error", f"container.xml does not parse: {exc}"))
                container_root = None
            if container_root is not None:
                rootfiles = [e for e in container_root.iter()
                             if _local(e.tag) == "rootfile"]
                if not rootfiles:
                    issues.append(Issue("error", "container.xml has no rootfile element"))
                else:
                    full_path = rootfiles[0].get("full-path", "")
                    if not full_path:
                        issues.append(Issue(
                            "error", "container.xml rootfile has no full-path"))
                    elif full_path not in name_set:
                        issues.append(Issue(
                            "error", f"rootfile '{full_path}' is not in the archive"))
                    else:
                        opf_path = full_path
        if opf_path is None:
            # Without an OPF there is nothing further that can be
            # checked. A readable zip with a broken container still
            # counts as a problem file, not as a non-EPUB, as long as
            # it at least carries an EPUB mimetype entry. A zip with
            # neither is not an EPUB at all.
            if "mimetype" not in name_set and CONTAINER not in name_set:
                return summary, issues, True
            return summary, issues, False
        summary["opf"] = opf_path
        opf_dir = posixpath.dirname(opf_path)

        # OPF package document
        try:
            opf_root = ET.fromstring(zf.read(opf_path))
        except ET.ParseError as exc:
            issues.append(Issue("error", f"OPF does not parse: {exc}"))
            return summary, issues, False

        manifest_el = _find_child(opf_root, "manifest")
        spine_el = _find_child(opf_root, "spine")
        manifest = {}
        manifest_paths = set()
        if manifest_el is None:
            issues.append(Issue("error", "OPF has no manifest element"))
        else:
            for item in manifest_el:
                if _local(item.tag) != "item":
                    continue
                item_id = item.get("id", "")
                href = item.get("href", "")
                media_type = item.get("media-type", "")
                props = item.get("properties", "") or ""
                if not item_id:
                    issues.append(Issue("error", "manifest item has no id"))
                    continue
                if item_id in manifest:
                    issues.append(Issue(
                        "error", f"manifest has a duplicate id '{item_id}'"))
                    continue
                manifest[item_id] = item
                summary["manifest_items"] += 1
                if media_type == "application/x-dtbncx+xml":
                    summary["has_ncx"] = True
                if "nav" in props.split():
                    summary["has_nav"] = True
                if not href:
                    issues.append(Issue(
                        "error", f"manifest item '{item_id}' has no href"))
                    continue
                resolved = _resolve(opf_dir, href)
                manifest_paths.add(resolved)
                if resolved not in name_set:
                    issues.append(Issue(
                        "error",
                        f"manifest item '{item_id}' href '{href}' resolves to "
                        f"'{resolved}', which is not in the archive"))

        spine_idrefs = []
        if spine_el is None:
            issues.append(Issue("error", "OPF has no spine element"))
        else:
            for ref in spine_el:
                if _local(ref.tag) != "itemref":
                    continue
                idref = ref.get("idref", "")
                spine_idrefs.append(idref)
                summary["spine_items"] += 1
                if not idref:
                    issues.append(Issue("error", "spine itemref has no idref"))
                elif idref not in manifest:
                    issues.append(Issue(
                        "error",
                        f"spine idref '{idref}' is not a manifest item id"))
            if not spine_idrefs:
                issues.append(Issue("warning", "spine has no itemref entries"))
            toc = spine_el.get("toc")
            if toc and manifest and toc not in manifest:
                issues.append(Issue(
                    "warning", f"spine toc '{toc}' is not a manifest item id"))

        if not summary["has_ncx"] and not summary["has_nav"]:
            issues.append(Issue(
                "warning", "no NCX and no nav document in the manifest"))
        elif not summary["has_ncx"]:
            issues.append(Issue(
                "warning", "no NCX in the manifest (noted, nav is present)"))
        elif not summary["has_nav"]:
            issues.append(Issue(
                "warning", "no nav document in the manifest (noted, NCX is present)"))

        # unmanifested files
        for name in sorted(name_set):
            if name.endswith("/"):
                continue
            if name in ("mimetype", opf_path):
                continue
            if name.startswith("META-INF/"):
                continue
            if name not in manifest_paths:
                issues.append(Issue(
                    "warning", f"file '{name}' is not listed in the manifest"))
    return summary, issues, False


def collect_paths(inputs):
    out = []
    for raw in inputs:
        p = Path(raw)
        if p.is_dir():
            out.extend(sorted(p.rglob("*.epub")))
        else:
            out.append(p)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="Sanity-check EPUB files.")
    ap.add_argument("paths", nargs="+", help="EPUB files or folders to scan")
    ap.add_argument("--format", choices=("text", "json"), default="text")
    ap.add_argument("--strict", action="store_true", help="warnings also fail")
    args = ap.parse_args(argv)

    paths = collect_paths(args.paths)
    if not paths:
        print("no .epub files found", file=sys.stderr)
        return 2
    results = []
    any_error = False
    any_warning = False
    any_fatal = False
    for p in paths:
        if not p.is_file():
            print(f"not a file: {p}", file=sys.stderr)
            return 2
        summary, issues, fatal = check_file(p)
        results.append({
            "summary": summary,
            "issues": [i.to_dict() for i in issues],
            "fatal": fatal,
        })
        if fatal:
            any_fatal = True
        for i in issues:
            if i.level == "error":
                any_error = True
            else:
                any_warning = True
    if args.format == "json":
        print(json.dumps(results, indent=2))
    else:
        for r in results:
            s = r["summary"]
            errs = sum(1 for i in r["issues"] if i["level"] == "error")
            warns = sum(1 for i in r["issues"] if i["level"] == "warning")
            if r["fatal"]:
                status = "NOT-EPUB"
            elif errs:
                status = "ERROR"
            elif warns:
                status = "WARN"
            else:
                status = "OK"
            print(f"{status} {s['file']}: opf={s['opf']}, "
                  f"{s['manifest_items']} manifest item(s), "
                  f"{s['spine_items']} spine item(s), "
                  f"ncx={s['has_ncx']}, nav={s['has_nav']}, "
                  f"{errs} error(s), {warns} warning(s)")
            for i in r["issues"]:
                print(f"  {i['level']}: {i['message']}")
    if any_fatal:
        return 2
    if any_error or (args.strict and any_warning):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
