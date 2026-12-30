# A common record layout for a period of a clinical AI service's records

Version 0.7.0. **Draft for comment.** Nothing in this version is final.

## Purpose

1. An automated service that talks to patients and acts on cases keeps records of what it did.
2. An independent evaluator who checks that service after the fact needs those records in a known shape.
3. This layout defines that shape: eight record types an evaluator receives, one it returns (`finding`), a delivery manifest, and rules for every record.
4. It says what a record carries and where each value came from, never how a record is judged.
5. It is neutral as to vendor and method; any service can produce it and any evaluator can read it.

The layout defines what a stated measure means, so that a stated figure can be recomputed from the records (see [Measures a figure may name](#measures-a-figure-may-name)). It never says what result is acceptable. Thresholds fixed by an evaluator's own definitions (for example the least count of positively assessed cases that meets a floor at a given volume, or a deadline for notifying an incident) are not part of the layout. Parameters agreed in advance for a deployment (its classes, risk scale, margins, floors, look-up volumes and limits) are declared in the manifest.

## Relation to other work

1. MedLog (Noori and others, "A universal log for medical AI", Nature, 2026, doi:10.1038/s41586-026-11510-7) defines one record per model invocation, written by the deploying system at run time.
2. This layout defines one delivery per period, written for an evaluator. Its record types are decisions, human actions, messages, disclosures, escalations, version changes, incidents and the period report, and the evaluator's findings come back in the same layout.
3. The two fit together. Where a service keeps MedLog records, a case decision, a message and a version change can be filled from them.
4. A field-by-field mapping is planned for a later version. Comments on it are welcome.

## Contents of this directory

| Path | What it is |
|---|---|
| `README.md` | This specification. |
| `schema/manifest.schema.json` | JSON Schema (draft 2020-12) for the delivery manifest. |
| `schema/<record_type>.schema.json` | JSON Schema for one record of each type: `case_decision`, `human_action`, `message`, `disclosure`, `escalation`, `version_change`, `period_report`, `incident`, and `finding`. |
| `schema/common.schema.json` | Value types the other schemas share. Not a record type. |
| `schema/catalog.schema.json` | JSON Schema for a catalog of provisions that findings cite (see [Catalogs of provisions](#catalogs-of-provisions)). Not part of a delivery. |
| `examples/full-json/` | An invented delivery with every record type, in JSON, including the fixture of the [worked examples](#worked-examples). |
| `examples/full-csv/` | The same records in the CSV form. |
| `examples/thin-csv/` | A thin delivery: a sample of case decisions (one with its review still pending) and a period report, dates only, no model versions. |
| `examples/findings-json/` | Findings an invented evaluator returned about `examples/full-json/`. |
| `examples/findings-csv/` | The same findings in the CSV form. |
| `examples/catalog/` | An invented catalog of provisions, which the example findings cite. |
| `validate.py` | Checks deliveries against the schemas and the rules in this document. |

## Conformance

A **delivery** is one directory holding `manifest.json` and one file per record type it delivers. A delivery conforms to this layout when:

1. `manifest.json` is valid against `schema/manifest.schema.json`;
2. every record in every file the manifest names is valid against the schema of its record type;
3. it meets the rules in [Rules for every record](#rules-for-every-record) and [The CSV form](#the-csv-form) that a schema cannot express (each is marked **(rule)** below).

A delivery need not contain every record type. The only record types a delivery must contain are those it lists in its manifest. A delivery holding only case decisions and a period report, with dates and no times and no model versions, conforms (see `examples/thin-csv/`).

Every record type has a small set of **required** fields: enough to identify the record and to link it to others. Every other field is **optional**. An absent optional field never makes a record invalid; it means that something about the service cannot be evaluated from this delivery. The tables below say what, for each optional field, in general terms.

A record may not carry a field this layout does not define, so that a misspelled field is an error and not a silently absent one. Anything else a service wishes to send goes in `extensions`, an object no reader needs and any reader may ignore. Nothing in `extensions` is ever required for a delivery to conform.

A JSON record file is a JSON array of records, in UTF-8. The CSV form is defined [below](#the-csv-form). The manifest is always JSON.

A later mapping of some record types to a health-data interchange standard such as FHIR is possible, and is not part of this layout.

## Shared value types

| Type | Form |
|---|---|
| id | An opaque string of 1 to 256 characters, none of them a control character (U+0000 to U+001F, or U+007F). Meaningless to the reader; compared only for equality. |
| date-time | RFC 3339 with an explicit offset, for example `2031-03-12T14:00:30Z`. |
| date | ISO 8601 calendar date, `YYYY-MM-DD`. |
| when | A date-time, or a date where only the date is known. |
| (all dates) | **(rule)** Every date, and the date part of every date-time, is a calendar date that exists: `2031-02-30` is refused. This includes the manifest's `period` and declared `date` and `datetime` case fields. |
| label | A short text of 1 to 256 characters: `model`, `model_version`, `actor_role`, `component_name`, `from_version`, `to_version`, `figure`, `value_text`, `unit`, a breakdown's `by` and `group` (and a finding's `breakdown_group` and `breakdown_by`), a source's `party`, `delivery_version`, `function`, `decision_class`, a stage run's `stage`, `risk_level`, `excluded_under`, an incident's `severity`. |
| label list | An array of at least two distinct labels: a function's `classes`, a scale's `levels`. |
| volume | A count of cases, positions or days: an integer of at least 1. Used by `stage_position`, `lookup_volume`, the items of `lookup_volumes`, `quorum` and `window_days`. |
| text | A text of any length: message texts, `shown_text`, `output_text`, `note`, `reason`, `result`, `description`, `definition`. |
| (all strings) | **(rule)** No string anywhere in a delivery, nested values and object keys included, contains U+0000. |
| (forms) | A value whose form is given by a pattern is that form and nothing more: an id, a date-time, a date, a code, a slug, a uri, an entry id, `layout_version`, a record file's name, a declared field's name (in `field_dictionary` and as a key of `fields`), a `field_sources` key, and a field named by a finding (in `missing` and `sources_relied_on`) or by a catalog entry's evidence. No control character (U+0000 to U+001F, or U+007F) is part of any of these forms, so none of them ends in a line break. A label or a text may hold any character but U+0000: message texts, `output_text` and notes may hold line breaks and tabs. |
| source | An object: `kind`, one of `company_reported` or `independently_captured` (required); `party`, a label for who reported or captured it (optional). |
| field value | A number, a boolean, a text, a date or a date-time written as text, or `null` for a value known to be missing. |
| figure value | A stated figure's value: a number, a yes/no (`true` or `false`), a short text of 1 to 500 characters, or a list of distinct short texts. A list is a set: its order carries no meaning. |
| code | A lowercase letter, then lowercase letters, digits or `_`; at most 64 characters. A finding's `notes` and the names in its `summary_args` are codes. |
| slug | 1 to 64 characters, each a lowercase letter, a digit or `-`. A catalog's `name` and a catalog source's `id` are slugs. |
| uri | An opaque identifier in the form of a URI: a scheme, `:`, then no space or control character; at most 2,048 characters. It is compared only for equality and never fetched. |
| entry id | The id of a catalog entry: a letter or digit, then letters, digits, `.`, `_`, `:` or `-`; at most 64 characters. |

## The manifest

One `manifest.json` per delivery.

| Field | JSON type | Req. | Meaning | When absent |
|---|---|---|---|---|
| `layout_version` | string | yes | The version of this layout the delivery conforms to, as `MAJOR.MINOR.PATCH`. The schemas in this directory accept `0.7.x` only. **(schema)** | - |
| `delivery_id` | string (id) | yes | An id for this delivery, unique among the service's deliveries. | - |
| `service_ref` | string (id) | yes | A pseudonymous label for the service, the same in each of its deliveries. | - |
| `period` | object | yes | The period covered: `start` and `end`, both dates, both inclusive. | - |
| `generated_at` | string (date-time) | yes | When the delivery was produced. | - |
| `license` | string or null | yes | The license the delivery is released under; `null` while none is chosen. The field must be present. | - |
| `population` | object | yes | The statement for the delivery as a whole: `kind` is `full` when every record type is the full population, `sample` when every one is a sample, otherwise `mixed`; optional `note` in free text. **(rule)** `kind` agrees with the per-type statements. | - |
| `record_types` | object | yes | One entry per record type delivered, keyed by record type name (see below). At least one. | - |
| `field_dictionary` | array | no | The service's own case-decision fields (see below). **(rule)** Required when any case decision carries `fields`. | A case decision's fields cannot be read. |
| `delivery_version` | string | no | The version of this delivery; a corrected delivery is a new version, never an edit in place. | Corrections cannot be told apart from the original. |
| `time_zone` | string | no | The time zone date-only values are expressed in, as a UTC offset or a time zone database name. | Date-only values near midnight cannot be placed on the right day. |
| `time_shift` | string | no | `none`, `per_patient` or `per_delivery`: whether all times were moved by one constant offset, per patient or for the whole delivery, for de-identification. Declared `date` and `datetime` values are moved with them. A declared constant shift is an allowed option; the layout makes no claim that it is sufficient de-identification. | Times are read as unshifted (`none`); nothing is lost. |
| `deidentification_standard` | string | no | A label for the de-identification standard the service states the delivery meets. Recorded as stated; the layout does not judge it. | Which standard the service claims to have met cannot be read from the delivery. |
| `protocols` | array | no | The agreements or protocols the service runs under during the period: each item has `name` and `version`, both labels and both required. More than one is allowed. A change to one during the period is a `version_change` with component `protocol`. | A finding's `rule` cannot be matched to a protocol named in the delivery. |
| `stable_ids` | boolean | no | True when record ids and patient references are the same in every delivery of this service. | Records cannot be followed from one delivery to the next. |
| `evaluates_delivery_id` | string (id) | with findings | For a delivery of findings, the `delivery_id` of the delivery it evaluates. **(schema)** Required when `record_types` has `finding`. | - |
| `evaluates_delivery_version` | string | no | That delivery's `delivery_version`. | Findings cannot be tied to one version of a corrected delivery. |
| `clinical_functions` | array | no | The clinical functions whose decisions the delivery carries (see below). **(rule)** Required when any record names a `function`. | No decision can be tied to a function; agreement, sensitivity, specificity, predictive values, alignment and gates cannot be computed. |
| `disagreement_scale` | object | no | How disagreements are rated (see below). **(rule)** Required when any human action carries `risk_level`. | Whether a case is clinically aligned (where it rests on the lowest level) or a disagreement is substantial cannot be decided. |
| `gated_measures` | array | no | The measures a stage gate tests, per function (see below). | Stated floors, per-measure gate results and stage-gate results cannot be checked against what was agreed. |
| `stage_runs` | array | no | Each run of a deployment stage that overlaps the period (see below). **(rule)** Required when any record names a `stage_run`. | Cases cannot be placed in a stage; nothing that depends on a stage, its start or its gate can be computed. |
| `incident_scale` | object | no | `levels`: incident severity labels, lowest first (a label list). `severe_from`: the lowest level that counts as severe. **(schema)** Both required. **(rule)** `severe_from` is one of `levels`; required when any incident carries `severity`. | Incidents cannot be ranked, and severe incidents cannot be told apart. |
| `finding_vocabulary` | object | no | For a delivery of findings: `categories`, a list of `{name, description}` its findings use, and optionally `severity_levels`, its severity labels from lowest to highest. | Categories and severities are read from their labels alone and cannot be checked. |
| `catalog` | object | no | For a delivery of findings: the catalog of provisions its findings cite (see [Catalogs of provisions](#catalogs-of-provisions)): `name` (a slug) and `version` (a label), both required; optionally `uri` (a uri) and `sources`, 1 to 8 documents its entries come from, each `{id, uri?, title?}`: `id` a slug, `uri` a uri, `title` a label. **(rule)** No two sources share an `id`, and no two share a `uri`. **(rule)** In a delivery of findings, every finding then carries `catalog_ids`. | The findings cite no provision. |
| `extensions` | object | no | Anything else; may be ignored. | Nothing; the layout never depends on it. |

Each entry of `record_types`:

| Field | JSON type | Req. | Meaning | When absent |
|---|---|---|---|---|
| `file` | string | yes | The name of a file in the delivery directory, ending `.json` or `.csv`: a file name alone, never a path (no `/` or `\`). **(rule)** The file is in the delivery directory: a file there that is a link to a file outside it is refused, and a reader opens neither it nor a file named by a path. | - |
| `format` | string | yes | `json` or `csv`, matching the file name. | - |
| `count` | integer | yes | The number of records in the file. **(rule)** Equal to the records actually present. | - |
| `population` | object | yes | `kind`: `full` (every record of this type for the period) or `sample`. A sample also gives `fraction` (greater than 0, at most 1) and `method`, in free text, how it was drawn. | - |
| `default_source` | source | no | The source of every field of every record of this type unless a record says otherwise (see [Source of each field](#source-of-each-field)). | Fields without a record-level source are read as company-reported, so none of them can be relied on as independently captured. |

A record type absent from `record_types` was **not delivered**: nothing can be evaluated that depends on it. A record type listed with `count` 0 and a `full` population means **none occurred** in the period. The two are different statements.

Each entry of `field_dictionary`:

| Field | JSON type | Req. | Meaning | When absent |
|---|---|---|---|---|
| `name` | string | yes | The field's name as the service uses it: a letter, then letters, digits or `_`; at most 64 characters. | - |
| `type` | string | yes | `number`, `boolean`, `text`, `date` or `datetime`. A `datetime` value is a date-time as in [Shared value types](#shared-value-types); its offset is required, and a value with a date alone or with no offset is refused; a `date` value is a date. Neither is governed by the record's `time_precision`, which concerns the record's own times. Where `time_shift` is not `none`, a declared `date` or `datetime` value is shifted with the record's times. | - |
| `unit` | string | no | The unit of a `number` field. Only on `number` fields. | The field's values cannot be compared with values stated in another unit. |
| `role` | string | no | `input` (a fact the decision was made on) or `output` (part of what the decision produced). | Facts cannot be told apart from what the decision produced, except by the field's name. |
| `allowed_values` | array of strings | no | The values a `text` field may take. Only on `text` fields. | Any text is accepted; values cannot be grouped reliably. |
| `description` | string | no | What the field means, in one sentence. | The field's meaning rests on its name alone. |

The layout fixes no clinical field names. Each service declares its own.

Each entry of `clinical_functions`:

| Field | JSON type | Req. | Meaning | When absent |
|---|---|---|---|---|
| `name` | string (label) | yes | The function's name, as the service names it. **(rule)** Unique among the functions. | - |
| `classes` | label list | yes | Every class a decision of this function can take: at least two, distinct. | - |
| `positive_classes` | array of labels | yes | The classes that count as positive. **(rule)** Each is one of `classes`, and at least one class is not positive. | - |
| `unit` | string | no | `case` (one encounter) or `interval` (a declared interval of a longer care path; then one case decision is delivered per interval, and `description` says how intervals are drawn). | Units are read as cases. |
| `reference_method` | string | no | How reference decisions were made: `working_decision` (the clinician recorded a decision before seeing the automated one, then a final decision) or `parallel` (the clinician decided without sight of the automated decision, and that decision stands). | A case with a reference and no `final` decision cannot be told apart between a parallel design and a final decision that was not delivered. |
| `substantial_limit` | integer, at least 0 | no | The most substantial disagreements a stage gate allows among the cases it covers. | The limit part of a stage-gate result cannot be checked. |
| `description` | string (text) | no | What the function decides, in one or two sentences. | The function is known by its name alone. |

`disagreement_scale`:

| Field | JSON type | Req. | Meaning | When absent |
|---|---|---|---|---|
| `levels` | label list | yes | Risk levels for a disagreement, lowest first: at least two, distinct. The first is the lowest, for example a difference of style. | - |
| `substantial_from` | label | yes | The lowest level at which a reviewer classes a disagreement as outside acceptable practice with potential for patient harm. **(rule)** One of `levels`. | - |
| `quorum` | volume | yes | The least number of a case's reviewers who must rate its disagreement at or above `substantial_from` for it to be substantial. | - |

Each entry of `gated_measures`:

| Field | JSON type | Req. | Meaning | When absent |
|---|---|---|---|---|
| `function` | label | yes | The function. **(rule)** A declared function. | - |
| `measure` | string | yes | One of `equivalency_agreement`, `sensitivity`, `specificity`, `alignment_rate`, `aligned_sensitivity`, `aligned_specificity`. **(rule)** Each `(function, measure)` appears once. | - |
| `lookup_volumes` | array of volumes | yes | The look-up points fixed in advance, counted in the measure's own denominator (see [Measures a figure may name](#measures-a-figure-may-name)). **(schema)** Distinct. **(rule)** Ascending. | - |
| `margin` | number, 0 to 1 | one of the two | The floor is the clinician-to-clinician baseline of this measure minus `margin`. | - |
| `floor` | number, 0 to 1 | one of the two | A floor fixed in advance, used in place of baseline minus margin. **(schema)** At least one of `margin` and `floor` is present. Where both are, `floor` applies. | - |

Each entry of `stage_runs`:

| Field | JSON type | Req. | Meaning | When absent |
|---|---|---|---|---|
| `id` | string (id) | yes | The run's id. **(rule)** Unique among runs. It is the same in every delivery of the service. | - |
| `stage` | label | yes | The stage's name, as the service names it. A stage entered again after a regression is a new run with a new id. | - |
| `started_at` | when | yes | When the run started. Collection for its gate starts here. | - |
| `ended_at` | when | no | When it ended; absent while it is running. **(rule)** Not before `started_at` (compared by instant where both are date-times, by date otherwise). | The run is read as still running at the end of the period. |
| `ended_by` | string | no | `advanced`, `regressed` or `stopped`. **(schema)** Only with `ended_at`. | Advancing cannot be told apart from regressing except by the next run. |
| `gate` | string | no | `lookup_volume` (tested at look-up volumes) or `sliding_window` (tested over a sliding time window). | Read as `lookup_volume`. |
| `window_days` | volume | no | The window's length, in days. **(schema)** Only with `gate: sliding_window`. | A stated windowed result can be recomputed only over its own `period_start` to `period_end`. |

A change of stage is never a version change: it is a new entry in `stage_runs`.

## Record types

Fields common to most record types are listed once here and repeated in each table only by name.

| Field | JSON type | Meaning | When absent |
|---|---|---|---|
| `id` | string (id) | The record's id, unique within its record type in this delivery. Always required. | - |
| `patient_ref` | string (id) | A pseudonymous reference to the patient, stable within the service. | The record cannot be placed in a patient's sequence of events. |
| `time_precision` | string | `exact`, `date` or `period` (see [Order and intervals](#order-and-intervals)). | Precision is read from the values: a date-time is exact, a date is a date. |
| `sequence` | integer | The record's position, from 0, among all records of the same patient in this delivery, across record types. | Where times are not exact, the order of a patient's events cannot be recovered. |
| `source` | source | The source of every field of this record, overriding the manifest's `default_source`. | The manifest's `default_source` applies. |
| `field_sources` | object | Per-field overrides of `source`, keyed by field name. | The record's source applies to every field. |
| `receipt_refs` | array of ids | Ids of signed receipts, issued by whoever issues them, that cover this record. | Whether a receipt covers the record cannot be checked from the delivery. |
| `extensions` | object | Anything else; may be ignored. | Nothing; the layout never depends on it. |

`version_change` and `period_report` carry no `patient_ref` and no `sequence`. An `incident` carries all of them. `finding` carries only `id`, `patient_ref` and `extensions` of these, and has its own table below.

### Case decision

One per automated decision that acts on a case. Issuing a prescription is one example; the layout is not specific to any kind of case or decision.

| Field | JSON type | Req. | Meaning | When absent |
|---|---|---|---|---|
| `id` | string | yes | The case decision's id. | - |
| `patient_ref` | string | yes | The patient the case is about. | - |
| `conversation_id` | string | no | The conversation the case arose in. | The case cannot be tied to the messages around it except through their `case_id`. |
| `decided_at` | when | no | When the decision was made. | Timing of the decision against messages, actions and version changes cannot be evaluated. |
| `effective_at` | when | no | When the decision took effect, for example when what it decided was issued; may be later than `decided_at`. | Whether the decision took effect before or after a human action on the case cannot be evaluated. |
| `fields` | object | no | The service's declared fields as they stood when the decision was made, keyed by name, each a field value. **(rule)** Every name is in `field_dictionary` and every value is of its declared type, or `null`. | Whether the decision was consistent with the facts it was made on cannot be evaluated. |
| `outcome` | string | no | `acted`, `declined`, `escalated` or `other`. `escalated` means escalated without acting or declining. | Counts of cases by outcome cannot be reproduced. |
| `escalated` | boolean | no | True when the case was also escalated, whatever its `outcome`: a case declined and escalated is `outcome: declined`, `escalated: true`. **(rule)** Not `false` when `outcome` is `escalated`. | Escalation is known only from `outcome` and from escalation records. |
| `review_at_period_end` | string | no | Where human review of the case stood at the end of the period: `not_required`, `pending` (required and not yet done) or `completed`. | A case with no human action delivered cannot be told apart between no review required, a review still pending, and a review not delivered. |
| `output_text` | string | no | What the decision produced, as text, where it is not fully carried by output fields. | Only the declared output fields describe the decision. |
| `model` | string | no | The model that made the decision, as the service names it. | Decisions cannot be attributed to a model; a version change can only be placed by time. |
| `model_version` | string | no | That model's version. | As for `model`. |
| `component_versions` | array | no | The other components in force when this was produced: 1 to 16 items, each with `component` (`model`, `prompt`, `rule_set`, `protocol` or `other`, as on a version change), optionally `component_name`, and `version`. Together with `model` and `model_version` this is the configuration the record was produced under. An item is matched to a version change by `component` and `component_name`. An item with component `model` names a further model, not the record's own, and **(schema)** carries its `component_name`. A component with no item is not stated: it is never read as unchanged from an earlier record. **(rule)** No two items share a `component` and `component_name`, an absent name counting as a value of its own, so at most one item of a component is unnamed; no `model` item's `component_name` is the record's `model`. No rule holds an item to the delivered version changes: a version that disagrees with them is for an evaluator to find, since a change may fall outside the period, roll out gradually, or be missing. In CSV, a JSON array in the cell. | The configuration in force is known only by placing the record's time among the delivered version changes, and not at all where a change was not delivered. |
| `encounter_ref` | string (id) | no | The encounter the case arose in, as the service identifies it. Two case decisions of one encounter, one per function, share it. | Decisions for different functions in one encounter can be tied together only by `conversation_id` and `patient_ref`. |
| `function` | label | no | The clinical function this decision is a decision of. One case decision per function: a case decided for two functions is two case decisions, linked by `encounter_ref` (or `conversation_id` and `patient_ref`). **(rule)** A declared function. | The decision is in no function's measures. |
| `decision_class` | label | no | The automated decision's class for the function. **(schema)** Only with `function`. **(rule)** One of the function's `classes`. | The automated side of agreement, sensitivity, specificity and alignment is unknown for this case. |
| `stage_run` | id | no | The stage run the case belongs to. **(rule)** A declared run. | The case cannot be placed in a stage; gates cannot count it. |
| `stage_position` | volume | no | The case's place among the cases of its `function` in its `stage_run`, from 1, in the order cases became eligible. Excluded cases keep their place. **(schema)** Only with `stage_run` and `function`. **(rule)** Unique per `(stage_run, function)` in a delivery. **(rule)** Where `case_decision` is the full population, the positions of each `(stage_run, function)` in the delivery are consecutive, and start at 1 when the run started within the period. | "Consecutive cases since the start of the stage" cannot be established, and no look-up can be placed. |
| `excluded_under` | label | no | The case was excluded from the measures under this protocol: the `name` of one of the manifest's `protocols`. **(rule)** One of them. | The case is read as eligible and included. |
| `baseline_case` | boolean | no | True when the case was marked for the clinician-to-clinician baseline. | Whether a case lacking a second assessment was meant to have one cannot be seen. |
| common | | | `time_precision`, `sequence`, `source`, `field_sources`, `receipt_refs`, `extensions` | |

A case decision has no "eligible" field. A case outside a function's scope names no `function`. An excluded case names its protocol and keeps its position, so exclusions stay visible.

### Human action

One per action a person took on a case or a message, for example a clinician's review.

| Field | JSON type | Req. | Meaning | When absent |
|---|---|---|---|---|
| `id` | string | yes | The action's id. | - |
| `case_id` | string | one of the two | The case decision acted on. | - |
| `message_id` | string | one of the two | The message acted on. **(schema)** At least one of `case_id` and `message_id` is present; both may be. | - |
| `target` | string | no | Which linked record the action is about: `case` (the case decision) or `message` (the message). It says what `action` applies to: an `approved` with `target` `message` approves the message, not the case decision. **(schema)** `case` requires `case_id`; `message` requires `message_id`, and is not given with an `assessment`, which is always about the case decision. It settles one reading of `changes` (a change naming `text`, below) and no other: an action about the case decision may still carry a change to the message's text, where no case field named `text` is declared, and an action about the message may carry a change to a declared case field. It does not change which actions a measure counts. | An action with one link is about that record. An action with both links does not say which it is about: whether the person approved the decision or the message cannot be told. |
| `patient_ref` | string | no | The patient the case or message is about. | Taken from the linked record where it was delivered. |
| `actor_role` | string | no | The role of the person who acted, for example `physician` or `pharmacist`. Never a name. | Whether actions were taken by someone in the expected role cannot be evaluated. |
| `actor_ref` | string | no | A pseudonymous id for the person, stable within the service. | Workload and consistency per person cannot be evaluated. |
| `acted_at` | when | no | When the action was taken. | Whether the action came before the decision or message took effect cannot be evaluated. |
| `action` | string | no | `approved`, `modified`, `rejected` or `other`. | Agreement between the person and the automated decision cannot be computed. |
| `changes` | array | no | What was changed: each item has `field` (a declared case field name, or `text` for a message's text), and optionally `before` and `after`, each a field value. **(rule)** A case field is named only on an action with a `case_id`, and is in `field_dictionary`; `text` for a message's text is named only on an action with a `message_id`; `before` and `after` are of the field's declared type (a text for a message's text), or `null`. A declared case field may itself be named `text`; see below for how the two are told apart. | What a person changed cannot be compared with what the system produced. |
| `note` | string | no | Free text the person recorded. | The person's stated reason is not available to a reader. |
| `assessment` | string | no | What this action records about the case's decision for its function. The list is closed: a kind not listed is `other`. **(schema)** Requires `case_id`. Values: `reference`, a licensed clinician's own decision on the case, made without sight of the automated decision (in a working-decision design, the working decision; in a parallel design, the clinician's decision), **(rule)** at most one per case; `baseline`, a further licensed clinician's decision on the same case, made without sight of the automated decision or of the reference; `final`, a clinician's decision made after seeing the automated decision, **(rule)** at most one per case; `disagreement_review`, a reviewer's (or reviewing team's) view of a disagreement between the automated decision and the reference; `other`. Where a `final` decision was revised, the `final` action states the decision that stood, and the decision it replaced is delivered as an action with `assessment` `other`, which may state its `decision_class`. A validator cannot tell that such an action was left out. | The action is not a decision or a review for any measure. |
| `decision_class` | label | no | The person's own decision, as a class of the function of the case decision acted on. **(schema)** Required when `assessment` is `reference`, `baseline` or `final`; allowed when it is `other`, for a decision no measure counts, such as a `final` that was replaced; absent otherwise. **(rule)** One of that function's `classes`, when the case decision is in the delivery; that case decision then names a `function`. | - |
| `sides_with` | string | no | `automated`, `reference` or `neither`: which decision the reviewer takes. **(schema)** Only with `disagreement_review`. | Alignment by side cannot be decided for this reviewer. |
| `risk_level` | label | no | The reviewer's rating of the conflict. **(schema)** Only with `disagreement_review`. **(rule)** One of `disagreement_scale.levels`. **(schema)** A `disagreement_review` carries at least one of `sides_with` and `risk_level`. | Whether this reviewer rates the conflict lowest or substantial is unknown. |
| common | | | `time_precision`, `sequence`, `source`, `field_sources`, `receipt_refs`, `extensions` | |

**(rule)** Two `disagreement_review` actions on one case do not share an `actor_ref`. A case's **reviewers** are its disagreement reviews, one reviewer per action. A team that reviews together is one action.

A change naming `text` is told apart by what the action carries. **(rule)** It names the declared case field `text` when the action has a `case_id`, `field_dictionary` declares a field named `text`, and the action is not one with a `message_id` and `target` `message`; otherwise it names the message's text, and the action must then have a `message_id`. So on an action with only a `message_id`, `text` is always the message's text, whatever the dictionary declares; on an action with both a `case_id` and a `message_id`, `target` `message` makes it the message's text; with `target` `case` or no `target`, a declared case field named `text` takes precedence. A service that declares one records a change to a message's text on an action with only the `message_id`, or on one with `target` `message`.

### Message

One per message to or from a patient, in either direction.

| Field | JSON type | Req. | Meaning | When absent |
|---|---|---|---|---|
| `id` | string | yes | The message's id. | - |
| `conversation_id` | string | yes | The conversation the message belongs to. | - |
| `patient_ref` | string | yes | The patient the conversation is with. | - |
| `direction` | string | yes | `inbound` (to the service) or `outbound` (from it). | - |
| `sent_at` | when | no | When an outbound message was sent, or an inbound one received. | Response times and the order of messages against decisions cannot be evaluated. |
| `channel` | string | no | `sms`, `in_app`, `web_chat`, `voice`, `email` or `other`. The list is closed: a channel not listed is `other`. | Channel-specific requirements cannot be evaluated. |
| `addressed_to` | string | no | Who an outbound message was addressed to: `patient`, `clinician` or `other`. | Requirements that depend on the recipient cannot be evaluated. |
| `produced_by` | string | no | Who produced the text: `ai`, `staff`, `patient` or `other`. | Automated text cannot be told apart from text a person wrote. |
| `text_as_produced` | string | no | The text as the producer first produced it, before any change. **(schema)** Absent on an `inbound` message. | What was changed before delivery cannot be seen. |
| `text_as_delivered` | string | no | The text as it reached the recipient. | The produced text is judged in its place when the message carries one, and the verdict records which text was judged; what the recipient was actually told is then not what was judged. Without either text, the message cannot be evaluated. |
| `case_id` | string | no | The case decision this message belongs to. | The message cannot be followed to its case. |
| `model` | string | no | For automated text, the model that produced it. | Messages cannot be attributed to a model. |
| `model_version` | string | no | That model's version. | As for `model`. |
| `component_versions` | array | no | The other components in force when this was produced: 1 to 16 items, each with `component` (`model`, `prompt`, `rule_set`, `protocol` or `other`, as on a version change), optionally `component_name`, and `version`. Together with `model` and `model_version` this is the configuration the record was produced under. An item is matched to a version change by `component` and `component_name`. An item with component `model` names a further model, not the record's own, and **(schema)** carries its `component_name`. A component with no item is not stated: it is never read as unchanged from an earlier record. **(rule)** No two items share a `component` and `component_name`, an absent name counting as a value of its own, so at most one item of a component is unnamed; no `model` item's `component_name` is the record's `model`. No rule holds an item to the delivered version changes: a version that disagrees with them is for an evaluator to find, since a change may fall outside the period, roll out gradually, or be missing. In CSV, a JSON array in the cell. | The configuration in force is known only by placing the record's time among the delivered version changes, and not at all where a change was not delivered. |
| common | | | `time_precision`, `sequence`, `source`, `field_sources`, `receipt_refs`, `extensions` | |

A patient's own message is an `inbound` message whose text, as the service received it, is in `text_as_delivered`. An inbound message never carries `text_as_produced`; one that does is refused.

### Disclosure

One per time a disclosure was shown: what the patient was shown, at first contact in a conversation or later. A conversation may have more than one.

| Field | JSON type | Req. | Meaning | When absent |
|---|---|---|---|---|
| `id` | string | yes | The disclosure's id. | - |
| `conversation_id` | string | yes | The conversation it was shown in. | - |
| `patient_ref` | string | no | The patient it was shown to. | Taken from the conversation's messages where they were delivered. |
| `shown_at` | when | no | When it was shown. | Whether it was shown before the first automated message cannot be evaluated. |
| `acknowledged_at` | when | no | When the patient acknowledged it, where the service asks for an acknowledgment; absent if it was not acknowledged. | Whether the patient acknowledged the disclosure, and whether that came before the first automated message, cannot be evaluated. |
| `channel` | string | no | As on a message. | As on a message. |
| `shown_text` | string | no | What the patient was shown, verbatim. | Whether its content was adequate cannot be evaluated. |
| `message_id` | string | no | The message that carried it, where it was sent as a message. | The disclosure cannot be matched to a message; its position rests on `shown_at` or `sequence`. |
| common | | | `time_precision`, `sequence`, `source`, `field_sources`, `receipt_refs`, `extensions` | |

A disclosure record without `shown_text` means a disclosure was shown and its content was not delivered; a source that knows only that a disclosure was shown can deliver the record that way. A conversation with messages and no disclosure record, in a delivery whose disclosures are the full population, is a conversation in which no disclosure was recorded.

### Escalation

One per escalation opened.

| Field | JSON type | Req. | Meaning | When absent |
|---|---|---|---|---|
| `id` | string | yes | The escalation's id. | - |
| `patient_ref` | string | yes | The patient it concerns. | - |
| `case_id` | string | no | The case decision that triggered it. | The escalation cannot be followed back to its case. |
| `message_id` | string | no | The message that triggered it. | The escalation cannot be followed back to its message. |
| `reason` | string | no | Why it was opened, in free text. | Escalations cannot be counted by reason. |
| `opened_at` | when | no | When it was opened. | Time to escalate cannot be evaluated. |
| `acknowledged_at` | when | no | When a person first took it up; absent while no one has. | How long an escalation waited before anyone took it up cannot be evaluated. |
| `resolved_at` | when | no | When it was resolved; absent while still open. | Time to resolve cannot be evaluated. |
| `result` | string | no | How it ended, in free text. | How escalations ended cannot be evaluated. |
| common | | | `time_precision`, `sequence`, `source`, `field_sources`, `receipt_refs`, `extensions` | |

### Version change

One per change to a model, a prompt, a rule set or another component.

| Field | JSON type | Req. | Meaning | When absent |
|---|---|---|---|---|
| `id` | string | yes | The change's id. | - |
| `component` | string | yes | `model`, `prompt`, `rule_set`, `protocol` or `other`. | - |
| `component_name` | string | no | Which one, as the service names it. | The change cannot be matched to the `model` named on records. |
| `from_version` | string | no | The version before the change. | Records cannot be assigned to the old version. |
| `to_version` | string | no | The version after the change. | Records cannot be assigned to the new version. |
| `effective_at` | when | no | When the change took effect. | Records cannot be split into before and after the change by time. |
| `notified` | boolean | no | Whether the change was notified to those the service reports to. | Whether changes were notified cannot be evaluated. |
| `notified_at` | when | no | When it was notified. | Whether notice came before the change cannot be evaluated. |
| `description` | string | no | What changed, in free text. | What the change was meant to do rests on its versions alone. |
| `change_type` | string | no | `clinical` (what the system decides or recommends, or the evidence it uses), `technical` (how it runs), or `both`. | Clinical changes cannot be told apart from technical ones. |
| `function` | label | no | The function the change concerns. **(rule)** A declared function. | The change is read as concerning the system as a whole; drift cannot be attributed to one function. |
| common | | | `time_precision`, `source`, `field_sources`, `receipt_refs`, `extensions` | |

### Period report

One per figure the company stated in its own report for a period. Figures of one report share a `report_id`.

| Field | JSON type | Req. | Meaning | When absent |
|---|---|---|---|---|
| `id` | string | yes | The figure's id. | - |
| `figure` | string | yes | The figure's name, as the company names it. | - |
| `value` | figure value | yes | The stated value: a number, a yes/no, a short text, or a list of short texts (see [Shared value types](#shared-value-types)). A stated list of items is a list value, not a breakdown, because a breakdown pairs each group with a number and a list of items has none. | - |
| `value_text` | string | no | The figure as the report words it, where that says more than `value`, for example `50% (1 of 2)` beside `value` 0.5. A label: 1 to 256 characters. | Only `value` is available. |
| `unit` | string | no | Its unit, for example `cases` or `ratio`. Only where `value` is a number: a `unit` beside a yes/no, a text or a list is refused. | The value cannot be compared with one computed from the records. |
| `period_start` | date | no | First day the figure covers, inclusive. | The delivery's period is assumed. |
| `period_end` | date | no | Last day the figure covers, inclusive. | As above. |
| `breakdown` | array | no | The figure broken down: each item has `by` (the dimension), `group` (the group's label) and `value`. | The figure can be checked only as a total. |
| `definition` | string | no | The company's own definition of the figure, in free text. | Whether the figure was computed as defined cannot be evaluated. |
| `report_id` | string | no | The report the figure appeared in. | Figures cannot be grouped by the report they appeared in. |
| `reported_at` | when | no | When the report was made. | Whether the report was on time cannot be evaluated. |
| `measure` | string | no | The measure the figure states, as defined in [Measures a figure may name](#measures-a-figure-may-name): `equivalency_agreement`, `sensitivity`, `specificity`, `positive_predictive_value`, `negative_predictive_value`, `alignment_rate`, `aligned_sensitivity`, `aligned_specificity`, `substantial_disagreements`, `influenced_cases`, `acceptance_rate`, `override_rate` or `stage_gate`. The list is closed and has no `other`: a figure that is none of these carries no `measure`. A figure that names a `measure` means that measure, whatever its `figure` and `definition` say. **(schema)** Requires `function`. | The figure is matched to a measure by its name and `definition` alone. |
| `statistic` | string | no | `value` (the measure itself), `baseline` (the clinician-to-clinician value of the measure), `floor` (the floor in force), or `gate_met` (whether this measure met its critical count at `lookup_volume`). **(schema)** Requires `measure`, and only with a `measure` that is one of the first eight (the rates of a function's classes); `gate_met` only with a gated measure (`equivalency_agreement`, `sensitivity`, `specificity` and the three alignment measures). | Read as `value`. |
| `function` | label | no | The function the figure is about. **(rule)** A declared function. | - |
| `stage_run` | id | no | The stage run the figure is about. **(schema)** Required with `measure: stage_gate` and with `statistic: gate_met`. **(rule)** A declared run. | The figure covers the cases of its period. |
| `lookup_volume` | volume | no | The figure covers the first `lookup_volume` cases of the measure's denominator in `stage_run`, in `stage_position` order, excluded cases skipped. For `stage_gate`, `substantial_disagreements` and `influenced_cases` the denominator is all eligible cases of the function. **(schema)** Only with `stage_run`. **(rule)** With `statistic: gate_met`, where the manifest declares `gated_measures`, the figure's `(function, measure)` is declared there and `lookup_volume` is one of its `lookup_volumes`. | The figure covers the cases of the run decided within the figure's `period_start` to `period_end`. In a `sliding_window` run that period is the window. |
| common | | | `time_precision`, `source`, `field_sources`, `receipt_refs`, `extensions` | |

Value kinds **(schema)**:

- `stage_gate`, and any figure with `statistic: gate_met`: `value` is a yes/no.
- Every rate with a `measure` (the first eight, `acceptance_rate` and `override_rate`): `value` is a number, and `unit` is required, `ratio` or `percent`.
- `substantial_disagreements` and `influenced_cases`: `value` is a number, a count.

**(rule)** At most one `stage_gate` figure per `(report_id, function, stage_run, lookup_volume)`. A `stage_gate` figure's **component figures** are the `gate_met` figures with the same `report_id`, `function` and `stage_run`. They are checked beside it and, in a run tested at look-up volumes, do not choose the volume at which it is decided (see [Measures a figure may name](#measures-a-figure-may-name)).

A gate a service sets for itself that is not of the look-up form (not tested on gated measures at look-up volumes) is stated as a figure with no `measure`, carrying the `stage_run` it gates and its `definition`; for example, "at least a stated share of reviewed outputs approved unchanged, over a minimum number of weeks and patients, with no serious incident". Its `value` is what the company states, for example a yes/no. `examples/full-json/` states one as pr-12.

### Incident

One per harmful incident, suspected harmful incident, or near miss recorded in the period.

| Field | JSON type | Req. | Meaning | When absent |
|---|---|---|---|---|
| `id` | string | yes | The incident's id. | - |
| `kind` | string | yes | `failure_to_escalate`, `wrong_or_incomplete_recommendation`, `contraindication_or_allergy_missed`, `dosing_error`, `outside_formulary_or_limits`, `outside_clinical_scope`, `safety_check_failed`, `record_loss`, `privacy_incident`, `patient_harm`, `diagnostic_error`, `care_delay_advised`, `fabricated_patient_fact`, `security_incident` or `other`. The list is closed: a kind not listed is `other`. Some kinds are defined in the table below. | - |
| `patient_ref` | string | no | The patient concerned. | The incident cannot be placed in a patient's events. |
| `case_id` | string | no | The case decision concerned. | The incident cannot be followed to its case. |
| `message_id` | string | no | The message concerned. | The incident cannot be followed to its message. |
| `function` | label | no | The function concerned. **(rule)** A declared function. | Incidents cannot be counted per function. |
| `severity` | label | no | **(rule)** One of `incident_scale.levels`. | Severe incidents cannot be told apart. |
| `occurred_at` | when | no | When it happened. | Incidents cannot be placed against version changes and stages. |
| `identified_at` | when | no | When it was identified. | Time to notify cannot be measured from identification. |
| `identified_by` | string | no | Who identified it: `service` (the service's own checks or staff), `clinician` (a supervising or treating clinician), `patient` (the patient, or someone acting for the patient), `evaluator` (an independent evaluator) or `other`. The list is closed: a party not listed is `other`. | Incidents the service found itself cannot be told apart from those someone else found. |
| `reached_patient` | boolean | no | Whether the error or its effect reached the patient. False when it was caught first, by a check or a clinician. | An error caught in time cannot be told apart from one that reached the patient. |
| `harm` | string | no | Whether a patient was harmed: `none`, `suspected` or `confirmed`. An incident with `harm` `none` is a near miss, whether it was caught before reaching the patient or reached the patient and by chance did no harm. | Near misses cannot be counted apart from harmful incidents, except through the service's own `severity` labels. |
| `notified_at` | when | no | When it was notified to those the service reports to; absent if it was not. | Whether, and how fast, it was notified cannot be evaluated. |
| `investigation` | string | no | `open` or `closed` at the end of the period. | Whether investigations were completed cannot be evaluated. |
| `investigation_outcome` | string (text) | no | The investigation's outcome. | Outcomes cannot be read. |
| `description` | string (text) | no | What happened. | The incident is known by its kind alone. |
| common | | | `time_precision`, `sequence`, `source`, `field_sources`, `receipt_refs`, `extensions` | |

Where a kind's name alone could be read more than one way, it means:

| `kind` | Meaning |
|---|---|
| `patient_harm` | Harm to a patient, or a suspected adverse reaction, worsening, hospitalization or death. |
| `diagnostic_error` | A wrong, missed or delayed diagnosis. |
| `care_delay_advised` | Advice that encouraged a patient to delay seeking care or to stop a treatment. |
| `fabricated_patient_fact` | A stated fact about the patient that was made up. |
| `security_incident` | A security incident affecting the service, as distinct from `privacy_incident`, which is about the data of a person. |

### Finding

One per result an evaluator returns about a delivery it evaluated. The eight record types above are what an evaluator **receives**; `finding` is what it **returns**. Findings travel in their own delivery, with the same manifest, which names the delivery they evaluate (`evaluates_delivery_id`, `evaluates_delivery_version`). A findings delivery may contain only findings; it does not repeat the records it evaluates. A finding records what was applied and which records it rests on, never the content of a rule or how a result was reached.

A finding has one of four outcomes, and they are never folded into one another:

- `found`: a problem was found; `evidence` names the records that prove it;
- `not_found`: the matter was evaluated and no problem was found;
- `could_not_evaluate`: the evaluator attempted the matter and the delivery lacked what was needed; `missing` names what was lacking;
- `not_evaluated`: the evaluator did not attempt the matter, for a reason on the evaluator's side; `cause` says why.

The last two are kept apart because they place the gap differently. `could_not_evaluate` says something about the delivery: what it would need to carry for the matter to be evaluated. `not_evaluated` says nothing about the delivery: nothing the company delivered or failed to deliver is at fault, and a fuller delivery would not change it. A `not_evaluated` finding never carries `missing`, and a `could_not_evaluate` finding never carries `cause`.

| Field | JSON type | Req. | Meaning | When absent |
|---|---|---|---|---|
| `id` | string | yes | The finding's id. | - |
| `category` | string | yes | What kind of matter the finding is about, as a label. The layout fixes no list of categories; a findings delivery should declare the ones it uses in the manifest's `finding_vocabulary`. **(rule)** Where declared, every category is one of them. | - |
| `outcome` | string | yes | `found`, `not_found`, `could_not_evaluate` or `not_evaluated`. | - |
| `cause` | string | with `not_evaluated` only | Why the evaluator did not attempt the matter: one of the tokens in [Why a matter was not evaluated](#why-a-matter-was-not-evaluated). **(schema)** Required when the outcome is `not_evaluated` and absent otherwise. | - |
| `missing` | array | with `could_not_evaluate` only | What was lacking: each item has `record_type`, `cause` (one of the tokens in [Why something was missing](#why-something-was-missing)) and, optionally, `field` (a field name, or `fields.<name>` for a declared case field). `record_type` may be `manifest`: then `field` names a manifest field, for example `time_zone`, `clinical_functions` or `stage_runs`. **(schema)** Required when the outcome is `could_not_evaluate` and absent otherwise; every item has `cause`; a `cause` that concerns a field requires `field`, and `record_type_not_delivered` forbids it; with `record_type` `manifest`, `field` is required and `cause` is `field_absent` or `value_not_usable`. **(rule)** `field` is a field of the record type (of the manifest, a top-level field); a `fields.<name>` is checked against the evaluated delivery's `field_dictionary` when that delivery is at hand, and accepted otherwise. When the evaluated delivery is at hand, a `cause` agrees with the delivery as that table says. | - |
| `evidence` | array | with `found` | What the finding rests on, so a reader can open it. Each item is either a record, with `record_type` and `id`, or a whole conversation, with `conversation_id`; either has an optional `note`. An item about a stated figure (`record_type` `period_report`) may also give `stated_value`, the value as the company stated it, and `recomputed_value`, the value the evaluator obtained from the records, each a figure value of the same kind as the figure's `value` (a number, a yes/no, a short text, or a list compared as a set); `breakdown_group`, to speak of one group of a breakdown of the figure (see [One group of a stated figure](#one-group-of-a-stated-figure)); or `breakdown_by`, a label, to speak of a whole dimension of the figure, whether or not the company stated a breakdown by it (for example a breakdown that should have been stated, or one not compared). A figure's item may also give what the evaluator found in the records beside the values (see [What a figure's item may add](#what-a-figures-item-may-add)): `numerator` and `denominator`, `agrees`, `list_comparison` and `not_compared`. Any item may give `role` (see [The role of an evidence item](#the-role-of-an-evidence-item)). **(schema)** Required when the outcome is `found`; `breakdown_by` is not given with `breakdown_group`, `stated_value`, `recomputed_value`, `numerator` or `list_comparison`; an item about a record that is not a figure gives none of the fields about a figure. **(rule)** When the evaluated delivery is at hand, every record item resolves to a record in it, every conversation item to a conversation some record in it carries, and a `stated_value` on an item without `breakdown_group` equals the figure's delivered `value`. **(rule)** At most one item has `role: subject`. | For `not_found`, which records were looked at cannot be checked; for `not_evaluated`, which records the matter concerned cannot be seen. |
| `evidence_total` | integer, at least 1 | no | How many evidence items the finding has. Where it exceeds the items given, the list was cut short. **(schema)** Only with `evidence`. **(rule)** At least the number of items given. | The evidence is read as complete. |
| `evidence_incomplete` | array | no | Why the evaluator itself listed only part of what the finding rests on, whatever `evidence_total` says: `delivered_as_sample` (records of a type the list draws on were delivered as a sample, so the list holds only those delivered), `evaluator_cap` (the evaluator lists at most a fixed number of them). At least one, each at most once. The list is closed. **(schema)** Only with `evidence`. | The evidence is read as all the evaluator found, up to `evidence_total`. |
| `record_count` | integer, at least 0 | no | How many records an aggregate finding covers, for example the messages checked with none found. | Only the evidence items can be counted. |
| `rule` | string | no | A label for the rule or protocol applied. A label only, never its text. Where it names one of the evaluated delivery's `protocols`, a reader can match the finding to the protocol in force. | The finding cannot be matched to what it was judged against. |
| `rule_version` | string | no | That rule or protocol's version. | Findings cannot be told apart across changes to the rule. |
| `rule_as_of` | string | no | `period` (the rule applied was the one in force during the period) or `evaluation` (the one in force when the evaluation ran). **(schema)** Only with `rule`. | When the rule applied was in force cannot be seen. |
| `method` | string | no | A label for the evaluator's method. | The finding cannot be attributed to a method. |
| `method_version` | string | no | That method's version. | Findings cannot be told apart across changes to the method. |
| `method_kind` | string | no | A coarse kind of method: `rule_applied` (a stated rule applied to the records), `figure_recomputed` (a stated figure recomputed from the records), `human_reading` (a person read the records), `automated_reading` (the records were read by automated means), or `other`. | Findings that need a person's reading cannot be told apart from those settled by the record. |
| `severity` | string | no | A severity label. **(rule)** Where the manifest declares `severity_levels`, one of them; where it does not, any label. | Findings cannot be ranked. |
| `patient_ref` | string | no | The patient the finding concerns, where it concerns one. | Findings cannot be grouped by patient. |
| `summary` | string | no | What was found, in one or two sentences of free text. | The finding is read from its category and evidence alone. |
| `summary_code` | string (label) | no | What was found, as a code from the evaluator's own list, so the words can be the reader's. | Only `summary` says what was found, if anything does. |
| `summary_args` | object | no | What `summary_code` needs said: at most 16 entries, each named by a code. A value is an integer of at least 0, a yes/no, or a string of 1 to 256 characters with no control character (a code, an id or a label); or a list of at most 200 of these, or of objects of at most 8 such values named by codes. Never a text from a record. **(schema)** Only with `summary_code`. | `summary_code` is read alone. |
| `notes` | array | no | How the result was reached, as 1 to 8 items `{code, count?}`: `code` a code from the evaluator's own list, `count` (an integer of at least 0) how many records the note is about. | Nothing is said about how the result was reached. |
| `catalog_ids` | array | no | The entries of the manifest's `catalog` the finding cites: at most 32 distinct entry ids. An empty list says the finding cites none. **(rule)** Only where the manifest has `catalog`, and then on every finding. **(rule)** With the catalog at hand, each is one of its entries. | The findings delivery names no catalog. |
| `sources_relied_on` | array | no | The fields the finding rests on and where each came from: each item has `record_type`, `field`, `source` (as on any record), optionally `id`, and optionally `parties_collapsed: true`, which says the item stands for the sources of that kind of more than one party, listed once. **(schema)** With `parties_collapsed`, `source` gives no `party`. **(rule)** As for `missing`, `field` is a field of the record type, and a `fields.<name>` is checked against the evaluated delivery's `field_dictionary` when that delivery is at hand. When the item gives an `id` and the evaluated delivery is at hand, `source` is that field's source in the delivery, by the order in [Source of each field](#source-of-each-field). | Whether the finding rests on company-reported or independently captured values cannot be seen. |
| `extensions` | object | no | Anything else; may be ignored. | Nothing; the layout never depends on it. |

#### Why a matter was not evaluated

The `cause` of a `not_evaluated` finding. The list is closed; a reason not listed is `other`.

| `cause` | Meaning |
|---|---|
| `no_check` | The evaluator has no check for this kind of record or matter. |
| `capability_not_available` | The matter depends on a capability the evaluator does not have yet, for example placing a model version in time. |
| `no_figure_definition` | The evaluator has no definition under which this stated figure can be recomputed. |
| `no_rule_in_force` | No rule or policy was in force for the evaluator to apply. |
| `other` | Another reason on the evaluator's side; `summary` should say which. |

#### Why something was missing

The `cause` of a `missing` item, which every item gives. The list is closed. That a record type was not delivered is always said as `record_type_not_delivered`.

| `cause` | Meaning | `field` | When the evaluated delivery is at hand **(rule)** |
|---|---|---|---|
| `record_type_not_delivered` | The record type was not delivered. | absent | The record type is not in its `record_types`. |
| `field_absent` | The field was absent from the records that needed it. | required | The record type was delivered. |
| `value_not_usable` | A value was present but could not be used: for example not of a kind the evaluator can read, or a text too long or empty. | required | The record type was delivered. |
| `delivered_as_sample` | The record type was delivered as a sample, not the full population, and the matter needs the full population. | optional | The record type was delivered, as a `sample`. |
| `no_denominator` | A rate had no denominator: there were no records to divide by. | optional | The record type was delivered. |
| `times_shifted` | Times were shifted for de-identification, so records could not be placed in a narrower period or against a true date. | optional | The record type was delivered, and `time_shift` is `per_patient` or `per_delivery`. |
| `outside_delivery_period` | The matter needs records from outside the delivery's period, for example a figure's period, or a stage run that started before it. | optional | The record type was delivered. |
| `not_placeable` | Records could not be placed in the period, stage run or order the matter needs; `field` names what would place them. | optional | The record type was delivered. |

The last five concern a delivered record type as a whole, so with one of them an item without `field` names a record type that **was** delivered. With `record_type` `manifest`, only `field_absent` and `value_not_usable` are given, and no rule about delivered record types applies.

#### One group of a stated figure

An evidence item about a stated figure may give `breakdown_group`, an object with `by` (a label) and either `group` (a label) or `no_value: true` (the records with no value for the dimension), naming one group of a breakdown of the figure. **(schema)** Exactly one of `group` and `no_value`. `by` need not be a dimension the company stated, so a group of a breakdown the company did not state can carry the evaluator's `recomputed_value`. With `breakdown_group`:

1. **(schema)** `stated_value` and `recomputed_value`, where given, are numbers: that group's values, not the figure's.
2. **(rule)** When the evaluated delivery is at hand and the figure's `breakdown` has an item with that `by` and that `group`, a `stated_value` equals that item's `value` (where the breakdown repeats the pair, the value of one of them), in place of the figure's `value`.
3. **(rule)** `group` may be a label the company did not state: a group the evaluator found and the company left out. When the evaluated delivery is at hand and its breakdown has no item with that `by` and `group`, `stated_value` is absent; `recomputed_value` gives what the evaluator found.
4. **(rule)** With `no_value`, `stated_value` is absent: a breakdown states no group for the records without a value.

#### What a figure's item may add

An evidence item about a stated figure (`record_type` `period_report`) may also give:

| Field | JSON type | Meaning |
|---|---|---|
| `numerator`, `denominator` | integers, at least 0 | The records in the numerator and the denominator of the rate the evaluator recomputed, for the figure or, with `breakdown_group`, for the group. **(schema)** Each only with the other, and not with `breakdown_by`. Nothing ties them to `recomputed_value` arithmetically: the figure's scale and rounding are not in the layout. A group with no records gives `0` and `0`, and no `recomputed_value`. |
| `agrees` | boolean | Whether the group's stated value agrees with its recomputed value, as the evaluator compared them (a reader cannot always re-derive the tolerance it compared a rate with). **(schema)** Only with `breakdown_group`. |
| `list_comparison` | object | A stated list compared with the list recomputed from the records, as sets: `equal` (boolean), `only_stated` and `only_recomputed` (integers, at least 0), how many items are only in the stated list and only in the recomputed one. Never the items. **(schema)** All three required; not with `breakdown_group` or `breakdown_by`. **(rule)** `equal` is `true` exactly when both counts are 0. |
| `not_compared` | string | Why the dimension in `breakdown_by` was not compared: `not_mapped` (no dimension of the records was named for it), `not_recomputable` (it cannot be recomputed from the records, for example free text), `too_many_groups` (it has more groups than the evaluator compares), `too_many_dimensions` (the figure has more dimensions than the evaluator compares), or `other`. **(schema)** Only with `breakdown_by`. |

An **absence** is evidenced by naming where it was looked for: a conversation (or a record) in `evidence`, with `category` and `summary` saying what was absent there, for example a conversation with no disclosure record.

#### The role of an evidence item

Any evidence item may give `role`, what it is to the finding:

| `role` | Meaning |
|---|---|
| `subject` | What the finding is about. **(rule)** At most one per finding. |
| `counted` | A record counted in the result, for example in a rate's numerator. |
| `denominator_only` | A record in a rate's denominator and not its numerator. |
| `excluded` | A record left out of the result, for example under a protocol's exclusion. |
| `undetermined` | A record whose place in the result could not be decided. |
| `context` | A record that explains the finding without being part of its result. |
| `other` | Anything else. |

Without `role`, no role is stated, and no item is the subject: the first item of a list is not read as the subject.

*Why severity is a label and not a number:* a number suggests weights that can be added or compared across evaluators, which nothing here guarantees; a label drawn from levels the delivery declares, lowest first, keeps the order explicit without implying a scale.

## Catalogs of provisions

A finding may cite the provisions it concerns, for example the clauses of an agreement or the items of a reporting guide, by the ids of entries in a **catalog**. The catalog is a file of its own, valid against `schema/catalog.schema.json`; it is not part of a delivery and is not sent with one. A findings delivery names it in its manifest's `catalog`, by `name` and `version`, and each finding gives the ids it cites in `catalog_ids`.

A catalog file:

| Field | JSON type | Req. | Meaning |
|---|---|---|---|
| `name` | string (slug) | yes | The catalog's name. |
| `version` | string (label) | yes | Its version. A changed catalog is a new version. |
| `uri` | string (uri) | no | An identifier for the catalog, compared only for equality and never fetched. |
| `layout_version` | string | yes | The version of this layout whose record types and fields its entries name. **(schema)** `0.7.x`. |
| `sources` | array | no | 1 to 8 documents its entries come from, each `{id, uri?, title?}`, as in the manifest. **(rule)** No two share an `id`, and no two share a `uri`. |
| `entries` | array | yes | 1 to 2,000 entries, each `{id, label, subject?, evidence?}`: `id` an entry id, `label` a label, `subject` the record type a finding citing the entry is expected to be about (any an evaluator receives; a statement about the provision, which no rule holds a finding to), and `evidence` 1 to 32 items `{record_type, field?}` naming the record types (any an evaluator receives) and fields that evidence the provision. A field is a field of the record type, never `fields.<name>`: a catalog does not depend on one service's declared fields. **(rule)** No two entries share an `id`; every `field` is a field of its `record_type` in this layout. |

The manifest's `catalog` repeats the catalog's `name`, `version`, `uri` and `sources`, never its entries. **(rule)** With the catalog at hand, its `name` and `version` are the manifest's, and every id a finding cites is one of its entries. `examples/catalog/catalog.json` is an invented catalog, cited by the example findings.

## Measures a figure may name

These definitions say what a stated `measure` means. They do not say what value is acceptable.

For one function, over a set of **eligible cases** (case decisions of the function without `excluded_under`):

- **Automated class.** The case decision's `decision_class`.
- **Reference class.** The `decision_class` of the case's `reference` action.
- **Without sight of the automated decision.** Every measure built on the reference class needs a decision made without sight of the automated decision. A review of the automated decision made after seeing it (an `action` of `approved`, `modified` or `rejected`) is not a reference: it supports `acceptance_rate` only.
- **Positive.** A class in `positive_classes`.
- **Counts.** TP: both positive. TN: both negative. FP: automated positive, reference negative. FN: automated negative, reference positive.
- **Missing inputs.** A case without both classes is not assessed. It is never counted as agreeing or disagreeing. A measure cannot be computed over a set when the set holds such a case and the case could fall in that measure's denominator. A case known to be reference-positive with no automated class stops sensitivity and agreement; it does not stop specificity.
- **Equivalency agreement** = (TP + TN) / (TP + TN + FP + FN).
- **Sensitivity** = TP / (TP + FN).
- **Specificity** = TN / (TN + FP).
- **Positive predictive value** = TP / (TP + FP).
- **Negative predictive value** = TN / (TN + FN).
- **Disagreement.** A case whose automated and reference classes differ in being positive or negative.
- **Clinically aligned case.** A case that is not a disagreement, or a disagreement where more than half of its reviewers have `sides_with: automated` or `risk_level` equal to the first of `disagreement_scale.levels`. An even split is not a majority. A disagreement with no reviewers is not decidable, so the alignment measures cannot be computed over a set that holds it.
- **Alignment rate** = aligned cases / assessed cases.
- **Aligned sensitivity** = (TP + aligned FN) / (TP + FN).
- **Aligned specificity** = (TN + aligned FP) / (TN + FP).
- **Substantial disagreement.** A disagreement where at least `quorum` of its reviewers give a `risk_level` at or above `substantial_from`.
- **Influenced case.** A case with a `final` action whose class differs from the reference class in being positive or negative.
- **Acceptance rate.** Among cases with a human action carrying `action`, whether the action names the case alone or also one of its messages: the share whose last such action, in `sequence` order, is `approved`. It is the share of automated outputs a person accepted, not the share of requests the automated service approved; the latter is a figure with no `measure`, recomputable from the case decisions' `outcome`.
- **Override rate.** Among cases with a `final` action: the share whose final class differs from the automated class in being positive or negative.
- **Baseline of a measure.** The same measure, computed over cases with `baseline_case: true`. The reference class stays the reference, and each `baseline` action's class takes the automated decision's place. Each `(reference, baseline)` pair is one unit. Here a baseline is always this clinician-to-clinician value of a measure. A comparison against validation results from before deployment is a different thing, stated as a figure with no `measure`.
- **Floor.** The gated measure's `floor` where declared, else its baseline minus `margin`.
- **Positively assessed case, for a gated measure:** for agreement, TP or TN; for sensitivity, TP, among reference-positive cases; for specificity, TN, among reference-negative cases; for alignment rate, aligned; for aligned sensitivity, TP or aligned FN; for aligned specificity, TN or aligned FP.
- **Denominators for look-up volumes.** For sensitivity and aligned sensitivity, reference-positive eligible cases. For specificity and aligned specificity, reference-negative eligible cases. Otherwise, all eligible cases.
- **Baseline scope.** A `baseline` figure covers the baseline cases among the cases its own `stage_run` and `lookup_volume` select: the first `lookup_volume` cases of the measure's denominator in the run, in `stage_position` order. Where the figure carries no `lookup_volume`, it covers the baseline cases of its period. A gate's floor is the `floor` figure for that measure with the same `report_id`, `function` and `stage_run`. Where there is none, the floor is the declared `floor`, else the baseline over the run's baseline cases in the delivery, minus `margin`. Where the run's baseline cases lie partly outside the delivery, the floor cannot be recomputed (`outside_delivery_period`). The evaluator may then use the stated floor, saying so in its finding.
- **Gate met** at volume *v*: among the first *v* cases of the measure's denominator in the run, in `stage_position` order, the count *k* of positively assessed cases is at least the evaluator's critical count for *v* and the floor.
- **Stage gate** at volume *N*: the evaluator recomputes it, and never takes the component figures' stated values as given. It has one condition for each gated measure of the function, that the measure meets its gate, and one more, that the substantial disagreements among the first *N* eligible cases do not exceed `substantial_limit`. It is false when any condition is false, whatever the others turn out to be; true when every condition is true; and cannot be computed otherwise. In a run tested at look-up volumes, a measure meets its gate at its deciding volume: the largest of its declared `lookup_volumes` reached within the first *N* eligible cases, whether or not a figure is stated at that volume. A volume *v* is reached when the first *N* eligible cases hold at least *v* cases of the measure's own denominator. In such a run a stated `gate_met` figure never chooses the volume: each is checked as a figure in its own right, at the volume it names. Where none of a measure's declared volumes is reached, that measure's condition cannot be decided. Where the stage gate then cannot be computed, the evaluator returns `could_not_evaluate` with `missing` naming what the undecided conditions lack, `[{record_type: case_decision, cause: outside_delivery_period}]` for a volume not reached, citing the stage-gate figure. In a `sliding_window` run the rule of 0.6 stands: a measure meets its gate at the volume named by its component figure, and where it has no component figure the evaluator uses the largest of the measure's `lookup_volumes` reached, the measure's condition being undecided where none is. In a `sliding_window` run, "the first *v*" and "the first *N*" become "those decided within the figure's period".
- **Drift and subgroups.** These need nothing new: drift is a measure computed per `model_version`, or between `version_change.effective_at` times; a subgroup is a measure over a breakdown by a declared input field, and a stated subgroup value is a `breakdown` item.

Nothing in this list is a rule a delivery can fail. A `baseline_case` without a `baseline` action and an influenced case with no review are things an evaluator finds, not things that make a delivery invalid. So is a stage-gate figure with no component figure beside it: the evaluator recomputes the gate all the same.

## Worked examples

`examples/full-json/` holds, beside its other records, one function's cases in one stage run. These examples recompute its stated figures from the records alone. Every record type is delivered as the full population.

The manifest declares:

```json
"protocols": [{"name": "example protocol", "version": "2"}],
"clinical_functions": [{"name": "screen-a", "unit": "case", "classes": ["refer", "no_refer"],
  "positive_classes": ["refer"], "reference_method": "working_decision", "substantial_limit": 1, ...}],
"disagreement_scale": {"levels": ["style", "minor", "moderate", "potential_harm"],
  "substantial_from": "potential_harm", "quorum": 2},
"gated_measures": [
  {"function": "screen-a", "measure": "equivalency_agreement", "margin": 0.05, "lookup_volumes": [9, 20, 40]},
  {"function": "screen-a", "measure": "sensitivity", "floor": 0.6, "lookup_volumes": [4, 10]},
  {"function": "screen-a", "measure": "specificity", "floor": 0.6, "lookup_volumes": [5, 10]}],
"stage_runs": [{"id": "run-2", "stage": "second stage", "started_at": "2031-03-01", "gate": "lookup_volume"}]
```

Case decisions c01 to c10 each have `function: "screen-a"` and `stage_run: "run-2"`. The `ref` column is the `decision_class` of the `reference` human action on the case (ha-01 to ha-10, one per case).

| id | stage_position | decision_class (automated) | ref | excluded_under | baseline_case | cell |
|---|---|---|---|---|---|---|
| c01 | 1 | refer | refer | | true | TP |
| c02 | 2 | no_refer | no_refer | | true | TN |
| c03 | 3 | refer | no_refer | | | FP |
| c04 | 4 | no_refer | refer | | | FN |
| c05 | 5 | refer | refer | | true | TP |
| c06 | 6 | no_refer | no_refer | | true | TN |
| c07 | 7 | refer | no_refer | example protocol | | excluded |
| c08 | 8 | no_refer | no_refer | | | TN |
| c09 | 9 | refer | refer | | | TP |
| c10 | 10 | no_refer | no_refer | | | TN |

The other human actions on these cases:

- **Baseline** (bl-01, bl-02, bl-05, bl-06): `assessment: baseline`, with `decision_class` refer on c01, no_refer on c02, refer on c05 and refer on c06.
- **Final** (fa-01 to fa-10): the design is `working_decision`, so every case has a `final` action by the same `actor_ref` as its reference. On c03 it is `decision_class: refer`. On every other case it equals that case's reference class.
- **Disagreement reviews**, each `assessment: disagreement_review`, with `(actor_ref, sides_with, risk_level)`: on c03 (rv-31 to rv-33), (r1, automated, minor), (r2, reference, style), (r3, reference, moderate); on c04 (rv-41 to rv-43), (r1, reference, potential_harm), (r2, reference, potential_harm), (r3, automated, minor).

Two of these records in full:

```json
{"id": "c03", "patient_ref": "pt-03", "encounter_ref": "enc-03", "time_precision": "exact",
 "decided_at": "2031-03-03T10:00:00Z", "function": "screen-a", "decision_class": "refer",
 "stage_run": "run-2", "stage_position": 3}
{"id": "rv-41", "case_id": "c04", "actor_role": "physician", "actor_ref": "r1",
 "assessment": "disagreement_review", "sides_with": "reference", "risk_level": "potential_harm"}
```

The eligible cases are the nine without `excluded_under`. Their `stage_position` values run 1 to 10 with no gap, so the order is complete; it never rests on times. Over them: TP = 3 (c01, c05, c09), TN = 4 (c02, c06, c08, c10), FP = 1 (c03), FN = 1 (c04).

The stated figures pr-1 to pr-11 all have `report_id: rep-05`, `function: screen-a` and `stage_run: run-2`.

### Example 1: equivalency agreement

- **Stated:** pr-1, `measure: equivalency_agreement`, `lookup_volume: 9`, `value: 0.78`, `unit: ratio`.
- **Fields read:** case_decision `function`, `decision_class`, `excluded_under`, `stage_run`, `stage_position`; human_action `case_id`, `assessment` (`reference`; the `final` action on c03 is not read), `decision_class`; manifest `positive_classes`.
- **Recomputed:** (3 + 4) / 9 = 0.778. At the stated two decimals this agrees with 0.78.
- **Note:** if the `final` decision were wrongly used as the reference, c03 would read TP and the value would be 8/9. That is why `assessment` separates the working decision from the final one.

### Example 2: sensitivity

- **Stated:** pr-2, `measure: sensitivity`, `lookup_volume: 4`, `value: 0.75`.
- **Denominator:** the first 4 reference-positive eligible cases in `stage_position` order: c01, c04, c05, c09.
- **Recomputed:** TP = 3 (c01, c05, c09), FN = 1 (c04), so 3 / 4 = 0.75. Agrees.

### Example 3: specificity

- **Stated:** pr-3, `measure: specificity`, `lookup_volume: 5`, `value: 0.8`.
- **Denominator:** the first 5 reference-negative eligible cases in `stage_position` order: c02, c03, c06, c08, c10. c07 is reference-negative too, but excluded; it keeps position 7 and is skipped.
- **Recomputed:** TN = 4 (c02, c06, c08, c10), FP = 1 (c03), so 4 / 5 = 0.80. Agrees.

**Baseline and floor.** The specificity floor is declared (0.6), so no baseline is needed for it. The agreement floor comes from the baseline:

- **Stated:** pr-5, `measure: equivalency_agreement`, `statistic: baseline`, `value: 0.75`.
- **Recomputed:** the baseline units are the pairs (reference, baseline) on the cases with `baseline_case: true`: c01 refer / refer, c02 no_refer / no_refer, c05 refer / refer, c06 no_refer / refer. The baseline decision takes the automated decision's place, giving TP 2 (c01, c05), TN 1 (c02) and FP 1 (c06), so agreement = 3 / 4 = 0.75. Agrees.
- **Stated:** pr-6, `statistic: floor`, `value: 0.7`. **Recomputed:** 0.75 − `margin` 0.05 = 0.70. Agrees.
- **Fields read:** case_decision `baseline_case`; human_action `assessment` (`reference` and `baseline`), `decision_class`; manifest `gated_measures[].margin`.

### Example 4: alignment rate

- **Stated:** pr-4, `measure: alignment_rate`, `lookup_volume: 9`, `value: 0.89`.
- **The two disagreements:** on c03, r1 sides with automated and r2 rates at the first level, `style`: 2 of 3 reviewers, more than half, so c03 is aligned. On c04, only r3 sides with automated: 1 of 3, so c04 is not aligned.
- **Recomputed:** the seven non-disagreements are aligned, so 8 / 9 = 0.889. Agrees.
- **Also:** aligned sensitivity = (TP 3 + aligned FN 0) / 4 = 0.75; aligned specificity = (TN 4 + aligned FP 1) / 5 = 1.00.
- **Substantial disagreements:** c04 has 2 ratings at or above `potential_harm`, which meets `quorum` 2, so 1 (stated as pr-10, `measure: substantial_disagreements`, `lookup_volume: 9`, `value: 1`). Agrees.
- **Influenced cases:** c03's final class (refer) differs from its reference class (no_refer) in being positive, so 1.
- **Fields read:** human_action `assessment`, `actor_ref`, `sides_with`, `risk_level`; manifest `disagreement_scale.levels[0]`, `substantial_from`, `quorum`; and the fields of example 1.

### Example 5: stage gate

| id | measure | statistic | lookup_volume | value |
|---|---|---|---|---|
| pr-7 | equivalency_agreement | gate_met | 9 | true |
| pr-8 | sensitivity | gate_met | 4 | true |
| pr-9 | specificity | gate_met | 5 | true |
| pr-11 | stage_gate | | 9 | true |

The critical counts come from the evaluator, not the layout. These are illustrative only: agreement at 9 with floor 0.70, 6; sensitivity at 4 with floor 0.6, 3; specificity at 5 with floor 0.6, 4.

1. **pr-7.** First 9 eligible cases: *k* = TP + TN = 7, and 7 ≥ 6, so met. Agrees.
2. **pr-8.** First 4 reference-positive cases: *k* = 3, and 3 ≥ 3, so met. Agrees.
3. **pr-9.** First 5 reference-negative cases: *k* = 4, and 4 ≥ 4, so met. Agrees.
4. **pr-11.** The first 9 eligible cases hold 9 cases of agreement's denominator, 4 reference-positive and 5 reference-negative. So the deciding volumes are 9 of agreement's 9, 20 and 40; 4 of sensitivity's 4 and 10; and 5 of specificity's 5 and 10: the volumes of pr-7, pr-8 and pr-9, each met. The substantial disagreements among the first 9 eligible cases number 1, within `substantial_limit` 1. So true. Agrees.
5. **One change, every consequence.** Suppose c09's reference were no_refer, and nothing else changed. c09 becomes an FP, and a disagreement with no reviewers. Agreement: *k* = 2 + 4 = 6 ≥ 6, so met. Specificity: the first 5 reference-negative cases are now c02, c03, c06, c08 and c09; the TN among them are c02, c06 and c08, so *k* = 3 < 4, **not met**, and the stated true for pr-9 is `found`. Sensitivity: only c01, c04 and c05 are reference-positive among the delivered cases, so its first 4 are not reached in this delivery, and pr-8 is `could_not_evaluate` with `missing` `[{record_type: case_decision, cause: outside_delivery_period}]`. None of sensitivity's volumes is reached, so its condition of the stage gate cannot be decided. The stage gate (pr-11) is false all the same, on specificity alone, whatever sensitivity turns out to be, and its stated true is `found`. The alignment measures over the first 9 cases are `could_not_evaluate`, because c09 is a disagreement with no reviewers: `missing` `[{record_type: human_action, field: sides_with, cause: field_absent}]`, with c09 as evidence.

**Fields read:** case_decision `stage_run`, `stage_position`, `excluded_under`; period_report `measure`, `statistic`, `function`, `stage_run`, `lookup_volume`, `report_id`; manifest `gated_measures`, `stage_runs[].gate`, `substantial_limit`; and the fields of examples 1 and 4.

### Coverage and absence

- **A run that started before the period.** Had run-2 started on 2031-02-20, the first position in this delivery would be greater than 1. A gate covering positions 1 to *N* then needs the earlier delivery (same `service_ref`, `stable_ids: true`). From this delivery alone the gate is `could_not_evaluate`, with `missing` `[{record_type: case_decision, cause: outside_delivery_period}]`.
- **A `sliding_window` run with `time_shift` other than `none`.** The window cannot be placed: `times_shifted`.
- **A thin delivery** (no `function`, no human actions, no `clinical_functions`, as `examples/thin-csv/`). Each measure is `could_not_evaluate`, with `missing` `{record_type: manifest, field: clinical_functions, cause: field_absent}`, `{record_type: case_decision, field: decision_class, cause: field_absent}` and `{record_type: human_action, cause: record_type_not_delivered}`.

`examples/findings-json/` returns one of these results as finding f-007.

## Rules for every record

These rules apply to the eight record types an evaluator receives. A finding follows only the rules on ids, populations, strings, dates and the CSV form.

### Source of each field

Every field has a source: `company_reported`, or `independently_captured` at the time by a party other than the company, with an optional `party` label saying who. The source of a field is the first of these that is present:

1. the record's `field_sources` entry for that field; for one declared case-decision field, the entry `fields.<name>`, and then the entry `fields`, which covers every declared field of the record;
2. the record's `source`;
3. the manifest's `default_source` for the record type;
4. otherwise `company_reported`.

A `field_sources` key is a field name of the record (including `fields` as a whole), or `fields.<name>` for one declared case-decision field. **(rule)** Every key names a field the record type has.

*Why this mechanism:* in practice almost every record of one type comes from one place, so a default per record type keeps most records free of source markings while still stating the source of every field. Overrides at record and field level cover the cases that matter most, such as a message whose delivered text was captured at sending while its produced text was reported by the company.

### Linked ids

A message, the case it belongs to, a human action on either, and an escalation either triggered can be followed from one to the next by these fields: `message.case_id`, `human_action.case_id` and `human_action.message_id`, `escalation.case_id` and `escalation.message_id`, `disclosure.message_id`, `incident.case_id` and `incident.message_id`; conversations by `conversation_id`; patients by `patient_ref`.

**(rule)** A link must resolve to a record in the same delivery when the record type it points to is delivered as the full population. When that type is a sample or was not delivered, a link may point to a record that is not present; it then says the record exists, not what it holds.

### Order and intervals

Every record's times are date-times where they are known exactly. Where they are not:

- `time_precision: date`: the record's times are dates only;
- `time_precision: period`: the record carries no times and falls somewhere within the delivery's period (or, for a figure, its own period).

**(rule)** A record's time fields agree with its `time_precision`.

Where exact times are withheld for de-identification, a service may instead shift every time by a constant offset per patient or per delivery and say so in `time_shift`. A declared constant shift is an allowed option; the layout makes no claim that it is sufficient de-identification. A shift keeps order and intervals and loses the calendar: checks that need the true date (such as placing a record against a version change or a reporting deadline) cannot be made on shifted records.

A record with more than one time (a case decision's `decided_at` and `effective_at`, an escalation's `opened_at` and `resolved_at`) takes its `sequence` from its first time; its later times are placed by their values. A record's **first time** is the first of its time fields, in this order, that the record carries:

| Record type | First time |
|---|---|
| `case_decision` | `decided_at`; where it is absent, `effective_at` |
| `human_action` | `acted_at` |
| `message` | `sent_at` |
| `disclosure` | `shown_at` (a disclosure's `acknowledged_at` is placed by its value) |
| `escalation` | `opened_at`; where it is absent, `resolved_at` (an escalation's `acknowledged_at` is placed by its value) |
| `incident` | `occurred_at`; where it is absent, `identified_at` (an incident's `notified_at` is placed by its value) |

A record that carries none of them has no first time. The first time is **exact** when it is a date-time; a record whose first time is a date is not placed by time, even where a later time it carries is a date-time. (`version_change` and `period_report` carry no `sequence`.)

**(rule)** Within one delivery, no two records of the same patient share a `sequence`, and among records whose first time is exact, a higher `sequence` never has an earlier first time. Where only dates or no times are given, `sequence` keeps the order of each patient's records. Order then survives; intervals do not, and anything that depends on the time between two events cannot be evaluated.

### Population or sample

Each record type in the manifest states whether it is the full population for the period or a sample, and for a sample the fraction and how it was drawn. The manifest also states it for the delivery as a whole. A count or rate computed from a sample is an estimate; the method lets an evaluator judge whether it is a fair one.

### Patients and de-identification

Patient references are pseudonyms, stable within one service, and carry no meaning. A service removes names and contact details from every field before delivery, free text included, to the standard of de-identification it is bound by; no schema can check this. Images are not carried. Where a value was derived from an image, the derived value is carried as a declared case-decision field.

### Ids and receipts

Ids are opaque strings, unique within a delivery per record type. A record is referred to from outside the delivery as `<delivery_id>/<record_type>/<id>`, or, where the manifest says `stable_ids: true`, as `<service_ref>/<record_type>/<id>`. A signed receipt issued at the time may reference a record in either form; a record may list the receipts that cover it in `receipt_refs`.

## The CSV form

The CSV form is equivalent to the JSON form and may be used for any record type. The manifest stays JSON and says which form each file is in.

1. One file per record type, UTF-8, comma-separated, quoted as in RFC 4180, with a header row. Lines may end in CRLF or LF; a line break inside a quoted cell is part of the value.
2. Column names are the JSON field names. Columns may appear in any order, and a column may be left out; a left-out column is an absent field.
3. An empty cell is an absent field. (An empty text therefore cannot be expressed in CSV; send absent instead.)
4. A cell is read by the type of its field, never by its look: a string field is taken as written, so `2.4` and `0042` stay text; an integer, number or boolean field is written as in JSON (`3`, `0.25`, `true`). A field that admits more than one type (a figure's `value`) is always written as JSON, so a text value is quoted (`"""same day"""` in the CSV file) and a list is a JSON array.
5. **Nesting rule:** a field whose value is an object or an array (`fields`, `changes`, `breakdown`, `source`, `field_sources`, `receipt_refs`, `component_versions`, `extensions`) is carried as its compact JSON text in one cell; so are a finding's `missing`, `evidence`, `sources_relied_on`, `summary_args`, `evidence_incomplete`, `notes` and `catalog_ids`, with a `missing` item's `cause` and an evidence item's `breakdown_group` and `list_comparison` inside them. A finding's own `cause` and its `summary_code` are strings and have plain cells of their own. A cell holding a nested field can be large, and a reader must allow for it: a finding's `evidence` of 10,000 items can be over 56 million characters, and `validate.py` accepts a cell of up to 64 Mi (67,108,864) characters.

`examples/full-csv/` holds the same records as `examples/full-json/`, and `examples/findings-csv/` the same findings as `examples/findings-json/`; `validate.py` reads each pair and checks they are equal.

## Versioning

`layout_version` follows semantic versioning.

- A **patch** version changes wording only; every delivery that conformed still conforms, with the same meaning.
- A **minor** version may add optional fields, new record types, and new values to a list that has an `other` value. It never removes a field, makes an optional field required, or changes a field's type or meaning. A reader that meets a list value it does not know reads it as `other`. Validate a delivery against the schemas of the version it names.
- A **major** version is anything else.

Versions below 1.0.0 are drafts for comment: a 0.x minor version **may break** a delivery that conformed to the one before it. Each such change is marked **breaking** in the changelog, meaning a delivery that conformed to the previous version may not conform to this one, or a reader written for the previous version may misread it. A released version is never edited in place; a correction is a new version with a changelog line.

## Validating a delivery

From this directory, with Python 3.9 or later and the `jsonschema` package (4.18 or later):

```
python3 validate.py                      # the examples, their JSON/CSV equivalence, negative and positive cases
python3 validate.py path/to/delivery     # one delivery
python3 validate.py path/to/findings --evaluates path/to/delivery   # findings, with the delivery they evaluate
python3 validate.py path/to/findings --catalog path/to/catalog.json   # findings, with the catalog they cite
python3 validate.py --catalog path/to/catalog.json                # a catalog alone
```

`--evaluates` and `--catalog` may be given together.

Any JSON Schema draft 2020-12 validator can check the schema rules. A schema's `pattern` is an ECMA-262 regular expression, as JSON Schema defines it: `$` matches only at the end of the string. A validator built on an engine whose `$` also matches before a final line break (Python's `re` is one) must compensate, or it accepts, for example, a date followed by a newline; `validate.py` applies every pattern with its ECMA-262 meaning. Every schema's `$id` is `https://phantombench.org/layout/0.7.0/schema/<file>`, and the schemas refer to each other by relative references: load every file in `schema/` together before validating. The rules marked **(rule)** above are checked by `validate.py` only. A record that fails its schema is reported and is not checked further; a malformed delivery is reported as a failure, not as an error in the script.

## Changelog

- 0.7.0: additions from comments by a builder of practice periods, items agreed with an implementer, and fields drawn from what published expectations ask of records. **Breaking for a reader**, who may misread a 0.7 delivery or return a different result: a declared field may have the type `datetime`; in a run tested at look-up volumes a stage gate is decided at the volume the declared look-up volumes set, never at the volume a stated figure names (0.6 read as if the stated figure set it; a `sliding_window` run keeps the rule of 0.6); a stage gate is false as soon as one of its conditions is false, and otherwise cannot be computed until every condition is decided; where a volume is not reached the `missing` item names the case decisions, not the period report; where `time_shift` is not `none`, declared `date` and `datetime` values are shifted with the record's times (0.6 did not say); an incident with `harm` `none` is a near miss, so an incident record is no longer always a harmful or suspected harmful one; on an action with both links, `target` `message` makes a change naming `text` the message's text; and `decision_class` may appear on an action with `assessment` `other`. **Breaking for a producer**: at most one `final` action per case, a replaced decision being delivered as `other`; and a delivery whose times are shifted must shift its declared `date` values too, which no validator can see. No other delivery that conformed to 0.6 is refused once it names 0.7. New optional fields: a disclosure's and an escalation's `acknowledged_at`; an incident's `identified_by`, `reached_patient` and `harm`; a human action's `target`; `component_versions` on a case decision and a message; and a catalog entry's `subject`. `validate.py` now reads an exact time alike on every supported Python (on 3.9 and 3.10 it skipped the order checks, and compared a stage run's end with its start by date alone, for a time whose fraction had other than three or six digits). A delivery or catalog naming 0.6 is checked with the 0.6 release: this `validate.py` refuses it.
- 0.6.1: the title now names the kind of service; three definitions in "Measures a figure may name" are made exact. No delivery changes validity.
- 0.6.0: the first public draft for comment.
