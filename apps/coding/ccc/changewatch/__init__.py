"""Change watch: upcoming changes from the publishers, refreshed on a schedule.

Modules:
    sources     the registry of publishers (cw_source)
    fetch       HTTP with an honest user agent, robots.txt, crawl delays, conditional requests, retries
    normalize   main-content extraction and hashing for snapshots
    parsers/    deterministic parsers, one per kind of source; each yields cw_item candidates
    runner      one check of one source: fetch, snapshot, parse, compare, store, events
    seed        the seed calendar (ccc/changewatch/seed.json) and expected-event templates
    expected    expected items, and their confirmation by detected items
    reader      LLM reading of page and bulletin items through the GitHub Copilot SDK, quotes verified
    impact      pluggable calculators: encounters and claims a change touches
    scheduler   the background job and the loop that runs due checks
    store       the tables (schema.sql) and every read and write
"""
