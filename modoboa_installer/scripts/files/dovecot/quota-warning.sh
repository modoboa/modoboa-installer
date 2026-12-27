#!/bin/sh
# Called by Dovecot when a mailbox crosses a quota threshold, see
# conf.d/91-quota-warning.conf

version=$1
postmaster=$2
threshold=$3
mailbox=$4

# Deliver even to a full mailbox, without triggering another warning
if [ "$version" = "2.3" ]; then
    noenforcing="plugin/quota=dict:User quota:noenforcing:proxy::quota"
else
    noenforcing="quota_enforce=no"
fi

exec /usr/lib/dovecot/dovecot-lda -d "$mailbox" -o "$noenforcing" <<EOF
From: $postmaster
To: $mailbox
Date: $(date -R)
Subject: Your mailbox is at least $threshold% full
Content-Type: text/plain; charset=UTF-8

You have used at least $threshold% of your mailbox quota.
Please delete unneeded messages and empty the Trash to free up space.
EOF
