from giscado import (
    ToolboxBase,
    Tool,
    LayerDefinition,
    RegionDefinition,
    SettingDefinition,
    FieldDefinition,
    ToolContext,
)


def hello_action(context: ToolContext) -> bool:

    context.message.info("Hello from the Hello Tool!")

    return True


class HelloToolbox(ToolboxBase):

    feature_service_name = "hello_toolbox_<region>"
    feature_service_description = "Hello Toolbox"

    tools = [
        Tool(
            name="Hello Tool",
            code="hello",
            action=hello_action,
            feature_input_type="None",
        ),
    ]

    output_layer_definitions = [
        LayerDefinition(
            name="Hello",
            description="Hello Layer",
            geometry_type="point",
            fields=[
                FieldDefinition(name="greeting", field_type="string"),
            ],
        ),
    ]

    settings = [
        SettingDefinition(
            name="dummy_source_data_feature_layer_url",
            description="URL for source data",
            field_type="string",
        ),
    ]


if __name__ == "__main__":

    from os import getenv
    from dotenv import load_dotenv
    import logging
    import sys

    # set up logging
    root = logging.getLogger()
    root.setLevel(logging.INFO)

    handler = logging.StreamHandler(sys.stdout)
    handler.setLevel(logging.INFO)

    handler.setFormatter(
        logging.Formatter("%(asctime)s | %(levelname)s | %(name)s | %(message)s"),
    )

    root.handlers.clear()
    root.addHandler(handler)

    # get required environment variables
    load_dotenv()

    arcgis_portal_url = getenv("ARCGIS_PORTAL_URL")
    arcgis_username = getenv("ARCGIS_USERNAME")
    arcgis_password = getenv("ARCGIS_PASSWORD")

    if not arcgis_portal_url:
        raise ValueError("ARCIS_PORTAL_URL environment variable is required.")

    if not arcgis_username:
        raise ValueError("ARCIS_USERNAME environment variable is required.")

    if not arcgis_password:
        raise ValueError("ARCIS_PASSWORD environment variable is required.")

    workspace_feature_layer_url = getenv("WORKSPACE_FEATURE_LAYER_URL")
    input_feature_layer_url = getenv("INPUT_FEATURE_LAYER_URL")

    if not workspace_feature_layer_url:
        raise ValueError("WORKSPACE_FEATURE_LAYER_URL environment variable is required.")

    if not input_feature_layer_url:
        raise ValueError("INPUT_FEATURE_LAYER_URL environment variable is required.")

    datum_transformation_lookup_table_url = getenv("DATUM_TRANSFORMATION_LOOKUP_TABLE_URL")

    if not datum_transformation_lookup_table_url:
        raise ValueError("DATUM_TRANSFORMATION_LOOKUP_TABLE_URL environment variable is required.")

    regions = [
        RegionDefinition(
            name="gb",
            epsg_code=27700,
            settings={
                "dummy_source_data_feature_layer_url": "http://www.google.com",
            },
        ),
    ]

    toolbox = HelloToolbox(
        arcgis_portal_url=arcgis_portal_url,
        arcgis_username=arcgis_username,
        arcgis_password=arcgis_password,
        datum_transformation_lookup_table_url=datum_transformation_lookup_table_url,
        workspace_feature_layer_url=workspace_feature_layer_url,
        input_feature_layer_url=input_feature_layer_url,
        regions=regions,
    )

    toolbox.set_up()
    toolbox.process_queue()
