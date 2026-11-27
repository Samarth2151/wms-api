"""Consistent JSON error envelope for DRF API exceptions."""

from rest_framework.views import exception_handler


ERROR_CODES = {
    400: "bad_request",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
}


def _to_plain_data(value):
    """Convert DRF ErrorDetail objects into ordinary JSON-safe values."""
    if isinstance(value, dict):
        return {key: _to_plain_data(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_to_plain_data(item) for item in value]
    if hasattr(value, "code"):
        return str(value)
    return value


def api_exception_handler(exc, context):
    """Wrap handled DRF errors in a stable ``error`` object."""
    response = exception_handler(exc, context)
    if response is None:
        return None

    original_data = _to_plain_data(response.data)
    error = {
        "code": ERROR_CODES.get(response.status_code, "api_error"),
        "message": "Request failed.",
    }

    if isinstance(original_data, dict) and "detail" in original_data:
        error["message"] = original_data["detail"]
    elif response.status_code == 400:
        error["message"] = "Request validation failed."
        error["fields"] = original_data
    else:
        error["message"] = original_data

    response.data = {"error": error}
    return response
