#!/bin/sh

# HOME is the mailbox's one here, hence the explicit option file
echo "UPDATE core_user SET last_login=now() WHERE username='$USER'" | mysql --defaults-extra-file=%modoboa_dbcredentials -h %dbhost -P %dbport -u %modoboa_dbuser %modoboa_dbname

exec "$@"
