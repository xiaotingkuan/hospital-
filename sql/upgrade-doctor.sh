#!/bin/sh
set -eu
export MYSQL_PWD="$MYSQL_ROOT_PASSWORD"

mysql_root() {
    mysql --user=root --database="$MYSQL_DATABASE" --batch --skip-column-names "$@"
}

if [ "$(mysql_root -e "SELECT COUNT(*) FROM information_schema.columns WHERE table_schema=DATABASE() AND table_name='doctor' AND column_name='active'")" = 0 ]; then
    mysql_root -e "ALTER TABLE doctor ADD COLUMN active BOOLEAN NOT NULL DEFAULT TRUE"
fi
mysql_root -e "GRANT XA_RECOVER_ADMIN ON *.* TO 'hospital'@'%'"
echo "$MYSQL_DATABASE: doctor schema and XA recovery privilege ready"
