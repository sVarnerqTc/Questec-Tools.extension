# -*- coding: utf-8 -*-
"""Shift+Click: update Family Check's stored family list from a SysQue
Specifications.xml. Shows what would be added and removed before saving."""

import os

from pyrevit import forms

import spec_source


TITLE = "Family Check - Update Family List"
DEFAULT_DIR = os.path.join(os.path.expanduser("~"),
                           r"OneDrive - QuesTec Constructors, Inc\Documents\GitHub\Sysque-Configuration")


def summarize(label, names, limit=25):
    if not names:
        return []
    lines = [u"{0} ({1}):".format(label, len(names))]
    for n in sorted(names, key=lambda x: x.lower())[:limit]:
        lines.append(u"    " + n)
    if len(names) > limit:
        lines.append(u"    ... and {0} more".format(len(names) - limit))
    return lines


def main():
    path = forms.pick_file(file_ext="xml",
                           init_dir=DEFAULT_DIR if os.path.isdir(DEFAULT_DIR) else None,
                           title="Pick the SysQue Specifications.xml")
    if not path:
        return
    try:
        new_names = spec_source.read_xml_families(path)
    except Exception as ex:
        forms.alert("Could not read that file:\n\n{0}".format(ex), title=TITLE)
        return
    if not new_names:
        forms.alert("No family names (addDefaultItem entries) were found in that file.\n"
                    "Make sure it's the SysQue Specifications.xml.", title=TITLE)
        return

    try:
        current, _ = spec_source.load_family_names()
    except Exception:
        current = set()

    current_keys = dict((spec_source.normalize(n), n) for n in current)
    new_keys = dict((spec_source.normalize(n), n) for n in new_names)
    added = [new_keys[k] for k in new_keys if k not in current_keys]
    removed = [current_keys[k] for k in current_keys if k not in new_keys]

    lines = [u"File: {0}".format(path),
             u"Families in file: {0}   (current list: {1})".format(len(new_names), len(current)),
             u""]
    if not added and not removed:
        forms.alert(u"\n".join(lines + [u"The stored list already matches this file. Nothing to update."]),
                    title=TITLE)
        return
    lines += summarize(u"Will be ADDED", added)
    if added and removed:
        lines.append(u"")
    lines += summarize(u"Will be REMOVED", removed)
    lines += [u"", u"Replace the stored family list with this file's families?"]

    if not forms.alert(u"\n".join(lines), title=TITLE, yes=True, no=True, warn_icon=bool(removed)):
        return
    try:
        spec_source.save_family_names(new_names, path)
    except Exception as ex:
        forms.alert("Could not save the family list:\n\n{0}".format(ex), title=TITLE)
        return
    forms.alert(u"Family list updated: {0} families.\n\nCommit/sync the extension so everyone gets the new list."
                .format(len(new_names)), title=TITLE)


if __name__ == "__main__":
    main()
