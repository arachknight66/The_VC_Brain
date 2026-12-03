\getenv runtime_password VC_BRAIN_RUNTIME_DB_PASSWORD
CREATE ROLE vc_runtime LOGIN PASSWORD :'runtime_password';
CREATE EXTENSION IF NOT EXISTS vector;
