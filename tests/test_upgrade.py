from copy import deepcopy

import pytest

from giscado.definitions import FieldDefinition, GeometryDefinition, InputLayerDefinition, OutputLayerDefinition
from giscado.gis import ToolboxRow
from giscado.tool import Tool, ToolContext
from giscado.toolbox import ToolboxBase, manifest_table_definition, queue_table_definition
from giscado.upgrade import (
    ExpectedSchemaItem,
    UpgradeAction,
    UpgradeReport,
    plan_fields,
    plan_manifest,
    plan_metadata,
    plan_schema,
)


def _string(name, length=255, nullable=True):
    return {"name": name, "type": "esriFieldTypeString", "alias": name, "length": length, "nullable": nullable}


def _kinds(actions):
    return [action.kind for action in actions]


# ---------------------------------------------------------------------------
# plan_fields
# ---------------------------------------------------------------------------


class TestPlanFields:

    def test_no_changes(self):
        fields = [_string("label")]
        actions, notes = plan_fields("layer", 1, fields, deepcopy(fields))
        assert actions == [] and notes == []

    def test_adds_missing_nullable_field(self):
        actions, notes = plan_fields("layer", 3, [_string("label")], [])
        assert _kinds(actions) == ["add_field"]
        assert actions[0].payload == {"layer_id": 3, "field": _string("label")}
        assert notes == []

    def test_required_field_is_added_as_nullable(self):
        actions, _ = plan_fields("layer", 1, [_string("label", nullable=False)], [])
        assert actions[0].payload["field"]["nullable"] is True
        assert "as nullable" in actions[0].description

    def test_shorter_field_is_noted_not_lengthened(self):
        actions, notes = plan_fields("queue", 5, [_string("ids", length=32768)], [_string("ids", length=2048)])
        assert actions == []
        assert notes == [
            "queue.ids: length is 2048 but defined as 32768; "
            "upgrade() cannot lengthen fields, so recreate the field to change it."
        ]

    def test_never_shortens(self):
        actions, notes = plan_fields("queue", 5, [_string("ids", length=255)], [_string("ids", length=2048)])
        assert actions == [] and notes == []

    def test_name_match_ignores_case(self):
        actions, notes = plan_fields("layer", 1, [_string("label")], [_string("LABEL")])
        assert actions == [] and notes == []

    def test_type_change_is_noted_not_applied(self):
        current = {"name": "score", "type": "esriFieldTypeInteger", "nullable": True}
        expected = {"name": "score", "type": "esriFieldTypeDouble", "nullable": True}
        actions, notes = plan_fields("layer", 1, [expected], [current])
        assert actions == []
        assert "type is esriFieldTypeInteger" in notes[0]

    def test_type_change_on_string_does_not_lengthen(self):
        current = {"name": "x", "type": "esriFieldTypeInteger", "nullable": True}
        actions, notes = plan_fields("layer", 1, [_string("x", length=9999)], [current])
        assert actions == [] and len(notes) == 1

    def test_missing_globalid_is_noted_not_added(self):
        expected = {"name": "globalid", "type": "esriFieldTypeGlobalID", "nullable": False}
        actions, notes = plan_fields("layer", 1, [expected], [])
        assert actions == []
        assert "cannot be added safely" in notes[0]

    def test_differently_named_oid_counts_as_present(self):
        expected = {"name": "objectid", "type": "esriFieldTypeOID"}
        actions, notes = plan_fields("layer", 1, [expected], [{"name": "FID", "type": "esriFieldTypeOID"}])
        assert actions == [] and notes == []

    def test_extra_field_is_noted(self):
        actions, notes = plan_fields("layer", 1, [], [_string("old_label")])
        assert actions == []
        assert "old_label" in notes[0] and "not removed" in notes[0]

    def test_system_fields_are_ignored(self):
        existing = [
            {"name": "Shape__Area", "type": "esriFieldTypeDouble"},
            {"name": "Shape__Length", "type": "esriFieldTypeDouble"},
            {"name": "CreationDate", "type": "esriFieldTypeDate"},
            {"name": "OBJECTID", "type": "esriFieldTypeOID"},
        ]
        actions, notes = plan_fields("layer", 1, [], existing)
        assert actions == [] and notes == []

    def test_enterprise_editor_tracking_fields_are_ignored(self):
        existing = [
            {"name": n, "type": "esriFieldTypeString"}
            for n in ("created_user", "created_date", "last_edited_user", "last_edited_date")
        ]
        actions, notes = plan_fields("layer", 1, [], existing)
        assert actions == [] and notes == []

    def test_fields_named_in_edit_fields_info_are_ignored(self):
        existing = [{"name": "made_by", "type": "esriFieldTypeString"}]
        actions, notes = plan_fields("layer", 1, [], existing, ignored_field_names=["made_by"])
        assert actions == [] and notes == []

    def test_required_in_service_but_optional_in_definition_is_noted(self):
        actions, notes = plan_fields("layer", 1, [_string("label", nullable=True)], [_string("label", nullable=False)])
        assert actions == []
        assert "required in the service" in notes[0]

    def test_optional_in_service_but_required_in_definition_is_quiet(self):
        # The state upgrade() itself leaves behind after adding a required field.
        actions, notes = plan_fields("layer", 1, [_string("label", nullable=False)], [_string("label", nullable=True)])
        assert actions == [] and notes == []


# ---------------------------------------------------------------------------
# plan_schema
# ---------------------------------------------------------------------------


def _layer(name, geometry="esriGeometryPoint", fields=None):
    return {"name": name, "geometryType": geometry, "fields": fields or []}


class TestPlanSchema:

    def test_adds_missing_layer_and_table(self):
        expected = [
            ExpectedSchemaItem("table", {"name": "Queue", "fields": []}),
            ExpectedSchemaItem("layer", _layer("results")),
        ]
        actions, notes = plan_schema(expected, {"layers": [], "tables": []})
        assert _kinds(actions) == ["add_table", "add_layer"]
        assert actions[1].payload["definition"]["name"] == "results"
        assert notes == []

    def test_plans_fields_on_existing_layer(self):
        expected = [ExpectedSchemaItem("layer", _layer("results", fields=[_string("label")]))]
        existing = {"layers": [{"id": 7, **_layer("results")}], "tables": []}
        actions, _ = plan_schema(expected, existing)
        assert _kinds(actions) == ["add_field"]
        assert actions[0].payload["layer_id"] == 7

    def test_geometry_mismatch_is_noted(self):
        expected = [ExpectedSchemaItem("layer", _layer("results", geometry="esriGeometryPolygon"))]
        existing = {"layers": [{"id": 0, **_layer("results", geometry="esriGeometryPoint")}], "tables": []}
        actions, notes = plan_schema(expected, existing)
        assert actions == []
        assert "geometry type" in notes[0]

    def test_edit_fields_info_is_passed_through(self):
        existing = {
            "layers": [
                {
                    "id": 0,
                    **_layer("results", fields=[{"name": "who", "type": "esriFieldTypeString"}]),
                    "editFieldsInfo": {"creatorField": "who"},
                }
            ],
            "tables": [],
        }
        actions, notes = plan_schema([ExpectedSchemaItem("layer", _layer("results"))], existing)
        assert actions == [] and notes == []

    def test_layer_existing_as_table_is_noted_not_added(self):
        expected = [ExpectedSchemaItem("layer", _layer("results"))]
        existing = {"layers": [], "tables": [{"id": 0, "name": "results", "fields": []}]}
        actions, notes = plan_schema(expected, existing)
        assert actions == []
        assert "exists as a table" in notes[0]


# ---------------------------------------------------------------------------
# plan_manifest
# ---------------------------------------------------------------------------


def _row(name="Hello Tool", code="hello", url=None, **extra):
    return {
        "tool_code": code,
        "tool_name": name,
        "feature_input_type": "none" if url is None else "multi",
        "input_layer_url": url,
        "input_layer_globalid_field_name": None if url is None else "globalid",
        **extra,
    }


class TestPlanManifest:

    def test_adds_missing_tool(self):
        actions, notes = plan_manifest([_row()], [])
        assert _kinds(actions) == ["add_tool"]
        assert actions[0].payload["row"] == _row()

    def test_unchanged_row(self):
        actions, notes = plan_manifest([_row()], [_row(objectid=1)])
        assert actions == [] and notes == []

    def test_empty_string_and_none_are_equal(self):
        actions, _ = plan_manifest([_row()], [_row(objectid=1, input_layer_url="")])
        assert actions == []

    def test_updates_changed_row_and_logs_old_and_new(self):
        desired = _row(url="https://new/FeatureServer/2")
        current = _row(url="https://old/FeatureServer/0", objectid=4)
        actions, _ = plan_manifest([desired], [current])
        assert _kinds(actions) == ["update_tool"]
        assert actions[0].payload["objectid"] == 4
        assert actions[0].payload["changes"] == {"input_layer_url": "https://new/FeatureServer/2"}
        assert "https://old/FeatureServer/0" in actions[0].description

    def test_matches_on_tool_name_ignoring_case(self):
        actions, _ = plan_manifest([_row(name="Hello Tool")], [_row(name="hello tool", objectid=1)])
        assert actions == []

    def test_tool_no_longer_defined_is_noted(self):
        actions, notes = plan_manifest([], [_row(objectid=1)])
        assert actions == []
        assert "no longer defined" in notes[0]


# ---------------------------------------------------------------------------
# plan_metadata
# ---------------------------------------------------------------------------


class TestPlanMetadata:

    def test_no_change(self):
        assert plan_metadata("Desc", ["a", "b"], "Desc", ["B", "a"]) is None

    def test_description_change(self):
        action = plan_metadata("New", [], "Old", [])
        assert action is not None and action.payload == {"description": "New"}

    def test_tags_change(self):
        action = plan_metadata("Desc", ["a"], "Desc", ["b"])
        assert action is not None and action.payload == {"tags": ["a"]}

    def test_empty_expected_tags_are_not_cleared(self):
        assert plan_metadata("Desc", [], "Desc", ["existing"]) is None


# ---------------------------------------------------------------------------
# UpgradeReport
# ---------------------------------------------------------------------------


class TestUpgradeReport:

    def test_dry_run_has_no_failures(self):
        report = UpgradeReport(dry_run=True, actions=[UpgradeAction("add_layer", "x", "add missing layer")])
        assert report.has_changes
        assert report.failed == []
        assert not report.succeeded
        assert "Dry run" in report.summary()

    def test_failed_action_is_reported(self):
        action = UpgradeAction("add_field", "q", "add field 'x'", error="ArcGIS rejected the change")
        report = UpgradeReport(dry_run=False, actions=[action])
        assert report.failed == [action]
        assert not report.succeeded
        assert "FAILED (ArcGIS rejected the change)" in report.summary()

    def test_no_changes_summary(self):
        assert "No changes needed" in UpgradeReport(dry_run=True).summary()


# ---------------------------------------------------------------------------
# ToolboxBase.upgrade() against a fake feature service
# ---------------------------------------------------------------------------


class _FakeTable:

    def __init__(self, service, name):
        self.service = service
        self.name = name
        self.url = f"{service.url}/{service.entries[name]['id']}"

    def get_field_length(self, field_name):
        for f in self.service.entries[self.name]["fields"]:
            if f["name"].lower() == field_name.lower():
                return f.get("length")
        return None

    def query(self, where, out_fields=["*"]):
        return [ToolboxRow(dict(row)) for row in self.service.rows.get(self.name, [])]

    def add_row(self, **kwargs):
        rows = self.service.rows.setdefault(self.name, [])
        rows.append({"objectid": len(rows) + 1, **kwargs})
        return True

    def update_row(self, row):
        data = row.to_dict()
        for i, existing in enumerate(self.service.rows[self.name]):
            if existing["objectid"] == data["objectid"]:
                self.service.rows[self.name][i] = data
                return True
        return False


class _FakeFeatureService:

    url = "https://example.com/FeatureServer"

    def __init__(self, description="", tags=None, reject_field_updates=False, ignore_field_updates=False):
        self.description = description
        self.tags = tags or []
        self.entries: dict[str, dict] = {}
        self.rows: dict[str, list] = {}
        self.reject_field_updates = reject_field_updates
        # Report success but change nothing, as ArcGIS Enterprise 11.5 does for field lengths.
        # Applied to adding fields, the only field change upgrade() makes.
        self.ignore_field_updates = ignore_field_updates
        self.calls: list[str] = []

    def _add(self, kind, definition):
        self.entries[definition["name"]] = {
            "id": len(self.entries),
            "kind": kind,
            "geometryType": definition.get("geometryType"),
            "fields": deepcopy(definition.get("fields", [])),
        }

    def get_schema(self):
        schema = {"layers": [], "tables": []}
        for name, entry in self.entries.items():
            schema[entry["kind"] + "s"].append(
                {"id": entry["id"], "name": name, "geometryType": entry["geometryType"], "fields": deepcopy(entry["fields"])}
            )
        return schema

    def _by_id(self, layer_id):
        return next(e for e in self.entries.values() if e["id"] == layer_id)

    def get_layer_fields(self, layer_id):
        return deepcopy(self._by_id(layer_id)["fields"])

    def add_table(self, definition):
        self.calls.append(f"add_table:{definition['name']}")
        self._add("table", definition)
        return _FakeTable(self, definition["name"])

    def add_layer(self, definition):
        self.calls.append(f"add_layer:{definition['name']}")
        self._add("layer", definition)
        return _FakeTable(self, definition["name"])

    def add_fields(self, layer_id, fields):
        self.calls.append(f"add_fields:{layer_id}:{[f['name'] for f in fields]}")
        if self.reject_field_updates:
            return False
        if self.ignore_field_updates:
            return True
        self._by_id(layer_id)["fields"].extend(deepcopy(fields))
        return True

    def get_layer_by_name(self, name):
        entry = self.entries.get(name)
        return _FakeTable(self, name) if entry and entry["kind"] == "layer" else None

    def get_table_by_name(self, name):
        entry = self.entries.get(name)
        return _FakeTable(self, name) if entry and entry["kind"] == "table" else None

    def update_metadata(self, description=None, tags=None):
        self.calls.append("update_metadata")
        if description:
            self.description = description
        if tags:
            self.tags = list(tags)


class _FakeGIS:

    def __init__(self, service):
        self.service = service

    def find_feature_service(self, name):
        return self.service


def _action(context: ToolContext) -> bool:
    return True


class _UpgradeToolbox(ToolboxBase):

    feature_service_description = "Upgrade test toolbox"

    tools = [
        Tool(name="Hello Tool", code="hello", action=_action),
        Tool(name="Sites Tool", code="sites", action=_action, feature_input_type="multi", input_layer_key="sites"),
    ]

    output_layers = [
        OutputLayerDefinition(
            name="results",
            description="Results",
            geometry=GeometryDefinition(geometry_type="point"),
            fields=[
                FieldDefinition(name="label", field_type="string"),
                FieldDefinition(name="score", field_type="double"),
            ],
        ),
    ]

    input_layers = [
        InputLayerDefinition(key="sites", geometry=GeometryDefinition(geometry_type="polygon"), hosted=True),
    ]


def _toolbox(service) -> _UpgradeToolbox:
    # Skip __init__, which connects to ArcGIS; set the attributes upgrade() uses.
    toolbox = _UpgradeToolbox.__new__(_UpgradeToolbox)
    toolbox._gis = _FakeGIS(service)
    toolbox.feature_service_name = "upgrade_test"
    toolbox.epsg_code = 27700
    toolbox.input_layer_urls = {}
    toolbox.tags = ["giscado"]
    toolbox.share_groups = []
    toolbox._set_up_state = None
    return toolbox


def _old_deployment() -> _FakeFeatureService:
    """A service as an earlier giscado version would have left it."""

    service = _FakeFeatureService(description="Upgrade test toolbox", tags=["giscado"])

    manifest = manifest_table_definition("ToolboxManifest")
    queue = queue_table_definition("ToolboxQueue")
    for f in queue["fields"]:
        if f["name"] == "input_feature_ids":
            f["length"] = 2048

    results = OutputLayerDefinition(
        name="results",
        description="Results",
        geometry=GeometryDefinition(geometry_type="point"),
        fields=[FieldDefinition(name="label", field_type="string")],
    ).to_dict()

    service._add("table", manifest)
    service._add("table", queue)
    service._add("layer", results)
    service.rows["ToolboxManifest"] = [
        {"objectid": 1, "tool_code": "hello", "tool_name": "Hello Tool", "feature_input_type": "none",
         "input_layer_url": None, "input_layer_globalid_field_name": None},
    ]
    return service


class TestToolboxUpgrade:

    def test_dry_run_plans_but_changes_nothing(self):
        service = _old_deployment()
        before = deepcopy((service.entries, service.rows))

        report = _toolbox(service).upgrade()

        assert report.dry_run
        assert _kinds(report.actions) == ["add_field", "add_layer", "add_tool"]
        assert any("input_feature_ids: length is 2048 but defined as 32768" in n for n in report.notes)
        assert service.calls == []
        assert (service.entries, service.rows) == before
        # The new tool's URL is a placeholder until the hosted layer exists.
        assert "<new hosted layer: sites>" in report.actions[-1].payload["row"]["input_layer_url"]

    def test_apply_upgrades_old_deployment(self):
        service = _old_deployment()
        toolbox = _toolbox(service)

        report = toolbox.upgrade(dry_run=False)

        assert report.succeeded, report.summary()
        # Fields are never lengthened; the short queue field is reported instead.
        queue_fields = {f["name"]: f for f in service.entries["ToolboxQueue"]["fields"]}
        assert queue_fields["input_feature_ids"]["length"] == 2048
        assert not any(call.startswith("update") for call in service.calls)
        assert any("input_feature_ids: length is 2048" in n for n in report.notes)
        result_fields = {f["name"]: f for f in service.entries["results"]["fields"]}
        assert result_fields["score"]["nullable"] is True
        assert "sites" in service.entries

        sites_row = next(r for r in service.rows["ToolboxManifest"] if r["tool_code"] == "sites")
        sites_id = service.entries["sites"]["id"]
        assert sites_row["input_layer_url"] == f"{service.url}/{sites_id}"

        # The toolbox now reports as set up.
        assert toolbox.is_set_up

    def test_second_run_has_nothing_to_do(self):
        service = _old_deployment()
        _toolbox(service).upgrade(dry_run=False)
        service.calls.clear()

        report = _toolbox(service).upgrade(dry_run=False)

        assert report.actions == []
        assert service.calls == []

    def test_rejected_change_is_reported_as_failed_and_remaining(self):
        service = _old_deployment()
        service.reject_field_updates = True

        report = _toolbox(service).upgrade(dry_run=False)

        assert not report.succeeded
        assert [a.kind for a in report.failed] == ["add_field"]
        assert [a.kind for a in report.remaining] == ["add_field"]
        # Other changes still went ahead.
        assert "sites" in service.entries

    def test_change_reported_but_not_made_is_failed_not_applied(self):
        service = _old_deployment()
        service.ignore_field_updates = True

        report = _toolbox(service).upgrade(dry_run=False)

        assert not report.succeeded
        add_field = [a for a in report.actions if a.kind == "add_field"][0]
        assert not add_field.applied
        assert "did not take effect" in add_field.error
        summary = report.summary()
        assert "[FAILED (the portal reported success" in summary
        # Listed once as failed, not again as outstanding.
        assert "Still outstanding" not in summary

    def test_missing_feature_service_raises(self):
        toolbox = _toolbox(None)
        with pytest.raises(RuntimeError, match="set_up"):
            toolbox.upgrade()

    def test_misconfigured_tool_fails_before_any_change(self):
        service = _old_deployment()
        before = deepcopy((service.entries, service.rows))
        toolbox = _toolbox(service)
        toolbox.tools = [
            Tool(name="Typo Tool", code="typo", action=_action, feature_input_type="multi", input_layer_key="site"),
        ]

        with pytest.raises(ValueError, match="not one of the toolbox's input layers"):
            toolbox.upgrade(dry_run=False)

        assert service.calls == []
        assert (service.entries, service.rows) == before
