CREATE EXTENSION IF NOT EXISTS timescaledb;
CREATE TABLE IF NOT EXISTS candles (
    symbol text NOT NULL, ts bigint NOT NULL, o double precision NOT NULL,
    h double precision NOT NULL, l double precision NOT NULL, c double precision NOT NULL,
    vol double precision NOT NULL, closed boolean NOT NULL, received bigint NOT NULL,
    PRIMARY KEY (symbol, ts)
);
SELECT create_hypertable('candles', by_range('ts', 86400000::bigint), if_not_exists => TRUE);
CREATE TABLE IF NOT EXISTS channels (
    symbol text NOT NULL, name text NOT NULL, ts bigint NOT NULL, received bigint NOT NULL,
    payload jsonb NOT NULL, PRIMARY KEY(symbol,name)
);
CREATE TABLE IF NOT EXISTS status_events (
    id bigserial PRIMARY KEY, component text NOT NULL, state text NOT NULL, detail text NOT NULL,
    at bigint NOT NULL, UNIQUE(component,at)
);
CREATE INDEX IF NOT EXISTS status_component_time ON status_events(component,at DESC);
CREATE TABLE IF NOT EXISTS previews (
    id text PRIMARY KEY, symbol text NOT NULL, at bigint NOT NULL, detail text NOT NULL
);
CREATE TABLE IF NOT EXISTS event_items (
    source text NOT NULL, external_id text NOT NULL, title text NOT NULL, symbol text NOT NULL,
    published bigint NOT NULL, received bigint NOT NULL, url text, author text,
    PRIMARY KEY(source,external_id)
);
-- Market observations are never news jobs, including during historical backfill.
CREATE TABLE IF NOT EXISTS market_observations (
    id text PRIMARY KEY, symbol text NOT NULL, published bigint NOT NULL,
    received bigint NOT NULL, title text NOT NULL, detail text NOT NULL,
    author text NOT NULL, url text
);
CREATE INDEX IF NOT EXISTS observation_window ON market_observations(published DESC);
CREATE INDEX IF NOT EXISTS observation_contract ON market_observations(symbol,published DESC);
CREATE TABLE IF NOT EXISTS source_cursors(source text PRIMARY KEY, cursor_value text NOT NULL);
-- Successful first-page observations only. A missing sample is not zero delay.
CREATE TABLE IF NOT EXISTS news_fetch_clock (
    post_id text PRIMARY KEY, received bigint NOT NULL, opened bigint NOT NULL,
    finished bigint NOT NULL, prior bigint,
    CHECK(opened <= finished AND finished <= received AND (prior IS NULL OR prior <= opened))
);
CREATE INDEX IF NOT EXISTS news_clock_expiry ON news_fetch_clock(received);
CREATE TABLE IF NOT EXISTS tracked_accounts(
    handle text PRIMARY KEY, daily_budget integer NOT NULL CHECK(daily_budget BETWEEN 1 AND 10000),
    updated bigint NOT NULL
);
CREATE TABLE IF NOT EXISTS integration_audit (
    id bigserial PRIMARY KEY, action text NOT NULL, object_id text NOT NULL, at bigint NOT NULL
);
ALTER TABLE previews ADD COLUMN IF NOT EXISTS acknowledged_at bigint;
CREATE TABLE IF NOT EXISTS deliveries (
    event_id text NOT NULL, destination text NOT NULL CHECK(destination='local_preview'),
    state text NOT NULL DEFAULT 'queued', attempts integer NOT NULL DEFAULT 0,
    available_at bigint NOT NULL, processed_at bigint, error text,
    PRIMARY KEY(event_id,destination)
);
CREATE INDEX IF NOT EXISTS delivery_due ON deliveries(available_at) WHERE state='queued';

CREATE TABLE IF NOT EXISTS macro_observations (
  series text NOT NULL, period date NOT NULL, value double precision NOT NULL,
  retrieved bigint NOT NULL, PRIMARY KEY(series, period)
);
CREATE TABLE IF NOT EXISTS macro_revisions (
  series text NOT NULL, period date NOT NULL, value double precision NOT NULL,
  retrieved bigint NOT NULL, PRIMARY KEY(series,period,retrieved)
);
CREATE TABLE IF NOT EXISTS provider_runs (
  name text PRIMARY KEY, attempted bigint NOT NULL, success bigint, error text, next_run bigint NOT NULL
);
CREATE TABLE IF NOT EXISTS risk_settings (
  id boolean PRIMARY KEY DEFAULT TRUE CHECK(id), equity numeric NOT NULL CHECK(equity>0),
  risk_pct numeric NOT NULL, daily_pct numeric NOT NULL, cooldown_until bigint, daily_loss numeric NOT NULL
);
CREATE TABLE IF NOT EXISTS position_notes (
  id uuid PRIMARY KEY, symbol text NOT NULL, side text NOT NULL, contracts numeric NOT NULL,
  entry numeric NOT NULL, stop numeric NOT NULL, note text NOT NULL, updated bigint NOT NULL,
  archived boolean NOT NULL DEFAULT FALSE
);
CREATE TABLE IF NOT EXISTS risk_audit (
  id bigserial PRIMARY KEY, at bigint NOT NULL, action text NOT NULL, record jsonb NOT NULL
);
CREATE TABLE IF NOT EXISTS market_depth (
  symbol text PRIMARY KEY, received bigint NOT NULL, book jsonb NOT NULL, trades jsonb NOT NULL,
  idx jsonb NOT NULL
);
-- The snapshot tables have a bounded set of keys and a high rate of replacements.
-- Reserve page space for HOT updates without rewriting old data or overriding a local choice.
DO $$
DECLARE
    target regclass;
BEGIN
    FOREACH target IN ARRAY ARRAY['public.channels'::regclass, 'public.market_depth'::regclass] LOOP
        IF NOT EXISTS (
            SELECT FROM pg_class c CROSS JOIN LATERAL pg_options_to_table(c.reloptions) AS opt
            WHERE c.oid = target AND opt.option_name = 'fillfactor'
        ) THEN
            EXECUTE format('ALTER TABLE %s SET (fillfactor=70)', target);
        END IF;
    END LOOP;
END $$;
CREATE TABLE IF NOT EXISTS interval_bars (
  symbol text NOT NULL, frame text NOT NULL, ts bigint NOT NULL, payload jsonb NOT NULL, PRIMARY KEY(symbol,frame,ts)
);
CREATE INDEX IF NOT EXISTS events_by_source_time ON event_items(source,published DESC,external_id);
CREATE INDEX IF NOT EXISTS events_by_time ON event_items(published DESC);
CREATE INDEX IF NOT EXISTS events_by_received ON event_items(received DESC,source DESC,external_id DESC);
-- One owner per private Atlas installation. The reader stores references, not
-- copies of articles, raw social payloads or account and exchange data.
CREATE TABLE IF NOT EXISTS reader_profile (
    singleton boolean PRIMARY KEY DEFAULT true CHECK(singleton),
    revision bigint NOT NULL DEFAULT 0,
    checkpoint bigint NOT NULL DEFAULT 0,
    terms text[] NOT NULL DEFAULT '{}',
    authors text[] NOT NULL DEFAULT '{}',
    symbols text[] NOT NULL DEFAULT '{}'
);
INSERT INTO reader_profile(singleton) VALUES (true) ON CONFLICT DO NOTHING;
CREATE TABLE IF NOT EXISTS reader_marks (
    source text NOT NULL, external_id text NOT NULL,
    revision bigint NOT NULL, saved boolean NOT NULL, note text NOT NULL DEFAULT '',
    updated bigint NOT NULL, PRIMARY KEY (source,external_id),
    FOREIGN KEY(source,external_id) REFERENCES event_items(source,external_id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS reader_saved ON reader_marks(updated DESC) WHERE saved;
CREATE INDEX IF NOT EXISTS status_by_time ON status_events(at);
CREATE TABLE IF NOT EXISTS maintenance_windows (
  id text PRIMARY KEY, begins bigint NOT NULL, ends bigint, title text NOT NULL, service text NOT NULL, link text
);
ALTER TABLE event_items ADD COLUMN IF NOT EXISTS scheduled bigint;
ALTER TABLE previews ADD COLUMN IF NOT EXISTS rule text NOT NULL DEFAULT 'rvol20:v1';
ALTER TABLE previews ADD COLUMN IF NOT EXISTS lifecycle text NOT NULL DEFAULT 'watching';
ALTER TABLE previews ADD COLUMN IF NOT EXISTS reference_price double precision;
CREATE TABLE IF NOT EXISTS signal_history (
  event_id text NOT NULL REFERENCES previews(id), state text NOT NULL, at bigint NOT NULL,
  reason text NOT NULL, PRIMARY KEY(event_id,state)
);
CREATE TABLE IF NOT EXISTS social_usage (
  handle text NOT NULL, day date NOT NULL, reserved integer NOT NULL, retry_after bigint NOT NULL, error text,
  PRIMARY KEY(handle,day)
);
ALTER TABLE risk_settings ADD COLUMN IF NOT EXISTS loss_day date DEFAULT (now() AT TIME ZONE 'UTC')::date;
CREATE TABLE IF NOT EXISTS telegram_queue (
 event_id text PRIMARY KEY REFERENCES previews(id), state text NOT NULL DEFAULT 'queued',
 available_at bigint NOT NULL, attempts integer NOT NULL DEFAULT 0, error text
);
CREATE TABLE IF NOT EXISTS derivative_minutes (
  symbol text NOT NULL, name text NOT NULL, bucket bigint NOT NULL, ts bigint NOT NULL,
  payload jsonb NOT NULL, PRIMARY KEY(symbol,name,bucket)
);
SELECT create_hypertable('derivative_minutes',by_range('bucket',86400000::bigint),if_not_exists=>TRUE);
ALTER TABLE previews ADD COLUMN IF NOT EXISTS features jsonb NOT NULL DEFAULT '{}';
ALTER TABLE previews ADD COLUMN IF NOT EXISTS invalidation_price double precision;
CREATE TABLE IF NOT EXISTS event_entities (
  source text NOT NULL, external_id text NOT NULL, entity text NOT NULL,
  PRIMARY KEY(source,external_id,entity),
  FOREIGN KEY(source,external_id) REFERENCES event_items(source,external_id)
);
CREATE TABLE IF NOT EXISTS event_versions (
  source text NOT NULL,external_id text NOT NULL,seen bigint NOT NULL,title text NOT NULL,scheduled bigint,
  PRIMARY KEY(source,external_id,seen)
);
CREATE OR REPLACE FUNCTION atlas_event_revision() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  INSERT INTO event_versions VALUES(NEW.source,NEW.external_id,(extract(epoch from clock_timestamp())*1000)::bigint,NEW.title,NEW.scheduled) ON CONFLICT DO NOTHING;
  IF NEW.author IS NOT NULL THEN
    INSERT INTO event_entities VALUES(NEW.source,NEW.external_id,NEW.author) ON CONFLICT DO NOTHING;
  END IF;
  INSERT INTO event_entities VALUES(NEW.source,NEW.external_id,NEW.symbol) ON CONFLICT DO NOTHING;
  RETURN NEW;
END $$;
CREATE OR REPLACE TRIGGER atlas_event_revision AFTER INSERT OR UPDATE OF title,scheduled ON event_items
  FOR EACH ROW EXECUTE FUNCTION atlas_event_revision();
INSERT INTO event_entities SELECT source,external_id,symbol FROM event_items ON CONFLICT DO NOTHING;
INSERT INTO event_entities SELECT source,external_id,author FROM event_items WHERE author IS NOT NULL ON CONFLICT DO NOTHING;
CREATE TABLE IF NOT EXISTS workspace_layouts (
  name text PRIMARY KEY, config jsonb NOT NULL, is_default boolean NOT NULL DEFAULT false, removed boolean NOT NULL DEFAULT false
);
CREATE UNIQUE INDEX IF NOT EXISTS workspace_default ON workspace_layouts(is_default) WHERE is_default;
ALTER TABLE risk_settings ADD COLUMN IF NOT EXISTS discipline jsonb NOT NULL DEFAULT '{}';
CREATE TABLE IF NOT EXISTS event_entity_registry (
  id text PRIMARY KEY, name text NOT NULL, aliases text[] NOT NULL, instruments text[] NOT NULL
);
INSERT INTO event_entity_registry(id,name,aliases,instruments) VALUES
 ('FED','美联储',ARRAY['Federal Reserve','FOMC','美联储'],ARRAY[]::text[]),
 ('ECB','欧洲央行',ARRAY['European Central Bank','欧央行','欧洲央行'],ARRAY[]::text[]),
 ('UST','美国财政部',ARRAY['TreasuryDirect','US Treasury','美国财政部','美国国债'],ARRAY[]::text[]),
 ('USD','美元',ARRAY['US dollar','美元'],ARRAY[]::text[]),
 ('EUR','欧元',ARRAY['euro','欧元'],ARRAY[]::text[]),
 ('CPI','消费价格指数',ARRAY['consumer price index','消费价格指数'],ARRAY[]::text[]),
 ('NFP','非农就业',ARRAY['nonfarm payrolls','非农'],ARRAY[]::text[]),
 ('SOFR','担保隔夜融资利率',ARRAY['secured overnight financing rate','担保隔夜融资利率'],ARRAY[]::text[]),
 ('WTI','WTI 原油',ARRAY['West Texas Intermediate','西得克萨斯'],ARRAY[]::text[]),
 ('BINANCE','币安',ARRAY['币安'],ARRAY[]::text[])
ON CONFLICT (id) DO NOTHING;
-- Preserve the current value of records that predate revision tracking, at migration time.
INSERT INTO event_versions(source,external_id,seen,title,scheduled)
SELECT source,external_id,(extract(epoch FROM statement_timestamp())*1000)::bigint,title,scheduled
FROM event_items e WHERE NOT EXISTS (
 SELECT 1 FROM event_versions v WHERE v.source=e.source AND v.external_id=e.external_id
) ON CONFLICT DO NOTHING;
ALTER TABLE telegram_queue ADD COLUMN IF NOT EXISTS message_id bigint;
ALTER TABLE telegram_queue ADD COLUMN IF NOT EXISTS destination_ref text;
ALTER TABLE telegram_queue ADD COLUMN IF NOT EXISTS processed_at bigint;
ALTER TABLE previews ADD COLUMN IF NOT EXISTS dedupe_key text GENERATED ALWAYS AS (symbol || ':' || rule) STORED;
ALTER TABLE previews ADD COLUMN IF NOT EXISTS expires_at bigint GENERATED ALWAYS AS (at + 360000) STORED;
ALTER TABLE previews ADD COLUMN IF NOT EXISTS severity text GENERATED ALWAYS AS (CASE WHEN rule='rvol20:v1' THEN 'P2' ELSE 'P3' END) STORED;
ALTER TABLE previews ADD COLUMN IF NOT EXISTS cooldown_seconds integer NOT NULL DEFAULT 180;
CREATE TABLE IF NOT EXISTS alert_delivery_gates (
  destination text NOT NULL, dedupe_key text NOT NULL, event_id text NOT NULL, allow_after bigint NOT NULL,
  PRIMARY KEY(destination,dedupe_key)
);
ALTER TABLE previews ADD COLUMN IF NOT EXISTS aggregation_window integer NOT NULL DEFAULT 60;
ALTER TABLE deliveries ADD COLUMN IF NOT EXISTS grouped_into text REFERENCES previews(id);
ALTER TABLE telegram_queue ADD COLUMN IF NOT EXISTS grouped_into text REFERENCES previews(id);
CREATE INDEX IF NOT EXISTS deliveries_group ON deliveries(grouped_into) WHERE grouped_into IS NOT NULL;
CREATE TABLE IF NOT EXISTS relationship_models (
 id uuid PRIMARY KEY, revision integer NOT NULL, config jsonb NOT NULL, updated bigint NOT NULL, archived boolean NOT NULL
);
CREATE TABLE IF NOT EXISTS relationship_versions (
 id uuid REFERENCES relationship_models(id), revision integer NOT NULL, updated bigint NOT NULL, actor text NOT NULL,
 action text NOT NULL, config jsonb NOT NULL, PRIMARY KEY(id,revision)
);

-- Explicit monitoring membership, independent of the browser's favorites.
CREATE TABLE IF NOT EXISTS monitored_markets (
    symbol text PRIMARY KEY
);

ALTER TABLE tracked_accounts ALTER COLUMN daily_budget DROP NOT NULL;
CREATE TABLE IF NOT EXISTS x_forward_queue (
    post_id text PRIMARY KEY, state text NOT NULL DEFAULT 'queued',
    due bigint NOT NULL, updated bigint NOT NULL, attempts integer NOT NULL DEFAULT 0,
    message_id bigint, error text
);
CREATE INDEX IF NOT EXISTS x_forward_due ON x_forward_queue(due) WHERE state='queued';
CREATE TABLE IF NOT EXISTS x_service_health (
    component text PRIMARY KEY, state text NOT NULL, detail text NOT NULL,
    at bigint NOT NULL, last_success bigint
);
CREATE TABLE IF NOT EXISTS x_stream_gaps (
    id bigserial PRIMARY KEY, handle text NOT NULL, starts bigint NOT NULL, ends bigint NOT NULL,
    due bigint NOT NULL, page text, error text
);

CREATE TABLE IF NOT EXISTS news_forward_queue (LIKE x_forward_queue INCLUDING DEFAULTS, PRIMARY KEY (post_id));
CREATE INDEX IF NOT EXISTS news_forward_due ON news_forward_queue(due) WHERE state='queued';
CREATE TABLE IF NOT EXISTS jin10_tool_usage (
    tool text NOT NULL, day date NOT NULL, calls integer NOT NULL CHECK (calls BETWEEN 1 AND 1500),
    PRIMARY KEY(tool,day)
);

CREATE TABLE IF NOT EXISTS event_ai (
    source text NOT NULL CHECK(source IN ('News','X')), external_id text NOT NULL,
    due bigint NOT NULL, attempts integer NOT NULL DEFAULT 0, detail text NOT NULL DEFAULT '',
    result jsonb, error text, completed bigint, threshold integer, notify boolean,
    PRIMARY KEY(source,external_id),
    FOREIGN KEY(source,external_id) REFERENCES event_items(source,external_id) ON DELETE CASCADE
);
-- Legacy jobs stay readable, without incurring new API charges or stale deliveries.
ALTER TABLE event_ai ADD COLUMN IF NOT EXISTS pipeline text;
CREATE INDEX IF NOT EXISTS event_ai_openai_due ON event_ai(due,external_id)
    WHERE result IS NULL AND pipeline='openai';
CREATE INDEX IF NOT EXISTS event_ai_pending ON event_ai(due) WHERE result IS NULL;
CREATE INDEX IF NOT EXISTS event_ai_links ON event_ai USING gin ((result->'links'));

-- Keep legacy Codex evidence pages out of the live model queue. These sparse
-- keys can be counted without reading the JSON body of each historical item.
CREATE INDEX IF NOT EXISTS news_review_all ON event_ai(external_id)
 WHERE source='News' AND result->>'provider'='codex_chatgpt' AND result ? 'backfill';
CREATE INDEX IF NOT EXISTS news_review_major ON event_ai(external_id)
 WHERE source='News' AND result->>'provider'='codex_chatgpt' AND result ? 'backfill'
 AND result->>'score' IN ('4','5');
CREATE INDEX IF NOT EXISTS news_review_linked ON event_ai(external_id)
 WHERE source='News' AND result->>'provider'='codex_chatgpt' AND result ? 'backfill'
 AND jsonb_typeof(result->'links')='object' AND result->'links'<>'{}'::jsonb;
CREATE INDEX IF NOT EXISTS news_review_disputed ON event_ai(external_id)
 WHERE source='News' AND result->>'provider'='codex_chatgpt' AND result ? 'backfill'
 AND (result->'quality'->>'uncertain') ~ '^[+]?[0-9]*[1-9][0-9]*$';

-- Wake the API after commit. Notification payloads carry no message text or identifiers.
CREATE OR REPLACE FUNCTION atlas_wire_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    PERFORM pg_notify('atlas_wire','changed');
    RETURN NULL;
END
$$;
CREATE OR REPLACE TRIGGER atlas_wire_insert AFTER INSERT ON event_items
    FOR EACH ROW EXECUTE FUNCTION atlas_wire_change();
CREATE OR REPLACE TRIGGER atlas_wire_edit AFTER UPDATE OF title,published,scheduled,received,author,symbol,url ON event_items
    FOR EACH ROW WHEN ((OLD.title,OLD.published,OLD.scheduled,OLD.received,OLD.author,OLD.symbol,OLD.url)
            IS DISTINCT FROM (NEW.title,NEW.published,NEW.scheduled,NEW.received,NEW.author,NEW.symbol,NEW.url))
    EXECUTE FUNCTION atlas_wire_change();
CREATE OR REPLACE TRIGGER atlas_wire_removal AFTER DELETE ON event_items
    FOR EACH ROW EXECUTE FUNCTION atlas_wire_change();
CREATE OR REPLACE TRIGGER atlas_wire_review AFTER INSERT OR UPDATE OF result,completed,pipeline,detail OR DELETE ON event_ai
    FOR EACH ROW EXECUTE FUNCTION atlas_wire_change();
CREATE OR REPLACE TRIGGER atlas_wire_entities AFTER INSERT OR UPDATE OR DELETE ON event_entities
    FOR EACH ROW EXECUTE FUNCTION atlas_wire_change();
CREATE OR REPLACE TRIGGER atlas_wire_catalog AFTER INSERT OR UPDATE OR DELETE ON event_entity_registry
    FOR EACH ROW EXECUTE FUNCTION atlas_wire_change();

ALTER TABLE x_forward_queue ADD COLUMN IF NOT EXISTS needs_ai_edit boolean NOT NULL DEFAULT false;
CREATE INDEX IF NOT EXISTS x_pending_edits ON x_forward_queue(due) WHERE needs_ai_edit;

CREATE TABLE IF NOT EXISTS telegram_chart_requests (
    update_id bigint PRIMARY KEY, thread_id bigint NOT NULL, original bigint NOT NULL,
    symbol text NOT NULL, state text NOT NULL DEFAULT 'queued', due bigint NOT NULL,
    attempts integer NOT NULL DEFAULT 0, message_ids bigint[], error text
);
CREATE INDEX IF NOT EXISTS telegram_chart_due ON telegram_chart_requests(due) WHERE state='queued';
CREATE INDEX IF NOT EXISTS x_forward_messages ON x_forward_queue(message_id) WHERE state='accepted';
CREATE INDEX IF NOT EXISTS news_forward_messages ON news_forward_queue(message_id) WHERE state='accepted';

CREATE TABLE IF NOT EXISTS telegram_assistant_requests (
  update_id bigint PRIMARY KEY, thread_id bigint NOT NULL, sender_id bigint NOT NULL,
  original bigint NOT NULL, question text NOT NULL, symbol text, model text,
  answer text, reply_id bigint, state text NOT NULL DEFAULT 'queued', due bigint NOT NULL
);
CREATE INDEX IF NOT EXISTS telegram_assistant_conversation
  ON telegram_assistant_requests(thread_id,sender_id,update_id DESC);
CREATE TABLE IF NOT EXISTS telegram_assistant_models (
  thread_id bigint NOT NULL, sender_id bigint NOT NULL, model text,
  PRIMARY KEY(thread_id,sender_id)
);
ALTER TABLE telegram_assistant_models ADD COLUMN IF NOT EXISTS effort text;

-- Each edit or re-arm has its own identity, including after deletion/recreation.
CREATE SEQUENCE IF NOT EXISTS market_watch_revision;
ALTER TABLE monitored_markets ADD COLUMN IF NOT EXISTS revision bigint NOT NULL DEFAULT nextval('market_watch_revision');
ALTER TABLE monitored_markets ADD COLUMN IF NOT EXISTS intent text NOT NULL DEFAULT 'either' CHECK(intent IN ('up','down','either'));
ALTER TABLE monitored_markets ADD COLUMN IF NOT EXISTS level double precision CHECK(level > 0);
ALTER TABLE monitored_markets ADD COLUMN IF NOT EXISTS started bigint NOT NULL DEFAULT (extract(epoch from clock_timestamp())*1000)::bigint;
ALTER TABLE monitored_markets ADD COLUMN IF NOT EXISTS until_ms bigint;
ALTER TABLE monitored_markets ADD COLUMN IF NOT EXISTS episodes jsonb NOT NULL DEFAULT '{}';
CREATE INDEX IF NOT EXISTS previews_by_symbol_time ON previews(symbol,at DESC);
CREATE INDEX IF NOT EXISTS events_by_effective_time ON event_items((coalesce(scheduled,published)) DESC);
CREATE INDEX IF NOT EXISTS watch_latest ON previews(symbol, (features->>'watch_revision'), at DESC) WHERE features ? 'watch_revision';
CREATE INDEX IF NOT EXISTS telegram_pending ON telegram_queue(available_at) WHERE state IN ('queued','sending');

CREATE TABLE IF NOT EXISTS price_alerts (
    id uuid PRIMARY KEY, symbol text NOT NULL, target numeric NOT NULL CHECK (target > 0),
    direction text NOT NULL CHECK (direction IN ('up','down')),
    created_at bigint NOT NULL, state text NOT NULL CHECK (state IN
        ('armed','queued','sending','accepted','failed','unknown','cancelled')),
    triggered_at bigint, hit_price numeric, available_at bigint NOT NULL DEFAULT 0,
    attempts integer NOT NULL DEFAULT 0, message_id bigint
);
ALTER TABLE price_alerts ADD COLUMN IF NOT EXISTS telegram_general boolean NOT NULL DEFAULT false;
ALTER TABLE price_alerts ADD COLUMN IF NOT EXISTS bark_state text
    CHECK (bark_state IN ('sending','retry','accepted'));
ALTER TABLE price_alerts ADD COLUMN IF NOT EXISTS bark_due bigint NOT NULL DEFAULT 0;
ALTER TABLE price_alerts ADD COLUMN IF NOT EXISTS bark_attempts integer NOT NULL DEFAULT 0;
CREATE INDEX IF NOT EXISTS price_alert_bark_due ON price_alerts(triggered_at,id)
    WHERE triggered_at IS NOT NULL AND state <> 'cancelled' AND bark_state IS DISTINCT FROM 'accepted';
CREATE UNIQUE INDEX IF NOT EXISTS price_alert_armed ON price_alerts(symbol,direction,target) WHERE state='armed';
CREATE INDEX IF NOT EXISTS price_alert_due ON price_alerts(available_at) WHERE state IN ('queued','sending');
CREATE INDEX IF NOT EXISTS price_alert_history ON price_alerts(symbol,created_at DESC);

-- Record the touch and enqueue the one-shot notification in the market write transaction.
CREATE OR REPLACE FUNCTION record_price_touch() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    high_price numeric;
    low_price numeric;
    observed_at bigint := NEW.ts;
    received_at bigint;
BEGIN
    IF TG_TABLE_NAME = 'channels' THEN
        high_price := (NEW.payload->>'last')::numeric;
        low_price := high_price;
        received_at := NEW.received;
    ELSE
        high_price := (NEW.payload->>'h')::numeric;
        low_price := (NEW.payload->>'l')::numeric;
        observed_at := NEW.ts + 999;
        received_at := (NEW.payload->>'received')::bigint;
    END IF;
    IF observed_at BETWEEN received_at - 30000 AND received_at + 1000 THEN
        UPDATE price_alerts SET state='queued', triggered_at=observed_at,
            hit_price=CASE direction WHEN 'up' THEN high_price ELSE low_price END,
            available_at=received_at
        WHERE symbol=NEW.symbol AND state='armed' AND created_at<=NEW.ts
            AND ((direction='up' AND target<=high_price) OR (direction='down' AND target>=low_price));
    END IF;
    RETURN NULL;
END
$$;
CREATE OR REPLACE TRIGGER price_alert_ticker AFTER INSERT OR UPDATE ON channels
    FOR EACH ROW WHEN (NEW.name='tickers') EXECUTE FUNCTION record_price_touch();
CREATE OR REPLACE TRIGGER price_alert_second AFTER INSERT OR UPDATE ON interval_bars
    FOR EACH ROW WHEN (NEW.frame='1s' AND (NEW.payload->>'closed')::boolean AND (NEW.payload->>'vol')::numeric>0)
    EXECUTE FUNCTION record_price_touch();

CREATE TABLE IF NOT EXISTS automatic_relations (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    generated_at bigint NOT NULL, fit_end bigint NOT NULL, pairs jsonb NOT NULL
);
CREATE INDEX IF NOT EXISTS recent_lagging_peers ON previews(at DESC,symbol) WHERE features ? 'peers';

CREATE TABLE IF NOT EXISTS general_trend_episodes (
    symbol text NOT NULL, direction text NOT NULL CHECK(direction IN ('up','down')),
    started bigint NOT NULL, last_match bigint NOT NULL, PRIMARY KEY(symbol,direction)
);

-- An explicit false survives repeated imports from an older desktop.
CREATE TABLE IF NOT EXISTS digest_favorites (
    symbol text PRIMARY KEY, starred boolean NOT NULL
);
CREATE TABLE IF NOT EXISTS daily_digests (
    id text PRIMARY KEY, cutoff bigint NOT NULL, pdf bytea NOT NULL,
    state text NOT NULL DEFAULT 'ready', retry_at bigint NOT NULL DEFAULT 0,
    message_id bigint
);

ALTER TABLE daily_digests ADD COLUMN IF NOT EXISTS caption text;
ALTER TABLE daily_digests ADD COLUMN IF NOT EXISTS report jsonb;

CREATE TABLE IF NOT EXISTS news_subscriptions (
    provider text PRIMARY KEY CHECK (provider IN ('fed', 'ecb'))
);
