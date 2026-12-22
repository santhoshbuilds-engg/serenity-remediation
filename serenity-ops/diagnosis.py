"""Rule-based hypotheses. Never return arbitrary strings from a report."""
import json
import re


def response_signals(body):
    if isinstance(body, str):
        if re.match(r"\s*<(?:!doctype html|html|body|h1)\b", body, re.I):
            return {"html_response"}
        try:
            body = json.loads(body)
        except (ValueError, RecursionError):
            return set()
    if not isinstance(body, dict):
        return set()
    message = " ".join(str(body.get(k, ""))[:2048] for k in ("error", "errorMessage", "message"))
    flags = set()
    if re.search(r"invalid user(?:id)?\b|identity unavailable|unknown account", message, re.I):
        flags.add("identity_rejected")
    if re.search(r"does not belong to|invalid reference|unknown voucher", message, re.I):
        flags.add("reference_mismatch")
    return flags


def diagnose(row, item, detail, conflict):
    status, expected = item["actual"], item["expected"]
    evidence = []
    if status:
        evidence.append(f"http_{status}")
    if expected:
        evidence.append(f"expected_http_{expected}")

    def result(hypothesis, strength, check, *signals):
        return dict(hypothesis=hypothesis, evidence_strength=strength,
                    evidence=evidence + list(signals), next_check=check)

    if conflict or detail.get("status_conflict"):
        return result("unknown", "conflicting", "Confirm which request the assertion targets.",
                      "inconsistent_status")
    flags = set(detail.get("response_signals", []))
    for field in ("api_response_snippet", "api_response", "response_body"):
        flags.update(response_signals(row.get(field)))
    error = str(row.get("error_type") or row.get("exception") or "")[:2048].lower()
    message = str(row.get("error_message") or row.get("message") or "")[:4096].lower()
    field_failed = detail.get("assertion") == "json_path" or bool(
        re.search(r"json\s*path\b.*?(?:mismatch|doesn.t match)", message))
    if field_failed and status and 200 <= status < 300:
        return result("response_contract", "supported",
                      "Compare the field with the approved contract and fixture before changing the test.",
                      "json_path_mismatch")
    if status and status != expected:
        if status == 401 and "identity_rejected" in flags:
            return result("test_identity", "supported",
                          "Verify the selected test identity in the target environment.", "identity_rejected")
        if status in (400, 422) and "reference_mismatch" in flags:
            return result("test_data_relationship", "supported",
                          "Check related fixture values against current reference data.", "reference_mismatch")
        if status == 403 and "html_response" in flags:
            return result("access_denied", "supported",
                          "Compare gateway and application logs to locate the denial.", "html_response")
        if status >= 400:
            return result("unknown", "limited",
                          "Check the response and correlated service logs before assigning a cause.")
    if "nosuchelementexception" in error or "staleelementreferenceexception" in error:
        return result("ui_automation", "limited",
                      "Compare the locator and wait condition with the rendered page.", "element_lookup")
    if not status and any(x in error for x in ("unknownhostexception", "connectexception", "gaierror")):
        return result("connectivity", "limited",
                      "Check endpoint configuration, DNS and reachability from the test worker.",
                      "connection_exception")
    return result("unknown", "insufficient", "Inspect the failed step and its matching request locally.")
