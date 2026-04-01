import pytest

from giscado._internals.response_checks import (
    format_esri_error,
    check_schema_change_success,
    check_feature_add_success,
    check_feature_delete_success,
    check_feature_update_success,
)


# ---------------------------------------------------------------------------
# format_esri_error
# ---------------------------------------------------------------------------

class TestFormatEsriError:

    def test_dict_with_code_and_message(self):
        assert format_esri_error({"code": 400, "message": "Bad request"}) == "Error code 400: Bad request"

    def test_dict_missing_code(self):
        result = format_esri_error({"message": "Bad request"})
        assert "Bad request" in result

    def test_dict_missing_message(self):
        result = format_esri_error({"code": 400})
        assert "400" in result

    def test_plain_string(self):
        assert format_esri_error("something went wrong") == "something went wrong"

    def test_none(self):
        assert format_esri_error(None) == "None"


# ---------------------------------------------------------------------------
# check_schema_change_success
# ---------------------------------------------------------------------------

class TestCheckSchemaChangeSuccess:

    def test_success_true(self):
        assert check_schema_change_success({"success": True}) is True

    def test_success_false(self):
        assert check_schema_change_success({"success": False}) is False

    def test_missing_success_key(self):
        assert check_schema_change_success({"layers": []}) is False

    def test_none_result(self):
        assert check_schema_change_success(None) is False

    def test_empty_dict(self):
        assert check_schema_change_success({}) is False


# ---------------------------------------------------------------------------
# check_feature_add_success
# ---------------------------------------------------------------------------

class TestCheckFeatureAddSuccess:

    def test_all_succeeded(self):
        result = {"addResults": [{"objectId": 1, "success": True}, {"objectId": 2, "success": True}]}
        assert check_feature_add_success(result) is True

    def test_one_failed(self):
        result = {"addResults": [{"success": True}, {"success": False, "error": {"code": 500, "message": "Oops"}}]}
        assert check_feature_add_success(result) is False

    def test_empty_add_results(self):
        assert check_feature_add_success({"addResults": []}) is False

    def test_no_add_results_key(self):
        assert check_feature_add_success({"updateResults": []}) is False

    def test_none_result(self):
        assert check_feature_add_success(None) is False


# ---------------------------------------------------------------------------
# check_feature_delete_success
# ---------------------------------------------------------------------------

class TestCheckFeatureDeleteSuccess:

    def test_all_succeeded(self):
        result = {"deleteResults": [{"objectId": 1, "success": True}]}
        assert check_feature_delete_success(result) is True

    def test_one_failed(self):
        result = {"deleteResults": [{"success": False, "error": {"code": 400, "message": "Not found"}}]}
        assert check_feature_delete_success(result) is False

    def test_missing_delete_results_key(self):
        assert check_feature_delete_success({"addResults": []}) is False

    def test_none_result(self):
        assert check_feature_delete_success(None) is False

    def test_empty_delete_results(self):
        # No records to fail — treat as success
        assert check_feature_delete_success({"deleteResults": []}) is True


# ---------------------------------------------------------------------------
# check_feature_update_success
# ---------------------------------------------------------------------------

class TestCheckFeatureUpdateSuccess:

    def test_all_succeeded(self):
        result = {"updateResults": [{"objectId": 1, "success": True}]}
        assert check_feature_update_success(result) is True

    def test_one_failed(self):
        result = {"updateResults": [{"success": False, "error": {"code": 400, "message": "Locked"}}]}
        assert check_feature_update_success(result) is False

    def test_empty_update_results(self):
        assert check_feature_update_success({"updateResults": []}) is False

    def test_no_update_results_key(self):
        assert check_feature_update_success({"addResults": []}) is False

    def test_none_result(self):
        assert check_feature_update_success(None) is False
