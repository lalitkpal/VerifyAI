"""Read execute_tool spans from one OTLP JSON trace."""
import json


def decode_value(value):
    if not isinstance(value, dict) or len(value) != 1:
        raise ValueError
    kind, data = next(iter(value.items()))
    if kind == "kvlistValue":
        return attributes(data.get("values", []))
    if kind == "arrayValue":
        return [decode_value(item) for item in data.get("values", [])]
    if kind == "intValue" and type(data) in (str, int):
        return int(data)
    if kind == "boolValue" and type(data) is bool:
        return data
    if kind in ("stringValue", "bytesValue") and isinstance(data, str):
        return data
    if kind == "doubleValue" and type(data) in (float, int):
        return float(data)
    raise ValueError


def attributes(entries):
    result = {}
    for item in entries:
        key, value = item["key"], item["value"]
        if key in result or len(value) != 1:
            raise ValueError("Invalid attribute")
        result[key] = decode_value(value)
    return result


def import_trace(payload):
    spans = set()
    trace_ids = set()
    attempts = []
    try:
        for resource in payload["resourceSpans"]:
            for scope in resource["scopeSpans"]:
                for span in scope["spans"]:
                    trace_ids.add(span["traceId"])
                    sid = span["spanId"]
                    if not sid or sid in spans or len(trace_ids) != 1 or not span["traceId"]:
                        raise ValueError
                    spans.add(sid)
                    attrs = attributes(span.get("attributes", []))
                    if attrs.get("gen_ai.operation.name") != "execute_tool":
                        continue
                    start = int(span["startTimeUnixNano"])
                    end = int(span["endTimeUnixNano"])
                    code = span.get("status", {}).get("code", 0)
                    if start < 0 or end < start or code not in (0, 1, 2):
                        raise ValueError
                    args = attrs.get("gen_ai.tool.call.arguments", {})
                    if isinstance(args, str):
                        args = json.loads(args)
                    attempts.append((start, end, dict(
                        call_id=attrs.get("gen_ai.tool.call.id", sid),
                        agent=attrs.get("gen_ai.agent.name"),
                        tool=attrs["gen_ai.tool.name"], arguments=args,
                        status="error" if code == 2 or "error.type" in attrs else "success",
                    )))
        attempts.sort(key=lambda item: item[0])
        if not attempts:
            raise ValueError
        return [a[2] for a in attempts], (max(a[1] for a in attempts) - attempts[0][0]) / 1e6
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError, RecursionError):
        raise ValueError("Expected one OTLP JSON trace with valid execute_tool spans") from None
