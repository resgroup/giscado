from typing import Any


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


def new_field(
    name: str,
    field_type: str,
    alias: str,
    length: int | None = None,
) -> dict[str, Any]:

    _validate_name(name)

    if field_type not in [
        "esriFieldTypeGUID",
        "esriFieldTypeString",
        "esriFieldTypeInteger",
        "esriFieldTypeDouble",
        "esriFieldTypeDate",
    ]:
        raise ValueError(f"Invalid field type: {field_type}")

    if name in [std_field["name"] for std_field in _STANDARD_FIELDS]:
        raise ValueError(f"Field name '{name}' conflicts with standard field names.")

    if not alias:
        alias = name

    if field_type == "esriFieldTypeString":
        if length is None:
            length = 255
        return {
            "name": name,
            "type": field_type,
            "alias": alias,
            "length": length,
        }

    return {
        "name": name,
        "type": field_type,
        "alias": alias,
    }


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


class LayerDefinition:

    def __init__(
        self,
        name: str,
        description: str,
        geometry_type: str,
        fields: list[dict[str, Any]] = [],
    ) -> None:

        _validate_name(name)

        if not description:
            raise ValueError("Layer description cannot be empty.")

        for field in fields:
            if field["name"] in [std_field["name"] for std_field in _STANDARD_FIELDS]:
                raise ValueError(f"Field name '{field['name']}' conflicts with standard field names.")

        if geometry_type not in [
            "esriGeometryPoint",
            "esriGeometryMultipoint",
            "esriGeometryPolyline",
            "esriGeometryPolygon",
            "esriGeometryEnvelope",
        ]:
            raise ValueError(f"Invalid geometry type: {geometry_type}")

        self.name = name
        self.description = description
        self.geometry_type = geometry_type
        self.fields = _STANDARD_FIELDS + fields

    def to_dict(self, id: int) -> dict[str, Any]:

        if id < 0:
            raise ValueError("Layer ID must be a non-negative integer.")

        definition = {
            "id": id,
            "name": self.name,
            "description": self.description,
            "type": "Feature Layer",
            "geometryType": self.geometry_type,
            "fields": self.fields,
            "objectIdField": "objectid",
        }

        return definition


class RegionDefinition:
    def __init__(self, name: str, epsg_code: int, settings: dict[str, str] | None = None) -> None:

        if not isinstance(name, str) or not name:
            raise ValueError("Region name must be a non-empty string.")

        if not isinstance(epsg_code, int) or epsg_code <= 0:
            raise ValueError("EPSG code must be a positive integer.")

        self.name = name
        self.epsg_code = epsg_code
        self.settings = settings or {}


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
