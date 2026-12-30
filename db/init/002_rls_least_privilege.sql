-- Row Level Security policies for tenant data isolation.
-- Note: role creation and GRANTs for APP_DB_USER are applied dynamically by seed.py
-- using environment credentials so no passwords are hardcoded in SQL files.

ALTER TABLE accounts ENABLE ROW LEVEL SECURITY;
ALTER TABLE accounts FORCE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS accounts_isolation ON accounts;
CREATE POLICY accounts_isolation ON accounts
    USING (
        current_setting('app.bypass_rls', true) = 'on'
        OR user_id::text = NULLIF(current_setting('app.current_user_id', true), '')
    )
    WITH CHECK (
        current_setting('app.bypass_rls', true) = 'on'
        OR user_id::text = NULLIF(current_setting('app.current_user_id', true), '')
    );

ALTER TABLE jobs ENABLE ROW LEVEL SECURITY;
ALTER TABLE jobs FORCE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS jobs_isolation ON jobs;
CREATE POLICY jobs_isolation ON jobs
    USING (
        current_setting('app.bypass_rls', true) = 'on'
        OR user_id::text = NULLIF(current_setting('app.current_user_id', true), '')
    )
    WITH CHECK (
        current_setting('app.bypass_rls', true) = 'on'
        OR user_id::text = NULLIF(current_setting('app.current_user_id', true), '')
    );

ALTER TABLE credit_ledger ENABLE ROW LEVEL SECURITY;
ALTER TABLE credit_ledger FORCE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS credit_ledger_isolation ON credit_ledger;
CREATE POLICY credit_ledger_isolation ON credit_ledger
    USING (
        current_setting('app.bypass_rls', true) = 'on'
        OR user_id::text = NULLIF(current_setting('app.current_user_id', true), '')
    )
    WITH CHECK (
        current_setting('app.bypass_rls', true) = 'on'
        OR user_id::text = NULLIF(current_setting('app.current_user_id', true), '')
    );
