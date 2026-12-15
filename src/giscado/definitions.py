from typing import Any, Literal

FieldType = Literal[
    "guid",
    "string",
    "integer",
    "double",
    "date",
]

GeometryType = Literal[
    "point",
    "polyline",
    "polygon",
]

SettingValueType = str | int | float | bool

FeatureInputType = Literal[
    "multi",
    "single",
    "none",
]

_STANDARD_FIELDS = [
    {
        "name": "objectid",
        "type": "esriFieldTypeOID",
        "alias": "objectid",
    },
    {
        "name": "workspace_id",
        "type": "esriFieldTypeGUID",
        "alias": "workspace_id",
    },
]


def _validate_name(name: str) -> None:

    if not name:
        raise ValueError("Field name cannot be empty.")

    if " " in name:
        raise ValueError("Field name cannot contain spaces.")

    if "-" in name:
        raise ValueError("Field name cannot contain hyphens.")

    if "." in name or "," in name:
        raise ValueError("Field name cannot contain periods or commas.")

    if ";" in name or ":" in name:
        raise ValueError("Field name cannot contain semicolons or colons.")

    if "/" in name or "\\" in name:
        raise ValueError("Field name cannot contain slashes or backslashes.")


def _validate_field_name(name: str) -> None:

    _validate_name(name)

    if name in [std_field["name"] for std_field in _STANDARD_FIELDS]:
        raise ValueError(f"Field name '{name}' conflicts with standard field names.")


class GeometryDefinition:
    def __init__(
        self,
        geometry_type: GeometryType,
    ) -> None:

        if geometry_type not in ["point", "polyline", "polygon"]:
            raise ValueError(f"Invalid geometry type: {geometry_type}")

        self.geometry_type: GeometryType = geometry_type

    def __str__(self) -> str:
        return self.geometry_type

    def __eq__(self, other: object) -> bool:

        if isinstance(other, str):
            return self.geometry_type.lower().strip() == other.lower().strip()

        if isinstance(other, GeometryDefinition):
            return self.geometry_type.lower().strip() == other.geometry_type.lower().strip()

        return False

    @classmethod
    def infer(cls, geometry: dict) -> "GeometryDefinition":

        if "rings" in geometry:
            return cls("polygon")

        if "paths" in geometry:
            return cls("polyline")

        if "x" in geometry and "y" in geometry:
            return cls("point")

        raise ValueError("Unable to infer geometry type from geometry dict.")

    def to_esri_type(self) -> str:

        mapping = {
            "point": "esriGeometryPoint",
            "polyline": "esriGeometryPolyline",
            "polygon": "esriGeometryPolygon",
        }

        if self.geometry_type not in mapping:
            raise ValueError(f"Invalid geometry type: {self.geometry_type}")

        return mapping[self.geometry_type]

    @staticmethod
    def from_esri_type(esri_type: str) -> "GeometryDefinition":

        mapping: dict[str, GeometryType] = {
            "esriGeometryPoint": "point",
            "esriGeometryPolyline": "polyline",
            "esriGeometryPolygon": "polygon",
        }

        if esri_type not in mapping:
            raise ValueError(f"Invalid ESRI geometry type: {esri_type}")

        return GeometryDefinition(mapping[esri_type])


class FieldDefinition:

    def __init__(
        self,
        name: str,
        field_type: FieldType,
        alias: str | None = None,
        length: int | None = None,
        nullable: bool = False,
    ) -> None:

        _validate_name(name)

        if field_type not in [
            "guid",
            "string",
            "integer",
            "double",
            "date",
        ]:
            raise ValueError(f"Invalid field type: {field_type}")

        self.field_type: FieldType = field_type

        _validate_field_name(name)

        self.name = name

        if not alias:
            self.alias = name
        else:
            self.alias = alias

        self.length: int | None = None

        if field_type == "string":
            if length is None:
                self.length = 255
            elif length <= 0:
                raise ValueError("Field length must be a positive integer.")
            else:
                self.length = length

        self.nullable = nullable

    def to_dict(self) -> dict[str, Any]:

        field_dict: dict[str, Any] = {
            "name": self.name,
            "type": self._to_esri_field_type(self.field_type),
            "alias": self.alias,
            "nullable": self.nullable,
        }

        if self.field_type == "string":

            if self.length is None:
                raise ValueError("String field must have a length.")

            field_dict["length"] = self.length

        return field_dict

    def _to_esri_field_type(self, field_type: FieldType) -> str:

        mapping = {
            "guid": "esriFieldTypeGUID",
            "string": "esriFieldTypeString",
            "integer": "esriFieldTypeInteger",
            "double": "esriFieldTypeDouble",
            "date": "esriFieldTypeDate",
        }

        if field_type not in mapping:
            raise ValueError(f"Invalid field type: {field_type}")

        return mapping[field_type]


HOSTED_INPUT_LAYER_GLOBALID_FIELD_NAME = "globalid"
HOSTED_INPUT_LAYER_WORKSPACE_FIELD_NAME = "workspace_id"


class InputLayerDefinition:
    """
    Declares a layer that tools read input features from.

    External (default): an existing Feature Layer whose URL is supplied at
    toolbox instantiation via ``input_layer_urls``.

    Hosted (``hosted=True``): a layer that giscado provisions inside the
    toolbox Feature Service during ``set_up()``. Front ends write features
    to it (tagged with ``workspace_id``) and reference them by GlobalID in
    queue items. The layer name is the ``key``.
    """

    def __init__(
        self,
        key: str,
        geometry: GeometryDefinition,
        globalid_field_name: str = "globalid",
        hosted: bool = False,
        description: str | None = None,
        fields: list[FieldDefinition] | None = None,
    ) -> None:

        if not key:
            raise ValueError("Input layer key cannot be empty.")

        fields = fields or []

        if hosted:

            _validate_name(key)

            if globalid_field_name != HOSTED_INPUT_LAYER_GLOBALID_FIELD_NAME:
                raise ValueError(
                    f"Hosted input layer '{key}' must use '{HOSTED_INPUT_LAYER_GLOBALID_FIELD_NAME}' "
                    "as its globalid_field_name."
                )

            for field in fields:
                _validate_field_name(field.name)
                if field.name == HOSTED_INPUT_LAYER_GLOBALID_FIELD_NAME:
                    raise ValueError(
                        f"Field name '{field.name}' conflicts with the hosted input layer GlobalID field."
                    )

            field_names = [field.name for field in fields]
            if len(field_names) != len(set(field_names)):
                raise ValueError("Field names must be unique within a layer.")

        elif fields:
            raise ValueError("fields can only be defined for hosted input layers.")

        self.key = key
        self.geometry = geometry
        self.globalid_field_name = globalid_field_name
        self.hosted = hosted
        self.description = description or f"{key} input layer"
        self.fields = fields

    @property
    def workspace_id_field_name(self) -> str | None:
        """Field used to scope features to a workspace, or None if not scoped."""
        return HOSTED_INPUT_LAYER_WORKSPACE_FIELD_NAME if self.hosted else None

    def to_dict(self) -> dict[str, Any]:

        if not self.hosted:
            raise ValueError("Only hosted input layers have a layer definition.")

        fields = (
            _STANDARD_FIELDS
            + [
                {
                    "name": HOSTED_INPUT_LAYER_GLOBALID_FIELD_NAME,
                    "type": "esriFieldTypeGlobalID",
                    "alias": HOSTED_INPUT_LAYER_GLOBALID_FIELD_NAME,
                    "nullable": False,
                    "editable": False,
                }
            ]
            + [field.to_dict() for field in self.fields]
        )

        return {
            "name": self.key,
            "description": self.description,
            "type": "Feature Layer",
            "geometryType": self.geometry.to_esri_type(),
            "fields": fields,
            "objectIdField": "objectid",
            "globalIdField": HOSTED_INPUT_LAYER_GLOBALID_FIELD_NAME,
            "hasGlobalID": True,
        }


class OutputLayerDefinition:

    def __init__(
        self,
        name: str,
        description: str,
        geometry: GeometryDefinition,
        fields: list[FieldDefinition] = [],
    ) -> None:

        _validate_name(name)

        if not description:
            raise ValueError("Layer description cannot be empty.")

        self._validate_fields(fields)

        self.fields = fields
        self.geometry = geometry
        self.name = name
        self.description = description

    def _validate_fields(self, fields: list[FieldDefinition]) -> None:

        for field in fields:
            _validate_field_name(field.name)

        # ensure no duplicate field names
        field_names = [field.name for field in fields]

        if len(field_names) != len(set(field_names)):
            raise ValueError("Field names must be unique within a layer.")

    def to_dict(self) -> dict[str, Any]:

        fields = _STANDARD_FIELDS + [field.to_dict() for field in self.fields]

        definition = {
            "name": self.name,
            "description": self.description,
            "type": "Feature Layer",
            "geometryType": self.geometry.to_esri_type(),
            "fields": fields,
            "objectIdField": "objectid",
        }

        return definition


class SettingDefinition:
    def __init__(
        self,
        name: str,
        description: str,
        field_type: str,
    ) -> None:

        if not isinstance(name, str) or not name:
            raise ValueError("Setting name must be a non-empty string.")

        if field_type not in ["string", "integer", "boolean"]:
            raise ValueError(f"Invalid setting field type: {field_type}")

        self.name = name
        self.description = description
        self.field_type = field_type

    def verify_value(self, value: SettingValueType) -> bool:

        if self.field_type == "string":
            return isinstance(value, str)
        elif self.field_type == "integer":
            return isinstance(value, int)
        elif self.field_type == "boolean":
            return isinstance(value, bool)

        return False
