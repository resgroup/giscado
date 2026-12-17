import json
import logging

import pytest

from giscado.definitions import GeometryDefinition, InputLayerDefinition, OutputLayerDefinition, FieldDefinition
from giscado.gis import ToolboxRow
from giscado.tool import Tool, ToolContext
from giscado.toolbox import ToolboxBase, _ToolBoxSetup, is_guid

WORKSPACE_ID = "{430CDFE1-5841-4ED4-A89A-688E4547C118}"
FEATURE_ID = "{D45CD7C3-3509-410D-9C64-EB520C0C5774}"


def _action(context: ToolContext) -> bool:
    return True


def _multi_tool() -> Tool:
    return Tool(name="Multi", code="multi", action=_action, feature_input_type="multi", input_layer_key="sites")


def _prepare(workspace_id, input_feature_ids):
    # _prepare_inputs uses no instance state, so skip __init__ (which connects to ArcGIS).
    toolbox = ToolboxBase.__new__(ToolboxBase)
    row = ToolboxRow({"workspace_id": workspace_id, "input_feature_ids": input_feature_ids})
    return toolbox._prepare_inputs(_multi_tool(), row)


# ---------------------------------------------------------------------------
# is_guid
# ---------------------------------------------------------------------------


class TestIsGuid:

    @pytest.mark.parametrize(
        "value",
        [
            "{D45CD7C3-3509-410D-9C64-EB520C0C5774}",
            "D45CD7C3-3509-410D-9C64-EB520C0C5774",
            "d45cd7c3-3509-410d-9c64-eb520c0c5774",
        ],
    )
    def test_valid(self, value):
        assert is_guid(value)

    @pytest.mark.parametrize(
        "value",
        [
            "",
            "not-a-guid",
            "{D45CD7C3-3509-410D-9C64-EB520C0C5774",
            "D45CD7C3-3509-410D-9C64-EB520C0C5774}",
            "{D45CD7C3-3509-410D-9C64-EB520C0C5774}') OR (1=1",
            "D45CD7C3-3509-410D-9C64-EB520C0C577G",
            " D45CD7C3-3509-410D-9C64-EB520C0C5774",
            None,
            123,
        ],
    )
    def test_invalid(self, value):
        assert not is_guid(value)


# ---------------------------------------------------------------------------
# ToolboxBase._prepare_inputs
# ---------------------------------------------------------------------------


class TestPrepareInputs:

    def test_valid_inputs(self):
        valid, message, workspace_id, ids = _prepare(WORKSPACE_ID, json.dumps([FEATURE_ID]))
        assert valid, message
        assert workspace_id == WORKSPACE_ID
        assert ids == [FEATURE_ID]

    def test_invalid_workspace_id(self):
        valid, message, _, _ = _prepare("x' OR '1'='1", json.dumps([FEATURE_ID]))
        assert not valid
        assert "Workspace ID" in message

    def test_invalid_feature_id(self):
        valid, message, _, _ = _prepare(WORKSPACE_ID, json.dumps([FEATURE_ID, "x') OR (1=1"]))
        assert not valid
        assert "not valid GUIDs" in message

    def test_non_string_feature_id(self):
        valid, message, _, _ = _prepare(WORKSPACE_ID, json.dumps([FEATURE_ID, 42]))
        assert not valid

    def test_many_invalid_ids_are_truncated_in_message(self):
        valid, message, _, _ = _prepare(WORKSPACE_ID, json.dumps([f"bad{i}" for i in range(8)]))
        assert not valid
        assert "and 3 more" in message

    def test_malformed_json_fails_item_instead_of_raising(self):
        valid, message, _, _ = _prepare(WORKSPACE_ID, "[not json")
        assert not valid
        assert "not valid JSON" in message

    def test_json_not_a_list(self):
        valid, message, _, _ = _prepare(WORKSPACE_ID, json.dumps({"id": FEATURE_ID}))
        assert not valid


# ---------------------------------------------------------------------------
# Field drift warning
# ---------------------------------------------------------------------------


class _FakeLayer:

    def __init__(self, field_names):
        self._field_names = field_names

    def get_field_names(self):
        return self._field_names


def _output_definition() -> dict:
    return OutputLayerDefinition(
        name="results",
        description="Results",
        geometry=GeometryDefinition(geometry_type="point"),
        fields=[
            FieldDefinition(name="label", field_type="string"),
            FieldDefinition(name="score", field_type="double"),
        ],
    ).to_dict()


class TestLayerFieldDriftWarning:

    def test_warns_for_missing_fields(self, caplog):
        with caplog.at_level(logging.WARNING):
            _ToolBoxSetup._warn_if_layer_fields_missing(
                layer=_FakeLayer(["objectid", "workspace_id", "label"]),
                layer_name="results",
                layer_definition=_output_definition(),
            )
        assert "results" in caplog.text
        assert "score" in caplog.text
        assert "label" not in caplog.text.split("definition:")[1]

    def test_silent_when_fields_match_ignoring_case(self, caplog):
        with caplog.at_level(logging.WARNING):
            _ToolBoxSetup._warn_if_layer_fields_missing(
                layer=_FakeLayer(["OBJECTID", "Workspace_ID", "label", "score", "extra"]),
                layer_name="results",
                layer_definition=_output_definition(),
            )
        assert caplog.text == ""

    def test_silent_when_fields_unavailable(self, caplog):
        with caplog.at_level(logging.WARNING):
            _ToolBoxSetup._warn_if_layer_fields_missing(
                layer=_FakeLayer(None),
                layer_name="results",
                layer_definition=_output_definition(),
            )
        assert caplog.text == ""

    def test_hosted_input_layer_globalid_checked(self, caplog):
        definition = InputLayerDefinition(
            key="sites", geometry=GeometryDefinition(geometry_type="polygon"), hosted=True
        ).to_dict()
        with caplog.at_level(logging.WARNING):
            _ToolBoxSetup._warn_if_layer_fields_missing(
                layer=_FakeLayer(["objectid", "workspace_id"]),
                layer_name="sites",
                layer_definition=definition,
            )
        assert "globalid" in caplog.text
