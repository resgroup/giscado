# from os import environ


# class Config:

#     VARIABLE_PREFIX = "TOOLBOX_"

#     REGION_VAR_NAME = f"{VARIABLE_PREFIX}REGION"
#     EPSG_CODE_VAR_NAME = f"{VARIABLE_PREFIX}EPSG_CODE"
#     TOOLBOX_EXECUTION_MODE_VAR_NAME = f"{VARIABLE_PREFIX}EXECUTION_MODE"

#     PARCEL_FEATURE_URL_VAR_NAME = f"{VARIABLE_PREFIX}PARCEL_FEATURE_LAYER_URL"
#     DEVELOPMENT_AREA_FEATURE_URL_VAR_NAME = f"{VARIABLE_PREFIX}DEVELOPMENT_AREA_FEATURE_LAYER_URL"

#     instance = None

#     def __init__(self) -> None:

#         if Config.instance is not None:
#             raise Exception("Config is a singleton class. Use get_config() to access the instance.")

#         self._variables = self._read_env_with_prefix(self.VARIABLE_PREFIX)

#         region_var = self.get(self.REGION_VAR_NAME)
#         epsg_code_var = self.get(self.EPSG_CODE_VAR_NAME)
#         execution_mode_var = self.get(self.TOOLBOX_EXECUTION_MODE_VAR_NAME)

#         development_area_feature_layer_url_var = self.get(self.DEVELOPMENT_AREA_FEATURE_URL_VAR_NAME)
#         parcel_feature_layer_url_var = self.get(self.PARCEL_FEATURE_URL_VAR_NAME)

#         if development_area_feature_layer_url_var is None:
#             raise ValueError(f"{self.DEVELOPMENT_AREA_FEATURE_URL_VAR_NAME} environment variable is required.")

#         if parcel_feature_layer_url_var is None:
#             raise ValueError(f"{self.PARCEL_FEATURE_URL_VAR_NAME} environment variable is required.")

#         self.parcel_feature_layer_url = parcel_feature_layer_url_var
#         self.development_area_feature_layer_url = development_area_feature_layer_url_var

#         if region_var is None:
#             self.region = None
#         else:
#             self.region = region_var.lower().strip()

#         if epsg_code_var is None:
#             self.epsg_code = None
#         else:
#             self.epsg_code = int(epsg_code_var) if epsg_code_var.isdigit() else None

#         if execution_mode_var is None:
#             raise ValueError(f"{self.TOOLBOX_EXECUTION_MODE_VAR_NAME} environment variable is required.")
#         elif execution_mode_var.lower() in ("live", "production"):
#             self.test_mode = False
#         elif execution_mode_var.lower() in ("test", "testing", "dev", "development"):
#             self.test_mode = True
#         else:
#             raise ValueError(f"Invalid value for {self.TOOLBOX_EXECUTION_MODE_VAR_NAME} environment variable.")

#     def _read_env_with_prefix(self, prefix: str) -> dict[str, str]:
#         return {key: value for key, value in environ.items() if key.startswith(prefix)}

#     def get(self, key: str, default: str | None = None) -> str | None:
#         return self._variables.get(key, default)

#     @classmethod
#     def get_instance(cls) -> "Config":
#         if cls.instance is None:
#             cls.instance = Config()
#         return cls.instance
