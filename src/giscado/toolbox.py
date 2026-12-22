from datetime import datetime, timedelta
import logging
import json
import re

from giscado.input import InputLayer

from .gis import (
    ToolboxGIS,
    ToolboxLayer,
    ToolboxRow,
    ToolboxTable,
    ToolboxFeatureService,
)

from .tool import Tool, ToolContext
from .messaging import MessageHandler

from .definitions import (
    InputLayerDefinition,
    OutputLayerDefinition,
    SettingDefinition,
    SettingValueType,
)

from .output import OutputLayer

from .upgrade import (
    SCHEMA_ACTION_KINDS,
    ExpectedSchemaItem,
    UpgradeAction,
    UpgradeReport,
    plan_manifest,
    plan_metadata,
    plan_schema,
)

from .status_codes import (
    TOOLBOX_QUEUE_STATUS_QUEUED,
    TOOLBOX_QUEUE_STATUS_PROCESSING,
    TOOLBOX_QUEUE_STATUS_COMPLETED,
    TOOLBOX_QUEUE_STATUS_FAILED,
    TOOLBOX_QUEUE_STATUS_PURGED,
)

# ~780 braced GUIDs as a JSON list (about 42 characters per feature).
QUEUE_INPUT_FEATURE_IDS_LENGTH = 32768

_GUID_HEX = r"[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}"
_GUID_RE = re.compile(rf"^(\{{{_GUID_HEX}\}}|{_GUID_HEX})$")


def is_guid(value: object) -> bool:
    """True if value is a GUID string, with or without surrounding braces."""
    return isinstance(value, str) and bool(_GUID_RE.fullmatch(value))


def queue_table_definition(name: str) -> dict:
    return {
        "name": name,
        "description": "ToolBox Queue Table",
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
                "length": QUEUE_INPUT_FEATURE_IDS_LENGTH,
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


def manifest_table_definition(name: str) -> dict:
    return {
        "name": name,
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
                "nullable": False,
            },
            {
                "name": "tool_name",
                "type": "esriFieldTypeString",
                "alias": "tool_name",
                "length": 64,
                "nullable": False,
            },
            {
                "name": "feature_input_type",
                "type": "esriFieldTypeString",
                "alias": "feature_input_type",
                "length": 32,
                "nullable": False,
            },
            {
                "name": "input_layer_url",
                "type": "esriFieldTypeString",
                "alias": "input_layer_url",
                "length": 2048,
                "nullable": True,
            },
            {
                "name": "input_layer_globalid_field_name",
                "type": "esriFieldTypeString",
                "alias": "input_layer_globalid_field_name",
                "length": 255,
                "nullable": True,
            },
        ],
        "objectIdField": "objectid",
    }


def manifest_row_for_tool(tool: Tool, input_layer_urls: dict[str, str]) -> dict:
    """The manifest row set_up() and upgrade() write for a tool."""

    if tool.feature_input_type not in ("multi", "single", "none"):
        raise ValueError(f"Tool '{tool.name}' has invalid feature_input_type: {tool.feature_input_type}")

    if tool.feature_input_type in ("multi", "single"):
        if tool.input_layer_key is None:
            raise ValueError(
                f"Tool '{tool.name}' with feature_input_type '{tool.feature_input_type}' "
                f"must have an input_layer_key defined."
            )

        if tool.input_layer_key not in input_layer_urls:
            raise ValueError(
                f"Tool '{tool.name}' with feature_input_type '{tool.feature_input_type}' "
                f"has an invalid input_layer_key: {tool.input_layer_key}"
            )

        input_layer_url = input_layer_urls[tool.input_layer_key]

        if not tool.input_layer_globalid_field_name:
            raise ValueError(
                f"Tool '{tool.name}' with feature_input_type '{tool.feature_input_type}' "
                f"must have an input_layer_globalid_field_name defined."
            )

        if not ToolboxGIS.verify_attribute_name(tool.input_layer_globalid_field_name):
            raise ValueError(
                f"Tool '{tool.name}' has an invalid input_layer_globalid_field_name: "
                f"{tool.input_layer_globalid_field_name}"
            )

        input_layer_globalid_field_name = tool.input_layer_globalid_field_name

    else:

        input_layer_url = None
        input_layer_globalid_field_name = None

    return {
        "tool_code": tool.code,
        "tool_name": tool.name,
        "feature_input_type": tool.feature_input_type,
        "input_layer_url": input_layer_url,
        "input_layer_globalid_field_name": input_layer_globalid_field_name,
    }


class ToolboxBase:

    _SNAKE_CASE_RE = re.compile(r"^[a-z]+(_[a-z]+)*$")

    workspace_globalid_field_name: str = "globalid"

    manifest_table_name = "ToolboxManifest"
    queue_table_name = "ToolboxQueue"

    feature_service_description: str = ""

    tools: list[Tool] = []

    input_layers: list[InputLayerDefinition] = []
    output_layers: list[OutputLayerDefinition] = []

    tags: list[str] = []
    share_groups: list[str] = []

    settings: list[SettingDefinition] = []

    def __init__(
        self,
        arcgis_portal_url: str,
        arcgis_username: str,
        arcgis_password: str,
        workspace_layer_url: str,
        feature_service_name: str,
        epsg_code: int,
        input_layer_urls: dict[str, str] = {},
        setting_values: dict[str, SettingValueType] | None = None,
        use_datum_transformation_lookup_table: bool = False,
        datum_transformation_lookup_table_url: str | None = None,
        crs_table_url: str | None = None,
        tags: list[str] = [],
        share_groups: list[str] = [],
    ) -> None:

        if not arcgis_portal_url:
            raise ValueError("arcgis_portal_url is required.")

        if not arcgis_username:
            raise ValueError("arcgis_username is required.")

        if not arcgis_password:
            raise ValueError("arcgis_password is required.")

        if feature_service_name is None or feature_service_name.strip() == "":
            raise ValueError("feature_service_name is required.")

        if self.feature_service_description.strip() == "":
            raise ValueError("Toolbox must define a feature_service_description.")

        if self.manifest_table_name is None or self.manifest_table_name.strip() == "":
            raise ValueError("Toolbox must define a manifest_table_name.")

        if self.queue_table_name is None or self.queue_table_name.strip() == "":
            raise ValueError("Toolbox must define a queue_table_name.")

        if type(self) is ToolboxBase:
            raise TypeError("ToolboxBase is a base class; subclass it to define tools/layers.")

        if len(self.tools) < 1:
            raise ValueError("Toolbox must define at least one tool.")

        if len(self.output_layers) < 1:
            raise ValueError("Toolbox must define at least one output layer definition.")

        if not self._are_tool_codes_unique(self.tools):
            raise ValueError("Toolbox tool codes must be unique.")

        if use_datum_transformation_lookup_table and not datum_transformation_lookup_table_url:
            raise ValueError("Datum transformation lookup table URL is required when using datum transformation lookup.")

        if use_datum_transformation_lookup_table and not crs_table_url:
            raise ValueError("CRS table URL is required when using datum transformation lookup.")

        if self.workspace_globalid_field_name is None or self.workspace_globalid_field_name.strip() == "":
            raise ValueError("Toolbox must define a workspace_globalid_field_name.")

        if not ToolboxGIS.verify_attribute_name(self.workspace_globalid_field_name):
            raise ValueError(
                f"Toolbox workspace_globalid_field_name '{self.workspace_globalid_field_name}' is not a valid attribute name."
            )

        if "objectid" in self.workspace_globalid_field_name.lower():
            raise ValueError(
                "Toolbox workspace_globalid_field_name cannot contain 'objectid' as it is reserved for OID fields."
            )

        self.setting_values = setting_values or {}

        self._verify_settings(
            setting_values=self.setting_values,
            required_settings=self.settings,
        )

        self._verify_input_layers(
            input_layers=self.input_layers,
            output_layers=self.output_layers,
            input_layer_urls=input_layer_urls,
        )

        # Checked before connecting, so set_up() and upgrade() cannot write
        # part of the schema and then fail on a misconfigured tool.
        self._verify_tools(
            tools=self.tools,
            input_layers=self.input_layers,
            input_layer_urls=input_layer_urls,
        )

        self._gis = ToolboxGIS(
            arcgis_portal_url=arcgis_portal_url,
            arcgis_username=arcgis_username,
            arcgis_password=arcgis_password,
            datum_transformation_lookup_table_url=datum_transformation_lookup_table_url,
            crs_table_url=crs_table_url,
            use_datum_transformation_lookup_table=use_datum_transformation_lookup_table,
        )

        self.feature_service_name = feature_service_name
        self.epsg_code = epsg_code
        self.workspace_layer_url = workspace_layer_url
        self.input_layer_urls = input_layer_urls

        self.tags: list[str] = tags
        self.share_groups: list[str] = share_groups

        self._set_up_state = _ToolBoxSetup(
            toolbox=self,
            gis=self._gis,
            input_layer_urls=self.input_layer_urls,
        ).get()

    @property
    def is_set_up(self) -> bool:
        return self._set_up_state is not None

    @staticmethod
    def _verify_settings(
        setting_values: dict[str, SettingValueType],
        required_settings: list[SettingDefinition],
    ) -> None:

        for required_setting in required_settings:

            if required_setting.name in setting_values:
                value = setting_values[required_setting.name]
            else:
                raise ValueError(
                    f"Required setting '{required_setting.name}' is missing from settings. Defined settings are {list(setting_values.keys())}."
                )

            if not required_setting.verify_value(value):
                raise ValueError(f"Setting '{required_setting.name}' has an invalid value: {value}")

    @staticmethod
    def _verify_input_layers(
        input_layers: list[InputLayerDefinition],
        output_layers: list[OutputLayerDefinition],
        input_layer_urls: dict[str, str],
    ) -> None:

        keys = [layer_def.key for layer_def in input_layers]

        if len(keys) != len(set(keys)):
            raise ValueError("Input layer keys must be unique.")

        output_layer_names = {layer_def.name for layer_def in output_layers}

        for layer_def in input_layers:

            if not layer_def.hosted:
                continue

            if layer_def.key in input_layer_urls:
                raise ValueError(
                    f"Input layer '{layer_def.key}' is hosted by the toolbox; do not supply a URL for it in input_layer_urls."
                )

            if layer_def.key in output_layer_names:
                raise ValueError(f"Hosted input layer '{layer_def.key}' has the same name as an output layer.")

    @staticmethod
    def _verify_tools(
        tools: list[Tool],
        input_layers: list[InputLayerDefinition],
        input_layer_urls: dict[str, str],
    ) -> None:
        """
        Every single/multi tool must read from a declared input layer, and an
        external input layer must have a URL. Hosted layers get theirs from
        set_up() or upgrade().
        """

        layers_by_key = {layer_def.key: layer_def for layer_def in input_layers}

        for tool in tools:

            if tool.feature_input_type not in ("multi", "single"):
                continue

            layer_def = layers_by_key.get(tool.input_layer_key or "")

            if layer_def is None:
                raise ValueError(
                    f"Tool '{tool.name}' has input_layer_key '{tool.input_layer_key}', which is not one of the "
                    f"toolbox's input layers: {sorted(layers_by_key)}."
                )

            if not layer_def.hosted and tool.input_layer_key not in input_layer_urls:
                raise ValueError(
                    f"Tool '{tool.name}' reads from input layer '{tool.input_layer_key}', "
                    "but no URL was supplied for it in input_layer_urls."
                )

            if not ToolboxGIS.verify_attribute_name(tool.input_layer_globalid_field_name):
                raise ValueError(
                    f"Tool '{tool.name}' has an invalid input_layer_globalid_field_name: "
                    f"{tool.input_layer_globalid_field_name}"
                )

    @property
    def _all_input_layer_urls(self) -> dict[str, str]:
        """External input layer URLs merged with the URLs of hosted input layers."""

        hosted_urls = self._set_up_state.hosted_input_layer_urls if self._set_up_state else {}
        return {**self.input_layer_urls, **hosted_urls}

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

    def set_up(self) -> None:

        if self.is_set_up:
            logging.info("Toolbox is already set up. To apply definition changes to it, use upgrade().")
            return

        self._set_up_state = _ToolBoxSetup(
            toolbox=self,
            gis=self._gis,
            input_layer_urls=self.input_layer_urls,
        ).set_up()

        if not self._set_up_state:
            raise RuntimeError("Toolbox setup failed. Check logs for details.")

    def upgrade(self, dry_run: bool = True) -> UpgradeReport:
        """
        Bring an existing toolbox Feature Service up to date with this
        toolbox's definition, using only non-destructive changes:

        - add missing tables and layers (queue, manifest, output, hosted input)
        - add missing fields (required fields are added as nullable)
        - add missing tools to the manifest and update changed manifest rows
        - update the service description and tags

        Anything else (type or geometry changes, fields shorter than defined,
        fields or tools no longer defined, ...) is listed in the report's notes
        and left alone. Fields are never lengthened: ArcGIS Enterprise 11.5
        reports success for length changes but does not make them. With
        dry_run=True (the default) nothing is changed.
        """

        # Fail before any change is written, not part-way through.
        self._verify_tools(
            tools=self.tools,
            input_layers=self.input_layers,
            input_layer_urls=self.input_layer_urls,
        )

        feature_service = self._gis.find_feature_service(self.feature_service_name)

        if feature_service is None:
            raise RuntimeError(
                f"Feature service '{self.feature_service_name}' not found; run set_up() to create it."
            )

        report = UpgradeReport(dry_run=dry_run)

        schema_actions, schema_notes = plan_schema(
            self._expected_schema(),
            feature_service.get_schema(),
        )
        report.notes.extend(schema_notes)

        if dry_run:

            report.actions.extend(schema_actions)
            report.actions.extend(self._plan_manifest_and_metadata(feature_service, report.notes))

            logging.info(f"Upgrade dry run for {self.feature_service_name}:\n{report.summary()}")
            return report

        for action in schema_actions:
            self._apply_upgrade_action(feature_service, None, action)
            report.actions.append(action)

        # Manifest rows need the URLs of any layers just added, so plan them now.
        manifest_table = feature_service.get_table_by_name(self.manifest_table_name)

        for action in self._plan_manifest_and_metadata(feature_service, report.notes):
            self._apply_upgrade_action(feature_service, manifest_table, action)
            report.actions.append(action)

        # Re-read the schema to confirm the changes took effect.
        report.remaining, _ = plan_schema(self._expected_schema(), feature_service.get_schema())

        self._set_up_state = _ToolBoxSetup(
            toolbox=self,
            gis=self._gis,
            input_layer_urls=self.input_layer_urls,
        ).get()

        log = logging.info if report.succeeded else logging.error
        log(f"Upgrade of {self.feature_service_name}:\n{report.summary()}")

        return report

    def _expected_schema(self) -> list[ExpectedSchemaItem]:

        expected = [
            ExpectedSchemaItem("table", manifest_table_definition(self.manifest_table_name)),
            ExpectedSchemaItem("table", queue_table_definition(self.queue_table_name)),
        ]
        expected += [ExpectedSchemaItem("layer", layer_def.to_dict()) for layer_def in self.output_layers]
        expected += [
            ExpectedSchemaItem("layer", layer_def.to_dict()) for layer_def in self.input_layers if layer_def.hosted
        ]

        return expected

    def _plan_manifest_and_metadata(
        self,
        feature_service: ToolboxFeatureService,
        notes: list[str],
    ) -> list[UpgradeAction]:

        actions: list[UpgradeAction] = []

        hosted_urls: dict[str, str] = {}
        for layer_def in self.input_layers:
            if not layer_def.hosted:
                continue
            layer = feature_service.get_layer_by_name(layer_def.key)
            # A layer only planned (dry run) has no URL yet.
            hosted_urls[layer_def.key] = layer.url if layer is not None else f"<new hosted layer: {layer_def.key}>"

        input_layer_urls = {**self.input_layer_urls, **hosted_urls}
        desired_rows = [manifest_row_for_tool(tool, input_layer_urls) for tool in self.tools]

        manifest_table = feature_service.get_table_by_name(self.manifest_table_name)
        existing_rows = []
        if manifest_table is not None:
            existing_rows = [row.to_dict() for row in (manifest_table.query(where="1=1") or [])]

        manifest_actions, manifest_notes = plan_manifest(desired_rows, existing_rows)
        actions.extend(manifest_actions)
        notes.extend(manifest_notes)

        metadata_action = plan_metadata(
            expected_description=self.feature_service_description,
            expected_tags=self.tags,
            current_description=feature_service.description,
            current_tags=feature_service.tags,
        )
        if metadata_action is not None:
            actions.append(metadata_action)

        return actions

    @staticmethod
    def _apply_upgrade_action(
        feature_service: ToolboxFeatureService,
        manifest_table: ToolboxTable | None,
        action: UpgradeAction,
    ) -> None:

        payload = action.payload

        try:
            if action.kind == "add_table":
                action.applied = feature_service.add_table(payload["definition"]) is not None

            elif action.kind == "add_layer":
                action.applied = feature_service.add_layer(payload["definition"]) is not None

            elif action.kind == "add_field":
                action.applied = feature_service.add_fields(payload["layer_id"], [payload["field"]])

            elif action.kind in ("add_tool", "update_tool"):
                if manifest_table is None:
                    action.error = "manifest table not found"
                    return
                if action.kind == "add_tool":
                    action.applied = manifest_table.add_row(**payload["row"])
                else:
                    row = ToolboxRow({**payload["current"], **payload["changes"]})
                    action.applied = manifest_table.update_row(row)

            elif action.kind == "update_metadata":
                feature_service.update_metadata(
                    description=payload.get("description"),
                    tags=payload.get("tags"),
                )
                action.applied = True

            else:
                action.error = f"unknown action kind: {action.kind}"
                return

        except Exception as e:
            action.applied = False
            action.error = str(e)
            return

        if action.applied and action.kind == "add_field":
            # Some portals report success for field changes they do not make
            # (ArcGIS Enterprise 11.5 does for length changes), so check.
            action.applied = ToolboxBase._field_change_took_effect(feature_service, action)
            if not action.applied:
                action.error = "the portal reported success but the change did not take effect; make it manually"

        if not action.applied and action.error is None:
            action.error = "ArcGIS rejected the change" if action.kind in SCHEMA_ACTION_KINDS else "update failed"

    @staticmethod
    def _field_change_took_effect(feature_service: ToolboxFeatureService, action: UpgradeAction) -> bool:

        wanted = action.payload["field"]

        try:
            fields = feature_service.get_layer_fields(action.payload["layer_id"])
        except Exception as e:
            logging.warning(f"Could not re-read fields to confirm '{action.description}': {e}")
            return False

        current = next((f for f in fields if str(f.get("name", "")).lower() == wanted["name"].lower()), None)

        return current is not None

    def purge_queue(self, queued_before: datetime | None = None) -> None:

        if self._set_up_state is None:
            raise RuntimeError("Service must be set up before purging the queue.")

        if queued_before is None:
            queued_before = datetime.now() - timedelta(hours=24)

        queue_table = self._gis.get_table(
            self._set_up_state.queue_table_url,
            read_only=False,
        )

        if queue_table is None:
            raise RuntimeError("Queue table is not initialized.")

        query_date = queued_before.strftime("%Y-%m-%d %H:%M:%S")

        rows = queue_table.query(
            where=f"status_code={TOOLBOX_QUEUE_STATUS_PROCESSING} AND created_date < TIMESTAMP '{query_date}'",
        )

        if not rows:
            logging.info("No queue items found for workspace; nothing to purge.")
            return

        for row in rows:

            status = row["status_code"]

            if status == TOOLBOX_QUEUE_STATUS_PROCESSING:

                date_queued = row["created_date"]
                object_id = row["objectid"]

                logging.info(f"Cancelling queue item with object_id: {object_id} that has been processing since {date_queued}")

                row["status_code"] = TOOLBOX_QUEUE_STATUS_PURGED
                success = queue_table.update_row(row)

                if success:
                    logging.info(f"Deleted queue item with object_id: {object_id}")
                else:
                    logging.error(f"Failed to delete queue item with object_id: {object_id}")

    def process_queue(self, max_items: int | None = None) -> None:

        if self._set_up_state is None:
            raise RuntimeError("Service must be set up before processing the queue.")

        logging.info("Starting queue processing...")

        logging.info("Retrieving queue table...")
        queue_table = self._gis.get_table(
            self._set_up_state.queue_table_url,
            read_only=False,
        )

        if queue_table is None:
            raise RuntimeError("Queue table is not initialized.")

        logging.info("Queue table retrieved successfully.")

        logging.info("Retrieveing Manifest table...")

        manifest_table = self._gis.get_table(
            self._set_up_state.manifest_table_url,
            read_only=True,
        )
        if manifest_table is None:
            raise RuntimeError("Manifest table is not initialized.")

        logging.info("Manifest table retrieved successfully.")

        logging.info(f"Retrieving {self.feature_service_name} Toolbox queue...")

        # query for pending items in the queue table
        rows = queue_table.query(
            where=f"status_code={TOOLBOX_QUEUE_STATUS_QUEUED}",
        )

        if not rows:
            logging.info("No pending queue items found.")
            return

        if max_items is not None:
            logging.info(f"Processing up to {max_items} queue items.")
            rows_to_process = rows[:max_items]
        else:
            rows_to_process = rows

        logging.info(f"Found {len(rows_to_process)} pending queue items to process.")

        logging.info("Retrieving workspace layer...")
        workspace_layer = self._gis.get_layer(
            self.workspace_layer_url,
            read_only=True,
        )

        logging.info("Retrieving input layers...")
        input_layers: dict[str, ToolboxLayer] = {}
        input_layer_defs: dict[str, InputLayerDefinition] = {}
        all_input_layer_urls = self._all_input_layer_urls

        for layer_def in self.input_layers:

            if layer_def.key not in all_input_layer_urls:
                raise ValueError(f"Input layer URL is required for input layer with key: {layer_def.key}")

            input_layers[layer_def.key] = self._gis.get_layer(
                all_input_layer_urls[layer_def.key],
                read_only=True,
            )

            input_layer_defs[layer_def.key] = layer_def

        logging.info("Retrieving output layers...")
        output_layers: dict[str, ToolboxLayer] = {}

        for output_layer_def in self.output_layers:

            if output_layer_def.name not in self._set_up_state.output_layer_urls:
                raise ValueError(f"Output layer URL is required for output layer with name: {output_layer_def.name}")

            output_layers[output_layer_def.name] = self._gis.get_layer(
                self._set_up_state.output_layer_urls[output_layer_def.name],
                read_only=False,
            )

        for row in rows_to_process:

            object_id = row["objectid"]

            if object_id is None:
                logging.error("Queue item missing object ID. Skipping.")
                self._fail(queue_table, row, "Queue item missing object ID.")
                continue

            logging.info(f"Processing queue item with object_id {object_id}")

            tool_code = row["tool_code"]

            logging.info(f"Tool code: {tool_code}")
            tool = self._get_tool_by_code(tool_code)

            if tool is None:
                logging.error(f"Queue Item {object_id}: Tool not found for code: {tool_code}. Skipping.")
                self._fail(queue_table, row, f"Tool not found for code: {tool_code}.")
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
                self._fail(queue_table, row, f"Invalid inputs: {validation_message}.")
                continue

            logging.info("Updating queue item status to PROCESSING.")
            row["status_code"] = TOOLBOX_QUEUE_STATUS_PROCESSING

            queue_table.update_row(row)

            logging.info("Queue item status updated to PROCESSING.")

            message_handler = MessageHandler(
                queue_table=queue_table,
                queue_row=row,
                workspace_id=workspace_id,
            )

            output_layers_with_context: dict[str, OutputLayer] = {
                name: OutputLayer(
                    gis=self._gis,
                    layer=output_layer,
                    workspace_id=workspace_id,
                    toolbox_epsg=self.epsg_code,
                    message_handler=message_handler,
                )
                for name, output_layer in output_layers.items()
            }

            input_layers_with_context: dict[str, InputLayer] = {
                key: InputLayer(
                    toolbox_epsg=self.epsg_code,
                    gis=self._gis,
                    layer=input_layer,
                    globalid_field_name=input_layer_defs[key].globalid_field_name,
                    message_handler=message_handler,
                    workspace_id_field_name=input_layer_defs[key].workspace_id_field_name,
                )
                for key, input_layer in input_layers.items()
            }

            context = ToolContext(
                gis=self._gis,
                workspace_id=workspace_id,
                toolbox_epsg=self.epsg_code,
                workspace_layer=workspace_layer,
                workspace_globalid_field_name=self.workspace_globalid_field_name,
                input_feature_ids=input_feature_ids,
                feature_input_type=tool.feature_input_type,
                input_features_layer_key=tool.input_layer_key,
                input_layers=input_layers_with_context,
                output_layers=output_layers_with_context,
                settings=self.setting_values,
                message_handler=message_handler,
            )

            try:
                success = tool(context)
            except Exception as e:
                logging.error(f"Queue Item {object_id}: Exception during tool execution for tool code: {tool_code}: {e}")
                self._fail(queue_table, row, "The tool encountered an unexpected error during execution.")
                continue

            if context.missing_input_feature_ids:
                logging.error(
                    f"Queue Item {object_id}: Input features not found: {context.missing_input_feature_ids}."
                )
                self._fail(queue_table, row)
                continue

            if not success:
                logging.error(f"Queue Item {object_id}: Tool execution failed for tool code: {tool_code}.")
                self._fail(queue_table, row)
                continue

            row["status_code"] = TOOLBOX_QUEUE_STATUS_COMPLETED
            queue_table.update_row(row)

            logging.info(f"Queue Item {object_id}: Tool execution completed successfully for tool code: {tool_code}.")

    def add_queue_item(
        self,
        tool_code: str,
        workspace_id: str,
        input_feature_ids: list[str] | None = None,
    ) -> None:

        if self._set_up_state is None:
            raise RuntimeError("Service must be set up before adding queue items.")

        queue_table = self._gis.get_table(
            self._set_up_state.queue_table_url,
            read_only=False,
        )

        if queue_table is None:
            raise RuntimeError("Queue table is not initialized.")

        logging.info(f"Adding queue item: tool_code={tool_code}, workspace_id={workspace_id}")

        success = queue_table.add_row(
            tool_code=tool_code,
            workspace_id=workspace_id,
            input_feature_ids=self._feature_guids_to_json(input_feature_ids),
            status_code=TOOLBOX_QUEUE_STATUS_QUEUED,
        )

        if not success:
            raise RuntimeError(f"Failed to add queue item for tool code: {tool_code}")

    def _prepare_inputs(self, tool: Tool, queue_row: ToolboxRow) -> tuple[
        bool,
        str,
        str | None,
        list[str] | None,
    ]:

        workspace_id = queue_row["workspace_id"]

        if workspace_id is None:
            return False, "Workspace ID is required.", None, None

        # Queue values are written by front ends and are later interpolated
        # into query where clauses, so they must be well-formed GUIDs.
        if not is_guid(workspace_id):
            return False, f"Workspace ID is not a valid GUID: {workspace_id!r}.", None, None

        try:
            input_feature_ids = self._feature_guids_from_json(
                queue_row["input_feature_ids"],
            )
        except ValueError as e:
            return False, str(e), None, None

        if input_feature_ids is not None:
            invalid_ids = [fid for fid in input_feature_ids if not is_guid(fid)]
            if invalid_ids:
                shown = ", ".join(repr(fid) for fid in invalid_ids[:5])
                more = f" (and {len(invalid_ids) - 5} more)" if len(invalid_ids) > 5 else ""
                return False, f"Input feature IDs are not valid GUIDs: {shown}{more}.", None, None

        feature_input_valid, feature_input_message = self._feature_input_valid(
            tool.feature_input_type,
            input_feature_ids,
        )

        if not feature_input_valid:
            return False, feature_input_message, None, None

        return True, "", workspace_id, input_feature_ids

    def _feature_input_valid(self, feature_input_type: str, input_feature_ids: list[str] | None) -> tuple[bool, str]:

        feature_input_type = feature_input_type.lower().strip()

        if feature_input_type == "multi":
            if input_feature_ids is not None and len(input_feature_ids) >= 1:
                return True, ""
            else:
                return (
                    False,
                    "At least one input feature ID is required for multi-feature tools.",
                )
        elif feature_input_type == "single":
            if input_feature_ids is not None and len(input_feature_ids) == 1:
                return True, ""
            else:
                return (
                    False,
                    "Exactly one input feature ID is required for single-feature tools.",
                )
        elif feature_input_type == "none":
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

        try:
            data = json.loads(guid_json)
        except json.JSONDecodeError as e:
            raise ValueError(f"Input feature IDs are not valid JSON: {e.msg}.") from e

        if not isinstance(data, list):
            raise ValueError("Invalid input feature IDs JSON list format.")
        return data

    def _fail(self, queue_table: ToolboxTable, row: ToolboxRow, message: str | None = None) -> None:

        if queue_table is None:
            raise RuntimeError("Queue table is not initialized.")

        if message is not None:
            row["message"] = message

        row["status_code"] = TOOLBOX_QUEUE_STATUS_FAILED
        queue_table.update_row(row)

    def _get_tool_by_code(self, code: str) -> Tool | None:

        if self.tools is None:
            return None

        for tool in self.tools:
            if tool.code == code:
                return tool

        return None


class _ToolBoxSetup:

    class ToolboxSetUpState:
        def __init__(
            self,
            manifest_table_url: str,
            queue_table_url: str,
            output_layer_urls: dict[str, str],
            hosted_input_layer_urls: dict[str, str] | None = None,
        ) -> None:

            if manifest_table_url is None or manifest_table_url.strip() == "":
                raise ValueError("manifest_table_url is required.")

            if queue_table_url is None or queue_table_url.strip() == "":
                raise ValueError("queue_table_url is required.")

            self.manifest_table_url = manifest_table_url
            self.queue_table_url = queue_table_url
            self.output_layer_urls = output_layer_urls
            self.hosted_input_layer_urls = hosted_input_layer_urls or {}

    def __init__(
        self,
        toolbox: ToolboxBase,
        gis: ToolboxGIS,
        input_layer_urls: dict[str, str] = {},
    ) -> None:

        self.gis = gis

        self.tools = toolbox.tools
        self.feature_service_name = toolbox.feature_service_name
        self.feature_service_description = toolbox.feature_service_description
        self.tags = toolbox.tags
        self.epsg_code = toolbox.epsg_code
        self.share_groups = toolbox.share_groups
        self.queue_table_name = toolbox.queue_table_name
        self.manifest_table_name = toolbox.manifest_table_name
        self.output_layer_definitions = toolbox.output_layers
        self.hosted_input_layer_definitions = [layer_def for layer_def in toolbox.input_layers if layer_def.hosted]
        self.input_layer_urls = input_layer_urls

    def get(self) -> "_ToolBoxSetup.ToolboxSetUpState | None":

        feature_service = self.gis.find_feature_service(
            self.feature_service_name,
        )

        if feature_service is None:
            logging.warning("Feature service not found; toolbox is not set up.")
            return None

        manifest = feature_service.get_table_by_name(
            self.manifest_table_name,
        )

        queue = feature_service.get_table_by_name(
            self.queue_table_name,
        )

        if manifest is None:
            logging.warning("Manifest table not found; toolbox is not set up.")
            return None

        manifest_table_url = manifest.url

        if queue is None:
            logging.warning("Queue table not found; toolbox is not set up.")
            return None

        queue_table_url = queue.url

        self._warn_if_queue_input_feature_ids_too_short(queue)

        output_layers_urls = {}

        for output_layer_def in self.output_layer_definitions:

            layer = feature_service.get_layer_by_name(
                output_layer_def.name,
            )

            if layer is None:
                logging.warning(f"Output layer '{output_layer_def.name}' not found; toolbox is not fully set up.")
                return None

            output_layers_urls[output_layer_def.name] = layer.url

        hosted_input_layer_urls = {}

        for input_layer_def in self.hosted_input_layer_definitions:

            layer = feature_service.get_layer_by_name(
                input_layer_def.key,
            )

            if layer is None:
                logging.warning(f"Hosted input layer '{input_layer_def.key}' not found; toolbox is not fully set up.")
                return None

            hosted_input_layer_urls[input_layer_def.key] = layer.url

        logging.info("Toolbox manifest and queue tables found; toolbox is set up.")
        return _ToolBoxSetup.ToolboxSetUpState(
            manifest_table_url=manifest_table_url,
            queue_table_url=queue_table_url,
            output_layer_urls=output_layers_urls,
            hosted_input_layer_urls=hosted_input_layer_urls,
        )

    @staticmethod
    def _warn_if_layer_fields_missing(
        layer: ToolboxLayer,
        layer_name: str,
        layer_definition: dict,
    ) -> None:
        """
        set_up() does not alter existing layers, so fields added to a layer
        definition after the layer was created are not added. Log any such drift.
        """

        existing_field_names = layer.get_field_names()

        if existing_field_names is None:
            return

        existing = {name.lower() for name in existing_field_names}

        missing = [
            field["name"] for field in layer_definition.get("fields", []) if field["name"].lower() not in existing
        ]

        if missing:
            logging.warning(
                f"Layer '{layer_name}' already exists but is missing fields from its definition: "
                f"{', '.join(missing)}. set_up() does not alter existing layers; run upgrade() to add them."
            )

    @staticmethod
    def _warn_if_queue_input_feature_ids_too_short(queue_table: ToolboxTable) -> None:
        """
        Queue tables created before the input_feature_ids field was lengthened
        keep their old length; neither set_up() nor upgrade() lengthens fields.
        """

        length = queue_table.get_field_length("input_feature_ids")

        if length is not None and length < QUEUE_INPUT_FEATURE_IDS_LENGTH:
            logging.warning(
                f"Queue table field 'input_feature_ids' has length {length}, "
                f"shorter than the current default of {QUEUE_INPUT_FEATURE_IDS_LENGTH}. "
                f"Queue items are limited to roughly {length // 42} input features. "
                "upgrade() cannot lengthen fields; recreating the queue table is the only way to raise the limit."
            )

    def set_up(self) -> "_ToolBoxSetup.ToolboxSetUpState | None":

        logging.info(f"Setting up Toolbox service: {self.feature_service_name}")

        feature_service = self.gis.find_feature_service(
            self.feature_service_name,
        )

        if feature_service is None:

            logging.info("Feature service not found; creating.")

            feature_service = self.gis.create_feature_service(
                name=self.feature_service_name,
                description=self.feature_service_description,
                epsg_code=self.epsg_code,
                tags=self.tags,
            )

            if feature_service is None:
                logging.error("Failed to create feature service.")
                return None

            shared_ok = feature_service.share(
                groups=self.share_groups,
            )

            if not shared_ok:
                logging.warning("Feature service sharing has failures.")

        else:
            logging.info(f"Feature service found: {feature_service.id} and {feature_service.name} and {feature_service.url}")

            logging.info("Updating service metadata.")
            feature_service.update_metadata(
                description=self.feature_service_description,
                tags=self.tags,
            )

        logging.info(f"Feature service is set up with URL: {feature_service.url}")

        manifest_table = feature_service.get_table_by_name(
            self.manifest_table_name,
        )

        if manifest_table is None:
            manifest_table = self._add_manifest_table(feature_service)

        manifest_table_url = manifest_table.url

        queue_table = feature_service.get_table_by_name(self.queue_table_name)

        if queue_table is None:
            queue_table = self._add_queue_table(feature_service)

        queue_table_url = queue_table.url

        logging.info("Adding output layers to feature service.")

        output_layer_urls = {}

        for output_layer_definition in self.output_layer_definitions:

            feature_layer = feature_service.get_layer_by_name(
                output_layer_definition.name,
            )

            if feature_layer is None:
                logging.info(f"Adding output layer: {output_layer_definition.name}")
                feature_layer = self._add_output_layer(
                    feature_service=feature_service,
                    output_layer_definition=output_layer_definition,
                )
            else:
                logging.info(f"{output_layer_definition.name} layer already exists; skipping addition.")
                self._warn_if_layer_fields_missing(
                    layer=feature_layer,
                    layer_name=output_layer_definition.name,
                    layer_definition=output_layer_definition.to_dict(),
                )

            # if not layer.epsg_valid or layer.epsg is None:
            #     raise RuntimeError("Output layer does not have a valid EPSG code.")

            # if layer.epsg != self.epsg_code:
            #     raise RuntimeError(
            #         f"Output layer EPSG code {layer.epsg} does not match expected region EPSG code {self.epsg_code}."
            #     )

            output_layer_urls[output_layer_definition.name] = feature_layer.url

        hosted_input_layer_urls = {}

        for input_layer_definition in self.hosted_input_layer_definitions:

            feature_layer = feature_service.get_layer_by_name(
                input_layer_definition.key,
            )

            if feature_layer is None:
                logging.info(f"Adding hosted input layer: {input_layer_definition.key}")
                feature_layer = feature_service.add_layer(
                    input_layer_definition.to_dict(),
                )

                if feature_layer is None:
                    raise RuntimeError(f"Failed to create hosted input layer: {input_layer_definition.key}")
            else:
                logging.info(f"{input_layer_definition.key} layer already exists; skipping addition.")
                self._warn_if_layer_fields_missing(
                    layer=feature_layer,
                    layer_name=input_layer_definition.key,
                    layer_definition=input_layer_definition.to_dict(),
                )

            hosted_input_layer_urls[input_layer_definition.key] = feature_layer.url

        self._add_tools(
            manifest_table,
            input_layer_urls={**self.input_layer_urls, **hosted_input_layer_urls},
        )

        return _ToolBoxSetup.ToolboxSetUpState(
            manifest_table_url=manifest_table_url,
            queue_table_url=queue_table_url,
            output_layer_urls=output_layer_urls,
            hosted_input_layer_urls=hosted_input_layer_urls,
        )

    def _add_tools(self, manifest_table: ToolboxTable, input_layer_urls: dict[str, str]) -> None:
        if manifest_table is None:
            raise RuntimeError("Manifest table is required to add tools.")

        # add any missing tools to the manifest table

        existing_tools = set()

        rows = manifest_table.query(
            where="1=1",
            out_fields=["tool_name"],
        )

        if rows:
            for row in rows:
                tool_name = row["tool_name"]
                if tool_name:
                    existing_tools.add(tool_name.lower().strip())

        for tool in self.tools:

            if tool.name.lower().strip() in existing_tools:
                logging.info(f"Tool already exists in manifest: {tool.name}")
                continue

            success = manifest_table.add_row(**manifest_row_for_tool(tool, input_layer_urls))

            if not success:
                raise RuntimeError(f"Failed to add tool to manifest: {tool.name}")

            logging.info(f"Added tool to manifest: {tool.name}")

    def _add_output_layer(
        self,
        feature_service: ToolboxFeatureService,
        output_layer_definition: OutputLayerDefinition,
    ) -> "ToolboxLayer":

        output_layer = feature_service.add_layer(
            output_layer_definition.to_dict(),
        )

        if output_layer is None:
            raise RuntimeError("Failed to create layout layer.")

        return output_layer

    def _add_queue_table(self, feature_service: ToolboxFeatureService) -> ToolboxTable:

        queue_table = feature_service.add_table(
            queue_table_definition(self.queue_table_name)
        )

        if queue_table is None:
            raise RuntimeError("Failed to create queue table.")

        return queue_table

    def _add_manifest_table(self, feature_service: ToolboxFeatureService) -> ToolboxTable:
        manifest_table = feature_service.add_table(
            manifest_table_definition(self.manifest_table_name)
        )

        if manifest_table is None:
            raise RuntimeError("Failed to create manifest table.")

        return manifest_table

    def _update_feature_service_metadata(self, item) -> None:
        item.update(
            item_properties={
                "description": self.feature_service_description,
                "tags": ",".join(self.tags),
            }
        )
