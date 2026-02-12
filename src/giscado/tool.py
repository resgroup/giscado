from typing import Literal, Callable, get_args
import inspect

from arcgis.gis import GIS
from arcgis.features import Feature

from .layer import ToolboxLayer
from .messaging import MessageHandler


class ToolContext:

    def __init__(
        self,
        gis: GIS,
        development_area_id: str,
        epsg: int,
        development_area: Feature,
        parcels: list[Feature] | None,
        output_layers: dict[str, ToolboxLayer],
        settings: dict[str, str],
        message_handler: MessageHandler,
    ) -> None:
        self.GIS = gis
        self.development_area_id = development_area_id
        self.epsg = epsg
        self.development_area = development_area
        self.parcels = parcels
        self.output_layers = output_layers
        self.settings = settings
        self.message = message_handler

        self.parcels_defined: bool = parcels is not None and len(parcels) > 0

    def get_output_layer(self, layer_name: str) -> ToolboxLayer | None:
        return self.output_layers.get(layer_name, None)


ParcelInputType = Literal["MultiParcel", "SingleParcel", "None"]
ToolAction = Callable[[ToolContext], bool]


def _is_valid_action(obj) -> bool:
    if not callable(obj):
        return False

    try:
        sig = inspect.signature(obj)
    except (TypeError, ValueError):
        return False

    params = list(sig.parameters.values())

    if len(params) != 1:
        return False

    return params[0].name == "context"


def _is_valid_parcel_input(value: str) -> bool:
    return value in get_args(ParcelInputType)


def _no_action(context: ToolContext) -> bool:
    return True


class Tool:

    name: str = ""
    code: str = ""
    parcel_input_type: ParcelInputType = "None"
    action: ToolAction = _no_action

    def __init__(
        self,
        name: str,
        code: str,
        parcel_input_type: ParcelInputType = "None",
        action: ToolAction = _no_action,
    ) -> None:

        if not name:
            raise ValueError("Tool must have a name.")

        if not code:
            raise ValueError("Tool must have a code.")

        if not _is_valid_parcel_input(parcel_input_type):
            raise ValueError("parcel_input_type invalid.")

        if not _is_valid_action(action):
            raise ValueError("action must be a callable that accepts a single ToolContext argument.")

        self.name = name
        self.code = code
        self.parcel_input_type = parcel_input_type
        self.action = action

    def __call__(
        self,
        inputs: ToolContext,
    ):
        return self.action(inputs)
