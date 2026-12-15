import logging

import pytest

from giscado.definitions import (
    FieldDefinition,
    GeometryDefinition,
    InputLayerDefinition,
    OutputLayerDefinition,
)
from giscado.tool import ToolContext
from giscado.toolbox import QUEUE_INPUT_FEATURE_IDS_LENGTH, ToolboxBase, _ToolBoxSetup


def _polygon() -> GeometryDefinition:
    return GeometryDefinition(geometry_type="polygon")


# ---------------------------------------------------------------------------
# InputLayerDefinition
# ---------------------------------------------------------------------------


class TestHostedInputLayerDefinition:

    def test_external_by_default(self):
        layer_def = InputLayerDefinition(key="sites", geometry=_polygon())
        assert layer_def.hosted is False
        assert layer_def.workspace_id_field_name is None

    def test_external_has_no_layer_definition(self):
        layer_def = InputLayerDefinition(key="sites", geometry=_polygon())
        with pytest.raises(ValueError):
            layer_def.to_dict()

    def test_external_cannot_define_fields(self):
        with pytest.raises(ValueError):
            InputLayerDefinition(
                key="sites",
                geometry=_polygon(),
                fields=[FieldDefinition(name="label", field_type="string")],
            )

    def test_hosted_is_scoped_by_workspace(self):
        layer_def = InputLayerDefinition(key="sites", geometry=_polygon(), hosted=True)
        assert layer_def.workspace_id_field_name == "workspace_id"

    def test_hosted_to_dict(self):
        layer_def = InputLayerDefinition(
            key="sites",
            geometry=_polygon(),
            hosted=True,
            description="Sites to assess",
            fields=[FieldDefinition(name="label", field_type="string")],
        )

        definition = layer_def.to_dict()

        assert definition["name"] == "sites"
        assert definition["description"] == "Sites to assess"
        assert definition["geometryType"] == "esriGeometryPolygon"
        assert definition["globalIdField"] == "globalid"
        assert definition["hasGlobalID"] is True

        fields = {field["name"]: field for field in definition["fields"]}
        assert fields["objectid"]["type"] == "esriFieldTypeOID"
        assert fields["workspace_id"]["type"] == "esriFieldTypeGUID"
        assert fields["globalid"]["type"] == "esriFieldTypeGlobalID"
        assert fields["label"]["type"] == "esriFieldTypeString"

    def test_hosted_default_description(self):
        layer_def = InputLayerDefinition(key="sites", geometry=_polygon(), hosted=True)
        assert layer_def.to_dict()["description"]

    def test_hosted_requires_standard_globalid_name(self):
        with pytest.raises(ValueError):
            InputLayerDefinition(key="sites", geometry=_polygon(), hosted=True, globalid_field_name="guid")

    def test_hosted_rejects_globalid_field(self):
        with pytest.raises(ValueError):
            InputLayerDefinition(
                key="sites",
                geometry=_polygon(),
                hosted=True,
                fields=[FieldDefinition(name="globalid", field_type="guid")],
            )

    def test_hosted_rejects_duplicate_fields(self):
        with pytest.raises(ValueError):
            InputLayerDefinition(
                key="sites",
                geometry=_polygon(),
                hosted=True,
                fields=[
                    FieldDefinition(name="label", field_type="string"),
                    FieldDefinition(name="label", field_type="integer"),
                ],
            )

    def test_hosted_key_must_be_valid_layer_name(self):
        with pytest.raises(ValueError):
            InputLayerDefinition(key="my sites", geometry=_polygon(), hosted=True)


# ---------------------------------------------------------------------------
# ToolboxBase._verify_input_layers
# ---------------------------------------------------------------------------


class TestVerifyInputLayers:

    output_layers = [
        OutputLayerDefinition(name="results", description="Results", geometry=_polygon()),
    ]

    def test_valid_mix_of_external_and_hosted(self):
        ToolboxBase._verify_input_layers(
            input_layers=[
                InputLayerDefinition(key="external", geometry=_polygon()),
                InputLayerDefinition(key="hosted", geometry=_polygon(), hosted=True),
            ],
            output_layers=self.output_layers,
            input_layer_urls={"external": "https://example.com/FeatureServer/0"},
        )

    def test_duplicate_keys(self):
        with pytest.raises(ValueError, match="unique"):
            ToolboxBase._verify_input_layers(
                input_layers=[
                    InputLayerDefinition(key="sites", geometry=_polygon()),
                    InputLayerDefinition(key="sites", geometry=_polygon(), hosted=True),
                ],
                output_layers=self.output_layers,
                input_layer_urls={},
            )

    def test_hosted_layer_given_url(self):
        with pytest.raises(ValueError, match="hosted"):
            ToolboxBase._verify_input_layers(
                input_layers=[InputLayerDefinition(key="sites", geometry=_polygon(), hosted=True)],
                output_layers=self.output_layers,
                input_layer_urls={"sites": "https://example.com/FeatureServer/0"},
            )

    def test_hosted_layer_clashes_with_output_layer(self):
        with pytest.raises(ValueError, match="output layer"):
            ToolboxBase._verify_input_layers(
                input_layers=[InputLayerDefinition(key="results", geometry=_polygon(), hosted=True)],
                output_layers=self.output_layers,
                input_layer_urls={},
            )


# ---------------------------------------------------------------------------
# ToolContext input feature helpers
# ---------------------------------------------------------------------------


class TestBuildInputFeaturesWhere:

    def test_external_layer_filters_by_globalid_only(self):
        where = ToolContext._build_input_features_where(
            globalid_field_name="globalid",
            input_feature_ids=["{A}", "{B}"],
            workspace_id_field_name=None,
            workspace_id="{W}",
        )
        assert where == "globalid IN ('{A}','{B}')"

    def test_hosted_layer_also_filters_by_workspace(self):
        where = ToolContext._build_input_features_where(
            globalid_field_name="globalid",
            input_feature_ids=["{A}"],
            workspace_id_field_name="workspace_id",
            workspace_id="{W}",
        )
        assert where == "globalid IN ('{A}') AND workspace_id = '{W}'"


class TestFindMissingFeatureIds:

    def test_none_missing(self):
        assert ToolContext._find_missing_feature_ids(["{A}", "{B}"], ["{A}", "{B}"]) == []

    def test_some_missing_preserves_requested_format(self):
        assert ToolContext._find_missing_feature_ids(["{A}", "{B}", "{C}"], ["{B}"]) == ["{A}", "{C}"]

    def test_ignores_braces_and_case(self):
        requested = ["d45cd7c3-3509-410d-9c64-eb520c0c5774"]
        returned = ["{D45CD7C3-3509-410D-9C64-EB520C0C5774}"]
        assert ToolContext._find_missing_feature_ids(requested, returned) == []

    def test_ignores_none_returned_ids(self):
        assert ToolContext._find_missing_feature_ids(["{A}"], [None]) == ["{A}"]


class TestGetAttributeCaseInsensitive:

    def test_exact_match(self):
        assert ToolContext._get_attribute_case_insensitive({"globalid": "x"}, "globalid") == "x"

    def test_different_case(self):
        assert ToolContext._get_attribute_case_insensitive({"GlobalID": "x"}, "globalid") == "x"

    def test_missing(self):
        assert ToolContext._get_attribute_case_insensitive({"other": "x"}, "globalid") is None


# ---------------------------------------------------------------------------
# Queue field length warning
# ---------------------------------------------------------------------------


class _FakeQueueTable:

    def __init__(self, length):
        self._length = length

    def get_field_length(self, field_name: str):
        assert field_name == "input_feature_ids"
        return self._length


class TestQueueFieldLengthWarning:

    def test_warns_for_old_length(self, caplog):
        with caplog.at_level(logging.WARNING):
            _ToolBoxSetup._warn_if_queue_input_feature_ids_too_short(_FakeQueueTable(2048))
        assert "input_feature_ids" in caplog.text
        assert "48 input features" in caplog.text

    def test_silent_for_current_length(self, caplog):
        with caplog.at_level(logging.WARNING):
            _ToolBoxSetup._warn_if_queue_input_feature_ids_too_short(_FakeQueueTable(QUEUE_INPUT_FEATURE_IDS_LENGTH))
        assert caplog.text == ""

    def test_silent_when_length_unknown(self, caplog):
        with caplog.at_level(logging.WARNING):
            _ToolBoxSetup._warn_if_queue_input_feature_ids_too_short(_FakeQueueTable(None))
        assert caplog.text == ""
