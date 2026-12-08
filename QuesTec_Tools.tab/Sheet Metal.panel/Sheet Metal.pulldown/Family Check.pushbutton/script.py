# -*- coding: utf-8 -*-
"""Family Check: flag duct fittings and duct accessories whose family isn't in
the SysQue Specifications.xml list.

Scope: the current selection if there is one; otherwise everything visible in
the active view (honoring any temporary hide/isolate already applied).
Flagged elements are temporarily isolated and selected, and a summary lists
each unapproved family with its count. The approved list is stored
with the button (spec_families.txt); Shift+Click to update it from a SysQue
Specifications.xml.
"""

from Autodesk.Revit.DB import (
    BuiltInCategory,
    ElementId,
    ElementMulticategoryFilter,
    FamilyInstance,
    FilteredElementCollector,
    TemporaryViewMode,
    Transaction,
)
from System.Collections.Generic import List
from pyrevit import forms, script

import spec_source


doc = __revit__.ActiveUIDocument.Document
uidoc = __revit__.ActiveUIDocument

TITLE = "Family Check"
CATEGORIES = [
    (BuiltInCategory.OST_DuctFitting, "Duct Fittings"),
    (BuiltInCategory.OST_DuctAccessory, "Duct Accessories"),
]


def is_visible_in_temp_mode(view, element):
    try:
        return view.IsElementVisibleInTemporaryViewMode(TemporaryViewMode.TemporaryHideIsolate, element.Id)
    except Exception:
        return True


def collect_elements(view):
    cats = List[BuiltInCategory]([c for c, _ in CATEGORIES])
    category_filter = ElementMulticategoryFilter(cats)
    selected_ids = uidoc.Selection.GetElementIds()
    if selected_ids.Count > 0:
        elements = (FilteredElementCollector(doc, selected_ids)
                    .WherePasses(category_filter).WhereElementIsNotElementType().ToElements())
        return list(elements), "selection"
    elements = list(FilteredElementCollector(doc, view.Id)
                    .WherePasses(category_filter).WhereElementIsNotElementType().ToElements())
    if view.IsTemporaryHideIsolateActive():
        elements = [e for e in elements if is_visible_in_temp_mode(view, e)]
    return elements, "active view"


def get_family_name(element):
    try:
        return element.Symbol.FamilyName
    except Exception:
        return None


def main():
    view = doc.ActiveView
    if view is None or view.IsTemplate:
        forms.alert("Open a model view before running this check.", title=TITLE)
        return

    try:
        approved, source = spec_source.load_family_names()
    except Exception as ex:
        forms.alert("Could not read the family list:\n\n{0}".format(ex), title=TITLE)
        return
    approved_keys = set(spec_source.normalize(n) for n in approved)

    elements, scope_label = collect_elements(view)
    if not elements:
        forms.alert("No duct fittings or duct accessories found in the {0}.".format(scope_label), title=TITLE)
        return

    category_names = dict((int(c), label) for c, label in CATEGORIES)
    flagged = []
    by_family = {}   # (category label, family name) -> count
    for elem in elements:
        if not isinstance(elem, FamilyInstance):
            continue
        family_name = get_family_name(elem)
        if family_name is None or spec_source.is_approved(family_name, approved_keys):
            continue
        flagged.append(elem)
        key = (category_names.get(elem.Category.Id.IntegerValue, elem.Category.Name), family_name)
        by_family[key] = by_family.get(key, 0) + 1

    lines = [
        "Checked {0} duct fittings/accessories in the {1}.".format(len(elements), scope_label),
        "Approved list: {0} families from {1}".format(len(approved), source),
        "Also approved: any family containing {0}".format(
            ", ".join('"{0}"'.format(t) for t in spec_source.ALLOWED_CONTAINS)),
        "",
    ]
    if not flagged:
        lines.insert(0, "All families are in the specification list.\n")
        forms.alert("\n".join(lines).strip(), title=TITLE)
        return

    lines.append("{0} elements use {1} families that aren't in the list:".format(len(flagged), len(by_family)))
    current_cat = None
    for (cat, fam), n in sorted(by_family.items()):
        if cat != current_cat:
            lines.append("  {0}:".format(cat))
            current_cat = cat
        lines.append(u"    {0}: {1}".format(fam, n))
    lines.append("")

    ids = List[ElementId]([e.Id for e in flagged])
    tx = Transaction(doc, "Family Check - Isolate")
    tx.Start()
    try:
        view.IsolateElementsTemporary(ids)
        tx.Commit()
        lines.append("They are temporarily isolated and selected.")
    except Exception as ex:
        tx.RollBack()
        lines.append("They are selected (could not isolate: {0}).".format(ex))
    try:
        uidoc.Selection.SetElementIds(ids)
    except Exception:
        pass

    output = script.get_output()
    output.print_md("## Family Check - families not in the specification list")
    for (cat, fam), n in sorted(by_family.items()):
        output.print_md(u"* {0} - **{1}**: {2}".format(cat, fam, n))

    forms.alert("\n".join(lines).strip(), title=TITLE, warn_icon=True)


if __name__ == "__main__":
    main()
