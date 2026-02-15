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

_STANDARD_FIELDS = [
    {
        "name": "objectid",
        "type": "esriFieldTypeOID",
        "alias": "objectid",
    },
    {
        "name": "development_area_id",
        "type": "esriFieldTypeGUID",
        "alias": "development_area_id",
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

    def to_esri_dict(self) -> dict[str, Any]:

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


class LayerDefinition:

    def __init__(
        self,
        name: str,
        description: str,
        geometry_type: GeometryType,
        fields: list[FieldDefinition] = [],
    ) -> None:

        _validate_name(name)

        if not description:
            raise ValueError("Layer description cannot be empty.")

        self._validate_fields(fields)

        self.fields = fields

        if geometry_type not in ["point", "polyline", "polygon"]:
            raise ValueError(f"Invalid geometry type: {geometry_type}")

        self.name = name
        self.description = description
        self.geometry_type: GeometryType = geometry_type

    def _validate_fields(self, fields: list[FieldDefinition]) -> None:

        for field in fields:
            _validate_field_name(field.name)

        # ensure no duplicate field names
        field_names = [field.name for field in fields]

        if len(field_names) != len(set(field_names)):
            raise ValueError("Field names must be unique within a layer.")

    def to_esri_dict(self, id: int) -> dict[str, Any]:

        if id < 0:
            raise ValueError("Layer ID must be a non-negative integer.")

        fields = _STANDARD_FIELDS + [field.to_esri_dict() for field in self.fields]

        definition = {
            "id": id,
            "name": self.name,
            "description": self.description,
            "type": "Feature Layer",
            "geometryType": self._to_esri_geometry_type(self.geometry_type),
            "fields": fields,
            "objectIdField": "objectid",
        }

        return definition

    def _to_esri_geometry_type(self, geometry_type: GeometryType) -> str:

        mapping = {
            "point": "esriGeometryPoint",
            "polyline": "esriGeometryPolyline",
            "polygon": "esriGeometryPolygon",
        }

        if geometry_type not in mapping:
            raise ValueError(f"Invalid geometry type: {geometry_type}")

        return mapping[geometry_type]


class RegionDefinition:
    def __init__(self, name: str, epsg_code: int, settings: dict[str, SettingValueType] | None = None) -> None:

        if not isinstance(name, str) or not name:
            raise ValueError("Region name must be a non-empty string.")

        if not isinstance(epsg_code, int) or epsg_code <= 0:
            raise ValueError("EPSG code must be a positive integer.")

        self.name = name
        self.epsg_code = epsg_code
        self.settings: dict[str, SettingValueType] = settings or {}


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
