# -*- coding: utf-8 -*-
"""Interference Check: find model elements that clash with each other.

Scope: the current selection if there is one; otherwise every model element
visible in the active view (honoring any temporary hide/isolate already
applied). Elements are only checked against each other - not against links.

Not counted as clashes:
  * Pieces connected to each other (MEP connectors, e.g. a duct and its fitting)
  * Insulation / lining and the duct or pipe it's on
  * A hosted family and its host, and nested families (e.g. the flanges in a
    coupling) with their parent or anything the parent connects to
  * Point families (family name containing "Point", e.g. CL POINT DUCT)
  * Non-physical items: rooms, spaces, areas, lines, groups, links, imports,
    topography, scope boxes, etc.

Clashing elements are temporarily isolated and selected, and a summary of the
clashes by category is shown.
"""

from Autodesk.Revit.DB import (
    BuiltInCategory,
    CategoryType,
    CurveElement,
    ElementId,
    ElementIntersectsElementFilter,
    ElementType,
    FamilyInstance,
    FilteredElementCollector,
    Group,
    ImportInstance,
    RevitLinkInstance,
    TemporaryViewMode,
    Transaction,
)
from System.Collections.Generic import List
from pyrevit import forms


doc = __revit__.ActiveUIDocument.Document
uidoc = __revit__.ActiveUIDocument

TITLE = "Interference Check"
LIST_LIMIT = 15   # category pairs listed in the summary
TOLERANCE = 0.001  # ft, bounding-box padding for the quick pre-check

# Families whose name contains any of these (case-insensitive) are skipped.
EXCLUDED_FAMILY_TEXT = ["point"]

EXCLUDED_CATEGORY_NAMES = [
    "OST_Rooms", "OST_MEPSpaces", "OST_Areas", "OST_HVAC_Zones",
    "OST_Cameras", "OST_VolumeOfInterest", "OST_Lines", "OST_SketchLines",
    "OST_IOSModelGroups", "OST_RvtLinks", "OST_Topography", "OST_Toposolid",
    "OST_PointClouds", "OST_SiteProperty", "OST_ProjectBasePoint",
    "OST_SharedBasePoint", "OST_Coordinates", "OST_Grids", "OST_Levels",
    "OST_CLines", "OST_ReferencePoints",
]


def eid(element_or_id):
    i = element_or_id if isinstance(element_or_id, ElementId) else element_or_id.Id
    return i.Value if hasattr(i, "Value") else i.IntegerValue


def excluded_category_ids():
    ids = set()
    for name in EXCLUDED_CATEGORY_NAMES:
        bic = getattr(BuiltInCategory, name, None)
        if bic is not None:
            ids.add(int(bic))
    return ids


EXCLUDED_CATEGORIES = excluded_category_ids()


def is_candidate(element):
    """Physical model element with a bounding box."""
    if isinstance(element, (ElementType, RevitLinkInstance, ImportInstance, Group, CurveElement)):
        return False
    category = element.Category
    if category is None or category.CategoryType != CategoryType.Model:
        return False
    if eid(category.Id) in EXCLUDED_CATEGORIES:
        return False
    if isinstance(element, FamilyInstance):
        try:
            family = (element.Symbol.FamilyName or "").lower()
        except Exception:
            family = ""
        if any(text in family for text in EXCLUDED_FAMILY_TEXT):
            return False
    try:
        return element.get_BoundingBox(None) is not None
    except Exception:
        return False


def is_visible_in_temp_mode(view, element):
    try:
        return view.IsElementVisibleInTemporaryViewMode(TemporaryViewMode.TemporaryHideIsolate, element.Id)
    except Exception:
        return True


def collect_elements(view):
    selected_ids = uidoc.Selection.GetElementIds()
    if selected_ids.Count > 0:
        elements = [doc.GetElement(i) for i in selected_ids]
        return [e for e in elements if e is not None and is_candidate(e)], "selection"
    elements = [e for e in FilteredElementCollector(doc, view.Id).WhereElementIsNotElementType()
                if is_candidate(e)]
    if view.IsTemporaryHideIsolateActive():
        elements = [e for e in elements if is_visible_in_temp_mode(view, e)]
    return elements, "active view"


# ---------------------------------------------------------------- related pairs

def connected_ids(element):
    ids = set()
    try:
        manager = element.MEPModel.ConnectorManager if isinstance(element, FamilyInstance) else element.ConnectorManager
    except Exception:
        manager = None
    if manager is None:
        return ids
    try:
        for connector in manager.Connectors:
            for ref in connector.AllRefs:
                if ref.Owner is not None:
                    ids.add(eid(ref.Owner))
    except Exception:
        pass
    return ids


def related_ids(element):
    """Ids of elements that legitimately touch this one."""
    ids = connected_ids(element)
    for attr in ("HostElementId",):            # insulation / lining -> host
        try:
            value = getattr(element, attr)
            if value is not None and value != ElementId.InvalidElementId:
                ids.add(eid(value))
        except Exception:
            pass
    if isinstance(element, FamilyInstance):
        try:
            if element.Host is not None:
                ids.add(eid(element.Host))
        except Exception:
            pass
        try:
            if element.SuperComponent is not None:
                ids.add(eid(element.SuperComponent))
        except Exception:
            pass
        try:
            for sub in element.GetSubComponentIds():
                ids.add(eid(sub))
        except Exception:
            pass
    return ids


def root_of(element):
    """Top-level parent of a nested family instance (or the element itself)."""
    current = element
    for _ in range(10):
        try:
            parent = current.SuperComponent
        except Exception:
            parent = None
        if parent is None:
            break
        current = parent
    return current


# ---------------------------------------------------------------- clash search

def find_clashes(elements, progress=None):
    """Return a list of (element_a, element_b) clashing pairs."""
    boxes = []
    for element in elements:
        box = element.get_BoundingBox(None)
        boxes.append((box.Min.X - TOLERANCE, box.Max.X + TOLERANCE,
                      box.Min.Y - TOLERANCE, box.Max.Y + TOLERANCE,
                      box.Min.Z - TOLERANCE, box.Max.Z + TOLERANCE, element))
    boxes.sort(key=lambda b: b[0])

    related = {}
    roots = {}

    def root_id(element):
        key = eid(element)
        if key not in roots:
            roots[key] = root_of(element)
        return roots[key]

    def related_for(element):
        """Related ids of an element's top-level parent (cached)."""
        root = root_id(element)
        key = eid(root)
        if key not in related:
            related[key] = related_ids(root)
        return related[key]

    def is_related(a, b):
        ra, rb = eid(root_id(a)), eid(root_id(b))
        if ra == rb:
            return True
        return rb in related_for(a) or ra in related_for(b)

    pairs = []
    count = len(boxes)
    for i in range(count):
        ax0, ax1, ay0, ay1, az0, az1, a = boxes[i]
        candidates = []
        for j in range(i + 1, count):
            bx0, bx1, by0, by1, bz0, bz1, b = boxes[j]
            if bx0 > ax1:
                break   # sorted by min X: nothing further can overlap
            if by0 > ay1 or by1 < ay0 or bz0 > az1 or bz1 < az0:
                continue
            candidates.append(b)
        if candidates:
            candidates = [b for b in candidates if not is_related(a, b)]
        if candidates:
            ids = List[ElementId]([b.Id for b in candidates])
            try:
                hits = FilteredElementCollector(doc, ids).WherePasses(ElementIntersectsElementFilter(a)).ToElementIds()
            except Exception:
                hits = []
            hit_ids = set(eid(h) for h in hits)
            for b in candidates:
                if eid(b) in hit_ids:
                    pairs.append((a, b))
        if progress is not None and i % 25 == 0:
            progress.update_progress(i, count)
    return pairs


def category_name(element):
    return element.Category.Name if element.Category else "Other"


# ---------------------------------------------------------------- main

def main():
    view = doc.ActiveView
    if view is None or view.IsTemplate:
        forms.alert("Open a model view before running this check.", title=TITLE)
        return

    elements, scope_label = collect_elements(view)
    if len(elements) < 2:
        forms.alert("Fewer than two model elements found in the {0}.".format(scope_label), title=TITLE)
        return

    with forms.ProgressBar(title="Checking {0} elements for interference...".format(len(elements)),
                           cancellable=False) as progress:
        pairs = find_clashes(elements, progress)

    lines = ["Checked {0} model elements in the {1} against each other.".format(len(elements), scope_label), ""]
    if not pairs:
        lines.insert(0, "No interferences found.\n")
        forms.alert("\n".join(lines).strip(), title=TITLE)
        return

    by_category = {}
    clashing = {}
    for a, b in pairs:
        key = " / ".join(sorted([category_name(a), category_name(b)]))
        by_category[key] = by_category.get(key, 0) + 1
        clashing[eid(a)] = a
        clashing[eid(b)] = b

    lines.append("Interferences: {0} (between {1} elements)".format(len(pairs), len(clashing)))
    rows = sorted(by_category.items(), key=lambda x: (-x[1], x[0]))
    for name, n in rows[:LIST_LIMIT]:
        lines.append("    {0}: {1}".format(name, n))
    if len(rows) > LIST_LIMIT:
        lines.append("    ... and {0} more category pairs".format(len(rows) - LIST_LIMIT))
    lines.append("")

    ids = List[ElementId]([e.Id for e in clashing.values()])
    tx = Transaction(doc, "Interference Check - Isolate")
    tx.Start()
    try:
        view.IsolateElementsTemporary(ids)
        tx.Commit()
        lines.append("{0} clashing elements are temporarily isolated and selected.".format(len(clashing)))
    except Exception as ex:
        tx.RollBack()
        lines.append("{0} clashing elements are selected (could not isolate: {1}).".format(len(clashing), ex))
    try:
        uidoc.Selection.SetElementIds(ids)
    except Exception:
        pass

    forms.alert("\n".join(lines).strip(), title=TITLE, warn_icon=True)


if __name__ == "__main__":
    main()
