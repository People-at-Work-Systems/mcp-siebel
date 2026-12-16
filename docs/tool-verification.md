# Tool verification (CR-9)

Status of every entry in `specs/tool_specs.json` against six checks. Verified
on 2026-12-16 against Siebel 26.x (sample DB), signed in as ordinary users
(CABLE, MNASH, CCHENG), not SADMIN.

The checks:

1. **Description vs code**: every capability and example in the description exists.
2. **Cross-references**: every tool the description points to exists and is enabled.
3. **Live Siebel**: the tool returns correct data as an ordinary user. Numbers were compared with Siebel REST called directly as the same user.
4. **Schema vs handler**: the handler reads every declared argument and nothing else.
5. **Errors**: a failure comes back with `isError: true`, not as a plain "not found".
6. **Annotations**: the CR-2 hints match the HTTP verbs the tool uses.

Legend: **ok**, **n/a** (does not apply), **not run** (write or external tool,
not called live), **fixed** (wrong before this review, corrected).

| Tool | Enabled | 1 | 2 | 3 | 4 | 5 | 6 | Notes |
|---|---|---|---|---|---|---|---|---|
| aggregate_data | yes | ok | ok | ok | ok | fixed | ok | max over Opportunity matched Siebel. |
| authenticate | yes | ok | ok | ok | ok | ok | ok | In oauth2 mode the description is replaced (CR-3). |
| calculate_date | yes | fixed | ok | ok | ok | ok | ok | CR-7: every listed expression is implemented and tested. |
| count_records | yes | ok | ok | ok | n/a | ok | ok | Account, Account in USA and Opportunity > 100000 matched Siebel for all three users. |
| describe_business_object | yes | ok | ok | ok | n/a | fixed | ok | |
| describe_business_object_json | yes | ok | ok | ok | n/a | ok | ok | |
| describe_repository | yes | fixed | ok | fixed | n/a | fixed | ok | CR-6: new repository API path, `field_names`, LOV type. |
| describe_repository_json | yes | fixed | ok | fixed | n/a | ok | ok | CR-6. |
| get_list_of_values | yes | ok | ok | ok | ok | ok | ok | |
| get_query_syntax | yes | fixed | ok | ok | n/a | n/a | ok | Sort syntax and no IN added (F4, F5). |
| get_record | yes | ok | ok | ok | n/a | fixed | ok | |
| get_record_with_children | yes | ok | n/a | ok | n/a | fixed | ok | See finding F2. |
| list_business_objects | yes | ok | n/a | ok | n/a | ok | ok | |
| list_business_objects_json | yes | ok | ok | ok | n/a | ok | ok | |
| list_rest_enabled_components | yes | fixed | ok | ok | ok | fixed | ok | Claimed to use describe_repository; it uses the REST describe calls. |
| query_all_records | yes | ok | ok | ok | ok | fixed | ok | Row count for Country = USA matched Siebel. |
| query_child_records | yes | ok | ok | ok | n/a | ok | ok | |
| query_child_records_json | yes | ok | ok | ok | n/a | ok | ok | |
| query_data | yes | fixed | ok | fixed | n/a | fixed | ok | Findings F1, F4, F5. |
| query_records_json | yes | ok | ok | ok | n/a | ok | ok | |
| siebel_usage_guide | yes | ok | ok | ok | n/a | n/a | ok | |
| create_child_record | no | ok | ok | not run | n/a | fixed | ok | |
| create_record | no | ok | ok | not run | n/a | fixed | ok | |
| create_record_json | no | ok | ok | not run | n/a | fixed | ok | |
| delete_record | no | ok | n/a | not run | n/a | fixed | ok | destructiveHint true. |
| download_attachment | no | ok | ok | not run | ok | fixed | ok | |
| get_employee_responsibilities | no | ok | n/a | not run | ok | ok | ok | Read-only; off by default by design. |
| update_record | no | ok | ok | not run | n/a | fixed | ok | destructiveHint true (CR-2). |
| upload_attachment | no | ok | ok | not run | ok | fixed | ok | |
| web_search | no | ok | n/a | not run | ok | ok | ok | openWorldHint true. |

Check 4 is automated only for `python`-kind tools, whose handlers read
arguments directly. The generic executors read their kind's options, which
the loader already validates (`n/a` above).

## Findings

**F1. Unknown or non-REST Business Object was not an error.** Nine call sites
answered `Business Object "X" not found.` as ordinary text. On a standard
install `Service Request` is not REST-enabled (SBL-EAI-50297), and in a
ChatGPT test the model read the plain text as a result and answered from
Activities instead. Every tool now returns an error result:
`Business Object "X" not found or not REST-enabled. List the available
Business Objects to see the options.` (no tool name: `common.py` stays
name-free). This changes behaviour that characterization tests had pinned;
the prose describe tools used to return plain text on purpose.

**F2. get_record_with_children returns a large flat record.** Child records
and multi-value groups come back as Python-style dicts inside one record
(about 30 KB for one sample account), Id values included. The description
tells the model to show tables without Ids, which it can do, but the payload
is heavy. A renderer that writes one table per child BC would cut it. Not
changed in this review.

**F3. Siebel answers a malformed searchspec with "no data".** An unclosed
quote (`[Name] = 'abc`) returns HTTP 404 "There is no data for the requested
resource", exactly like a query with no matches. mcp-siebel cannot tell the
two apart. An unknown field name returns HTTP 500 and becomes an error result
correctly.

**F4. sort_spec in SQL form was silently ignored.** Siebel REST honours only
`Field:asc` / `Field:desc` (any case), a bare field (ascending), and comma
lists of those. `Created DESC` and `Created(DESCENDING)` return HTTP 200 in the
default order, and the spec's own example was `'Created DESC'`. A "5 most
recent" question came back with records from 1999 while the newest were from
2026. Fixed: the client rewrites the SQL forms (upper-case keyword only, so a
field like "Short Desc" is untouched), and the spec and `get_query_syntax`
show the right syntax.

**F5. No IN / NOT IN in searchspecs.** Siebel rejects them as an invalid search
specification (SBL-DAT-00501). The model reached for `NOT IN (...)` after
correctly reading the Status LOV. `get_query_syntax` now says so and gives the
OR / `<>` form.

**F6. Model behaviour the spec can only steer.** Guessing picklist values
(`[Status] = 'Open'`, `[Type] = 'Service Request'`) and standing in another
Business Object for one that is not REST-enabled. Two rules were added to
`siebel_usage_guide`, and the no-substitution rule is repeated in the
`list_business_objects` and `list_rest_enabled_components` descriptions,
where the model reads it at the moment it picks a Business Object. After
that, the German "service requests" prompt was answered correctly in 5 of 6
conversations; the sixth still answered from Action. Counting rows itself
instead of calling `count_records` (one off-by-one in a per-country table) is
already forbidden in `siebel_usage_guide` and still happens occasionally.

**F7. Siebel errors the model could correct were masked generically.**
SBL-EAI-50297 (BO not REST-enabled), SBL-DAT-00501 (invalid searchspec, e.g.
`IN`) and SBL-DAT-00416 (unknown field) all became "could not be retrieved",
so the model gave up, or probed other Business Objects. `_error_result` now
returns a specific masked text for each, saying what to do next (tell the
user / check the syntax and retry once / check the field names and retry
once). Every other error keeps the generic text.

## How this is kept true

- `tests/test_tool_contracts.py` replays HTTP exchanges recorded from the live
  Siebel (`tests/fixtures/siebel_26x/`) through each enabled tool and expects
  the recorded result, and fails on any request missing from the recording.
  It also covers checks 2, 4 and 5 for the whole spec, and that settings
  named in descriptions exist.
- `tests/test_tool_annotations.py` pins check 6.
- For an end-to-end run with a real user and ground truth, the puf_poc
  scripts `test/tool_smoke.py` (every tool, numbers compared with Siebel) and
  `test/chatemu_suite.py` (prompts through a ChatGPT-like client) can be
  pointed at any deployment. To refresh the fixtures, run the puf_poc
  recorder `test/record_contracts.py`.
