# -*- coding: utf-8 -*-
"""Duct Length Check: flag ducts (Ducts category) longer than 58 inches.

Scope: the current selection if there is one; otherwise everything visible in
the active view (honoring any temporary hide/isolate already applied).
Long ducts are temporarily isolated and selected, and a summary is shown.
"""

from Autodesk.Revit.DB import (
    BuiltInCategory,
    BuiltInParameter,
    ElementId,
    FilteredElementCollector,
    TemporaryViewMode,
    Transaction,
)
from System.Collections.Generic import List
from pyrevit import forms


doc = __revit__.ActiveUIDocument.Document
uidoc = __revit__.ActiveUIDocument

TITLE = "Duct Length Check"
MAX_DUCT_LENGTH_IN = 58.0   # ducts longer than this (inches) are flagged
LIST_LIMIT = 15             # longest ducts listed in the summary


def duct_length_in(duct):
    param = duct.get_Parameter(BuiltInParameter.CURVE_ELEM_LENGTH)
    if param is None or not param.HasValue:
        return None
    return param.AsDouble() * 12.0


def format_inches(inches):
    total = round(inches, 2)
    feet = int(total // 12)
    rest = round(total - feet * 12, 2)
    if feet:
        return u"{0}' - {1:g} in".format(feet, rest)
    return u"{0:g} in".format(rest)


def is_visible_in_temp_mode(view, element):
    try:
        return view.IsElementVisibleInTemporaryViewMode(TemporaryViewMode.TemporaryHideIsolate, element.Id)
    except Exception:
        return True


def collect_ducts(view):
    selected_ids = uidoc.Selection.GetElementIds()
    if selected_ids.Count > 0:
        ducts = (FilteredElementCollector(doc, selected_ids)
                 .OfCategory(BuiltInCategory.OST_DuctCurves)
                 .WhereElementIsNotElementType().ToElements())
        return list(ducts), "selection"
    ducts = list(FilteredElementCollector(doc, view.Id)
                 .OfCategory(BuiltInCategory.OST_DuctCurves)
                 .WhereElementIsNotElementType().ToElements())
    if view.IsTemporaryHideIsolateActive():
        ducts = [d for d in ducts if is_visible_in_temp_mode(view, d)]
    return ducts, "active view"


def main():
    view = doc.ActiveView
    if view is None or view.IsTemplate:
        forms.alert("Open a model view before running this check.", title=TITLE)
        return

    ducts, scope_label = collect_ducts(view)
    if not ducts:
        forms.alert("No ducts found in the {0}.".format(scope_label), title=TITLE)
        return

    long_ducts = []
    for duct in ducts:
        length = duct_length_in(duct)
        if length is not None and length > MAX_DUCT_LENGTH_IN + 1e-6:
            long_ducts.append((duct, length))

    lines = ["Checked {0} ducts in the {1}.".format(len(ducts), scope_label), ""]
    if not long_ducts:
        lines.insert(0, "No ducts longer than {0:g} in.\n".format(MAX_DUCT_LENGTH_IN))
        forms.alert("\n".join(lines).strip(), title=TITLE)
        return

    long_ducts.sort(key=lambda x: -x[1])
    lines.append("Ducts longer than {0:g} in: {1}".format(MAX_DUCT_LENGTH_IN, len(long_ducts)))
    for _, inches in long_ducts[:LIST_LIMIT]:
        lines.append(u"    {0}".format(format_inches(inches)))
    if len(long_ducts) > LIST_LIMIT:
        lines.append("    ... and {0} more".format(len(long_ducts) - LIST_LIMIT))
    lines.append("")

    ids = List[ElementId]([d.Id for d, _ in long_ducts])
    tx = Transaction(doc, "Duct Length Check - Isolate")
    tx.Start()
    try:
        view.IsolateElementsTemporary(ids)
        tx.Commit()
        lines.append("{0} ducts are temporarily isolated and selected.".format(len(long_ducts)))
    except Exception as ex:
        tx.RollBack()
        lines.append("{0} ducts are selected (could not isolate: {1}).".format(len(long_ducts), ex))
    try:
        uidoc.Selection.SetElementIds(ids)
    except Exception:
        pass

    forms.alert("\n".join(lines).strip(), title=TITLE, warn_icon=True)


if __name__ == "__main__":
    main()
