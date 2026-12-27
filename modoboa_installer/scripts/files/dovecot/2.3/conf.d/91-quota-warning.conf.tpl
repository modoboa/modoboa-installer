##
## Warn users by email when their mailbox is almost full
##

# Only the first exceeded limit is executed: keep the highest one first.
plugin {
  quota_warning = storage=95%%%% quota-warning 95 %%u
  quota_warning2 = storage=90%%%% quota-warning 90 %%u
  quota_warning3 = storage=80%%%% quota-warning 80 %%u
}

service quota-warning {
  executable = script /usr/local/bin/quota-warning.sh 2.3 %postmaster_address
  user = %mailboxes_owner
  unix_listener quota-warning {
    mode = 0600
    user = %mailboxes_owner
  }
}
