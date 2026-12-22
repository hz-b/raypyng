"""Snapshot the read dependencies of the CDR producer configurations."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
from xml.etree import ElementTree as ET

from cases import FIXTURES, TOP, entries
from workload import load


def vendor(root):
    root = root.resolve()
    files = set()

    def observe(event, args):
        if event != "open" or isinstance(args[0], int) or args[2] & 3:
            return
        path = Path(args[0]).absolute()
        if not path.is_relative_to(root):
            return
        path = path.resolve()
        if path.is_relative_to(root) and path.is_file():
            if path.suffix == ".pyc":
                path = path.parent.parent / (path.name.split(".")[0] + ".py")
            if path.is_file():
                files.add(path)

    sys.addaudithook(observe)
    load(root)
    files.update(root / script for script, _ in entries())
    files.add(root / "CDR Figures/run_CDR_figures.sh")
    files.update(root.glob("beamlines/si*/**/characterization/run_CDR_figures.sh"))
    files.add(
        root
        / "beamlines/si5-csi/simulations/cdr_vls_refocus/validated_performance.json"
    )

    # Native engines open files outside Python's audit hooks.
    for rml in sorted(p for p in files if p.suffix.lower() == ".rml"):
        for param in ET.parse(rml).iter("param"):
            value = (param.text or "").strip()
            if re.search(r"\.(dat|csv|txt|xml|rml|h5|hdf5|sdat|nff|nk)$", value, re.I):
                dependency = (rml.parent / value).resolve()
                if not dependency.is_file() or not dependency.is_relative_to(root):
                    raise ValueError(
                        f"{rml}: unresolved external RML resource {value!r}"
                    )
                files.add(dependency)

    repos = {}
    records = []
    for source in sorted(files):
        relative = source.relative_to(root)
        dest = FIXTURES / relative
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, dest)
        repo = next(parent for parent in source.parents if (parent / ".git").exists())
        if repo not in repos:
            repos[repo] = subprocess.check_output(
                ["git", "-C", str(repo), "rev-parse", "HEAD"], text=True
            ).strip()
        records.append(
            {
                "fixture": str(relative),
                "source": str(source),
                "revision": repos[repo],
                "sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
            }
        )
    (TOP / "manifest.json").write_text(json.dumps(records, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    vendor(parser.parse_args().source)
