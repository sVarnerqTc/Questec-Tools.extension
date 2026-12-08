# -*- coding: utf-8 -*-
"""The approved family list used by Family Check.

The list is stored in spec_families.txt next to this script, so everyone
checks against the same names. It only changes when someone Shift+Clicks the
button and imports a SysQue Specifications.xml.
"""

import io
import os
import time

import clr
clr.AddReference("System.Xml")
from System.Xml import XmlDocument


LIST_FILE = os.path.join(os.path.dirname(__file__), "spec_families.txt")

# Families whose name CONTAINS any of these are always approved (any version
# suffix, e.g. "Rectangular Coupling_v2025.1.105"). Not affected by Shift+Click.
ALLOWED_CONTAINS = [
    "Rectangular Coupling",
    "Flange_",
]


def normalize(name):
    """Compare names ignoring case and repeated spaces."""
    return u" ".join((name or u"").split()).lower()


def is_approved(family_name, approved_keys):
    """True if the family is in the stored list or contains an ALLOWED_CONTAINS text."""
    key = normalize(family_name)
    if key in approved_keys:
        return True
    return any(normalize(text) in key for text in ALLOWED_CONTAINS)


def load_family_names():
    """Return (set of family names, description of the stored list)."""
    names = set()
    source = u"stored list"
    with io.open(LIST_FILE, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            if line.startswith("#"):
                if line.lower().startswith("# updated:"):
                    source = u"stored list ({0})".format(line[2:].strip())
                continue
            names.add(line)
    return names, source


def read_xml_families(path):
    """Family names (addDefaultItem Name values) from a SysQue Specifications.xml."""
    xml = XmlDocument()
    xml.Load(path)
    names = set()
    for node in xml.GetElementsByTagName("addDefaultItem"):
        name = node.GetAttribute("Name")
        if name and name.strip():
            names.add(name.strip())
    return names


def save_family_names(names, source_path):
    lines = [
        u"# Approved family names for Family Check (from SysQue Specifications.xml).",
        u"# Updated: {0} from {1}".format(time.strftime("%Y-%m-%d"), source_path),
        u"# Update with Shift+Click on the Family Check button. One family name per line.",
    ]
    lines.extend(sorted(names, key=lambda n: n.lower()))
    with io.open(LIST_FILE, "w", encoding="utf-8", newline="\r\n") as f:
        f.write(u"\n".join(lines) + u"\n")
