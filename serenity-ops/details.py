"""Extract fixed diagnostic signals from linked HTML cards without following URLs."""
import json
import re
from urllib.parse import unquote

from lxml import html
from diagnosis import response_signals

CALL = re.compile(r"\b(GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS)\s+\S+\s*(?:→|->)\s*HTTP\s+([1-5]\d\d)\b", re.I)


def signals(card, status):
    text = " ".join(" ".join(card.xpath(
        ".//text()[not(ancestor::details or ancestor::pre or ancestor::script or ancestor::style)]"
    )).split())
    pair = re.search(r"\bExpected\s*:?\s*HTTP\s+([1-5]\d\d)\s+Actual\s*:?\s*HTTP\s+([1-5]\d\d)", text, re.I)
    called = re.search(r"API Called\s*:\s*", text, re.I)
    primary = CALL.match(text, called.end()) if called else None
    if any(int(value) != status for value in
           [m[2] for m in (pair, primary) if m] if status is not None):
        return {"diagnostics": {"status_conflict": True}}
    trail = re.split(r"API Call Trail\s*:", text, flags=re.I)
    calls = CALL.findall(trail[1].split("Java Code Frame")[0]) if len(trail) > 1 else []
    steps = re.findall(r"(✅|❌|✔|✖|❎)\s*️?\s*Step\s*#(\d{1,5})\b", text, re.I)
    evidence = {
        "steps": [{"number": int(n), "passed": flag in ("✅", "✔")} for flag, n in steps[:50]],
        "calls": [{"method": m.upper(), "status": int(s)} for m, s in calls[:50]],
        "java_frame_count": len(re.findall(r"\.java:\d+\)", text)),
        "response_format": "unknown",
    }
    for box in card.xpath(".//details[summary]"):
        if "actual api response" not in box.find("summary").text_content().lower():
            continue
        body = " ".join(box.xpath(".//pre//text()")).strip()
        evidence["response_signals"] = sorted(response_signals(body))
        if re.match(r"<(?:!doctype html|html|head|body|h1)\b", body, re.I):
            evidence["response_format"] = "html"
        elif body.startswith(("{", "[")):
            try:
                json.loads(body)
            except (ValueError, RecursionError):
                continue
            evidence["response_format"] = "json"
        break
    if re.search(r"JSON\s*path\b.*?(?:mismatch|doesn.t match)", text, re.I):
        evidence["assertion"] = "json_path"
        if re.search(r"\bActual\s*:?\s*-(?=\s|$)", text, re.I):
            evidence["value_shape"] = "dash"
    elif pair:
        evidence["assertion"] = "http_status"
    return dict(expected=pair[1] if pair else None,
                api_method=primary[1] if primary else None,
                api_status_code=primary[2] if primary else pair[2] if pair else None,
                diagnostics=evidence)


def overview(text, code):
    doc = html.fromstring(text)
    targets = {}
    for element in doc.xpath("//*[@id]"):
        key = element.get("id")
        targets[key] = element if key not in targets else None
    for table in doc.xpath("//table"):
        rows = iter(table.xpath("./tr|./thead/tr|./tbody/tr"))
        headers = [c.text_content().strip().lower() for c in next(rows, [])]
        if not {"test case", "http", "what went wrong"} <= set(headers):
            continue
        for row in rows:
            cells = dict(zip(headers, row.xpath("./td|./th"), strict=True))
            test = cells["test case"]
            status = code(cells["http"].text_content())
            item = dict(title=test.text_content().strip(), result="FINDING", actual=status)
            links = test.xpath(".//a[starts-with(@href,'#')]/@href")
            target = targets.get(unquote(links[0][1:])) if len(links) == 1 else None
            if target is not None:
                for card in [target, *target.iterancestors()]:
                    if card.tag in ("body", "html"):
                        break
                    labels = card.xpath(".//text()[contains(.,'API Called')]")
                    if len(labels) == 1:
                        item.update(signals(card, status))
                        break
                    if labels:
                        break
            yield item
        return
    raise ValueError("Missing triage overview")
