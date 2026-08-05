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

    context.info("Retrieving input features...")
    input_features = context.get_input_features(return_centroid=True)

    if not input_features:
        context.error("No input features provided.")
        return False

    context.info("Input features retrieved successfully.")

    context.info("Retrieving output layer...")
    output_layer = context.get_output_layer("hello_output")

    if output_layer is None:
        context.error("Output layer 'hello_output' not found.")
        return False

    context.info("Output layer retrieved successfully.")

    all_success = True

    for index, feature in enumerate(input_features):

        context.info(f"Processing feature {index + 1} of {len(input_features)}...")

        if feature.centroid is None:
            context.error("Feature centroid is None.")
            all_success = False
            continue

        context.info(f"Feature centroid: {feature.centroid.x}, {feature.centroid.y}")

        context.info("Creating output point feature...")

        output_feature = output_layer.new_point(
            x=feature.centroid.x,
            y=feature.centroid.y,
        )

        if output_feature is None:
            context.error("Failed to create output feature.")
            all_success = False
            continue

        context.info("Output feature created successfully.")

        output_feature["greeting"] = "Hello from GIScado!"

        success = output_layer.add_feature(output_feature)

        if not success:
            all_success = False
            context.error("Failed to add feature to output layer.")
            continue

        context.info(f"Feature {index + 1} processed successfully.")

    return all_success


class HelloToolbox(ToolboxBase):

    feature_service_description = "Hello Toolbox"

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
    crs_table_url = getenv("CRS_TABLE_URL")

    if use_datum_transformation_lookup_table and not datum_transformation_lookup_table_url:
        raise ValueError(
            "DATUM_TRANSFORMATION_LOOKUP_TABLE_URL environment variable is "
            "required when USE_DATUM_TRANSFORMATION_LOOKUP_TABLE is true."
        )

    if use_datum_transformation_lookup_table and not crs_table_url:
        raise ValueError(
            "CRS_TABLE_URL environment variable is "
            "required when USE_DATUM_TRANSFORMATION_LOOKUP_TABLE is true."
        )

    dummy_setting = getenv("DUMMY_SETTING")

    if not dummy_setting:
        raise ValueError("DUMMY_SETTING environment variable is required.")

    feature_service_name = "hello_toolbox_gb"
    epsg_code = 27700
    dummy_setting = "hola"

    toolbox = HelloToolbox(
        arcgis_portal_url=arcgis_portal_url,
        arcgis_username=arcgis_username,
        arcgis_password=arcgis_password,
        feature_service_name=feature_service_name,
        epsg_code=epsg_code,
        setting_values={
            "dummy_setting": dummy_setting,
        },
        use_datum_transformation_lookup_table=use_datum_transformation_lookup_table,
        datum_transformation_lookup_table_url=datum_transformation_lookup_table_url,
        crs_table_url=crs_table_url,
        workspace_layer_url=workspace_layer_url,
        input_layer_urls={
            "hello_input": input_layer_url,
        },
        share_groups=["Land Management"],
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
