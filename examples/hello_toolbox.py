from giscado import (
    ToolboxBase,
    Tool,
    InputLayerDefinition,
    OutputLayerDefinition,
    SettingDefinition,
    FieldDefinition,
    ToolContext,
    GeometryDefinition,
)


def hello_action(context: ToolContext) -> bool:

    context.info("Hello from the Hello Tool!")

    input_features = context.get_input_features(return_centroid=True)

    if not input_features:
        context.error("No input features provided.")
        return False

    output_layer = context.get_output_layer("hello_output")

    if output_layer is None:
        context.error("Output layer 'hello_output' not found.")
        return False

    all_success = True

    # TEST QUERY WITHIN DISTANCE
    #
    # workspace_feature = context.get_workspace_feature()
    #
    # input_layer = context.get_input_layer("hello_input")
    #
    # if input_layer is not None:
    #
    #     nearby_features = input_layer.get_features_within_distance(
    #         feature=workspace_feature,
    #         distance=100,
    #         unit="meters",
    #         out_fields=["*"],
    #         return_geometry=False,
    #         return_centroid=False,
    #     )
    #
    #     context.info(f"Found {len(nearby_features) if nearby_features else 0} nearby features.")

    if input_features is None:
        context.error("Failed to retrieve input features.")
        return False

    for feature in input_features:

        if feature.centroid is None:
            context.error("Feature centroid is None.")
            all_success = False
            continue

        output_feature = output_layer.new_point(
            x=feature.centroid.x,
            y=feature.centroid.y,
        )

        if output_feature is None:
            context.error("Failed to create output feature.")
            all_success = False
            continue

        output_feature["greeting"] = "Hello from GIScado!"

        success = output_layer.add_feature(output_feature)

        if not success:
            all_success = False
            context.error("Failed to add feature to output layer.")

    return all_success


class HelloToolbox(ToolboxBase):

    feature_service_description = "Hello Toolbox"
    workspace_global_id_field_name = "globalid"

    tools = [
        Tool(
            name="Hello Tool",
            code="hello",
            action=hello_action,
            feature_input_type="single",
            input_layer_key="hello_input",
        ),
    ]

    output_layers = [
        OutputLayerDefinition(
            name="hello_output",
            description="Hello Output Layer",
            geometry=GeometryDefinition(geometry_type="point"),
            fields=[
                FieldDefinition(name="greeting", field_type="string"),
            ],
        ),
    ]

    input_layers = [
        InputLayerDefinition(
            key="hello_input",
            geometry=GeometryDefinition(geometry_type="polygon"),
        ),
    ]

    settings = [
        SettingDefinition(
            name="dummy_setting",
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

    workspace_layer_url = getenv("WORKSPACE_LAYER_URL")
    input_layer_url = getenv("INPUT_LAYER_URL")

    if not workspace_layer_url:
        raise ValueError("WORKSPACE_LAYER_URL environment variable is required.")

    if not input_layer_url:
        raise ValueError("INPUT_LAYER_URL environment variable is required.")

    use_datum_transformation_lookup_table = getenv("USE_DATUM_TRANSFORMATION_LOOKUP_TABLE", "false").lower() in (
        "true",
        "1",
        "yes",
    )

    datum_transformation_lookup_table_url = getenv("DATUM_TRANSFORMATION_LOOKUP_TABLE_URL")

    if use_datum_transformation_lookup_table and not datum_transformation_lookup_table_url:
        raise ValueError(
            "DATUM_TRANSFORMATION_LOOKUP_TABLE_URL environment variable is "
            "required when USE_DATUM_TRANSFORMATION_LOOKUP_TABLE is true."
        )

    regions = [
        {
            "feature_service_name": "hello_toolbox_gb",
            "epsg_code": 27700,
            "settings": {
                "dummy_setting": "hola",
            },
        },
    ]

    for region in regions:

        toolbox = HelloToolbox(
            arcgis_portal_url=arcgis_portal_url,
            arcgis_username=arcgis_username,
            arcgis_password=arcgis_password,
            feature_service_name=region["feature_service_name"],
            epsg_code=region["epsg_code"],
            settings=region["settings"],
            use_datum_transformation_lookup_table=use_datum_transformation_lookup_table,
            datum_transformation_lookup_table_url=datum_transformation_lookup_table_url,
            workspace_layer_url=workspace_layer_url,
            input_layer_urls={
                "hello_input": input_layer_url,
            },
        )

        toolbox.set_up()

        toolbox.add_queue_item(
            tool_code="hello",
            workspace_id="{430CDFE1-5841-4ED4-A89A-688E4547C118}",
            input_feature_ids=[
                "{D45CD7C3-3509-410D-9C64-EB520C0C5774}",
            ],
        )

        toolbox.process_queue()
