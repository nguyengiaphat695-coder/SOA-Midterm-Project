#!/bin/sh
set -eu
# Service roles own only their own database; the application never uses the admin login.
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" \
  --set=user_password="$USER_DB_PASSWORD" \
  --set=tuition_password="$TUITION_DB_PASSWORD" \
  --set=payment_password="$PAYMENT_DB_PASSWORD" <<'SQL'
CREATE ROLE user_service LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD :'user_password';
CREATE ROLE tuition_service LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD :'tuition_password';
CREATE ROLE payment_service LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD :'payment_password';
CREATE DATABASE user_db OWNER user_service;
CREATE DATABASE tuition_db OWNER tuition_service;
CREATE DATABASE payment_db OWNER payment_service;
REVOKE ALL ON DATABASE user_db FROM PUBLIC;
REVOKE ALL ON DATABASE tuition_db FROM PUBLIC;
REVOKE ALL ON DATABASE payment_db FROM PUBLIC;
SQL
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname user_db \
  -c 'SET ROLE user_service' -f /schema/02-user-db.sql
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname tuition_db \
  -c 'SET ROLE tuition_service' -f /schema/03-tuition-db.sql
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname payment_db \
  -c 'SET ROLE payment_service' -f /schema/04-payment-db.sql
# Optional real recipients are configured before the FIRST start, never edited in the payment UI.
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname user_db \
  --set=email_a="${DEMO_EMAIL_A:-user.a@demo.local}" \
  --set=email_b="${DEMO_EMAIL_B:-user.b@demo.local}" \
  --set=email_c="${DEMO_EMAIL_C:-user.c@demo.local}" \
  --set=email_d="${DEMO_EMAIL_D:-user.d@demo.local}" <<'SQL'
SET ROLE user_service;
UPDATE users SET email=:'email_a' WHERE username='nguyenvana';
UPDATE users SET email=:'email_b' WHERE username='tranthib';
UPDATE users SET email=:'email_c' WHERE username='phaminhc';
UPDATE users SET email=:'email_d' WHERE username='doquangd';
SQL
