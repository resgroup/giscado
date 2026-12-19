import pytest

from giscado.definitions import GeometryDefinition, InputLayerDefinition
from giscado.tool import Tool, ToolContext
from giscado.toolbox import ToolboxBase, manifest_row_for_tool

URL = "https://example.com/FeatureServer/0"


def _action(context: ToolContext) -> bool:
    return True


def _tool(input_layer_key="sites", feature_input_type="multi", globalid="globalid") -> Tool:
    return Tool(
        name="Sites Tool",
        code="sites",
        action=_action,
        feature_input_type=feature_input_type,
        input_layer_key=input_layer_key,
        input_layer_globalid_field_name=globalid,
    )


def _external(key="sites") -> InputLayerDefinition:
    return InputLayerDefinition(key=key, geometry=GeometryDefinition(geometry_type="polygon"))


def _hosted(key="sites") -> InputLayerDefinition:
    return InputLayerDefinition(key=key, geometry=GeometryDefinition(geometry_type="polygon"), hosted=True)


# ---------------------------------------------------------------------------
# ToolboxBase._verify_tools
# ---------------------------------------------------------------------------


class TestVerifyTools:

    def test_external_layer_with_url(self):
        ToolboxBase._verify_tools([_tool()], [_external()], {"sites": URL})

    def test_hosted_layer_needs_no_url(self):
        ToolboxBase._verify_tools([_tool()], [_hosted()], {})

    def test_tool_without_feature_input_is_not_checked(self):
        tool = Tool(name="Hello", code="hello", action=_action)
        ToolboxBase._verify_tools([tool], [], {})

    def test_mistyped_input_layer_key(self):
        with pytest.raises(ValueError, match="'site'.*not one of the toolbox's input layers"):
            ToolboxBase._verify_tools([_tool(input_layer_key="site")], [_hosted()], {})

    def test_key_with_url_but_not_declared(self):
        # A URL alone is not enough: process_queue() only loads declared input layers.
        with pytest.raises(ValueError, match="not one of the toolbox's input layers"):
            ToolboxBase._verify_tools([_tool()], [], {"sites": URL})

    def test_external_layer_missing_url(self):
        with pytest.raises(ValueError, match="no URL was supplied"):
            ToolboxBase._verify_tools([_tool()], [_external()], {})

    def test_invalid_globalid_field_name(self):
        with pytest.raises(ValueError, match="invalid input_layer_globalid_field_name"):
            ToolboxBase._verify_tools([_tool(globalid="global-id")], [_hosted()], {})


# ---------------------------------------------------------------------------
# manifest_row_for_tool
# ---------------------------------------------------------------------------


class TestManifestRowForTool:

    def test_row(self):
        row = manifest_row_for_tool(_tool(), {"sites": URL})
        assert row == {
            "tool_code": "sites",
            "tool_name": "Sites Tool",
            "feature_input_type": "multi",
            "input_layer_url": URL,
            "input_layer_globalid_field_name": "globalid",
        }

    def test_invalid_globalid_field_name_is_rejected(self):
        # Previously unreachable: the validity check only ran for empty names.
        with pytest.raises(ValueError, match="invalid input_layer_globalid_field_name"):
            manifest_row_for_tool(_tool(globalid="global id"), {"sites": URL})

    def test_missing_globalid_field_name_is_rejected(self):
        tool = _tool()
        tool.input_layer_globalid_field_name = ""
        with pytest.raises(ValueError, match="must have an input_layer_globalid_field_name"):
            manifest_row_for_tool(tool, {"sites": URL})
