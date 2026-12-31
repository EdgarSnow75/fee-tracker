DROP TABLE IF EXISTS proposals, refused_rows, fee_versions, channels;

CREATE TABLE channels(
    id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY, 
    channel_name TEXT UNIQUE NOT NULL,
    provider TEXT NOT NULL,
    kind TEXT NOT NULL,
    country TEXT NOT NULL
);

CREATE TABLE fee_versions(
    id BIGINT    GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    channel_id INTEGER NOT NULL REFERENCES channels(id),
    percent NUMERIC(5, 2) NOT NULL,
    fixed NUMERIC(6, 2) NOT NULL,
    valid_from DATE NOT NULL,
    valid_to DATE,
    source TEXT NOT NULL,
    entered_by TEXT NOT NULL,
    entered_at TIMESTAMPTZ NOT NULL,
    approved_by TEXT,
    CONSTRAINT percent_range CHECK(percent >= 0 AND percent <= 100),
    CONSTRAINT fixed_non_negative CHECK(fixed >= 0),
    CONSTRAINT dates_in_order CHECK(valid_from < valid_to OR valid_to IS NULL)
);

CREATE UNIQUE INDEX one_open_fee ON fee_versions(channel_id) WHERE valid_to IS NULL;

CREATE TABLE refused_rows(
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    file TEXT NOT NULL,
    content TEXT NOT NULL,
    reason TEXT NOT NULL,
    line INTEGER NOT NULL,
    seen_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE proposals(
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    notice TEXT NOT NULL,
    reply TEXT NOT NULL,
    model TEXT NOT NULL,
    remarks TEXT NOT NULL,
    status TEXT NOT NULL CONSTRAINT known_status CHECK (status IN ('waiting', 'stopped', 'approved', 'refused')),
    channel_id INTEGER REFERENCES channels(id),
    percent NUMERIC(5, 2),
    fixed NUMERIC(6, 2),
    valid_from DATE,
    sentence TEXT,
    created_at TIMESTAMPTZ NOT NULL,
    decided_by TEXT,
    decided_at TIMESTAMPTZ,
    CONSTRAINT decision_has_a_name CHECK((decided_by IS NOT NULL) = (status IN ('approved', 'refused')))
)