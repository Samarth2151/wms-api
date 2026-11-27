"""Consistent JSON error envelope for DRF API exceptions."""

from rest_framework.views import exception_handler


ERROR_CODES = {
    400: "bad_request",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
}


def api_error_payload(
    *, code: str, message: str, fields: dict[str, list[str]] | None = None
) -> dict:
    """Build the same JSON envelope for both DRF and domain errors."""
    error = {"code": code, "message": message}
    if fields:
        error["fields"] = fields
    return {"error": error}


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
    if isinstance(original_data, dict) and "detail" in original_data:
        message = original_data["detail"]
        fields = None
    elif response.status_code == 400:
        message = "Request validation failed."
        fields = original_data
    else:
        message = original_data
        fields = None

    response.data = api_error_payload(
        code=ERROR_CODES.get(response.status_code, "api_error"),
        message=message,
        fields=fields,
    )
    return response
