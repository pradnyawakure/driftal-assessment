"""
Section 4 - Architecture Exercise
===================================
Pipeline: SuccessFactors -> Python -> Snowflake
Daily volume: 500,000 employee records

Design document below. Kept it to 2 pages as requested.
"""

ARCHITECTURE_DOCUMENT = """
==============================================================
  SuccessFactors -> Python -> Snowflake Pipeline Design
  Daily Volume: 500,000 Employee Records
==============================================================

1. HIGH-LEVEL FLOW
--------------------------------------------------------------

  SuccessFactors OData API
        |
        v
  Extractor Service -------> Dead-Letter Queue (S3/SQS) on failure
        |
        v
  Python Orchestrator (Airflow or Prefect)
        |
   streamed in 5k-record chunks
   validate -> transform -> dedup fingerprint
        |
        v
  Snowflake Loader
  COPY INTO staging -> MERGE into target (SCD Type 1)


2. MEMORY-EFFICIENT PROCESSING
--------------------------------------------------------------
The obvious problem with 500k records: you can't load them all
into RAM at once. The solution is a generator-based streaming
pipeline that keeps peak memory around 5MB regardless of total
record count.

  def extract_chunks(api_client, page_size=5000):
      skip = 0
      while True:
          page = api_client.get_employees(skip=skip, top=page_size)
          if not page:
              break
          yield page
          skip += page_size

  for chunk in extract_chunks(client):
      validated = [transform(r) for r in chunk if is_valid(r)]
      loader.stage(validated)   # write Parquet to S3 staging

Each chunk is staged as a Parquet file before hitting Snowflake.
Parquet is columnar so COPY INTO reads it in parallel and handles
500k rows fast. Each chunk is also independently retryable
(more on that below).


3. RETRY STRATEGY
--------------------------------------------------------------
Layer 1 - HTTP (SuccessFactors API):
  - 3 attempts, exponential back-off: 2s, 4s, 8s
  - Retry on: 429, 500-504, ConnectionError, Timeout
  - Fail immediately on: 400, 401, 403, 404 (no point retrying these)
  - Circuit breaker via tenacity: if more than 5 failures in 60s,
    open the circuit and page the on-call engineer rather than
    hammering a struggling API

Layer 2 - Chunk level:
  - Each 5k-record chunk gets a row in a checkpoint table
    (Postgres or Airflow XCom) with status: PENDING / IN_PROGRESS
    / DONE / FAILED
  - Pipeline restart picks up only PENDING/FAILED chunks
  - Re-staging an already-loaded chunk is safe because of dedup (§4)

Layer 3 - Snowflake COPY:
  - Use ON_ERROR = CONTINUE so one bad row doesn't abort the file
  - Rejected rows land in a Snowflake error table for manual review
  - Full load committed via MERGE so partial re-runs overwrite
    the same rows instead of creating duplicates


4. DUPLICATE DETECTION
--------------------------------------------------------------
Source key: employee_id (SuccessFactors UUID - guaranteed unique)

Content fingerprint approach:
  - Store MD5(employee_id + last_modified_timestamp) in a
    DEDUP_CONTROL table in Snowflake
  - MERGE condition:
      WHEN MATCHED AND fingerprint != stored_fingerprint -> UPDATE
      WHEN NOT MATCHED -> INSERT
  - Result: only actually-changed records consume write credits.
    Unchanged records are no-ops. At 500k/day this matters.

For the staging layer: S3 filenames include run_id + chunk_id
so accidental overwrites of prior-run files don't happen.


5. MONITORING AND ALERTING
--------------------------------------------------------------
Metrics (to Datadog or CloudWatch):
  - pipeline.records_extracted  (counter, per run)
  - pipeline.records_valid       (counter)
  - pipeline.records_failed      (counter)
  - pipeline.chunk_duration_ms   (histogram)
  - pipeline.snowflake_rows_merged (gauge)
  - pipeline.run_duration_seconds (timer)

Alerts (PagerDuty):
  - failed_count > 1% of total -> WARNING
  - failed_count > 5% of total -> CRITICAL, page on-call
  - run duration > 2x rolling average -> WARNING (regression)
  - pipeline didn't complete by 07:00 UTC -> CRITICAL (SLA breach)
  - Snowflake COPY error table has any rows -> Slack notification

Data lineage via OpenLineage/Marquez so engineers can trace any
record from SuccessFactors through to the final Snowflake table.


6. CREDENTIAL MANAGEMENT
--------------------------------------------------------------
Nothing in code or plaintext env vars.

AWS Secrets Manager (or Vault) holds:
  - SuccessFactors OAuth2 client_id / client_secret
  - Snowflake private key (key-pair auth preferred over password -
    supports rotation without pipeline downtime)
  - Snowflake account / warehouse / role

Secrets fetched at runtime via boto3/hvac with a 15-minute TTL.
The IAM role attached to the compute resource has GetSecretValue
permission only for the specific ARNs it needs - not a wildcard.
Secrets rotate quarterly with an automated smoke test to verify
connectivity before rotation finalises.


7. SCALABILITY
--------------------------------------------------------------
At current volume (500k/day):
  - Single Airflow DAG, 10 parallel chunk tasks, one Snowflake
    X-Small warehouse -> roughly 20-30 min end to end

At 10x volume (5M/day):
  - Replace the sequential chunk loop with a Kafka topic:
    extractor publishes pages, N consumer workers process in
    parallel
  - Snowflake MEDIUM/LARGE warehouse with auto-scaling

At 100x (50M+):
  - Move heavy transforms to Spark (EMR or Databricks)
  - Partition Snowflake target table by HIRE_DATE or COUNTRY to
    keep query performance stable as row count grows

Cost controls regardless of scale:
  - Snowflake warehouse auto-suspends after 60s idle
  - S3 staging files expire after 7 days (lifecycle policy)
  - After day 1 full load, switch SuccessFactors to delta
    extraction (changed-since filter) which cuts daily API
    call volume by roughly 95%

==============================================================
"""

if __name__ == "__main__":
    print(ARCHITECTURE_DOCUMENT)
