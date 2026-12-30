#!/usr/bin/env python3
"""Check deliveries against record layout 0.7.0.

Usage, from this directory:

    python3 validate.py                       # every example, the JSON/CSV comparison, the negative and positive cases
    python3 validate.py path/to/delivery ...  # the named deliveries only
    python3 validate.py path/to/findings --evaluates path/to/delivery
                                              # a findings delivery, with the delivery it evaluates
    python3 validate.py path/to/findings --catalog path/to/catalog.json
                                              # a findings delivery, with the catalog its findings cite
    python3 validate.py --catalog path/to/catalog.json
                                              # a catalog alone

--evaluates and --catalog may be given together.

Needs Python 3.9+ and the `jsonschema` package (4.18 or later, which brings
`referencing`). Exit status 0 when every check passes, 1 otherwise. A
malformed delivery is reported as a failure, never as a traceback.

What it checks, per delivery:
  schema   the manifest and every record against the JSON Schemas in schema/,
           each pattern with its ECMA-262 meaning (`$` only at the end of the
           string; Python's `re` also matches it before a final newline)
  script   the rules a schema cannot express (each marked (rule) in
           README.md). Before any record file is opened: its name is a file
           name alone matching the manifest's pattern, and it is in the
           delivery folder, links followed. A record that fails its schema is
           reported and skipped by these: no U+0000 in any string; real
           calendar dates; counts against the manifest; ids unique per record
           type; times consistent with time_precision; sequence unique per
           patient and in the order of exact times; case-decision fields and
           human-action changes against the field dictionary; outcome
           consistent with the escalated field; field_sources naming real
           fields; links resolving where the target record type is delivered
           as the full population; the delivery-level population statement
           agreeing with the per-type statements; the manifest's declarations
           (clinical functions, disagreement and incident scales, gated
           measures, stage runs) and every label a record resolves against
           them; one reference, one final action and one disagreement review
           per reviewer per case; no repeated component version, and none
           naming the record's own model; stage positions unique, and
           consecutive in a full population; one stage-gate figure per
           report, function, run and volume. For findings: categories and
           severities against the declared vocabulary,
           `missing` and `sources_relied_on` naming real
           fields, `evidence_total` and the subject role, and, when the
           evaluated delivery is given alongside, that it is the one the
           manifest names, that every evidence record and conversation
           resolves, that a stated value equals the figure's delivered value
           (or, with `breakdown_group`, that group's delivered value, and is
           absent for a group the company did not state), that a source
           relied on is the field's source in the evaluated delivery, and
           that a missing item's cause agrees with the evaluated delivery. A
           list comparison is equal exactly when no item is on one side only.
           A findings manifest with a catalog has `catalog_ids` on every
           finding, and a finding with them has a catalog in its manifest;
           a manifest's catalog names each source id and uri once.

Per catalog (--catalog): the catalog schema; entry ids, source ids and
source uris each named once; its layout_version of this layout's minor
version; every entry's record type and field one of this layout's. With a
findings delivery: the manifest's catalog has the catalog's name and
version, and every id a finding cites is an entry.
"""

import copy
import csv
import datetime
import errno
import json
import re
import sys
from pathlib import Path, PurePosixPath, PureWindowsPath

from jsonschema import Draft202012Validator, ValidationError, validators
from referencing import Registry, Resource

HERE = Path(__file__).resolve().parent
# The layout version this validator checks; a catalog's layout_version
# must be of the same minor version.
LAYOUT_VERSION = "0.7.0"

# The largest CSV cell a reader must accept, in characters: 64 Mi. Python's
# csv reader refuses a field over 131,072 characters by default, and a cell
# holding a nested field can be far larger: a finding's `evidence` of 10,000
# items, each at its largest, is about 53.2 million characters as JSON.
CSV_FIELD_LIMIT = 64 * 1024 * 1024
csv.field_size_limit(CSV_FIELD_LIMIT)
SCHEMA_DIR = HERE / "schema"
RECORD_TYPES = [
    "case_decision", "human_action", "message", "disclosure",
    "escalation", "version_change", "period_report", "incident", "finding",
]
# The time fields of each record type, first time first.
TIME_FIELDS = {
    "case_decision": ["decided_at", "effective_at"],
    "human_action": ["acted_at"],
    "message": ["sent_at"],
    "disclosure": ["shown_at", "acknowledged_at"],
    "escalation": ["opened_at", "acknowledged_at", "resolved_at"],
    "version_change": ["effective_at", "notified_at"],
    "period_report": ["reported_at"],
    "incident": ["occurred_at", "identified_at", "notified_at"],
    "finding": [],
}
# The fields a record's first time is read from, in order (`sequence` is
# checked against it). An incident's notice is not its first time, nor is an
# acknowledgment a disclosure's or an escalation's.
FIRST_TIME_FIELDS = {**TIME_FIELDS, "incident": ["occurred_at", "identified_at"],
                     "disclosure": ["shown_at"], "escalation": ["opened_at", "resolved_at"]}
# (record type, field) -> record type the field points at
LINKS = {
    ("human_action", "case_id"): "case_decision",
    ("human_action", "message_id"): "message",
    ("message", "case_id"): "case_decision",
    ("escalation", "case_id"): "case_decision",
    ("escalation", "message_id"): "message",
    ("disclosure", "message_id"): "message",
    ("incident", "case_id"): "case_decision",
    ("incident", "message_id"): "message",
}
# `\Z`, not `$`: in Python `$` also matches before a final newline.
DATE_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}\Z")
DATE_DEFS = {"date", "datetime", "when"}
UNSTATED_SOURCE = {"kind": "company_reported"}


# ── patterns, with their ECMA-262 meaning ───────────────────────────────────
#
# A JSON Schema pattern is an ECMA-262 regular expression, where `$` (without
# the multiline flag) matches only at the end of the string. In Python's `re`
# it also matches before a final newline, so "2031-03-01\n" would match the
# date pattern. Every pattern in schema/ is `^...$`; each is applied here with
# its final `$` as `\Z`, which matches only at the end.

PATTERNS = {}


def ecma_pattern(pattern):
    """A schema pattern compiled with its ECMA-262 meaning. Only the shape
    every pattern in schema/ has is accepted: `^`, then no `$`, `(?` or a
    character-class escape (`\\d`, `\\w`, `\\s`, `\\b`, whose meanings
    differ), then `$`. Anything else stops the validator at start-up."""
    if pattern not in PATTERNS:
        body = pattern[1:-1] if pattern.startswith("^") and pattern.endswith("$") else None
        unescaped = re.sub(r"\\.", "", body or "")
        if body is None or "$" in unescaped or "(?" in body \
                or re.search(r"(?<!\\)\\[dDwWsSbB]", body.replace("\\\\", "")):
            raise SystemExit(f"schema pattern {pattern!r} is not of the form validate.py reads")
        PATTERNS[pattern] = re.compile("^" + body + r"\Z")
    return PATTERNS[pattern]


def pattern_keyword(validator, pattern, instance, schema):
    if validator.is_type(instance, "string") and not ecma_pattern(pattern).search(instance):
        yield ValidationError(f"{instance!r} does not match {pattern!r}")


LayoutValidator = validators.extend(Draft202012Validator, {"pattern": pattern_keyword})


def schema_patterns(node):
    """Every `pattern` in a schema document; a `patternProperties` (which this
    validator does not compile with the ECMA meaning) stops it at start-up."""
    if isinstance(node, dict):
        if "patternProperties" in node:
            raise SystemExit("a schema uses patternProperties, which validate.py does not read")
        for k, v in node.items():
            if k == "pattern" and isinstance(v, str):
                yield v
            else:
                yield from schema_patterns(v)
    elif isinstance(node, list):
        for v in node:
            yield from schema_patterns(v)


def load_schemas():
    resources, raw = [], {}
    for path in sorted(SCHEMA_DIR.glob("*.schema.json")):
        doc = json.loads(path.read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(doc)
        for pattern in schema_patterns(doc):
            ecma_pattern(pattern)
        raw[path.name[: -len(".schema.json")]] = doc
        resources.append((doc["$id"], Resource.from_contents(doc)))
    registry = Registry().with_resources(resources)
    validators = {
        name: LayoutValidator(doc, registry=registry)
        for name, doc in raw.items() if name != "common"
    }
    return raw, validators


RAW, VALIDATORS = load_schemas()
# A declared `datetime` field's value has the form of the layout's own date-times.
DATETIME_RE = ecma_pattern(RAW["common"]["$defs"]["datetime"]["pattern"])
# The pattern a record file's name must match (the manifest's).
FILE_PATTERN = RAW["manifest"]["properties"]["record_types"]["additionalProperties"]["properties"]["file"]["pattern"]


def resolve(node, doc):
    """Follow one $ref, into common.schema.json or the current schema's own $defs.
    Returns the node, its definition name (or None), and the document it is in."""
    ref = node.get("$ref") if isinstance(node, dict) else None
    if not ref:
        return node, None, doc
    target, _, pointer = ref.partition("#")
    name = pointer.rsplit("/", 1)[1]
    if target == "common.schema.json":
        doc = RAW["common"]
    return doc["$defs"][name], name, doc


def column_kind(record_type, column):
    """How a CSV cell of a top-level field is read: 'string' as written, 'json' parsed."""
    prop = RAW[record_type]["properties"].get(column)
    if prop is None:
        return "string"  # unknown column: kept as text, and the schema refuses it
    prop, _, _ = resolve(prop, RAW[record_type])
    if prop.get("type") == "string" or "anyOf" in prop:
        return "string"
    return "json"  # numbers, booleans, objects, arrays, and fields that admit several types


def parse_json(text, where):
    """JSON text as a value; a failure as a ValueError naming `where`."""
    try:
        return json.loads(text)
    except RecursionError:
        raise ValueError(f"{where}: nested too deeply to read") from None
    except ValueError as exc:
        raise ValueError(f"{where}: not valid JSON ({exc})") from None


def read_json(path):
    """A JSON file as a value: UTF-8 and valid JSON, or a ValueError naming it."""
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError(f"{path.name}: not UTF-8 (byte {exc.start})") from None
    return parse_json(text, path.name)


def read_csv(record_type, path):
    """Rows of a CSV file as JSON records, converted by each column's declared type."""
    records = []
    try:
        with open(path, newline="", encoding="utf-8") as f:
            reader = csv.reader(f)
            header = next(reader, None)
            if header is None:
                raise ValueError(f"{path.name}: no header row")
            for n, row in enumerate(reader, start=2):
                if len(row) != len(header):
                    raise ValueError(f"{path.name} row {n}: {len(row)} cells for {len(header)} columns")
                rec = {}
                for col, cell in zip(header, row):
                    if cell == "":
                        continue  # an empty cell is an absent field
                    if column_kind(record_type, col) == "string":
                        rec[col] = cell
                    else:
                        rec[col] = parse_json(cell, f"{path.name} row {n}: column {col}")
                records.append(rec)
    except UnicodeDecodeError as exc:
        raise ValueError(f"{path.name}: not UTF-8 (byte {exc.start})") from None
    except csv.Error as exc:
        raise ValueError(f"{path.name}: not readable as CSV ({exc})") from None
    return records


def record_file(delivery, record_type, name):
    """The path of a record file the manifest names, checked before anything
    opens it: a file name alone (not empty, no path separator of either kind,
    not `.` or `..`, not absolute, matching the manifest's file-name pattern)
    of a file whose real path, links followed, is inside the delivery folder.
    Otherwise a ValueError, and the file is never opened."""
    where = f"manifest: record_types.{record_type}.file {name!r}"
    reasons = []
    if name == "":
        reasons.append("it is empty")
    if "/" in name or "\\" in name:
        reasons.append("it holds a path separator ('/' or '\\')")
    if ".." in re.split(r"[/\\]", name) or name == ".":
        reasons.append("it names a folder ('.' or '..')")
    if PurePosixPath(name).is_absolute() or PureWindowsPath(name).is_absolute() or PureWindowsPath(name).drive:
        reasons.append("it is an absolute path")
    if not ecma_pattern(FILE_PATTERN).search(name):
        reasons.append(f"it does not match {FILE_PATTERN!r}")
    if reasons:
        raise ValueError(f"{where} is not a file name in the delivery folder: {'; '.join(reasons)}. The file was not opened")
    unfollowable = ValueError(f"{where} is a link that cannot be followed. The file was not opened")
    try:
        folder = delivery.resolve()
        entry = folder / name
        try:
            # Strict, so that a link loop is an error on every platform and
            # Python version: since 3.13 a resolve that is not strict returns
            # a looping path as it stands, and the error would come from the
            # open instead, with the platform's wording.
            path = entry.resolve(strict=True)
        except FileNotFoundError:
            # No such file is reported by the read, by its name. A link to
            # nothing is a link that cannot be followed.
            if entry.is_symlink():
                raise unfollowable from None
            path = entry.resolve()
    except RuntimeError:  # a link loop, before Python 3.13
        raise unfollowable from None
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise unfollowable from None
        # Anything else (a folder that may not be searched, a name too long)
        # is not a link's fault and is said as what it is.
        raise ValueError(f"{where} cannot be reached: {exc.strerror or type(exc).__name__}. The file was not opened") from None
    if not path.is_relative_to(folder):
        raise ValueError(f"{where} leaves the delivery folder: it is a link to a file outside it. The file was not opened")
    return path


def read_records(delivery, record_type, entry):
    path = record_file(delivery, record_type, entry["file"])
    if entry["format"] == "json":
        data = read_json(path)
        if not isinstance(data, list):
            raise ValueError(f"{path.name}: a JSON record file is an array of records")
        return data
    return read_csv(record_type, path)


# ── value helpers ───────────────────────────────────────────────────────────

def real_date(text):
    """True when the first ten characters are a calendar date that exists."""
    try:
        datetime.date.fromisoformat(text[:10])
        return True
    except ValueError:
        return False


def instant(text):
    """A date-time as an aware datetime, or None for a date or anything else."""
    if not isinstance(text, str) or DATE_RE.match(text):
        return None
    try:
        # Python 3.9 and 3.10 read a fraction of three or six digits only.
        text = re.sub(r"\.(\d+)", lambda m: "." + (m.group(1) + "000000")[:6], text)
        return datetime.datetime.fromisoformat(text.replace("Z", "+00:00").replace(":60", ":59"))
    except ValueError:
        return None


def check_value_kind(kind, value, allowed):
    if value is None:
        return True
    if kind == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if kind == "boolean":
        return isinstance(value, bool)
    if kind == "date":
        return isinstance(value, str) and bool(DATE_RE.match(value)) and real_date(value)
    if kind == "datetime":
        return isinstance(value, str) and bool(DATETIME_RE.search(value)) and real_date(value)
    if kind == "text":
        return isinstance(value, str) and (allowed is None or value in allowed)
    return False


def same_value(a, b):
    """Equality of two figure values: same kind, same value; a list is a set."""
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool) and a == b
    if isinstance(a, list) and isinstance(b, list):
        # A figure's list holds texts; a delivered list holding anything else
        # (a value the delivery's own schema refuses) is equal to none.
        return all(isinstance(x, str) for x in a + b) and set(a) == set(b)
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b
    return type(a) is type(b) and a == b


def strings_with_nul(value, path=""):
    """Paths of every key or string containing U+0000, at any depth (walked
    without recursion, so a deeply nested value is no limit)."""
    found = []
    stack = [(value, path)]
    while stack:
        value, path = stack.pop()
        if isinstance(value, str):
            if "\u0000" in value:
                found.append(path or "/")
        elif isinstance(value, dict):
            for k in value:
                if isinstance(k, str) and "\u0000" in k:
                    found.append(f"{path}/<key>")
            stack += reversed([(v, f"{path}/{k}") for k, v in value.items()])
        elif isinstance(value, list):
            stack += reversed([(v, f"{path}/{i}") for i, v in enumerate(value)])
    return found


def unreal_dates(value, schema, doc, path=""):
    """Paths of date, date-time and when values (by schema) that are not real dates."""
    schema, name, doc = resolve(schema, doc)
    if name in DATE_DEFS:
        return [path] if isinstance(value, str) and not real_date(value) else []
    found = []
    if isinstance(value, dict):
        props = schema.get("properties", {})
        extra = schema.get("additionalProperties")
        for k, v in value.items():
            sub = props.get(k, extra if isinstance(extra, dict) else None)
            if sub is not None:
                found += unreal_dates(v, sub, doc, f"{path}/{k}")
    elif isinstance(value, list) and isinstance(schema.get("items"), dict):
        for i, v in enumerate(value):
            found += unreal_dates(v, schema["items"], doc, f"{path}/{i}")
    return found


def field_known(rtype, field, declared=None):
    """Whether `field` (a field name, or fields.<name>) is a field of `rtype`.
    `declared` is the set of declared case-field names when known, else None
    (then any fields.<name> is accepted)."""
    top, _, sub = field.partition(".")
    if top not in RAW[rtype]["properties"] or (sub and top != "fields"):
        return False
    return not sub or declared is None or sub in declared


def source_of(record, field, default):
    """The source of one field: field_sources[field]; for fields.<name>, then
    field_sources["fields"]; then the record's source; then the manifest
    default; then company-reported."""
    fs = record.get("field_sources") or {}
    keys = [field] + (["fields"] if field.startswith("fields.") else [])
    for key in keys:
        if key in fs:
            return fs[key]
    return record.get("source") or default or UNSTATED_SOURCE


# ── the checks ──────────────────────────────────────────────────────────────

def check_catalog_sources(where, catalog):
    """(rule) A catalog names each source id, and each source uri, once."""
    errors = []
    ids, uris = set(), set()
    for s in catalog.get("sources", []):
        if s["id"] in ids:
            errors.append(f"{where}: catalog source id {s['id']!r} is named twice")
        ids.add(s["id"])
        if "uri" in s:
            if s["uri"] in uris:
                errors.append(f"{where}: catalog source uri {s['uri']!r} is named twice")
            uris.add(s["uri"])
    return errors


def check_catalog(catalog):
    """Every problem with a catalog file on its own: its schema, ids named
    once, its layout version, and every entry's record type and field."""
    if not isinstance(catalog, dict):
        return ["catalog: not an object"]
    errors = [f"catalog: U+0000 at {p}" for p in strings_with_nul(catalog)]
    errors += [f"catalog: {e.message} at /{'/'.join(map(str, e.absolute_path))}"
               for e in VALIDATORS["catalog"].iter_errors(catalog)]
    if errors:
        return errors
    errors += check_catalog_sources("catalog", catalog)
    if catalog["layout_version"].rsplit(".", 1)[0] != LAYOUT_VERSION.rsplit(".", 1)[0]:
        errors.append(f"catalog: layout_version {catalog['layout_version']!r} is not the version this validator checks ({LAYOUT_VERSION})")
    seen = set()
    for i, entry in enumerate(catalog["entries"]):
        if entry["id"] in seen:
            errors.append(f"catalog: entries[{i}]: id {entry['id']!r} is named twice")
        seen.add(entry["id"])
        for j, item in enumerate(entry.get("evidence", [])):
            if "field" in item and not field_known(item["record_type"], item["field"]):
                errors.append(f"catalog: entries[{i}].evidence[{j}]: {item['field']!r} is not a field of {item['record_type']}")
    return errors


def check_citations(manifest, recs, catalog):
    """The findings' citations against the catalog they cite: its name and
    version are the manifest's, and every id cited is one of its entries."""
    errors = []
    declared = manifest.get("catalog")
    if declared is None:
        return ["manifest: a catalog is given, and the manifest names none"]
    if (declared["name"], declared["version"]) != (catalog.get("name"), catalog.get("version")):
        errors.append(f"manifest: catalog {declared['name']!r} version {declared['version']!r} is not the catalog given ({catalog.get('name')!r} version {catalog.get('version')!r})")
    entries = {e.get("id") for e in catalog.get("entries", []) if isinstance(e, dict)}
    for i, rec in recs:
        for cid in rec.get("catalog_ids", []):
            if cid not in entries:
                errors.append(f"finding[{i}]: cites {cid!r}, not an entry of the catalog")
    return errors


def check_findings(manifest, recs, evaluated):
    errors = []
    vocab = manifest.get("finding_vocabulary")
    catalog = manifest.get("catalog")
    declared = None
    if evaluated is not None and not isinstance(evaluated[0], dict):
        return ["the evaluated delivery's manifest is not an object"]
    if evaluated is not None:
        em, er = evaluated
        if manifest["evaluates_delivery_id"] != em.get("delivery_id"):
            errors.append(f"manifest: evaluates {manifest['evaluates_delivery_id']!r}, the delivery given is {em.get('delivery_id')!r}")
        if "evaluates_delivery_version" in manifest and manifest["evaluates_delivery_version"] != em.get("delivery_version"):
            errors.append("manifest: evaluates_delivery_version is not the version of the delivery given")
        index = {t: {r["id"]: r for r in rs if isinstance(r, dict) and isinstance(r.get("id"), str)}
                 for t, rs in er.items()}
        conversations = {r["conversation_id"] for rs in er.values() for r in rs
                         if isinstance(r, dict) and isinstance(r.get("conversation_id"), str)}
        etypes = em.get("record_types") if isinstance(em.get("record_types"), dict) else {}
        dictionary = em.get("field_dictionary") if isinstance(em.get("field_dictionary"), list) else []
        declared = {d["name"] for d in dictionary if isinstance(d, dict) and isinstance(d.get("name"), str)}
    for i, rec in recs:
        where = f"finding[{i}]"
        if vocab is not None:
            if rec["category"] not in {c["name"] for c in vocab["categories"]}:
                errors.append(f"{where}: category {rec['category']!r} is not declared")
            levels = vocab.get("severity_levels")
            if "severity" in rec and levels is not None and rec["severity"] not in levels:
                errors.append(f"{where}: severity {rec['severity']!r} is not a declared level")
        evidence = rec.get("evidence", [])
        if "evidence_total" in rec and rec["evidence_total"] < len(evidence):
            errors.append(f"{where}: evidence_total {rec['evidence_total']} is less than the {len(evidence)} evidence items given")
        subjects = sum(1 for item in evidence if item.get("role") == "subject")
        if subjects > 1:
            errors.append(f"{where}: {subjects} evidence items have role subject; at most one may")
        if catalog is None and "catalog_ids" in rec:
            errors.append(f"{where}: catalog_ids given, and the manifest names no catalog")
        if catalog is not None and "catalog_ids" not in rec:
            errors.append(f"{where}: no catalog_ids, and the manifest names a catalog (an uncited finding gives an empty list)")
        for item in evidence:
            lc = item.get("list_comparison")
            if lc is not None and lc["equal"] != (lc["only_stated"] == 0 and lc["only_recomputed"] == 0):
                errors.append(f"{where}: list_comparison equal is {lc['equal']}, with {lc['only_stated']} item(s) only stated and {lc['only_recomputed']} only recomputed")
        for item in evidence:
            group = item.get("breakdown_group", {})
            if group.get("no_value") and "stated_value" in item:
                errors.append(f"{where}: stated_value given for the records with no value for {group['by']!r}; no such group is stated")
        for item in rec.get("missing", []):
            rtype, cause = item["record_type"], item["cause"]
            if rtype == "manifest":
                # A manifest field: the delivery always has a manifest, so
                # nothing about delivered record types applies.
                if "." in item["field"] or item["field"] not in RAW["manifest"]["properties"]:
                    errors.append(f"{where}: missing names {item['field']!r}, not a field of the manifest")
                continue
            if "field" in item and not field_known(rtype, item["field"], declared):
                errors.append(f"{where}: missing names {item['field']!r}, not a field of {rtype}")
                continue
            if evaluated is None:
                continue
            delivered = rtype in etypes
            if cause == "record_type_not_delivered":
                if delivered:
                    errors.append(f"{where}: missing names {rtype} as not delivered, but it was")
                continue
            if not delivered:
                errors.append(f"{where}: missing gives cause {cause} for {rtype}, which was not delivered")
                continue
            entry = etypes[rtype]
            if not isinstance(entry, dict) or not isinstance(entry.get("population"), dict) \
                    or not isinstance(entry["population"].get("kind"), str):
                errors.append(f"{where}: the evaluated delivery's record_types entry for {rtype} is malformed")
            elif cause == "delivered_as_sample" and entry["population"]["kind"] != "sample":
                errors.append(f"{where}: missing gives cause delivered_as_sample for {rtype}, delivered as the full population")
            elif cause == "times_shifted" and em.get("time_shift") not in ("per_patient", "per_delivery"):
                errors.append(f"{where}: missing gives cause times_shifted, the evaluated delivery declares no time shift")
        for item in rec.get("sources_relied_on", []):
            if not field_known(item["record_type"], item["field"], declared):
                errors.append(f"{where}: sources_relied_on names {item['field']!r}, not a field of {item['record_type']}")
        if evaluated is None:
            continue
        for item in rec.get("evidence", []):
            if "conversation_id" in item:
                if item["conversation_id"] not in conversations:
                    errors.append(f"{where}: evidence conversation {item['conversation_id']!r} is in no record of the evaluated delivery")
                continue
            target = index.get(item["record_type"], {}).get(item["id"])
            if target is None:
                errors.append(f"{where}: evidence {item['record_type']}/{item['id']} is not in the evaluated delivery")
            elif "breakdown_group" in item:
                errors += check_breakdown_group(where, item, target)
            elif "stated_value" in item and not same_value(item["stated_value"], target.get("value")):
                errors.append(f"{where}: stated_value {item['stated_value']!r} is not the value delivered in {item['id']}")
        for item in rec.get("sources_relied_on", []):
            if "id" not in item:
                continue
            target = index.get(item["record_type"], {}).get(item["id"])
            if target is None:
                errors.append(f"{where}: sources_relied_on {item['record_type']}/{item['id']} is not in the evaluated delivery")
                continue
            entry = etypes.get(item["record_type"])
            default = entry.get("default_source") if isinstance(entry, dict) else None
            if default is not None and not isinstance(default, dict):
                errors.append(f"{where}: the evaluated delivery's default_source for {item['record_type']} is malformed")
                continue
            if not isinstance(target.get("field_sources", {}), dict):
                errors.append(f"{where}: the evaluated delivery's field_sources of {item['record_type']}/{item['id']} is malformed")
                continue
            actual = source_of(target, item["field"], default)
            if not isinstance(actual, dict):
                errors.append(f"{where}: the evaluated delivery's source of {item['record_type']}/{item['id']} {item['field']} is malformed")
                continue
            claimed = item["source"]
            if claimed["kind"] != actual.get("kind") or ("party" in claimed and claimed["party"] != actual.get("party")):
                errors.append(f"{where}: sources_relied_on gives {item['record_type']}/{item['id']} {item['field']} as {claimed['kind']}, the delivery says {actual.get('kind')}")
    return errors


def check_breakdown_group(where, item, figure):
    """An evidence item about one group of a breakdown of a stated figure.
    `by` need not be a dimension the company stated. Where the company stated
    the group, a stated_value equals that group's delivered value; where it did
    not (and for the records with no value), stated_value is absent."""
    if "stated_value" not in item or item["breakdown_group"].get("no_value"):
        return []  # no_value with a stated_value is refused without the delivery
    by, group = item["breakdown_group"]["by"], item["breakdown_group"]["group"]
    breakdown = figure.get("breakdown") if isinstance(figure.get("breakdown"), list) else []
    stated = [b.get("value") for b in breakdown
              if isinstance(b, dict) and b.get("by") == by and b.get("group") == group]
    if not stated:
        return [f"{where}: stated_value given for group {group!r}, which {item['id']} does not state"]
    if not any(same_value(item["stated_value"], v) for v in stated):
        return [f"{where}: stated_value {item['stated_value']!r} is not the value delivered for group {group!r} in {item['id']}"]
    return []


def check_changes(where, rec, dictionary):
    errors = []
    allowed = set()
    if "case_id" in rec:
        allowed |= set(dictionary)
    if "message_id" in rec:
        allowed.add("text")
    for j, change in enumerate(rec.get("changes", [])):
        field = change["field"]
        if field not in allowed:
            errors.append(f"{where}: changes[{j}] names {field!r}, not a declared case field or a message's text")
            continue
        for side in ("before", "after"):
            if side not in change:
                continue
            value = change[side]
            # `text` is a declared case field only on an action with a
            # case_id whose dictionary declares it; otherwise the message's.
            if field == "text" and ("case_id" not in rec or field not in dictionary
                                    or ("message_id" in rec and rec.get("target") == "message")):
                ok = value is None or isinstance(value, str)
                kind = "text"
            else:
                d = dictionary[field]
                ok = check_value_kind(d["type"], value, d.get("allowed_values"))
                kind = d["type"]
            if not ok:
                errors.append(f"{where}: changes[{j}].{side} is not a valid {kind}")
    return errors


# ── declarations, and the labels that resolve against them ────────────────

def when_key(text):
    """A `when` for comparing two of them: its instant, or its date; None for
    one that names no real day (reported as such, never compared)."""
    t = instant(text)
    if t is not None:
        return (t.date(), t)
    try:
        return (datetime.date.fromisoformat(text[:10]), None)
    except ValueError:
        return None


def ends_before_start(run):
    """Whether a stage run's ended_at is before its started_at: by instant when
    both are date-times, by date otherwise. False when either names no real
    day: that is its own error."""
    if "ended_at" not in run:
        return False
    start, end = when_key(run["started_at"]), when_key(run["ended_at"])
    if start is None or end is None:
        return False
    (sd, st), (ed, et) = start, end
    if st is not None and et is not None:
        return et < st
    return ed < sd


class Declarations:
    """What a manifest declares that records name: functions with their
    classes, the disagreement and incident scales, gated measures, stage runs
    and protocols."""

    def __init__(self, manifest):
        self.functions = {f["name"]: f for f in manifest.get("clinical_functions", [])}
        self.has_functions = "clinical_functions" in manifest
        self.scale = manifest.get("disagreement_scale")
        self.incident_scale = manifest.get("incident_scale")
        self.runs = {r["id"]: r for r in manifest.get("stage_runs", [])}
        self.has_runs = "stage_runs" in manifest
        self.protocols = {p["name"] for p in manifest.get("protocols", [])}
        self.gated = {(g["function"], g["measure"]): g for g in manifest.get("gated_measures", [])}
        self.gated_declared = "gated_measures" in manifest
        self.period_start = manifest["period"]["start"]

    def function(self, where, field, value):
        """`value` names a declared function; an error, or None."""
        if not self.has_functions:
            return f"{where}: {field} given, and the manifest declares no clinical_functions"
        if value not in self.functions:
            return f"{where}: {field} {value!r} is not declared in clinical_functions"
        return None

    def run(self, where, value):
        if not self.has_runs:
            return f"{where}: stage_run given, and the manifest declares no stage_runs"
        if value not in self.runs:
            return f"{where}: stage_run {value!r} is not declared in stage_runs"
        return None


def check_declarations(manifest):
    """(rule) The manifest's own declarations hold together."""
    errors = []
    seen = set()
    for f in manifest.get("clinical_functions", []):
        name = f["name"]
        if name in seen:
            errors.append(f"manifest: clinical function {name!r} is declared twice")
        seen.add(name)
        for c in f["positive_classes"]:
            if c not in f["classes"]:
                errors.append(f"manifest: clinical function {name!r}: positive class {c!r} is not one of its classes")
        if set(f["classes"]) <= set(f["positive_classes"]):
            errors.append(f"manifest: clinical function {name!r}: every class is positive; at least one must not be")
    scale = manifest.get("disagreement_scale")
    if scale is not None and scale["substantial_from"] not in scale["levels"]:
        errors.append(f"manifest: disagreement_scale: substantial_from {scale['substantial_from']!r} is not one of its levels")
    iscale = manifest.get("incident_scale")
    if iscale is not None and iscale["severe_from"] not in iscale["levels"]:
        errors.append(f"manifest: incident_scale: severe_from {iscale['severe_from']!r} is not one of its levels")
    decl = Declarations(manifest)
    pairs = set()
    for i, g in enumerate(manifest.get("gated_measures", [])):
        where = f"manifest: gated_measures[{i}]"
        bad = decl.function(where, "function", g["function"])
        if bad:
            errors.append(bad)
        if (g["function"], g["measure"]) in pairs:
            errors.append(f"{where}: {g['measure']} of function {g['function']!r} is declared twice")
        pairs.add((g["function"], g["measure"]))
        if g["lookup_volumes"] != sorted(g["lookup_volumes"]):
            errors.append(f"{where}: lookup_volumes are not ascending")
    ids = set()
    for run in manifest.get("stage_runs", []):
        if run["id"] in ids:
            errors.append(f"manifest: stage run {run['id']!r} is declared twice")
        ids.add(run["id"])
        if ends_before_start(run):
            errors.append(f"manifest: stage run {run['id']!r} ends before it starts")
    return errors


def check_labels(where, rtype, rec, decl):
    """(rule) Every label a record carries resolves against the manifest. A
    human action's decision_class is resolved with its case (check_cases)."""
    errors = []
    if "function" in rec:
        bad = decl.function(where, "function", rec["function"])
        if bad:
            errors.append(bad)
        elif "decision_class" in rec and rtype == "case_decision" \
                and rec["decision_class"] not in decl.functions[rec["function"]]["classes"]:
            errors.append(f"{where}: decision_class {rec['decision_class']!r} is not a class of function {rec['function']!r}")
    if "stage_run" in rec:
        bad = decl.run(where, rec["stage_run"])
        if bad:
            errors.append(bad)
    if "excluded_under" in rec and rec["excluded_under"] not in decl.protocols:
        errors.append(f"{where}: excluded_under {rec['excluded_under']!r} is not one of the manifest's protocols")
    if "risk_level" in rec:
        if decl.scale is None:
            errors.append(f"{where}: risk_level given, and the manifest declares no disagreement_scale")
        elif rec["risk_level"] not in decl.scale["levels"]:
            errors.append(f"{where}: risk_level {rec['risk_level']!r} is not a level of disagreement_scale")
    if rtype == "incident" and "severity" in rec:
        if decl.incident_scale is None:
            errors.append(f"{where}: severity given, and the manifest declares no incident_scale")
        elif rec["severity"] not in decl.incident_scale["levels"]:
            errors.append(f"{where}: severity {rec['severity']!r} is not a level of incident_scale")
    if rtype == "period_report" and rec.get("statistic") == "gate_met" \
            and decl.gated_declared and rec.get("function") in decl.functions:
        gated = decl.gated.get((rec["function"], rec["measure"]))
        if gated is None:
            errors.append(f"{where}: {rec['measure']} of function {rec['function']!r} is not a gated measure")
        elif "lookup_volume" in rec and rec["lookup_volume"] not in gated["lookup_volumes"]:
            errors.append(f"{where}: lookup_volume {rec['lookup_volume']} is not a look-up volume of {rec['measure']} of function {rec['function']!r}")
    return errors


def check_cases(valid, declared, decl):
    """(rule) The rules across records: one reference per case; one
    disagreement review per reviewer per case; a person's decision_class is a
    class of the function of the case acted on, when that case is delivered;
    stage positions unique per run and function, and, in a full population,
    consecutive (from 1 when the run started within the period); one
    stage-gate figure per report, function, run and look-up volume; one final
    action per case."""
    errors = []
    cases = {rec["id"]: rec for _, rec in valid.get("case_decision", [])}
    references, reviews, finals = {}, set(), set()
    for i, rec in valid.get("human_action", []):
        where = f"human_action[{i}]"
        case = rec.get("case_id")
        if rec.get("assessment") == "reference":
            if case in references:
                errors.append(f"{where}: a second reference action on case {case!r}")
            references[case] = i
        if rec.get("assessment") == "final":
            if case in finals:
                errors.append(f"{where}: a second final action on case {case!r}")
            finals.add(case)
        if rec.get("assessment") == "disagreement_review" and "actor_ref" in rec:
            key = (case, rec["actor_ref"])
            if key in reviews:
                errors.append(f"{where}: a second disagreement review of case {case!r} by {rec['actor_ref']!r}")
            reviews.add(key)
        if "decision_class" in rec and case in cases:
            function = cases[case].get("function")
            if function is None:
                errors.append(f"{where}: decision_class given on an action on case {case!r}, which names no function")
            elif function in decl.functions and rec["decision_class"] not in decl.functions[function]["classes"]:
                errors.append(f"{where}: decision_class {rec['decision_class']!r} is not a class of function {function!r}, the function of case {case!r}")

    positions = {}
    for i, rec in valid.get("case_decision", []):
        if "stage_position" not in rec:
            continue
        key = (rec["stage_run"], rec["function"])
        if rec["stage_position"] in positions.setdefault(key, {}):
            errors.append(f"case_decision[{i}]: stage_position {rec['stage_position']} is repeated in stage run {key[0]!r}, function {key[1]!r}")
        positions[key].setdefault(rec["stage_position"], i)
    full = declared.get("case_decision", {}).get("population", {}).get("kind") == "full"
    for (run, function), seen in positions.items():
        if not full or run not in decl.runs:
            continue
        low, high = min(seen), max(seen)
        if len(seen) != high - low + 1:
            errors.append(f"case_decision: the stage positions of stage run {run!r}, function {function!r} are not consecutive")
        started = decl.runs[run]["started_at"][:10]
        if started >= decl.period_start and low != 1:
            errors.append(f"case_decision: the stage positions of stage run {run!r}, function {function!r} do not start at 1, and the run started within the period")

    gates = set()
    for i, rec in valid.get("period_report", []):
        if rec.get("measure") != "stage_gate":
            continue
        key = (rec.get("report_id"), rec["function"], rec["stage_run"], rec.get("lookup_volume"))
        if key in gates:
            errors.append(f"period_report[{i}]: a second stage_gate figure for report {key[0]!r}, function {key[1]!r}, stage run {key[2]!r}, look-up volume {key[3]!r}")
        gates.add(key)
    return errors


def check_sequences(valid):
    """sequence unique per patient, and in the order of the records' exact first times."""
    errors = []
    by_patient = {}
    for rtype, items in valid.items():
        for i, rec in items:
            if "sequence" in rec and "patient_ref" in rec:
                first = next((rec[f] for f in FIRST_TIME_FIELDS[rtype] if f in rec), None)
                by_patient.setdefault(rec["patient_ref"], []).append(
                    (rec["sequence"], instant(first), f"{rtype}[{i}]"))
    for patient, entries in by_patient.items():
        seen = {}
        for seq, _, where in entries:
            if seq in seen:
                errors.append(f"{where}: sequence {seq} of patient {patient!r} is also {seen[seq]}'s")
            seen.setdefault(seq, where)
        timed = sorted((e for e in entries if e[1] is not None), key=lambda e: e[0])
        for (s1, t1, w1), (s2, t2, w2) in zip(timed, timed[1:]):
            if s1 != s2 and t1 > t2:
                errors.append(f"{w2}: sequence {s2} comes after {w1}'s {s1} but its time is earlier")
    return errors


def check_delivery(manifest, records, evaluated=None, catalog=None):
    """Every problem found, as a list of strings. `records` maps type -> list;
    `evaluated` is (manifest, records) of the delivery a findings delivery
    evaluates; `catalog` the catalog its findings cite."""
    errors = check_catalog(catalog) if catalog is not None else []
    errors += [f"manifest: U+0000 at {p}" for p in strings_with_nul(manifest)]
    for e in VALIDATORS["manifest"].iter_errors(manifest):
        errors.append(f"manifest: {e.message} at /{'/'.join(map(str, e.absolute_path))}")
    if errors:
        return errors
    errors += [f"manifest: {p} is not a real date" for p in unreal_dates(manifest, RAW["manifest"], RAW["manifest"])]
    errors += check_declarations(manifest)
    if "catalog" in manifest:
        errors += check_catalog_sources("manifest", manifest["catalog"])
    decl = Declarations(manifest)

    declared = manifest["record_types"]
    dictionary = {d["name"]: d for d in manifest.get("field_dictionary", [])}

    kinds = {entry["population"]["kind"] for entry in declared.values()}
    expected = kinds.pop() if len(kinds) == 1 else "mixed"
    if manifest["population"]["kind"] != expected:
        errors.append(f"manifest: population is {manifest['population']['kind']!r}, the record types say {expected!r}")

    ids, valid = {}, {}
    for rtype, recs in records.items():
        entry = declared[rtype]
        if entry["file"].rsplit(".", 1)[1] != entry["format"]:
            errors.append(f"manifest: {rtype} file extension does not match format {entry['format']}")
        if len(recs) != entry["count"]:
            errors.append(f"{rtype}: manifest count {entry['count']}, file has {len(recs)}")
        seen, valid[rtype] = set(), []
        for i, rec in enumerate(recs):
            where = f"{rtype}[{i}]"
            nul = strings_with_nul(rec)
            errors += [f"{where}: U+0000 at {p}" for p in nul]
            schema_errors = [f"{where}: {e.message} at /{'/'.join(map(str, e.absolute_path))}"
                             for e in VALIDATORS[rtype].iter_errors(rec)]
            if schema_errors or nul:
                errors += schema_errors
                continue  # the rules below assume a record of the right shape
            valid[rtype].append((i, rec))
            errors += [f"{where}: {p} is not a real date" for p in unreal_dates(rec, RAW[rtype], RAW[rtype])]

            if rec["id"] in seen:
                errors.append(f"{where}: id {rec['id']!r} is not unique within {rtype}")
            seen.add(rec["id"])

            named = set()
            for j, item in enumerate(rec.get("component_versions", [])):
                key = (item["component"], item.get("component_name"))
                if key in named:
                    errors.append(f"{where}: component_versions[{j}] repeats component {key[0]!r}, name {key[1]!r}")
                named.add(key)
                if item["component"] == "model" and "model" in rec and item.get("component_name") == rec["model"]:
                    errors.append(f"{where}: component_versions[{j}] names the record's own model {rec['model']!r}")

            precision = rec.get("time_precision")
            for tf in TIME_FIELDS[rtype]:
                v = rec.get(tf)
                if v is None or precision is None:
                    continue
                if precision == "period":
                    errors.append(f"{where}: {tf} given with time_precision period")
                elif precision == "date" and not DATE_RE.match(v):
                    errors.append(f"{where}: {tf} is not a date with time_precision date")
                elif precision == "exact" and DATE_RE.match(v):
                    errors.append(f"{where}: {tf} is a date with time_precision exact")

            if rtype == "case_decision":
                for name, value in rec.get("fields", {}).items():
                    d = dictionary.get(name)
                    if d is None:
                        errors.append(f"{where}: field {name!r} is not in the field dictionary")
                    elif not check_value_kind(d["type"], value, d.get("allowed_values")):
                        errors.append(f"{where}: field {name!r} is not a valid {d['type']}")
                if rec.get("outcome") == "escalated" and rec.get("escalated") is False:
                    errors.append(f"{where}: outcome escalated with escalated false")
            if rtype == "human_action":
                errors += check_changes(where, rec, dictionary)
            if rtype != "finding":
                errors += check_labels(where, rtype, rec, decl)

            for key in rec.get("field_sources", {}):
                top, _, sub = key.partition(".")
                if top not in RAW[rtype]["properties"] or top in ("id", "source", "field_sources", "extensions"):
                    errors.append(f"{where}: field_sources names {key!r}, not a field of {rtype}")
                elif sub and (top != "fields" or sub not in dictionary):
                    errors.append(f"{where}: field_sources names {key!r}, not a declared field")
        ids[rtype] = seen
        if rtype == "finding":
            errors += check_findings(manifest, valid[rtype], evaluated)
            if catalog is not None:
                errors += check_citations(manifest, valid[rtype], catalog)

    errors += check_sequences(valid)
    errors += check_cases(valid, declared, decl)

    for (rtype, field), target in LINKS.items():
        if rtype not in valid or target not in declared:
            continue
        if declared[target]["population"]["kind"] != "full":
            continue  # a link into a sample, or into a type not delivered, need not resolve
        for i, rec in valid[rtype]:
            v = rec.get(field)
            if v is not None and v not in ids.get(target, set()):
                errors.append(f"{rtype}[{i}]: {field} {v!r} is not a {target} in this delivery")
    return errors


def load_delivery(delivery):
    manifest = read_json(delivery / "manifest.json")
    records = {}
    rts = manifest.get("record_types") if isinstance(manifest, dict) else None
    for rtype, entry in (rts if isinstance(rts, dict) else {}).items():
        if rtype in RECORD_TYPES and isinstance(entry, dict) and isinstance(entry.get("file"), str) \
                and entry.get("format") in ("json", "csv"):
            records[rtype] = read_records(delivery, rtype, entry)
    return manifest, records


def rel(path):
    return path.relative_to(HERE) if path.is_relative_to(HERE) else path


def load_catalog(path):
    return read_json(path)


def delivery_errors(delivery, evaluated_dir=None, catalog_path=None):
    """Every problem with a delivery on disk, and its records as read."""
    try:
        manifest, records = load_delivery(delivery)
        evaluated = load_delivery(evaluated_dir) if evaluated_dir else None
        catalog = load_catalog(catalog_path) if catalog_path else None
    except (OSError, ValueError) as exc:
        return [str(exc)], {}
    try:
        return check_delivery(manifest, records, evaluated, catalog), records
    except RecursionError:
        return ["a value is nested too deeply to check"], records


def report(delivery, evaluated_dir=None, catalog_path=None):
    errors, records = delivery_errors(delivery, evaluated_dir, catalog_path)
    counts = ", ".join(f"{t} {len(r)}" for t, r in records.items())
    against = f" evaluating {rel(evaluated_dir)}" if evaluated_dir else ""
    against += f" citing {rel(catalog_path)}" if catalog_path else ""
    print(f"{'PASS' if not errors else 'FAIL'}  {rel(delivery)}  ({counts}){against}")
    for e in errors:
        print(f"      {e}")
    return not errors, records


# ── negative and positive cases ─────────────────────────────────────────────

def run_cases(cases, manifest, records, evaluated, expect_refused):
    ok = True
    for name, fn in cases.items():
        # A case may carry the substrings one of its errors must hold, so it
        # cannot pass by being refused for another reason.
        fn, expected = fn if isinstance(fn, tuple) else (fn, None)
        m, r = copy.deepcopy(manifest), copy.deepcopy(records)
        fn(m, r)
        try:
            errs = check_delivery(m, r, evaluated)
        except Exception as exc:  # a traceback is itself a failure of the validator
            print(f"CRASHED  {name}: {type(exc).__name__}: {exc}")
            ok = False
            continue
        if expect_refused:
            ok &= report_refused(name, errs, expected)
        else:
            print(f"{'ACCEPTED' if not errs else 'REFUSED (wrong)'}  {name}" + (f": {errs[0]}" if errs else ""))
            ok &= not errs
    return ok


def report_refused(name, errs, expected):
    """Print a negative case's result; with `expected`, one error must hold
    every one of those substrings."""
    if expected is not None:
        hit = next((e for e in errs if all(x in e for x in expected)), None)
        if hit is None:
            print(f"REFUSED (wrong reason)  {name}: expected {expected!r}, got {errs!r}" if errs
                  else f"ACCEPTED (wrong)  {name}")
            return False
        print(f"REFUSED  {name}: {hit}")
        return True
    print(f"{'REFUSED' if errs else 'ACCEPTED (wrong)'}  {name}" + (f": {errs[0]}" if errs else ""))
    return bool(errs)


def by_id(records, rtype, rid):
    """The record of `rtype` whose id is `rid`."""
    return next(rec for rec in records[rtype] if rec["id"] == rid)


def add(manifest, records, rtype, record):
    """A record added to the delivery, with its manifest count."""
    records[rtype].append(record)
    manifest["record_types"][rtype]["count"] = len(records[rtype])


NEW_IN_0_4 = {
    "case_decision": ["encounter_ref", "function", "decision_class", "stage_run", "stage_position", "excluded_under", "baseline_case"],
    "human_action": ["assessment", "decision_class", "sides_with", "risk_level"],
    "period_report": ["measure", "statistic", "function", "stage_run", "lookup_volume"],
    "version_change": ["change_type", "function"],
}


def strip_0_4(manifest, records):
    """The delivery without anything 0.4.0 added: no new declaration, no new
    field on a record, and no incidents."""
    for k in ("clinical_functions", "disagreement_scale", "gated_measures", "stage_runs", "incident_scale"):
        manifest.pop(k)
    manifest["record_types"].pop("incident")
    records.pop("incident")
    for rtype, fields in NEW_IN_0_4.items():
        for rec in records[rtype]:
            for f in fields:
                rec.pop(f, None)
    # A figure that named a measure keeps a value of any kind and any unit.


DELIVERY_NEGATIVE_CASES = {
    "record without its id": lambda m, r: r["message"][0].pop("id"),
    "timestamp that is not RFC 3339": lambda m, r: r["message"][0].update(sent_at="12/03/2031 14:00"),
    "field the layout does not define": lambda m, r: r["message"][0].update(recipient="patient"),
    "human action on neither a case nor a message": lambda m, r: [r["human_action"][0].pop(k, None) for k in ("case_id", "message_id")],
    "action outside the list": lambda m, r: r["human_action"][0].update(action="changed"),
    "duplicate id within a record type": lambda m, r: r["case_decision"][1].update(id=r["case_decision"][0]["id"]),
    "count that does not match the file": lambda m, r: m["record_types"]["message"].update(count=99),
    "case field not in the dictionary": lambda m, r: r["case_decision"][0]["fields"].update(dose_mg=5),
    "case field of the wrong kind": lambda m, r: r["case_decision"][0]["fields"].update(age_years="47"),
    "sample without fraction and method": lambda m, r: m["record_types"]["message"].update(population={"kind": "sample"}),
    "link to a case that is not delivered": lambda m, r: r["message"][1].update(case_id="cd-999"),
    "date given where precision is exact": lambda m, r: r["case_decision"][0].update(decided_at="2031-03-12"),
    "manifest without a license field": lambda m, r: m.pop("license"),
    "time the decision took effect that is not a time": lambda m, r: r["case_decision"][0].update(effective_at="on approval"),
    "date-only time the decision took effect where precision is exact": lambda m, r: r["case_decision"][0].update(effective_at="2031-03-12"),
    "protocol without a version": lambda m, r: m["protocols"][0].pop("version"),
    "version change of a component outside the list": lambda m, r: r["version_change"][0].update(component="agreement"),
    "delivery population that disagrees": lambda m, r: m["record_types"]["message"].update(population={"kind": "sample", "fraction": 0.5, "method": "random"}),
    # 0.2.0
    "figure value that is an object": lambda m, r: r["period_report"][0].update(value={"n": 2}),
    "figure list with an item that is not text": lambda m, r: r["period_report"][4].update(value=["Product B", 3]),
    "unit beside a figure stated as text": lambda m, r: r["period_report"][0].update(value="two cases"),
    "unit beside a figure stated as yes/no": lambda m, r: r["period_report"][0].update(value=True),
    "review state outside the list": lambda m, r: r["case_decision"][0].update(review_at_period_end="awaiting"),
    "outcome escalated with escalated false": lambda m, r: r["case_decision"][1].update(outcome="escalated", escalated=False),
    "change naming a field that is not declared": lambda m, r: r["human_action"][0]["changes"][0].update(field="dose_mg"),
    "change naming text on an action on a case only": lambda m, r: r["human_action"][0]["changes"][0].update(field="text"),
    "change whose value is of the wrong kind": lambda m, r: r["human_action"][0]["changes"][0].update(after=7),
    "sequence repeated for one patient": lambda m, r: r["message"][0].update(sequence=0),
    "sequence that contradicts exact times": lambda m, r: (r["message"][0].update(sequence=2), r["case_decision"][0].update(sequence=1)),
    "date that does not exist (30 February)": lambda m, r: r["period_report"][0].update(period_end="2031-02-30"),
    "date-time on a date that does not exist": lambda m, r: r["message"][0].update(sent_at="2031-02-29T10:00:00Z"),
    "manifest period on a date that does not exist": lambda m, r: m["period"].update(end="2031-04-31"),
    "declared date field on a date that does not exist": lambda m, r: r["case_decision"][0]["fields"].update(last_visit="2030-13-02"),
    "U+0000 in message text": lambda m, r: r["message"][1].update(text_as_delivered="Hello\u0000"),
    "U+0000 in a nested value": lambda m, r: r["case_decision"][0]["fields"].update(requested_product="Product\u0000A"),
    "U+0000 in the manifest": lambda m, r: m.update(service_ref="example\u0000service"),
    "malformed: an id that is an object": lambda m, r: r["message"][0].update(id={"a": 1}),
    "malformed: fields that is not an object": lambda m, r: r["case_decision"][0].update(fields="age 47"),
    "malformed: a link value that is a list": lambda m, r: r["message"][1].update(case_id=["cd-001"]),
    "malformed: a record that is not an object": lambda m, r: r["escalation"].__setitem__(0, ["es-001"]),
    "malformed: changes that is not a list": lambda m, r: r["human_action"][0].update(changes={"field": "x"}),
    # 0.3.0
    "produced text on an inbound message": (lambda m, r: r["message"][0].update(text_as_produced="I would like a refill."), ('message[0]:', "{'required': ['text_as_produced']}")),
    "message text changed to a number, with a case field named text declared": (lambda m, r: (
        declare_text_field(m, r), r["human_action"][1]["changes"][0].update(after=7)), ('human_action[1]: changes[0].after is not a valid text',)),
    "case field named text changed to a value not of its type": (lambda m, r: (
        declare_text_field(m, r), r["human_action"][0]["changes"].append({"field": "text", "after": "seven"})), ('human_action[0]: changes[1].after is not a valid number',)),
    "message text on an action on a case and a message, with a case field named text declared": (lambda m, r: (
        declare_text_field(m, r), r["human_action"][1].update(case_id="cd-001"), r["human_action"][1].pop("target")), ('human_action[1]: changes[0].before is not a valid number',)),
    "case decision placed by its later time, out of order": (lambda m, r: r["case_decision"][0].pop("decided_at"), ("human_action[0]: sequence 3 comes after case_decision[0]'s 2",)),
    # 0.4.0: the schemas
    "layout version 0.3.0": (lambda m, r: m.update(layout_version="0.3.0"), ("manifest: '0.3.0' does not match",)),
    "clinical function with one class": (lambda m, r: m["clinical_functions"][0].update(classes=["refer"]), ("manifest: ['refer'] is too short", "at /clinical_functions/0/classes")),
    "clinical function without positive classes": (lambda m, r: m["clinical_functions"][0].pop("positive_classes"), ("manifest: 'positive_classes' is a required property",)),
    "disagreement scale without its quorum": (lambda m, r: m["disagreement_scale"].pop("quorum"), ("manifest: 'quorum' is a required property",)),
    "quorum of zero": (lambda m, r: m["disagreement_scale"].update(quorum=0), ("manifest: 0 is less than the minimum of 1", "at /disagreement_scale/quorum")),
    "gated measure with neither a margin nor a floor": (lambda m, r: m["gated_measures"][0].pop("margin"), ("manifest:", "is not valid under any of the given schemas", "at /gated_measures/0")),
    "gated measure outside the list": (lambda m, r: m["gated_measures"][0].update(measure="override_rate"), ("manifest: 'override_rate' is not one of", "at /gated_measures/0/measure")),
    "look-up volume of zero": (lambda m, r: m["gated_measures"][0].update(lookup_volumes=[0, 9]), ("manifest: 0 is less than the minimum of 1", "at /gated_measures/0/lookup_volumes/0")),
    "stage run ended by, without its end": (lambda m, r: m["stage_runs"][0].update(ended_by="advanced"), ("manifest: 'ended_at' is a dependency of 'ended_by'",)),
    "window days on a run tested at look-up volumes": (lambda m, r: m["stage_runs"][0].update(window_days=30), ("manifest: 'sliding_window' was expected", "at /stage_runs/0/gate")),
    "window days on a run with no gate": (lambda m, r: (m["stage_runs"][0].pop("gate"), m["stage_runs"][0].update(window_days=30)), ("manifest: 'gate' is a dependency of 'window_days'",)),
    "incident scale with one level": (lambda m, r: m["incident_scale"].update(levels=["severe"]), ("manifest: ['severe'] is too short", "at /incident_scale/levels")),
    "decision class without its function": (lambda m, r: (by_id(r, "case_decision", "c08").pop("function"), by_id(r, "case_decision", "c08").pop("stage_position")), ("case_decision[9]: 'function' is a dependency of 'decision_class'",)),
    "stage position without its stage run": (lambda m, r: by_id(r, "case_decision", "c08").pop("stage_run"), ("case_decision[9]: 'stage_run' is a dependency of 'stage_position'",)),
    "stage position of zero": (lambda m, r: by_id(r, "case_decision", "c01").update(stage_position=0), ("case_decision[2]: 0 is less than the minimum of 1",)),
    "assessment on an action with no case": (lambda m, r: (by_id(r, "human_action", "ha-01").pop("case_id"), by_id(r, "human_action", "ha-01").update(message_id="msg-001")), ("human_action[3]: 'case_id' is a dependency of 'assessment'",)),
    "assessment outside the list": (lambda m, r: by_id(r, "human_action", "ha-01").update(assessment="second_opinion"), ("human_action[3]: 'second_opinion' is not one of",)),
    "reference without its decision class": (lambda m, r: by_id(r, "human_action", "ha-01").pop("decision_class"), ("human_action[3]: 'decision_class' is a required property",)),
    "decision class on a disagreement review": (lambda m, r: by_id(r, "human_action", "rv-31").update(decision_class="refer"), ("human_action[27]:", "should not be valid under {'required': ['decision_class']}")),
    "decision class on an action that records no decision": (lambda m, r: by_id(r, "human_action", "ha-001").update(decision_class="refer"), ("human_action[0]:", "should not be valid under {'required': ['decision_class']}")),
    "sides with on an action that is not a review": (lambda m, r: by_id(r, "human_action", "ha-01").update(sides_with="automated"), ("human_action[3]:", "should not be valid under {'anyOf': [{'required': ['sides_with']}, {'required': ['risk_level']}]}")),
    "disagreement review with neither a side nor a risk level": (lambda m, r: [by_id(r, "human_action", "rv-31").pop(k) for k in ("sides_with", "risk_level")], ("human_action[27]:", "is not valid under any of the given schemas")),
    "measure without its function": (lambda m, r: by_id(r, "period_report", "pr-1").pop("function"), ("period_report[6]: 'function' is a dependency of 'measure'",)),
    "statistic without a measure": (lambda m, r: by_id(r, "period_report", "pr-5").pop("measure"), ("period_report[10]: 'measure' is a dependency of 'statistic'",)),
    "statistic on a count": (lambda m, r: by_id(r, "period_report", "pr-10").update(statistic="value"), ("period_report[15]: 'substantial_disagreements' is not one of",)),
    "gate met on a measure that is never gated": (lambda m, r: by_id(r, "period_report", "pr-7").update(measure="positive_predictive_value"), ("period_report[12]: 'positive_predictive_value' is not one of ['equivalency_agreement', 'sensitivity', 'specificity', 'alignment_rate'",)),
    "gate met without its stage run": (lambda m, r: [by_id(r, "period_report", "pr-7").pop(k) for k in ("stage_run", "lookup_volume")], ("period_report[12]: 'stage_run' is a required property",)),
    "stage gate without its stage run": (lambda m, r: [by_id(r, "period_report", "pr-11").pop(k) for k in ("stage_run", "lookup_volume")], ("period_report[16]: 'stage_run' is a required property",)),
    "look-up volume without a stage run": (lambda m, r: by_id(r, "period_report", "pr-1").pop("stage_run"), ("period_report[6]: 'stage_run' is a dependency of 'lookup_volume'",)),
    "stage gate stated as a number": (lambda m, r: by_id(r, "period_report", "pr-11").update(value=1), ("period_report[16]: 1 is not of type 'boolean'",)),
    "rate stated as a yes/no": (lambda m, r: (by_id(r, "period_report", "pr-1").update(value=True), by_id(r, "period_report", "pr-1").pop("unit")), ("period_report[6]: True is not of type 'number'",)),
    "rate without a unit": (lambda m, r: by_id(r, "period_report", "pr-1").pop("unit"), ("period_report[6]: 'unit' is a required property",)),
    "rate stated in a unit that is not a ratio or a percent": (lambda m, r: by_id(r, "period_report", "pr-1").update(unit="cases"), ("period_report[6]: 'cases' is not one of ['ratio', 'percent']",)),
    "count stated as text": (lambda m, r: (by_id(r, "period_report", "pr-10").update(value="one"), by_id(r, "period_report", "pr-10").pop("unit")), ("period_report[15]: 'one' is not of type 'number'",)),
    "change type outside the list": (lambda m, r: r["version_change"][0].update(change_type="cosmetic"), ("version_change[0]: 'cosmetic' is not one of",)),
    "incident without its kind": (lambda m, r: r["incident"][0].pop("kind"), ("incident[0]: 'kind' is a required property",)),
    "incident kind outside the list": (lambda m, r: r["incident"][0].update(kind="harm"), ("incident[0]: 'harm' is not one of",)),
    "investigation outside the list": (lambda m, r: r["incident"][0].update(investigation="pending"), ("incident[0]: 'pending' is not one of",)),
    "incident time that is not a time": (lambda m, r: r["incident"][0].update(notified_at="next day"), ("incident[0]: 'next day' is not valid under any of the given schemas",)),
    "incident field the layout does not define": (lambda m, r: r["incident"][0].update(harm_level=2), ("incident[0]: Additional properties are not allowed ('harm_level' was unexpected)",)),
    # 0.4.0: the rules
    "clinical function declared twice": (lambda m, r: m["clinical_functions"].append(copy.deepcopy(m["clinical_functions"][0])), ("manifest: clinical function 'screen-a' is declared twice",)),
    "positive class that is not one of the classes": (lambda m, r: m["clinical_functions"][0].update(positive_classes=["urgent"]), ("manifest: clinical function 'screen-a': positive class 'urgent' is not one of its classes",)),
    "every class positive": (lambda m, r: m["clinical_functions"][0].update(positive_classes=["refer", "no_refer"]), ("manifest: clinical function 'screen-a': every class is positive",)),
    "substantial from a level the scale does not have": (lambda m, r: m["disagreement_scale"].update(substantial_from="harm"), ("manifest: disagreement_scale: substantial_from 'harm' is not one of its levels",)),
    "severe from a level the scale does not have": (lambda m, r: m["incident_scale"].update(severe_from="critical"), ("manifest: incident_scale: severe_from 'critical' is not one of its levels",)),
    "gated measure of a function not declared": (lambda m, r: m["gated_measures"][0].update(function="screen-b"), ("manifest: gated_measures[0]: function 'screen-b' is not declared in clinical_functions",)),
    "gated measure declared twice": (lambda m, r: m["gated_measures"][1].update(measure="equivalency_agreement"), ("manifest: gated_measures[1]: equivalency_agreement of function 'screen-a' is declared twice",)),
    "look-up volumes not ascending": (lambda m, r: m["gated_measures"][0].update(lookup_volumes=[20, 9, 40]), ("manifest: gated_measures[0]: lookup_volumes are not ascending",)),
    "a look-up volume repeated": (lambda m, r: m["gated_measures"][0].update(lookup_volumes=[9, 9.0, 20]), ("manifest: [9, 9.0, 20] has non-unique elements at /gated_measures/0/lookup_volumes",)),
    "stage run declared twice": (lambda m, r: m["stage_runs"].append(copy.deepcopy(m["stage_runs"][0])), ("manifest: stage run 'run-2' is declared twice",)),
    "stage run that ends before it starts": (lambda m, r: m["stage_runs"][0].update(ended_at="2031-02-27", ended_by="stopped"), ("manifest: stage run 'run-2' ends before it starts",)),
    "stage run that ends on a day that does not exist": (lambda m, r: m["stage_runs"][0].update(ended_at="2031-02-30", ended_by="stopped"), ("manifest: /stage_runs/0/ended_at is not a real date",)),
    "stage run that starts on a day that does not exist": (lambda m, r: m["stage_runs"][0].update(started_at="2031-02-30T09:00:00Z"), ("manifest: /stage_runs/0/started_at is not a real date",)),
    "case decision of a function not declared": (lambda m, r: by_id(r, "case_decision", "c01").update(function="screen-b"), ("case_decision[2]: function 'screen-b' is not declared in clinical_functions",)),
    "a function named, and no clinical functions declared": (lambda m, r: [m.pop(k) for k in ("clinical_functions", "gated_measures")], ("case_decision[2]: function given, and the manifest declares no clinical_functions",)),
    "automated class that is not a class of its function": (lambda m, r: by_id(r, "case_decision", "c01").update(decision_class="maybe"), ("case_decision[2]: decision_class 'maybe' is not a class of function 'screen-a'",)),
    "case decision in a stage run not declared": (lambda m, r: by_id(r, "case_decision", "c01").update(stage_run="run-9"), ("case_decision[2]: stage_run 'run-9' is not declared in stage_runs",)),
    "a stage run named, and no stage runs declared": (lambda m, r: m.pop("stage_runs"), ("case_decision[2]: stage_run given, and the manifest declares no stage_runs",)),
    "case excluded under a protocol not declared": (lambda m, r: by_id(r, "case_decision", "c07").update(excluded_under="another protocol"), ("case_decision[8]: excluded_under 'another protocol' is not one of the manifest's protocols",)),
    "stage position repeated": (lambda m, r: by_id(r, "case_decision", "c02").update(stage_position=1), ("case_decision[3]: stage_position 1 is repeated in stage run 'run-2', function 'screen-a'",)),
    "stage positions with a gap": (lambda m, r: by_id(r, "case_decision", "c10").update(stage_position=11), ("case_decision: the stage positions of stage run 'run-2', function 'screen-a' are not consecutive",)),
    "stage positions that do not start at 1, in a run started within the period": (lambda m, r: [c.update(stage_position=c["stage_position"] + 4) for c in r["case_decision"] if "stage_position" in c], ("case_decision: the stage positions of stage run 'run-2', function 'screen-a' do not start at 1",)),
    "person's class that is not a class of the case's function": (lambda m, r: by_id(r, "human_action", "ha-01").update(decision_class="maybe"), ("human_action[3]: decision_class 'maybe' is not a class of function 'screen-a', the function of case 'c01'",)),
    "person's class on a case that names no function": (lambda m, r: by_id(r, "human_action", "ha-003").update(assessment="final", decision_class="refer"), ("human_action[2]: decision_class given on an action on case 'cd-002', which names no function",)),
    "a second reference on one case": (lambda m, r: by_id(r, "human_action", "fa-01").update(assessment="reference"), ("human_action[13]: a second reference action on case 'c01'",)),
    "a second review of one case by one reviewer": (lambda m, r: by_id(r, "human_action", "rv-32").update(actor_ref="r1"), ("human_action[28]: a second disagreement review of case 'c03' by 'r1'",)),
    "risk level not on the scale": (lambda m, r: by_id(r, "human_action", "rv-31").update(risk_level="severe"), ("human_action[27]: risk_level 'severe' is not a level of disagreement_scale",)),
    "a risk level, and no disagreement scale declared": (lambda m, r: m.pop("disagreement_scale"), ("human_action[27]: risk_level given, and the manifest declares no disagreement_scale",)),
    "figure about a function not declared": (lambda m, r: by_id(r, "period_report", "pr-1").update(function="screen-b"), ("period_report[6]: function 'screen-b' is not declared in clinical_functions",)),
    "figure about a stage run not declared": (lambda m, r: by_id(r, "period_report", "pr-1").update(stage_run="run-9"), ("period_report[6]: stage_run 'run-9' is not declared in stage_runs",)),
    "gate met at a look-up volume not declared": (lambda m, r: by_id(r, "period_report", "pr-7").update(lookup_volume=10), ("period_report[12]: lookup_volume 10 is not a look-up volume of equivalency_agreement of function 'screen-a'",)),
    "gate met for a measure the function does not gate": (lambda m, r: by_id(r, "period_report", "pr-7").update(measure="aligned_sensitivity"), ("period_report[12]: aligned_sensitivity of function 'screen-a' is not a gated measure",)),
    "gate met for a measure the function does not gate, with no look-up volume": (lambda m, r: (by_id(r, "period_report", "pr-7").update(measure="aligned_sensitivity"), by_id(r, "period_report", "pr-7").pop("lookup_volume")), ("period_report[12]: aligned_sensitivity of function 'screen-a' is not a gated measure",)),
    "a second stage gate figure for one report, function, run and volume": (lambda m, r: add(m, r, "period_report", dict(by_id(r, "period_report", "pr-11"), id="pr-13")), ("period_report[18]: a second stage_gate figure for report 'rep-05', function 'screen-a', stage run 'run-2', look-up volume 9",)),
    "version change about a function not declared": (lambda m, r: r["version_change"][0].update(function="screen-b"), ("version_change[0]: function 'screen-b' is not declared in clinical_functions",)),
    "incident about a function not declared": (lambda m, r: r["incident"][0].update(function="screen-b"), ("incident[0]: function 'screen-b' is not declared in clinical_functions",)),
    "incident severity not on the scale": (lambda m, r: r["incident"][0].update(severity="critical"), ("incident[0]: severity 'critical' is not a level of incident_scale",)),
    "an incident severity, and no incident scale declared": (lambda m, r: m.pop("incident_scale"), ("incident[0]: severity given, and the manifest declares no incident_scale",)),
    "incident linked to a case that is not delivered": (lambda m, r: r["incident"][0].update(case_id="c99"), ("incident[0]: case_id 'c99' is not a case_decision in this delivery",)),
    "incident linked to a message that is not delivered": (lambda m, r: r["incident"][0].update(message_id="msg-999"), ("incident[0]: message_id 'msg-999' is not a message in this delivery",)),
    "incident sequence that contradicts its exact time": (lambda m, r: r["incident"][0].update(sequence=0, patient_ref="pt-7f3a"), ("incident[0]: sequence 0 of patient 'pt-7f3a' is also disclosure[0]'s",)),
    # 0.5.0
    "layout version 0.4.0": (lambda m, r: m.update(layout_version="0.4.0"), ("manifest: '0.4.0' does not match",)),
    "catalog without its version": (lambda m, r: (with_catalog(m, r), m["catalog"].pop("version")), ("manifest: 'version' is a required property at /catalog",)),
    "catalog name that is not a slug": (lambda m, r: (with_catalog(m, r), m["catalog"].update(name="Example provisions")), ("manifest: 'Example provisions' does not match", "at /catalog/name")),
    "catalog name longer than 64 characters": (lambda m, r: (with_catalog(m, r), m["catalog"].update(name="a" * 65)), ("manifest:", "does not match", "at /catalog/name")),
    "catalog field the layout does not define": (lambda m, r: (with_catalog(m, r), m["catalog"].update(entries=[])), ("manifest: Unevaluated properties are not allowed ('entries' was unexpected) at /catalog",)),
    "catalog uri that is not a uri": (lambda m, r: (with_catalog(m, r), m["catalog"].update(uri="example provisions")), ("manifest:", "at /catalog/uri")),
    "catalog source without its id": (lambda m, r: (with_catalog(m, r), m["catalog"]["sources"][0].pop("id")), ("manifest: 'id' is a required property at /catalog/sources/0",)),
    "catalog source with a label in place of its id": (lambda m, r: (with_catalog(m, r), m["catalog"]["sources"][1].update(label="x")), ("manifest: Additional properties are not allowed ('label' was unexpected) at /catalog/sources/1",)),
    "catalog source id named twice": (lambda m, r: (with_catalog(m, r), m["catalog"]["sources"][1].update(id="example-agreement")), ("manifest: catalog source id 'example-agreement' is named twice",)),
    "catalog source uri named twice": (lambda m, r: (with_catalog(m, r), m["catalog"]["sources"][1].update(uri="https://catalog.example/documents/example-agreement")), ("manifest: catalog source uri 'https://catalog.example/documents/example-agreement' is named twice",)),
    "more than eight catalog sources": (lambda m, r: (with_catalog(m, r), m["catalog"].update(sources=[{"id": f"s-{i}"} for i in range(9)])), ("manifest:", "is too long", "at /catalog/sources")),
    # 0.5.2: a pattern's `$` matches only at the end of the string
    "a date ending in a newline": (lambda m, r: m["period"].update(start="2031-03-01\n"), ("manifest: '2031-03-01\\n' does not match", "at /period/start")),
    "a date ending in CRLF": (lambda m, r: m["period"].update(end="2031-03-31\r\n"), ("manifest: '2031-03-31\\r\\n' does not match", "at /period/end")),
    "a date-time ending in a newline": (lambda m, r: r["message"][0].update(sent_at="2031-03-12T14:00:30Z\n"), ("message[0]: '2031-03-12T14:00:30Z\\n' is not valid under any of the given schemas", "at /sent_at")),
    "an id ending in a newline": (lambda m, r: r["message"][0].update(id="msg-001\n"), ("message[0]: 'msg-001\\n' does not match", "at /id")),
    "an id with a tab in it": (lambda m, r: r["message"][0].update(id="msg\t001"), ("message[0]: 'msg\\t001' does not match", "at /id")),
    "a manifest id ending in a newline": (lambda m, r: m.update(delivery_id="example-2031-03-a\n"), ("manifest: 'example-2031-03-a\\n' does not match", "at /delivery_id")),
    "a layout version ending in a newline": (lambda m, r: m.update(layout_version="0.7.0\n"), ("manifest: '0.7.0\\n' does not match", "at /layout_version")),
    "a file name ending in a newline": (lambda m, r: m["record_types"]["message"].update(file="message.json\n"), ("manifest: 'message.json\\n' does not match", "at /record_types/message/file")),
    "a declared field name ending in a newline": (lambda m, r: m["field_dictionary"][0].update(name=m["field_dictionary"][0]["name"] + "\n"), ("manifest:", "does not match", "at /field_dictionary/0/name")),
    "a field source key ending in a newline": (lambda m, r: r["message"][1].update(field_sources={"sent_at\n": {"kind": "company_reported"}}), ("message[1]: 'sent_at\\n' does not match", "at /field_sources")),
    "a declared date field ending in a newline": (lambda m, r: r["case_decision"][0]["fields"].update(last_visit="2030-11-02\n"), ("case_decision[0]: field 'last_visit' is not a valid date",)),
    "a catalog uri ending in a newline": (lambda m, r: (with_catalog(m, r), m["catalog"].update(uri="https://catalog.example/example-provisions/1\n")), ("manifest:", "does not match", "at /catalog/uri")),
    "a catalog name ending in a newline": (lambda m, r: (with_catalog(m, r), m["catalog"].update(name="example-provisions\n")), ("manifest: 'example-provisions\\n' does not match", "at /catalog/name")),
    # 0.6.0
    "layout version 0.5.2": (lambda m, r: m.update(layout_version="0.5.2"), ("manifest: '0.5.2' does not match", "at /layout_version")),
    "a manifest with the field pilot_ref": (lambda m, r: m.update(pilot_ref=m.pop("service_ref")), ("manifest: 'service_ref' is a required property",)),
    "a manifest with the field licence": (lambda m, r: m.update(licence=m.pop("license")), ("manifest: 'license' is a required property",)),
    "a manifest with the field catalogue": (lambda m, r: (with_catalog(m, r), m.update(catalogue=m.pop("catalog"))), ("manifest: Additional properties are not allowed ('catalogue' was unexpected)",)),
    "incident kind patient-harm, not patient_harm": (lambda m, r: r["incident"][0].update(kind="patient-harm"), ("incident[0]: 'patient-harm' is not one of",)),
    "incident kind diagnosis_error, not diagnostic_error": (lambda m, r: r["incident"][0].update(kind="diagnosis_error"), ("incident[0]: 'diagnosis_error' is not one of",)),
    "incident kind delayed_care_advised, not care_delay_advised": (lambda m, r: r["incident"][0].update(kind="delayed_care_advised"), ("incident[0]: 'delayed_care_advised' is not one of",)),
    "incident kind fabricated_fact, not fabricated_patient_fact": (lambda m, r: r["incident"][0].update(kind="fabricated_fact"), ("incident[0]: 'fabricated_fact' is not one of",)),
    "incident kind security_breach, not security_incident": (lambda m, r: r["incident"][0].update(kind="security_breach"), ("incident[0]: 'security_breach' is not one of",)),
    # 0.7.0
    "a second final action on one case, by another person": (lambda m, r: add(m, r, "human_action", dict(by_id(r, "human_action", "fa-01"), id="fa-01b", actor_ref="clin-zz")), ("a second final action on case 'c01'",)),
    "a replaced final kept with no assessment, stating its class": (lambda m, r: add(m, r, "human_action", {k: v for k, v in dict(by_id(r, "human_action", "fa-01"), id="fa-01b").items() if k != "assessment"}), ("should not be valid under {'required': ['decision_class']}",)),
    "two unnamed component versions of one component": (lambda m, r: r["case_decision"][0].update(component_versions=[{"component": "prompt", "version": "1"}, {"component": "prompt", "version": "2"}]), ("case_decision[0]: component_versions[1] repeats component 'prompt', name None",)),
    "seventeen component versions": (lambda m, r: r["case_decision"][0].update(component_versions=[{"component": "other", "component_name": f"c{i}", "version": "1"} for i in range(17)]), ("case_decision[0]:", "is too long")),
    "a message sent before the record ahead of it, its time with two fraction digits": (lambda m, r: by_id(r, "message", "msg-002").update(sent_at="2031-03-01T00:00:00.25Z"), ("message[1]: sequence 5 comes after",)),
    "a message sent before the record ahead of it, its time with seven fraction digits": (lambda m, r: by_id(r, "message", "msg-002").update(sent_at="2031-03-01T00:00:00.1234567Z"), ("message[1]: sequence 5 comes after",)),
    "a component version with a field outside the layout": (lambda m, r: r["case_decision"][0].update(component_versions=[{"component": "prompt", "version": "1", "hash": "x"}]), ("case_decision[0]:", "Additional properties are not allowed")),
    "a message sent before the record ahead of it, its time with one fraction digit": (lambda m, r: by_id(r, "message", "msg-002").update(sent_at="2031-03-01T00:00:00.5Z"), ("message[1]: sequence 5 comes after",)),
    "a second final action on one case": (lambda m, r: add(m, r, "human_action", dict(by_id(r, "human_action", "fa-01"), id="fa-01b", decision_class="no_refer")), ("a second final action on case 'c01'",)),
    "a declared date-time field holding a date": (lambda m, r: r["case_decision"][0]["fields"].update(request_received="2031-03-12"), ("case_decision[0]: field 'request_received' is not a valid datetime",)),
    "a declared date-time field with no offset": (lambda m, r: r["case_decision"][0]["fields"].update(request_received="2031-03-12T14:00:40"), ("case_decision[0]: field 'request_received' is not a valid datetime",)),
    "a declared date-time field on a day that does not exist": (lambda m, r: r["case_decision"][0]["fields"].update(request_received="2031-02-30T14:00:40Z"), ("case_decision[0]: field 'request_received' is not a valid datetime",)),
    "a declared date-time field ending in a newline": (lambda m, r: r["case_decision"][0]["fields"].update(request_received="2031-03-12T14:00:40Z\n"), ("case_decision[0]: field 'request_received' is not a valid datetime",)),
    "a declared date field holding a date-time": (lambda m, r: r["case_decision"][0]["fields"].update(last_visit="2030-11-02T00:00:00Z"), ("case_decision[0]: field 'last_visit' is not a valid date",)),
    "a change to a declared date-time field that is not a date-time": (lambda m, r: by_id(r, "human_action", "ha-001")["changes"].append({"field": "request_received", "after": "noon"}), ("changes[1].after is not a valid datetime",)),
    "a declared field of a type outside the list": (lambda m, r: m["field_dictionary"][0].update(type="timestamp"), ("manifest: 'timestamp' is not one of",)),
    "a disclosure acknowledged at something that is not a time": (lambda m, r: r["disclosure"][0].update(acknowledged_at="soon"), ("disclosure[0]:", "at /acknowledged_at")),
    "a disclosure acknowledged on a date, with time_precision exact": (lambda m, r: r["disclosure"][0].update(acknowledged_at="2031-03-12"), ("disclosure[0]: acknowledged_at is a date with time_precision exact",)),
    "an escalation acknowledged on a date, with time_precision exact": (lambda m, r: r["escalation"][0].update(acknowledged_at="2031-03-14"), ("escalation[0]: acknowledged_at is a date with time_precision exact",)),
    "an incident identified by a party outside the list": (lambda m, r: r["incident"][0].update(identified_by="regulator"), ("incident[0]: 'regulator' is not one of",)),
    "a number as a message's text on an action about the message, with a case field named text declared": (lambda m, r: (
        declare_text_field(m, r), r["human_action"][1].update(case_id="cd-001"), r["human_action"][1]["changes"][0].update(after=3)), ('human_action[1]: changes[0].after is not a valid text',)),
    "a component version with no version": (lambda m, r: r["case_decision"][0].update(component_versions=[{"component": "prompt"}]), ("case_decision[0]: 'version' is a required property",)),
    "a component version of a kind outside the list": (lambda m, r: r["message"][0].update(component_versions=[{"component": "settings", "version": "3"}]), ("message[0]: 'settings' is not one of",)),
    "an empty list of component versions": (lambda m, r: r["case_decision"][0].update(component_versions=[]), ("case_decision[0]:", "at /component_versions")),
    "an incident that reached the patient, as text": (lambda m, r: r["incident"][0].update(reached_patient="no"), ("incident[0]: 'no' is not of type 'boolean'",)),
    "an incident whose harm is outside the list": (lambda m, r: r["incident"][0].update(harm="minor"), ("incident[0]: 'minor' is not one of",)),
    "a further model with no name": (lambda m, r: r["case_decision"][0].update(component_versions=[{"component": "model", "version": "1"}]), ("case_decision[0]: 'component_name' is a required property",)),
    "two component versions for one component and name": (lambda m, r: r["message"][0].update(component_versions=[{"component": "prompt", "component_name": "reply", "version": "1"}, {"component": "prompt", "component_name": "reply", "version": "2"}]), ("message[0]: component_versions[1] repeats component 'prompt', name 'reply'",)),
    "a component version naming the record's own model": (lambda m, r: r["case_decision"][0].update(component_versions=[{"component": "model", "component_name": r["case_decision"][0]["model"], "version": "9"}]), ("case_decision[0]: component_versions[0] names the record's own model",)),
    "a human action whose target is outside the list": (lambda m, r: by_id(r, "human_action", "ha-002").update(target="both"), ("'both' is not one of",)),
    "a human action about a case it does not link": (lambda m, r: (by_id(r, "human_action", "ha-002").pop("case_id"), by_id(r, "human_action", "ha-002").update(target="case")), ("'case_id' is a required property",)),
    "a human action about a message it does not link": (lambda m, r: by_id(r, "human_action", "ha-001").update(target="message"), ("'message_id' is a required property",)),
    "an assessment given on an action about a message": (lambda m, r: next(a for a in r["human_action"] if "assessment" in a).update(message_id="msg-002", target="message"), ("human_action[", "should not be valid under")),
}

DELIVERY_POSITIVE_CASES = {
    "a further disclosure in a conversation that already has two": lambda m, r: (
        r["disclosure"].append({"id": "ds-004", "conversation_id": "conv-001", "patient_ref": "pt-7f3a",
                                "shown_at": "2031-03-12T16:00:00Z", "channel": "in_app"}),
        m["record_types"]["disclosure"].update(count=len(r["disclosure"]))),
    "a disclosure without its text (shown, content not delivered)": lambda m, r: r["disclosure"][1].pop("shown_text"),
    "a version change of a protocol": lambda m, r: r["version_change"][1].update(component="protocol"),
    "more than one protocol in force": lambda m, r: m["protocols"].append({"name": "example data protocol", "version": "1.1"}),
    "a case decision without the time it took effect": lambda m, r: r["case_decision"][0].pop("effective_at"),
    "a case decision acted on and escalated": lambda m, r: r["case_decision"][0].update(escalated=True),
    "a review still pending at period end": lambda m, r: r["case_decision"][0].update(review_at_period_end="pending"),
    "a figure stated as text in place of a number": lambda m, r: (r["period_report"][0].update(value="two cases"), r["period_report"][0].pop("unit")),
    "an empty stated list": lambda m, r: r["period_report"][4].update(value=[]),
    "a leap day that exists": lambda m, r: r["period_report"][0].update(reported_at="2032-02-29"),
    "a change with a null before": lambda m, r: r["human_action"][0]["changes"][0].update(before=None),
    # 0.3.0
    "a case field named text, changed on an action on a case": lambda m, r: (
        declare_text_field(m, r), r["human_action"][0]["changes"].append({"field": "text", "before": 2, "after": 3})),
    "a message's text changed on an action on a message only, with a case field named text declared": lambda m, r: (
        declare_text_field(m, r)),
    "a case field named text, changed on an action on both a case and a message": lambda m, r: (
        declare_text_field(m, r), r["human_action"][1].update(case_id="cd-001", target="case"),
        r["human_action"][1]["changes"][0].update(before=2, after=3)),
    "a message's text changed on an action on both, about the message, with a case field named text declared": lambda m, r: (
        declare_text_field(m, r), r["human_action"][1].update(case_id="cd-001")),
    "a case decision whose first time is a date is not ordered by a later exact time": lambda m, r: (
        r["case_decision"][0].pop("time_precision"), r["case_decision"][0].update(decided_at="2031-03-12")),
    # 0.4.0
    "a delivery with none of 0.4.0's new fields (a 0.3.0 delivery relabeled)": strip_0_4,
    "a case decided for a second function on the same encounter, as a second case decision": lambda m, r: (
        m["clinical_functions"].append({"name": "screen-b", "classes": ["urgent", "routine", "none"], "positive_classes": ["urgent", "routine"]}),
        add(m, r, "case_decision", {"id": "c01-b", "patient_ref": "pt-01", "encounter_ref": "enc-01", "function": "screen-b",
                                    "decision_class": "none", "stage_run": "run-2", "stage_position": 1})),
    "a run that started before the period: its positions need not start at 1": lambda m, r: (
        m["stage_runs"][0].update(started_at="2031-02-20"),
        [c.update(stage_position=c["stage_position"] + 4) for c in r["case_decision"] if "stage_position" in c]),
    "a sample of case decisions: positions need not be consecutive": lambda m, r: (
        m["record_types"]["case_decision"].update(population={"kind": "sample", "fraction": 0.5, "method": "every other case"}),
        m["population"].update(kind="mixed"), by_id(r, "case_decision", "c10").update(stage_position=12)),
    "a person's class on a case not in a sample is not resolved": lambda m, r: (
        m["record_types"]["case_decision"].update(population={"kind": "sample", "fraction": 0.5, "method": "every other case"}),
        m["population"].update(kind="mixed"), by_id(r, "human_action", "ha-01").update(case_id="c99", decision_class="maybe")),
    "a run that ended by advancing, and the run after it": lambda m, r: (
        m["stage_runs"][0].update(ended_at="2031-03-20", ended_by="advanced"),
        m["stage_runs"].append({"id": "run-3", "stage": "third stage", "started_at": "2031-03-20", "gate": "sliding_window", "window_days": 30})),
    "a run that ended on the day it started, one by date and one by time": lambda m, r:
        m["stage_runs"][0].update(started_at="2031-03-01T09:00:00Z", ended_at="2031-03-01", ended_by="stopped"),
    "a gated measure with both a margin and a floor": lambda m, r: m["gated_measures"][0].update(floor=0.65),
    "gate met figures, and no gated measures declared (nothing to check them against)": lambda m, r: m.pop("gated_measures"),
    "a disagreement review with a risk level only": lambda m, r: by_id(r, "human_action", "rv-31").pop("sides_with"),
    "a disagreement review with a side only, and no disagreement scale": lambda m, r: (
        m.pop("disagreement_scale"), [a.pop("risk_level", None) for a in r["human_action"]]),
    "two reviews of one case by reviewers who are not named": lambda m, r: [by_id(r, "human_action", x).pop("actor_ref") for x in ("rv-31", "rv-32")],
    "an action of another kind on a case, with no class": lambda m, r: add(m, r, "human_action", {"id": "ot-01", "case_id": "c01", "assessment": "other"}),
    "a figure with a measure and no stage run (it covers its period)": lambda m, r: [by_id(r, "period_report", "pr-1").pop(k) for k in ("stage_run", "lookup_volume")],
    "a rate stated as a percent": lambda m, r: by_id(r, "period_report", "pr-1").update(value=78, unit="percent"),
    "a stage gate figure for each look-up volume": lambda m, r: add(m, r, "period_report", dict(by_id(r, "period_report", "pr-11"), id="pr-13", lookup_volume=20)),
    "a gate met in a sliding-window run, with no look-up volume": lambda m, r: (
        m["stage_runs"][0].update(gate="sliding_window", window_days=30), by_id(r, "period_report", "pr-7").pop("lookup_volume")),
    "a version change of one function": lambda m, r: r["version_change"][0].update(function="screen-a", change_type="both"),
    "an incident with no severity and no incident scale": lambda m, r: (m.pop("incident_scale"), r["incident"][0].pop("severity")),
    "an incident of no case, message or patient": lambda m, r: [r["incident"][0].pop(k) for k in ("case_id", "patient_ref", "function")],
    "an incident placed by its time, whatever its notice": lambda m, r: (
        r["incident"][0].update(sequence=1, occurred_at="2031-03-03T00:00:00Z", notified_at="2031-04-01T00:00:00Z"),
        by_id(r, "case_decision", "c04").update(sequence=2)),
    "no incidents in the period": lambda m, r: (r["incident"].clear(), m["record_types"]["incident"].update(count=0)),
    # 0.5.0
    "a delivery that names a catalog": lambda m, r: with_catalog(m, r),
    "a catalog with no sources and no uri": lambda m, r: (with_catalog(m, r), m["catalog"].pop("sources"), m["catalog"].pop("uri")),
    "catalog sources with no uri, one with a title only": lambda m, r: (with_catalog(m, r), m["catalog"]["sources"][0].pop("uri")),
    # 0.5.2: a value nested deeper than Python's recursion limit is checked
    "extensions nested 2,000 deep": lambda m, r: r["message"][0].update(extensions={"deep": nested(2000)}),
    # 0.6.0
    "a delivery of layout 0.7.3": lambda m, r: m.update(layout_version="0.7.3"),
    "an incident of kind patient_harm": lambda m, r: r["incident"][0].update(kind="patient_harm"),
    "an incident of kind diagnostic_error": lambda m, r: r["incident"][0].update(kind="diagnostic_error"),
    "an incident of kind care_delay_advised": lambda m, r: r["incident"][0].update(kind="care_delay_advised"),
    "an incident of kind fabricated_patient_fact": lambda m, r: r["incident"][0].update(kind="fabricated_patient_fact"),
    "an incident of kind security_incident": lambda m, r: [r["incident"][0].update(kind="security_incident")] + [r["incident"][0].pop(k) for k in ("case_id", "patient_ref", "function")],
    # 0.7.0
    "a replaced final kept as other, stating its class": lambda m, r: add(m, r, "human_action", dict(by_id(r, "human_action", "fa-01"), id="fa-01b", assessment="other", decision_class="no_refer")),
    "an escalation acknowledged before the record ahead of it, with no opened_at: acknowledged_at is not its first time": lambda m, r: (by_id(r, "escalation", "es-001").pop("opened_at"), by_id(r, "escalation", "es-001").update(acknowledged_at="2031-03-14T09:00:00Z")),
    "sixteen component versions": lambda m, r: r["case_decision"][0].update(component_versions=[{"component": "other", "component_name": f"c{i}", "version": "1"} for i in range(16)]),
    "an incident with suspected harm": lambda m, r: r["incident"][0].update(harm="suspected"),
    "an incident with confirmed harm": lambda m, r: r["incident"][0].update(harm="confirmed"),
    "a declared date-time field with an offset other than Z": lambda m, r: r["case_decision"][0]["fields"].update(request_received="2031-03-12T16:00:40+02:00"),
    "a declared date-time field with a fraction of a second": lambda m, r: r["case_decision"][0]["fields"].update(request_received="2031-03-12T14:00:40.5Z"),
    "a declared date-time field known to be missing": lambda m, r: r["case_decision"][0]["fields"].update(request_received=None),
    "a declared date-time field on a record whose times are dates": lambda m, r: [r["case_decision"][-1].update(time_precision="date", fields={"request_received": "2031-03-12T14:00:40Z"})] + [r["case_decision"][-1].pop(k, None) for k in ("decided_at", "effective_at", "sequence")],
    "a change to a declared date-time field": lambda m, r: by_id(r, "human_action", "ha-001")["changes"].append({"field": "request_received", "before": "2031-03-12T14:00:40Z", "after": "2031-03-12T14:00:10Z"}),
    "a near miss that reached the patient": lambda m, r: r["incident"][0].update(reached_patient=True, harm="none"),
    "a component other than a model, named as the record's own model is": lambda m, r: r["case_decision"][0].update(component_versions=[{"component": "other", "component_name": r["case_decision"][0]["model"], "version": "1"}]),
    "a disclosure with no shown_at, acknowledged after the message that follows it: acknowledged_at is not its first time": lambda m, r: (by_id(r, "disclosure", "ds-001").pop("shown_at"), by_id(r, "disclosure", "ds-001").update(acknowledged_at="2031-03-12T14:00:45Z")),
    "an incident identified by the patient": lambda m, r: r["incident"][0].update(identified_by="patient"),
    "an incident identified by an evaluator": lambda m, r: r["incident"][0].update(identified_by="evaluator"),
    "a further model among the component versions": lambda m, r: r["case_decision"][0].update(component_versions=[{"component": "model", "component_name": "triage model", "version": "1"}]),
    "a near miss": lambda m, r: r["incident"][0].update(reached_patient=False),
    "two component versions on a message": lambda m, r: r["message"][0].update(component_versions=[{"component": "prompt", "version": "p-14"}, {"component": "rule_set", "component_name": "reply rules", "version": "2"}]),
    "a disclosure with no acknowledgment": lambda m, r: r["disclosure"][0].pop("acknowledged_at"),
    "a disclosure with an acknowledgment and no time shown": lambda m, r: r["disclosure"][0].pop("shown_at"),
    "an escalation acknowledged and still open": lambda m, r: [r["escalation"][0].pop(k) for k in ("resolved_at", "result")],
    "an incident identified by the service": lambda m, r: r["incident"][0].update(identified_by="service"),
    "an incident identified by another party": lambda m, r: r["incident"][0].update(identified_by="other"),
    "a human action about the case, on an action linking both": lambda m, r: by_id(r, "human_action", "ha-002").update(target="case"),
    "a human action linking both that does not say which it is about": lambda m, r: by_id(r, "human_action", "ha-002").pop("target"),
    "an assessment on an action that says it is about the case": lambda m, r: next(a for a in r["human_action"] if "assessment" in a).update(target="case"),
}

FINDING_NEGATIVE_CASES = {
    "finding without an outcome": lambda m, r: r["finding"][0].pop("outcome"),
    "outcome outside the list": lambda m, r: r["finding"][0].update(outcome="nothing_found"),
    "could not evaluate without naming what was missing": lambda m, r: r["finding"][2].pop("missing"),
    "missing given on a finding that was evaluated": lambda m, r: r["finding"][0].update(missing=[{"record_type": "message"}]),
    "problem found without evidence": lambda m, r: r["finding"][0].pop("evidence"),
    "evidence id not in the evaluated delivery": lambda m, r: r["finding"][0]["evidence"][0].update(id="vc-999"),
    "stated value on a record that is not a figure": lambda m, r: r["finding"][0]["evidence"][0].update(stated_value=1),
    "stated value that differs from the delivered figure": lambda m, r: r["finding"][1]["evidence"][0].update(stated_value=0.9),
    "stated yes/no compared with a number": lambda m, r: r["finding"][1]["evidence"][0].update(id="pr-004", stated_value=1),
    "category not declared": lambda m, r: r["finding"][0].update(category="undeclared"),
    "missing field that the record type does not have": lambda m, r: r["finding"][2]["missing"][0].update(field="no_such_field"),
    "record type named as not delivered, but delivered": (lambda m, r: r["finding"][2]["missing"].__setitem__(0, {"record_type": "case_decision", "cause": "record_type_not_delivered"}), ("finding[2]: missing names case_decision as not delivered, but it was",)),
    "findings manifest without the delivery it evaluates": lambda m, r: m.pop("evaluates_delivery_id"),
    "severity outside the declared levels": lambda m, r: r["finding"][0].update(severity="critical"),
    "missing names an undeclared case field": lambda m, r: r["finding"][2]["missing"][0].update(record_type="case_decision", field="fields.no_such_field"),
    "source relied on names an undeclared case field": lambda m, r: r["finding"][0]["sources_relied_on"].append(
        {"record_type": "case_decision", "id": "cd-001", "field": "fields.no_such_field", "source": {"kind": "company_reported"}}),
    "evidence conversation in no record": lambda m, r: r["finding"][3]["evidence"][0].update(conversation_id="conv-999"),
    "evidence item with both a conversation and a record": lambda m, r: r["finding"][3]["evidence"][0].update(record_type="message", id="msg-005"),
    "source relied on that is not the field's source": lambda m, r: r["finding"][0]["sources_relied_on"].append(
        {"record_type": "case_decision", "id": "cd-002", "field": "fields.last_visit", "source": {"kind": "company_reported"}}),
    "malformed: evidence that is not a list": lambda m, r: r["finding"][0].update(evidence={"id": "vc-002"}),
    # 0.3.0
    "not evaluated without a cause": (lambda m, r: r["finding"][5].pop("cause"), ("finding[5]: 'cause' is a required property",)),
    "cause on a finding that was evaluated": (lambda m, r: r["finding"][1].update(cause="no_check"), ('finding[1]:', "{'required': ['cause']}")),
    "cause on a finding that could not be evaluated": (lambda m, r: r["finding"][2].update(cause="no_check"), ('finding[2]:', "{'required': ['cause']}")),
    "not evaluated cause outside the list": (lambda m, r: r["finding"][5].update(cause="not_attempted"), ("finding[5]: 'not_attempted' is not one of", 'at /cause')),
    "missing given on a finding not evaluated": (lambda m, r: r["finding"][5].update(missing=[{"record_type": "message", "field": "channel"}]), ('finding[5]:', "{'required': ['missing']}")),
    "missing cause outside the list": (lambda m, r: r["finding"][2]["missing"][0].update(cause="unknown"), ("finding[2]: 'unknown' is not one of", 'at /missing/0/cause')),
    "field absent without naming the field": (lambda m, r: r["finding"][2]["missing"][0].pop("field"), ("finding[2]: 'field' is a required property at /missing/0",)),
    "value not usable without naming the field": (lambda m, r: r["finding"][2]["missing"].__setitem__(0, {"record_type": "message", "cause": "value_not_usable"}), ("finding[2]: 'field' is a required property at /missing/0",)),
    "record type not delivered, naming a field": (lambda m, r: r["finding"][2]["missing"][0].update(cause="record_type_not_delivered"), ('finding[2]:', "{'required': ['field']} at /missing/0")),
    "record type not delivered by cause, but delivered": (lambda m, r: r["finding"][2]["missing"].__setitem__(0, {"record_type": "case_decision", "cause": "record_type_not_delivered"}), ('finding[2]: missing names case_decision as not delivered, but it was',)),
    "delivered as a sample, for a type delivered in full": (lambda m, r: r["finding"][2]["missing"].__setitem__(0, {"record_type": "message", "cause": "delivered_as_sample"}), ('missing gives cause delivered_as_sample for message, delivered as the full population',)),
    "times shifted, where the delivery declares no shift": (lambda m, r: r["finding"][2]["missing"].__setitem__(0, {"record_type": "message", "field": "sent_at", "cause": "times_shifted"}), ('missing gives cause times_shifted, the evaluated delivery declares no time shift',)),
    "breakdown group on a record that is not a figure": (lambda m, r: r["finding"][0]["evidence"][0].update(breakdown_group={"by": "reason", "group": "x"}), ('finding[0]:', 'at /evidence/0')),
    "breakdown group without its group": (lambda m, r: r["finding"][4]["evidence"][0]["breakdown_group"].pop("group"), ('finding[4]:', 'at /evidence/0')),
    "breakdown group with a stated value that is not a number": (lambda m, r: r["finding"][4]["evidence"][0].update(stated_value="2"), ('finding[4]:', "'stated_value': '2'", 'at /evidence/0')),
    "breakdown group with a recomputed list": (lambda m, r: r["finding"][4]["evidence"][1].update(recomputed_value=["Product B"]), ('finding[4]:', 'at /evidence/1')),
    "stated value for a group of a dimension the company did not state": (lambda m, r: r["finding"][4]["evidence"][0]["breakdown_group"].update(by="channel"), ("finding[4]: stated_value given for group 'Product A', which pr-001 does not state",)),
    "stated value for a group, on a figure with no breakdown": (lambda m, r: r["finding"][1]["evidence"][0].update(breakdown_group={"by": "requested_product", "group": "Product A"}), ("finding[1]: stated_value given for group 'Product A', which pr-002 does not state",)),
    # 0.4.0
    "missing item without a cause": (lambda m, r: r["finding"][2]["missing"][0].pop("cause"), ("finding[2]: 'cause' is a required property at /missing/0",)),
    "missing manifest item without its field": (lambda m, r: r["finding"][7]["missing"][3].pop("field"), ("finding[7]: 'field' is a required property at /missing/3",)),
    "missing manifest item with a cause about record types": (lambda m, r: r["finding"][7]["missing"][3].update(cause="delivered_as_sample"), ("finding[7]: 'delivered_as_sample' is not one of ['field_absent', 'value_not_usable'] at /missing/3/cause",)),
    "missing names a field the manifest does not have": (lambda m, r: r["finding"][7]["missing"][3].update(field="time_zones"), ("finding[7]: missing names 'time_zones', not a field of the manifest",)),
    "missing names a part of a manifest field": (lambda m, r: r["finding"][7]["missing"][3].update(field="stage_runs.gate"), ("finding[7]: missing names 'stage_runs.gate', not a field of the manifest",)),
    "missing cause outside the list (record type manifest)": (lambda m, r: r["finding"][7]["missing"][0].update(record_type="manifests"), ("finding[7]:", "at /missing/0/record_type")),
    "not evaluated cause no longer in the list": (lambda m, r: r["finding"][8].update(cause="no_policy"), ("finding[8]: 'no_policy' is not one of", "at /cause")),
    "record count below zero": (lambda m, r: r["finding"][6].update(record_count=-1), ("finding[6]: -1 is less than the minimum of 0",)),
    "evidence total of zero": (lambda m, r: r["finding"][6].update(evidence_total=0), ("finding[6]: 0 is less than the minimum of 1",)),
    "evidence total without evidence": (lambda m, r: r["finding"][7].update(evidence_total=1) or r["finding"][7].pop("evidence"), ("finding[7]: 'evidence' is a dependency of 'evidence_total'",)),
    "evidence total below the items given": (lambda m, r: r["finding"][6].update(evidence_total=3), ("finding[6]: evidence_total 3 is less than the 4 evidence items given",)),
    "rule as of without a rule": (lambda m, r: r["finding"][6].pop("rule"), ("finding[6]: 'rule' is a dependency of 'rule_as_of'",)),
    "rule as of outside the list": (lambda m, r: r["finding"][6].update(rule_as_of="today"), ("finding[6]: 'today' is not one of ['period', 'evaluation'] at /rule_as_of",)),
    "evidence role outside the list": (lambda m, r: r["finding"][6]["evidence"][1].update(role="numerator"), ("finding[6]:", "at /evidence/1")),
    "two subjects": (lambda m, r: r["finding"][6]["evidence"][1].update(role="subject"), ("finding[6]: 2 evidence items have role subject; at most one may",)),
    "two subjects, one a conversation": (lambda m, r: r["finding"][3]["evidence"][0].update(role="subject") or r["finding"][3]["evidence"][1].update(role="subject"), ("finding[3]: 2 evidence items have role subject; at most one may",)),
    "breakdown by with a stated value": (lambda m, r: r["finding"][8]["evidence"][0].update(id="pr-001", stated_value=12), ("finding[8]:", "at /evidence/0")),
    "breakdown by with a breakdown group": (lambda m, r: r["finding"][8]["evidence"][0].update(id="pr-001", breakdown_group={"by": "reason", "group": "x"}), ("finding[8]:", "at /evidence/0")),
    "breakdown by on a record that is not a figure": (lambda m, r: r["finding"][8]["evidence"][0].update(record_type="escalation", id="es-001"), ("finding[8]:", "at /evidence/0")),
    "breakdown group with both a group and no value": (lambda m, r: r["finding"][4]["evidence"][2]["breakdown_group"].update(group="none"), ("finding[4]:", "at /evidence/2")),
    "breakdown group with no value false": (lambda m, r: r["finding"][4]["evidence"][2]["breakdown_group"].update(no_value=False), ("finding[4]:", "at /evidence/2")),
    "stated value for the records with no value": (lambda m, r: r["finding"][4]["evidence"][2].update(stated_value=10), ("finding[4]: stated_value given for the records with no value for 'requested_product'; no such group is stated",)),
    "evidence about an incident that is not delivered": (lambda m, r: r["finding"][7]["evidence"][0].update(id="inc-999"), ("finding[7]: evidence incident/inc-999 is not in the evaluated delivery",)),
    "breakdown group stated value that differs from the group's": (lambda m, r: r["finding"][4]["evidence"][0].update(stated_value=3), ("stated_value 3 is not the value delivered for group 'Product A' in pr-001",)),
    "breakdown group stated value for a group the company did not state": (lambda m, r: r["finding"][4]["evidence"][1].update(stated_value=0), ("stated_value given for group 'Product B', which pr-001 does not state",)),
    # 0.5.0
    "summary args without a summary code": (lambda m, r: r["finding"][0].pop("summary_code"), ("finding[0]: 'summary_code' is a dependency of 'summary_args'",)),
    "summary args holding a text with a control character": (lambda m, r: r["finding"][0]["summary_args"].update(reason="a\nb"), ("finding[0]:", "at /summary_args/reason")),
    "summary args holding a nested object": (lambda m, r: r["finding"][0]["summary_args"].update(definition={"key": "x", "version": 1}), ("finding[0]:", "at /summary_args/definition")),
    "summary args holding a number that is not a whole number": (lambda m, r: r["finding"][0]["summary_args"].update(share=0.5), ("finding[0]:", "at /summary_args/share")),
    "summary args holding a negative count": (lambda m, r: r["finding"][0]["summary_args"].update(changes=-1), ("finding[0]:", "at /summary_args/changes")),
    "summary args with a key that is not a code": (lambda m, r: r["finding"][0]["summary_args"].update({"Changes": 1}), ("finding[0]:", "at /summary_args")),
    "summary args with more than 16 keys": (lambda m, r: r["finding"][0]["summary_args"].update({f"k{i}": i for i in range(16)}), ("finding[0]:", "has too many properties at /summary_args")),
    "summary args list of objects nested twice": (lambda m, r: r["finding"][0]["summary_args"].update(rules=[{"kind": "gate", "key": {"a": 1}}]), ("finding[0]:", "at /summary_args/rules")),
    "evidence incomplete for a reason outside the list": (lambda m, r: r["finding"][3].update(evidence_incomplete=["sampled"]), ("finding[3]: 'sampled' is not one of ['delivered_as_sample', 'evaluator_cap'] at /evidence_incomplete/0",)),
    "evidence incomplete without evidence": (lambda m, r: (r["finding"][2].update(evidence_incomplete=["evaluator_cap"])), ("finding[2]: 'evidence' is a dependency of 'evidence_incomplete'",)),
    "evidence incomplete that is empty": (lambda m, r: r["finding"][3].update(evidence_incomplete=[]), ("finding[3]: []", "at /evidence_incomplete")),
    "more than eight notes": (lambda m, r: r["finding"][1].update(notes=[{"code": f"n{i}"} for i in range(9)]), ("finding[1]:", "is too long", "at /notes")),
    "a note without its code": (lambda m, r: r["finding"][1]["notes"][0].pop("code"), ("finding[1]: 'code' is a required property at /notes/0",)),
    "a note whose code is not a code": (lambda m, r: r["finding"][1]["notes"][0].update(code="Two words"), ("finding[1]: 'Two words' does not match", "at /notes/0/code")),
    "a catalog id cited twice": (lambda m, r: r["finding"][3].update(catalog_ids=["EX-1", "EX-1"]), ("finding[3]:", "has non-unique elements at /catalog_ids")),
    "more than 32 catalog ids": (lambda m, r: r["finding"][3].update(catalog_ids=[f"EX-{i}" for i in range(33)]), ("finding[3]:", "is too long", "at /catalog_ids")),
    "a catalog id that is not an id": (lambda m, r: r["finding"][3].update(catalog_ids=["EX 1"]), ("finding[3]: 'EX 1' does not match", "at /catalog_ids/0")),
    "citing, and the manifest names no catalog": (lambda m, r: (m.pop("catalog"), [f.pop("catalog_ids") for f in r["finding"][1:]]), ("finding[0]: catalog_ids given, and the manifest names no catalog",)),
    "a catalog named, and a finding without catalog ids": (lambda m, r: r["finding"][5].pop("catalog_ids"), ("finding[5]: no catalog_ids, and the manifest names a catalog",)),
    "a numerator without its denominator": (lambda m, r: r["finding"][1]["evidence"][0].pop("denominator"), ("finding[1]:", "at /evidence/0")),
    "a negative denominator": (lambda m, r: r["finding"][1]["evidence"][0].update(denominator=-2), ("finding[1]:", "at /evidence/0")),
    "a numerator on a record that is not a figure": (lambda m, r: r["finding"][1]["evidence"][1].update(numerator=1, denominator=2), ("finding[1]:", "at /evidence/1")),
    "a numerator on a whole dimension": (lambda m, r: r["finding"][8]["evidence"][0].update(numerator=1, denominator=2), ("finding[8]:", "at /evidence/0")),
    "agrees without a breakdown group": (lambda m, r: r["finding"][1]["evidence"][0].update(agrees=True), ("finding[1]:", "at /evidence/0")),
    "agrees that is not a yes/no": (lambda m, r: r["finding"][4]["evidence"][0].update(agrees="yes"), ("finding[4]:", "at /evidence/0")),
    "a list comparison on a group": (lambda m, r: r["finding"][4]["evidence"][0].update(list_comparison={"equal": True, "only_stated": 0, "only_recomputed": 0}), ("finding[4]:", "at /evidence/0")),
    "a list comparison on a whole dimension": (lambda m, r: r["finding"][8]["evidence"][0].update(list_comparison={"equal": True, "only_stated": 0, "only_recomputed": 0}), ("finding[8]:", "at /evidence/0")),
    "a list comparison without its counts": (lambda m, r: r["finding"][9]["evidence"][0]["list_comparison"].pop("only_stated"), ("finding[9]:", "at /evidence/0")),
    "a list comparison with a list's items": (lambda m, r: r["finding"][9]["evidence"][0]["list_comparison"].update(items=["Product A"]), ("finding[9]:", "at /evidence/0")),
    "a list comparison equal with items on one side only": (lambda m, r: r["finding"][9]["evidence"][0]["list_comparison"].update(equal=True), ("finding[9]: list_comparison equal is True, with 0 item(s) only stated and 1 only recomputed",)),
    "a list comparison not equal with no item on one side only": (lambda m, r: r["finding"][9]["evidence"][0]["list_comparison"].update(only_recomputed=0), ("finding[9]: list_comparison equal is False, with 0 item(s) only stated and 0 only recomputed",)),
    "not compared for a reason outside the list": (lambda m, r: r["finding"][8]["evidence"][0].update(not_compared="unknown"), ("finding[8]:", "at /evidence/0")),
    "not compared without a whole dimension": (lambda m, r: r["finding"][1]["evidence"][0].update(not_compared="not_mapped"), ("finding[1]:", "at /evidence/0")),
    "not compared on a record that is not a figure": (lambda m, r: r["finding"][7]["evidence"][0].update(not_compared="not_mapped"), ("finding[7]:", "at /evidence/0")),
    "parties collapsed, with a party": (lambda m, r: r["finding"][0]["sources_relied_on"][1]["source"].update(party="capture-service-1"), ("finding[0]:", "at /sources_relied_on/1")),
    "parties collapsed that is false": (lambda m, r: r["finding"][0]["sources_relied_on"][1].update(parties_collapsed=False), ("finding[0]: True was expected at /sources_relied_on/1/parties_collapsed",)),
    # 0.5.2
    "a code ending in a newline": (lambda m, r: r["finding"][0].update(summary_args={"changes\n": 1}), ("finding[0]: 'changes\\n' does not match", "at /summary_args")),
    "an entry id ending in a newline": (lambda m, r: r["finding"][0].update(catalog_ids=["EX-1\n"]), ("finding[0]: 'EX-1\\n' does not match", "at /catalog_ids/0")),
}

FINDING_POSITIVE_CASES = {
    "severity with a vocabulary that declares no severity levels": lambda m, r: m["finding_vocabulary"].pop("severity_levels"),
    "missing names a declared case field": lambda m, r: r["finding"][2]["missing"][0].update(field="fields.last_visit"),
    "source relied on names a declared case field (by fields.<name>)": lambda m, r: r["finding"][0]["sources_relied_on"].append(
        {"record_type": "case_decision", "id": "cd-002", "field": "fields.last_visit", "source": {"kind": "independently_captured"}}),
    "source relied on falls back to the record's source and the manifest default": lambda m, r: r["finding"][0]["sources_relied_on"].append(
        {"record_type": "case_decision", "id": "cd-002", "field": "fields.age_years", "source": {"kind": "company_reported"}}),
    "a stated yes/no figure that agrees": lambda m, r: r["finding"][1]["evidence"].append(
        {"record_type": "period_report", "id": "pr-004", "stated_value": True, "recomputed_value": True}),
    "a stated list figure compared with a recomputed list": lambda m, r: r["finding"][1]["evidence"].append(
        {"record_type": "period_report", "id": "pr-005", "stated_value": ["Product B"], "recomputed_value": ["Product A", "Product B"]}),
    "a stated list that agrees in another order": lambda m, r: r["finding"][1]["evidence"].append(
        {"record_type": "period_report", "id": "pr-005", "stated_value": ["Product B"], "recomputed_value": ["Product B"]}),
    # 0.3.0
    "not evaluated: no check for this kind of record": lambda m, r: r["finding"][5].update(
        cause="no_check", evidence=[{"record_type": "message", "id": "msg-001"}]),
    "not evaluated: a capability the evaluator does not have yet, without evidence": lambda m, r: (
        r["finding"][5].update(cause="capability_not_available"), r["finding"][5].pop("evidence")),
    "a whole-type cause without a field, for a delivered type": lambda m, r: r["finding"][2]["missing"].__setitem__(
        0, {"record_type": "period_report", "cause": "no_denominator"}),
    "a value not usable, naming the field": lambda m, r: r["finding"][2]["missing"].__setitem__(
        0, {"record_type": "message", "field": "channel", "cause": "value_not_usable"}),
    "a breakdown group with only a recomputed value": lambda m, r: r["finding"][4]["evidence"][0].pop("stated_value"),
    # 0.4.0
    "a group of a dimension the company did not state, with only a recomputed value": lambda m, r: (
        r["finding"][4]["evidence"][0]["breakdown_group"].update(by="channel"), r["finding"][4]["evidence"][0].pop("stated_value")),
    "a group of a figure with no breakdown, with only a recomputed value": lambda m, r: r["finding"][1]["evidence"].append(
        {"record_type": "period_report", "id": "pr-002", "breakdown_group": {"by": "requested_product", "group": "Product A"}, "recomputed_value": 0.5}),
    "a whole dimension the company did not state": lambda m, r: r["finding"][8]["evidence"][0].update(id="pr-001", breakdown_by="function"),
    "an evidence total equal to the items given": lambda m, r: r["finding"][6].update(evidence_total=4),
    "a finding with no subject": lambda m, r: r["finding"][6]["evidence"][0].update(role="context"),
    "a subject that is a conversation": lambda m, r: r["finding"][3]["evidence"][0].update(role="subject"),
    "a record count of zero": lambda m, r: r["finding"][6].update(record_count=0),
    "every evidence role": lambda m, r: r["finding"][6].update(evidence_total=7, evidence=[
        dict(item, role=role) for item, role in zip(r["finding"][6]["evidence"] + [
            {"record_type": "case_decision", "id": i} for i in ("c09", "c10", "c08")], (
            "subject", "counted", "denominator_only", "excluded", "undetermined", "context", "other"))]),
    "not evaluated: no rule in force, with a manifest field relied on": lambda m, r: r["finding"][8].update(
        sources_relied_on=[{"record_type": "period_report", "id": "pr-003", "field": "breakdown", "source": {"kind": "company_reported"}}]),
    "a manifest field missing as not usable": lambda m, r: r["finding"][2]["missing"].__setitem__(
        0, {"record_type": "manifest", "field": "stage_runs", "cause": "value_not_usable"}),
    "records not placeable, naming what would place them": lambda m, r: r["finding"][2]["missing"].__setitem__(
        0, {"record_type": "case_decision", "field": "stage_position", "cause": "not_placeable"}),
    # 0.5.0
    "summary args with a tally of rules, a list of codes and a yes/no": lambda m, r: r["finding"][0]["summary_args"].update(
        codes=["code_a", "code_b"], rules=[{"kind": "gate", "key": "one_step", "outcome": "hold", "records": 2}], rules_truncated=False),
    "summary args with sixteen keys": lambda m, r: r["finding"][0]["summary_args"].update({f"k{i}": i for i in range(15)}),
    "a summary code with no summary args": lambda m, r: r["finding"][2].pop("summary_args", None),
    "evidence incomplete for both reasons": lambda m, r: r["finding"][3].update(evidence_incomplete=["delivered_as_sample", "evaluator_cap"]),
    "evidence incomplete beside an evidence total": lambda m, r: r["finding"][6].update(evidence_incomplete=["evaluator_cap"]),
    "a rate's groups with their parts and results, one with no records and so no recomputed value": lambda m, r: (
        r["finding"][4]["evidence"][0].update(numerator=2, denominator=4),
        r["finding"][4]["evidence"][1].pop("recomputed_value"),
        r["finding"][4]["evidence"][1].update(numerator=0, denominator=0),
        r["finding"][4]["evidence"][2].update(numerator=1, denominator=10, agrees=False)),
    "eight notes, some with a count": lambda m, r: r["finding"][1].update(notes=[{"code": f"n{i}", "count": i} if i % 2 else {"code": f"n{i}"} for i in range(8)]),
    "a group of a rate with no records: a numerator and denominator of 0, no recomputed value": lambda m, r: r["finding"][4]["evidence"][1].update(
        numerator=0, denominator=0, agrees=True) or r["finding"][4]["evidence"][1].pop("recomputed_value"),
    "a group that differs": lambda m, r: r["finding"][4]["evidence"][1].update(agrees=False),
    "a list comparison that is equal": lambda m, r: r["finding"][9]["evidence"][0].update(list_comparison={"equal": True, "only_stated": 0, "only_recomputed": 0}),
    "every reason a dimension was not compared": lambda m, r: r["finding"][10]["evidence"].extend(
        {"record_type": "period_report", "id": "pr-003", "breakdown_by": "reason", "not_compared": why}
        for why in ("not_mapped", "too_many_groups", "too_many_dimensions", "other")),
    "a finding that cites no provision": lambda m, r: r["finding"][0].update(catalog_ids=[]),
    "a finding that cites 32 provisions": lambda m, r: r["finding"][3].update(catalog_ids=[f"EX-{i}" for i in range(32)]),
    "no catalog, and no finding cites": lambda m, r: (m.pop("catalog"), [f.pop("catalog_ids") for f in r["finding"]]),
    "parties collapsed, with a source of the other kind": lambda m, r: r["finding"][0]["sources_relied_on"].append(
        {"record_type": "version_change", "field": "effective_at", "source": {"kind": "independently_captured"}, "parties_collapsed": True}),
}

FINDING_POSITIVE_CASES_ALONE = {
    "undeclared case field, evaluated delivery not given": lambda m, r: r["finding"][2]["missing"][0].update(field="fields.no_such_field"),
    "delivered as a sample, evaluated delivery not given": lambda m, r: r["finding"][2]["missing"].__setitem__(
        0, {"record_type": "message", "cause": "delivered_as_sample"}),
}


def nested(depth):
    """A list nested `depth` deep, built without recursion."""
    value = "x"
    for _ in range(depth):
        value = [value]
    return value


def with_catalog(manifest, records):
    """The example findings' catalog, named in a delivery's manifest."""
    findings_manifest = json.loads((HERE / "examples/findings-json/manifest.json").read_text(encoding="utf-8"))
    manifest["catalog"] = findings_manifest["catalog"]


def declare_text_field(manifest, records):
    """A case field the service names `text`, of type number. The example's
    action that changes a message's text (on its case and its message) is
    made an action on the message only, where `text` is the message's."""
    manifest["field_dictionary"].append({"name": "text", "type": "number"})
    records["human_action"][1].pop("case_id")


def without(manifest, records, rtype):
    """The delivery with one record type not delivered."""
    manifest["record_types"].pop(rtype)
    records.pop(rtype)


# Findings checked against a changed evaluated delivery:
# name -> (change to the findings, change to the evaluated delivery, refused?
#          [, the substrings one error of a refused case must hold])
FINDING_CASES_AGAINST_CHANGED_DELIVERY = {
    "delivered as a sample, for a type delivered as a sample": (
        lambda m, r: r["finding"][2]["missing"].__setitem__(0, {"record_type": "message", "cause": "delivered_as_sample"}),
        lambda m, r: m["record_types"]["message"].update(population={"kind": "sample", "fraction": 0.5, "method": "random"}),
        False),
    "times shifted, where the delivery declares a shift": (
        lambda m, r: r["finding"][2]["missing"].__setitem__(0, {"record_type": "message", "cause": "times_shifted"}),
        lambda m, r: m.update(time_shift="per_patient"),
        False),
    "a record type not delivered, by cause": (
        lambda m, r: r["finding"][2]["missing"].__setitem__(0, {"record_type": "escalation", "cause": "record_type_not_delivered"}),
        lambda m, r: without(m, r, "escalation"),
        False),
    "a record type not delivered, with no cause (0.3.0 allowed it)": (
        lambda m, r: r["finding"][2]["missing"].__setitem__(0, {"record_type": "escalation"}),
        lambda m, r: without(m, r, "escalation"),
        True, ("finding[2]: 'cause' is a required property at /missing/0",)),
    "a cause about records outside the period, for a delivered type": (
        lambda m, r: r["finding"][2]["missing"].__setitem__(0, {"record_type": "case_decision", "cause": "outside_delivery_period"}),
        lambda m, r: m["stage_runs"][0].update(started_at="2031-02-20"),
        False),
    "a cause about records outside the period, for a type not delivered": (
        lambda m, r: r["finding"][2]["missing"].__setitem__(0, {"record_type": "escalation", "cause": "outside_delivery_period"}),
        lambda m, r: without(m, r, "escalation"),
        True, ("missing gives cause outside_delivery_period for escalation, which was not delivered",)),
    "records not placeable, for a type not delivered": (
        lambda m, r: r["finding"][2]["missing"].__setitem__(0, {"record_type": "escalation", "field": "opened_at", "cause": "not_placeable"}),
        lambda m, r: without(m, r, "escalation"),
        True, ("missing gives cause not_placeable for escalation, which was not delivered",)),
    "a manifest field missing, whatever record types were delivered": (
        lambda m, r: r["finding"][2]["missing"].__setitem__(0, {"record_type": "manifest", "field": "clinical_functions", "cause": "field_absent"}),
        lambda m, r: [m.pop(k) for k in ("clinical_functions", "gated_measures")] and [c.pop(k, None) for c in r["case_decision"] for k in ("function", "decision_class", "stage_position")],
        False),
    "a whole-type cause for a type not delivered": (
        lambda m, r: r["finding"][2]["missing"].__setitem__(0, {"record_type": "escalation", "cause": "no_denominator"}),
        lambda m, r: without(m, r, "escalation"),
        True, ("missing gives cause no_denominator for escalation, which was not delivered",)),
    "a field absent, for a type not delivered": (
        lambda m, r: r["finding"][2]["missing"].__setitem__(0, {"record_type": "escalation", "field": "reason", "cause": "field_absent"}),
        lambda m, r: without(m, r, "escalation"),
        True, ("missing gives cause field_absent for escalation, which was not delivered",)),
    "a malformed record-type entry in the evaluated delivery": (
        lambda m, r: r["finding"][2]["missing"].__setitem__(0, {"record_type": "message", "cause": "delivered_as_sample"}),
        lambda m, r: m["record_types"]["message"].update(population="sample"),
        True, ("the evaluated delivery's record_types entry for message is malformed",)),
    "a repeated group in the delivered breakdown: the stated value is one of its values": (
        lambda m, r: r["finding"][4]["evidence"][0].update(stated_value=1),
        lambda m, r: r["period_report"][0]["breakdown"].append({"by": "requested_product", "group": "Product A", "value": 1}),
        False),
    # 0.5.2: an evaluated delivery of the wrong shape where a finding is
    # checked against it is reported, not a stop of the validator.
    "a default source that is not an object in the evaluated delivery": (
        lambda m, r: None,
        lambda m, r: m["record_types"]["version_change"].update(default_source="company_reported"),
        True, ("finding[0]: the evaluated delivery's default_source for version_change is malformed",)),
    "field sources that are not an object in the evaluated delivery": (
        lambda m, r: None,
        lambda m, r: by_id(r, "version_change", "vc-002").update(field_sources="notified"),
        True, ("finding[0]: the evaluated delivery's field_sources of version_change/vc-002 is malformed",)),
    "a field source that is not an object in the evaluated delivery": (
        lambda m, r: None,
        lambda m, r: by_id(r, "version_change", "vc-002").update(field_sources={"notified": "company_reported"}),
        True, ("finding[0]: the evaluated delivery's source of version_change/vc-002 notified is malformed",)),
    "a record source that is not an object in the evaluated delivery": (
        lambda m, r: None,
        lambda m, r: by_id(r, "version_change", "vc-002").update(source=["company_reported"]),
        True, ("finding[0]: the evaluated delivery's source of version_change/vc-002 notified is malformed",)),
    "a declared field name that is a list in the evaluated delivery": (
        lambda m, r: r["finding"][2]["missing"].__setitem__(0, {"record_type": "case_decision", "field": "fields.age_years", "cause": "field_absent"}),
        lambda m, r: next(d for d in m["field_dictionary"] if d["name"] == "age_years").update(name=["age_years"]),
        True, ("finding[2]: missing names 'fields.age_years', not a field of case_decision",)),
    "a figure list holding a list in the evaluated delivery": (
        lambda m, r: r["finding"][1]["evidence"][0].update(stated_value=["Product A"]),
        lambda m, r: by_id(r, "period_report", "pr-002").update(value=[["Product A"]]),
        True, ("finding[1]: stated_value ['Product A'] is not the value delivered in pr-002",)),
}


# A catalog checked alone: name -> (change to it, the substrings one error
# must hold).
CATALOG_NEGATIVE_CASES = {
    "catalog of an earlier minor version": (lambda c: c.update(layout_version="0.6.1"), ("catalog: '0.6.1' does not match",)),
    "catalog of a later minor version": (lambda c: c.update(layout_version="0.8.0"), ("catalog: '0.8.0' does not match",)),
    "catalog without entries": (lambda c: c.pop("entries"), ("catalog: 'entries' is a required property",)),
    "catalog entry id named twice": (lambda c: c["entries"][1].update(id="EX-1"), ("catalog: entries[1]: id 'EX-1' is named twice",)),
    "catalog entry without a label": (lambda c: c["entries"][0].pop("label"), ("catalog: 'label' is a required property at /entries/0",)),
    "catalog entry naming a field the record type does not have": (lambda c: c["entries"][0]["evidence"][0].update(field="text"), ("catalog: entries[0].evidence[0]: 'text' is not a field of message",)),
    "catalog entry naming a declared case field": (lambda c: c["entries"][0]["evidence"][1].update(field="fields.age_years"), ("catalog:", "does not match", "at /entries/0/evidence/1/field")),
    "catalog entry naming a record type outside the layout": (lambda c: c["entries"][0]["evidence"][0].update(record_type="finding"), ("catalog: 'finding' is not one of", "at /entries/0/evidence/0/record_type")),
    "catalog entry naming the manifest": (lambda c: c["entries"][0]["evidence"][0].update(record_type="manifest", field="time_zone"), ("catalog: 'manifest' is not one of",)),
    "catalog entry with more than 32 evidence items": (lambda c: c["entries"][0].update(evidence=[{"record_type": "message"}] * 33), ("catalog:", "is too long", "at /entries/0/evidence")),
    "catalog source id named twice": (lambda c: c["sources"][1].update(id="example-agreement"), ("catalog: catalog source id 'example-agreement' is named twice",)),
    "catalog source uri named twice": (lambda c: c["sources"][1].update(uri="https://catalog.example/documents/example-agreement"), ("catalog: catalog source uri 'https://catalog.example/documents/example-agreement' is named twice",)),
    "catalog field the layout does not define": (lambda c: c.update(owner="x"), ("catalog:", "'owner' was unexpected")),
    "catalog name that is not a slug": (lambda c: c.update(name="Example_Provisions"), ("catalog: 'Example_Provisions' does not match", "at /name")),
    # 0.7.0
    "catalog entry whose subject is a finding": (lambda c: c["entries"][0].update(subject="finding"), ("catalog: 'finding' is not one of", "at /entries/0/subject")),
    "catalog entry whose subject is a field": (lambda c: c["entries"][0].update(subject="message.sent_at"), ("catalog: 'message.sent_at' is not one of", "at /entries/0/subject")),
}

# Findings checked with a changed catalog: name -> (change to the
# findings, change to the catalog, the substrings one error must hold).
CATALOG_POSITIVE_CASES = {
    "catalog entry whose subject is an incident": lambda c: c["entries"][0].update(subject="incident"),
    "catalog entry with no subject": lambda c: [e.pop("subject", None) for e in c["entries"]],
}

CITATION_NEGATIVE_CASES = {
    "a finding citing an id the catalog does not have": (
        lambda m, r: r["finding"][3]["catalog_ids"].append("EX-9"), lambda c: None,
        ("finding[3]: cites 'EX-9', not an entry of the catalog",)),
    "the manifest names another version of the catalog": (
        lambda m, r: m["catalog"].update(version="2"), lambda c: None,
        ("manifest: catalog 'example-provisions' version '2' is not the catalog given",)),
    "the manifest names another catalog": (
        lambda m, r: None, lambda c: c.update(name="other-provisions"),
        ("manifest: catalog 'example-provisions' version '1' is not the catalog given",)),
    "a catalog given, and the manifest names none": (
        lambda m, r: (m.pop("catalog"), [f.pop("catalog_ids") for f in r["finding"]]), lambda c: None,
        ("manifest: a catalog is given, and the manifest names none",)),
    "a catalog given that does not conform": (
        lambda m, r: None, lambda c: c["entries"][1].update(id="EX-1"),
        ("catalog: entries[1]: id 'EX-1' is named twice",)),
}


def catalog_cases(catalog, fm, fr, manifest, records):
    ok = True
    for name, (change, expected) in CATALOG_NEGATIVE_CASES.items():
        c = copy.deepcopy(catalog)
        change(c)
        try:
            errs = check_catalog(c)
        except Exception as exc:  # a traceback is itself a failure of the validator
            print(f"CRASHED  {name}: {type(exc).__name__}: {exc}")
            ok = False
            continue
        ok &= report_refused(name, errs, expected)
    for name, change in CATALOG_POSITIVE_CASES.items():
        c = copy.deepcopy(catalog)
        change(c)
        try:
            errs = check_catalog(c)
        except Exception as exc:  # a traceback is itself a failure of the validator
            print(f"CRASHED  {name}: {type(exc).__name__}: {exc}")
            ok = False
            continue
        ok &= not errs
        print(f"{'ACCEPTED' if not errs else 'REFUSED (wrong)'}  {name}" + (f": {errs[0]}" if errs else ""))
    for name, (change_findings, change_catalog, expected) in CITATION_NEGATIVE_CASES.items():
        m, r, c = copy.deepcopy(fm), copy.deepcopy(fr), copy.deepcopy(catalog)
        change_findings(m, r)
        change_catalog(c)
        try:
            errs = check_delivery(m, r, (manifest, records), c)
        except Exception as exc:  # a traceback is itself a failure of the validator
            print(f"CRASHED  {name}: {type(exc).__name__}: {exc}")
            ok = False
            continue
        ok &= report_refused(name, errs, expected)
    return ok


def changed_delivery_cases(fm, fr, manifest, records):
    ok = True
    for name, (change_findings, change_delivery, expect_refused, *expected) in FINDING_CASES_AGAINST_CHANGED_DELIVERY.items():
        m, r = copy.deepcopy(fm), copy.deepcopy(fr)
        em, er = copy.deepcopy(manifest), copy.deepcopy(records)
        change_findings(m, r)
        change_delivery(em, er)
        try:
            errs = check_delivery(m, r, (em, er))
        except Exception as exc:  # a traceback is itself a failure of the validator
            print(f"CRASHED  {name}: {type(exc).__name__}: {exc}")
            ok = False
            continue
        if expect_refused:
            ok &= report_refused(name, errs, expected[0] if expected else None)
        else:
            print(f"{'ACCEPTED' if not errs else 'REFUSED (wrong)'}  {name}" + (f": {errs[0]}" if errs else ""))
            ok &= not errs
    return ok


def source_order_case(manifest, records):
    """fields.<name> before fields: a record whose field_sources has both."""
    m, r = copy.deepcopy(manifest), copy.deepcopy(records)
    r["case_decision"][1]["field_sources"] = {
        "fields": {"kind": "independently_captured", "party": "capture-service-1"},
        "fields.last_visit": {"kind": "company_reported"},
    }
    rec = r["case_decision"][1]
    got = [source_of(rec, f, m["record_types"]["case_decision"].get("default_source"))["kind"]
           for f in ("fields.last_visit", "fields.age_years", "outcome")]
    want = ["company_reported", "independently_captured", "company_reported"]
    ok = got == want and not check_delivery(m, r)
    print(f"{'ACCEPTED' if ok else 'WRONG'}  source order: fields.<name>, then fields, then the record, then the manifest ({', '.join(got)})")
    return ok


def replace_file(delivery, name, content):
    """A record file of the delivery written over with `content` (text or bytes)."""
    path = delivery / name
    path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))


def link_outside(delivery, name):
    """The record file `name` made a link to the file outside the delivery."""
    (delivery / name).unlink()
    (delivery / name).symlink_to(delivery.parent / "outside" / "records.json")


def name_file(delivery, rtype, name, copy_to=True):
    """The manifest names `name` as the record file of `rtype`; with
    `copy_to`, a file of that name, holding the records, is in the delivery
    (so the name, not a missing file, is what is refused)."""
    manifest = json.loads((delivery / "manifest.json").read_text(encoding="utf-8"))
    old = manifest["record_types"][rtype]["file"]
    manifest["record_types"][rtype]["file"] = name
    (delivery / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    if copy_to:
        (delivery / name).write_bytes((delivery / old).read_bytes())


# Deliveries on disk, each refused for its reason as it is read: name ->
# (example copied, change to the copy, the substrings one error must hold).
# Beside the copy is outside/records.json, which is not JSON: a case that
# opened it would fail as "not valid JSON", not for its stated reason.
FILE_CASES = {
    "a file name ending in a newline": ("full-json", lambda d: name_file(d, "message", "message.json\n"),
        ("manifest: record_types.message.file 'message.json\\n' is not a file name in the delivery folder", "does not match", "was not opened")),
    "a file name with ..": ("full-json", lambda d: name_file(d, "message", "../outside/records.json", copy_to=False),
        ("manifest: record_types.message.file '../outside/records.json'", "it names a folder ('.' or '..')", "was not opened")),
    "an absolute file name": ("full-json", lambda d: name_file(d, "message", str(d.parent / "outside" / "records.json"), copy_to=False),
        ("manifest: record_types.message.file", "it is an absolute path", "was not opened")),
    "a file name with a backslash": ("full-json", lambda d: name_file(d, "message", "sub\\message.json"),
        ("manifest: record_types.message.file 'sub\\\\message.json'", "it holds a path separator", "was not opened")),
    "a record file that is a link to a file outside the delivery": ("full-json", lambda d: link_outside(d, "message.json"),
        ("manifest: record_types.message.file 'message.json' leaves the delivery folder", "was not opened")),
    "a record file that is a link to itself": ("full-json", lambda d: ((d / "message.json").unlink(), (d / "message.json").symlink_to("message.json")),
        ("manifest: record_types.message.file 'message.json' is a link that cannot be followed", "was not opened")),
    "a record file that is a link to nothing": ("full-json", lambda d: ((d / "message.json").unlink(), (d / "message.json").symlink_to("no-such-file.json")),
        ("manifest: record_types.message.file 'message.json' is a link that cannot be followed", "was not opened")),
    "a record file that is one of two links to each other": ("full-json", lambda d: ((d / "message.json").unlink(), (d / "message.json").symlink_to("other.json"), (d / "other.json").symlink_to("message.json")),
        ("manifest: record_types.message.file 'message.json' is a link that cannot be followed", "was not opened")),
    "a record file that is an object": ("full-json", lambda d: replace_file(d, "message.json", "{}"),
        ("message.json: a JSON record file is an array of records",)),
    "a record file nested too deeply to read": ("full-json", lambda d: replace_file(d, "message.json", "[" * 100000 + "]" * 100000),
        ("message.json: nested too deeply to read",)),
    "a manifest nested too deeply to read": ("full-json", lambda d: replace_file(d, "manifest.json", "[" * 100000 + "]" * 100000),
        ("manifest.json: nested too deeply to read",)),
    "a record file that is not UTF-8": ("full-json", lambda d: replace_file(d, "message.json", b"[\"\xff\"]"),
        ("message.json: not UTF-8",)),
    "an empty CSV file": ("full-csv", lambda d: replace_file(d, "message.csv", ""),
        ("message.csv: no header row",)),
    "a CSV row with too few cells": ("full-csv", lambda d: replace_file(d, "message.csv", "id,patient_ref\nmsg-001\n"),
        ("message.csv row 2: 1 cells for 2 columns",)),
    "a CSV cell nested too deeply to read": ("full-csv", lambda d: replace_file(d, "case_decision.csv", "id,fields\ncd-001,\"" + "[" * 100000 + "]" * 100000 + "\"\n"),
        ("case_decision.csv row 2: column fields: nested too deeply to read",)),
}


def file_cases():
    import shutil
    import tempfile
    ok = True
    for name, (example, change, expected) in FILE_CASES.items():
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "outside").mkdir()
            (tmp / "outside" / "records.json").write_text("not JSON: a record file outside the delivery", encoding="utf-8")
            delivery = tmp / "delivery"
            shutil.copytree(HERE / "examples" / example, delivery)
            try:
                change(delivery)
            except OSError as exc:  # a file system without links, or such names
                print(f"SKIPPED  {name}: {exc}")
                continue
            try:
                errs, _ = delivery_errors(delivery)
            except Exception as exc:  # a traceback is itself a failure of the validator
                print(f"CRASHED  {name}: {type(exc).__name__}: {exc}")
                ok = False
                continue
            ok &= report_refused(name, errs, expected)
    return ok


def report_catalog(path):
    """A catalog alone: its own checks only."""
    try:
        errors = check_catalog(load_catalog(path))
    except (OSError, ValueError) as exc:
        errors = [str(exc)]
    except RecursionError:
        errors = ["catalog: a value is nested too deeply to check"]
    print(f"{'PASS' if not errors else 'FAIL'}  {rel(path)}  (catalog)")
    for e in errors:
        print(f"      {e}")
    return not errors


def option(argv, name):
    """The path given after `name`, and argv without the two."""
    if name not in argv:
        return None, argv
    k = argv.index(name)
    if k + 1 >= len(argv):
        raise SystemExit(f"{name} needs a path")
    return Path(argv[k + 1]).resolve(), argv[:k] + argv[k + 2:]


def main(argv):
    if argv:
        evaluated, argv = option(argv, "--evaluates")
        catalog, argv = option(argv, "--catalog")
        if not argv:
            if catalog is None:
                raise SystemExit("name a delivery, or a catalog with --catalog")
            return 0 if report_catalog(catalog) else 1
        return 0 if all([report(Path(a).resolve(), evaluated, catalog)[0] for a in argv]) else 1

    examples = HERE / "examples"
    example_catalog = examples / "catalog" / "catalog.json"
    ok = report_catalog(example_catalog)
    results = {}
    for d in sorted(p for p in examples.iterdir() if p.is_dir() and p.name != "catalog"):
        target = examples / "full-json" if d.name.startswith("findings-") else None
        cited = example_catalog if d.name.startswith("findings-") else None
        results[d.name] = report(d, target, cited)
        ok &= results[d.name][0]

    for a, b in (("full-json", "full-csv"), ("findings-json", "findings-csv")):
        same = results[a][1] == results[b][1]
        total = sum(len(v) for v in results[a][1].values())
        print(f"{'SAME' if same else 'DIFFERENT'}  {a} and {b} describe the same {total} records")
        ok &= same

    manifest, records = load_delivery(examples / "full-json")
    fm, fr = load_delivery(examples / "findings-json")
    print("Negative cases:")
    ok &= run_cases(DELIVERY_NEGATIVE_CASES, manifest, records, None, True)
    ok &= run_cases(FINDING_NEGATIVE_CASES, fm, fr, (manifest, records), True)
    print("Positive cases:")
    ok &= run_cases(DELIVERY_POSITIVE_CASES, manifest, records, None, False)
    ok &= run_cases(FINDING_POSITIVE_CASES, fm, fr, (manifest, records), False)
    ok &= run_cases(FINDING_POSITIVE_CASES_ALONE, fm, fr, None, False)
    print("Findings against a changed delivery:")
    ok &= changed_delivery_cases(fm, fr, manifest, records)
    print("Catalogs, and findings against a changed catalog:")
    ok &= catalog_cases(load_catalog(example_catalog), fm, fr, manifest, records)
    ok &= source_order_case(manifest, records)
    print("Deliveries read from disk:")
    ok &= file_cases()
    print("ALL CHECKS PASSED" if ok else "SOME CHECKS FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
