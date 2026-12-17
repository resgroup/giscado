"""
Planning for ToolboxBase.upgrade().

Compares what a toolbox defines with what its deployed Feature Service holds
and produces a list of non-destructive actions. Anything that would need a
destructive or risky change is reported as a note and never applied.

The functions here are pure (no ArcGIS calls) so the rules can be unit tested.
"""

from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any, Literal

UpgradeActionKind = Literal[
    "add_table",
    "add_layer",
    "add_field",
    "lengthen_field",
    "add_tool",
    "update_tool",
    "update_metadata",
]

SCHEMA_ACTION_KINDS = ("add_table", "add_layer", "add_field", "lengthen_field")

# Fields ArcGIS maintains itself; never reported as unexpected. Editor-tracking
# names differ by platform (ArcGIS Online vs Enterprise), so the names a layer
# declares in its editFieldsInfo are ignored as well.
_SYSTEM_FIELD_NAMES = {
    "shape",
    "shape__area",
    "shape__length",
    "shape_area",
    "shape_length",
    "creationdate",
    "creator",
    "editdate",
    "editor",
    "created_user",
    "created_date",
    "last_edited_user",
    "last_edited_date",
}

# Field types that cannot be added to an existing layer safely.
_UNADDABLE_FIELD_TYPES = {"esriFieldTypeOID", "esriFieldTypeGlobalID"}


@dataclass
class UpgradeAction:
    kind: UpgradeActionKind
    target: str
    description: str
    payload: dict[str, Any] = field(default_factory=dict, repr=False)
    applied: bool = False
    error: str | None = None


@dataclass
class UpgradeReport:
    dry_run: bool
    actions: list[UpgradeAction] = field(default_factory=list)
    # Differences upgrade() found but will never change.
    notes: list[str] = field(default_factory=list)
    # Schema actions still outstanding after applying (empty on success).
    remaining: list[UpgradeAction] = field(default_factory=list)

    @property
    def has_changes(self) -> bool:
        return len(self.actions) > 0

    @property
    def failed(self) -> list[UpgradeAction]:
        if self.dry_run:
            return []
        return [action for action in self.actions if not action.applied]

    @property
    def succeeded(self) -> bool:
        return not self.dry_run and not self.failed and not self.remaining

    def summary(self) -> str:

        lines: list[str] = []
        mode = "Dry run: planned changes" if self.dry_run else "Changes"

        if self.actions:
            lines.append(f"{mode}:")
            for action in self.actions:
                if self.dry_run:
                    status = "-"
                elif action.applied:
                    status = "applied"
                else:
                    status = f"FAILED ({action.error or 'unknown error'})"
                lines.append(f"  [{status}] {action.target}: {action.description}")
        else:
            lines.append("No changes needed.")

        failed = {(action.target, action.description) for action in self.failed}
        outstanding = [a for a in self.remaining if (a.target, a.description) not in failed]

        if outstanding:
            lines.append("Still outstanding after upgrade:")
            lines.extend(f"  {action.target}: {action.description}" for action in outstanding)

        if self.notes:
            lines.append("Not changed (review manually):")
            lines.extend(f"  {note}" for note in self.notes)

        return "\n".join(lines)


@dataclass
class ExpectedSchemaItem:
    kind: Literal["layer", "table"]
    definition: dict[str, Any]

    @property
    def name(self) -> str:
        return self.definition["name"]


# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------


def plan_schema(
    expected: list[ExpectedSchemaItem],
    existing: dict[str, list[dict]],
) -> tuple[list[UpgradeAction], list[str]]:
    """
    Plan schema additions. `existing` is ToolboxFeatureService.get_schema()
    output: {"layers": [...], "tables": [...]}, each with id, name,
    geometryType and fields.
    """

    actions: list[UpgradeAction] = []
    notes: list[str] = []

    existing_by_kind = {
        "layer": {entry["name"].lower(): entry for entry in existing.get("layers", [])},
        "table": {entry["name"].lower(): entry for entry in existing.get("tables", [])},
    }

    for item in expected:

        other_kind = "table" if item.kind == "layer" else "layer"
        current = existing_by_kind[item.kind].get(item.name.lower())

        if current is None:

            if item.name.lower() in existing_by_kind[other_kind]:
                notes.append(f"{item.name}: exists as a {other_kind} but is defined as a {item.kind}.")
                continue

            actions.append(
                UpgradeAction(
                    kind="add_layer" if item.kind == "layer" else "add_table",
                    target=item.name,
                    description=f"add missing {item.kind}",
                    payload={"definition": deepcopy(item.definition)},
                )
            )
            continue

        if item.kind == "layer":
            expected_geometry = item.definition.get("geometryType")
            current_geometry = current.get("geometryType")
            if expected_geometry and current_geometry and expected_geometry != current_geometry:
                notes.append(
                    f"{item.name}: geometry type is {current_geometry} but defined as {expected_geometry}."
                )

        field_actions, field_notes = plan_fields(
            target=item.name,
            layer_id=current["id"],
            expected_fields=item.definition.get("fields", []),
            existing_fields=current.get("fields", []),
            ignored_field_names=[name for name in (current.get("editFieldsInfo") or {}).values() if name],
        )
        actions.extend(field_actions)
        notes.extend(field_notes)

    return actions, notes


def plan_fields(
    target: str,
    layer_id: int,
    expected_fields: list[dict],
    existing_fields: list[dict],
    ignored_field_names: list[str] | None = None,
) -> tuple[list[UpgradeAction], list[str]]:

    actions: list[UpgradeAction] = []
    notes: list[str] = []
    ignored = _SYSTEM_FIELD_NAMES | {name.lower() for name in ignored_field_names or []}

    existing_by_name = {str(f.get("name", "")).lower(): f for f in existing_fields}
    expected_names = {str(f["name"]).lower() for f in expected_fields}
    existing_has_oid = any(f.get("type") == "esriFieldTypeOID" for f in existing_fields)

    for expected_field in expected_fields:

        name = expected_field["name"]
        expected_type = expected_field.get("type")
        current = existing_by_name.get(name.lower())

        if current is None:

            if expected_type == "esriFieldTypeOID" and existing_has_oid:
                continue

            if expected_type in _UNADDABLE_FIELD_TYPES:
                notes.append(f"{target}.{name}: missing {expected_type} field; this cannot be added safely.")
                continue

            new_field = deepcopy(expected_field)
            description = f"add field '{name}' ({expected_type})"

            if new_field.get("nullable") is False:
                new_field["nullable"] = True
                description += " as nullable, since existing rows have no value"

            actions.append(
                UpgradeAction(
                    kind="add_field",
                    target=target,
                    description=description,
                    payload={"layer_id": layer_id, "field": new_field},
                )
            )
            continue

        current_type = current.get("type")

        if expected_type and current_type and expected_type != current_type:
            notes.append(f"{target}.{name}: type is {current_type} but defined as {expected_type}.")
            continue

        if expected_type == "esriFieldTypeString":

            expected_length = expected_field.get("length")
            current_length = current.get("length")

            if expected_length is not None and current_length is not None and expected_length > current_length:
                updated_field = deepcopy(current)
                updated_field["length"] = expected_length
                actions.append(
                    UpgradeAction(
                        kind="lengthen_field",
                        target=target,
                        description=f"lengthen field '{name}' from {current_length} to {expected_length}",
                        payload={"layer_id": layer_id, "field": updated_field},
                    )
                )

        # A required field in the service that the definition treats as
        # optional would make inserts without a value fail.
        if current.get("nullable") is False and expected_field.get("nullable", True) is True:
            if current_type not in _UNADDABLE_FIELD_TYPES:
                notes.append(f"{target}.{name}: is required in the service but optional in its definition.")

    for name_lower, current in existing_by_name.items():

        if name_lower in expected_names or name_lower in ignored:
            continue

        if current.get("type") in ("esriFieldTypeOID", "esriFieldTypeGeometry"):
            continue

        notes.append(f"{target}.{current.get('name')}: exists in the service but not in its definition; not removed.")

    return actions, notes


# ---------------------------------------------------------------------------
# Manifest
# ---------------------------------------------------------------------------


def _same_value(a: Any, b: Any) -> bool:
    return (a if a not in ("", None) else None) == (b if b not in ("", None) else None)


def plan_manifest(
    desired_rows: list[dict[str, Any]],
    existing_rows: list[dict[str, Any]],
) -> tuple[list[UpgradeAction], list[str]]:
    """Rows are matched on tool_name, case-insensitively, as set_up() does."""

    actions: list[UpgradeAction] = []
    notes: list[str] = []

    existing_by_name = {
        str(row.get("tool_name") or "").lower().strip(): row for row in existing_rows if row.get("tool_name")
    }

    desired_names = set()

    for desired in desired_rows:

        name = desired["tool_name"]
        key = name.lower().strip()
        desired_names.add(key)
        current = existing_by_name.get(key)

        if current is None:
            actions.append(
                UpgradeAction(
                    kind="add_tool",
                    target=f"manifest:{name}",
                    description=f"add tool '{name}' ({desired['tool_code']})",
                    payload={"row": dict(desired)},
                )
            )
            continue

        changes = {
            column: value
            for column, value in desired.items()
            if column != "tool_name" and not _same_value(current.get(column), value)
        }

        if changes:
            detail = "; ".join(f"{column}: {current.get(column)!r} -> {value!r}" for column, value in changes.items())
            actions.append(
                UpgradeAction(
                    kind="update_tool",
                    target=f"manifest:{name}",
                    description=f"update {detail}",
                    payload={"objectid": current.get("objectid"), "current": dict(current), "changes": changes},
                )
            )

    for key, current in existing_by_name.items():
        if key not in desired_names:
            notes.append(f"manifest:{current.get('tool_name')}: tool is no longer defined; row not removed.")

    return actions, notes


# ---------------------------------------------------------------------------
# Metadata
# ---------------------------------------------------------------------------


def plan_metadata(
    expected_description: str,
    expected_tags: list[str],
    current_description: str | None,
    current_tags: list[str],
) -> UpgradeAction | None:
    """Mirrors set_up(): empty expected values are left alone, not cleared."""

    changes: dict[str, Any] = {}
    details: list[str] = []

    if expected_description and expected_description.strip() != (current_description or "").strip():
        changes["description"] = expected_description
        details.append("description")

    if expected_tags and {t.lower().strip() for t in expected_tags} != {t.lower().strip() for t in current_tags}:
        changes["tags"] = list(expected_tags)
        details.append(f"tags {sorted(current_tags)} -> {sorted(expected_tags)}")

    if not changes:
        return None

    return UpgradeAction(
        kind="update_metadata",
        target="service",
        description=f"update {', '.join(details)}",
        payload=changes,
    )
