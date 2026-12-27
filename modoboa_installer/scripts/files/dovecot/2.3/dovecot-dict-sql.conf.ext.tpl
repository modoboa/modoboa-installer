# A single connection: quota warnings read the usage right after its update
connect = host=%dbhost port=%dbport dbname=%modoboa_dbname user=%modoboa_dbuser password=%modoboa_dbpassword maxconns=1

# CREATE TABLE quota (
#   username varchar(100) not null,
#   bytes bigint not null default 0,
#   messages integer not null default 0,
#   primary key (username)
# );

map {
  pattern = priv/quota/storage
  table = admin_quota
  username_field = username
  value_field = bytes
}
map {
  pattern = priv/quota/messages
  table = admin_quota
  username_field = username
  value_field = messages
}

# CREATE TABLE expires (
#   username varchar(100) not null,
#   mailbox varchar(255) not null,
#   expire_stamp integer not null,
#   primary key (username, mailbox)
# );

map {
  pattern = shared/expire/$user/$mailbox
  table = expires
  value_field = expire_stamp

  fields {
    username = $user
    mailbox = $mailbox
  }
}

# Who shares folders with whom (shared namespace listing). Tables are
# created by Modoboa.
map {
  pattern = shared/shared-boxes/user/$to/$from
  table = admin_usershare
  value_field = dummy

  fields {
    from_user = $from
    to_user = $to
  }
}

map {
  pattern = shared/shared-user-boxes-rev/$from/$to
  table = admin_usershare
  value_field = dummy

  fields {
    from_user = $from
    to_user = $to
  }
}

map {
  pattern = shared/shared-boxes/anyone/$from
  table = admin_anyoneshare
  value_field = dummy

  fields {
    from_user = $from
  }
}

# Last IMAP/POP3 logins (15-last-login.conf). Table created by Modoboa.
map {
  pattern = shared/last-login/$service/$remote_ip/$user
  table = core_maillogin
  value_field = last_access
  value_type = uint

  fields {
    service = $service
    remote_ip = $remote_ip
    username = $user
  }
}
