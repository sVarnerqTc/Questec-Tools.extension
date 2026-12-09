# -*- coding: utf-8 -*-
"""Connector Check: make sure connecting ductwork uses matching connections.

At every joint between two pieces (ducts, duct fittings, duct accessories),
the connector name on one side must match the connector name on the other,
e.g. a duct's C2 "TDC-2" meeting the next piece's C1 "TDC-1" -> both "TDC".

  * Name for connector n: "C<n> Name" if it has a value, else "Connector Name<n>",
    else the connector's own description.
  * Compared by connection type: the "-1"/"-2" suffix, spacing and case are
    ignored ("Drive and S -1" = "Drive and S-2").
  * Only couplings (family name contains "Coupling") with blank names are
    looked through: the pieces on either side of them are compared instead.
    Any other piece with a blank name (elbows, offsets, etc.) is flagged.
  * Allowed pairs of different types: Raw <-> Bead and Crimp.
  * Flex duct, mechanical equipment (VAVs etc.) and duct accessories are not
    checked by name; the piece connecting to them must use an allowed type:
    flex -> Raw or Bead and Crimp; equipment / accessories -> S and Drive or Raw.
  * Connections to air terminals are ignored.
  * Open (unconnected) ends are ignored.

Scope: the current selection if there is one; otherwise everything visible in
the active view. Pieces at mismatched joints are temporarily isolated and
selected, and each mismatch is listed in the output window.
"""

import re

from Autodesk.Revit.DB import (
    BuiltInCategory,
    BuiltInParameter,
    ConnectorType,
    ElementId,
    ElementMulticategoryFilter,
    FilteredElementCollector,
    TemporaryViewMode,
    Transaction,
)
from System.Collections.Generic import List
from pyrevit import forms, script


doc = __revit__.ActiveUIDocument.Document
uidoc = __revit__.ActiveUIDocument

TITLE = "Connector Check"
CATEGORIES = [
    BuiltInCategory.OST_DuctCurves,
    BuiltInCategory.OST_DuctFitting,
    BuiltInCategory.OST_DuctAccessory,
]
SUFFIX = re.compile(r"\s*-\s*\d+\s*$")
MAX_PASS_THROUGH = 5   # max blank couplings to look through in a row
PASS_THROUGH_FAMILY_TEXT = "coupling"   # only these families are looked through
# Pairs of different connection types that are allowed to connect (lowercase).
COMPATIBLE_PAIRS = [
    ("raw", "bead and crimp"),
]
# Connection types allowed to connect to pieces that have no connector names
# (lowercase), by category of the piece being connected to.
FLEX_OK_TYPES = ["raw", "bead and crimp"]
# Connections to these categories are not checked at all.
IGNORED_CATEGORIES = [int(BuiltInCategory.OST_DuctTerminal)]
EQUIPMENT_OK_TYPES = ["s and drive", "raw"]
EQUIPMENT_CATEGORIES = {
    int(BuiltInCategory.OST_MechanicalEquipment): "equipment",
    int(BuiltInCategory.OST_DuctAccessory): "accessory",
}


# ---------------------------------------------------------------- helpers

def eid(element_or_id):
    """Integer id that works in every Revit version."""
    i = element_or_id.Id if hasattr(element_or_id, "Id") else element_or_id
    return i.Value if hasattr(i, "Value") else i.IntegerValue


def get_connectors(element):
    manager = getattr(element, "ConnectorManager", None)
    if manager is None:
        mep = getattr(element, "MEPModel", None)
        manager = mep.ConnectorManager if mep is not None else None
    if manager is None:
        return []
    return [c for c in manager.Connectors if c.ConnectorType == ConnectorType.End]


def connector_number(element, connector):
    """1-based number used by C<n> Name / Connector Name<n>.
    Ducts number their connectors from 0, families from 1."""
    ids = [c.Id for c in get_connectors(element)]
    return connector.Id + 1 if 0 in ids else connector.Id


def param_text(element, name):
    param = element.LookupParameter(name)
    if param is None:
        return ""
    return (param.AsString() or "").strip()


def connector_name(element, connector):
    n = connector_number(element, connector)
    for name in ("C{0} Name".format(n), "Connector Name{0}".format(n)):
        text = param_text(element, name)
        if text:
            return text
    try:
        return (connector.Description or "").strip()
    except Exception:
        return ""


def connection_type(name):
    """'TDC-1' -> 'tdc', 'Drive and S -2' -> 'drive and s'."""
    base = SUFFIX.sub("", name or "")
    return " ".join(base.split()).lower()


def types_match(name_a, name_b):
    type_a, type_b = connection_type(name_a), connection_type(name_b)
    if type_a == type_b:
        return True
    return any(set((type_a, type_b)) == set(pair) for pair in COMPATIBLE_PAIRS)


def is_flex(element):
    try:
        return eid(element.Category.Id) == int(BuiltInCategory.OST_FlexDuctCurves)
    except Exception:
        return False


def is_ignored(element):
    try:
        return eid(element.Category.Id) in IGNORED_CATEGORIES
    except Exception:
        return False


def fixed_rule(element):
    """(label, allowed types) for pieces without connector names, else None."""
    if is_flex(element):
        return ("flex", FLEX_OK_TYPES)
    try:
        label = EQUIPMENT_CATEGORIES.get(eid(element.Category.Id))
    except Exception:
        label = None
    if label:
        return (label, EQUIPMENT_OK_TYPES)
    return None


def family_label(element):
    """'Family : Type' for fittings/accessories, 'Duct : Type' for ducts."""
    try:
        symbol = element.Symbol
        return u"{0} : {1}".format(symbol.FamilyName, element.Name)
    except Exception:
        pass
    category = element.Category.Name if element.Category else "Element"
    try:
        type_name = doc.GetElement(element.GetTypeId()).get_Parameter(BuiltInParameter.SYMBOL_NAME_PARAM).AsString()
        return u"{0} : {1}".format(category, type_name)
    except Exception:
        return category


def is_pass_through(element):
    """Blank coupling - look through it. Other blank fittings are flagged."""
    try:
        family = element.Symbol.FamilyName
    except Exception:
        return False
    if PASS_THROUGH_FAMILY_TEXT not in (family or "").lower():
        return False
    connectors = get_connectors(element)
    if len(connectors) != 2:
        return False
    return all(not connector_name(element, c) for c in connectors)


def other_end(connector):
    """The connector this one is attached to, or None for an open end."""
    owner_id = eid(connector.Owner)
    for ref in connector.AllRefs:
        if ref.ConnectorType == ConnectorType.End and eid(ref.Owner) != owner_id:
            return ref
    return None


def resolve_neighbor(connector):
    """Follow the connection, looking through blank couplings.
    Returns (element, connector, [pass-through elements]) or (None, None, [])."""
    passed = []
    current = connector
    for _ in range(MAX_PASS_THROUGH + 1):
        ref = other_end(current)
        if ref is None:
            return None, None, passed
        owner = ref.Owner
        if is_pass_through(owner):
            passed.append(owner)
            others = [c for c in get_connectors(owner) if c.Id != ref.Id]
            if not others:
                return None, None, passed
            current = others[0]
            continue
        return owner, ref, passed
    return None, None, passed


def is_visible_in_temp_mode(view, element):
    try:
        return view.IsElementVisibleInTemporaryViewMode(TemporaryViewMode.TemporaryHideIsolate, element.Id)
    except Exception:
        return True


def collect_elements(view):
    category_filter = ElementMulticategoryFilter(List[BuiltInCategory](CATEGORIES))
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


# ---------------------------------------------------------------- check

def find_mismatches(elements):
    """Return (joints checked, list of mismatch dicts)."""
    in_scope = set(eid(e) for e in elements)
    seen = set()
    checked = 0
    mismatches = []
    for element in elements:
        if is_pass_through(element) or fixed_rule(element):
            continue   # couplings: compared through; flex/equipment/accessories: not checked
        for connector in get_connectors(element):
            neighbor, neighbor_conn, passed = resolve_neighbor(connector)
            if neighbor is None or is_ignored(neighbor):
                continue
            key = tuple(sorted([(eid(element), connector.Id), (eid(neighbor), neighbor_conn.Id)]))
            if key in seen:
                continue
            seen.add(key)
            checked += 1
            name_a = connector_name(element, connector)
            rule = fixed_rule(neighbor)
            if rule:
                name_b = ""
                if name_a and connection_type(name_a) in rule[1]:
                    continue
            else:
                name_b = connector_name(neighbor, neighbor_conn)
                if name_a and name_b and types_match(name_a, name_b):
                    continue
            mismatches.append({
                "a": element, "a_name": name_a, "a_n": connector_number(element, connector),
                "b": neighbor, "b_name": name_b, "b_n": connector_number(neighbor, neighbor_conn),
                "through": passed,
                "rule": rule,
                "b_in_scope": eid(neighbor) in in_scope,
            })
    return checked, mismatches


def describe(m):
    def side(elem, n, name, rule=None):
        if rule:
            return u"{0} {1} ({2} - needs {3})".format(
                family_label(elem), eid(elem), rule[0],
                " or ".join(t.title().replace(" And ", " and ") for t in rule[1]))
        return u"{0} {1} C{2} = {3}".format(family_label(elem), eid(elem), n, u'"{0}"'.format(name) if name else "(blank)")
    through = u" (through {0} coupling{1})".format(len(m["through"]), "s" if len(m["through"]) > 1 else "") if m["through"] else u""
    return u"{0}  <->  {1}{2}".format(side(m["a"], m["a_n"], m["a_name"]), side(m["b"], m["b_n"], m["b_name"], m.get("rule")), through)


def main():
    view = doc.ActiveView
    if view is None or view.IsTemplate:
        forms.alert("Open a model view before running this check.", title=TITLE)
        return

    elements, scope_label = collect_elements(view)
    if not elements:
        forms.alert("No ducts, duct fittings or duct accessories found in the {0}.".format(scope_label), title=TITLE)
        return

    checked, mismatches = find_mismatches(elements)
    lines = ["Checked {0} joints between {1} pieces in the {2}.".format(checked, len(elements), scope_label), ""]
    if not mismatches:
        lines.insert(0, "All connections match.\n")
        forms.alert("\n".join(lines).strip(), title=TITLE)
        return

    blanks = sum(1 for m in mismatches if not m["a_name"] or not m["b_name"])
    lines.append("{0} joints don't match:".format(len(mismatches)))
    if blanks:
        lines.append("    {0} with a blank connector name".format(blanks))
    if len(mismatches) - blanks:
        lines.append("    {0} with different connection types".format(len(mismatches) - blanks))
    lines.append("")

    flagged = {}
    for m in mismatches:
        for elem in [m["a"], m["b"]] + m["through"]:
            flagged[eid(elem)] = elem
    ids = List[ElementId]([e.Id for e in flagged.values()])
    tx = Transaction(doc, "Connector Check - Isolate")
    tx.Start()
    try:
        view.IsolateElementsTemporary(ids)
        tx.Commit()
        lines.append("The {0} pieces at those joints are temporarily isolated and selected.".format(len(flagged)))
    except Exception as ex:
        tx.RollBack()
        lines.append("The pieces at those joints are selected (could not isolate: {0}).".format(ex))
    try:
        uidoc.Selection.SetElementIds(ids)
    except Exception:
        pass
    lines.append("Details are in the output window.")

    output = script.get_output()
    output.print_md("## Connector Check - mismatched joints ({0})".format(len(mismatches)))
    for m in mismatches:
        output.print_md(u"* {0} {1}".format(describe(m), output.linkify([m["a"].Id, m["b"].Id])))

    forms.alert("\n".join(lines).strip(), title=TITLE, warn_icon=True)


if __name__ == "__main__":
    main()
