import logging
import json
import re

from arcgis.gis import GIS
from arcgis.features import FeatureLayerCollection, FeatureLayer, Feature

from ._internals.workspace.input_feature import InputFeatureLayer
from ._internals.workspace.workspace import Workspace
from ._internals.gis.geodesy import Geodesy
from ._internals.gis.helpers import (
    get_gis,
    check_schema_change_success,
    check_feature_add_success,
)

from .tool import Tool, ToolContext
from .layer import ToolboxLayer
from .messaging import MessageHandler

from .definitions import (
    LayerDefinition,
    RegionDefinition,
    SettingDefinition,
)

from .status_codes import (
    TOOLBOX_QUEUE_STATUS_QUEUED,
    TOOLBOX_QUEUE_STATUS_PROCESSING,
    TOOLBOX_QUEUE_STATUS_COMPLETED,
    TOOLBOX_QUEUE_STATUS_FAILED,
)


class ToolboxBase:

    _SNAKE_CASE_RE = re.compile(r"^[a-z]+(_[a-z]+)*$")

    feature_service_name: str = ""
    feature_service_description: str = ""

    tools: list[Tool] = []
    output_layer_definitions: list[LayerDefinition] = []
    regions: list[RegionDefinition] = []

    tags: list[str] = []
    share_groups: list[str] = []

    settings: list[SettingDefinition] = []

    def __init__(
        self,
        arcgis_portal_url: str,
        arcgis_username: str,
        arcgis_password: str,
        datum_transformation_lookup_table_url: str,
        workspace_feature_layer_url: str,
        input_feature_layer_url: str,
        regions: list[RegionDefinition],
        global_settings: dict[str, str | bool | int] | None = None,
        use_datum_transformation_lookup_table: bool = True,
    ) -> None:

        if not arcgis_portal_url:
            raise ValueError("ARCIS_PORTAL_URL environment variable is required.")

        if not arcgis_username:
            raise ValueError("ARCIS_USERNAME environment variable is required.")

        if not arcgis_password:
            raise ValueError("ARCIS_PASSWORD environment variable is required.")

        if self.feature_service_name.strip() == "":
            raise ValueError("Toolbox must define a feature_service_name.")

        if "<region>" not in self.feature_service_name:
            raise ValueError("Toolbox feature_service_name must include '<region>' placeholder.")

        if self.feature_service_description.strip() == "":
            raise ValueError("Toolbox must define a feature_service_description.")

        if type(self) is ToolboxBase:
            raise TypeError("ToolboxBase is a base class; subclass it to define tools/layers.")

        if len(self.tools) < 1:
            raise ValueError("Toolbox must define at least one tool.")

        if len(self.output_layer_definitions) < 1:
            raise ValueError("Toolbox must define at least one output layer definition.")

        if not self._are_tool_codes_unique(self.tools):
            raise ValueError("Toolbox tool codes must be unique.")

        if not regions or len(regions) < 1:
            raise ValueError("Toolbox must define at least one region.")

        if use_datum_transformation_lookup_table and not datum_transformation_lookup_table_url:
            raise ValueError("Datum transformation lookup table URL is required when using datum transformation lookup.")

        self._gis = get_gis(
            arcgis_portal_url=arcgis_portal_url,
            arcgis_username=arcgis_username,
            arcgis_password=arcgis_password,
        )

        self._geodesy = Geodesy(
            gis=self._gis,
            datum_transformation_lookup_table_url=datum_transformation_lookup_table_url,
            use_datum_transformation_lookup_table=use_datum_transformation_lookup_table,
        )

        self._verify_settings(
            regions,
            global_settings,
            self.settings,
        )

        self.regions = regions
        self.global_settings = global_settings or {}

        self.input_feature_layer = InputFeatureLayer(
            gis=self._gis,
            geodesy=self._geodesy,
            feature_layer_url=input_feature_layer_url,
        )

        self.workspace = Workspace(
            gis=self._gis,
            geodesy=self._geodesy,
            feature_layer_url=workspace_feature_layer_url,
        )

        self._regional_toolboxes: dict[str, RegionalToolbox] = {}

        for region in self.regions:

            if not self._is_snake_case(region.name):
                raise ValueError(f"Region name must be snake_case: {region.name}")

            region_name = region.name.lower().strip()

            regional_feature_service_name = self.feature_service_name.replace("<region>", region_name)

            settings_for_region = self.global_settings.copy()
            settings_for_region.update(region.settings)

            self._regional_toolboxes[region_name] = RegionalToolbox(
                gis=self._gis,
                geodesy=self._geodesy,
                workspace=self.workspace,
                input_feature_layer=self.input_feature_layer,
                feature_service_name=regional_feature_service_name,
                feature_service_description=self.feature_service_description,
                epsg_code=region.epsg_code,
                settings=settings_for_region,
                tools=self.tools,
                output_layer_definitions=self.output_layer_definitions,
                tags=self.tags,
                share_groups=self.share_groups,
            )

    @staticmethod
    def _verify_settings(
        regions: list[RegionDefinition],
        global_settings: dict[str, str | bool | int] | None,
        required_settings: list[SettingDefinition],
    ) -> None:

        for region in regions:

            for setting in required_settings:

                if global_settings and setting.name in global_settings:
                    value = global_settings[setting.name]
                elif setting.name in region.settings:
                    value = region.settings[setting.name]
                else:
                    raise ValueError(
                        f"Required setting '{setting.name}' is missing from both global settings "
                        f"and region '{region.name}' settings."
                    )

                if setting.field_type == "string":
                    if not isinstance(value, str):
                        raise ValueError(f"Global setting '{setting.name}' must be a string.")
                elif setting.field_type == "integer":
                    if not isinstance(value, int):
                        raise ValueError(f"Global setting '{setting.name}' must be an integer.")
                elif setting.field_type == "boolean":
                    if not isinstance(value, bool):
                        raise ValueError(f"Global setting '{setting.name}' must be a boolean.")
                else:
                    raise ValueError(f"Unknown setting field type: {setting.field_type}")

    @staticmethod
    def _are_tool_codes_unique(tools: list[Tool]) -> bool:

        seen_codes = set()

        for tool in tools:
            code_lower = tool.code.lower().strip()
            if code_lower in seen_codes:
                return False
            seen_codes.add(code_lower)

        return True

    @classmethod
    def _is_snake_case(cls, value: str) -> bool:
        """
        Return True if `value` is valid snake_case or a single lowercase word.
        """
        return bool(cls._SNAKE_CASE_RE.fullmatch(value))

    def _get_regional_toolbox(self, region_name: str) -> "RegionalToolbox":
        region_key = region_name.lower().strip()
        toolbox = self._regional_toolboxes.get(region_key)
        if toolbox is None:
            raise ValueError(f"Region not found in toolbox: {region_name}")
        return toolbox

    def process_queue(self) -> None:
        logging.info("Starting queue processing for all regions...")
        for region_name, regional_toolbox in self._regional_toolboxes.items():
            logging.info(f"Processing queue for region: {region_name}")
            regional_toolbox.process_queue()
        logging.info("Queue processing for all regions complete.")

    def set_up(self) -> None:
        logging.info("Starting service setup for all regions...")
        for region_name, regional_toolbox in self._regional_toolboxes.items():
            logging.info(f"Setting up toolbox for region: {region_name}")
            regional_toolbox.set_up()
        logging.info("Service setup for all regions complete.")

    def add_queue_item(
        self,
        region_name: str,
        tool_code: str,
        development_area_id: str,
        parcel_ids: list[str] | None = None,
    ) -> None:

        self._get_regional_toolbox(region_name).add_queue_item(
            tool_code=tool_code,
            development_area_id=development_area_id,
            parcel_ids=parcel_ids,
        )


class RegionalToolbox:

    def __init__(
        self,
        gis: GIS,
        geodesy: Geodesy,
        workspace: Workspace,
        input_feature_layer: InputFeatureLayer,
        feature_service_name: str,
        feature_service_description: str,
        epsg_code: int,
        settings: dict[str, str | bool | int],
        output_layer_definitions: list[LayerDefinition],
        tools: list[Tool],
        tags: list[str],
        share_groups: list[str],
    ) -> None:

        self.gis = gis
        self.geodesy = geodesy
        self.workspace = workspace
        self.input_feature_layer = input_feature_layer

        self.feature_service_name = feature_service_name
        self.feature_service_description = feature_service_description
        self.epsg_code = epsg_code

        self.tags: list[str] = tags
        self.share_groups: list[str] = share_groups

        self.is_set_up = False

        self.tools: list[Tool] = tools

        self.manifest_table_name = "ToolboxManifest"
        self.queue_table_name = "ToolboxQueue"

        self.output_layer_definitions = output_layer_definitions
        self.settings = settings

        self.manifest_table: FeatureLayer | None = None
        self.queue_table: FeatureLayer | None = None

        self._output_layers: dict[str, ToolboxLayer] = {}

    def process_queue(self, max_items: int | None = None) -> None:

        if not self.is_set_up:
            raise RuntimeError("Service must be set up before processing the queue.")

        if self.queue_table is None:
            raise RuntimeError("Queue table is not initialized.")

        logging.info(f"Processing {self.feature_service_name} Toolbox queue...")

        # query for pending items in the queue table
        query_result = self.queue_table.query(
            where=f"status_code={TOOLBOX_QUEUE_STATUS_QUEUED}",
        )

        if not query_result or not query_result.features:
            logging.info("No pending queue items found.")
            return

        features = query_result.features

        if max_items is not None:
            logging.info(f"Processing up to {max_items} queue items.")
            features = features[:max_items]

        logging.info(f"Found {len(features)} pending queue items to process.")

        for row in features:

            object_id = row.attributes.get("objectid")

            if object_id is None:
                logging.error("Queue item missing object ID. Skipping.")
                self._fail(row)
                continue

            logging.info(f"Processing queue item with object_id {object_id}")

            tool_code = row.attributes.get("tool_code")

            logging.info(f"Tool code: {tool_code}")
            tool = self._get_tool_by_code(tool_code)

            if tool is None:
                logging.error(f"Queue Item {object_id}: Tool not found for code: {tool_code}. Skipping.")
                self._fail(row)
                continue

            logging.info("Preparing inputs...")
            (
                inputs_valid,
                validation_message,
                workspace_id,
                input_feature_ids,
            ) = self._prepare_inputs(
                tool,
                row,
            )

            logging.info(f"Input preparation complete: workspace_id={workspace_id}, input_feature_ids={input_feature_ids}")

            if not inputs_valid or workspace_id is None:
                logging.error(f"Queue Item {object_id}: Invalid inputs for queue item: {validation_message}. Skipping.")
                self._fail(row)
                continue

            logging.info("Updating queue item status to PROCESSING.")
            row.attributes["status_code"] = TOOLBOX_QUEUE_STATUS_PROCESSING
            self.queue_table.edit_features(updates=[row])
            logging.info("Queue item status updated to PROCESSING.")

            message_handler = MessageHandler(
                queue_table=self.queue_table,
                queue_row=row,
                workspace_id=workspace_id,
            )

            logging.info("Retrieving development area...")
            workspace_feature = self.workspace.get_workspace_feature(
                workspace_id=workspace_id,
                required_epsg=self.epsg_code,
            )

            logging.info("Development area retrieval complete.")

            if workspace_feature is None:
                logging.error(f"Failed to retrieve workspace feature for ID {workspace_id}.")
                self._fail(row)
                continue

            if tool.feature_input_type in ("Multi", "Single"):
                input_features = self.input_feature_layer.get_features(
                    workspace_id=workspace_id,
                    global_ids=input_feature_ids,
                    required_epsg=self.epsg_code,
                )

                if input_features is None:
                    logging.error(f"Failed to retrieve input features for workspace {workspace_id}.")
                    self._fail(row)
                    continue

                if len(input_features) < 1:
                    logging.warning(
                        f"No input features found for workspace {workspace_id} for input type {tool.feature_input_type}."
                    )
                    self._fail(row)
                    continue

            elif tool.feature_input_type == "None":
                input_features = None
            else:
                logging.error(f"Unknown tool feature input type: {tool.feature_input_type}.")
                self._fail(row)
                continue

            try:
                success = tool(
                    ToolContext(
                        gis=self.gis,
                        workspace_id=workspace_id,
                        epsg=self.epsg_code,
                        workspace_feature=workspace_feature,
                        input_features=input_features,
                        output_layers=self._output_layers,
                        settings=self.settings,
                        message_handler=message_handler,
                    )
                )
            except Exception as e:
                logging.error(f"Queue Item {object_id}: Exception during tool execution for tool code: {tool_code}: {e}")
                self._fail(row)
                continue

            if not success:
                logging.error(f"Queue Item {object_id}: Tool execution failed for tool code: {tool_code}.")
                self._fail(row)
                continue

            row.attributes["status_code"] = TOOLBOX_QUEUE_STATUS_COMPLETED
            self.queue_table.edit_features(updates=[row])

            logging.info(f"Queue Item {object_id}: Tool execution completed successfully for tool code: {tool_code}.")

    def set_up(self):

        logging.info(f"Setting up Toolbox service: {self.feature_service_name}")

        feature_service = self._find_feature_service_item_by_title(
            self.feature_service_name,
        )

        if feature_service is None:
            logging.info("Feature service not found; creating.")
            feature_service = self._create_feature_service_item()

            shared_ok = self._share_feature_service(feature_service)

            if not shared_ok:
                logging.warning("Feature service sharing may have failed.")
        else:
            logging.info(f"Feature service found: {feature_service.id} and {feature_service.title} and {feature_service.url}")

            logging.info("Updating service metadata.")
            self._update_feature_service_metadata(feature_service)

        flc = FeatureLayerCollection.fromitem(feature_service)

        logging.info(f"Feature service is set up with URL: {flc.url}")

        self.manifest_table = self._get_table_by_name(flc, self.manifest_table_name)

        if self.manifest_table is None:
            self.manifest_table = self._add_manifest_table(flc)

        self.queue_table = self._get_table_by_name(flc, self.queue_table_name)

        if self.queue_table is None:
            self.queue_table = self._add_queue_table(flc)

        logging.info("Adding output layers to feature service.")

        for output_layer_definition in self.output_layer_definitions:

            feature_layer = self._get_layer_by_name(
                flc,
                output_layer_definition.name,
            )

            if feature_layer is None:
                logging.info(f"Adding output layer: {output_layer_definition.name}")
                feature_layer = self._add_output_layer(
                    flc=flc,
                    output_layer_definition=output_layer_definition,
                )
            else:
                logging.info(f"{output_layer_definition.name} layer already exists; skipping addition.")

            self._output_layers[output_layer_definition.name] = ToolboxLayer(
                geodesy=self.geodesy,
                feature_layer=feature_layer,
            )

        # ensure all output layers have valid EPSG codes matching the region EPSG code
        for layer in self._output_layers.values():

            if not layer.epsg_valid or layer.epsg is None:
                raise RuntimeError("Output layer does not have a valid EPSG code.")

            if layer.epsg != self.epsg_code:
                raise RuntimeError(
                    f"Output layer EPSG code {layer.epsg} does not match expected region EPSG code {self.epsg_code}."
                )

        self._add_tools()

        self.is_set_up = True

    def add_queue_item(self, tool_code: str, development_area_id: str, parcel_ids: list[str] | None = None) -> None:

        logging.info(f"Adding queue item: tool_code={tool_code}, development_area_id={development_area_id}")

        if not self.is_set_up:
            raise RuntimeError("Service must be set up before adding queue items.")

        if self.queue_table is None:
            raise RuntimeError("Queue table is not initialized.")

        new_feature = {
            "attributes": {
                "tool_code": tool_code,
                "development_area_id": development_area_id,
                "input_feature_ids": self._feature_guids_to_json(parcel_ids),
                "status_code": TOOLBOX_QUEUE_STATUS_QUEUED,
            }
        }

        add_result = self.queue_table.edit_features(adds=[new_feature])

        if not check_feature_add_success(add_result):
            raise RuntimeError(f"Failed to add queue item for tool code: {tool_code}")

    def _prepare_inputs(self, tool: Tool, queue_row: Feature) -> tuple[
        bool,
        str,
        str | None,
        list[str] | None,
    ]:

        workspace_id = self._get_feature_str_attribute(
            queue_row,
            "workspace_id",
        )

        if workspace_id is None:
            return False, "Workspace ID is required.", None, None

        input_feature_ids = self._feature_guids_from_json(
            self._get_feature_str_attribute(
                queue_row,
                "input_feature_ids",
            ),
        )

        feature_input_valid, feature_input_message = self._feature_input_valid(
            tool.feature_input_type,
            input_feature_ids,
        )

        if not feature_input_valid:
            return False, feature_input_message, None, None

        return True, "", workspace_id, input_feature_ids

    def _feature_input_valid(self, feature_input_type: str, input_feature_ids: list[str] | None) -> tuple[bool, str]:

        if feature_input_type == "MultiFeature":
            if input_feature_ids is not None and len(input_feature_ids) >= 1:
                return True, ""
            else:
                return False, "At least one input feature ID is required for multi-feature tools."
        elif feature_input_type == "SingleFeature":
            if input_feature_ids is not None and len(input_feature_ids) == 1:
                return True, ""
            else:
                return False, "Exactly one input feature ID is required for single-feature tools."
        elif feature_input_type == "None":
            return True, ""
        else:
            return False, f"Unknown tool input type: {feature_input_type}"

    def _feature_guids_to_json(self, guid_list: list[str] | None) -> str | None:
        if guid_list is None:
            return None
        return json.dumps(guid_list)

    def _feature_guids_from_json(self, guid_json: str | None) -> list[str] | None:
        if guid_json is None:
            return None

        data = json.loads(guid_json)
        if not isinstance(data, list):
            raise ValueError("Invalid input feature IDs JSON list format.")
        return data

    def _fail(self, row) -> None:

        if self.queue_table is None:
            raise RuntimeError("Queue table is not initialized.")

        row.attributes["status_code"] = TOOLBOX_QUEUE_STATUS_FAILED
        self.queue_table.edit_features(updates=[row])

    def _get_tool_by_code(self, code: str) -> Tool | None:

        if self.tools is None:
            return None

        for tool in self.tools:
            if tool.code == code:
                return tool

        return None

    def _add_tools(self) -> None:

        if self.manifest_table is None:
            raise RuntimeError("Manifest table is required to add tools.")

        # add any missing tools to the manifest table

        existing_tools = set()

        query_result = self.manifest_table.query(where="1=1", out_fields=["tool_name"])

        if query_result:
            for row in query_result.features:
                tool_name = row.attributes.get("tool_name")
                if tool_name:
                    existing_tools.add(tool_name.lower().strip())

        for tool in self.tools:
            if tool.name.lower().strip() in existing_tools:
                logging.info(f"Tool already exists in manifest: {tool.name}")
                continue

            new_feature = {
                "attributes": {
                    "tool_code": tool.code,
                    "tool_name": tool.name,
                    "feature_input_type": tool.feature_input_type,
                }
            }

            add_result = self.manifest_table.edit_features(adds=[new_feature])

            if not check_feature_add_success(add_result):
                raise RuntimeError(f"Failed to add tool to manifest: {tool.name}")

            logging.info(f"Added tool to manifest: {tool.name}")

    def _add_output_layer(
        self,
        flc: FeatureLayerCollection,
        output_layer_definition: LayerDefinition,
    ) -> FeatureLayer:

        layer_def = {
            "layers": [
                output_layer_definition.to_dict(
                    id=self._next_layer_id(flc),
                )
            ]
        }

        res = flc.manager.add_to_definition(layer_def)

        if not check_schema_change_success(res):
            raise RuntimeError(f"Failed adding layout layer definition: {res}")

        output_layer = self._get_layer_by_name(
            flc=flc,
            layer_name=output_layer_definition.name,
        )

        if output_layer is None:
            raise RuntimeError("Failed to create layout layer.")

        return output_layer

    def _get_feature_str_attribute(self, feature: Feature, attr_name: str) -> str | None:

        attributes = feature.attributes

        if not attributes:
            return None

        value = attributes.get(attr_name)

        if value is None:
            return None
        elif isinstance(value, str):
            return value
        else:
            raise ValueError(f"Feature attribute '{attr_name}' is not a string.")

    def _add_queue_table(self, flc: FeatureLayerCollection) -> None:

        table_def = {
            "tables": [
                {
                    "id": self._next_layer_id(flc),
                    "name": self.queue_table_name,
                    "description": "ToobBox Queue Table",
                    "type": "Table",
                    "fields": [
                        {
                            "name": "objectid",
                            "type": "esriFieldTypeOID",
                            "alias": "objectid",
                            "nullable": False,
                        },
                        {
                            "name": "tool_code",
                            "type": "esriFieldTypeString",
                            "alias": "tool_code",
                            "nullable": False,
                        },
                        {
                            "name": "workspace_id",
                            "type": "esriFieldTypeGUID",
                            "alias": "workspace_id",
                            "nullable": False,
                        },
                        {
                            "name": "input_feature_ids",
                            "type": "esriFieldTypeString",
                            "alias": "input_feature_ids",
                            "length": 2048,
                            "nullable": True,
                        },
                        {
                            "name": "status_code",
                            "type": "esriFieldTypeInteger",
                            "alias": "status_code",
                            "nullable": False,
                        },
                        {
                            "name": "message",
                            "type": "esriFieldTypeString",
                            "alias": "message",
                            "nullable": True,
                            "length": 2048,
                        },
                    ],
                    "objectIdField": "objectid",
                }
            ]
        }

        res = flc.manager.add_to_definition(table_def)

        if not check_schema_change_success(res):
            raise RuntimeError(f"Failed adding queue table definition: {res}")

        queue_table = self._get_table_by_name(flc, self.queue_table_name)

        if queue_table is None:
            raise RuntimeError("Failed to create queue table.")

        return queue_table

    def _get_layer_by_name(self, flc: FeatureLayerCollection, layer_name: str):
        for lyr in flc.layers or []:
            # properties can be dict-like or object-like
            prop_name = getattr(lyr.properties, "name", None)
            if prop_name is None and isinstance(lyr.properties, dict):
                prop_name = lyr.properties.get("name")
            if prop_name == layer_name:
                return lyr
        return None

    def _get_table_by_name(self, flc: FeatureLayerCollection, layer_name: str):
        for lyr in flc.tables or []:
            # properties can be dict-like or object-like
            prop_name = getattr(lyr.properties, "name", None)
            if prop_name is None and isinstance(lyr.properties, dict):
                prop_name = lyr.properties.get("name")
            if prop_name == layer_name:
                return lyr
        return None

    @staticmethod
    def _next_layer_id(flc: FeatureLayerCollection) -> int:
        ids: list[int] = []
        for lyr in (flc.layers or []) + (flc.tables or []):
            try:
                ids.append(int(getattr(lyr.properties, "id")))
            except Exception:
                try:
                    if isinstance(lyr.properties, dict) and "id" in lyr.properties:
                        ids.append(int(lyr.properties["id"]))
                except Exception:
                    pass
        return (max(ids) + 1) if ids else 0

    def _add_manifest_table(self, flc: FeatureLayerCollection) -> None:
        table_def = {
            "tables": [
                {
                    "id": self._next_layer_id(flc),
                    "name": self.manifest_table_name,
                    "description": "ToobBox Manifest Table",
                    "type": "Table",
                    "fields": [
                        {
                            "name": "objectid",
                            "type": "esriFieldTypeOID",
                            "alias": "objectid",
                        },
                        {
                            "name": "tool_code",
                            "type": "esriFieldTypeString",
                            "alias": "tool_code",
                            "length": 64,
                        },
                        {
                            "name": "tool_name",
                            "type": "esriFieldTypeString",
                            "alias": "tool_name",
                            "length": 64,
                        },
                        {
                            "name": "parcel_input_type",
                            "type": "esriFieldTypeString",
                            "alias": "parcel_input_type",
                            "length": 64,
                        },
                    ],
                    "objectIdField": "objectid",
                }
            ]
        }

        res = flc.manager.add_to_definition(table_def)

        if not check_schema_change_success(res):
            raise RuntimeError(f"Failed adding manifest table definition: {res}")

        manifest_table = self._get_table_by_name(flc, self.manifest_table_name)

        if manifest_table is None:
            raise RuntimeError("Failed to create manifest table.")

        return manifest_table

    def _share_feature_service(self, item) -> bool:
        if not self.share_groups:
            return True

        group_ids: list[str] = []
        for gname in self.share_groups:
            matches = self.gis.groups.search(query=gname)
            if not matches:
                raise ValueError(f"No group found for: {gname}")
            if len(matches) > 1:
                exact = [g for g in matches if g.title == gname]
                group = exact[0] if exact else matches[0]
            else:
                group = matches[0]
            group_ids.append(group.id)

        res = item.share(groups=group_ids)
        return bool(res)

    def _find_feature_service_item_by_title(self, title: str):
        results = self.gis.content.search(query=f'title:"{title}"', item_type="Feature Layer")

        for r in results or []:
            is_match = r.title.lower().strip() == title.lower().strip()
            logging.info(f"Checking for feature service match: {r.title} == {title} -> {is_match}. {r.url}")
            if is_match:
                return r

        return None

    def _create_feature_service_item(self):
        create_params = {
            "name": self.feature_service_name,
            "serviceDescription": self.feature_service_description,
            "hasStaticData": False,
            "maxRecordCount": 2000,
            "supportedQueryFormats": "JSON",
            "capabilities": "Query,Create,Update,Delete,Editing",
            "description": self.feature_service_description,
            "spatialReference": {"wkid": self.epsg_code},
            "allowGeometryUpdates": True,
            "units": "esriDecimalDegrees",
            "tags": ",".join(self.tags),
        }

        item = self.gis.content.create_service(
            name=self.feature_service_name,
            create_params=create_params,
            service_type="featureService",
            folder="",
        )

        flc = FeatureLayerCollection.fromitem(item)

        flc.manager.update_definition(
            {
                "editorTrackingInfo": {
                    "enableEditorTracking": True,
                    "enableOwnershipAccessControl": False,
                    "allowOthersToUpdate": True,
                    "allowOthersToDelete": True,
                }
            }
        )

        return item

    def _update_feature_service_metadata(self, item) -> None:
        item.update(
            item_properties={
                "description": self.feature_service_description,
                "tags": ",".join(self.tags),
            }
        )
