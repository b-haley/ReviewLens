\set ON_ERROR_STOP on
\getenv app_user RL_APP_USER
\getenv app_password RL_APP_PASSWORD
\getenv migration_user RL_MIGRATION_USER
\getenv migration_password RL_MIGRATION_PASSWORD
\getenv admin_password POSTGRES_PASSWORD
-- Fail closed: blank or reused credentials are not accepted.
SELECT (length(:'app_password') > 0 AND length(:'migration_password') > 0
    AND :'app_password' <> :'migration_password' AND :'app_password' <> :'admin_password'
    AND :'migration_password' <> :'admin_password' AND :'app_user' <> :'migration_user'
    AND :'app_user' <> 'postgres' AND :'migration_user' <> 'postgres') AS valid_credentials \gset
\if :valid_credentials
\else
    \echo 'Database passwords must be nonempty and distinct; run db preflight.'
    SELECT 1 / 0;
\endif
CREATE EXTENSION IF NOT EXISTS vector;
SELECT format('CREATE ROLE %I LOGIN PASSWORD %L', :'migration_user', :'migration_password') \gexec
SELECT format('CREATE ROLE %I LOGIN PASSWORD %L', :'app_user', :'app_password') \gexec
SELECT format('REVOKE CONNECT ON DATABASE %I FROM PUBLIC', current_database()) \gexec
SELECT format('GRANT CONNECT ON DATABASE %I TO %I, %I', current_database(), :'app_user', :'migration_user') \gexec
SELECT format('ALTER SCHEMA public OWNER TO %I', :'migration_user') \gexec
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
SELECT format('GRANT USAGE ON SCHEMA public TO %I', :'app_user') \gexec
SELECT format('ALTER DEFAULT PRIVILEGES FOR ROLE %I IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO %I', :'migration_user', :'app_user') \gexec
