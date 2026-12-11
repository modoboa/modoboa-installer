#!/bin/sh

PATH="/usr/bin:/usr/local/bin:/bin"

# HOME is the mailbox's one here, hence the explicit password file
PGPASSFILE=%modoboa_dbcredentials psql -h %dbhost -p %dbport -U %modoboa_dbuser -d %modoboa_dbname -w -c "UPDATE core_user SET last_login=now() WHERE username='$USER'" > /dev/null

exec "$@"
