##
## Warn users by email when their mailbox is almost full
##

# Only the first exceeded limit is executed: keep the highest one first.
quota "User quota" {
  warning warn-95 {
    quota_storage_percentage = 95
    execute quota-warning {
      args = 95 %%{user}
    }
  }
  warning warn-90 {
    quota_storage_percentage = 90
    execute quota-warning {
      args = 90 %%{user}
    }
  }
  warning warn-80 {
    quota_storage_percentage = 80
    execute quota-warning {
      args = 80 %%{user}
    }
  }
}

service quota-warning {
  executable = script /usr/local/bin/quota-warning.sh 2.4 %postmaster_address
  user = %mailboxes_owner
  unix_listener quota-warning {
    mode = 0600
    user = %mailboxes_owner
  }
}
