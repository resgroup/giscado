import logging
from arcgis.gis import GIS
from arcgis.features import FeatureLayer


class Geodesy:

    _instance = None

    def __init__(
        self,
        gis: GIS,
        datum_transformation_lookup_table_url: str,
        use_datum_transformation_lookup_table: bool = True,
    ):
        self.gis = gis

        self.use_datum_transformation_lookup_table = use_datum_transformation_lookup_table
        self.datum_transformation_lookup_table_url = datum_transformation_lookup_table_url

        if self.use_datum_transformation_lookup_table and not self.datum_transformation_lookup_table_url:
            raise ValueError("Datum transformation feature table URL is required when using datum transformation lookup.")

        self.datum_transformation_epsg_cache: dict[tuple[int, int], int] = {}

    def get_epsg(self, spatial_ref) -> tuple[bool, int | None]:

        if spatial_ref is None:
            return False, None

        epsg = getattr(spatial_ref, "factoryCode", None)
        authority = getattr(spatial_ref, "authority", None)

        if isinstance(epsg, int) and epsg > 0 and authority == "EPSG":
            return True, epsg

        if isinstance(epsg, int) and epsg > 0 and authority is None:
            return True, epsg

        wkid = getattr(spatial_ref, "wkid", None)

        if isinstance(wkid, int) and wkid > 0:
            return True, wkid

        return False, None

    def get_layer_epsg(self, layer: FeatureLayer) -> tuple[bool, int | None]:

        if layer is None:
            return False, None

        spatial_ref = layer.properties.spatialReference

        return self.get_epsg(spatial_ref)

    def get_datum_transformation_epsg(self, source_epsg: int, target_epsg: int) -> int | None:

        key = (source_epsg, target_epsg)

        if key in self.datum_transformation_epsg_cache:
            return self.datum_transformation_epsg_cache[key]

        datum_transformation_epsg = self._query_datum_transformation(
            source_epsg=source_epsg,
            target_epsg=target_epsg,
        )

        if datum_transformation_epsg is None:

            logging.warning(f"Failed to get datum transformation from EPSG:{source_epsg} to EPSG:{target_epsg}.")

            logging.warning(f"Trying to retrieve transformation from EPSG:{target_epsg} to EPSG:{source_epsg}.")

            datum_transformation_epsg = self._query_datum_transformation(
                source_epsg=target_epsg,
                target_epsg=source_epsg,
            )

            if datum_transformation_epsg is None:
                logging.error("Failed to get datum transformation for development area geometry projection.")
                return None

        logging.info(f"Transformation EPSG code: {datum_transformation_epsg}")

        self.datum_transformation_epsg_cache[key] = datum_transformation_epsg

        return datum_transformation_epsg

    def _query_datum_transformation(self, source_epsg: int, target_epsg: int) -> int | None:

        datum_transformation_table = FeatureLayer(
            self.datum_transformation_lookup_table_url,
            self.gis,
        )

        where = f"from_epsg = {source_epsg} AND to_epsg = {target_epsg}"

        result = datum_transformation_table.query(
            where=where,
            out_fields="datum_transformation_epsg",
            return_geometry=False,
        )

        if result is None:
            logging.error("Failed to query datum transformation feature table.")
            return None

        datum_transformations = result.features

        if not datum_transformations:
            logging.warning(f"No datum transformation found for source EPSG {source_epsg} and target EPSG {target_epsg}")
            return None

        if len(datum_transformations) > 1:
            return None

        datum_transformation_epsg = datum_transformations[0].attributes.get("datum_transformation_epsg", None)

        if datum_transformation_epsg is None:
            logging.error("Datum transformation feature does not have a valid datum_transformation_epsg attribute.")
            return None

        return datum_transformation_epsg
