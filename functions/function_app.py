import json
import logging
import os
import uuid
from datetime import datetime, timezone
import azure.functions as func
from azure.core.exceptions import ResourceExistsError
from azure.data.tables import TableClient, TableServiceClient

app = func.FunctionApp(http_auth_level=func.AuthLevel.ANONYMOUS)

ALLOWED_SENSOR_TYPES = {"temperature", "humidity", "wind_speed"}
REQUIRED_FIELDS = {"sensor_id", "sensor_type", "value", "unit", "location", "measured_at"}

_table_client: TableClient | None = None


def get_table_client() -> TableClient:
    global _table_client
    if _table_client is None:
        conn_str = os.environ["TABLES_CONNECTION"]
        table_name = os.getenv("TABLES_NAME", "measurements")
        service = TableServiceClient.from_connection_string(conn_str)
        _table_client = service.create_table_if_not_exists(table_name)
    return _table_client


def make_reverse_row_key(measured_at: datetime, message_id: str) -> str:
    # Invert epoch milliseconds so Table Storage naturally returns newest records first
    epoch_ms = int(measured_at.timestamp() * 1000)
    inverted = 9999999999999 - epoch_ms
    return f"{inverted:013d}_{message_id}"


def json_response(payload: dict, status_code: int) -> func.HttpResponse:
    return func.HttpResponse(
        json.dumps(payload),
        status_code=status_code,
        mimetype="application/json",
    )


def validate_payload(data: dict) -> str | None:
    if not isinstance(data, dict):
        return "Request body must be a JSON object."

    missing = REQUIRED_FIELDS - data.keys()
    if missing:
        return f"Missing required fields: {', '.join(sorted(missing))}"

    if not isinstance(data["sensor_id"], str) or not data["sensor_id"].strip():
        return "Field 'sensor_id' must be a non-empty string."

    if data["sensor_type"] not in ALLOWED_SENSOR_TYPES:
        return f"Invalid 'sensor_type'. Allowed: {', '.join(sorted(ALLOWED_SENSOR_TYPES))}"

    if not isinstance(data["value"], (int, float)) or isinstance(data["value"], bool):
        return "Field 'value' must be numeric."

    if not isinstance(data["unit"], str) or not data["unit"].strip():
        return "Field 'unit' must be a non-empty string."

    loc = data["location"]
    if not isinstance(loc, dict) or not isinstance(loc.get("lat"), (int, float)) or not isinstance(loc.get("lon"), (int, float)):
        return "Field 'location' must contain numeric 'lat' and 'lon'."

    if not isinstance(data["measured_at"], str):
        return "Field 'measured_at' must be an ISO 8601 string."

    try:
        datetime.fromisoformat(data["measured_at"].replace("Z", "+00:00"))
    except ValueError:
        return "Field 'measured_at' must be a valid ISO 8601 timestamp."

    return None


@app.route(route="ingest", methods=["POST"])
@app.service_bus_queue_output(
    arg_name="msg",
    connection="ServiceBusConnection",
    queue_name="%SERVICEBUS_QUEUE_NAME%",
)
def ingest_telemetry(req: func.HttpRequest, msg: func.Out[str]) -> func.HttpResponse:
    expected_key = os.getenv("INGEST_API_KEY", "")
    provided_key = req.headers.get("x-api-key", "")
    if not expected_key or provided_key != expected_key:
        return json_response({"error": "Unauthorized: invalid or missing x-api-key"}, 401)

    try:
        body = req.get_json()
    except ValueError:
        return json_response({"error": "Invalid JSON payload"}, 400)

    error = validate_payload(body)
    if error:
        return json_response({"error": error}, 400)

    message_id = str(uuid.uuid4())
    msg.set(json.dumps({"message_id": message_id, **body}))

    return json_response({"status": "accepted", "message_id": message_id}, 202)


def transform_measurement(sensor_type: str, value: float) -> tuple[float, str, bool, str | None]:
    if sensor_type == "temperature":
        fahrenheit = round(value * 1.8 + 32.0, 2)
        if value < -40.0 or value > 50.0:
            return fahrenheit, "F", True, f"Temperature out of normal range: {value} C"
        return fahrenheit, "F", False, None

    if sensor_type == "humidity":
        normalized = round(value, 2)
        if value < 0.0 or value > 100.0:
            return normalized, "%", True, f"Invalid humidity reading: {value}%"
        if value > 90.0:
            return normalized, "%", True, f"High humidity alert: {value}%"
        return normalized, "%", False, None

    if sensor_type == "wind_speed":
        kmh = round(value * 3.6, 2)
        if value < 0.0 or value > 25.0:
            return kmh, "km/h", True, f"Storm wind gust: {value} m/s ({kmh} km/h)"
        return kmh, "km/h", False, None

    raise ValueError(f"Unsupported sensor_type: {sensor_type}")


@app.service_bus_queue_trigger(
    arg_name="msg",
    queue_name="%SERVICEBUS_QUEUE_NAME%",
    connection="ServiceBusConnection",
)
def process_telemetry(msg: func.ServiceBusMessage) -> None:
    data = json.loads(msg.get_body().decode("utf-8"))

    message_id = data["message_id"]
    sensor_id = data["sensor_id"]
    sensor_type = data["sensor_type"]
    raw_value = float(data["value"])
    raw_unit = data["unit"]
    measured_at = datetime.fromisoformat(data["measured_at"].replace("Z", "+00:00"))

    processed_val, processed_unit, is_anomaly, anomaly_reason = transform_measurement(
        sensor_type, raw_value
    )

    entity = {
        "PartitionKey": sensor_id,
        "RowKey": make_reverse_row_key(measured_at, message_id),
        "message_id": message_id,
        "sensor_id": sensor_id,
        "sensor_type": sensor_type,
        "raw_value": raw_value,
        "raw_unit": raw_unit,
        "processed_value": processed_val,
        "processed_unit": processed_unit,
        "is_anomaly": is_anomaly,
        "anomaly_reason": anomaly_reason or "",
        "lat": float(data["location"]["lat"]),
        "lon": float(data["location"]["lon"]),
        "measured_at": measured_at.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
        "processed_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
    }

    table = get_table_client()
    try:
        # Use create_entity instead of upsert to enforce idempotency on message_id
        table.create_entity(entity=entity)
    except ResourceExistsError:
        logging.info("Duplicate message skipped: %s", message_id)
        return

    if is_anomaly:
        logging.warning("Anomaly detected [%s / %s]: %s", sensor_id, message_id, anomaly_reason)
    else:
        logging.info(
            "Processed %s (%s): %s %s -> %s %s",
            sensor_id, message_id, raw_value, raw_unit, processed_val, processed_unit,
        )


@app.route(route="sensors/{sensor_id}/history", methods=["GET"])
def get_sensor_history(req: func.HttpRequest) -> func.HttpResponse:
    sensor_id = req.route_params.get("sensor_id")
    if not sensor_id:
        return json_response({"error": "Missing sensor_id in route"}, 400)

    try:
        limit = max(1, min(500, int(req.params.get("limit", "50"))))
    except ValueError:
        return json_response({"error": "Parameter 'limit' must be an integer"}, 400)

    from_param = req.params.get("from")
    to_param = req.params.get("to")
    try:
        from_dt = datetime.fromisoformat(from_param.replace("Z", "+00:00")) if from_param else None
        to_dt = datetime.fromisoformat(to_param.replace("Z", "+00:00")) if to_param else None
    except ValueError:
        return json_response({"error": "Parameters 'from' and 'to' must be valid ISO 8601 timestamps"}, 400)

    # Escape single quotes for OData filter safety
    safe_sensor_id = sensor_id.replace("'", "''")
    filters = [f"PartitionKey eq '{safe_sensor_id}'"]

    if from_dt:
        from_iso = from_dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
        filters.append(f"measured_at ge '{from_iso}'")
    if to_dt:
        to_iso = to_dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
        filters.append(f"measured_at le '{to_iso}'")

    table = get_table_client()
    items = []
    for ent in table.query_entities(query_filter=" and ".join(filters), results_per_page=limit):
        items.append({
            "message_id": ent["message_id"],
            "sensor_id": ent["sensor_id"],
            "sensor_type": ent["sensor_type"],
            "raw_value": ent["raw_value"],
            "raw_unit": ent["raw_unit"],
            "processed_value": ent["processed_value"],
            "processed_unit": ent["processed_unit"],
            "is_anomaly": bool(ent["is_anomaly"]),
            "anomaly_reason": ent["anomaly_reason"] or None,
            "location": {"lat": ent["lat"], "lon": ent["lon"]},
            "measured_at": ent["measured_at"],
        })
        if len(items) >= limit:
            break

    return json_response({"sensor_id": sensor_id, "count": len(items), "items": items}, 200)
