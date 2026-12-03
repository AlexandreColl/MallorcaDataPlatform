{#- Stores the outcome of a `dbt build` in ops.dbt_runs (on-run-end hook): how many nodes passed, warned, failed and
    were skipped, and which ones failed or warned. Only `build`: the other commands that run the hook (docs generate,
    source freshness, test...) do not rebuild gold. -#}
{% macro record_dbt_run(results) -%}
{%- if execute and flags.WHICH == 'build' -%}
    {%- set count = namespace(passed=0, warned=0, failed=0, skipped=0) -%}
    {%- set problems = [] -%}
    {%- for result in results -%}
        {%- set status = result.status | string | lower -%}
        {%- if status in ('success', 'pass') -%}
            {%- set count.passed = count.passed + 1 -%}
        {%- elif status == 'skipped' -%}
            {%- set count.skipped = count.skipped + 1 -%}
        {%- elif status in ('warn', 'error', 'fail', 'runtime error', 'partial success') -%}
            {%- if status == 'warn' -%}
                {%- set count.warned = count.warned + 1 -%}
            {%- else -%}
                {%- set count.failed = count.failed + 1 -%}
            {%- endif -%}
            {%- do problems.append({
                'node': result.node.name,
                'type': result.node.resource_type | string,
                'status': 'warn' if status == 'warn' else 'fail',
                'failures': result.failures,
                'message': (result.message or '') | truncate(500, true),
            }) -%}
        {%- endif -%}
    {%- endfor -%}
    {%- set args = invocation_args_dict -%}
    {%- set selected = args.get('select') or args.get('exclude') or args.get('selector')
        or args.get('resource_types') or args.get('exclude_resource_types') -%}
    insert into ops.dbt_runs
        (invocation_id, full_build, succeeded, passed, warned, failed, skipped, problems, started_at)
    values (
        '{{ invocation_id }}',
        {{ 'false' if selected else 'true' }},
        {{ 'true' if count.failed == 0 else 'false' }},
        {{ count.passed }},
        {{ count.warned }},
        {{ count.failed }},
        {{ count.skipped }},
        '{{ tojson(problems) | replace("'", "''") }}'::jsonb,
        '{{ run_started_at.isoformat() }}'::timestamptz
    )
{%- endif -%}
{%- endmacro %}
