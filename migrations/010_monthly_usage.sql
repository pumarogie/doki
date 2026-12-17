-- Usage events are append-only until retention removes closed months.
-- Install the trigger before backfilling so concurrent inserts wait for commit.
CREATE TABLE monthly_usage (
    api_key_id bigint NOT NULL REFERENCES api_key ON DELETE RESTRICT,
    month_start date NOT NULL,
    product text NOT NULL,
    operation text NOT NULL,
    calls bigint NOT NULL,
    pages bigint NOT NULL,
    PRIMARY KEY (api_key_id, month_start, product, operation)
);

CREATE FUNCTION count_usage_event() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    INSERT INTO monthly_usage (api_key_id, month_start, product, operation, calls, pages)
    VALUES (NEW.api_key_id, date_trunc('month', NEW.created_at AT TIME ZONE 'UTC')::date,
            NEW.product, NEW.operation, 1, NEW.page_count)
    ON CONFLICT (api_key_id, month_start, product, operation) DO UPDATE
    SET calls = monthly_usage.calls + 1, pages = monthly_usage.pages + excluded.pages;
    RETURN NEW;
END;
$$;

CREATE TRIGGER usage_event_insert AFTER INSERT ON usage_event
FOR EACH ROW EXECUTE FUNCTION count_usage_event();

-- Only the current month is queried. Historical detail stays in usage_event.
INSERT INTO monthly_usage (api_key_id, month_start, product, operation, calls, pages)
SELECT api_key_id, date_trunc('month', created_at AT TIME ZONE 'UTC')::date,
       product, operation, count(*), sum(page_count)
FROM usage_event
WHERE created_at >= (date_trunc('month', now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC')
GROUP BY 1, 2, 3, 4;
